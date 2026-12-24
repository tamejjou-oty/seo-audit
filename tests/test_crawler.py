"""Comprehensive offline unit tests for the core SEO crawler engine."""

from __future__ import annotations

import io
import threading
import time
import urllib.error
import urllib.request
import urllib.response
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPMessage

import pytest

from engine.crawler.crawler import (
    CancellationToken,
    CrawlConfig,
    CrawledPage,
    Crawler,
    CrawlResult,
    CrawlStats,
    CrawlStatus,
)
from engine.crawler.http_client import HttpClient


class MockBytesStream(io.BytesIO):
    """BytesIO stream with a .msg attribute required by urllib's response processor."""

    def __init__(self, data: bytes = b"", msg: str = "OK") -> None:
        super().__init__(data)
        self.msg = msg


class MockTransportHandler(urllib.request.BaseHandler):
    """Custom urllib handler to simulate HTTP responses offline."""

    handler_order = 100

    def __init__(
        self,
        responses: dict[str, tuple[int, dict[str, str], bytes]] | None = None,
        exceptions: dict[str, Exception] | None = None,
    ) -> None:
        self.responses = responses or {}
        self.exceptions = exceptions or {}
        self.recorded_requests: list[urllib.request.Request] = []

    def http_open(self, req: urllib.request.Request) -> urllib.response.addinfourl:
        return self._handle(req)

    def https_open(self, req: urllib.request.Request) -> urllib.response.addinfourl:
        return self._handle(req)

    def _handle(self, req: urllib.request.Request) -> urllib.response.addinfourl:
        self.recorded_requests.append(req)
        url = req.full_url

        if url in self.exceptions:
            raise self.exceptions[url]

        if url not in self.responses:
            raise urllib.error.HTTPError(
                url, 404, "Not Found", HTTPMessage(), MockBytesStream(b"Not Found", "Not Found")
            )

        status, headers_dict, body = self.responses[url]

        msg_headers = HTTPMessage()
        for k, v in headers_dict.items():
            msg_headers.add_header(k, v)

        stream = MockBytesStream(body, msg="Moved" if 300 <= status < 400 else "OK")

        if 300 <= status < 400:
            return self.parent.error("http", req, stream, status, "Moved", msg_headers)

        if 400 <= status < 600:
            raise urllib.error.HTTPError(url, status, f"HTTP {status}", msg_headers, stream)

        return urllib.response.addinfourl(stream, msg_headers, url, status)


def make_mock_client(
    responses: dict[str, tuple[int, dict[str, str], bytes]] | None = None,
    exceptions: dict[str, Exception] | None = None,
    timeout: float = 5.0,
) -> HttpClient:
    """Create an HttpClient configured with offline mocked responses."""
    handler = MockTransportHandler(responses=responses, exceptions=exceptions)
    return HttpClient(timeout=timeout, _extra_handlers=[handler])


def html_page(title: str, links: list[str] | None = None, body_text: str = "") -> bytes:
    """Build a standard HTML page snippet for testing."""
    links_html = "".join(f'<a href="{link}">Link to {link}</a>' for link in (links or []))
    content = (
        f"<!DOCTYPE html><html><head><title>{title}</title></head>"
        f"<body><h1>{title}</h1>{links_html}<p>{body_text}</p></body></html>"
    )
    return content.encode("utf-8")


class TestCrawlerSinglePage:
    """Tests for single-page crawl behavior and seed URL validation."""

    def test_single_page_success(self) -> None:
        url = "https://example.com/"
        html = html_page("Home Page", body_text="Welcome to our site")
        responses = {
            url: (200, {"Content-Type": "text/html; charset=utf-8"}, html),
            "https://example.com/robots.txt": (404, {}, b"Not found"),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=url, max_pages=10)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert result.status == CrawlStatus.COMPLETED
        assert len(result.pages) == 1
        page = result.pages[0]
        assert page.url == url
        assert page.final_url == url
        assert page.status_code == 200
        assert page.depth == 0
        assert page.success is True
        assert page.html_data is not None
        assert page.html_data.title == "Home Page"
        assert result.stats.pages_crawled == 1
        assert result.stats.pages_success == 1
        assert result.stats.pages_failed == 0

    def test_seed_tracking_parameters_are_stripped(self) -> None:
        cleaned_seed = "https://example.com/"
        tracking_seed = f"{cleaned_seed}?utm_source=chatgpt.com"
        responses = {
            cleaned_seed: (
                200,
                {"Content-Type": "text/html"},
                html_page("Home", ["/"]),
            ),
            "https://example.com/robots.txt": (404, {}, b"Not found"),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(
            seed_url=tracking_seed,
            strip_tracking=True,
            concurrency=1,
        )
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert result.status == CrawlStatus.COMPLETED
        assert [p.url for p in result.pages] == [cleaned_seed]
        assert result.discovered_urls == {cleaned_seed}
        assert result.stats.pages_crawled == 1
        assert result.stats.pages_success == 1
        assert result.stats.pages_failed == 0
        assert result.config.seed_url == cleaned_seed

    def test_seed_preserves_non_tracking_query_parameters(self) -> None:
        seed = "https://example.com/?page=2"
        responses = {
            seed: (200, {"Content-Type": "text/html"}, html_page("Page 2")),
            "https://example.com/robots.txt": (404, {}, b"Not found"),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, strip_tracking=True, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert result.status == CrawlStatus.COMPLETED
        assert [p.url for p in result.pages] == [seed]
        assert result.stats.pages_crawled == 1

    def test_invalid_seed_url_fails_gracefully(self) -> None:
        config = CrawlConfig(seed_url="invalid-not-a-url")
        crawler = Crawler(config, http_client=make_mock_client())

        result = crawler.run()

        assert result.status == CrawlStatus.FAILED
        assert len(result.pages) == 0
        assert len(result.errors) > 0
        assert "Invalid seed URL" in result.errors[0]

    def test_unsupported_seed_scheme(self) -> None:
        config = CrawlConfig(seed_url="ftp://example.com/file")
        crawler = Crawler(config, http_client=make_mock_client())

        result = crawler.run()

        assert result.status == CrawlStatus.FAILED
        assert len(result.pages) == 0

    def test_on_page_crawled_callback(self) -> None:
        url = "https://example.com/"
        html = html_page("Callback Page")
        responses = {
            url: (200, {"Content-Type": "text/html"}, html),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)

        captured: list[CrawledPage] = []

        def callback(page: CrawledPage) -> None:
            captured.append(page)

        config = CrawlConfig(seed_url=url)
        crawler = Crawler(config, http_client=client, on_page_crawled=callback)
        result = crawler.run()

        assert result.status == CrawlStatus.COMPLETED
        assert len(captured) == 1
        assert captured[0].url == url


class TestCrawlerBreadthFirstTraversal:
    """Tests for multi-page crawling and BFS traversal order."""

    def test_multiple_internal_pages(self) -> None:
        seed = "https://example.com/"
        p1 = "https://example.com/page1"
        p2 = "https://example.com/page2"
        responses = {
            seed: (200, {"Content-Type": "text/html"}, html_page("Home", ["/page1", "/page2"])),
            p1: (200, {"Content-Type": "text/html"}, html_page("Page 1")),
            p2: (200, {"Content-Type": "text/html"}, html_page("Page 2")),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert result.status == CrawlStatus.COMPLETED
        assert len(result.pages) == 3
        crawled_urls = [p.url for p in result.pages]
        assert seed in crawled_urls
        assert p1 in crawled_urls
        assert p2 in crawled_urls
        assert result.stats.pages_crawled == 3
        assert result.stats.pages_success == 3

    def test_bfs_level_by_level_ordering(self) -> None:
        # Seed (depth 0) links to A and B (depth 1)
        # A links to A1 (depth 2)
        # B links to B1 (depth 2)
        seed = "https://example.com/"
        url_a = "https://example.com/a"
        url_b = "https://example.com/b"
        url_a1 = "https://example.com/a1"
        url_b1 = "https://example.com/b1"

        responses = {
            seed: (200, {"Content-Type": "text/html"}, html_page("Seed", ["/a", "/b"])),
            url_a: (200, {"Content-Type": "text/html"}, html_page("A", ["/a1"])),
            url_b: (200, {"Content-Type": "text/html"}, html_page("B", ["/b1"])),
            url_a1: (200, {"Content-Type": "text/html"}, html_page("A1")),
            url_b1: (200, {"Content-Type": "text/html"}, html_page("B1")),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert len(result.pages) == 5
        # Verify depth sequence: depth 0 first, then all depth 1, then all depth 2
        depths = [p.depth for p in result.pages]
        assert depths == [0, 1, 1, 2, 2]
        urls = [p.url for p in result.pages]
        assert urls[0] == seed
        assert set(urls[1:3]) == {url_a, url_b}
        assert set(urls[3:5]) == {url_a1, url_b1}


class TestCrawlerLinkScopingAndFiltering:
    """Tests for external link exclusion, subdomain policies, and asset filtering."""

    def test_external_links_not_crawled(self) -> None:
        seed = "https://example.com/"
        responses = {
            seed: (
                200,
                {"Content-Type": "text/html"},
                html_page(
                    "Home",
                    ["/internal", "https://google.com/", "https://otherdomain.org/about"],
                ),
            ),
            "https://example.com/internal": (
                200,
                {"Content-Type": "text/html"},
                html_page("Internal", ["https://twitter.com/"]),
            ),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        crawled_urls = [p.url for p in result.pages]
        assert seed in crawled_urls
        assert "https://example.com/internal" in crawled_urls
        assert "https://google.com/" not in crawled_urls
        assert "https://otherdomain.org/about" not in crawled_urls
        assert "https://twitter.com/" not in crawled_urls
        assert result.stats.external_links_found > 0

    def test_subdomains_excluded_by_default(self) -> None:
        seed = "https://example.com/"
        responses = {
            seed: (
                200,
                {"Content-Type": "text/html"},
                html_page("Home", ["https://blog.example.com/post1"]),
            ),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, allow_subdomains=False)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        crawled_urls = [p.url for p in result.pages]
        assert len(crawled_urls) == 1
        assert "https://blog.example.com/post1" not in crawled_urls

    def test_subdomains_included_when_enabled(self) -> None:
        seed = "https://example.com/"
        sub_url = "https://blog.example.com/post1"
        responses = {
            seed: (200, {"Content-Type": "text/html"}, html_page("Home", [sub_url])),
            sub_url: (200, {"Content-Type": "text/html"}, html_page("Blog Post 1")),
            "https://example.com/robots.txt": (404, {}, b""),
            "https://blog.example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, allow_subdomains=True, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        crawled_urls = [p.url for p in result.pages]
        assert seed in crawled_urls
        assert sub_url in crawled_urls

    def test_static_asset_extensions_skipped_by_default(self) -> None:
        seed = "https://example.com/"
        responses = {
            seed: (
                200,
                {"Content-Type": "text/html"},
                html_page(
                    "Home",
                    [
                        "/document.pdf",
                        "/image.jpg",
                        "/archive.zip",
                        "/style.css",
                        "/script.js",
                        "/real-page",
                    ],
                ),
            ),
            "https://example.com/real-page": (
                200,
                {"Content-Type": "text/html"},
                html_page("Real Page"),
            ),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, crawl_non_html=False, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        crawled_urls = [p.url for p in result.pages]
        assert "https://example.com/real-page" in crawled_urls
        assert "https://example.com/document.pdf" not in crawled_urls
        assert "https://example.com/image.jpg" not in crawled_urls
        assert "https://example.com/archive.zip" not in crawled_urls

    def test_excluded_patterns_skip_matching_urls(self) -> None:
        seed = "https://example.com/"
        responses = {
            seed: (
                200,
                {"Content-Type": "text/html"},
                html_page("Home", ["/admin/dashboard", "/private/secret", "/allowed-page"]),
            ),
            "https://example.com/allowed-page": (
                200,
                {"Content-Type": "text/html"},
                html_page("Allowed"),
            ),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(
            seed_url=seed,
            excluded_patterns=["/admin/", r"/private/.*"],
            concurrency=1,
        )
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        crawled_urls = [p.url for p in result.pages]
        assert "https://example.com/allowed-page" in crawled_urls
        assert "https://example.com/admin/dashboard" not in crawled_urls
        assert "https://example.com/private/secret" not in crawled_urls


class TestCrawlerDeduplicationAndCycles:
    """Tests for duplicate URL prevention, fragments, and circular links."""

    def test_circular_links_crawl_without_loop(self) -> None:
        url_a = "https://example.com/a"
        url_b = "https://example.com/b"
        responses = {
            url_a: (200, {"Content-Type": "text/html"}, html_page("Page A", ["/b"])),
            url_b: (200, {"Content-Type": "text/html"}, html_page("Page B", ["/a"])),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=url_a, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert result.status == CrawlStatus.COMPLETED
        assert len(result.pages) == 2
        assert {p.url for p in result.pages} == {url_a, url_b}

    def test_duplicate_links_on_multiple_pages(self) -> None:
        seed = "https://example.com/"
        p1 = "https://example.com/page1"
        p2 = "https://example.com/page2"
        contact = "https://example.com/contact"
        responses = {
            seed: (200, {"Content-Type": "text/html"}, html_page("Home", ["/page1", "/page2"])),
            p1: (200, {"Content-Type": "text/html"}, html_page("P1", ["/contact"])),
            p2: (200, {"Content-Type": "text/html"}, html_page("P2", ["/contact"])),
            contact: (200, {"Content-Type": "text/html"}, html_page("Contact")),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert len(result.pages) == 4
        assert [p.url for p in result.pages].count(contact) == 1

    def test_fragment_identifiers_deduplicated(self) -> None:
        seed = "https://example.com/"
        responses = {
            seed: (
                200,
                {"Content-Type": "text/html"},
                html_page("Home", ["/about#team", "/about#history", "/about"]),
            ),
            "https://example.com/about": (
                200,
                {"Content-Type": "text/html"},
                html_page("About"),
            ),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert len(result.pages) == 2
        crawled = [p.url for p in result.pages]
        assert "https://example.com/about" in crawled


class TestCrawlerLimits:
    """Tests for max_pages and max_depth thresholds."""

    def test_max_pages_limit_respected(self) -> None:
        seed = "https://example.com/"
        responses = {
            seed: (
                200,
                {"Content-Type": "text/html"},
                html_page("Home", ["/p1", "/p2", "/p3", "/p4", "/p5"]),
            ),
            "https://example.com/p1": (200, {"Content-Type": "text/html"}, html_page("P1")),
            "https://example.com/p2": (200, {"Content-Type": "text/html"}, html_page("P2")),
            "https://example.com/p3": (200, {"Content-Type": "text/html"}, html_page("P3")),
            "https://example.com/p4": (200, {"Content-Type": "text/html"}, html_page("P4")),
            "https://example.com/p5": (200, {"Content-Type": "text/html"}, html_page("P5")),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, max_pages=3, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert result.status == CrawlStatus.MAX_PAGES_REACHED
        assert len(result.pages) == 3
        assert result.stats.pages_crawled == 3

    def test_max_pages_one(self) -> None:
        seed = "https://example.com/"
        responses = {
            seed: (200, {"Content-Type": "text/html"}, html_page("Home", ["/p1", "/p2"])),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, max_pages=1, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert result.status == CrawlStatus.MAX_PAGES_REACHED
        assert len(result.pages) == 1

    def test_unlimited_pages_crawls_entire_queue(self) -> None:
        seed = "https://example.com/"
        responses = {
            seed: (
                200,
                {"Content-Type": "text/html"},
                html_page("Home", ["/p1", "/p2", "/p3"]),
            ),
            "https://example.com/p1": (200, {"Content-Type": "text/html"}, html_page("P1")),
            "https://example.com/p2": (200, {"Content-Type": "text/html"}, html_page("P2")),
            "https://example.com/p3": (200, {"Content-Type": "text/html"}, html_page("P3")),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, max_pages=0, unlimited_pages=True, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert result.status == CrawlStatus.COMPLETED
        assert len(result.pages) == 4
        assert result.stats.pages_crawled == 4

    def test_max_depth_threshold(self) -> None:
        # seed(0) -> d1(1) -> d2(2) -> d3(3)
        seed = "https://example.com/"
        d1 = "https://example.com/d1"
        d2 = "https://example.com/d2"
        d3 = "https://example.com/d3"
        responses = {
            seed: (200, {"Content-Type": "text/html"}, html_page("Seed", ["/d1"])),
            d1: (200, {"Content-Type": "text/html"}, html_page("D1", ["/d2"])),
            d2: (200, {"Content-Type": "text/html"}, html_page("D2", ["/d3"])),
            d3: (200, {"Content-Type": "text/html"}, html_page("D3")),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        # Limit to depth 1
        config = CrawlConfig(seed_url=seed, max_depth=1, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert result.status == CrawlStatus.COMPLETED
        assert len(result.pages) == 2
        urls = [p.url for p in result.pages]
        assert seed in urls
        assert d1 in urls
        assert d2 not in urls
        assert d3 not in urls

    def test_max_depth_zero(self) -> None:
        seed = "https://example.com/"
        responses = {
            seed: (200, {"Content-Type": "text/html"}, html_page("Seed", ["/subpage"])),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, max_depth=0, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert len(result.pages) == 1
        assert result.pages[0].depth == 0


class TestCrawlerRedirectsAndFinalUrls:
    """Tests for HTTP redirects and final URL tracking."""

    def test_redirect_to_target_and_discover_links(self) -> None:
        seed = "https://example.com/old-url"
        target = "https://example.com/new-url"
        item = "https://example.com/item1"

        responses = {
            seed: (301, {"Location": target}, b"Redirecting"),
            target: (200, {"Content-Type": "text/html"}, html_page("Target Page", ["/item1"])),
            item: (200, {"Content-Type": "text/html"}, html_page("Item 1")),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert len(result.pages) == 2
        first = result.pages[0]
        assert first.url == seed
        assert first.final_url == target
        assert len(first.redirect_history) == 1
        assert first.redirect_history[0].status_code == 301
        second = result.pages[1]
        assert second.url == item


class TestCrawlerNonHtmlAndErrors:
    """Tests for non-HTML responses, network errors, malformed markup, and empty pages."""

    def test_non_html_response_content_type(self) -> None:
        seed = "https://example.com/data"
        pdf_bytes = b"%PDF-1.4 binary data here"
        responses = {
            seed: (200, {"Content-Type": "application/pdf"}, pdf_bytes),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert len(result.pages) == 1
        page = result.pages[0]
        assert page.success is True
        assert page.content_type == "application/pdf"
        assert page.html_data is None
        assert page.content_length == len(pdf_bytes)

    def test_http_404_error_captured(self) -> None:
        seed = "https://example.com/"
        broken = "https://example.com/broken"
        responses = {
            seed: (200, {"Content-Type": "text/html"}, html_page("Home", ["/broken", "/ok"])),
            "https://example.com/ok": (200, {"Content-Type": "text/html"}, html_page("OK")),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert len(result.pages) == 3
        failed_pages = [p for p in result.pages if not p.success]
        assert len(failed_pages) == 1
        assert failed_pages[0].url == broken
        assert failed_pages[0].status_code == 404
        assert result.stats.pages_failed == 1
        assert result.stats.pages_success == 2
        assert len(result.errors) == 1

    def test_http_500_server_error_captured(self) -> None:
        seed = "https://example.com/"
        error_url = "https://example.com/server-error"
        responses = {
            seed: (200, {"Content-Type": "text/html"}, html_page("Home", ["/server-error"])),
            error_url: (500, {"Content-Type": "text/html"}, b"Internal Server Error"),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert len(result.pages) == 2
        err_page = [p for p in result.pages if p.url == error_url][0]
        assert err_page.status_code == 500
        assert err_page.success is False

    def test_network_exception_captured(self) -> None:
        seed = "https://example.com/"
        fail_url = "https://example.com/fail"
        responses = {
            seed: (200, {"Content-Type": "text/html"}, html_page("Home", ["/fail"])),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        exceptions = {
            fail_url: urllib.error.URLError("Connection refused"),
        }
        client = make_mock_client(responses=responses, exceptions=exceptions)
        config = CrawlConfig(seed_url=seed, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert len(result.pages) == 2
        fail_page = [p for p in result.pages if p.url == fail_url][0]
        assert fail_page.success is False
        assert fail_page.error is not None
        assert "Connection refused" in fail_page.error
        assert result.stats.pages_failed == 1

    def test_malformed_html_does_not_crash(self) -> None:
        seed = "https://example.com/"
        malformed = (
            b"<!DOCTYPE html><html><head><title>Malformed Page</title>"
            b"<body><h1>Unclosed Heading<p>Unclosed paragraph"
            b"<a href='/child'>Valid Child Link</a>"
            b"<div class='unclosed-div'><span>Broken markup"
        )
        responses = {
            seed: (200, {"Content-Type": "text/html"}, malformed),
            "https://example.com/child": (200, {"Content-Type": "text/html"}, html_page("Child")),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert len(result.pages) == 2
        assert result.pages[0].html_data is not None
        assert result.pages[0].html_data.title == "Malformed Page"
        assert result.pages[0].success is True

    def test_empty_page_content(self) -> None:
        seed = "https://example.com/"
        responses = {
            seed: (200, {"Content-Type": "text/html"}, b""),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert len(result.pages) == 1
        page = result.pages[0]
        assert page.success is True
        assert page.content_length == 0
        assert page.html_data is not None
        assert page.html_data.title is None


class TestCrawlerCancellation:
    """Tests for cooperative cancellation mechanisms."""

    def test_cancellation_token_basic(self) -> None:
        token = CancellationToken()
        assert token.is_cancelled is False
        token.cancel()
        assert token.is_cancelled is True

    def test_cancellation_before_run(self) -> None:
        token = CancellationToken()
        token.cancel()
        config = CrawlConfig(seed_url="https://example.com/")
        crawler = Crawler(config, cancellation_token=token, http_client=make_mock_client())

        result = crawler.run()

        assert result.status == CrawlStatus.CANCELLED
        assert len(result.pages) == 0

    def test_cancellation_during_crawl(self) -> None:
        seed = "https://example.com/"
        responses = {
            seed: (
                200,
                {"Content-Type": "text/html"},
                html_page("Home", ["/p1", "/p2", "/p3", "/p4"]),
            ),
            "https://example.com/p1": (200, {"Content-Type": "text/html"}, html_page("P1")),
            "https://example.com/p2": (200, {"Content-Type": "text/html"}, html_page("P2")),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        token = CancellationToken()

        def stop_after_seed(page: CrawledPage) -> None:
            if page.url == seed:
                token.cancel()

        config = CrawlConfig(seed_url=seed, concurrency=1)
        crawler = Crawler(
            config,
            http_client=client,
            cancellation_token=token,
            on_page_crawled=stop_after_seed,
        )

        result = crawler.run()

        assert result.status == CrawlStatus.CANCELLED
        # Seed crawled, but next batch cancelled
        assert len(result.pages) == 1


class TestCrawlerRobotsTxt:
    """Tests for robots.txt parsing and compliance."""

    def test_robots_txt_blocks_disallowed_paths(self) -> None:
        seed = "https://example.com/"
        robots = (
            b"User-agent: *\n"
            b"Disallow: /admin/\n"
            b"Disallow: /secret\n"
        )
        responses = {
            "https://example.com/robots.txt": (200, {"Content-Type": "text/plain"}, robots),
            seed: (
                200,
                {"Content-Type": "text/html"},
                html_page("Home", ["/admin/settings", "/public-page"]),
            ),
            "https://example.com/public-page": (
                200,
                {"Content-Type": "text/html"},
                html_page("Public"),
            ),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, respect_robots_txt=True, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        urls = [p.url for p in result.pages]
        assert seed in urls
        assert "https://example.com/public-page" in urls
        admin_pages = [p for p in result.pages if "/admin/" in p.url]
        assert len(admin_pages) == 1
        assert admin_pages[0].success is False
        assert admin_pages[0].error_type == "RobotsDisallowed"
        assert result.stats.pages_skipped == 1
        assert result.stats.pages_failed == 0
        assert result.errors == []

    def test_robots_txt_ignored_when_disabled(self) -> None:
        seed = "https://example.com/"
        robots = b"User-agent: *\nDisallow: /admin/\n"
        responses = {
            "https://example.com/robots.txt": (200, {"Content-Type": "text/plain"}, robots),
            seed: (200, {"Content-Type": "text/html"}, html_page("Home", ["/admin/panel"])),
            "https://example.com/admin/panel": (
                200,
                {"Content-Type": "text/html"},
                html_page("Admin Panel"),
            ),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, respect_robots_txt=False, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        urls = [p.url for p in result.pages]
        assert "https://example.com/admin/panel" in urls
        panel_page = [p for p in result.pages if p.url == "https://example.com/admin/panel"][0]
        assert panel_page.success is True


class TestCrawlerConcurrencyAndStats:
    """Tests for multi-threaded crawl execution and telemetry."""

    def test_concurrent_execution(self) -> None:
        seed = "https://example.com/"
        responses = {
            seed: (
                200,
                {"Content-Type": "text/html"},
                html_page("Home", ["/p1", "/p2", "/p3", "/p4", "/p5", "/p6"]),
            ),
            "https://example.com/p1": (200, {"Content-Type": "text/html"}, html_page("P1")),
            "https://example.com/p2": (200, {"Content-Type": "text/html"}, html_page("P2")),
            "https://example.com/p3": (200, {"Content-Type": "text/html"}, html_page("P3")),
            "https://example.com/p4": (200, {"Content-Type": "text/html"}, html_page("P4")),
            "https://example.com/p5": (200, {"Content-Type": "text/html"}, html_page("P5")),
            "https://example.com/p6": (200, {"Content-Type": "text/html"}, html_page("P6")),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, concurrency=4)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert result.status == CrawlStatus.COMPLETED
        assert len(result.pages) == 7
        assert result.stats.pages_crawled == 7
        assert result.stats.pages_success == 7
        assert result.stats.pages_failed == 0
        assert result.stats.urls_discovered == 7

    def test_stats_timing_and_link_counts(self) -> None:
        seed = "https://example.com/"
        responses = {
            seed: (
                200,
                {"Content-Type": "text/html"},
                html_page(
                    "Home",
                    ["/p1", "https://google.com/", "https://github.com/"],
                ),
            ),
            "https://example.com/p1": (200, {"Content-Type": "text/html"}, html_page("P1")),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert result.stats.duration_seconds >= 0.0
        assert result.stats.internal_links_found >= 1
        assert result.stats.external_links_found >= 2
        assert isinstance(result.stats, CrawlStats)
        assert isinstance(result, CrawlResult)


class TestCanonicalRedirects:
    """Tests for canonical redirects between www and non-www domains."""

    def test_seed_redirect_non_www_to_www(self) -> None:
        seed = "https://example.com/"
        canonical = "https://www.example.com/"
        about = "https://www.example.com/about"
        contact = "https://www.example.com/contact"
        external = "https://google.com/"

        responses = {
            seed: (301, {"Location": canonical}, b"Redirecting to www"),
            canonical: (
                200,
                {"Content-Type": "text/html"},
                html_page("Canonical Home", ["/about", "/contact", external]),
            ),
            about: (200, {"Content-Type": "text/html"}, html_page("About")),
            contact: (200, {"Content-Type": "text/html"}, html_page("Contact")),
            "https://www.example.com/robots.txt": (404, {}, b""),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, allow_subdomains=False, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert result.status == CrawlStatus.COMPLETED
        urls = [p.url for p in result.pages]
        assert seed in urls
        assert about in urls
        assert contact in urls
        assert external not in urls
        assert len(result.pages) == 3

    def test_seed_redirect_www_to_non_www(self) -> None:
        seed = "https://www.example.com/"
        canonical = "https://example.com/"
        blog = "https://example.com/blog"

        responses = {
            seed: (301, {"Location": canonical}, b"Redirecting to root"),
            canonical: (
                200,
                {"Content-Type": "text/html"},
                html_page("Root Home", ["/blog"]),
            ),
            blog: (200, {"Content-Type": "text/html"}, html_page("Blog")),
            "https://example.com/robots.txt": (404, {}, b""),
            "https://www.example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, allow_subdomains=False, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        urls = [p.url for p in result.pages]
        assert seed in urls
        assert blog in urls
        assert len(result.pages) == 2

    def test_seed_redirect_to_external_domain_not_crawled(self) -> None:
        seed = "https://example.com/"
        external = "https://otherdomain.com/"
        ext_page = "https://otherdomain.com/landing"

        responses = {
            seed: (301, {"Location": external}, b"Redirecting outside"),
            external: (
                200,
                {"Content-Type": "text/html"},
                html_page("External Home", ["/landing"]),
            ),
            ext_page: (200, {"Content-Type": "text/html"}, html_page("Landing")),
            "https://example.com/robots.txt": (404, {}, b""),
            "https://otherdomain.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, allow_subdomains=False, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        urls = [p.url for p in result.pages]
        assert seed in urls
        assert ext_page not in urls
        assert len(result.pages) == 1

    def test_mixed_www_and_non_www_internal_links(self) -> None:
        seed = "https://example.com/"
        p1 = "https://www.example.com/page1"
        p2 = "https://example.com/page2"

        responses = {
            seed: (
                200,
                {"Content-Type": "text/html"},
                html_page("Home", [p1, p2]),
            ),
            p1: (200, {"Content-Type": "text/html"}, html_page("Page 1")),
            p2: (200, {"Content-Type": "text/html"}, html_page("Page 2")),
            "https://example.com/robots.txt": (404, {}, b""),
            "https://www.example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, allow_subdomains=False, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        urls = [p.url for p in result.pages]
        assert p1 in urls
        assert p2 in urls
        assert len(result.pages) == 3


class TestRobotsTxtPortAndUserAgentRules:
    """Tests for robots.txt port preservation, product token matching, and RFC 9309 rules."""

    def test_robots_txt_port_preservation(self) -> None:
        seed = "http://localhost:8080/"
        handler = MockTransportHandler(
            responses={
                seed: (200, {"Content-Type": "text/html"}, html_page("Localhost")),
                "http://localhost:8080/robots.txt": (404, {}, b""),
            }
        )
        client = HttpClient(_extra_handlers=[handler])
        config = CrawlConfig(seed_url=seed, respect_robots_txt=True)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert result.status == CrawlStatus.COMPLETED
        requested_urls = [r.full_url for r in handler.recorded_requests]
        assert "http://localhost:8080/robots.txt" in requested_urls
        assert "http://localhost/robots.txt" not in requested_urls

    def test_robots_txt_targeted_user_agent_matching(self) -> None:
        seed = "https://example.com/"
        blocked = "https://example.com/bot-blocked"
        other_blocked = "https://example.com/other-blocked"
        allowed = "https://example.com/allowed"

        robots_content = (
            b"User-agent: SEOAuditBot\n"
            b"Disallow: /bot-blocked\n"
            b"\n"
            b"User-agent: OtherBot\n"
            b"Disallow: /other-blocked\n"
        )
        responses = {
            "https://example.com/robots.txt": (
                200,
                {"Content-Type": "text/plain"},
                robots_content,
            ),
            seed: (
                200,
                {"Content-Type": "text/html"},
                html_page("Home", ["/bot-blocked", "/other-blocked", "/allowed"]),
            ),
            allowed: (200, {"Content-Type": "text/html"}, html_page("Allowed")),
            other_blocked: (200, {"Content-Type": "text/html"}, html_page("Other Blocked")),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(
            seed_url=seed,
            user_agent="Mozilla/5.0 (compatible; SEOAuditBot/0.1; +http://localhost/bot)",
            respect_robots_txt=True,
            concurrency=1,
        )
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        crawled_urls = [p.url for p in result.pages]
        assert seed in crawled_urls
        assert allowed in crawled_urls
        assert other_blocked in crawled_urls

        blocked_page = [p for p in result.pages if p.url == blocked][0]
        assert blocked_page.success is False
        assert blocked_page.error_type == "RobotsDisallowed"

    def test_robots_txt_rfc9309_403_allowed(self) -> None:
        seed = "https://example.com/"
        responses = {
            "https://example.com/robots.txt": (403, {}, b"Forbidden"),
            seed: (200, {"Content-Type": "text/html"}, html_page("Home")),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, respect_robots_txt=True)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert result.status == CrawlStatus.COMPLETED
        assert len(result.pages) == 1
        assert result.pages[0].success is True

    def test_robots_txt_rfc9309_500_disallowed(self) -> None:
        seed = "https://example.com/"
        responses = {
            "https://example.com/robots.txt": (500, {}, b"Internal Server Error"),
            seed: (200, {"Content-Type": "text/html"}, html_page("Home")),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, respect_robots_txt=True)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert len(result.pages) == 1
        assert result.pages[0].success is False
        assert result.pages[0].error_type == "RobotsDisallowed"

    def test_robots_txt_rfc9309_503_disallowed(self) -> None:
        seed = "https://example.com/"
        responses = {
            "https://example.com/robots.txt": (503, {}, b"Service Unavailable"),
            seed: (200, {"Content-Type": "text/html"}, html_page("Home")),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, respect_robots_txt=True)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert len(result.pages) == 1
        assert result.pages[0].success is False
        assert result.pages[0].error_type == "RobotsDisallowed"

    def test_robots_txt_network_failure_disallowed(self) -> None:
        seed = "https://example.com/"
        exceptions = {
            "https://example.com/robots.txt": urllib.error.URLError("Connection timed out"),
        }
        responses = {
            seed: (200, {"Content-Type": "text/html"}, html_page("Home")),
        }
        client = make_mock_client(responses=responses, exceptions=exceptions)
        config = CrawlConfig(seed_url=seed, respect_robots_txt=True)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert len(result.pages) == 1
        assert result.pages[0].success is False
        assert result.pages[0].error_type == "RobotsDisallowed"

    def test_concurrent_robots_single_flight(self) -> None:
        seed = "https://example.com/"
        handler = MockTransportHandler(
            responses={
                seed: (
                    200,
                    {"Content-Type": "text/html"},
                    html_page("Home", ["/p1", "/p2", "/p3", "/p4"]),
                ),
                "https://example.com/p1": (200, {"Content-Type": "text/html"}, html_page("P1")),
                "https://example.com/p2": (200, {"Content-Type": "text/html"}, html_page("P2")),
                "https://example.com/p3": (200, {"Content-Type": "text/html"}, html_page("P3")),
                "https://example.com/p4": (200, {"Content-Type": "text/html"}, html_page("P4")),
                "https://example.com/robots.txt": (404, {}, b""),
            }
        )
        client = HttpClient(_extra_handlers=[handler])
        config = CrawlConfig(seed_url=seed, concurrency=4)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert result.status == CrawlStatus.COMPLETED
        robots_requests = [
            r for r in handler.recorded_requests
            if r.full_url == "https://example.com/robots.txt"
        ]
        assert len(robots_requests) == 1


class TestConfigLimitsAndValidation:
    """Tests for boundary conditions, invalid parameters, and concurrency limits."""

    def test_max_pages_zero_crawls_zero_pages(self) -> None:
        config = CrawlConfig(seed_url="https://example.com/", max_pages=0)
        crawler = Crawler(config, http_client=make_mock_client())

        result = crawler.run()

        assert result.status == CrawlStatus.MAX_PAGES_REACHED
        assert len(result.pages) == 0
        assert result.stats.pages_crawled == 0

    def test_negative_values_raise_value_error(self) -> None:
        with pytest.raises(ValueError, match="max_pages"):
            CrawlConfig(seed_url="https://example.com/", max_pages=-1)

        with pytest.raises(ValueError, match="max_depth"):
            CrawlConfig(seed_url="https://example.com/", max_depth=-1)

        with pytest.raises(ValueError, match="concurrency"):
            CrawlConfig(seed_url="https://example.com/", concurrency=0)

        with pytest.raises(ValueError, match="timeout"):
            CrawlConfig(seed_url="https://example.com/", timeout=0)

        with pytest.raises(ValueError, match="request_delay"):
            CrawlConfig(seed_url="https://example.com/", request_delay=-0.5)

    def test_concurrent_workers_strictly_bounded_by_max_pages(self) -> None:
        seed = "https://example.com/"
        links = [f"/page{i}" for i in range(20)]
        responses = {
            seed: (200, {"Content-Type": "text/html"}, html_page("Home", links)),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        for link in links:
            responses[f"https://example.com{link}"] = (
                200,
                {"Content-Type": "text/html"},
                html_page(f"Page {link}"),
            )
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, max_pages=4, concurrency=4)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert result.status == CrawlStatus.MAX_PAGES_REACHED
        assert len(result.pages) == 4
        assert result.stats.pages_crawled == 4


class TestPacingAndContentEdgeCases:
    """Tests for per-host pacing and content-type detection."""

    def test_per_host_pacing_progress(self) -> None:
        seed = "https://example.com/"
        responses = {
            seed: (
                200,
                {"Content-Type": "text/html"},
                html_page("Home", ["https://sub1.example.com/p1", "https://sub2.example.com/p2"]),
            ),
            "https://sub1.example.com/p1": (
                200,
                {"Content-Type": "text/html"},
                html_page("Sub 1"),
            ),
            "https://sub2.example.com/p2": (
                200,
                {"Content-Type": "text/html"},
                html_page("Sub 2"),
            ),
            "https://example.com/robots.txt": (404, {}, b""),
            "https://sub1.example.com/robots.txt": (404, {}, b""),
            "https://sub2.example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(
            seed_url=seed,
            allow_subdomains=True,
            request_delay=0.01,
            concurrency=2,
        )
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert result.status == CrawlStatus.COMPLETED
        assert len(result.pages) == 3

    def test_missing_content_type_with_html_content(self) -> None:
        seed = "https://example.com/"
        html = (
            b"<!DOCTYPE html><html><head><title>Untyped HTML</title></head>"
            b"<body><h1>Hi</h1></body></html>"
        )
        responses = {
            seed: (200, {}, html),  # No Content-Type header
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert len(result.pages) == 1
        page = result.pages[0]
        assert page.success is True
        assert page.html_data is not None
        assert page.html_data.title == "Untyped HTML"

    def test_missing_content_type_with_binary_pdf(self) -> None:
        seed = "https://example.com/doc"
        binary_pdf = b"%PDF-1.4\x00\x01\x02binary-stream-data"
        responses = {
            seed: (200, {}, binary_pdf),  # No Content-Type header
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert len(result.pages) == 1
        page = result.pages[0]
        assert page.success is True
        assert page.html_data is None  # Binary payload was not fed to HTMLParser

    def test_redirect_destinations_tracked_in_discovered_urls(self) -> None:
        seed = "https://example.com/start"
        dest = "https://example.com/destination"
        responses = {
            seed: (301, {"Location": dest}, b"Redirecting"),
            dest: (200, {"Content-Type": "text/html"}, html_page("Destination")),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, concurrency=1)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()

        assert dest in result.discovered_urls
        assert result.stats.urls_discovered == 2


class TestDeterministicPacingAndCancellation:
    """Deterministic, zero-sleep unit tests for per-host pacing and cancellation."""

    def test_same_host_consecutive_requests_spaced_slots(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Verify consecutive requests to the same host receive strictly sequenced delays."""
        config = CrawlConfig(seed_url="https://example.com/", request_delay=1.5)
        crawler = Crawler(config, http_client=make_mock_client())

        current_time = 100.0

        def mock_monotonic() -> float:
            return current_time

        monkeypatch.setattr(time, "monotonic", mock_monotonic)

        recorded_delays: list[float] = []

        def mock_wait(timeout: float | None = None) -> bool:
            if timeout is not None:
                recorded_delays.append(timeout)
            return False

        monkeypatch.setattr(crawler.cancellation_token._event, "wait", mock_wait)

        # 1st request at t=100.0: scheduled=100.0, delay=0.0, next=101.5
        crawler._wait_for_host("example.com")

        # 2nd request at t=100.5: scheduled=101.5, delay=1.0, next=103.0
        current_time = 100.5
        crawler._wait_for_host("example.com")

        # 3rd request at t=102.0: scheduled=103.0, delay=1.0, next=104.5
        current_time = 102.0
        crawler._wait_for_host("example.com")

        assert recorded_delays == [1.0, 1.0]
        assert crawler._next_allowed_time["example.com"] == 104.5

    def test_concurrent_workers_non_overlapping_slots(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Verify concurrent workers cannot reserve overlapping slots for the same host."""
        config = CrawlConfig(seed_url="https://example.com/", request_delay=2.0)
        crawler = Crawler(config, http_client=make_mock_client())

        monkeypatch.setattr(time, "monotonic", lambda: 50.0)

        delays_lock = threading.Lock()
        recorded_delays: list[float] = []

        def mock_wait(timeout: float | None = None) -> bool:
            if timeout is not None:
                with delays_lock:
                    recorded_delays.append(timeout)
            return False

        monkeypatch.setattr(crawler.cancellation_token._event, "wait", mock_wait)

        # Launch 5 concurrent workers calling _wait_for_host simultaneously
        def worker() -> None:
            crawler._wait_for_host("example.com")

        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = [executor.submit(worker) for _ in range(5)]
            for f in futures:
                f.result()

        # Exactly 4 workers should have waited (delays > 0: 2.0, 4.0, 6.0, 8.0)
        assert sorted(recorded_delays) == [2.0, 4.0, 6.0, 8.0]
        # Next allowed time is t=50.0 + 5 * 2.0 = 60.0
        assert crawler._next_allowed_time["example.com"] == 60.0

    def test_different_hosts_independent_pacing_schedules(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Verify different hosts maintain independent pacing schedules without blocking."""
        config = CrawlConfig(seed_url="https://example.com/", request_delay=3.0)
        crawler = Crawler(config, http_client=make_mock_client())

        monkeypatch.setattr(time, "monotonic", lambda: 10.0)

        recorded_delays: list[float] = []

        def mock_wait(timeout: float | None = None) -> bool:
            if timeout is not None:
                recorded_delays.append(timeout)
            return False

        monkeypatch.setattr(crawler.cancellation_token._event, "wait", mock_wait)

        # 1st request to host1: delay=0, next=13.0
        crawler._wait_for_host("host1.com")
        # 1st request to host2 at the same instant: independent, delay=0, next=13.0
        crawler._wait_for_host("host2.com")

        # Neither should have waited
        assert recorded_delays == []
        assert crawler._next_allowed_time["host1.com"] == 13.0
        assert crawler._next_allowed_time["host2.com"] == 13.0

        # 2nd request to host1: delay=3.0, next=16.0
        crawler._wait_for_host("host1.com")
        # 2nd request to host2: delay=3.0, next=16.0
        crawler._wait_for_host("host2.com")

        assert recorded_delays == [3.0, 3.0]
        assert crawler._next_allowed_time["host1.com"] == 16.0
        assert crawler._next_allowed_time["host2.com"] == 16.0

    def test_cancellation_during_pacing_wait_aborts_without_http_request(self) -> None:
        """Verify cancellation unblocks a pacing wait promptly and aborts before HTTP request."""
        handler = MockTransportHandler(
            responses={
                "https://example.com/": (200, {"Content-Type": "text/html"}, html_page("Home")),
                "https://example.com/p1": (200, {"Content-Type": "text/html"}, html_page("P1")),
                "https://example.com/robots.txt": (404, {}, b""),
            }
        )
        client = HttpClient(_extra_handlers=[handler])
        config = CrawlConfig(seed_url="https://example.com/", request_delay=60.0)
        crawler = Crawler(config, http_client=client)

        # Prime host so next request requires 60.0s delay
        crawler._next_allowed_time["example.com"] = time.monotonic() + 60.0

        # Synchronization events to confirm wait entry and trigger cancellation
        worker_in_wait = threading.Event()
        original_wait = crawler.cancellation_token._event.wait

        def spy_wait(timeout: float | None = None) -> bool:
            worker_in_wait.set()
            return original_wait(timeout=timeout)

        setattr(crawler.cancellation_token._event, "wait", spy_wait)

        result_container: dict[str, CrawledPage | None] = {"page": None}

        def run_worker() -> None:
            result_container["page"] = crawler._crawl_single_page(
                "https://example.com/p1", depth=1
            )

        worker_thread = threading.Thread(target=run_worker)
        worker_thread.start()

        # Deterministically wait until worker has actually entered the pacing wait
        entered = worker_in_wait.wait(timeout=2.0)
        assert entered is True, "Worker thread failed to enter pacing wait"

        # Explicitly trigger cancellation while worker is blocked in pacing wait
        crawler.cancel()

        # Confirm the worker is unblocked and finishes immediately
        worker_thread.join(timeout=2.0)
        assert not worker_thread.is_alive(), "Worker thread remained blocked after cancellation"

        page = result_container["page"]
        assert page is not None
        assert page.success is False
        assert page.error_type == "Cancelled"
        assert page.error == "Crawl cancelled"

        # Crucial: verify HTTP GET for /p1 was NOT issued
        requested_urls = [r.full_url for r in handler.recorded_requests]
        assert "https://example.com/p1" not in requested_urls


class TestCrawlerRetainPagesStreaming:
    """Verifies backward compatibility and streaming mode behavior of retain_pages."""

    def test_default_retain_pages_is_true(self) -> None:
        seed = "https://example.com/"
        responses = {
            seed: (200, {"Content-Type": "text/html"}, html_page("Home", ["/p1"])),
            "https://example.com/p1": (200, {"Content-Type": "text/html"}, html_page("P1")),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, max_pages=5)
        crawler = Crawler(config, http_client=client)

        assert crawler.retain_pages is True
        result = crawler.run()
        assert len(result.pages) == 2
        assert result.stats.pages_crawled == 2
        assert result.pages[0].url == seed

    def test_streaming_mode_retain_pages_false_releases_pages(self) -> None:
        seed = "https://example.com/"
        responses = {
            seed: (200, {"Content-Type": "text/html"}, html_page("Home", ["/p1", "/p2"])),
            "https://example.com/p1": (200, {"Content-Type": "text/html"}, html_page("P1")),
            "https://example.com/p2": (200, {"Content-Type": "text/html"}, html_page("P2")),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, max_pages=10, retain_pages=False)
        received_callbacks: list[str] = []

        def on_crawled(page: CrawledPage) -> None:
            received_callbacks.append(page.url)

        crawler = Crawler(config, http_client=client, on_page_crawled=on_crawled)
        assert crawler.retain_pages is False

        result = crawler.run()
        # Pages are NOT retained in result.pages
        assert len(result.pages) == 0
        # Statistics remain 100% accurate
        assert result.stats.pages_crawled == 3
        assert result.stats.pages_success == 3
        assert result.stats.urls_discovered == 3
        # Callbacks received every page object during execution
        assert set(received_callbacks) == {seed, "https://example.com/p1", "https://example.com/p2"}
        # Discovered URLs and status remain accurate
        assert result.status == CrawlStatus.COMPLETED

    def test_streaming_mode_max_pages_reached(self) -> None:
        seed = "https://example.com/"
        responses = {
            seed: (200, {"Content-Type": "text/html"}, html_page("Home", ["/p1", "/p2", "/p3"])),
            "https://example.com/p1": (200, {"Content-Type": "text/html"}, html_page("P1")),
            "https://example.com/p2": (200, {"Content-Type": "text/html"}, html_page("P2")),
            "https://example.com/p3": (200, {"Content-Type": "text/html"}, html_page("P3")),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, max_pages=2, retain_pages=False)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()
        assert len(result.pages) == 0
        assert result.stats.pages_crawled == 2
        assert result.status == CrawlStatus.MAX_PAGES_REACHED

    def test_streaming_mode_concurrent_execution(self) -> None:
        seed = "https://example.com/"
        responses = {
            seed: (200, {"Content-Type": "text/html"}, html_page("Home", ["/p1", "/p2"])),
            "https://example.com/p1": (200, {"Content-Type": "text/html"}, html_page("P1")),
            "https://example.com/p2": (200, {"Content-Type": "text/html"}, html_page("P2")),
            "https://example.com/robots.txt": (404, {}, b""),
        }
        client = make_mock_client(responses)
        config = CrawlConfig(seed_url=seed, max_pages=10, concurrency=2, retain_pages=False)
        crawler = Crawler(config, http_client=client)

        result = crawler.run()
        assert len(result.pages) == 0
        assert result.stats.pages_crawled == 3
        assert result.status == CrawlStatus.COMPLETED

