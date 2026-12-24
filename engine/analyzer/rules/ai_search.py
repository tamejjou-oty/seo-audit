"""GEO / AI Search Readiness diagnostic rules (strictly informational).

All rules in this module use INFO severity so websites are NEVER penalized
in their Health Score for optional AI/GEO recommendations or intentional
bot-governance policies.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from engine.analyzer.base import BaseRule
from engine.analyzer.models import Finding, IssueCategory, IssueSeverity

if TYPE_CHECKING:
    from engine.analyzer.models import AuditAnalysisContext

_JS_SHELL_MARKER_RE = re.compile(
    r"enable javascript|javascript is required|you need to enable javascript",
    re.IGNORECASE,
)


class LlmsTxtMissingRule(BaseRule):
    """Checks whether an optional /llms.txt file was discovered."""

    code = "llms_txt_missing"
    name = "Optional llms.txt Not Found"
    category = IssueCategory.AI_SEARCH
    default_severity = IssueSeverity.INFO
    description = (
        "No /llms.txt file was found on the site origin. This file is an optional emerging "
        "convention to help AI systems navigate key documentation and pages; omitting it "
        "does not harm Google Search rankings."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        art = context.llms_txt_artifact
        if art is None:
            return []
        if art.parsed.get("exists") is True:
            return []
        return [
            Finding(
                code=self.code,
                category=self.category,
                severity=self.default_severity,
                message=(
                    f"Optional /llms.txt was not found ({art.url}, HTTP {art.status_code}). "
                    "Adding one is optional and only relevant if you want to curate links for AI tools."
                ),
                page_id=None,
                affected_url=art.url,
                details={
                    "status_code": art.status_code,
                    "optional": True,
                },
            )
        ]


class LlmsTxtFormatRule(BaseRule):
    """Checks basic Markdown structure of an existing /llms.txt file."""

    code = "llms_txt_format_note"
    name = "llms.txt Structure Note"
    category = IssueCategory.AI_SEARCH
    default_severity = IssueSeverity.INFO
    description = (
        "An /llms.txt file was detected, but it lacks a top-level Markdown heading (# Title) "
        "or Markdown links ([label](url))."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        art = context.llms_txt_artifact
        if art is None or not art.parsed.get("exists"):
            return []
        notes: list[str] = []
        if not art.parsed.get("has_h1_title"):
            notes.append("missing top-level '# Title' heading")
        if int(art.parsed.get("link_count", 0)) == 0:
            notes.append("no Markdown links found")
        if not notes:
            return []
        return [
            Finding(
                code=self.code,
                category=self.category,
                severity=self.default_severity,
                message=f"/llms.txt structure note: {', '.join(notes)}.",
                page_id=None,
                affected_url=art.url,
                details={
                    "notes": notes,
                    "char_count": int(art.parsed.get("char_count", 0)),
                    "link_count": int(art.parsed.get("link_count", 0)),
                },
            )
        ]


class AiCrawlersBlockedRule(BaseRule):
    """Reports AI search/training bots explicitly blocked in robots.txt (neutral info)."""

    code = "ai_crawlers_blocked_robots"
    name = "AI Crawlers Blocked in robots.txt"
    category = IssueCategory.AI_SEARCH
    default_severity = IssueSeverity.INFO
    description = (
        "Documents AI crawler user-agents that are explicitly disallowed in robots.txt. "
        "Blocking AI bots is a valid policy choice; this check is purely informational."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        art = context.robots_txt_artifact
        if art is None or not art.parsed.get("exists"):
            return []
        ai_bots = art.parsed.get("ai_bots")
        if not isinstance(ai_bots, dict):
            return []
        blocked_explicit = sorted(
            bot for bot, state in ai_bots.items() if state == "blocked"
        )
        if not blocked_explicit:
            return []
        return [
            Finding(
                code=self.code,
                category=self.category,
                severity=self.default_severity,
                message=(
                    f"robots.txt explicitly blocks {len(blocked_explicit)} AI crawler(s): "
                    f"{', '.join(blocked_explicit)}."
                ),
                page_id=None,
                affected_url=art.url,
                details={
                    "blocked_ai_bots": blocked_explicit,
                    "all_ai_bots": ai_bots,
                    "optional": True,
                },
            )
        ]


class JsRenderingDependentRule(BaseRule):
    """Flags pages that appear to rely heavily on client-side JavaScript for main text."""

    code = "js_rendering_dependent"
    name = "Content May Depend on JavaScript"
    category = IssueCategory.AI_SEARCH
    default_severity = IssueSeverity.INFO
    description = (
        "Static HTML returned very little visible text alongside multiple scripts or a "
        "JavaScript-required notice. Some crawlers and AI fetchers do not execute JavaScript, "
        "so key content may not be seen without server-side rendering or pre-rendering."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            if page.is_redirect or page.status_code != 200 or page.id is None:
                continue
            meta = context.metadata_by_page_id.get(page.id)
            if meta is None:
                continue
            subs = context.subresources_by_page_id.get(page.id, [])
            script_count = sum(1 for s in subs if s.resource_type == "script")
            word_count = int(meta.word_count or 0)
            sample = meta.text_sample or ""
            has_js_notice = bool(_JS_SHELL_MARKER_RE.search(sample))

            if has_js_notice or (word_count < 30 and script_count >= 3):
                reason = (
                    "contains a JavaScript-required message"
                    if has_js_notice
                    else f"has only {word_count} static words with {script_count} script resource(s)"
                )
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Static HTML {reason}; verify content visibility without JS.",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "static_word_count": word_count,
                            "script_count": script_count,
                            "has_js_required_notice": has_js_notice,
                        },
                    )
                )
        return findings
