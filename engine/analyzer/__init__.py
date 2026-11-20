"""Technical SEO Analyzer package.

Provides modular analysis rules, findings generation, rule registry,
and central execution engine for auditing stored crawl data.
"""

from __future__ import annotations

from engine.analyzer.base import BaseRule
from engine.analyzer.engine import AnalysisEngine
from engine.analyzer.models import (
    AuditAnalysisContext,
    Finding,
    IssueCategory,
    IssueSeverity,
)
from engine.analyzer.registry import RuleRegistry, create_default_registry
from engine.analyzer.rules import ALL_RULES

__all__ = [
    "ALL_RULES",
    "AnalysisEngine",
    "AuditAnalysisContext",
    "BaseRule",
    "Finding",
    "IssueCategory",
    "IssueSeverity",
    "RuleRegistry",
    "create_default_registry",
]
