"""Unit tests for CMS and E-commerce diagnostic rules."""

from __future__ import annotations

import pytest

from engine.analyzer.models import AuditAnalysisContext, IssueCategory, IssueSeverity
from engine.analyzer.rules.cms_ecommerce import (
    CategoryCanonicalRule,
    CmsDetectionRule,
    FacetedNavigationRule,
    ProductOutOfStockRule,
    ProductSchemaValidationRule,
)
from engine.storage.models import PageRecord, PageSeoMetadata, SubresourceRecord


def test_cms_detection_wordpress_and_woocommerce() -> None:
    page = PageRecord(
        id=1,
        audit_run_id="run-1",
        url="https://example.com/",
        final_url="https://example.com/",
        status_code=200,
        is_html=True,
        success=True,
        headers={"server": "nginx"},
    )
    subresources = [
        SubresourceRecord(
            audit_run_id="run-1",
            page_id=1,
            url="https://example.com/wp-content/themes/store/style.css",
            raw_url="/wp-content/themes/store/style.css",
            tag="link",
            attribute="href",
            resource_type="stylesheet",
            content_class="passive",
        ),
        SubresourceRecord(
            audit_run_id="run-1",
            page_id=1,
            url="https://example.com/wp-content/plugins/woocommerce/assets/js/frontend/woocommerce.min.js",
            raw_url="/wp-content/plugins/woocommerce/assets/js/frontend/woocommerce.min.js",
            tag="script",
            attribute="src",
            resource_type="script",
            content_class="active",
        ),
    ]

    context = AuditAnalysisContext(
        audit_run_id="run-1",
        pages=[page],
        subresources=subresources,
    )

    rule = CmsDetectionRule()
    findings = rule.analyze(context)

    assert len(findings) == 2
    platforms = {f.details["platform"] for f in findings}
    assert "WordPress" in platforms
    assert "WooCommerce" in platforms


def test_product_schema_validation_rule() -> None:
    page = PageRecord(
        id=1,
        audit_run_id="run-1",
        url="https://example.com/product/laptop",
        final_url="https://example.com/product/laptop",
        status_code=200,
        is_html=True,
        success=True,
    )
    # Product without offers/price
    meta = PageSeoMetadata(
        page_id=1,
        audit_run_id="run-1",
        structured_data=[
            {
                "@context": "https://schema.org",
                "@type": "Product",
                "name": "Gaming Laptop",
                "description": "High performance laptop",
            }
        ],
    )

    context = AuditAnalysisContext(
        audit_run_id="run-1",
        pages=[page],
        metadata_by_page_id={1: meta},
    )

    rule = ProductSchemaValidationRule()
    findings = rule.analyze(context)

    assert len(findings) == 1
    assert findings[0].code == "product_schema_missing_offers"
    assert "offers" in findings[0].details["missing_fields"]


def test_category_canonical_rule() -> None:
    page = PageRecord(
        id=1,
        audit_run_id="run-1",
        url="https://example.com/category/laptops/",
        final_url="https://example.com/category/laptops/",
        status_code=200,
        is_html=True,
        success=True,
    )
    # Missing canonical on category page
    meta = PageSeoMetadata(
        page_id=1,
        audit_run_id="run-1",
        canonical_url=None,
    )

    context = AuditAnalysisContext(
        audit_run_id="run-1",
        pages=[page],
        metadata_by_page_id={1: meta},
    )

    rule = CategoryCanonicalRule()
    findings = rule.analyze(context)

    assert len(findings) == 1
    assert findings[0].code == "category_canonical_missing"


def test_product_out_of_stock_rule() -> None:
    page = PageRecord(
        id=1,
        audit_run_id="run-1",
        url="https://example.com/product/phone",
        final_url="https://example.com/product/phone",
        status_code=200,
        is_html=True,
        success=True,
    )
    meta = PageSeoMetadata(
        page_id=1,
        audit_run_id="run-1",
        structured_data=[
            {
                "@context": "https://schema.org",
                "@type": "Product",
                "name": "Smartphone",
                "offers": {
                    "@type": "Offer",
                    "price": "599",
                    "priceCurrency": "USD",
                    "availability": "https://schema.org/OutOfStock",
                },
            }
        ],
    )

    context = AuditAnalysisContext(
        audit_run_id="run-1",
        pages=[page],
        metadata_by_page_id={1: meta},
    )

    rule = ProductOutOfStockRule()
    findings = rule.analyze(context)

    assert len(findings) == 1
    assert findings[0].code == "product_out_of_stock_indexable"


def test_faceted_navigation_rule() -> None:
    page = PageRecord(
        id=1,
        audit_run_id="run-1",
        url="https://example.com/shop?filter_color=black&sort=price_asc",
        final_url="https://example.com/shop?filter_color=black&sort=price_asc",
        status_code=200,
        is_html=True,
        success=True,
    )
    # Self-canonicalizing faceted URL (no canonical pointing to base /shop)
    meta = PageSeoMetadata(
        page_id=1,
        audit_run_id="run-1",
        canonical_url="https://example.com/shop?filter_color=black&sort=price_asc",
    )

    context = AuditAnalysisContext(
        audit_run_id="run-1",
        pages=[page],
        metadata_by_page_id={1: meta},
    )

    rule = FacetedNavigationRule()
    findings = rule.analyze(context)

    assert len(findings) == 1
    assert findings[0].code == "faceted_navigation_unrestricted"
    assert findings[0].details["recommended_canonical"] == "https://example.com/shop"


def test_faceted_navigation_respects_x_robots_tag_and_relative_canonical() -> None:
    page_xrobots = PageRecord(
        id=1,
        audit_run_id="run-1",
        url="https://example.com/shop?sort=price_desc",
        final_url="https://example.com/shop?sort=price_desc",
        status_code=200,
        is_html=True,
        success=True,
        headers={"X-Robots-Tag": "noindex, follow"},
    )
    meta_xrobots = PageSeoMetadata(
        page_id=1,
        audit_run_id="run-1",
        canonical_url="https://example.com/shop?sort=price_desc",
    )
    page_rel_canon = PageRecord(
        id=2,
        audit_run_id="run-1",
        url="https://example.com/shop?filter_brand=acme",
        final_url="https://example.com/shop?filter_brand=acme",
        status_code=200,
        is_html=True,
        success=True,
    )
    meta_rel_canon = PageSeoMetadata(
        page_id=2,
        audit_run_id="run-1",
        canonical_url="/shop",
    )

    context = AuditAnalysisContext(
        audit_run_id="run-1",
        pages=[page_xrobots, page_rel_canon],
        metadata_by_page_id={1: meta_xrobots, 2: meta_rel_canon},
    )
    findings = FacetedNavigationRule().analyze(context)
    assert findings == []


def test_faceted_navigation_respects_meta_none_directive() -> None:
    page = PageRecord(
        id=1,
        audit_run_id="run-1",
        url="https://example.com/shop?filter_size=xl",
        final_url="https://example.com/shop?filter_size=xl",
        status_code=200,
        is_html=True,
        success=True,
    )
    meta = PageSeoMetadata(
        page_id=1,
        audit_run_id="run-1",
        robots_directives=["none"],
    )
    context = AuditAnalysisContext(
        audit_run_id="run-1",
        pages=[page],
        metadata_by_page_id={1: meta},
    )
    findings = FacetedNavigationRule().analyze(context)
    assert findings == []
