"""Unit tests for newly added SEO rules:
- Structured Data (JSON-LD syntax, missing required, duplicate entities, missing schema)
- International SEO (invalid hreflang, missing x-default, non-reciprocal, non-indexable target)
- Canonicalization (relative canonical, points to redirect, points to error, points to homepage)
- Soft 404 and Trailing Slash Inconsistency
- Empty Headings, Low Text-to-HTML Ratio
- Generic Anchor Text, Deep Click Depth
- Oversized Images, Missing Favicon, Missing Web App Manifest
"""

from __future__ import annotations

from typing import Any

import pytest

from engine.analyzer.models import AuditAnalysisContext, IssueCategory, IssueSeverity
from engine.analyzer.rules.content import EmptyHeadingRule, LowTextRatioRule
from engine.analyzer.rules.images import (
    ImageOversizedRule,
    MissingFaviconRule,
    MissingWebManifestRule,
)
from engine.analyzer.rules.indexability import (
    CanonicalPointsToErrorRule,
    CanonicalPointsToHomepageRule,
    CanonicalPointsToRedirectRule,
    CanonicalRelativeRule,
    Soft404Rule,
    TrailingSlashInconsistentRule,
)
from engine.analyzer.rules.international import (
    HreflangInvalidRule,
    HreflangMissingXDefaultRule,
    HreflangNonReciprocalRule,
    HreflangTargetNonIndexableRule,
)
from engine.analyzer.rules.links_http import DeepClickDepthRule, GenericAnchorTextRule
from engine.analyzer.rules.structured_data import (
    JsonLdSyntaxErrorRule,
    SchemaDuplicateEntitiesRule,
    SchemaMissingRequiredRule,
    StructuredDataMissingRule,
)
from engine.storage.models import (
    LinkRecord,
    PageRecord,
    PageSeoMetadata,
    SubresourceRecord,
)


def _make_page(
    page_id: int,
    url: str,
    status_code: int = 200,
    depth: int = 1,
    is_html: bool = True,
    success: bool = True,
    is_redirect: bool = False,
    final_url: str | None = None,
    content_length: int = 5000,
    error_type: str | None = None,
    redirect_count: int = 0,
    redirect_history: list[dict[str, Any]] | None = None,
    error: str | None = None,
) -> PageRecord:
    return PageRecord(
        id=page_id,
        audit_run_id="run1",
        url=url,
        final_url=final_url or url,
        status_code=status_code,
        depth=depth,
        is_html=is_html,
        success=success,
        is_redirect=is_redirect,
        redirect_count=redirect_count,
        redirect_history=redirect_history or [],
        content_length=content_length,
        error_type=error_type,
        error=error,
    )


# -----------------------------------------------------------------------------
# Structured Data Tests
# -----------------------------------------------------------------------------


def test_json_ld_syntax_error_rule() -> None:
    page = _make_page(1, "https://example.com/bad-json")
    meta = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        structured_data_errors=["JSON-LD syntax error: Expecting property name enclosed in double quotes"],
    )
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[page], metadata_by_page_id={1: meta})
    findings = JsonLdSyntaxErrorRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "json_ld_syntax_error"
    assert findings[0].severity == IssueSeverity.CRITICAL


def test_structured_data_missing_rule() -> None:
    page = _make_page(1, "https://example.com", depth=0)
    meta = PageSeoMetadata(page_id=1, audit_run_id="run1")
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[page], metadata_by_page_id={1: meta})
    findings = StructuredDataMissingRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "structured_data_missing"


def test_schema_missing_required_rule() -> None:
    page = _make_page(1, "https://example.com/product")
    meta = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        structured_data=[{
            "@type": "Product",
            # missing "name" and "offers" / "price"
            "description": "A pair of shoes",
        }],
    )
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[page], metadata_by_page_id={1: meta})
    findings = SchemaMissingRequiredRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "schema_missing_required"


def test_schema_duplicate_entities_rule() -> None:
    page = _make_page(1, "https://example.com/about")
    meta = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        structured_data=[
            {"@type": "Organization", "name": "Company A"},
            {"@type": "Organization", "name": "Company B"},
        ],
    )
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[page], metadata_by_page_id={1: meta})
    findings = SchemaDuplicateEntitiesRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "schema_duplicate_entities"


# -----------------------------------------------------------------------------
# International SEO Tests
# -----------------------------------------------------------------------------


def test_hreflang_invalid_rule() -> None:
    page = _make_page(1, "https://example.com/page")
    meta = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        hreflangs=[
            {"lang": "en_US", "href": "https://example.com/en-us"},  # underscore invalid
            {"lang": "fr-FR", "href": "https://example.com/fr"},
        ],
    )
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[page], metadata_by_page_id={1: meta})
    findings = HreflangInvalidRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "hreflang_invalid"
    assert "en_US" in findings[0].details["invalid_codes"]


def test_hreflang_missing_x_default_rule() -> None:
    page = _make_page(1, "https://example.com/page")
    meta = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        hreflangs=[
            {"lang": "en", "href": "https://example.com/en"},
            {"lang": "fr", "href": "https://example.com/fr"},
        ],
    )
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[page], metadata_by_page_id={1: meta})
    findings = HreflangMissingXDefaultRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "hreflang_missing_x_default"


def test_hreflang_non_reciprocal_rule() -> None:
    p1 = _make_page(1, "https://example.com/en")
    p2 = _make_page(2, "https://example.com/fr")
    meta1 = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        hreflangs=[{"lang": "fr", "href": "https://example.com/fr"}],
    )
    meta2 = PageSeoMetadata(
        page_id=2,
        audit_run_id="run1",
        hreflangs=[],  # does NOT link back to /en
    )
    ctx = AuditAnalysisContext(
        audit_run_id="run1",
        pages=[p1, p2],
        metadata_by_page_id={1: meta1, 2: meta2},
    )
    findings = HreflangNonReciprocalRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "hreflang_non_reciprocal"


def test_hreflang_target_non_indexable_rule() -> None:
    p1 = _make_page(1, "https://example.com/en")
    p2 = _make_page(2, "https://example.com/fr", status_code=404, success=False)
    meta1 = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        hreflangs=[{"lang": "fr", "href": "https://example.com/fr"}],
    )
    ctx = AuditAnalysisContext(
        audit_run_id="run1",
        pages=[p1, p2],
        metadata_by_page_id={1: meta1},
    )
    findings = HreflangTargetNonIndexableRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "hreflang_target_non_indexable"


# -----------------------------------------------------------------------------
# Canonicalization & Indexability Tests
# -----------------------------------------------------------------------------


def test_canonical_relative_rule() -> None:
    page = _make_page(1, "https://example.com/about")
    meta = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        canonical_url="https://example.com/about",
        raw_canonical_urls=["/about"],
    )
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[page], metadata_by_page_id={1: meta})
    findings = CanonicalRelativeRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "canonical_relative"


def test_canonical_points_to_redirect_rule() -> None:
    p1 = _make_page(1, "https://example.com/page-a")
    p2 = _make_page(2, "https://example.com/page-b", status_code=301, is_redirect=True, final_url="https://example.com/page-c")
    meta1 = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        canonical_url="https://example.com/page-b",
    )
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[p1, p2], metadata_by_page_id={1: meta1})
    findings = CanonicalPointsToRedirectRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "canonical_points_to_redirect"


def test_canonical_points_to_redirect_uses_redirect_history_status() -> None:
    p1 = _make_page(1, "https://example.com/page-a")
    p2 = _make_page(
        2,
        "https://example.com/page-b",
        status_code=200,
        is_redirect=True,
        redirect_count=1,
        final_url="https://example.com/page-c",
        redirect_history=[
            {
                "url": "https://example.com/page-b",
                "status_code": 301,
                "target_url": "https://example.com/page-c",
            }
        ],
    )
    meta1 = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        canonical_url="https://example.com/page-b",
    )
    ctx = AuditAnalysisContext(
        audit_run_id="run1", pages=[p1, p2], metadata_by_page_id={1: meta1}
    )

    findings = CanonicalPointsToRedirectRule().analyze(ctx)

    assert len(findings) == 1
    assert findings[0].code == "canonical_points_to_redirect"
    assert "HTTP 301" in findings[0].message
    assert findings[0].details["redirect_status"] == 301
    assert findings[0].details["target_status"] == 301
    assert findings[0].details["final_status"] == 200
    assert CanonicalPointsToErrorRule().analyze(ctx) == []


def test_canonical_redirect_to_error_is_reported_only_as_error() -> None:
    p1 = _make_page(1, "https://example.com/page-a")
    p2 = _make_page(
        2,
        "https://example.com/page-b",
        status_code=404,
        success=False,
        is_redirect=True,
        redirect_count=1,
        final_url="https://example.com/missing",
        redirect_history=[
            {
                "url": "https://example.com/page-b",
                "status_code": 302,
                "target_url": "https://example.com/missing",
            }
        ],
        error="HTTP 404: Not Found",
    )
    meta1 = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        canonical_url="https://example.com/page-b",
    )
    ctx = AuditAnalysisContext(
        audit_run_id="run1", pages=[p1, p2], metadata_by_page_id={1: meta1}
    )

    assert CanonicalPointsToRedirectRule().analyze(ctx) == []
    findings = CanonicalPointsToErrorRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "canonical_points_to_error"
    assert findings[0].details["target_status"] == 404
    assert findings[0].details["redirect_status"] == 302
    assert findings[0].details["final_url"] == "https://example.com/missing"


def test_canonical_points_to_error_rule() -> None:
    p1 = _make_page(1, "https://example.com/page-a")
    p2 = _make_page(2, "https://example.com/page-404", status_code=404, success=False)
    meta1 = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        canonical_url="https://example.com/page-404",
    )
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[p1, p2], metadata_by_page_id={1: meta1})
    findings = CanonicalPointsToErrorRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "canonical_points_to_error"


def test_canonical_points_to_error_ignores_robots_blocked_target() -> None:
    p1 = _make_page(1, "https://example.com/page-a")
    p2 = _make_page(
        2,
        "https://example.com/blocked",
        status_code=None,
        success=False,
        error_type="RobotsDisallowed",
    )
    meta1 = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        canonical_url="https://example.com/blocked",
    )
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[p1, p2], metadata_by_page_id={1: meta1})

    assert CanonicalPointsToErrorRule().analyze(ctx) == []


def test_canonical_points_to_homepage_rule() -> None:
    p1 = _make_page(1, "https://example.com/deep/article", depth=2)
    meta1 = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        canonical_url="https://example.com/",
    )
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[p1], metadata_by_page_id={1: meta1})
    findings = CanonicalPointsToHomepageRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "canonical_points_to_homepage"


def test_soft_404_rule() -> None:
    page = _make_page(1, "https://example.com/missing-item", status_code=200)
    meta = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        title="404 Not Found - My Store",
        word_count=15,
        text_content="Sorry, the page you requested was not found 404.",
    )
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[page], metadata_by_page_id={1: meta})
    findings = Soft404Rule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "soft_404"


def test_trailing_slash_inconsistent_rule() -> None:
    p1 = _make_page(1, "https://example.com/contact")
    p2 = _make_page(2, "https://example.com/contact/")
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[p1, p2])
    findings = TrailingSlashInconsistentRule().analyze(ctx)
    assert len(findings) == 2
    assert findings[0].code == "trailing_slash_inconsistent"


def test_trailing_slash_rule_does_not_flag_query_variants() -> None:
    p1 = _make_page(1, "https://example.com/shop/")
    p2 = _make_page(2, "https://example.com/shop/?sort=price")
    p3 = _make_page(3, "https://example.com/shop/?utm_source=chatgpt.com")
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[p1, p2, p3])

    assert TrailingSlashInconsistentRule().analyze(ctx) == []


def test_trailing_slash_rule_flags_same_query_slash_variants() -> None:
    p1 = _make_page(1, "https://example.com/shop/?sort=price")
    p2 = _make_page(2, "https://example.com/shop?sort=price")
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[p1, p2])

    findings = TrailingSlashInconsistentRule().analyze(ctx)

    assert len(findings) == 2
    assert {f.page_id for f in findings} == {1, 2}
    assert all(f.details["query"] == "sort=price" for f in findings)


def test_trailing_slash_rule_ignores_redirect_pairs() -> None:
    p1 = _make_page(1, "https://example.com/blog")
    p2 = _make_page(
        2,
        "https://example.com/blog/",
        final_url="https://example.com/blog",
        status_code=200,
        is_redirect=True,
        redirect_count=1,
        redirect_history=[
            {
                "url": "https://example.com/blog/",
                "status_code": 301,
                "target_url": "https://example.com/blog",
            }
        ],
    )
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[p1, p2])

    assert TrailingSlashInconsistentRule().analyze(ctx) == []


# -----------------------------------------------------------------------------
# Content & Headings Tests
# -----------------------------------------------------------------------------


def test_empty_heading_rule() -> None:
    page = _make_page(1, "https://example.com/empty-h")
    meta = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        headings=[
            {"level": 1, "text": "Valid Heading"},
            {"level": 2, "text": "   "},  # empty whitespace
        ],
    )
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[page], metadata_by_page_id={1: meta})
    findings = EmptyHeadingRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "empty_heading"


def test_low_text_ratio_rule() -> None:
    page = _make_page(1, "https://example.com/thin", content_length=50000)
    meta = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        html_byte_size=50000,
        word_count=20,
        text_content="Hello world from thin page.",
    )
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[page], metadata_by_page_id={1: meta})
    findings = LowTextRatioRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "low_text_ratio"


# -----------------------------------------------------------------------------
# Links & HTTP Tests
# -----------------------------------------------------------------------------


def test_generic_anchor_text_rule() -> None:
    p1 = _make_page(1, "https://example.com/source")
    link = LinkRecord(
        audit_run_id="run1",
        source_page_id=1,
        url="https://example.com/dest",
        raw_href="/dest",
        anchor_text="Click here",
        is_internal=True,
    )
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[p1], links=[link])
    findings = GenericAnchorTextRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "generic_anchor_text"


def test_deep_click_depth_rule() -> None:
    page = _make_page(1, "https://example.com/deep/page", depth=6)
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[page])
    findings = DeepClickDepthRule(max_depth=4).analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "deep_click_depth"


# -----------------------------------------------------------------------------
# Images & Assets Tests
# -----------------------------------------------------------------------------


def test_image_oversized_rule() -> None:
    page = _make_page(1, "https://example.com/gallery")
    meta = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        images=[
            {"src": "https://example.com/banner.jpg", "width": "4000", "height": "3000"}
        ],
    )
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[page], metadata_by_page_id={1: meta})
    findings = ImageOversizedRule(max_dimension=2560).analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "image_oversized"


def test_missing_favicon_rule() -> None:
    page = _make_page(1, "https://example.com/", depth=0)
    meta = PageSeoMetadata(page_id=1, audit_run_id="run1", favicon_url=None)
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[page], metadata_by_page_id={1: meta})
    findings = MissingFaviconRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "missing_favicon"


def test_missing_web_manifest_rule() -> None:
    page = _make_page(1, "https://example.com/", depth=0)
    meta = PageSeoMetadata(page_id=1, audit_run_id="run1", manifest_url=None)
    ctx = AuditAnalysisContext(audit_run_id="run1", pages=[page], metadata_by_page_id={1: meta})
    findings = MissingWebManifestRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].code == "missing_manifest"
