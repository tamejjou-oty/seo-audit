"""HTTP performance and response latency SEO analysis rules.

Evaluates response latency (headers receipt elapsed time) for crawled HTML pages.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from engine.analyzer.base import BaseRule
from engine.analyzer.models import Finding, IssueCategory, IssueSeverity

if TYPE_CHECKING:
    from engine.analyzer.models import AuditAnalysisContext


class SlowResponseRule(BaseRule):
    """Flags successfully crawled HTML pages whose response latency exceeds the threshold."""

    code = "slow_response"
    name = "Slow HTTP Response Latency"
    category = IssueCategory.HTTP
    default_severity = IssueSeverity.WARNING
    description = (
        "HTML response latency exceeds recommended threshold, which can "
        "delay initial document processing and slow user experience."
    )

    def __init__(self, threshold_ms: float = 2000.0) -> None:
        self.threshold_ms = float(threshold_ms)

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.pages:
            if not (page.is_html and page.success and page.status_code == 200):
                continue
            if page.response_time_ms is None or page.response_time_ms < 0:
                continue
            if page.response_time_ms > self.threshold_ms:
                details: dict[str, Any] = {
                    "response_time_ms": page.response_time_ms,
                    "threshold_ms": self.threshold_ms,
                    "measurement": "response_latency",
                    "note": (
                        "Measurement reflects time to receive HTTP response headers "
                        "and excludes response body download."
                    ),
                }
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="HTML response latency exceeds the recommended threshold.",
                        page_id=page.id,
                        affected_url=page.url,
                        details=details,
                    )
                )
        return findings
