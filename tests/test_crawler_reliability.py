"""Regression tests for broken-image verification and JS rendering reliability."""

from __future__ import annotations

import subprocess
from unittest.mock import MagicMock, patch

import pytest

from engine.crawler.crawler import CrawlConfig, Crawler
from engine.crawler.http_client import HttpResponse
from engine.crawler.js_renderer import RendererCapabilities, render_url_locally


def test_max_image_checks_negative_rejected() -> None:
    with pytest.raises(ValueError, match="max_image_checks"):
        CrawlConfig(seed_url="http://example.com/", max_image_checks=-1)


def test_image_verification_classifies_http_timeout_dns_and_cap() -> None:
    html = (
        b"<!doctype html><html><head><title>Images</title></head><body>"
        b'<img src="http://example.com/ok.png">'
        b'<img src="http://example.com/missing.png">'
        b'<img src="http://example.com/slow.png">'
        b'<img src="http://badhost.invalid/dns.png">'
        b'<img src="http://example.com/skipped.png">'
        b"</body></html>"
    )

    def _fake_get(url: str, timeout: float | None = None) -> HttpResponse:
        if url == "http://example.com/":
            return HttpResponse(
                url=url,
                final_url=url,
                status_code=200,
                content=html,
                headers={"Content-Type": "text/html"},
                response_time_ms=5.0,
                redirect_history=[],
            )
        if url.endswith("/ok.png"):
            return HttpResponse(
                url=url,
                final_url=url,
                status_code=200,
                content=b"\x89PNG",
                headers={"Content-Type": "image/png"},
                response_time_ms=5.0,
                redirect_history=[],
            )
        if url.endswith("/missing.png"):
            return HttpResponse(
                url=url,
                final_url=url,
                status_code=404,
                content=b"",
                headers={"Content-Type": "text/html"},
                response_time_ms=5.0,
                redirect_history=[],
                error="HTTP 404 Not Found",
                error_type="HTTPError",
            )
        if url.endswith("/slow.png"):
            raise TimeoutError("Read timed out after 5.0s")
        if "badhost.invalid" in url:
            raise OSError("[Errno 11001] getaddrinfo failed")
        raise AssertionError(f"Should have been skipped by cap: {url}")

    client = MagicMock()
    client.get.side_effect = _fake_get

    res = Crawler(
        CrawlConfig(
            seed_url="http://example.com/",
            max_pages=5,
            concurrency=1,
            respect_robots_txt=False,
            discover_sitemaps=False,
            fetch_site_artifacts=True,
            max_image_checks=4,
        ),
        http_client=client,
    ).run()

    ri = next(a for a in res.site_artifacts if a["artifact_type"] == "rendering_info")
    parsed = ri["parsed"]
    assert len(parsed["broken_images"]) == 1
    assert parsed["broken_images"][0]["image_url"].endswith("/missing.png")
    assert parsed["broken_images"][0]["status_code"] == 404

    errs_by_type = {e["error_type"] for e in parsed["image_check_errors"]}
    assert errs_by_type == {"timeout", "dns_error"}

    iv = parsed["image_verification"]
    assert iv["unique_images_found"] == 5
    assert iv["images_checked"] == 4
    assert iv["images_skipped_cap"] == 1
    assert iv["broken_count"] == 1
    assert iv["network_error_count"] == 2
    assert iv["timeout_count"] == 1
    assert iv["dns_error_count"] == 1


def test_js_renderer_handles_missing_browser_timeout_and_crash() -> None:
    # 1. Missing browser
    with patch(
        "engine.crawler.js_renderer.detect_renderer_capabilities",
        return_value=RendererCapabilities(False, None),
    ):
        r1 = render_url_locally("http://example.com/")
        assert r1.success is False
        assert r1.backend == "unavailable"

    # 2. Timeout
    class TimeoutProc:
        pid = 1002
        returncode = None

        def __init__(self) -> None:
            self._calls = 0

        def communicate(self, timeout=None):
            self._calls += 1
            if self._calls == 1:
                raise subprocess.TimeoutExpired(cmd="chrome", timeout=timeout or 5.0)
            return ("", "")

        def poll(self):
            return None

    with (
        patch(
            "engine.crawler.js_renderer.detect_renderer_capabilities",
            return_value=RendererCapabilities(False, r"C:\Fake\chrome.exe"),
        ),
        patch("engine.crawler.js_renderer.subprocess.Popen", return_value=TimeoutProc()),
        patch("engine.crawler.js_renderer._kill_process_tree"),
    ):
        r2 = render_url_locally("http://example.com/", timeout_seconds=5.0)
        assert r2.success is False
        assert "timed out" in (r2.error or "").lower()

    # 3. Crash (non-zero exit with empty stdout)
    class CrashProc:
        pid = 1003
        returncode = 139

        def communicate(self, timeout=None):
            return ("", "Segmentation fault")

        def poll(self):
            return 139

    with (
        patch(
            "engine.crawler.js_renderer.detect_renderer_capabilities",
            return_value=RendererCapabilities(False, r"C:\Fake\chrome.exe"),
        ),
        patch("engine.crawler.js_renderer.subprocess.Popen", return_value=CrashProc()),
    ):
        r3 = render_url_locally("http://example.com/", timeout_seconds=5.0)
        assert r3.success is False
        assert "Segmentation fault" in (r3.error or "")
