"""Security SEO analysis rules.

Evaluates mixed content (active and passive insecure subresources on HTTPS pages)
and missing HTTP security headers (HSTS, X-Content-Type-Options, X-Frame-Options).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from engine.analyzer.base import BaseRule
from engine.analyzer.models import Finding, IssueCategory, IssueSeverity

if TYPE_CHECKING:
    from engine.analyzer.models import AuditAnalysisContext


class MixedContentRule(BaseRule):
    """Flags HTTPS pages that load unencrypted HTTP subresources."""

    code = "mixed_content"
    name = "Mixed Content"
    category = IssueCategory.SECURITY
    default_severity = IssueSeverity.CRITICAL
    description = (
        "HTTPS page loads subresources (scripts, stylesheets, images) over an unencrypted "
        "HTTP connection, exposing users to tampering and eavesdropping."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []

        for page in context.pages:
            effective_url = page.final_url or page.url
            if not effective_url.lower().startswith("https://"):
                continue

            page_subs = context.subresources_by_page_id.get(page.id, []) if page.id is not None else []
            if not page_subs:
                continue

            for sub in page_subs:
                sub_url = (sub.url or "").strip()
                if not sub_url.lower().startswith("http://"):
                    continue

                is_active = (
                    sub.content_class == "active"
                    or sub.resource_type in ("script", "stylesheet", "iframe", "object", "xhr")
                )

                if is_active:
                    findings.append(
                        Finding(
                            code="mixed_content_active",
                            category=self.category,
                            severity=IssueSeverity.CRITICAL,
                            message=f"HTTPS page loads active insecure subresource: '{sub_url}'",
                            page_id=page.id,
                            affected_url=page.url,
                            details={
                                "subresource_url": sub_url,
                                "resource_type": sub.resource_type,
                                "content_class": "active",
                                "tag": sub.tag,
                                "attribute": sub.attribute,
                            },
                        )
                    )
                else:
                    findings.append(
                        Finding(
                            code="mixed_content_passive",
                            category=self.category,
                            severity=IssueSeverity.WARNING,
                            message=f"HTTPS page loads passive insecure subresource: '{sub_url}'",
                            page_id=page.id,
                            affected_url=page.url,
                            details={
                                "subresource_url": sub_url,
                                "resource_type": sub.resource_type,
                                "content_class": "passive",
                                "tag": sub.tag,
                                "attribute": sub.attribute,
                            },
                        )
                    )

        return findings


class SecurityHeadersRule(BaseRule):
    """Flags HTTPS HTML pages that miss recommended security headers."""

    code = "security_headers_missing"
    name = "Missing Security Headers"
    category = IssueCategory.SECURITY
    default_severity = IssueSeverity.INFO
    description = (
        "HTTPS page is missing recommended HTTP security headers (e.g., Strict-Transport-Security, "
        "X-Content-Type-Options, X-Frame-Options)."
    )

    RECOMMENDED_HEADERS: tuple[str, ...] = (
        "strict-transport-security",
        "x-content-type-options",
        "x-frame-options",
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []

        for page in context.html_pages:
            effective_url = page.final_url or page.url
            if not effective_url.lower().startswith("https://"):
                continue

            if not (page.success and page.status_code == 200 and not page.is_redirect):
                continue

            lower_headers = {k.lower(): v for k, v in page.headers.items()}
            missing = [h for h in self.RECOMMENDED_HEADERS if h not in lower_headers]

            if missing:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page is missing {len(missing)} recommended security header(s): {', '.join(missing)}",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "missing_headers": missing,
                            "present_headers": list(lower_headers.keys()),
                        },
                    )
                )

        return findings
