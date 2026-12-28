"""Deterministic unit tests for server, DNS, SSL, CDN, 404, resource diagnostics,
and exact Health Score formula regression.
"""

from __future__ import annotations

from types import SimpleNamespace

from engine.crawler.site_diagnostics import (
    _classify_spf_records,
    analyze_seed_page_resources,
    check_custom_404,
    check_security_headers,
    check_ssl_certificate,
    classify_minification,
    detect_analytics_tags,
    detect_cdn,
    detect_plaintext_emails_masked,
)
from engine.reports.data_loader import compute_template_adjusted_score
from engine.storage.models import IssueRecord


def test_security_headers_and_compression() -> None:
    res = check_security_headers(
        {
            "Strict-Transport-Security": "max-age=31536000",
            "Content-Encoding": "gzip",
            "X-Content-Type-Options": "nosniff",
        }
    )
    assert res["hsts_present"] is True
    assert res["content_encoding"] == "gzip"
    assert "x-content-type-options" in res["present"]
    assert "content-security-policy" in res["missing"]


def test_cdn_detection_confidence_levels() -> None:
    assert detect_cdn({"cf-ray": "12345-MAD"})["status"] == "confirmed"
    assert "Cloudflare" in detect_cdn({"cf-ray": "12345-MAD"})["providers"]
    assert detect_cdn({"content-type": "text/html"}, ["fonts.gstatic.com"], "example.com")["status"] == "likely"
    assert detect_cdn({"content-type": "text/html"}, ["example.com"], "example.com")["status"] == "not_detected"
    assert detect_cdn({}, [], "example.com")["status"] == "inconclusive"


def test_spf_classification_cases() -> None:
    assert _classify_spf_records("example.com", ["v=spf1 include:_spf.google.com ~all"])["status"] == "valid"
    assert _classify_spf_records("example.com", ["google-site-verification=abc"])["status"] == "missing"
    assert _classify_spf_records("example.com", ["v=spf1 ~all", "v=spf1 -all"])["status"] == "multiple"
    assert _classify_spf_records("example.com", ["v=spf1"])["status"] == "malformed"


def test_analytics_and_masked_email_detection() -> None:
    html = """
    <html><head>
      <script src="https://www.googletagmanager.com/gtag/js?id=G-TEST"></script>
      <script>var hidden = 'ignore@example.com';</script>
    </head><body>
      <img src="logo@2x.png" alt="Logo"/>
      <p>Contact us at support@example.org or support@example.org</p>
    </body></html>
    """
    tags = detect_analytics_tags(html)
    assert "Google Analytics" in tags
    emails = detect_plaintext_emails_masked(html)
    assert emails["count"] == 1
    assert "support@example.org" not in str(emails)


def test_minification_heuristic() -> None:
    assert classify_minification("a" * 300) == "likely_minified"
    assert classify_minification("\n".join(["const x = 1;"] * 25)) == "not_minified"
    assert classify_minification("var x=1;") == "unknown"


def test_seed_page_resource_analysis() -> None:
    html = """
    <html><head>
      <link rel="stylesheet" href="/static/app.css"/>
      <link rel="preload" as="font" href="https://fonts.gstatic.com/font.woff2"/>
      <script src="/static/app.js"></script>
      <script src="https://www.googletagmanager.com/gtm.js"></script>
    </head><body>
      <center><font>Old</font></center>
      <img src="/img/hero.webp" alt="Hero"/>
    </body></html>
    """
    res = analyze_seed_page_resources("https://example.com/fr", html, {"Content-Encoding": "br"})
    assert res["content_encoding"] == "br"
    assert res["dom_element_count"] >= 9
    assert res["deprecated_tags"]["center"] == 1
    assert res["deprecated_tags"]["font"] == 1
    assert res["requests_by_type"]["javascript"] == 2
    assert res["requests_by_type"]["css"] == 1
    assert res["requests_by_type"]["images"] == 1
    assert res["requests_by_type"]["fonts"] == 1
    assert res["third_party_requests"] == 2


def test_custom_404_patterns() -> None:
    class MockClient:
        def __init__(self, resp):
            self.resp = resp
        def get(self, url):
            return self.resp

    direct_404 = check_custom_404(
        "https://example.com/fr",
        MockClient(SimpleNamespace(status_code=404, final_url="https://example.com/x", redirect_history=[], headers={})),
    )
    assert direct_404["status"] == "proper_404"

    redir_404 = check_custom_404(
        "https://example.com/fr",
        MockClient(
            SimpleNamespace(
                status_code=404,
                final_url="https://example.com/fr/x",
                redirect_history=[{"url": "https://example.com/x", "status_code": 307, "target_url": "https://example.com/fr/x"}],
                headers={},
            )
        ),
    )
    assert redir_404["status"] == "redirect_to_404"
    assert redir_404["initial_status"] == 307
    assert redir_404["final_status"] == 404

    soft_200 = check_custom_404(
        "https://example.com/fr",
        MockClient(SimpleNamespace(status_code=200, final_url="https://example.com/fr", redirect_history=[], headers={})),
    )
    assert soft_200["status"] == "soft_404_200"


def test_ssl_not_applicable_for_localhost() -> None:
    assert check_ssl_certificate("localhost")["status"] == "not_applicable"


def test_health_score_matches_exact_deduplicated_math() -> None:
    # Reproduce exact sample-site 60-page warning mix (107 scored unique canonical hits + 3 title_too_short notice = 85.7)
    issues: list[IssueRecord] = []
    specs = [
        ("aria_reference_missing_id", "accessibility", "warning", 3),
        ("h1_missing", "content", "warning", 18),
        ("hreflang_non_reciprocal", "international", "warning", 3),
        ("image_heavy_file", "images", "warning", 1),
        ("meta_description_duplicate", "content", "warning", 30),
        ("sitemap_missing_indexable_page", "indexability", "warning", 6),
        ("thin_content", "content", "warning", 16),
        ("title_duplicate", "content", "warning", 30),
        ("title_too_short", "content", "warning", 3),  # In _NOTICE_LEVEL_RULES -> weight 0.0
    ]
    pid = 1
    for code, cat, sev, count in specs:
        for i in range(count):
            issues.append(
                IssueRecord(
                    id=pid,
                    audit_run_id="r1",
                    page_id=i + 1,
                    code=code,
                    category=cat,
                    severity=sev,
                    message=code,
                )
            )
            pid += 1
    score = compute_template_adjusted_score(issues, total_pages=60)
    assert score == 85.7
