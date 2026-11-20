"""Registry for technical SEO analysis rules.

Manages registration, discovery, selective lookup, and categorization
of analysis rules across the engine.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Sequence

from engine.analyzer.models import IssueCategory

if TYPE_CHECKING:
    from engine.analyzer.base import BaseRule

logger = logging.getLogger(__name__)


class RuleRegistry:
    """Registry managing available technical SEO rules."""

    def __init__(self, rules: Sequence[BaseRule] | None = None) -> None:
        self._rules: dict[str, BaseRule] = {}
        if rules:
            for rule in rules:
                self.register(rule)

    def register(self, rule: BaseRule) -> None:
        """Register a new rule instance by its unique code."""
        code = rule.code.strip()
        if not code:
            raise ValueError(f"Rule {rule} has an empty code")
        if code in self._rules:
            logger.debug("Overwriting existing rule registration for '%s'", code)
        self._rules[code] = rule

    def unregister(self, code: str) -> bool:
        """Remove a rule from the registry by its code."""
        return self._rules.pop(code, None) is not None

    def get_rule(self, code: str) -> BaseRule | None:
        """Look up a registered rule by its unique code."""
        return self._rules.get(code)

    def list_rules(self) -> list[BaseRule]:
        """Return all registered rules in insertion order."""
        return list(self._rules.values())

    def get_rules_by_category(self, category: str | IssueCategory) -> list[BaseRule]:
        """Filter registered rules by category."""
        target_cat = category.value if isinstance(category, IssueCategory) else str(category)
        def _cat(r: BaseRule) -> str:
            return r.category.value if isinstance(r.category, IssueCategory) else str(r.category)

        return [r for r in self._rules.values() if _cat(r) == target_cat]

    def select_rules(self, codes: Sequence[str] | None = None) -> list[BaseRule]:
        """Return rules matching the specified codes, or all enabled rules if codes is None."""
        if codes is None:
            return [r for r in self._rules.values() if r.enabled]

        selected: list[BaseRule] = []
        for c in codes:
            rule = self.get_rule(c)
            if rule is not None:
                selected.append(rule)
            else:
                logger.warning("Requested rule code '%s' is not registered", c)
        return selected

    def __len__(self) -> int:
        return len(self._rules)

    def __contains__(self, code: str) -> bool:
        return code in self._rules


def create_default_registry() -> RuleRegistry:
    """Create and return a new RuleRegistry populated with all standard built-in rules."""
    from engine.analyzer.rules import ALL_RULES

    return RuleRegistry(ALL_RULES)
