"""Regression tests for Arabic/RTL PDF rendering and rich Developer PDF evidence."""

from __future__ import annotations

from engine.reports.bidi import ensure_unicode_fonts, has_arabic, shape_bidi_text
from engine.reports.knowledge_base import extract_evidence


def test_bidi_font_and_shaping_preserves_urls_and_latin() -> None:
    reg, bold = ensure_unicode_fonts()
    assert reg and bold
    assert not has_arabic("Hello world https://example-services.test/fr/doctors")
    assert has_arabic("مرحباً بكم في SAMPLE_BRAND")

    # Pure ASCII/French stays completely untouched
    plain = "SAMPLE_BRAND | Services de santé au Maroc https://example-services.test/fr"
    assert shape_bidi_text(plain) == plain

    # Arabic + URL: URL remains intact in LTR order
    mixed = "انظر https://example-services.test/ar/ambulance للمزيد"
    shaped = shape_bidi_text(mixed)
    assert "https://example-services.test/ar/ambulance" in shaped
    assert shaped != mixed  # Reshaped/reordered Arabic glyphs

    # Arabic-only anchor text is reshaped without crashing
    anchor = shape_bidi_text("تسجيل الدخول")
    assert anchor and len(anchor) > 0


def test_extract_evidence_populates_real_details() -> None:
    m, e, c = extract_evidence({
        "meta_description": "Consultez les services de santé SAMPLE_BRAND.",
        "duplicate_count": 6,
    })
    assert "6 pages share" == m
    assert "Consultez les services" in c

    m2, e2, c2 = extract_evidence({
        "count": 1,
        "missing_refs": [{"attribute": "aria-controls", "missing_id": "nurse-services-view"}],
    })
    assert "1 missing ID" in m2
    assert 'aria-controls="nurse-services-view"' in c2

    m3, e3, c3 = extract_evidence({
        "target_url": "https://example-services.test/login",
        "redirect_status": 307,
        "final_status": 200,
        "final_url": "https://example-services.test/fr/login",
        "anchor_text": "تسجيل الدخول",
    })
    assert m3 == "HTTP 307 -> 200"
    assert "تسجيل الدخول" in c3

    m4, e4, c4 = extract_evidence({
        "image_url": "https://maps.googleapis.com/maps/api/js/StaticMapService",
        "status_code": 403,
        "is_third_party": True,
    })
    assert m4 == "HTTP 403"
    assert "verify manually in browser" in c4
