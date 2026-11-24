"""Social metadata SEO analysis rules.

Evaluates presence of Open Graph (og:title, og:description, og:image)
and Twitter Card meta tags.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from engine.analyzer.base import BaseRule
from engine.analyzer.models import Finding, IssueCategory, IssueSeverity

if TYPE_CHECKING:
    from engine.analyzer.models import AuditAnalysisContext


class OpenGraphMissingRule(BaseRule):
    """Flags indexable HTML pages that lack core Open Graph tags (og:title, og:description, og:image)."""

    code = "open_graph_missing"
    name = "Missing Open Graph Tags"
    category = IssueCategory.SOCIAL
    default_severity = IssueSeverity.INFO
    description = (
        "Page is missing essential Open Graph meta tags (og:title, og:description, or og:image) "
        "needed to generate rich social preview cards."
    )

    CORE_OG_TAGS: tuple[str, ...] = ("title", "description", "image")

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []

        for page in context.html_pages:
            if not (page.success and page.status_code == 200 and not page.is_redirect):
                continue

            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None:
                continue

            # False-positive guard: skip intentionally non-indexed pages
            robots_set = {d.strip().lower() for d in meta.robots_directives}
            if "noindex" in robots_set:
                continue
            x_robots = page.headers.get("x-robots-tag", "").lower()
            if "noindex" in x_robots or "none" in x_robots:
                continue

            og = meta.open_graph or {}
            missing: list[str] = []
            for tag in self.CORE_OG_TAGS:
                has_tag = bool(og.get(tag) or og.get(f"og:{tag}"))
                if not has_tag:
                    missing.append(f"og:{tag}")

            if missing:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page is missing {len(missing)} Open Graph tag(s): {', '.join(missing)}",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "missing_og_tags": missing,
                            "present_og_tags": list(og.keys()),
                        },
                    )
                )

        return findings


class TwitterCardMissingRule(BaseRule):
    """Flags indexable HTML pages that lack Twitter Card meta tags."""

    code = "twitter_card_missing"
    name = "Missing Twitter Card Tag"
    category = IssueCategory.SOCIAL
    default_severity = IssueSeverity.INFO
    description = (
        "Page is missing the 'twitter:card' meta tag, which is required to display "
        "summary or summary_large_image cards on X/Twitter."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []

        for page in context.html_pages:
            if not (page.success and page.status_code == 200 and not page.is_redirect):
                continue

            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None:
                continue

            # False-positive guard: skip intentionally non-indexed pages
            robots_set = {d.strip().lower() for d in meta.robots_directives}
            if "noindex" in robots_set:
                continue
            x_robots = page.headers.get("x-robots-tag", "").lower()
            if "noindex" in x_robots or "none" in x_robots:
                continue

            tc = meta.twitter_card or {}
            has_card = bool(tc.get("card") or tc.get("twitter:card"))

            if not has_card:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Page is missing 'twitter:card' meta tag for social previews",
                        page_id=page.id,
                        affected_url=page.url,
                    )
                )

        return findings
