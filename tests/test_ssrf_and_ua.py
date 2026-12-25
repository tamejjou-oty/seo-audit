"""Security regression tests for SSRF protection and truthful crawler User-Agent."""

from __future__ import annotations

import ipaddress
import urllib.error
import urllib.request
from http.client import HTTPMessage

import pytest

from engine.crawler.http_client import (
    DEFAULT_USER_AGENT,
    HttpClient,
    TrackingRedirectHandler,
    check_ssrf_url,
)


def test_default_user_agent_is_truthful_without_localhost_url() -> None:
    assert "SEO-Top-Audit-Desktop" in DEFAULT_USER_AGENT
    assert "localhost" not in DEFAULT_USER_AGENT.lower()
    assert "SEOAuditBot/0.1" not in DEFAULT_USER_AGENT


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://169.254.170.2/v2/credentials",
        "http://[fd00:ec2::254]/latest/meta-data/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://10.0.0.1/admin",
        "http://172.16.5.10/",
        "http://192.168.1.1/",
        "http://[fe80::1]/",
        "http://0.0.0.0/",
        "http://[::ffff:169.254.169.254]/",
        "http://127.0.0.1:8080/internal",
        "http://[::1]:8080/internal",
    ],
)
def test_ssrf_blocks_metadata_private_reserved_and_disallowed_loopback(url: str) -> None:
    reason = check_ssrf_url(url, allow_loopback=False)
    assert reason is not None, f"Expected SSRF block for {url}"


def test_ssrf_allows_loopback_only_when_explicitly_enabled() -> None:
    assert check_ssrf_url("http://127.0.0.1:8000/", allow_loopback=True) is None
    assert check_ssrf_url("http://[::1]:8000/", allow_loopback=True) is None
    # Cloud metadata MUST remain blocked even when allow_loopback=True
    assert check_ssrf_url("http://169.254.169.254/latest/meta-data/", allow_loopback=True) is not None
    assert check_ssrf_url("http://10.0.0.1/", allow_loopback=True) is not None


def test_ssrf_blocks_public_redirect_to_metadata_and_loopback() -> None:
    handler = TrackingRedirectHandler(max_redirects=5, follow_redirects=True, allow_loopback=False)
    req = urllib.request.Request("https://public.example/start")
    headers = HTTPMessage()
    with pytest.raises(urllib.error.URLError, match="SSRFBlockedError"):
        handler.redirect_request(
            req, None, 302, "Found", headers, "http://169.254.169.254/latest/meta-data/"
        )
    assert handler.ssrf_block_reason is not None


def test_http_client_blocks_metadata_endpoint_without_network() -> None:
    client = HttpClient()
    resp = client.get("http://169.254.169.254/latest/meta-data/")
    assert resp.status_code is None
    assert resp.error_type == "SSRFBlockedError"
    assert "metadata" in (resp.error or "").lower()
