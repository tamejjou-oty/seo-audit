"""Additional sitemap coverage and international hreflang audit rules.

Closes gaps documented in prior engineering audits:
- sitemap_missing
- sitemap_contains_noindex
- sitemap_contains_non_200
- hreflang_missing_self_reference
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from engine.analyzer.base import BaseRule
from engine.analyzer.models import Finding, IssueCategory, IssueSeverity
from engine.analyzer.rules._helpers import is_redirecting_page, is_robots_blocked

if TYPE_CHECKING:
    from engine.analyzer.models import AuditAnalysisContext


def _collect_sitemap_urls(context: AuditAnalysisContext) -> tuple[bool, set[str], list[str]]:
    """Return (has_sitemap_file, discovered_urls, sitemap_files)."""
    sitemap_files: list[str] = []
    discovered: set[str] = set()
    for art in context.sitemap_artifacts:
        found = art.parsed.get("sitemaps_found")
        if isinstance(found, list):
            sitemap_files.extend(str(u) for u in found if u)
        urls = art.parsed.get("discovered_urls")
        if isinstance(urls, list):
            discovered.update(str(u) for u in urls if u)
    return bool(sitemap_files), discovered, sitemap_files


def _norm_url_basic(url: str) -> str:
    return url.strip().rstrip("/").lower()


class SitemapMissingRule(BaseRule):
    """Flags sites where no XML sitemap was discovered via robots.txt or default paths."""

    code = "sitemap_missing"
    name = "XML Sitemap Not Discovered"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.INFO
    description = (
        "No XML sitemap was discovered via robots.txt or standard /sitemap.xml locations. "
        "Providing a clean XML sitemap helps search engines discover important pages efficiently."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        if not context.sitemap_artifacts:
            return []
        has_sitemap, _, _ = _collect_sitemap_urls(context)
        if has_sitemap:
            return []
        art = context.sitemap_artifacts[0]
        return [
            Finding(
                code=self.code,
                category=self.category,
                severity=self.default_severity,
                message="No XML sitemap was discovered in robots.txt or at standard locations.",
                page_id=None,
                affected_url=art.url,
                details={"checked_url": art.url},
            )
        ]


class SitemapContainsNoindexRule(BaseRule):
    """Flags URLs listed in an XML sitemap that also emit noindex directives."""

    code = "sitemap_contains_noindex"
    name = "Sitemap URL Is Noindex"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.WARNING
    description = (
        "A URL included in the XML sitemap contains a meta robots noindex or X-Robots-Tag "
        "noindex directive, sending conflicting signals to search engines."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        has_sitemap, sitemap_urls, _ = _collect_sitemap_urls(context)
        if not has_sitemap or not sitemap_urls:
            return []
        norm_sm = {_norm_url_basic(u) for u in sitemap_urls}
        findings: list[Finding] = []
        for page in context.html_pages:
            if _norm_url_basic(page.url) not in norm_sm:
                continue
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            meta_directives = {d.strip().lower() for d in (meta.robots_directives if meta else [])}
            x_robots = (page.headers or {}).get("x-robots-tag", "").lower()
            if "noindex" in meta_directives or "none" in meta_directives or "noindex" in x_robots or "none" in x_robots:
                source = "meta robots" if ("noindex" in meta_directives or "none" in meta_directives) else "X-Robots-Tag"
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"URL listed in XML sitemap is marked noindex via {source}.",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"directive_source": source},
                    )
                )
        return findings


class SitemapContainsNon200Rule(BaseRule):
    """Flags URLs listed in an XML sitemap that redirect or return HTTP errors."""

    code = "sitemap_contains_non_200"
    name = "Sitemap URL Returns Non-200 Status"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.WARNING
    description = (
        "XML sitemaps should contain only canonical URLs that return HTTP 200 OK. "
        "Redirecting or error URLs waste crawl budget and dilute sitemap signals."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        has_sitemap, sitemap_urls, _ = _collect_sitemap_urls(context)
        if not has_sitemap or not sitemap_urls:
            return []
        norm_sm = {_norm_url_basic(u) for u in sitemap_urls}
        findings: list[Finding] = []
        for page in context.pages:
            if is_robots_blocked(page):
                continue
            if _norm_url_basic(page.url) not in norm_sm:
                continue
            if is_redirecting_page(page) or (page.status_code is not None and page.status_code != 200):
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Sitemap URL returned HTTP {page.status_code} instead of 200 OK.",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "status_code": page.status_code,
                            "final_url": page.final_url,
                            "is_redirect": bool(page.is_redirect),
                        },
                    )
                )
        return findings


class HreflangMissingSelfReferenceRule(BaseRule):
    """Flags pages with hreflang tags that omit a self-referencing hreflang entry."""

    code = "hreflang_missing_self_reference"
    name = "Hreflang Missing Self-Reference"
    category = IssueCategory.INTERNATIONAL
    default_severity = IssueSeverity.WARNING
    description = (
        "Each page in an hreflang alternate cluster should include a self-referencing "
        "hreflang link pointing to its own canonical URL."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            if page.id is None or page.is_redirect or page.status_code != 200:
                continue
            meta = context.metadata_by_page_id.get(page.id)
            if meta is None or not meta.hreflangs:
                continue
            self_url = _norm_url_basic(meta.canonical_url or page.final_url or page.url)
            targets = set()
            for entry in meta.hreflangs:
                if isinstance(entry, dict):
                    href = str(entry.get("href") or "").strip()
                else:
                    href = str(getattr(entry, "href", "") or "").strip()
                if href:
                    targets.add(_norm_url_basic(href))
            if self_url not in targets and _norm_url_basic(page.url) not in targets:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Page defines hreflang alternates without a self-referencing hreflang URL.",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "expected_self_url": meta.canonical_url or page.final_url or page.url,
                            "hreflang_count": len(meta.hreflangs),
                        },
                    )
                )
        return findings
