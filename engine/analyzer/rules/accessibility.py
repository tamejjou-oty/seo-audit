"""Accessibility & broken-image diagnostic rules backed by real crawl evidence.

Rules:
- form_field_without_label (CRITICAL): <input>/<select>/<textarea> missing accessible label
- aria_reference_missing_id (WARNING): aria-labelledby/describedby/controls points to missing id
- link_without_accessible_name (WARNING): <a> link with no readable text or accessible name
- broken_image (CRITICAL): <img> URL verified returning HTTP 4xx/5xx error
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from engine.analyzer.base import BaseRule
from engine.analyzer.models import Finding, IssueCategory, IssueSeverity

if TYPE_CHECKING:
    from engine.analyzer.models import AuditAnalysisContext


def _get_rendering_info_parsed(context: AuditAnalysisContext) -> dict[str, Any]:
    for art in context.site_artifacts:
        if art.artifact_type == "rendering_info" and isinstance(art.parsed, dict):
            return art.parsed
    return {}


class FormFieldWithoutLabelRule(BaseRule):
    """Flags pages containing form inputs/selects/textareas without an accessible label."""

    code = "form_field_without_label"
    name = "Form Field Without Accessible Label"
    category = IssueCategory.ACCESSIBILITY
    default_severity = IssueSeverity.CRITICAL
    description = (
        "One or more form controls lack an associated <label>, aria-label, aria-labelledby, "
        "or title attribute, preventing screen readers from announcing the field's purpose."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        info = _get_rendering_info_parsed(context)
        a11y_by_url = info.get("a11y_by_url")
        if not isinstance(a11y_by_url, dict):
            return []
        findings: list[Finding] = []
        for url, data in a11y_by_url.items():
            if not isinstance(data, dict):
                continue
            cnt = int(data.get("unlabeled_form_fields_count", 0))
            if cnt <= 0:
                continue
            page = context.pages_by_url.get(url) or context.pages_by_final_url.get(url)
            findings.append(
                Finding(
                    code=self.code,
                    category=self.category,
                    severity=self.default_severity,
                    message=f"{cnt} form field(s) lack an accessible label.",
                    page_id=page.id if page else None,
                    affected_url=url,
                    details={
                        "count": cnt,
                        "elements": data.get("unlabeled_form_fields", []),
                    },
                )
            )
        return findings


class AriaReferenceMissingIdRule(BaseRule):
    """Flags pages where aria-labelledby/describedby/controls references a non-existent id."""

    code = "aria_reference_missing_id"
    name = "ARIA Reference Points to Missing ID"
    category = IssueCategory.ACCESSIBILITY
    default_severity = IssueSeverity.WARNING
    description = (
        "An ARIA attribute (aria-labelledby, aria-describedby, or aria-controls) references "
        "an element id that does not exist in the page's HTML document."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        info = _get_rendering_info_parsed(context)
        a11y_by_url = info.get("a11y_by_url")
        if not isinstance(a11y_by_url, dict):
            return []
        findings: list[Finding] = []
        for url, data in a11y_by_url.items():
            if not isinstance(data, dict):
                continue
            cnt = int(data.get("missing_aria_refs_count", 0))
            if cnt <= 0:
                continue
            page = context.pages_by_url.get(url) or context.pages_by_final_url.get(url)
            refs = data.get("missing_aria_refs", [])
            findings.append(
                Finding(
                    code=self.code,
                    category=self.category,
                    severity=self.default_severity,
                    message=f"{cnt} ARIA reference(s) point to a missing element id.",
                    page_id=page.id if page else None,
                    affected_url=url,
                    details={
                        "count": cnt,
                        "missing_refs": refs,
                    },
                )
            )
        return findings


class LinkWithoutAccessibleNameRule(BaseRule):
    """Flags pages with links containing no readable text, aria-label, title, or img alt."""

    code = "link_without_accessible_name"
    name = "Link Without Accessible Name"
    category = IssueCategory.ACCESSIBILITY
    default_severity = IssueSeverity.WARNING
    description = (
        "One or more hyperlinks have no visible text, aria-label, title, or descriptive "
        "image alt text, making them unusable for screen-reader users."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        info = _get_rendering_info_parsed(context)
        a11y_by_url = info.get("a11y_by_url")
        if not isinstance(a11y_by_url, dict):
            return []
        findings: list[Finding] = []
        for url, data in a11y_by_url.items():
            if not isinstance(data, dict):
                continue
            cnt = int(data.get("unnamed_links_count", 0))
            if cnt <= 0:
                continue
            page = context.pages_by_url.get(url) or context.pages_by_final_url.get(url)
            findings.append(
                Finding(
                    code=self.code,
                    category=self.category,
                    severity=self.default_severity,
                    message=f"{cnt} link(s) lack an accessible name.",
                    page_id=page.id if page else None,
                    affected_url=url,
                    details={
                        "count": cnt,
                        "sample_hrefs": data.get("unnamed_links", []),
                    },
                )
            )
        return findings


class BrokenImageRule(BaseRule):
    """Flags verified broken <img> URLs returning HTTP 4xx/5xx during image verification."""

    code = "broken_image"
    name = "Broken Image Resource"
    category = IssueCategory.IMAGES
    default_severity = IssueSeverity.CRITICAL
    description = (
        "An image referenced on the page returned an HTTP 4xx or 5xx error when verified, "
        "causing broken visuals for visitors."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        info = _get_rendering_info_parsed(context)
        broken_images = info.get("broken_images")
        if not isinstance(broken_images, list):
            return []
        findings: list[Finding] = []
        for item in broken_images:
            if not isinstance(item, dict):
                continue
            img_url = str(item.get("image_url") or "")
            source_url = str(item.get("source_url") or "")
            status = item.get("status_code")
            if not img_url:
                continue
            page = context.pages_by_url.get(source_url) or context.pages_by_final_url.get(source_url)
            findings.append(
                Finding(
                    code=self.code,
                    category=self.category,
                    severity=self.default_severity,
                    message=f"Broken image ({img_url}) returned HTTP {status}.",
                    page_id=page.id if page else None,
                    affected_url=source_url or img_url,
                    details={
                        "image_url": img_url,
                        "status_code": status,
                        "source_url": source_url,
                    },
                )
            )
        return findings
