"""Content and heading SEO analysis rules.

Evaluates H1 headings, empty/duplicate titles, duplicate meta descriptions,
title/description length thresholds, and page language declarations.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from engine.analyzer.base import BaseRule
from engine.analyzer.models import Finding, IssueCategory, IssueSeverity

if TYPE_CHECKING:
    from engine.analyzer.models import AuditAnalysisContext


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
        findings: list[Finding] = []
        title_groups: dict[str, list[tuple[int, str, str]]] = defaultdict(list)

        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is not None and meta.title and meta.title.strip() and page.id is not None:
                norm_title = " ".join(meta.title.strip().split()).lower()
                title_groups[norm_title].append((page.id, page.url, meta.title.strip()))

        for norm_title, group in title_groups.items():
            if len(group) > 1:
                all_urls = [u for _, u, _ in group]
                raw_title = group[0][2]
                for p_id, p_url, _ in group:
                    other_urls = [u for u in all_urls if u != p_url]
                    msg = (
                        f"Duplicate title shared with {len(other_urls)} other page(s): "
                        f"'{raw_title}'"
                    )
                    findings.append(
                        Finding(
                            code=self.code,
                            category=self.category,
                            severity=self.default_severity,
                            message=msg,
                            page_id=p_id,
                            affected_url=p_url,
                            details={
                                "title": raw_title,
                                "duplicate_count": len(group),
                                "duplicate_urls": other_urls,
                            },
                        )
                    )
        return findings


class MetaDescriptionDuplicateRule(BaseRule):
    """Flags pages sharing duplicate meta descriptions across the site."""

    code = "meta_description_duplicate"
    name = "Duplicate Meta Description"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.WARNING
    description = "Two or more pages share identical meta descriptions across the site."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        desc_groups: dict[str, list[tuple[int, str, str]]] = defaultdict(list)

        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            has_desc = meta is not None and meta.meta_description and meta.meta_description.strip()
            if has_desc and meta is not None and page.id is not None:
                assert meta.meta_description is not None
                norm_desc = " ".join(meta.meta_description.strip().split()).lower()
                desc_groups[norm_desc].append((page.id, page.url, meta.meta_description.strip()))

        for norm_desc, group in desc_groups.items():
            if len(group) > 1:
                all_urls = [u for _, u, _ in group]
                raw_desc = group[0][2]
                for p_id, p_url, _ in group:
                    other_urls = [u for u in all_urls if u != p_url]
                    msg = f"Duplicate meta description shared with {len(other_urls)} other page(s)"
                    findings.append(
                        Finding(
                            code=self.code,
                            category=self.category,
                            severity=self.default_severity,
                            message=msg,
                            page_id=p_id,
                            affected_url=p_url,
                            details={
                                "meta_description": raw_desc,
                                "duplicate_count": len(group),
                                "duplicate_urls": other_urls,
                            },
                        )
                    )
        return findings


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
