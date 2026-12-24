"""Content and heading SEO analysis rules.

Evaluates H1 headings, empty/duplicate titles, duplicate meta descriptions,
title/description length thresholds, page language declarations, heading hierarchy,
thin content, character encodings, and viewport meta tags.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from engine.analyzer.base import BaseRule
from engine.analyzer.models import Finding, IssueCategory, IssueSeverity
from engine.analyzer.rules._helpers import canonical_identity_url

if TYPE_CHECKING:
    from engine.analyzer.models import AuditAnalysisContext


def _build_duplicate_findings(
    entries: list[tuple[str, str, str, int, str]],
    *,
    code: str,
    category: IssueCategory,
    severity: IssueSeverity,
    value_key: str,
    message_fn: Callable[[str, int], str],
) -> list[Finding]:
    """Emit one finding per distinct canonical identity sharing a value.

    Each entry is ``(normalized_value, raw_value, canonical_identity,
    page_id, page_url)``. Crawled variants (tracking/query/canonical/redirect)
    that resolve to the same canonical identity collapse into a single
    representative finding while all variant URLs remain traceable in details.
    """
    value_groups: dict[str, dict[str, list[tuple[int, str]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    raw_values: dict[str, str] = {}
    for norm_value, raw_value, identity, page_id, page_url in entries:
        raw_values.setdefault(norm_value, raw_value)
        value_groups[norm_value][identity].append((page_id, page_url))

    findings: list[Finding] = []
    for norm_value, identities in value_groups.items():
        if len(identities) <= 1:
            continue
        raw_value = raw_values[norm_value]
        identity_urls = list(identities)
        for identity, variants in identities.items():
            other_identity_urls = [u for u in identity_urls if u != identity]
            representative_id, representative_url = variants[0]
            variant_urls = [u for _, u in variants]
            findings.append(
                Finding(
                    code=code,
                    category=category,
                    severity=severity,
                    message=message_fn(raw_value, len(other_identity_urls)),
                    page_id=representative_id,
                    affected_url=representative_url,
                    details={
                        value_key: raw_value,
                        "duplicate_count": len(identity_urls),
                        "duplicate_urls": other_identity_urls,
                        "canonical_identity": identity,
                        "canonical_identities": identity_urls,
                        "variant_urls": variant_urls,
                        "collapsed_variant_urls": [
                            u for u in variant_urls if u != representative_url
                        ],
                    },
                )
            )
    return findings


class H1MissingRule(BaseRule):
    """Flags HTML pages that lack an <h1> heading."""

    code = "h1_missing"
    name = "Missing H1 Heading"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.WARNING
    description = "Page does not contain an <h1> heading, which establishes topic relevance."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is not None and meta.h1_count == 0:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Page is missing an <h1> heading",
                        page_id=page.id,
                        affected_url=page.url,
                    )
                )
        return findings


class H1MultipleRule(BaseRule):
    """Flags HTML pages with more than one <h1> heading."""

    code = "h1_multiple"
    name = "Multiple H1 Headings"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.WARNING
    description = "Page contains multiple <h1> headings; standard practice recommends exactly one."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is not None and meta.h1_count > 1:
                h1_texts = [h.get("text", "") for h in meta.headings if h.get("level") == 1]
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page contains {meta.h1_count} <h1> headings (only 1 recommended)",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "h1_count": meta.h1_count,
                            "h1_texts": h1_texts,
                        },
                    )
                )
        return findings


class TitleEmptyRule(BaseRule):
    """Flags HTML pages where <title> exists but contains only whitespace."""

    code = "title_empty"
    name = "Empty Title Tag"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.CRITICAL
    description = "Page defines a <title> tag but its text content is completely empty."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is not None and meta.title is not None and not meta.title.strip():
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Page title tag is present but empty",
                        page_id=page.id,
                        affected_url=page.url,
                    )
                )
        return findings


class TitleDuplicateRule(BaseRule):
    """Flags pages sharing duplicate title tags across the site."""

    code = "title_duplicate"
    name = "Duplicate Title Tag"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.WARNING
    description = "Two or more pages have identical title tags, causing keyword cannibalization."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        entries: list[tuple[str, str, str, int, str]] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is not None and meta.title and meta.title.strip() and page.id is not None:
                raw_title = meta.title.strip()
                norm_title = " ".join(raw_title.split()).lower()
                entries.append(
                    (
                        norm_title,
                        raw_title,
                        canonical_identity_url(page, meta),
                        page.id,
                        page.url,
                    )
                )
        return _build_duplicate_findings(
            entries,
            code=self.code,
            category=self.category,
            severity=self.default_severity,
            value_key="title",
            message_fn=lambda raw, other: (
                f"Duplicate title shared with {other} other page(s): '{raw}'"
            ),
        )


class MetaDescriptionDuplicateRule(BaseRule):
    """Flags pages sharing duplicate meta descriptions across the site."""

    code = "meta_description_duplicate"
    name = "Duplicate Meta Description"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.WARNING
    description = "Two or more pages share identical meta descriptions across the site."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        entries: list[tuple[str, str, str, int, str]] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if (
                meta is not None
                and meta.meta_description
                and meta.meta_description.strip()
                and page.id is not None
            ):
                raw_desc = meta.meta_description.strip()
                norm_desc = " ".join(raw_desc.split()).lower()
                entries.append(
                    (
                        norm_desc,
                        raw_desc,
                        canonical_identity_url(page, meta),
                        page.id,
                        page.url,
                    )
                )
        return _build_duplicate_findings(
            entries,
            code=self.code,
            category=self.category,
            severity=self.default_severity,
            value_key="meta_description",
            message_fn=lambda _raw, other: (
                f"Duplicate meta description shared with {other} other page(s)"
            ),
        )


class TitleLengthRule(BaseRule):
    """Flags titles that are excessively short or long based on configurable thresholds."""

    code = "title_length"
    name = "Title Length Warning"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.WARNING
    description = "Title length falls outside recommended bounds (30 - 60 chars)."

    def __init__(self, min_length: int = 30, max_length: int = 60) -> None:
        self.min_length = min_length
        self.max_length = max_length

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is not None and meta.title and meta.title.strip():
                t = meta.title.strip()
                t_len = len(t)
                if t_len < self.min_length:
                    msg = (
                        f"Title is too short ({t_len} chars; "
                        f"recommended minimum is {self.min_length})"
                    )
                    findings.append(
                        Finding(
                            code="title_too_short",
                            category=self.category,
                            severity=self.default_severity,
                            message=msg,
                            page_id=page.id,
                            affected_url=page.url,
                            details={
                                "title": t,
                                "length": t_len,
                                "min_length": self.min_length,
                            },
                        )
                    )
                elif t_len > self.max_length:
                    msg = f"Title is too long ({t_len} chars; max recommended is {self.max_length})"
                    findings.append(
                        Finding(
                            code="title_too_long",
                            category=self.category,
                            severity=self.default_severity,
                            message=msg,
                            page_id=page.id,
                            affected_url=page.url,
                            details={
                                "title": t,
                                "length": t_len,
                                "max_length": self.max_length,
                            },
                        )
                    )
        return findings


class MetaDescriptionLengthRule(BaseRule):
    """Flags meta descriptions that fall outside recommended bounds (70 - 160 chars)."""

    code = "meta_description_length"
    name = "Meta Description Length Warning"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.WARNING
    description = "Meta description length falls outside recommended bounds (70 - 160 chars)."

    def __init__(self, min_length: int = 70, max_length: int = 160) -> None:
        self.min_length = min_length
        self.max_length = max_length

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is not None and meta.meta_description and meta.meta_description.strip():
                d = meta.meta_description.strip()
                d_len = len(d)
                if d_len < self.min_length:
                    msg = (
                        f"Meta description is too short ({d_len} chars; "
                        f"min recommended is {self.min_length})"
                    )
                    findings.append(
                        Finding(
                            code="meta_description_too_short",
                            category=self.category,
                            severity=self.default_severity,
                            message=msg,
                            page_id=page.id,
                            affected_url=page.url,
                            details={
                                "meta_description": d,
                                "length": d_len,
                                "min_length": self.min_length,
                            },
                        )
                    )
                elif d_len > self.max_length:
                    msg = (
                        f"Meta description is too long ({d_len} chars; "
                        f"max recommended is {self.max_length})"
                    )
                    findings.append(
                        Finding(
                            code="meta_description_too_long",
                            category=self.category,
                            severity=self.default_severity,
                            message=msg,
                            page_id=page.id,
                            affected_url=page.url,
                            details={
                                "meta_description": d,
                                "length": d_len,
                                "max_length": self.max_length,
                            },
                        )
                    )
        return findings


class LanguageMissingRule(BaseRule):
    """Flags HTML pages that do not declare a 'lang' attribute on <html>."""

    code = "language_missing"
    name = "Missing HTML Language Attribute"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.WARNING
    description = "Page <html> element lacks a lang attribute, impairing accessibility."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is not None and (meta.lang is None or not meta.lang.strip()):
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Page <html> element is missing a 'lang' attribute",
                        page_id=page.id,
                        affected_url=page.url,
                    )
                )
        return findings


class OversizedHtmlRule(BaseRule):
    """Flags successfully crawled HTML pages whose uncompressed body exceeds the threshold."""

    code = "oversized_html"
    name = "Oversized HTML Document"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.WARNING
    description = (
        "HTML document exceeds recommended size threshold, which can "
        "increase download, parsing, and rendering costs."
    )

    def __init__(self, max_size_bytes: int = 1_000_000) -> None:
        self.max_size_bytes = max_size_bytes

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.pages:
            if not (page.is_html and page.success and page.status_code == 200):
                continue
            if page.content_length > self.max_size_bytes:
                content_length_kb = round(page.content_length / 1024.0, 1)
                max_size_kb = round(self.max_size_bytes / 1024.0, 1)
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="HTML document exceeds the recommended size threshold.",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "content_length_bytes": page.content_length,
                            "content_length_kb": content_length_kb,
                            "max_size_bytes": self.max_size_bytes,
                            "max_size_kb": max_size_kb,
                        },
                    )
                )
        return findings


class HeadingHierarchyRule(BaseRule):
    """Flags HTML pages that skip heading levels (e.g. H1 to H3 without an H2) or start with H2 before H1."""

    code = "heading_hierarchy_skipped"
    name = "Skipped Heading Level"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.INFO
    description = (
        "Page heading levels are not structured sequentially (e.g., jumping from H1 to H3 "
        "or placing an H2 before any H1), which impairs semantic document accessibility and outline clarity."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or not meta.headings:
                continue

            hierarchy_issues: list[dict[str, Any]] = []
            prev_level = 0
            has_h1 = False

            for h in meta.headings:
                level = h.get("level")
                if not isinstance(level, int) or level < 1 or level > 6:
                    continue

                if level == 1:
                    has_h1 = True
                elif not has_h1 and level > 1:
                    hierarchy_issues.append({
                        "issue_type": "heading_before_h1",
                        "level": level,
                        "text": h.get("text", ""),
                    })

                if prev_level > 0 and level > prev_level + 1:
                    hierarchy_issues.append({
                        "issue_type": "skipped_level",
                        "from_level": prev_level,
                        "to_level": level,
                        "text": h.get("text", ""),
                    })

                prev_level = level

            if hierarchy_issues:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page heading structure skips heading levels ({len(hierarchy_issues)} hierarchy anomaly detected)",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "issue_count": len(hierarchy_issues),
                            "hierarchy_issues": hierarchy_issues[:10],
                        },
                    )
                )
        return findings


class ThinContentRule(BaseRule):
    """Flags indexable HTML pages with low body word count (< 200 words)."""

    code = "thin_content"
    name = "Thin Content"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.WARNING
    description = (
        "Page contains low word count, which may signal thin or uninformative content "
        "to search engines."
    )

    def __init__(self, min_word_count: int = 200) -> None:
        self.min_word_count = min_word_count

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

            if meta.word_count < self.min_word_count:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page contains thin content ({meta.word_count} words; minimum recommended is {self.min_word_count})",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "word_count": meta.word_count,
                            "min_word_count": self.min_word_count,
                        },
                    )
                )
        return findings


class CharsetMissingRule(BaseRule):
    """Flags HTML pages missing character encoding declaration in <meta charset> or HTTP headers."""

    code = "charset_missing"
    name = "Missing Character Encoding"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.WARNING
    description = (
        "Page does not specify a character encoding in <meta charset> or the Content-Type HTTP header, "
        "which can cause browser character rendering errors."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            if not (page.success and page.status_code == 200):
                continue

            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            has_charset = bool(meta and meta.charset and meta.charset.strip())

            if not has_charset:
                content_type = page.headers.get("content-type", "").lower()
                if "charset=" in content_type:
                    has_charset = True

            if not has_charset:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Page is missing character encoding declaration (charset)",
                        page_id=page.id,
                        affected_url=page.url,
                    )
                )
        return findings


class ViewportMissingRule(BaseRule):
    """Flags HTML pages missing a responsive <meta name="viewport"> tag."""

    code = "viewport_missing"
    name = "Missing Viewport Tag"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.WARNING
    description = (
        "Page lacks a <meta name=\"viewport\"> tag, preventing proper mobile viewport scaling "
        "and mobile-friendly indexing."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            if not (page.success and page.status_code == 200):
                continue

            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            has_viewport = bool(meta and meta.viewport and meta.viewport.strip())

            if not has_viewport:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Page is missing responsive <meta name=\"viewport\"> tag",
                        page_id=page.id,
                        affected_url=page.url,
                    )
                )
        return findings


class TitleSameAsH1Rule(BaseRule):
    """Flags HTML pages where <title> and <h1> are completely identical."""

    code = "title_same_as_h1"
    name = "Title Same as H1"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.INFO
    description = (
        "Page title and primary H1 heading are identical. Best practice recommends "
        "tailoring the title for SERP CTR and branding, while keeping the H1 focused on on-page context."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or not meta.title or not meta.title.strip() or meta.h1_count != 1:
                continue

            h1_texts = [h.get("text", "").strip() for h in meta.headings if h.get("level") == 1]
            if not h1_texts:
                continue

            clean_title = " ".join(meta.title.strip().split()).lower()
            clean_h1 = " ".join(h1_texts[0].split()).lower()

            if clean_title == clean_h1:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page title and <h1> heading are identical: '{h1_texts[0]}'",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "title": meta.title.strip(),
                            "h1": h1_texts[0],
                        },
                    )
                )
        return findings


class DuplicateH1Rule(BaseRule):
    """Flags multiple pages that share the exact same H1 heading text."""

    code = "h1_duplicate"
    name = "Duplicate H1 Heading"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.WARNING
    description = (
        "Two or more pages have identical <h1> headings, which may indicate duplicate content "
        "or ambiguous page hierarchy across the site."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        entries: list[tuple[str, str, str, int, str]] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or meta.h1_count == 0 or page.id is None:
                continue

            identity = canonical_identity_url(page, meta)
            seen_norms: set[str] = set()
            for heading in meta.headings:
                if heading.get("level") != 1:
                    continue
                raw_h1 = (heading.get("text") or "").strip()
                if not raw_h1:
                    continue
                norm_h1 = " ".join(raw_h1.split()).lower()
                if norm_h1 in seen_norms:
                    continue
                seen_norms.add(norm_h1)
                entries.append((norm_h1, raw_h1, identity, page.id, page.url))
        return _build_duplicate_findings(
            entries,
            code=self.code,
            category=self.category,
            severity=self.default_severity,
            value_key="h1",
            message_fn=lambda raw, other: (
                f"Duplicate <h1> heading shared with {other} other page(s): '{raw}'"
            ),
        )


class H2MissingRule(BaseRule):
    """Flags long-form indexable content pages that have no <h2> subheadings."""

    code = "h2_missing"
    name = "Missing H2 Headings"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.INFO
    description = (
        "Indexable content page lacks <h2> subheadings, which help break up text "
        "and establish topical hierarchy."
    )

    def __init__(self, min_word_count: int = 300) -> None:
        self.min_word_count = min_word_count

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            if not (page.success and page.status_code == 200 and not page.is_redirect):
                continue

            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None:
                continue

            robots_set = {d.strip().lower() for d in meta.robots_directives}
            if "noindex" in robots_set:
                continue

            if meta.word_count >= self.min_word_count and meta.h2_count == 0:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Content page ({meta.word_count} words) contains 0 <h2> subheadings",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "word_count": meta.word_count,
                            "h2_count": 0,
                        },
                    )
                )
        return findings


class EmptyHeadingRule(BaseRule):
    """Flags pages containing empty heading elements (H1-H6) with no text."""

    code = "empty_heading"
    name = "Empty Heading Tag"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.WARNING
    description = (
        "Page contains one or more heading tags (<h1> through <h6>) with no text content. "
        "Empty headings create confusing document outline structures for accessibility and search engines."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or not meta.headings:
                continue

            empty_levels: list[int] = []
            for h in meta.headings:
                text = (h.get("text") or "").strip()
                if not text:
                    empty_levels.append(int(h.get("level", 1)))

            if empty_levels:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page contains {len(empty_levels)} empty heading tag(s): {', '.join(f'H{lv}' for lv in empty_levels)}",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"empty_heading_levels": empty_levels},
                    )
                )
        return findings


class LowTextRatioRule(BaseRule):
    """Flags pages with a very low text-to-HTML ratio (< 10%) and thin word count."""

    code = "low_text_ratio"
    name = "Low Text to HTML Ratio"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.INFO
    description = (
        "Visible text constitutes less than 10% of total HTML page size and word count is under 100 words. "
        "Low text-to-HTML ratio often indicates thin content, heavy inline scripts, or excessive template boilerplate."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            if not (page.success and page.status_code == 200 and not page.is_redirect):
                continue
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None:
                continue

            html_size = meta.html_byte_size or page.content_length or 0
            if html_size < 1000:
                continue

            text_size = len(meta.text_content.encode("utf-8", errors="replace")) if meta.text_content else 0
            ratio = (text_size / html_size) * 100.0 if html_size > 0 else 0.0

            if ratio < 10.0 and meta.word_count < 100:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Low text-to-HTML ratio ({ratio:.1f}%) with only {meta.word_count} words",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "ratio_percent": round(ratio, 2),
                            "word_count": meta.word_count,
                            "html_size_bytes": html_size,
                            "text_size_bytes": text_size,
                        },
                    )
                )
        return findings
