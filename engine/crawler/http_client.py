"""HTTP Client module for the SEO crawler.

Provides a robust, non-crashing HTTP client tailored for SEO auditing:
- HTTP and HTTPS protocol support
- Safe connection error and timeout handling
- Comprehensive redirect tracking and history preservation
- Response metrics (status, headers, content, response time in ms)
- Configurable User-Agent, timeout, and redirect policies
- Transparent gzip / deflate content decompression
- Protection against oversized payloads
"""

from __future__ import annotations

import gzip
import io
import ipaddress
import os
import random
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.response
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPMessage
from typing import Final, Sequence

from engine.common.url_utils import is_valid_url, resolve_url

DEFAULT_USER_AGENT: Final[str] = (
    "Mozilla/5.0 (compatible; SEO-Top-Audit-Desktop/1.0)"
)

_METADATA_HOSTNAMES: Final[frozenset[str]] = frozenset({
    "metadata.google.internal",
    "metadata.goog",
    "instance-data",
})
_METADATA_IPS: Final[frozenset[str]] = frozenset({
    "169.254.169.254",
    "169.254.170.2",
    "fd00:ec2::254",
})


def _is_loopback_host(hostname: str) -> bool:
    h = (hostname or "").strip().lower().rstrip(".").strip("[]")
    if h == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(h)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        return ip.is_loopback
    except ValueError:
        return False


def _validate_ssrf_ip(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    allow_loopback: bool = False,
) -> str | None:
    """Return block reason string if IP is disallowed for SSRF safety, else None."""
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    if str(ip_obj) in _METADATA_IPS:
        return f"Blocked cloud metadata endpoint ({ip_obj})"
    if ip_obj.is_link_local:
        return f"Blocked link-local address ({ip_obj})"
    if ip_obj.is_unspecified:
        return f"Blocked unspecified address ({ip_obj})"
    if ip_obj.is_multicast:
        return f"Blocked multicast address ({ip_obj})"
    if ip_obj.is_loopback:
        if not allow_loopback:
            return f"Blocked loopback address ({ip_obj})"
        return None
    if ip_obj.is_private or ip_obj.is_reserved:
        return f"Blocked private/reserved address ({ip_obj})"
    return None


def check_ssrf_url(url: str, *, allow_loopback: bool = False) -> str | None:
    """Validate URL hostname and resolved IPs against SSRF targets.

    Returns a descriptive block reason string if blocked, or None if allowed.
    """
    parsed = urllib.parse.urlsplit(url or "")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        return "Missing hostname"
    if host in _METADATA_HOSTNAMES:
        return f"Blocked cloud metadata hostname ({host})"

    # Direct IP literal check
    try:
        ip_lit = ipaddress.ip_address(host.strip("[]"))
        return _validate_ssrf_ip(ip_lit, allow_loopback=allow_loopback)
    except ValueError:
        pass

    # If hostname resolves via DNS, validate every resolved IPv4/IPv6 address
    try:
        infos = socket.getaddrinfo(host, parsed.port or None, type=socket.SOCK_STREAM)
    except socket.gaierror:
        # Let normal HTTP error handling report DNS failures cleanly
        return None
    for info in infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        raw_ip = sockaddr[0]
        try:
            ip_obj = ipaddress.ip_address(raw_ip)
        except ValueError:
            continue
        reason = _validate_ssrf_ip(ip_obj, allow_loopback=allow_loopback)
        if reason is not None:
            return reason
    return None


@dataclass(frozen=True, slots=True)
class RedirectRecord:
    """Record of a single HTTP redirection step."""

    url: str
    status_code: int
    target_url: str
    headers: dict[str, str]


@dataclass(slots=True)
class HttpResponse:
    """Encapsulates the result of an HTTP request for SEO auditing."""

    url: str
    final_url: str
    status_code: int | None
    headers: dict[str, str]
    content: bytes
    response_time_ms: float
    redirect_history: list[RedirectRecord] = field(default_factory=list)
    error: str | None = None
    error_type: str | None = None
    retry_count: int = 0

    @property
    def is_success(self) -> bool:
        """True if the request returned a 2xx status code without error."""
        return self.status_code is not None and 200 <= self.status_code < 300 and self.error is None

    @property
    def is_redirect(self) -> bool:
        """True if any redirects occurred or a 3xx status code was returned."""
        if bool(self.redirect_history):
            return True
        return self.status_code is not None and 300 <= self.status_code < 400

    @property
    def is_client_error(self) -> bool:
        """True if status code is in the 4xx range."""
        return self.status_code is not None and 400 <= self.status_code < 500

    @property
    def is_server_error(self) -> bool:
        """True if status code is in the 5xx range."""
        return self.status_code is not None and 500 <= self.status_code < 600

    @property
    def content_type(self) -> str:
        """Normalized MIME type from Content-Type header (e.g. 'text/html')."""
        raw = self.headers.get("content-type", "")
        return raw.split(";")[0].strip().lower()

    @property
    def text(self) -> str:
        """Decoded response body as string."""
        if not self.content:
            return ""
        encoding = self._detect_encoding()
        try:
            return self.content.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            return self.content.decode("utf-8", errors="replace")

    def get_header(self, name: str, default: str | None = None) -> str | None:
        """Case-insensitive header lookup."""
        return self.headers.get(name.lower(), default)

    def _detect_encoding(self) -> str:
        raw_header = self.headers.get("content-type", "")
        if "charset=" in raw_header.lower():
            parts = raw_header.lower().split("charset=")
            if len(parts) > 1:
                charset = parts[1].split(";")[0].strip().strip("\"'")
                if charset:
                    return charset
        return "utf-8"


class TrackingRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Intercepts and records HTTP redirects for audit reporting."""

    def __init__(
        self,
        max_redirects: int = 10,
        follow_redirects: bool = True,
        allow_loopback: bool = False,
    ):
        super().__init__()
        self.max_redirects = max_redirects
        self.follow_redirects = follow_redirects
        self.allow_loopback = allow_loopback
        self.history: list[RedirectRecord] = []
        self.ssrf_block_reason: str | None = None

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: io.BufferedIOBase | None,
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        raw_headers = dict(headers.items()) if headers else {}
        clean_headers = {k.lower(): v for k, v in raw_headers.items()}
        resolved_target = resolve_url(req.full_url, newurl) or newurl

        self.history.append(
            RedirectRecord(
                url=req.full_url,
                status_code=code,
                target_url=resolved_target,
                headers=clean_headers,
            )
        )

        if not self.follow_redirects:
            return None

        if len(self.history) >= self.max_redirects:
            return None

        # SSRF guard on every redirect hop
        block_reason = check_ssrf_url(resolved_target, allow_loopback=self.allow_loopback)
        if block_reason is not None:
            self.ssrf_block_reason = block_reason
            raise urllib.error.URLError(f"SSRFBlockedError: {block_reason}")

        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _decompress_content(content: bytes, content_encoding: str) -> bytes:
    """Decompress gzip or deflate encoded response body."""
    if not content:
        return content
    encoding = content_encoding.lower().strip()
    try:
        if "gzip" in encoding:
            return gzip.decompress(content)
        if "deflate" in encoding:
            try:
                return zlib.decompress(content)
            except zlib.error:
                # Fallback for raw deflate stream without zlib wrapper
                return zlib.decompress(content, -zlib.MAX_WBITS)
    except Exception:
        # On decompression failure, return the raw bytes
        return content
    return content


def _read_response_body(response: urllib.response.addinfourl, max_size: int) -> bytes:
    """Read response content up to max_size bytes to prevent memory exhaustion."""
    chunks: list[bytes] = []
    total = 0
    buffer_size = 64 * 1024  # 64 KB
    while total < max_size:
        to_read = min(buffer_size, max_size - total)
        chunk = response.read(to_read)
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks)


def resolve_trusted_ca_bundle() -> str | None:
    """Resolve the path to the system or bundled Mozilla CA certificate store.

    Checks SSL_CERT_FILE environment variable, certifi package, and bundled
    pip._vendor.certifi package.
    """
    env_ca = os.environ.get("SSL_CERT_FILE")
    if env_ca and os.path.isfile(env_ca):
        return env_ca

    try:
        import certifi

        where_path = certifi.where()
        if os.path.isfile(where_path):
            return where_path
    except ImportError:
        pass

    try:
        import pip._vendor.certifi as pip_certifi  # type: ignore[import-not-found]

        where_path = pip_certifi.where()
        if os.path.isfile(where_path):
            return where_path
    except ImportError:
        pass

    return None


def create_crawler_ssl_context(*, verify_ssl: bool = True) -> ssl.SSLContext:
    """Create a securely configured SSLContext for the SEO crawler.

    When verify_ssl is True:
    - Loads the trusted CA bundle (Mozilla root certificates via certifi).
    - Loads local platform certificates (Windows Crypt32 root/enterprise store).
    - Enforces CERT_REQUIRED and hostname verification without weakening TLS.

    When verify_ssl is False:
    - Creates an unverified context (CERT_NONE) only when explicitly configured.
    """
    if not verify_ssl:
        return ssl._create_unverified_context()

    cafile = resolve_trusted_ca_bundle()
    context = ssl.create_default_context(cafile=cafile)
    try:
        context.load_default_certs()
    except Exception:
        pass

    return context


def parse_retry_after(raw_value: str | None) -> float | None:
    """Parse HTTP Retry-After header into seconds to wait.

    Supports integer seconds (e.g. '5') and HTTP date formats
    (RFC 7231 / RFC 2616, e.g. 'Wed, 21 Oct 2026 07:28:00 GMT').
    """
    if not raw_value:
        return None
    val = raw_value.strip()
    if val.isdigit():
        return max(0.0, float(val))
    try:
        dt = parsedate_to_datetime(val)
        now = datetime.now(timezone.utc)
        diff = (dt - now).total_seconds()
        return max(0.0, diff)
    except Exception:
        return None


class HttpClient:
    """Production-grade HTTP client optimized for SEO crawling."""

    def __init__(
        self,
        *,
        user_agent: str = DEFAULT_USER_AGENT,
        timeout: float = 15.0,
        max_redirects: int = 10,
        follow_redirects: bool = True,
        verify_ssl: bool = True,
        max_response_size: int = 20 * 1024 * 1024,  # 20 MB
        default_headers: dict[str, str] | None = None,
        max_retries: int = 3,
        backoff_factor: float = 1.0,
        max_backoff_seconds: float = 10.0,
        _extra_handlers: Sequence[urllib.request.BaseHandler] | None = None,
    ):
        self.user_agent = user_agent
        self.timeout = timeout
        self.max_redirects = max_redirects
        self.follow_redirects = follow_redirects
        self.verify_ssl = verify_ssl
        self.max_response_size = max_response_size
        self.default_headers = default_headers or {}
        self.max_retries = max(0, max_retries)
        self.backoff_factor = max(0.1, backoff_factor)
        self.max_backoff_seconds = max(1.0, max_backoff_seconds)
        self._extra_handlers = list(_extra_handlers) if _extra_handlers else []
        self._ssl_context = create_crawler_ssl_context(verify_ssl=verify_ssl)

    def get(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        follow_redirects: bool | None = None,
    ) -> HttpResponse:
        """Send an HTTP GET request."""
        return self.request(
            "GET",
            url,
            headers=headers,
            timeout=timeout,
            follow_redirects=follow_redirects,
        )

    def head(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        follow_redirects: bool | None = None,
    ) -> HttpResponse:
        """Send an HTTP HEAD request (headers only)."""
        return self.request(
            "HEAD",
            url,
            headers=headers,
            timeout=timeout,
            follow_redirects=follow_redirects,
        )

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        follow_redirects: bool | None = None,
        max_redirects: int | None = None,
    ) -> HttpResponse:
        """Execute an HTTP request and return a structured HttpResponse.

        This method never raises unhandled network exceptions; errors are
        captured gracefully inside the HttpResponse.
        """
        method_upper = method.upper()
        effective_timeout = timeout if timeout is not None else self.timeout
        effective_follow = (
            follow_redirects if follow_redirects is not None else self.follow_redirects
        )
        effective_max_redirects = (
            max_redirects if max_redirects is not None else self.max_redirects
        )

        # Validate URL using url_utils
        if not is_valid_url(url):
            return HttpResponse(
                url=url,
                final_url=url,
                status_code=None,
                headers={},
                content=b"",
                response_time_ms=0.0,
                redirect_history=[],
                error=f"Invalid URL for HTTP crawling: {url!r}",
                error_type="InvalidURLError",
            )

        # SSRF validation on initial URL (loopback permitted only when seed URL itself is loopback)
        seed_host = (urllib.parse.urlsplit(url).hostname or "").strip().lower()
        allow_loopback_for_req = _is_loopback_host(seed_host)
        ssrf_reason = check_ssrf_url(url, allow_loopback=allow_loopback_for_req)
        if ssrf_reason is not None:
            return HttpResponse(
                url=url,
                final_url=url,
                status_code=None,
                headers={},
                content=b"",
                response_time_ms=0.0,
                redirect_history=[],
                error=f"SSRF protection blocked request: {ssrf_reason}",
                error_type="SSRFBlockedError",
            )

        # Prepare request headers
        merged_headers: dict[str, str] = {
            "User-Agent": self.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Encoding": "gzip, deflate",
            **self.default_headers,
            **(headers or {}),
        }

        retries_remaining = self.max_retries
        total_retries = 0

        while True:
            redirect_handler = TrackingRedirectHandler(
                max_redirects=effective_max_redirects,
                follow_redirects=effective_follow,
                allow_loopback=allow_loopback_for_req,
            )

            handlers: list[urllib.request.BaseHandler] = [
                *self._extra_handlers,
                urllib.request.HTTPHandler(),
                urllib.request.HTTPSHandler(context=self._ssl_context),
                redirect_handler,
            ]
            opener = urllib.request.build_opener(*handlers)

            req = urllib.request.Request(
                url,
                headers=merged_headers,
                method=method_upper,
            )

            start_time = time.perf_counter()

            try:
                with opener.open(req, timeout=effective_timeout) as resp:
                    elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
                    final_url = resp.geturl()
                    status_code = getattr(resp, "status", getattr(resp, "code", 200))
                    raw_headers = dict(resp.headers.items()) if resp.headers else {}
                    clean_headers = {k.lower(): v for k, v in raw_headers.items()}

                    if status_code in (429, 503) and retries_remaining > 0:
                        retries_remaining -= 1
                        total_retries += 1
                        delay = parse_retry_after(clean_headers.get("retry-after"))
                        if delay is None:
                            delay = min(
                                self.max_backoff_seconds,
                                self.backoff_factor * (2 ** (total_retries - 1)) + random.uniform(0.05, 0.2),
                            )
                        else:
                            delay = min(self.max_backoff_seconds, delay)
                        time.sleep(delay)
                        continue

                    if method_upper == "HEAD":
                        content = b""
                    else:
                        raw_content = _read_response_body(resp, self.max_response_size)
                        content = _decompress_content(
                            raw_content, clean_headers.get("content-encoding", "")
                        )

                    return HttpResponse(
                        url=url,
                        final_url=final_url,
                        status_code=status_code,
                        headers=clean_headers,
                        content=content,
                        response_time_ms=elapsed_ms,
                        redirect_history=redirect_handler.history,
                        retry_count=total_retries,
                    )

            except urllib.error.HTTPError as err:
                elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
                final_url = err.geturl() if hasattr(err, "geturl") else url
                status_code = err.code
                raw_headers = dict(err.headers.items()) if err.headers else {}
                clean_headers = {k.lower(): v for k, v in raw_headers.items()}

                if status_code in (429, 503) and retries_remaining > 0:
                    retries_remaining -= 1
                    total_retries += 1
                    delay = parse_retry_after(clean_headers.get("retry-after"))
                    if delay is None:
                        delay = min(
                            self.max_backoff_seconds,
                            self.backoff_factor * (2 ** (total_retries - 1)) + random.uniform(0.05, 0.2),
                        )
                    else:
                        delay = min(self.max_backoff_seconds, delay)
                    if hasattr(err, "close"):
                        try:
                            err.close()
                        except Exception:
                            pass
                    time.sleep(delay)
                    continue

                try:
                    raw_body = err.read() if hasattr(err, "read") else b""
                    content = _decompress_content(
                        raw_body, clean_headers.get("content-encoding", "")
                    )
                except Exception:
                    content = b""
                finally:
                    if hasattr(err, "close"):
                        try:
                            err.close()
                        except Exception:
                            pass

                if not effective_follow and 300 <= status_code < 400:
                    error_msg = None
                    error_type = None
                elif len(redirect_handler.history) >= effective_max_redirects:
                    error_msg = f"Exceeded maximum redirects ({effective_max_redirects})"
                    error_type = "TooManyRedirectsError"
                else:
                    reason = err.reason if hasattr(err, "reason") else "Error"
                    error_msg = f"HTTP {status_code}: {reason}"
                    error_type = "HTTPError"

                return HttpResponse(
                    url=url,
                    final_url=final_url,
                    status_code=status_code,
                    headers=clean_headers,
                    content=content,
                    response_time_ms=elapsed_ms,
                    redirect_history=redirect_handler.history,
                    error=error_msg,
                    error_type=error_type,
                    retry_count=total_retries,
                )

            except (TimeoutError, socket.timeout):
                elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
                return HttpResponse(
                    url=url,
                    final_url=url,
                    status_code=None,
                    headers={},
                    content=b"",
                    response_time_ms=elapsed_ms,
                    redirect_history=redirect_handler.history,
                    error=f"Request timed out after {effective_timeout}s",
                    error_type="TimeoutError",
                )

            except urllib.error.URLError as err:
                elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
                reason_str = str(err.reason)
                if (
                    isinstance(err.reason, ssl.SSLError)
                    or "ssl" in reason_str.lower()
                    or "certificate verify failed" in reason_str.lower()
                ):
                    err_type = "SSLError"
                elif (
                    isinstance(err.reason, (TimeoutError, socket.timeout))
                    or "timed out" in reason_str.lower()
                ):
                    err_type = "TimeoutError"
                else:
                    err_type = "ConnectionError"

                return HttpResponse(
                    url=url,
                    final_url=url,
                    status_code=None,
                    headers={},
                    content=b"",
                    response_time_ms=elapsed_ms,
                    redirect_history=redirect_handler.history,
                    error=f"Network error: {err.reason}",
                    error_type=err_type,
                )

            except ssl.SSLError as err:
                elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
                return HttpResponse(
                    url=url,
                    final_url=url,
                    status_code=None,
                    headers={},
                    content=b"",
                    response_time_ms=elapsed_ms,
                    redirect_history=redirect_handler.history,
                    error=f"SSL error: {err}",
                    error_type="SSLError",
                )

            except Exception as err:
                elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
                return HttpResponse(
                    url=url,
                    final_url=url,
                    status_code=None,
                    headers={},
                    content=b"",
                    response_time_ms=elapsed_ms,
                    redirect_history=redirect_handler.history,
                    error=f"Unexpected error: {err}",
                    error_type="UnexpectedError",
                )


__all__ = [
    "DEFAULT_USER_AGENT",
    "HttpClient",
    "HttpResponse",
    "RedirectRecord",
    "TrackingRedirectHandler",
    "create_crawler_ssl_context",
    "resolve_trusted_ca_bundle",
]
