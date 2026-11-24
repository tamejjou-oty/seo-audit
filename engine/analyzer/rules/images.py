"""Image accessibility and SEO analysis rules.

Evaluates image alt attributes, distinguishing completely missing alt tags
(severity: warning) from empty alt tags (alt="", severity: info).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from engine.analyzer.base import BaseRule
from engine.analyzer.models import Finding, IssueCategory, IssueSeverity

if TYPE_CHECKING:
    from engine.analyzer.models import AuditAnalysisContext


class ImageMissingAltRule(BaseRule):
    """Flags pages containing images with no alt attribute declared."""

    code = "image_missing_alt"
    name = "Images Missing Alt Attribute"
    category = IssueCategory.IMAGES
    default_severity = IssueSeverity.WARNING
    description = "Images lack an alt attribute entirely, degrading accessibility."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is not None and meta.images:
                missing_images = [img for img in meta.images if img.get("alt") is None]
                if missing_images:
                    count = len(missing_images)
                    sample_sources = [
                        img.get("src") or img.get("raw_src") or "unknown"
                        for img in missing_images[:10]
                    ]
                    findings.append(
                        Finding(
                            code=self.code,
                            category=self.category,
                            severity=self.default_severity,
                            message=f"Page contains {count} image(s) missing an 'alt' attribute",
                            page_id=page.id,
                            affected_url=page.url,
                            details={
                                "missing_alt_count": count,
                                "total_images": len(meta.images),
                                "sample_images": sample_sources,
                            },
                        )
                    )
        return findings


class ImageEmptyAltRule(BaseRule):
    """Flags pages containing images with empty alt attributes (alt='')."""

    code = "image_empty_alt"
    name = "Images With Empty Alt Attribute"
    category = IssueCategory.IMAGES
    default_severity = IssueSeverity.INFO
    description = "Images have alt='' declared; for decorative images, but flags review."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is not None and meta.images:
                empty_images = [img for img in meta.images if img.get("alt") == ""]
                if empty_images:
                    count = len(empty_images)
                    sample_sources = [
                        img.get("src") or img.get("raw_src") or "unknown"
                        for img in empty_images[:10]
                    ]
                    msg = f"Page contains {count} image(s) with an empty alt attribute (alt='')"
                    findings.append(
                        Finding(
                            code=self.code,
                            category=self.category,
                            severity=self.default_severity,
                            message=msg,
                            page_id=page.id,
                            affected_url=page.url,
                            details={
                                "empty_alt_count": count,
                                "total_images": len(meta.images),
                                "sample_images": sample_sources,
                            },
                        )
                    )
        return findings


class InsecureImageRule(BaseRule):
    """Flags insecure image references loaded through the HTML src attribute on HTTPS pages."""

    code = "insecure_image"
    name = "Insecure Image"
    category = IssueCategory.IMAGES
    default_severity = IssueSeverity.WARNING
    description = (
        "An image is referenced over an unencrypted HTTP URL on an HTTPS page."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        seen: set[tuple[int, str]] = set()

        for page in context.html_pages:
            if page.id is None:
                continue

            source_effective_url = page.final_url or page.url
            if not source_effective_url.lower().startswith("https://"):
                continue

            meta = context.metadata_by_page_id.get(page.id)
            if meta is None or not meta.images:
                continue

            for img in meta.images:
                if img.get("source_attribute") != "src":
                    continue

                src_url = (img.get("src") or "").strip()
                if not src_url.lower().startswith("http://"):
                    continue

                dedup_key = (page.id, src_url)
                if dedup_key in seen:
                    continue
                seen.add(dedup_key)

                details = {
                    "image_url": src_url,
                    "raw_src": img.get("raw_src", ""),
                    "source_attribute": "src",
                    "source_url": page.url,
                }
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Insecure image referenced over HTTP on HTTPS page: '{src_url}'",
                        page_id=page.id,
                        affected_url=page.url,
                        details=details,
                    )
                )

        return findings


class ImageMissingDimensionsRule(BaseRule):
    """Flags pages containing images without explicit width and height attributes."""

    code = "image_missing_dimensions"
    name = "Images Missing Width or Height"
    category = IssueCategory.IMAGES
    default_severity = IssueSeverity.INFO
    description = (
        "Images lack explicit 'width' and/or 'height' HTML attributes. Modern browsers require "
        "dimensions to calculate aspect ratios and allocate layout space early, preventing Cumulative Layout Shift (CLS)."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is not None and meta.images:
                missing_dim_images = [
                    img for img in meta.images
                    if not img.get("width") or not img.get("height")
                ]
                if missing_dim_images:
                    count = len(missing_dim_images)
                    sample_sources = [
                        img.get("src") or img.get("raw_src") or "unknown"
                        for img in missing_dim_images[:10]
                    ]
                    findings.append(
                        Finding(
                            code=self.code,
                            category=self.category,
                            severity=self.default_severity,
                            message=f"Page contains {count} image(s) missing width or height attributes (CLS risk)",
                            page_id=page.id,
                            affected_url=page.url,
                            details={
                                "missing_dimensions_count": count,
                                "total_images": len(meta.images),
                                "sample_images": sample_sources,
                            },
                        )
                    )
        return findings
