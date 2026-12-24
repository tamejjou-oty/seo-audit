"""Performance & delivery diagnostic rules derived from HTTP headers and subresources.

Uses objective static HTTP measurements (no fake Core Web Vitals claims).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from engine.analyzer.base import BaseRule
from engine.analyzer.models import Finding, IssueCategory, IssueSeverity

if TYPE_CHECKING:
    from engine.analyzer.models import AuditAnalysisContext

_VALID_ENCODINGS = ("gzip", "br", "brotli", "zstd", "deflate")


class ResponseUncompressedRule(BaseRule):
    """Flags large HTML responses served without HTTP content compression."""

    code = "response_uncompressed"
    name = "Uncompressed HTML Response"
    category = IssueCategory.PERFORMANCE
    default_severity = IssueSeverity.WARNING
    description = (
        "HTML response exceeds 10 KB and did not advertise Content-Encoding compression "
        "(gzip, br, zstd, or deflate). Enabling compression reduces transfer size and improves load speed."
    )

    MIN_BYTES = 10_240

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            if page.is_redirect or page.status_code != 200:
                continue
            if int(page.content_length or 0) < self.MIN_BYTES:
                continue
            headers_lower = {k.lower(): v.lower() for k, v in (page.headers or {}).items()}
            encoding = headers_lower.get("content-encoding", "").strip()
            if not any(enc in encoding for enc in _VALID_ENCODINGS):
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=(
                            f"HTML response ({page.content_length:,} bytes) lacks HTTP compression "
                            f"(Content-Encoding: {encoding or 'none'})."
                        ),
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "content_length": int(page.content_length or 0),
                            "content_encoding": encoding or None,
                        },
                    )
                )
        return findings


class MissingCacheControlRule(BaseRule):
    """Flags HTML responses lacking both Cache-Control and Expires headers."""

    code = "missing_cache_control"
    name = "Missing Cache-Control Header"
    category = IssueCategory.PERFORMANCE
    default_severity = IssueSeverity.INFO
    description = (
        "Response does not include Cache-Control or Expires headers. Clear caching directives "
        "help browsers and CDNs optimize repeat visits."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            if page.is_redirect or page.status_code != 200:
                continue
            headers_lower = {k.lower(): v for k, v in (page.headers or {}).items()}
            if "cache-control" not in headers_lower and "expires" not in headers_lower:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Response does not specify Cache-Control or Expires headers.",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"cache_control": None, "expires": None},
                    )
                )
        return findings


class ExcessiveScriptsRule(BaseRule):
    """Flags pages referencing an unusually large number of external script resources."""

    code = "excessive_scripts"
    name = "High Number of Script Resources"
    category = IssueCategory.PERFORMANCE
    default_severity = IssueSeverity.INFO
    description = (
        "Page references 12 or more script subresources. Auditing and bundling or deferring "
        "non-critical scripts can reduce main-thread work and network contention."
    )

    THRESHOLD = 12

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            if page.id is None or page.is_redirect or page.status_code != 200:
                continue
            subs = context.subresources_by_page_id.get(page.id, [])
            scripts = [s for s in subs if s.resource_type == "script"]
            if len(scripts) >= self.THRESHOLD:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page loads {len(scripts)} script resources (threshold: {self.THRESHOLD}).",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"script_count": len(scripts)},
                    )
                )
        return findings


class ExcessiveStylesheetsRule(BaseRule):
    """Flags pages referencing many external stylesheet resources."""

    code = "excessive_stylesheets"
    name = "High Number of Stylesheet Resources"
    category = IssueCategory.PERFORMANCE
    default_severity = IssueSeverity.INFO
    description = (
        "Page references 8 or more stylesheet subresources. Consolidating CSS files can "
        "reduce render-blocking network requests."
    )

    THRESHOLD = 8

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            if page.id is None or page.is_redirect or page.status_code != 200:
                continue
            subs = context.subresources_by_page_id.get(page.id, [])
            styles = [s for s in subs if s.resource_type == "stylesheet"]
            if len(styles) >= self.THRESHOLD:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page loads {len(styles)} stylesheet resources (threshold: {self.THRESHOLD}).",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"stylesheet_count": len(styles)},
                    )
                )
        return findings
