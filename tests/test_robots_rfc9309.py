"""Regression tests for RFC 9309 robots.txt longest-match precedence."""

from __future__ import annotations

from engine.crawler.crawler import Crawler
from engine.crawler.robots import evaluate_robots_rule


def test_allow_root_does_not_override_more_specific_disallow() -> None:
    robots = (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /api/\n"
    )
    allowed, matched = evaluate_robots_rule(
        robots,
        "SEOAuditBot",
        "https://www.zullad.com/api/ebooks/cover/portefeuille-de-zullad",
    )
    assert allowed is False
    assert matched == "Line:3 /api/"
    assert (
        Crawler._match_robots_disallow_line(
            robots, "https://www.zullad.com/api/ebooks/cover/portefeuille-de-zullad"
        )
        == "Line:3 /api/"
    )
    assert evaluate_robots_rule(robots, "SEOAuditBot", "https://www.zullad.com/about")[0] is True


def test_more_specific_allow_overrides_disallow() -> None:
    robots = (
        "User-agent: *\n"
        "Disallow: /api/\n"
        "Allow: /api/public/\n"
    )
    assert evaluate_robots_rule(robots, "SEOAuditBot", "https://example.com/api/public/data")[0] is True
    allowed, matched = evaluate_robots_rule(robots, "SEOAuditBot", "https://example.com/api/private")
    assert allowed is False
    assert matched == "Line:2 /api/"


def test_more_specific_disallow_overrides_less_specific_allow() -> None:
    robots = (
        "User-agent: *\n"
        "Allow: /shop/\n"
        "Disallow: /shop/checkout/\n"
    )
    assert evaluate_robots_rule(robots, "SEOAuditBot", "https://example.com/shop/items")[0] is True
    allowed, matched = evaluate_robots_rule(robots, "SEOAuditBot", "https://example.com/shop/checkout/step1")
    assert allowed is False
    assert matched == "Line:3 /shop/checkout/"


def test_equal_length_allow_wins_over_disallow() -> None:
    robots = (
        "User-agent: *\n"
        "Disallow: /docs/\n"
        "Allow: /docs/\n"
    )
    allowed, matched = evaluate_robots_rule(robots, "SEOAuditBot", "https://example.com/docs/guide")
    assert allowed is True
    assert matched == "Line:3 /docs/"


def test_wildcards_and_end_anchor() -> None:
    robots = (
        "User-agent: *\n"
        "Disallow: /*.pdf$\n"
        "Disallow: /search*page=\n"
        "Allow: /public/*.pdf$\n"
    )
    assert evaluate_robots_rule(robots, "SEOAuditBot", "https://example.com/files/report.pdf")[0] is False
    assert evaluate_robots_rule(robots, "SEOAuditBot", "https://example.com/files/report.pdf.html")[0] is True
    assert evaluate_robots_rule(robots, "SEOAuditBot", "https://example.com/public/report.pdf")[0] is True
    assert evaluate_robots_rule(robots, "SEOAuditBot", "https://example.com/search?q=seo&page=2")[0] is False


def test_multiple_user_agent_groups() -> None:
    robots = (
        "User-Agent: Googlebot\n"
        "Allow: /\n"
        "Disallow: /api/\n"
        "Disallow: /admin/\n"
        "\n"
        "User-Agent: LinkedInBot\n"
        "Allow: /\n"
        "\n"
        "User-Agent: *\n"
        "Allow: /\n"
        "Disallow: /api/\n"
        "Disallow: /admin/\n"
    )
    assert evaluate_robots_rule(robots, "LinkedInBot", "https://www.zullad.com/api/cover")[0] is True
    allowed, matched = evaluate_robots_rule(robots, "SEOAuditBot", "https://www.zullad.com/api/cover")
    assert allowed is False
    assert matched == "Line:11 /api/"
    allowed_g, matched_g = evaluate_robots_rule(robots, "Googlebot", "https://www.zullad.com/api/cover")
    assert allowed_g is False
    assert matched_g == "Line:3 /api/"
