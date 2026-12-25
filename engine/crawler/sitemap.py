"""XML Sitemap discovery and parsing for SEO auditing.

Discovers sitemaps from robots.txt directives and standard well-known endpoints,
recursively resolves sitemap index files, supports gzip-compressed (.xml.gz) sitemaps,
and safely extracts valid internal crawl URLs using only the Python standard library.
"""

from __future__ import annotations

import gzip
import logging
import re
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import TYPE_CHECKING, Sequence

from engine.common.url_utils import get_hostname, is_internal_url, is_valid_url, normalize_url

if TYPE_CHECKING:
    from engine.crawler.http_client import HttpClient

logger = logging.getLogger(__name__)

# Standard well-known root sitemap candidate paths
DEFAULT_SITEMAP_PATHS: Sequence[str] = (
    "/sitemap.xml",
    "/sitemap_index.xml",
    "/sitemap/sitemap.xml",
)

_LOC_REGEX = re.compile(r"<loc>\s*(https?://[^\s<]+)\s*</loc>", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class SitemapEntry:
    """Individual URL entry extracted from an XML sitemap."""

    loc: str
    lastmod: str | None = None
    changefreq: str | None = None
    priority: str | None = None
    is_index: bool = False


@dataclass(slots=True)
class SitemapResult:
    """Aggregated outcome of sitemap discovery and parsing."""

    sitemap_urls_found: list[str]
    discovered_page_urls: list[str]
    errors: list[str]


def _decompress_if_gzipped(content: bytes) -> bytes:
    """Decompress gzip payload if magic header is present."""
    if len(content) >= 2 and content[:2] == b"\x1f\x8b":
        try:
            return gzip.decompress(content)
        except Exception as exc:
            logger.warning("Failed to decompress gzipped sitemap: %s", exc)
    return content


def parse_sitemap_xml(content: bytes | str) -> list[SitemapEntry]:
    """Parse raw XML sitemap content into a list of SitemapEntry records.

    Handles XML namespaces, sitemapindex files, and falls back to regex
    if the XML is malformed.
    """
    if isinstance(content, str):
        raw_bytes = content.encode("utf-8", errors="replace")
    else:
        raw_bytes = content

    raw_bytes = _decompress_if_gzipped(raw_bytes)
    entries: list[SitemapEntry] = []

    # Attempt structured XML parsing
    try:
        root = ET.fromstring(raw_bytes)
        root_tag = root.tag.split("}")[-1].lower() if "}" in root.tag else root.tag.lower()
        is_index = root_tag == "sitemapindex"

        for elem in root:
            tag_name = elem.tag.split("}")[-1].lower() if "}" in elem.tag else elem.tag.lower()
            if tag_name not in ("url", "sitemap"):
                continue

            loc_val: str | None = None
            lastmod_val: str | None = None
            changefreq_val: str | None = None
            priority_val: str | None = None

            for child in elem:
                child_tag = child.tag.split("}")[-1].lower() if "}" in child.tag else child.tag.lower()
                text = (child.text or "").strip()
                if child_tag == "loc":
                    loc_val = text
                elif child_tag == "lastmod":
                    lastmod_val = text
                elif child_tag == "changefreq":
                    changefreq_val = text
                elif child_tag == "priority":
                    priority_val = text

            if loc_val and is_valid_url(loc_val):
                entries.append(
                    SitemapEntry(
                        loc=loc_val,
                        lastmod=lastmod_val,
                        changefreq=changefreq_val,
                        priority=priority_val,
                        is_index=is_index or tag_name == "sitemap",
                    )
                )

        if entries:
            return entries

    except Exception as exc:
        logger.debug("Structured XML parse failed for sitemap, falling back to regex: %s", exc)

    # Fallback to regex extraction for malformed or non-standard XML
    try:
        text_content = raw_bytes.decode("utf-8", errors="replace")
        for match in _LOC_REGEX.finditer(text_content):
            url = match.group(1).strip()
            if is_valid_url(url):
                # Guess index status by filename
                is_index_guess = bool(re.search(r"sitemap[-_]?index|\.xml\.gz$", url, re.IGNORECASE))
                entries.append(SitemapEntry(loc=url, is_index=is_index_guess))
    except Exception as exc:
        logger.warning("Regex sitemap fallback encountered error: %s", exc)

    return entries


def extract_sitemap_urls_from_robots(robots_txt: str, base_url: str) -> list[str]:
    """Extract Sitemap: directive URLs from robots.txt content."""
    sitemaps: list[str] = []
    if not robots_txt or not robots_txt.strip():
        return sitemaps

    for line in robots_txt.splitlines():
        clean = line.strip()
        if clean.lower().startswith("sitemap:"):
            parts = clean.split(":", 1)
            if len(parts) == 2:
                raw_url = parts[1].strip()
                if not raw_url:
                    continue
                # Resolve relative sitemap URL against base URL if necessary
                resolved = urllib.parse.urljoin(base_url, raw_url)
                if is_valid_url(resolved) and resolved not in sitemaps:
                    sitemaps.append(resolved)

    return sitemaps


class SitemapDiscovery:
    """Orchestrates sitemap fetching, discovery, and recursion."""

    def __init__(
        self,
        seed_url: str,
        http_client: HttpClient,
        *,
        max_sitemaps: int = 50,
        max_urls: int = 50000,
        allow_subdomains: bool = False,
    ) -> None:
        self.seed_url = seed_url
        self.http_client = http_client
        self.max_sitemaps = max_sitemaps
        self.max_urls = max_urls
        self.allow_subdomains = allow_subdomains

    def discover_and_parse(
        self,
        robots_txt: str | None = None,
        sitemaps_override: Sequence[str] | None = None,
        cancellation_token: object | None = None,
    ) -> SitemapResult:
        """Discover all sitemaps and extract all internal page URLs."""
        errors: list[str] = []
        sitemap_queue: list[str] = []
        visited_sitemaps: set[str] = set()
        found_sitemaps: list[str] = []
        discovered_pages: list[str] = []
        discovered_set: set[str] = set()

        # 1. Use explicit sitemaps from robots parser or parse robots.txt directives
        if sitemaps_override is not None:
            for s_url in sitemaps_override:
                resolved = urllib.parse.urljoin(self.seed_url, s_url)
                if is_valid_url(resolved) and resolved not in sitemap_queue:
                    sitemap_queue.append(resolved)
        elif robots_txt:
            for s_url in extract_sitemap_urls_from_robots(robots_txt, self.seed_url):
                if s_url not in sitemap_queue:
                    sitemap_queue.append(s_url)

        # 2. Probe default locations if no sitemap was declared in robots.txt
        if not sitemap_queue:
            parsed_seed = urllib.parse.urlsplit(self.seed_url)
            scheme = parsed_seed.scheme.lower() or "https"
            netloc = parsed_seed.netloc.lower()
            base = f"{scheme}://{netloc}"
            for path in DEFAULT_SITEMAP_PATHS:
                candidate = f"{base}{path}"
                sitemap_queue.append(candidate)

        # 3. Process sitemaps queue with depth/count bounding
        while sitemap_queue and len(visited_sitemaps) < self.max_sitemaps:
            if cancellation_token is not None and getattr(cancellation_token, "is_cancelled", False):
                break
            current_sitemap = sitemap_queue.pop(0)
            if current_sitemap in visited_sitemaps:
                continue
            visited_sitemaps.add(current_sitemap)

            try:
                resp = self.http_client.get(current_sitemap, timeout=10.0)
                if not resp.is_success or not resp.content:
                    continue

                found_sitemaps.append(current_sitemap)
                entries = parse_sitemap_xml(resp.content)
                for entry in entries:
                    if entry.is_index:
                        if (
                            entry.loc not in visited_sitemaps
                            and entry.loc not in sitemap_queue
                            and len(visited_sitemaps) + len(sitemap_queue) < self.max_sitemaps
                        ):
                            sitemap_queue.append(entry.loc)
                    else:
                        norm = normalize_url(entry.loc)
                        if (
                            norm
                            and norm not in discovered_set
                            and is_valid_url(norm)
                            and is_internal_url(norm, self.seed_url, allow_subdomains=self.allow_subdomains)
                        ):
                            discovered_set.add(norm)
                            discovered_pages.append(norm)
                            if len(discovered_pages) >= self.max_urls:
                                break

                if len(discovered_pages) >= self.max_urls:
                    break

            except Exception as exc:
                errors.append(f"Failed to fetch or parse sitemap {current_sitemap}: {exc}")

        return SitemapResult(
            sitemap_urls_found=found_sitemaps,
            discovered_page_urls=discovered_pages,
            errors=errors,
        )


__all__ = [
    "SitemapDiscovery",
    "SitemapEntry",
    "SitemapResult",
    "extract_sitemap_urls_from_robots",
    "parse_sitemap_xml",
]
