"""International SEO and Hreflang analysis rules.

Evaluates hreflang configuration, ISO 639-1 / 3166-1 format validity,
reciprocal return links, missing x-default fallbacks, and non-indexable hreflang targets.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from engine.analyzer.base import BaseRule
from engine.analyzer.models import Finding, IssueCategory, IssueSeverity

if TYPE_CHECKING:
    from engine.analyzer.models import AuditAnalysisContext

# Standard BCP 47 pattern: e.g. 'en', 'en-us', 'zh-hans', 'pt-br', or 'x-default'
_VALID_HREFLANG_REGEX = re.compile(
    r"^(x-default|[a-z]{2,3}(-[a-z]{4})?(-[a-z]{2}|-[0-9]{3})?)$", re.IGNORECASE
)


class HreflangInvalidRule(BaseRule):
    """Flags hreflang annotations with invalid language or region code syntax."""

    code = "hreflang_invalid"
    name = "Invalid Hreflang Language Code"
    category = IssueCategory.INTERNATIONAL
    default_severity = IssueSeverity.CRITICAL
    description = (
        "Hreflang tag contains an invalid language or region code syntax (e.g. using underscores "
        "like 'en_US' instead of 'en-US', or invalid ISO codes)."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or not meta.hreflangs:
                continue

            invalid_tags: list[str] = []
            for h in meta.hreflangs:
                lang = (h.get("lang") or "").strip()
                if not lang or not _VALID_HREFLANG_REGEX.match(lang) or "_" in lang:
                    invalid_tags.append(lang)

            if invalid_tags:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page specifies {len(invalid_tags)} invalid hreflang code(s): {', '.join(invalid_tags)}",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"invalid_codes": invalid_tags},
                    )
                )
        return findings


class HreflangMissingXDefaultRule(BaseRule):
    """Flags multilingual pages with 2+ alternate languages lacking an x-default fallback."""

    code = "hreflang_missing_x_default"
    name = "Missing Hreflang X-Default"
    category = IssueCategory.INTERNATIONAL
    default_severity = IssueSeverity.WARNING
    description = (
        "Page defines multiple hreflang alternate language versions but is missing an "
        "'x-default' fallback for users whose language preference is not matched."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or len(meta.hreflangs) < 2:
                continue

            langs = {(h.get("lang") or "").strip().lower() for h in meta.hreflangs}
            if "x-default" not in langs:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Multilingual page has multiple hreflangs but lacks an 'x-default' fallback",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"present_languages": sorted(list(langs))},
                    )
                )
        return findings


class HreflangNonReciprocalRule(BaseRule):
    """Flags hreflang alternate targets that do not return a reciprocal hreflang link."""

    code = "hreflang_non_reciprocal"
    name = "Non-Reciprocal Hreflang Return Tag"
    category = IssueCategory.INTERNATIONAL
    default_severity = IssueSeverity.WARNING
    description = (
        "Page specifies an hreflang alternate targeting another URL, but the target page "
        "does not link back to this page with an hreflang annotation. Search engines ignore non-reciprocal hreflangs."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or not meta.hreflangs:
                continue

            page_urls = {page.url, page.final_url}
            missing_reciprocal: list[str] = []

            for h in meta.hreflangs:
                target_url = (h.get("href") or "").strip()
                if not target_url or target_url in page_urls:
                    continue

                target_page = context.pages_by_url.get(target_url) or context.pages_by_final_url.get(target_url)
                if target_page is None or target_page.id is None:
                    # Target not crawled in this run, cannot verify reciprocity
                    continue

                target_meta = context.metadata_by_page_id.get(target_page.id)
                if target_meta is None or not target_meta.hreflangs:
                    missing_reciprocal.append(target_url)
                    continue

                target_hreflang_hrefs = {
                    (th.get("href") or "").strip() for th in target_meta.hreflangs
                }
                if not (target_hreflang_hrefs & page_urls):
                    missing_reciprocal.append(target_url)

            if missing_reciprocal:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page has {len(missing_reciprocal)} non-reciprocal hreflang return link(s)",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"non_reciprocal_targets": missing_reciprocal},
                    )
                )
        return findings


class HreflangTargetNonIndexableRule(BaseRule):
    """Flags hreflang alternates that point to error pages, redirects, or noindexed URLs."""

    code = "hreflang_target_non_indexable"
    name = "Hreflang Target Non-Indexable"
    category = IssueCategory.INTERNATIONAL
    default_severity = IssueSeverity.CRITICAL
    description = (
        "Hreflang alternate points to a target URL that returns an HTTP error code (4xx/5xx), "
        "redirects (3xx), or specifies a 'noindex' directive. Hreflang targets must be indexable 200 OK pages."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or not meta.hreflangs:
                continue

            problematic_targets: list[dict[str, Any]] = []
            for h in meta.hreflangs:
                target_url = (h.get("href") or "").strip()
                if not target_url:
                    continue

                target_page = context.pages_by_url.get(target_url) or context.pages_by_final_url.get(target_url)
                if target_page is None:
                    continue

                reason = None
                if target_page.status_code is not None and target_page.status_code >= 400:
                    reason = f"HTTP {target_page.status_code} Error"
                elif target_page.is_redirect or (target_page.status_code is not None and 300 <= target_page.status_code < 400):
                    reason = f"HTTP {target_page.status_code} Redirect"
                elif target_page.id is not None:
                    target_meta = context.metadata_by_page_id.get(target_page.id)
                    if target_meta is not None:
                        directs = {d.strip().lower() for d in target_meta.robots_directives}
                        if "noindex" in directs:
                            reason = "Target specifies noindex"

                if reason:
                    problematic_targets.append({
                        "url": target_url,
                        "lang": h.get("lang"),
                        "reason": reason,
                    })

            if problematic_targets:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page specifies {len(problematic_targets)} non-indexable hreflang alternate target(s)",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"targets": problematic_targets},
                    )
                )
        return findings
