"""Base rule abstraction for technical SEO analyzer.

All analyzer rules inherit from BaseRule, defining a unique code,
category, default severity, and the analyze() evaluation logic.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from engine.analyzer.models import AuditAnalysisContext, Finding, IssueCategory, IssueSeverity


class BaseRule(ABC):
    """Abstract base class for all SEO analysis rules.

    Rules evaluate the stored crawl data in an AuditAnalysisContext
    and return structured Finding instances. Rules are stateless and
    have no direct coupling to database queries or writes.
    """

    code: str
    name: str
    category: str | IssueCategory
    default_severity: str | IssueSeverity
    description: str = ""
    enabled: bool = True

    @abstractmethod
    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        """Evaluate the rule against the audit context and return findings.

        Args:
            context: AuditAnalysisContext containing loaded crawl data.

        Returns:
            List of generated Finding instances.
        """
        raise NotImplementedError
