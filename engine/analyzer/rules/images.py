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


class ImageOversizedRule(BaseRule):
    """Flags images with excessively large declared HTML dimensions (> 2560px)."""

    code = "image_oversized"
    name = "Oversized Image Dimensions"
    category = IssueCategory.IMAGES
    default_severity = IssueSeverity.WARNING
    description = (
        "Image specifies HTML width or height dimensions exceeding 2560px. Unnecessarily large images "
        "waste user bandwidth and slow down page load times."
    )

    def __init__(self, max_dimension: int = 2560) -> None:
        self.max_dimension = max_dimension

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or not meta.images:
                continue

            oversized: list[dict[str, str]] = []
            for img in meta.images:
                w_str = img.get("width")
                h_str = img.get("height")
                try:
                    w = int(w_str) if w_str and w_str.isdigit() else 0
                    h = int(h_str) if h_str and h_str.isdigit() else 0
                    if w > self.max_dimension or h > self.max_dimension:
                        oversized.append({
                            "src": img.get("src") or img.get("raw_src") or "",
                            "dimensions": f"{w}x{h}",
                        })
                except (ValueError, TypeError):
                    continue

            if oversized:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page references {len(oversized)} oversized image(s) exceeding {self.max_dimension}px",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"oversized_images": oversized},
                    )
                )
        return findings


class MissingFaviconRule(BaseRule):
    """Flags key landing pages that lack a favicon link tag."""

    code = "missing_favicon"
    name = "Missing Favicon"
    category = IssueCategory.IMAGES
    default_severity = IssueSeverity.INFO
    description = (
        "Page does not declare a favicon link tag (<link rel='icon'>). "
        "Favicons improve brand recognition in browser tabs, bookmarks, and mobile search snippets."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        from urllib.parse import urlsplit

        # Detect any origins where an implicit /favicon.ico was crawled successfully
        origins_with_root_favicon: set[str] = set()
        for candidate in context.pages:
            if not (candidate.success and candidate.status_code == 200):
                continue
            parsed = urlsplit(candidate.final_url or candidate.url)
            if parsed.path.lower() == "/favicon.ico":
                origins_with_root_favicon.add(f"{parsed.scheme.lower()}://{parsed.netloc.lower()}")

        findings: list[Finding] = []
        for page in context.html_pages:
            if page.depth > 1 or not (page.success and page.status_code == 200 and not page.is_redirect):
                continue
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None:
                continue

            # Check meta.favicon_url, subresources, or crawled implicit /favicon.ico
            has_fav = bool(meta.favicon_url)
            if not has_fav and page.id is not None:
                subresources = context.subresources_by_page_id.get(page.id, [])
                has_fav = any(s.resource_type == "icon" for s in subresources)
            if not has_fav:
                parsed_page = urlsplit(page.final_url or page.url)
                origin = f"{parsed_page.scheme.lower()}://{parsed_page.netloc.lower()}"
                has_fav = origin in origins_with_root_favicon

            if not has_fav:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Page is missing a favicon declaration (<link rel='icon'>)",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"depth": page.depth},
                    )
                )
        return findings


class MissingWebManifestRule(BaseRule):
    """Flags key landing pages that lack a Web App Manifest tag."""

    code = "missing_manifest"
    name = "Missing Web App Manifest"
    category = IssueCategory.IMAGES
    default_severity = IssueSeverity.INFO
    description = (
        "Page does not declare a Web App Manifest (<link rel='manifest'>). "
        "A web manifest is recommended for modern web apps and progressive web app (PWA) readiness."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            if page.depth > 1 or not (page.success and page.status_code == 200 and not page.is_redirect):
                continue
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None:
                continue

            # Check meta.manifest_url or subresources
            has_manifest = bool(meta.manifest_url)
            if not has_manifest and page.id is not None:
                subresources = context.subresources_by_page_id.get(page.id, [])
                has_manifest = any(s.resource_type == "manifest" for s in subresources)

            if not has_manifest:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Page is missing a Web App Manifest declaration (<link rel='manifest'>)",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"depth": page.depth},
                    )
                )
        return findings
