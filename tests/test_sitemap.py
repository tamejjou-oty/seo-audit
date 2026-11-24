"""Unit tests for XML sitemap parsing and discovery."""

import gzip
from unittest.mock import MagicMock

from engine.crawler.http_client import HttpResponse
from engine.crawler.sitemap import (
    SitemapDiscovery,
    extract_sitemap_urls_from_robots,
    parse_sitemap_xml,
)


def test_parse_standard_sitemap_xml() -> None:
    xml_data = b"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
        <url>
            <loc>https://example.com/page1</loc>
            <lastmod>2026-01-01</lastmod>
            <changefreq>daily</changefreq>
            <priority>0.8</priority>
        </url>
        <url>
            <loc>https://example.com/page2</loc>
        </url>
    </urlset>
    """
    entries = parse_sitemap_xml(xml_data)
    assert len(entries) == 2
    assert entries[0].loc == "https://example.com/page1"
    assert entries[0].lastmod == "2026-01-01"
    assert entries[0].changefreq == "daily"
    assert entries[0].priority == "0.8"
    assert not entries[0].is_index
    assert entries[1].loc == "https://example.com/page2"


def test_parse_sitemap_index_xml() -> None:
    xml_data = b"""<?xml version="1.0" encoding="UTF-8"?>
    <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
        <sitemap>
            <loc>https://example.com/sitemap-posts.xml</loc>
            <lastmod>2026-01-02</lastmod>
        </sitemap>
        <sitemap>
            <loc>https://example.com/sitemap-pages.xml</loc>
        </sitemap>
    </sitemapindex>
    """
    entries = parse_sitemap_xml(xml_data)
    assert len(entries) == 2
    assert entries[0].loc == "https://example.com/sitemap-posts.xml"
    assert entries[0].is_index is True
    assert entries[1].loc == "https://example.com/sitemap-pages.xml"
    assert entries[1].is_index is True


def test_parse_gzipped_sitemap_xml() -> None:
    raw_xml = b"""<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
        <url><loc>https://example.com/compressed</loc></url>
    </urlset>"""
    gzipped = gzip.compress(raw_xml)
    entries = parse_sitemap_xml(gzipped)
    assert len(entries) == 1
    assert entries[0].loc == "https://example.com/compressed"


def test_parse_malformed_xml_fallback() -> None:
    malformed = b"""<urlset>
        <url><loc>https://example.com/malformed-1</loc>
        <url><loc>https://example.com/malformed-2</loc></url>
    """  # unclosed tags
    entries = parse_sitemap_xml(malformed)
    assert len(entries) == 2
    assert entries[0].loc == "https://example.com/malformed-1"
    assert entries[1].loc == "https://example.com/malformed-2"


def test_extract_sitemaps_from_robots() -> None:
    robots_text = """
    User-agent: *
    Disallow: /admin
    Sitemap: https://example.com/sitemap.xml
    Sitemap: /relative-sitemap.xml
    """
    sitemaps = extract_sitemap_urls_from_robots(robots_text, "https://example.com")
    assert len(sitemaps) == 2
    assert sitemaps[0] == "https://example.com/sitemap.xml"
    assert sitemaps[1] == "https://example.com/relative-sitemap.xml"


def test_sitemap_discovery_recursive() -> None:
    mock_http = MagicMock()

    index_xml = b"""<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
        <sitemap><loc>https://example.com/sitemap-sub.xml</loc></sitemap>
    </sitemapindex>"""

    sub_xml = b"""<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
        <url><loc>https://example.com/article-1</loc></url>
        <url><loc>https://example.com/article-2</loc></url>
    </urlset>"""

    def mock_get(url: str, **kwargs: object) -> HttpResponse:
        if "sitemap.xml" in url:
            return HttpResponse(
                url=url,
                final_url=url,
                status_code=200,
                headers={"Content-Type": "text/xml"},
                content=index_xml,
                response_time_ms=10.0,
            )
        elif "sitemap-sub.xml" in url:
            return HttpResponse(
                url=url,
                final_url=url,
                status_code=200,
                headers={"Content-Type": "text/xml"},
                content=sub_xml,
                response_time_ms=10.0,
            )
        return HttpResponse(
            url=url,
            final_url=url,
            status_code=404,
            headers={},
            content=b"",
            response_time_ms=10.0,
        )

    mock_http.get.side_effect = mock_get

    discovery = SitemapDiscovery("https://example.com", mock_http)
    result = discovery.discover_and_parse()

    assert "https://example.com/article-1" in result.discovered_page_urls
    assert "https://example.com/article-2" in result.discovered_page_urls
    assert len(result.discovered_page_urls) == 2
