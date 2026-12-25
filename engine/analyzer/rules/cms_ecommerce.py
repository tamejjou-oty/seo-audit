"""CMS and E-commerce technical SEO diagnostic rules.

Provides detection and validation for:
- Popular CMS and E-commerce platforms (WordPress, WooCommerce, Shopify, Magento, PrestaShop, OpenCart)
- E-commerce Product Schema (Product, Offers, Price, Availability)
- Category & Collection canonicalization
- Out-of-Stock product indexation
- Faceted navigation & filtering indexability conflicts
"""

from __future__ import annotations

import re
import urllib.parse
from typing import TYPE_CHECKING, Any

from engine.analyzer.base import BaseRule
from engine.analyzer.models import Finding, IssueCategory, IssueSeverity

if TYPE_CHECKING:
    from engine.analyzer.models import AuditAnalysisContext


def _flatten_entities(data: Any) -> list[dict[str, Any]]:
    """Flatten structured data objects, handling @graph, lists, and dicts."""
    entities: list[dict[str, Any]] = []
    if isinstance(data, dict):
        if "@graph" in data and isinstance(data["@graph"], list):
            for sub in data["@graph"]:
                entities.extend(_flatten_entities(sub))
        else:
            entities.append(data)
    elif isinstance(data, list):
        for item in data:
            entities.extend(_flatten_entities(item))
    return entities


_CATEGORY_PATH_PATTERN = re.compile(
    r"/(?:category|categories|collection|collections|catalog|shop|c)/",
    re.IGNORECASE,
)

_FACET_PARAM_PATTERN = re.compile(
    r"^(?:filter[_-]|color|colour|size|sort|order|price[_-]|p_min|p_max|brand|attr[_-])",
    re.IGNORECASE,
)


class CmsDetectionRule(BaseRule):
    """Detects CMS and E-commerce platform footprints across crawled pages."""

    code = "cms_detected"
    name = "CMS Platform Detected"
    category = IssueCategory.CMS_ECOMMERCE
    default_severity = IssueSeverity.INFO
    description = (
        "Identifies the content management and e-commerce platforms powering the website "
        "to enable tailored SEO recommendations."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        detected_platforms: dict[str, set[str]] = {}

        for page in context.html_pages:
            # Check response headers
            headers_lower = {k.lower(): v.lower() for k, v in page.headers.items()}
            server = headers_lower.get("server", "")

            # Check subresources
            subs = context.subresources_by_page_id.get(page.id, []) if page.id is not None else []
            sub_urls = " ".join(s.url.lower() for s in subs)

            # WordPress / WooCommerce
            if "wp-content" in sub_urls or "wp-includes" in sub_urls or "wp-json" in sub_urls:
                detected_platforms.setdefault("WordPress", set()).add(page.url)
            if "woocommerce" in sub_urls or "wc-ajax" in sub_urls:
                detected_platforms.setdefault("WooCommerce", set()).add(page.url)

            # Shopify
            if (
                "cdn.shopify.com" in sub_urls
                or "shopify" in server
                or "x-shopify-stage" in headers_lower
            ):
                detected_platforms.setdefault("Shopify", set()).add(page.url)

            # Magento
            if "frontend/magento" in sub_urls or "mage/cookies.js" in sub_urls:
                detected_platforms.setdefault("Magento", set()).add(page.url)

            # PrestaShop
            if "prestashop" in sub_urls or "modules/ps_" in sub_urls:
                detected_platforms.setdefault("PrestaShop", set()).add(page.url)

            # OpenCart
            if "catalog/view/theme" in sub_urls or "index.php?route=" in page.url:
                detected_platforms.setdefault("OpenCart", set()).add(page.url)

        findings: list[Finding] = []
        if detected_platforms:
            for platform, sample_urls in detected_platforms.items():
                first_url = next(iter(sample_urls))
                sample_page = context.pages_by_url.get(first_url)
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Platform identified: {platform} (detected across {len(sample_urls)} crawled page(s))",
                        page_id=sample_page.id if sample_page is not None else None,
                        affected_url=first_url,
                        details={
                            "platform": platform,
                            "matching_page_count": len(sample_urls),
                            "sample_urls": sorted(list(sample_urls))[:5],
                        },
                    )
                )

        return findings


class ProductSchemaValidationRule(BaseRule):
    """Validates presence and required properties of Schema.org Product entities."""

    code = "product_schema_missing_offers"
    name = "Product Schema Missing Offer or Price"
    category = IssueCategory.CMS_ECOMMERCE
    default_severity = IssueSeverity.WARNING
    description = (
        "Page defines a Schema.org Product entity but is missing Offer, price, or priceCurrency. "
        "Search engines require pricing and offer data to generate product rich snippets."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []

        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or not meta.structured_data:
                continue

            all_entities = _flatten_entities(meta.structured_data)
            for entity in all_entities:
                entity_type = entity.get("@type")
                types = [entity_type] if isinstance(entity_type, str) else (entity_type or [])
                if not any(t and str(t).lower() == "product" for t in types):
                    continue

                # Inspect offers
                offers = entity.get("offers")
                has_valid_offer = False
                missing_fields: list[str] = []

                if offers is None:
                    missing_fields.append("offers")
                else:
                    offer_list = offers if isinstance(offers, list) else [offers]
                    for off in offer_list:
                        if isinstance(off, dict):
                            price = off.get("price")
                            curr = off.get("priceCurrency")
                            if price is not None and curr:
                                has_valid_offer = True
                                break

                    if not has_valid_offer:
                        missing_fields.extend(["price", "priceCurrency"])

                if not has_valid_offer:
                    findings.append(
                        Finding(
                            code=self.code,
                            category=self.category,
                            severity=self.default_severity,
                            message=(
                                f"Product schema on {page.url} is missing required "
                                f"pricing details: {', '.join(missing_fields)}"
                            ),
                            page_id=page.id,
                            affected_url=page.url,
                            details={
                                "product_name": entity.get("name"),
                                "missing_fields": missing_fields,
                            },
                        )
                    )
                    break

        return findings


class CategoryCanonicalRule(BaseRule):
    """Flags e-commerce category or catalog pages with missing or self-conflicting canonical tags."""

    code = "category_canonical_missing"
    name = "Category Page Missing Canonical Tag"
    category = IssueCategory.CMS_ECOMMERCE
    default_severity = IssueSeverity.WARNING
    description = (
        "Category or collection landing page lacks a canonical URL. "
        "Category pages are vulnerable to duplicate content from pagination, sorting, and faceted filters."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []

        for page in context.html_pages:
            if not _CATEGORY_PATH_PATTERN.search(page.url):
                continue

            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None:
                continue

            # Skip explicitly noindexed pages
            if "noindex" in {d.strip().lower() for d in meta.robots_directives}:
                continue

            if not meta.canonical_url:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Category landing page lacks a canonical URL: {page.url}",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"path": page.url},
                    )
                )

        return findings


class ProductOutOfStockRule(BaseRule):
    """Flags indexable product pages where Schema availability indicates item is out of stock."""

    code = "product_out_of_stock_indexable"
    name = "Indexable Out-of-Stock Product"
    category = IssueCategory.CMS_ECOMMERCE
    default_severity = IssueSeverity.INFO
    description = (
        "Product page is indexable but structured data indicates the product is out of stock. "
        "Ensure the page features internal links to relevant alternative products or email restock alerts."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []

        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or not meta.structured_data:
                continue

            # Skip non-indexable
            if "noindex" in {d.strip().lower() for d in meta.robots_directives}:
                continue

            all_entities = _flatten_entities(meta.structured_data)
            for entity in all_entities:
                entity_type = entity.get("@type")
                types = [entity_type] if isinstance(entity_type, str) else (entity_type or [])
                if not any(t and str(t).lower() == "product" for t in types):
                    continue

                offers = entity.get("offers")
                if offers:
                    offer_list = offers if isinstance(offers, list) else [offers]
                    for off in offer_list:
                        if isinstance(off, dict):
                            avail = str(off.get("availability", "")).lower()
                            if "outofstock" in avail or "discontinued" in avail:
                                findings.append(
                                    Finding(
                                        code=self.code,
                                        category=self.category,
                                        severity=self.default_severity,
                                        message=f"Out of stock product page is actively indexed: {page.url}",
                                        page_id=page.id,
                                        affected_url=page.url,
                                        details={
                                            "product_name": entity.get("name"),
                                            "availability": off.get("availability"),
                                        },
                                    )
                                )
                                break

        return findings


class FacetedNavigationRule(BaseRule):
    """Flags indexable pages with faceted filter query parameters without canonical or noindex."""

    code = "faceted_navigation_unrestricted"
    name = "Unrestricted Faceted Navigation"
    category = IssueCategory.CMS_ECOMMERCE
    default_severity = IssueSeverity.WARNING
    description = (
        "Page contains faceted navigation/filter query parameters but is indexable without "
        "canonicalizing to the base category, leading to index bloat and crawl budget exhaustion."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []

        for page in context.html_pages:
            parsed = urllib.parse.urlsplit(page.url)
            if not parsed.query:
                continue

            # Check if query contains faceted filtering keys
            query_keys = [k for k, _ in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)]
            has_facet_param = any(_FACET_PARAM_PATTERN.search(k) for k in query_keys)
            if not has_facet_param:
                continue

            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None:
                continue

            # If noindexed via meta robots or HTTP X-Robots-Tag, it's already properly restricted
            meta_directives = {d.strip().lower() for d in meta.robots_directives}
            if "noindex" in meta_directives or "none" in meta_directives:
                continue

            x_robots_noindex = False
            for hk, hv in page.headers.items():
                if hk.lower() == "x-robots-tag":
                    hv_low = str(hv).lower()
                    if "noindex" in hv_low or "none" in hv_low:
                        x_robots_noindex = True
                        break
            if x_robots_noindex:
                continue

            # If canonical points to the clean base category (without faceted params), it's restricted
            clean_base_url = urllib.parse.urlunsplit(
                (parsed.scheme, parsed.netloc, parsed.path, "", "")
            )
            canonical = (meta.canonical_url or "").strip()
            canonical_resolved = urllib.parse.urljoin(page.url, canonical) if canonical else ""
            canonical_clean = urllib.parse.urlsplit(canonical_resolved)

            # If canonical is missing, points to the same faceted URL, or still contains query params, flag issue
            if not canonical or canonical_resolved == page.url or canonical_clean.query:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=(
                            f"Faceted filter URL is indexable without canonicalizing to base category: {page.url}"
                        ),
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "url": page.url,
                            "recommended_canonical": clean_base_url,
                            "current_canonical": canonical or None,
                        },
                    )
                )

        return findings


__all__ = [
    "CategoryCanonicalRule",
    "CmsDetectionRule",
    "FacetedNavigationRule",
    "ProductOutOfStockRule",
    "ProductSchemaValidationRule",
]
