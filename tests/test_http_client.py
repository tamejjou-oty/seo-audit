"""Unit tests for the SEO crawler HTTP client using mocked responses."""

from __future__ import annotations

import gzip
import io
import socket
import ssl
import urllib.error
import urllib.request
import urllib.response
import zlib
from http.client import HTTPMessage
from typing import Any

import pytest

from engine.crawler.http_client import (
    DEFAULT_USER_AGENT,
    HttpClient,
    HttpResponse,
    RedirectRecord,
)


class MockBytesStream(io.BytesIO):
    """BytesIO stream with a .msg attribute required by urllib's response processor."""

    def __init__(self, data: bytes = b"", msg: str = "OK"):
        super().__init__(data)
        self.msg = msg


class MockTransportHandler(urllib.request.BaseHandler):
    """Custom urllib handler to simulate HTTP responses and network errors without internet."""

    handler_order = 100

    def __init__(
        self,
        responses: dict[str, tuple[int, dict[str, str], bytes]] | None = None,
        exceptions: dict[str, Exception] | None = None,
    ):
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
            raise urllib.error.HTTPError(
                url, status, f"HTTP {status}", msg_headers, stream
            )

        return urllib.response.addinfourl(stream, msg_headers, url, status)


class TestHttpClientBasicRequests:
    """Tests for basic HTTP GET and HEAD requests."""

    def test_successful_get_request(self):
        body = b"<html><head><title>Test Page</title></head><body><h1>Hello</h1></body></html>"
        headers = {"Content-Type": "text/html; charset=utf-8", "Server": "TestServer/1.0"}
        mock = MockTransportHandler({"http://example.com/page": (200, headers, body)})

        client = HttpClient(_extra_handlers=[mock])
        resp = client.get("http://example.com/page")

        assert isinstance(resp, HttpResponse)
        assert resp.status_code == 200
        assert resp.is_success is True
        assert resp.is_client_error is False
        assert resp.is_server_error is False
        assert resp.is_redirect is False
        assert resp.content == body
        assert "<h1>Hello</h1>" in resp.text
        assert resp.content_type == "text/html"
        assert resp.get_header("Server") == "TestServer/1.0"
        assert resp.get_header("server") == "TestServer/1.0"
        assert resp.response_time_ms >= 0.0
        assert resp.error is None
        assert resp.final_url == "http://example.com/page"

    def test_successful_head_request(self):
        headers = {"Content-Type": "text/html", "Content-Length": "1024"}
        mock = MockTransportHandler({"http://example.com/": (200, headers, b"ignored")})

        client = HttpClient(_extra_handlers=[mock])
        resp = client.head("http://example.com/")

        assert resp.status_code == 200
        assert resp.is_success is True
        # HEAD requests do not download body content
        assert resp.content == b""
        assert resp.text == ""
        assert resp.get_header("Content-Length") == "1024"

    def test_http_404_not_found(self):
        headers = {"Content-Type": "text/html"}
        body = b"<h1>404 Not Found</h1>"
        mock = MockTransportHandler({"http://example.com/missing": (404, headers, body)})

        client = HttpClient(_extra_handlers=[mock])
        resp = client.get("http://example.com/missing")

        assert resp.status_code == 404
        assert resp.is_success is False
        assert resp.is_client_error is True
        assert resp.is_server_error is False
        assert resp.content == body
        assert resp.error_type == "HTTPError"
        assert "404" in (resp.error or "")

    def test_http_500_server_error(self):
        headers = {"Content-Type": "text/plain"}
        body = b"Internal Server Error"
        mock = MockTransportHandler({"http://example.com/error": (500, headers, body)})

        client = HttpClient(_extra_handlers=[mock])
        resp = client.get("http://example.com/error")

        assert resp.status_code == 500
        assert resp.is_success is False
        assert resp.is_server_error is True
        assert resp.is_client_error is False
        assert resp.error_type == "HTTPError"

    def test_http_403_forbidden(self):
        mock = MockTransportHandler({"http://example.com/admin": (403, {}, b"Forbidden")})
        client = HttpClient(_extra_handlers=[mock])
        resp = client.get("http://example.com/admin")

        assert resp.status_code == 403
        assert resp.is_client_error is True


class TestHttpClientRedirects:
    """Tests for redirect handling and history preservation."""

    def test_single_redirect_followed(self):
        mock = MockTransportHandler({
            "http://example.com/old": (301, {"Location": "http://example.com/new"}, b""),
            "http://example.com/new": (200, {"Content-Type": "text/html"}, b"Arrived at new!"),
        })

        client = HttpClient(_extra_handlers=[mock])
        resp = client.get("http://example.com/old")

        assert resp.status_code == 200
        assert resp.final_url == "http://example.com/new"
        assert resp.is_redirect is True
        assert resp.content == b"Arrived at new!"
        assert len(resp.redirect_history) == 1

        record = resp.redirect_history[0]
        assert isinstance(record, RedirectRecord)
        assert record.url == "http://example.com/old"
        assert record.status_code == 301
        assert record.target_url == "http://example.com/new"
        assert "location" in record.headers

    def test_multi_hop_redirect_chain(self):
        mock = MockTransportHandler({
            "http://example.com/step1": (301, {"Location": "http://example.com/step2"}, b""),
            "http://example.com/step2": (302, {"Location": "http://example.com/step3"}, b""),
            "http://example.com/step3": (307, {"Location": "http://example.com/final"}, b""),
            "http://example.com/final": (200, {}, b"Final destination"),
        })

        client = HttpClient(_extra_handlers=[mock])
        resp = client.get("http://example.com/step1")

        assert resp.status_code == 200
        assert resp.final_url == "http://example.com/final"
        assert len(resp.redirect_history) == 3
        assert [r.status_code for r in resp.redirect_history] == [301, 302, 307]
        assert [r.url for r in resp.redirect_history] == [
            "http://example.com/step1",
            "http://example.com/step2",
            "http://example.com/step3",
        ]

    def test_relative_redirect_location_resolved(self):
        mock = MockTransportHandler({
            "http://example.com/blog/old-post": (301, {"Location": "/blog/new-post"}, b""),
            "http://example.com/blog/new-post": (200, {}, b"Post content"),
        })

        client = HttpClient(_extra_handlers=[mock])
        resp = client.get("http://example.com/blog/old-post")

        assert resp.status_code == 200
        assert resp.final_url == "http://example.com/blog/new-post"
        assert resp.redirect_history[0].target_url == "http://example.com/blog/new-post"

    def test_follow_redirects_disabled(self):
        mock = MockTransportHandler({
            "http://example.com/old": (301, {"Location": "http://example.com/new"}, b"Redirecting"),
        })

        client = HttpClient(follow_redirects=False, _extra_handlers=[mock])
        resp = client.get("http://example.com/old")

        assert resp.status_code == 301
        assert resp.is_redirect is True
        assert resp.error is None
        assert resp.get_header("Location") == "http://example.com/new"
        assert len(resp.redirect_history) == 1

    def test_exceeded_max_redirects_loop(self):
        mock = MockTransportHandler({
            "http://example.com/loop1": (302, {"Location": "http://example.com/loop2"}, b""),
            "http://example.com/loop2": (302, {"Location": "http://example.com/loop1"}, b""),
        })

        # Set max_redirects to 3
        client = HttpClient(max_redirects=3, _extra_handlers=[mock])
        resp = client.get("http://example.com/loop1")

        assert resp.is_success is False
        assert resp.error_type == "TooManyRedirectsError"
        assert "Exceeded maximum redirects" in (resp.error or "")
        assert len(resp.redirect_history) >= 3


class TestHttpClientNetworkErrors:
    """Tests for timeouts, connection errors, and SSL failures without crashing."""

    def test_timeout_error(self):
        mock = MockTransportHandler(
            exceptions={"http://example.com/timeout": socket.timeout("timed out")}
        )

        client = HttpClient(_extra_handlers=[mock])
        resp = client.get("http://example.com/timeout")

        assert resp.status_code is None
        assert resp.is_success is False
        assert resp.error_type == "TimeoutError"
        assert "timed out" in (resp.error or "").lower()

    def test_connection_refused_error(self):
        mock = MockTransportHandler(
            exceptions={
                "http://example.com/down": urllib.error.URLError(
                    reason="[Errno 111] Connection refused"
                )
            }
        )

        client = HttpClient(_extra_handlers=[mock])
        resp = client.get("http://example.com/down")

        assert resp.status_code is None
        assert resp.is_success is False
        assert resp.error_type == "ConnectionError"
        assert "Connection refused" in (resp.error or "")

    def test_ssl_certificate_error(self):
        mock = MockTransportHandler(
            exceptions={
                "https://expired.example.com/": ssl.SSLError(
                    "CERTIFICATE_VERIFY_FAILED: certificate has expired"
                )
            }
        )

        client = HttpClient(_extra_handlers=[mock])
        resp = client.get("https://expired.example.com/")

        assert resp.status_code is None
        assert resp.is_success is False
        assert resp.error_type == "SSLError"
        assert "expired" in (resp.error or "")

    @pytest.mark.parametrize(
        "invalid_url",
        [
            "",
            "   ",
            "not-a-url",
            "ftp://example.com",
            "javascript:void(0)",
            "mailto:test@example.com",
            "https://",
            "https://example.com:notaport",
            "https://example.com:99999",
        ],
    )
    def test_invalid_urls_fail_safely(self, invalid_url: Any):
        client = HttpClient()
        resp = client.get(invalid_url)

        assert resp.status_code is None
        assert resp.is_success is False
        assert resp.error_type == "InvalidURLError"
        assert "Invalid URL" in (resp.error or "")


class TestDecompressionAndEncoding:
    """Tests for transparent gzip/deflate decompression and charset handling."""

    def test_gzip_content_decompression(self):
        plain_text = "This is a gzipped SEO response payload containing valuable keywords."
        compressed = gzip.compress(plain_text.encode("utf-8"))

        headers = {
            "Content-Type": "text/plain; charset=utf-8",
            "Content-Encoding": "gzip",
        }
        mock = MockTransportHandler({"http://example.com/gzipped": (200, headers, compressed)})

        client = HttpClient(_extra_handlers=[mock])
        resp = client.get("http://example.com/gzipped")

        assert resp.status_code == 200
        assert resp.text == plain_text
        assert resp.content == plain_text.encode("utf-8")

    def test_deflate_content_decompression(self):
        plain_text = "This is a deflated SEO response payload."
        compressed = zlib.compress(plain_text.encode("utf-8"))

        headers = {
            "Content-Type": "text/plain",
            "Content-Encoding": "deflate",
        }
        mock = MockTransportHandler({"http://example.com/deflated": (200, headers, compressed)})

        client = HttpClient(_extra_handlers=[mock])
        resp = client.get("http://example.com/deflated")

        assert resp.status_code == 200
        assert resp.text == plain_text

    def test_charset_iso_8859_1_decoding(self):
        # Text with German umlauts encoded in latin-1 / ISO-8859-1
        text_with_umlauts = "München und Nürnberg SEO Prüfung"
        latin1_bytes = text_with_umlauts.encode("iso-8859-1")

        headers = {"Content-Type": "text/html; charset=iso-8859-1"}
        mock = MockTransportHandler({"http://example.com/german": (200, headers, latin1_bytes)})

        client = HttpClient(_extra_handlers=[mock])
        resp = client.get("http://example.com/german")

        assert resp.status_code == 200
        assert resp.text == text_with_umlauts


class TestClientConfiguration:
    """Tests for headers, user agent, and payload size limitations."""

    def test_custom_user_agent_and_headers(self):
        mock = MockTransportHandler({"http://example.com/headers": (200, {}, b"ok")})

        custom_ua = "CustomSEOBot/2.0"
        client = HttpClient(
            user_agent=custom_ua,
            default_headers={"X-Workspace-ID": "ws-123"},
            _extra_handlers=[mock],
        )

        client.get("http://example.com/headers", headers={"X-Trace": "xyz"})

        assert len(mock.recorded_requests) == 1
        req = mock.recorded_requests[0]
        assert req.get_header("User-agent") == custom_ua
        assert req.get_header("X-workspace-id") == "ws-123"
        assert req.get_header("X-trace") == "xyz"

    def test_default_user_agent(self):
        mock = MockTransportHandler({"http://example.com/": (200, {}, b"ok")})
        client = HttpClient(_extra_handlers=[mock])
        client.get("http://example.com/")

        assert len(mock.recorded_requests) == 1
        req = mock.recorded_requests[0]
        assert req.get_header("User-agent") == DEFAULT_USER_AGENT

    def test_max_response_size_protection(self):
        # 100 KB payload
        large_body = b"A" * 102400
        mock = MockTransportHandler({"http://example.com/large": (200, {}, large_body)})

        # Limit client to 10 KB (10240 bytes)
        client = HttpClient(max_response_size=10240, _extra_handlers=[mock])
        resp = client.get("http://example.com/large")

        assert resp.status_code == 200
        assert len(resp.content) == 10240

    def test_http_error_stream_closed_cleanly(self):
        class TrackedBytesStream(io.BytesIO):
            def __init__(self, data: bytes = b"", msg: str = "Error"):
                super().__init__(data)
                self.msg = msg
                self.closed_called = False

            def close(self):
                self.closed_called = True
                super().close()

        tracked_stream = TrackedBytesStream(b"Not Found Error Body")

        class ErrorHandler(urllib.request.BaseHandler):
            def http_open(self, req):
                raise urllib.error.HTTPError(
                    req.full_url, 404, "Not Found", HTTPMessage(), tracked_stream
                )

        client = HttpClient(_extra_handlers=[ErrorHandler()])
        resp = client.get("http://example.com/not-found")

        assert resp.status_code == 404
        assert resp.content == b"Not Found Error Body"
        assert tracked_stream.closed_called is True


class TestCrawlerSSLContextSecurity:
    """Tests verifying TLS certificate verification and CA store integrity."""

    def test_resolve_trusted_ca_bundle_returns_valid_path(self):
        from engine.crawler.http_client import resolve_trusted_ca_bundle
        import os

        cafile = resolve_trusted_ca_bundle()
        assert cafile is not None, "Failed to locate system or bundled Mozilla CA bundle"
        assert os.path.isfile(cafile), f"CA bundle file path does not exist: {cafile}"
        assert os.path.getsize(cafile) > 10000, "CA bundle file appears truncated"

    def test_create_crawler_ssl_context_strict_mode(self):
        from engine.crawler.http_client import create_crawler_ssl_context

        ctx = create_crawler_ssl_context(verify_ssl=True)
        assert ctx.verify_mode == ssl.CERT_REQUIRED
        assert ctx.check_hostname is True
        # Verify both Mozilla roots and/or Windows store certs are loaded
        ca_certs = ctx.get_ca_certs()
        assert len(ca_certs) >= 40, f"Expected CA certificates loaded, got {len(ca_certs)}"

    def test_create_crawler_ssl_context_unverified_mode(self):
        from engine.crawler.http_client import create_crawler_ssl_context

        ctx = create_crawler_ssl_context(verify_ssl=False)
        assert ctx.verify_mode == ssl.CERT_NONE
        assert ctx.check_hostname is False

    def test_http_client_uses_strict_context_by_default(self):
        client = HttpClient()
        assert client.verify_ssl is True
        assert client._ssl_context.verify_mode == ssl.CERT_REQUIRED
        assert client._ssl_context.check_hostname is True

    def test_parse_retry_after_integer_and_date(self):
        from engine.crawler.http_client import parse_retry_after
        from datetime import datetime, timezone, timedelta
        from email.utils import format_datetime

        assert parse_retry_after("5") == 5.0
        assert parse_retry_after("0") == 0.0
        assert parse_retry_after(None) is None
        assert parse_retry_after("invalid-value") is None

        future = datetime.now(timezone.utc) + timedelta(seconds=60)
        formatted_date = format_datetime(future)
        parsed = parse_retry_after(formatted_date)
        assert parsed is not None
        assert 50.0 <= parsed <= 70.0

    def test_http_client_retries_429_with_retry_after(self):
        from engine.crawler.http_client import parse_retry_after
        attempts = 0

        class Mock429Handler(urllib.request.BaseHandler):
            def http_open(self, req):
                nonlocal attempts
                attempts += 1
                msg_headers = HTTPMessage()
                if attempts == 1:
                    msg_headers.add_header("Retry-After", "0")
                    msg_headers.add_header("Content-Type", "text/plain")
                    raise urllib.error.HTTPError(
                        req.full_url, 429, "Too Many Requests", msg_headers, MockBytesStream(b"Rate limited", "Too Many Requests")
                    )
                msg_headers.add_header("Content-Type", "text/plain")
                resp = urllib.response.addinfourl(MockBytesStream(b"Success after retry", "OK"), msg_headers, req.full_url, 200)
                return resp

        client = HttpClient(max_retries=2, backoff_factor=0.01, max_backoff_seconds=0.1, _extra_handlers=[Mock429Handler()])
        res = client.get("http://mock-rate-limit.local/")
        assert res.status_code == 200
        assert res.content == b"Success after retry"
        assert res.retry_count == 1
        assert attempts == 2
