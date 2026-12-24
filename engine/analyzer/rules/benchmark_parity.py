"""High-value benchmark parity checks grounded in real site audit evidence.

Rules:
- og_url_differs_canonical (WARNING): og:url does not match canonical URL
- sitemap_missing_indexable_page (WARNING): indexable 200 OK page missing from XML sitemap
- pinch_zoom_disabled (CRITICAL): viewport meta disables zoom (user-scalable=no / maximum-scale=1)
- canonical_points_to_noindex (CRITICAL): canonical target resolves to a noindex page
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from engine.analyzer.base import BaseRule
from engine.analyzer.models import Finding, IssueCategory, IssueSeverity
from engine.analyzer.rules._helpers import is_redirecting_page, is_robots_blocked

if TYPE_CHECKING:
    from engine.analyzer.models import AuditAnalysisContext

_PINCH_ZOOM_RE = re.compile(
    r"(?:user-scalable\s*=\s*(?:no|0)|maximum-scale\s*=\s*1(?:\.0+)?(?![0-9.]))",
    re.IGNORECASE,
)


def _norm_url(url: str) -> str:
    return url.strip().rstrip("/").lower()


def _is_noindex(page, meta) -> bool:  # type: ignore[no-untyped-def]
    directives = {d.strip().lower() for d in (meta.robots_directives if meta else [])}
    x_robots = (page.headers or {}).get("x-robots-tag", "").lower()
    return (
        "noindex" in directives
        or "none" in directives
        or "noindex" in x_robots
        or "none" in x_robots
    )


class OgUrlDiffersCanonicalRule(BaseRule):
    """Flags pages where og:url conflicts with the declared canonical URL."""

    code = "og_url_differs_canonical"
    name = "og:url Differs From Canonical URL"
    category = IssueCategory.SOCIAL
    default_severity = IssueSeverity.WARNING
    description = (
        "The Open Graph og:url tag points to a different address than the page's canonical URL, "
        "which can split social sharing signals from search canonicalization."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            if page.id is None or page.is_redirect or page.status_code != 200:
                continue
            meta = context.metadata_by_page_id.get(page.id)
            if meta is None or not meta.canonical_url:
                continue
            og = meta.open_graph or {}
            og_url = ""
            if isinstance(og, dict):
                og_url = str(og.get("og:url") or og.get("url") or "").strip()
            if not og_url:
                continue
            if _norm_url(og_url) != _norm_url(meta.canonical_url):
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Open Graph og:url differs from the declared canonical URL.",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "og_url": og_url,
                            "canonical_url": meta.canonical_url,
                        },
                    )
                )
        return findings


class SitemapMissingIndexablePageRule(BaseRule):
    """Flags indexable 200 OK HTML pages that are missing from discovered XML sitemaps."""

    code = "sitemap_missing_indexable_page"
    name = "Indexable Page Missing From Sitemap"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.WARNING
    description = (
        "An indexable canonical page returning HTTP 200 OK was discovered during crawling "
        "but is not listed in the site's XML sitemap."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        sitemap_urls: set[str] = set()
        has_sitemap = False
        for art in context.sitemap_artifacts:
            found = art.parsed.get("sitemaps_found")
            if isinstance(found, list) and found:
                has_sitemap = True
            urls = art.parsed.get("discovered_urls")
            if isinstance(urls, list):
                sitemap_urls.update(_norm_url(str(u)) for u in urls if u)
        if not has_sitemap or not sitemap_urls:
            return []

        findings: list[Finding] = []
        for page in context.html_pages:
            if (
                page.id is None
                or is_robots_blocked(page)
                or is_redirecting_page(page)
                or page.status_code != 200
            ):
                continue
            meta = context.metadata_by_page_id.get(page.id)
            if _is_noindex(page, meta):
                continue
            # Only flag self-canonical or un-canonicalized indexable pages
            if meta and meta.canonical_url and _norm_url(meta.canonical_url) != _norm_url(page.url):
                continue
            if _norm_url(page.url) not in sitemap_urls and _norm_url(page.final_url) not in sitemap_urls:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Indexable 200 OK page is missing from the XML sitemap.",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"in_sitemap": False},
                    )
                )
        return findings


class PinchZoomDisabledRule(BaseRule):
    """Flags viewport meta tags that block user zoom (accessibility defect)."""

    code = "pinch_zoom_disabled"
    name = "Pinch-to-Zoom Disabled in Viewport"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.CRITICAL
    description = (
        "The viewport meta tag includes user-scalable=no or maximum-scale=1, preventing "
        "mobile users from zooming text and violating WCAG 2.1 resize guidance."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            if page.id is None or page.is_redirect or page.status_code != 200:
                continue
            meta = context.metadata_by_page_id.get(page.id)
            viewport = (meta.viewport or "").strip() if meta else ""
            if viewport and _PINCH_ZOOM_RE.search(viewport):
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Viewport disables mobile zoom: '{viewport}'.",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"viewport": viewport},
                    )
                )
        return findings


class CanonicalPointsToNoindexRule(BaseRule):
    """Flags pages whose canonical URL resolves to a page marked noindex."""

    code = "canonical_points_to_noindex"
    name = "Canonical Points to Noindex Page"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.CRITICAL
    description = (
        "Page canonicalizes to a URL that carries a noindex directive, sending conflicting "
        "signals that can drop both pages from search results."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            if page.id is None or page.is_redirect or page.status_code != 200:
                continue
            meta = context.metadata_by_page_id.get(page.id)
            if meta is None or not meta.canonical_url:
                continue
            target_norm = _norm_url(meta.canonical_url)
            if target_norm == _norm_url(page.url):
                continue
            target_page = context.pages_by_url.get(meta.canonical_url) or context.pages_by_final_url.get(meta.canonical_url)
            if target_page is None or target_page.id is None:
                continue
            target_meta = context.metadata_by_page_id.get(target_page.id)
            if _is_noindex(target_page, target_meta):
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Canonical URL points to a target page marked noindex.",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"canonical_url": meta.canonical_url, "target_noindex": True},
                    )
                )
        return findings
