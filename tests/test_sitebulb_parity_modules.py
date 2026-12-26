"""Unit tests for Sitebulb-parity public diagnostic modules."""

from __future__ import annotations

from engine.crawler.link_location import classify_links_in_html
from engine.crawler.sitebulb_parity import (
    analyze_cookies_and_consent,
    analyze_performance_diagnostics,
    analyze_security_depth,
    detect_tech_stack,
)


def test_link_location_classification() -> None:
    html = """
    <html><body>
      <header>
        <a href="/">Logo</a>
        <nav><a href="/doctors">Doctors</a></nav>
      </header>
      <main>
        <article><a href="/blog/seo">SEO Guide</a></article>
      </main>
      <aside><a href="/promo">Sidebar Promo</a></aside>
      <footer><a href="/privacy">Privacy</a></footer>
    </body></html>
    """
    res = classify_links_in_html(html)
    assert res["total_links"] == 5
    assert res["by_location"]["header"] == 1
    assert res["by_location"]["nav"] == 1
    assert res["by_location"]["main"] == 1
    assert res["by_location"]["aside"] == 1
    assert res["by_location"]["footer"] == 1
    by_href = {x["href"]: x["location"] for x in res["links"]}
    assert by_href["/doctors"] == "nav"
    assert by_href["/blog/seo"] == "main"


def test_security_depth_sri_and_headers() -> None:
    html = """
    <script src="https://cdn.other.com/lib.js"></script>
    <link rel="stylesheet" href="https://cdn.other.com/a.css" />
    <script src="https://example.com/local.js"></script>
    """
    headers = {"Server": "nginx/1.24.0", "X-Powered-By": "PHP/8.2"}
    res = analyze_security_depth("https://example.com/", html, headers)
    assert len(res["scripts_missing_sri"]) == 1
    assert len(res["styles_missing_sri"]) == 1
    codes = {f["code"] for f in res["findings"]}
    assert "leaks_server_version" in codes
    assert "missing_hsts" in codes
    assert "missing_csp" in codes
    assert "external_scripts_missing_sri" in codes
    assert "external_styles_missing_sri" in codes


def test_tech_stack_detection_with_confidence() -> None:
    html = '<script src="/_next/static/app.js"></script><script type="application/ld+json">{}</script>'
    headers = {"Server": "cloudflare", "X-Vercel-Id": "fra1::abc"}
    tech = detect_tech_stack(html, headers)
    names = {t["name"] for t in tech}
    assert "Next.js" in names
    assert "JSON-LD Schema" in names
    assert "Cloudflare" in names
    assert "Vercel" in names


def test_cookie_and_consent_diagnostics() -> None:
    html = '<div class="cookie-consent">Accept cookies</div>'
    headers = {"Set-Cookie": "sid=abc123; Path=/; Secure; HttpOnly; SameSite=Lax"}
    res = analyze_cookies_and_consent(html, headers)
    assert res["cookie_count"] == 1
    assert res["cookies"][0]["secure"] is True
    assert res["cookies"][0]["http_only"] is True
    assert res["cookies"][0]["same_site"] == "Lax"
    assert res["consent_banner_detected"] is True
    assert "not legal compliance" in res["note"]


def test_performance_diagnostics_honest_no_fake_cwv() -> None:
    html = (
        '<script src="/blocking.js"></script>'
        '<img src="/a.jpg"><img src="/b.png"><img src="/c.jpg">'
        '<img src="/d.webp" loading="lazy">'
    )
    headers = {"Content-Encoding": "br", "Cache-Control": "public, max-age=3600"}
    res = analyze_performance_diagnostics(html, headers)
    assert res["cwv_field_metrics"] == "unavailable"
    assert res["images_total"] == 4
    assert res["images_non_modern_format"] == 3
    assert res["images_lazy_load_candidates"] == 1
    assert res["render_blocking_scripts"] == 1
    assert res["compressed"] is True
    assert res["has_cache_control"] is True
