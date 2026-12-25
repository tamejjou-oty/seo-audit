"""Regression tests for confirmed Crawler QA defects."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from engine.crawler.crawler import CrawlConfig, Crawler, CrawlStats, CrawledPage
from engine.crawler.http_client import HttpResponse
from engine.crawler.js_renderer import RendererCapabilities, render_url_locally
from engine.crawler.sitemap import SitemapDiscovery


def test_sitemap_discovery_excludes_404_candidates() -> None:
    http_client = MagicMock()
    http_client.get.return_value = HttpResponse(
        url="http://example.com/sitemap.xml",
        final_url="http://example.com/sitemap.xml",
        status_code=404,
        content=b"",
        headers={"Content-Type": "text/html"},
        response_time_ms=5.0,
        redirect_history=[],
        error="HTTP 404",
        error_type="HTTPError",
    )
    res = SitemapDiscovery("http://example.com/", http_client).discover_and_parse(robots_txt="")
    assert res.sitemap_urls_found == []
    assert res.discovered_page_urls == []


def test_sitemap_discovery_includes_only_valid_200_sitemaps() -> None:
    valid_xml = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        b'<url><loc>http://example.com/page1</loc></url>'
        b"</urlset>"
    )

    def _fake_get(url: str, timeout: float = 10.0) -> HttpResponse:
        if url == "http://example.com/sitemap.xml":
            return HttpResponse(
                url=url,
                final_url=url,
                status_code=200,
                content=valid_xml,
                headers={"Content-Type": "application/xml"},
                response_time_ms=5.0,
                redirect_history=[],
            )
        return HttpResponse(
            url=url,
            final_url=url,
            status_code=404,
            content=b"",
            headers={"Content-Type": "text/html"},
            response_time_ms=5.0,
            redirect_history=[],
            error="HTTP 404",
            error_type="HTTPError",
        )

    http_client = MagicMock()
    http_client.get.side_effect = _fake_get
    res = SitemapDiscovery("http://example.com/", http_client).discover_and_parse(robots_txt="")
    assert res.sitemap_urls_found == ["http://example.com/sitemap.xml"]
    assert res.discovered_page_urls == ["http://example.com/page1"]


def test_js_renderer_rejects_empty_dom_even_when_exit_code_zero() -> None:
    class EmptyProc:
        pid = 1001
        returncode = 0

        def communicate(self, timeout=None):
            return ("   \n\t  ", "")

        def poll(self):
            return 0

    with (
        patch(
            "engine.crawler.js_renderer.detect_renderer_capabilities",
            return_value=RendererCapabilities(False, r"C:\Fake\chrome.exe"),
        ),
        patch("engine.crawler.js_renderer.subprocess.Popen", return_value=EmptyProc()),
    ):
        res = render_url_locally("http://example.com/", timeout_seconds=5.0)
    assert res.success is False
    assert "empty DOM" in (res.error or "")


def test_crawler_retry_removes_url_from_visited_set() -> None:
    queue_repo = MagicMock()
    queue_repo.mark_failed.return_value = True

    crawler = Crawler(
        CrawlConfig(seed_url="http://example.com/", max_pages=10, max_retries=2),
        queue_repo=queue_repo,
        audit_run_id="run-123",
    )
    url = "http://example.com/transient"
    visited = {url}
    discovered = {url}
    next_level: list[tuple[str, int]] = []
    errors: list[str] = []
    crawled_pages: list[CrawledPage] = []
    stats = CrawlStats()

    failed_page = CrawledPage(
        url=url,
        final_url=url,
        status_code=None,
        depth=1,
        content_type="",
        response_time_ms=0.0,
        headers={},
        redirect_history=[],
        content_length=0,
        html_data=None,
        success=False,
        error="Connection timeout",
        error_type="Timeout",
    )
    crawler._process_crawled_page(
        failed_page, 1, stats, visited, discovered, next_level, errors, crawled_pages
    )
    assert (url, 1) in next_level
    assert url not in visited
