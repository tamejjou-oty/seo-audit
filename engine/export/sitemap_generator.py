"""XML Sitemap Generator for SEO TOP AUDIT v2.

Generates valid sitemaps.org 0.9 XML sitemaps directly from a completed SQLite
audit run. Supports:
- Canonical / 200 OK / indexable filtering (default: True)
- Safe normalization of string, list, tuple, set, and missing metadata fields
  (including ``PageSeoMetadata.meta_robots`` and ``robots_directives`` lists)
- Automatic sitemap index splitting when URL count exceeds 50,000 (spec limit)
- Configurable changefreq, priority heuristics by click depth, and lastmod
- Validated inputs and explicit error reporting
"""

from __future__ import annotations

import xml.sax.saxutils as saxutils
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from engine.storage.paths import DEFAULT_EXPORTS_DIR
from engine.storage.repositories import (
    AuditRunRepository,
    PageRepository,
    PageSeoMetadataRepository,
)

if TYPE_CHECKING:
    from engine.storage.database import DatabaseManager

SITEMAP_MAX_URLS = 50_000
VALID_CHANGEFREQS = frozenset({
    "always",
    "hourly",
    "daily",
    "weekly",
    "monthly",
    "yearly",
    "never",
})


@dataclass(frozen=True, slots=True)
class SitemapGenerationResult:
    """Result summary from generating XML sitemap file(s)."""

    audit_run_id: str
    files: list[str]
    primary_file: str
    url_count: int
    skipped_count: int
    is_index: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "audit_run_id": self.audit_run_id,
            "files": self.files,
            "primary_file": self.primary_file,
            "url_count": self.url_count,
            "skipped_count": self.skipped_count,
            "is_index": self.is_index,
        }


def _flatten_lower(value: Any) -> str:
    """Normalize a string, iterable of strings/values, or None into lowercase text."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.lower()
    if isinstance(value, (list, tuple, set)):
        parts = [_flatten_lower(item) for item in value if item is not None]
        return " ".join(p for p in parts if p)
    return str(value).lower()


def _first_non_empty_str(value: Any) -> str:
    """Extract a clean single string from a string or list value, else empty string."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (list, tuple)):
        for item in value:
            if isinstance(item, str) and item.strip():
                return item.strip()
        return ""
    return str(value).strip()


def _extract_x_robots_tag(headers: Any) -> str:
    """Extract X-Robots-Tag header value case-insensitively across str or list values."""
    if not isinstance(headers, dict):
        return ""
    parts: list[str] = []
    for k, v in headers.items():
        if str(k).strip().lower() == "x-robots-tag":
            flat = _flatten_lower(v)
            if flat:
                parts.append(flat)
    return " ".join(parts)


def _has_noindex_directive(meta: Any, page: Any) -> bool:
    """Return True if any meta robots tag, parsed directive, or X-Robots-Tag sets noindex."""
    if meta is not None:
        meta_robots_text = _flatten_lower(getattr(meta, "meta_robots", None))
        if "noindex" in meta_robots_text:
            return True
        directives_text = _flatten_lower(getattr(meta, "robots_directives", None))
        if "noindex" in directives_text:
            return True
    x_robots_text = _extract_x_robots_tag(getattr(page, "headers", None))
    return "noindex" in x_robots_text


def _priority_for_depth(depth: int | None, url: str) -> str:
    parsed = urlparse(url)
    path = (parsed.path or "/").strip("/")
    if not path or depth == 0:
        return "1.0"
    try:
        d = max(0, int(depth or 0))
    except (TypeError, ValueError):
        d = 1
    if d == 1:
        return "0.8"
    if d == 2:
        return "0.6"
    if d == 3:
        return "0.5"
    return "0.4"


def _build_urlset_xml(entries: list[dict[str, str]]) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for e in entries:
        loc = saxutils.escape(e["loc"])
        lines.append("  <url>")
        lines.append(f"    <loc>{loc}</loc>")
        if e.get("lastmod"):
            lines.append(f"    <lastmod>{saxutils.escape(e['lastmod'])}</lastmod>")
        if e.get("changefreq"):
            lines.append(f"    <changefreq>{saxutils.escape(e['changefreq'])}</changefreq>")
        if e.get("priority"):
            lines.append(f"    <priority>{saxutils.escape(e['priority'])}</priority>")
        lines.append("  </url>")
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"


def _build_sitemap_index_xml(sitemap_urls: list[str], lastmod: str) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for loc in sitemap_urls:
        lines.append("  <sitemap>")
        lines.append(f"    <loc>{saxutils.escape(loc)}</loc>")
        lines.append(f"    <lastmod>{saxutils.escape(lastmod)}</lastmod>")
        lines.append("  </sitemap>")
    lines.append("</sitemapindex>")
    return "\n".join(lines) + "\n"


def _normalize_compare_url(url: str) -> str:
    u = _first_non_empty_str(url)
    if not u:
        return ""
    try:
        parsed = urlparse(u)
    except ValueError:
        return ""
    if not parsed.scheme or not parsed.netloc:
        return ""
    path = parsed.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    # Preserve query string so canonicalized parameter URLs (e.g. ?page=2 -> /base)
    # are accurately detected as non-canonical rather than treated as self-canonical.
    query = parsed.query.strip()
    base = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{path}"
    return f"{base}?{query}" if query else base


def build_sitemap_reconciliation(
    db: DatabaseManager,
    audit_run_id: str,
    *,
    only_indexable: bool = True,
    only_canonical: bool = True,
) -> dict[str, Any]:
    """Return a machine-readable URL-by-URL sitemap eligibility reconciliation."""
    clean_run_id = _first_non_empty_str(audit_run_id)
    page_repo = PageRepository(db)
    meta_repo = PageSeoMetadataRepository(db)
    pages = page_repo.list_pages(clean_run_id, limit=500_000, offset=0)
    meta_by_page = {m.page_id: m for m in meta_repo.list_metadata_for_audit(clean_run_id)}

    seen: set[str] = set()
    records: list[dict[str, Any]] = []
    included = 0
    excluded = 0
    reason_counts: dict[str, int] = {}

    for page in pages:
        url = _first_non_empty_str(getattr(page, "final_url", None)) or _first_non_empty_str(
            getattr(page, "url", None)
        )
        meta = meta_by_page.get(page.id)
        canon = _first_non_empty_str(getattr(meta, "canonical_url", None)) if meta else ""
        status_code = getattr(page, "status_code", None)
        ctype = _flatten_lower(getattr(page, "content_type", None))
        noindex = _has_noindex_directive(meta, page)

        reason = "included"
        eligible = True
        if not url or not url.lower().startswith(("http://", "https://")):
            eligible, reason = False, "invalid_url"
        elif (status_code or 0) != 200:
            eligible, reason = False, f"non_200 ({status_code})"
        elif ctype and "html" not in ctype and "xhtml" not in ctype:
            eligible, reason = False, f"non_html ({ctype[:24]})"
        elif only_indexable and noindex:
            eligible, reason = False, "noindex_directive"
        elif only_canonical and canon:
            nc = _normalize_compare_url(canon)
            nu = _normalize_compare_url(url)
            if nc and nc != nu:
                eligible, reason = False, "canonical_points_elsewhere"
        elif url in seen:
            eligible, reason = False, "duplicate_url"

        if eligible:
            seen.add(url)
            included += 1
        else:
            excluded += 1
            reason_counts[reason] = reason_counts.get(reason, 0) + 1

        records.append({
            "url": url,
            "http_status": status_code,
            "canonical_target": canon or None,
            "noindex": noindex,
            "eligible": eligible,
            "included": eligible,
            "reason": reason,
        })

    return {
        "audit_run_id": clean_run_id,
        "total_crawled": len(pages),
        "included_count": included,
        "excluded_count": excluded,
        "exclusion_reasons": reason_counts,
        "records": records,
    }


def generate_xml_sitemap(
    db: DatabaseManager,
    audit_run_id: str,
    *,
    output_dir: Path | str | None = None,
    only_indexable: bool = True,
    only_canonical: bool = True,
    include_lastmod: bool = True,
    include_priority: bool = True,
    changefreq: str | None = "weekly",
    max_urls_per_file: int = SITEMAP_MAX_URLS,
) -> SitemapGenerationResult:
    """Generate a valid XML sitemap (or sitemap index) from crawled pages."""
    clean_run_id = _first_non_empty_str(audit_run_id)
    if not clean_run_id:
        raise ValueError("audit_run_id must be a non-empty string.")

    clean_changefreq: str | None = None
    if changefreq is not None and str(changefreq).strip():
        cf = _flatten_lower(changefreq).strip()
        if cf not in VALID_CHANGEFREQS:
            raise ValueError(
                f"Invalid changefreq '{changefreq}'. Expected one of: {', '.join(sorted(VALID_CHANGEFREQS))}."
            )
        clean_changefreq = cf

    if int(max_urls_per_file) < 1:
        raise ValueError(f"max_urls_per_file must be at least 1, got {max_urls_per_file}.")

    run_repo = AuditRunRepository(db)
    run = run_repo.get_audit_run_by_id(clean_run_id, include_discovered_urls=False)
    if run is None:
        raise ValueError(f"Audit run '{clean_run_id}' not found.")

    page_repo = PageRepository(db)
    meta_repo = PageSeoMetadataRepository(db)

    pages = page_repo.list_pages(clean_run_id, limit=500_000, offset=0)
    meta_by_page = {m.page_id: m for m in meta_repo.list_metadata_for_audit(clean_run_id)}

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    seen_urls: set[str] = set()
    entries: list[dict[str, str]] = []
    skipped = 0

    for page in pages:
        url = _first_non_empty_str(getattr(page, "final_url", None)) or _first_non_empty_str(
            getattr(page, "url", None)
        )
        if not url or not url.lower().startswith(("http://", "https://")):
            skipped += 1
            continue
        if (getattr(page, "status_code", None) or 0) != 200:
            skipped += 1
            continue

        ctype = _flatten_lower(getattr(page, "content_type", None))
        if ctype and "html" not in ctype and "xhtml" not in ctype:
            skipped += 1
            continue

        meta = meta_by_page.get(page.id)
        if only_indexable and _has_noindex_directive(meta, page):
            skipped += 1
            continue

        if only_canonical and meta is not None:
            canon = _first_non_empty_str(getattr(meta, "canonical_url", None))
            if canon:
                norm_canon = _normalize_compare_url(canon)
                norm_url = _normalize_compare_url(url)
                if norm_canon and norm_canon != norm_url:
                    skipped += 1
                    continue

        if url in seen_urls:
            skipped += 1
            continue
        seen_urls.add(url)

        entry: dict[str, str] = {"loc": url}
        if include_lastmod:
            entry["lastmod"] = today
        if clean_changefreq:
            entry["changefreq"] = clean_changefreq
        if include_priority:
            entry["priority"] = _priority_for_depth(getattr(page, "depth", 0), url)
        entries.append(entry)

    target_dir = Path(output_dir) if output_dir else Path(DEFAULT_EXPORTS_DIR)
    target_dir.mkdir(parents=True, exist_ok=True)

    seed_url = _first_non_empty_str(getattr(run, "seed_url", None)) or "https://site.local"
    domain_slug = (urlparse(seed_url).netloc or "site").replace(":", "_")
    chunk_size = max(1, min(int(max_urls_per_file), SITEMAP_MAX_URLS))
    written_files: list[str] = []
    is_index = len(entries) > chunk_size

    if not is_index:
        out_path = target_dir / f"sitemap_{domain_slug}_{clean_run_id[:8]}.xml"
        out_path.write_text(_build_urlset_xml(entries), encoding="utf-8")
        written_files.append(str(out_path))
        primary = str(out_path)
    else:
        parsed_root = urlparse(seed_url)
        base_origin = f"{parsed_root.scheme or 'https'}://{parsed_root.netloc or domain_slug}"
        part_urls: list[str] = []
        for idx in range(0, len(entries), chunk_size):
            part_num = (idx // chunk_size) + 1
            part_name = f"sitemap_{domain_slug}_{clean_run_id[:8]}_part{part_num}.xml"
            part_path = target_dir / part_name
            part_path.write_text(
                _build_urlset_xml(entries[idx : idx + chunk_size]),
                encoding="utf-8",
            )
            written_files.append(str(part_path))
            part_urls.append(f"{base_origin}/{part_name}")

        index_path = target_dir / f"sitemap_index_{domain_slug}_{clean_run_id[:8]}.xml"
        index_path.write_text(_build_sitemap_index_xml(part_urls, today), encoding="utf-8")
        written_files.append(str(index_path))
        primary = str(index_path)

    return SitemapGenerationResult(
        audit_run_id=clean_run_id,
        files=written_files,
        primary_file=primary,
        url_count=len(entries),
        skipped_count=skipped,
        is_index=is_index,
    )
