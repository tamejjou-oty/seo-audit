"""RFC 9309-compliant robots.txt parser and longest-match rule evaluator.

Implements:
- Consecutive User-agent group merging and longest matching product-token selection
- Wildcard (*) and end-anchor ($) path matching
- Longest-match specificity (by UTF-8 byte length) with Allow winning equal-length ties
- Exact source line-number reporting (e.g. 'Line:16 /api/')
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True, slots=True)
class RobotsRule:
    """Single Allow or Disallow directive with source line metadata."""

    allow: bool
    pattern: str
    line_no: int
    match_length: int
    compiled: re.Pattern[str]


def _compile_pattern(pattern: str) -> re.Pattern[str]:
    """Compile an RFC 9309 path pattern supporting '*' wildcards and trailing '$'."""
    has_end_anchor = pattern.endswith("$")
    body = pattern[:-1] if has_end_anchor else pattern
    # Split on '*' wildcards so literal segments are regex-escaped safely.
    parts = [re.escape(part) for part in body.split("*")]
    regex_str = "^" + ".*".join(parts) + (r"\Z" if has_end_anchor else "")
    return re.compile(regex_str)


def _rule_target(url: str) -> str:
    """Extract normalized RFC 9309 target ('/path' or '/path?query')."""
    if "://" in url:
        parsed = urlsplit(url)
        path = parsed.path or "/"
        if parsed.query:
            return f"{path}?{parsed.query}"
        return path
    return url if url.startswith("/") else f"/{url}"


def parse_robots_groups(robots_text: str) -> list[tuple[list[str], list[RobotsRule]]]:
    """Parse robots.txt text into (user_agents, rules) groups per RFC 9309 §2.2.1."""
    groups: list[tuple[list[str], list[RobotsRule]]] = []
    current_agents: list[str] = []
    current_rules: list[RobotsRule] = []
    seen_non_ua_in_group = False

    def _flush() -> None:
        if current_agents:
            groups.append((list(current_agents), list(current_rules)))

    for line_no, raw_line in enumerate(robots_text.splitlines(), start=1):
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, val = line.split(":", 1)
        k_low = key.strip().lower()
        v_str = val.strip()

        if k_low == "user-agent":
            if seen_non_ua_in_group and current_agents:
                _flush()
                current_agents = []
                current_rules = []
                seen_non_ua_in_group = False
            if v_str:
                current_agents.append(v_str.lower())
        elif k_low in ("allow", "disallow"):
            seen_non_ua_in_group = True
            if not current_agents or not v_str:
                continue
            current_rules.append(
                RobotsRule(
                    allow=(k_low == "allow"),
                    pattern=v_str,
                    line_no=line_no,
                    match_length=len(v_str.encode("utf-8")),
                    compiled=_compile_pattern(v_str),
                )
            )
        else:
            seen_non_ua_in_group = True

    _flush()
    return groups


def _select_applicable_rules(
    groups: list[tuple[list[str], list[RobotsRule]]],
    user_agent: str,
) -> list[RobotsRule]:
    """Select rules from the most specific matching user-agent group(s)."""
    ua_low = (user_agent or "*").strip().lower()
    specific_best_len = 0
    specific_rules: list[RobotsRule] = []
    wildcard_rules: list[RobotsRule] = []

    for agents, rules in groups:
        has_wildcard = False
        best_agent_len = 0
        for agent in agents:
            if agent == "*":
                has_wildcard = True
            elif ua_low.startswith(agent) or agent in ua_low:
                # RFC 9309 §2.2.1 prefers longest matching product token.
                if len(agent) > best_agent_len:
                    best_agent_len = len(agent)
        if best_agent_len > 0:
            if best_agent_len > specific_best_len:
                specific_best_len = best_agent_len
                specific_rules = list(rules)
            elif best_agent_len == specific_best_len:
                specific_rules.extend(rules)
        elif has_wildcard:
            wildcard_rules.extend(rules)

    return specific_rules if specific_best_len > 0 else wildcard_rules


def evaluate_robots_rule(
    robots_text: str,
    user_agent: str,
    url: str,
) -> tuple[bool, str | None]:
    """Evaluate robots.txt against url for user_agent per RFC 9309.

    Returns:
        (allowed, matched_rule_label) where matched_rule_label is
        ``"Line:<n> <pattern>"`` if a rule matched, or ``None`` otherwise.
    """
    if not robots_text:
        return (True, None)

    groups = parse_robots_groups(robots_text)
    if not groups:
        return (True, None)

    applicable = _select_applicable_rules(groups, user_agent)
    if not applicable:
        return (True, None)

    target = _rule_target(url)
    best_rule: RobotsRule | None = None

    for rule in applicable:
        if rule.compiled.search(target) is None:
            continue
        if best_rule is None:
            best_rule = rule
        elif rule.match_length > best_rule.match_length:
            best_rule = rule
        elif rule.match_length == best_rule.match_length and rule.allow and not best_rule.allow:
            # RFC 9309 §2.2.2: Allow takes precedence over equally specific Disallow.
            best_rule = rule

    if best_rule is None:
        return (True, None)
    return (best_rule.allow, f"Line:{best_rule.line_no} {best_rule.pattern}")
