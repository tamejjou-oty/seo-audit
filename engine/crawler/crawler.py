"""Core SEO crawler engine foundation.

Coordinates URL discovery, breadth-first scheduling, concurrency, HTTP fetching,
HTML parsing, robots.txt compliance, and crawl telemetry.
"""

from __future__ import annotations

import logging
import re
import threading
import time
import urllib.parse
import urllib.robotparser
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any, Callable, Final

from engine.common.url_utils import (
    get_hostname,
    is_internal_url,
    is_url_trap,
    is_valid_url,
    normalize_url,
    sanitize_seed_url,
    strip_tracking_params,
)
from engine.crawler.html_parser import ParsedHtml, parse_html
from engine.crawler.http_client import (
    DEFAULT_USER_AGENT,
    HttpClient,
    HttpResponse,
    RedirectRecord,
)

logger = logging.getLogger(__name__)

# Common non-HTML static asset extensions to skip during discovery
_NON_HTML_EXTENSIONS: Final[frozenset[str]] = frozenset({
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".svg",
    ".ico",
    ".bmp",
    ".tiff",
    ".pdf",
    ".zip",
    ".tar",
    ".gz",
    ".rar",
    ".7z",
    ".exe",
    ".bin",
    ".dmg",
    ".mp3",
    ".wav",
    ".ogg",
    ".mp4",
    ".webm",
    ".avi",
    ".mov",
    ".css",
    ".js",
    ".mjs",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
})


class CrawlStatus(str, Enum):
    """Execution status of a crawl job."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    MAX_PAGES_REACHED = "max_pages_reached"
    FAILED = "failed"


@dataclass(slots=True)
class CrawlConfig:
    """Configuration options for a crawl session."""

    seed_url: str
    max_pages: int = 100000
    max_depth: int = 5
    timeout: float = 15.0
    concurrency: int = 2
    user_agent: str = DEFAULT_USER_AGENT
    allow_subdomains: bool = False
    respect_robots_txt: bool = True
    request_delay: float = 0.0
    crawl_non_html: bool = False
    max_redirects: int = 10
    verify_ssl: bool = True
    excluded_patterns: list[str] = field(default_factory=list)
    retain_pages: bool = True
    discover_sitemaps: bool = True
    unlimited_pages: bool = False
    max_retries: int = 2
    strip_tracking: bool = True
    avoid_url_traps: bool = True
    fetch_site_artifacts: bool = True
    render_js: bool = False
    max_js_renders: int = 25
    max_image_checks: int = 1000
    target_country: str | None = None
    target_language: str | None = None
    auth_username: str | None = None
    auth_password: str | None = None
    custom_headers: dict[str, str] = field(default_factory=dict)
    cookies: str | None = None
    list_mode_urls: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        """Validate configuration parameters."""
        if self.max_pages is not None and self.max_pages < 0:
            raise ValueError(f"max_pages must be non-negative, got {self.max_pages}")
        if self.max_depth < 0:
            raise ValueError(f"max_depth must be non-negative, got {self.max_depth}")
        if self.concurrency < 1:
            raise ValueError(f"concurrency must be at least 1, got {self.concurrency}")
        if self.timeout <= 0.0:
            raise ValueError(f"timeout must be positive, got {self.timeout}")
        if self.request_delay < 0.0:
            raise ValueError(f"request_delay must be non-negative, got {self.request_delay}")
        if self.max_retries < 0:
            raise ValueError(f"max_retries must be non-negative, got {self.max_retries}")
        if self.max_image_checks < 0:
            raise ValueError(f"max_image_checks must be non-negative, got {self.max_image_checks}")
        if self.target_country is not None:
            cc = str(self.target_country).strip().upper()
            if not cc:
                self.target_country = None
            elif len(cc) != 2 or not cc.isalpha():
                raise ValueError(
                    f"target_country must be ISO 3166-1 alpha-2 code (e.g. 'US', 'FR', 'MA'), got {self.target_country!r}"
                )
            else:
                self.target_country = cc
        if self.target_language is not None:
            lc = str(self.target_language).strip().lower()
            if not lc:
                self.target_language = None
            elif len(lc) != 2 or not lc.isalpha():
                raise ValueError(
                    f"target_language must be ISO 639-1 code (e.g. 'en', 'fr', 'ar'), got {self.target_language!r}"
                )
            else:
                self.target_language = lc


@dataclass(slots=True)
class CrawledPage:
    """Detailed record of a single visited URL."""

    url: str
    final_url: str
    status_code: int | None
    depth: int
    content_type: str
    response_time_ms: float
    headers: dict[str, str]
    redirect_history: list[RedirectRecord]
    content_length: int
    html_data: ParsedHtml | None
    success: bool
    error: str | None = None
    error_type: str | None = None
    discovered_links: list[str] = field(default_factory=list)


@dataclass(slots=True)
class CrawlStats:
    """Aggregated metrics and timing for a crawl run."""

    pages_crawled: int = 0
    pages_success: int = 0
    pages_failed: int = 0
    pages_skipped: int = 0
    urls_discovered: int = 0
    internal_links_found: int = 0
    external_links_found: int = 0
    start_time: float = 0.0
    end_time: float = 0.0
    duration_seconds: float = 0.0
    sitemaps_discovered: list[str] = field(default_factory=list)


@dataclass(slots=True)
class CrawlResult:
    """Comprehensive outcome of a crawl job."""

    config: CrawlConfig
    status: CrawlStatus
    pages: list[CrawledPage]
    discovered_urls: set[str]
    errors: list[str]
    stats: CrawlStats
    site_artifacts: list[dict[str, Any]] = field(default_factory=list)


class CancellationToken:
    """Thread-safe mechanism to gracefully request crawl cancellation or pause/resume."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._pause_event = threading.Event()
        self._pause_event.set()  # set = running (not paused), clear = paused

    def cancel(self) -> None:
        """Signal that cancellation has been requested."""
        self._event.set()
        self._pause_event.set()  # Unblock any paused threads so they exit cleanly

    def pause(self) -> None:
        """Signal that crawling should pause."""
        self._pause_event.clear()

    def resume(self) -> None:
        """Signal that crawling should resume."""
        self._pause_event.set()

    @property
    def is_cancelled(self) -> bool:
        """True if cancellation was signaled."""
        return self._event.is_set()

    @property
    def is_paused(self) -> bool:
        """True if crawler is currently paused."""
        return not self._pause_event.is_set()

    def wait_if_paused(self, timeout: float | None = None) -> bool:
        """Block until resumed or cancelled. Returns False if cancelled."""
        if not self._pause_event.is_set():
            self._pause_event.wait(timeout=timeout)
        return not self._event.is_set()


class Crawler:
    """High-performance, robust, breadth-first SEO crawler."""

    def __init__(
        self,
        config: CrawlConfig,
        *,
        http_client: HttpClient | None = None,
        cancellation_token: CancellationToken | None = None,
        on_page_crawled: Callable[[CrawledPage], None] | None = None,
        retain_pages: bool | None = None,
        queue_repo: Any | None = None,
        audit_run_id: str | None = None,
    ):
        self.config = config
        self.cancellation_token = cancellation_token or CancellationToken()
        self.on_page_crawled = on_page_crawled
        self.queue_repo = queue_repo
        self.audit_run_id = audit_run_id
        if retain_pages is not None:
            self.retain_pages = bool(retain_pages)
        else:
            self.retain_pages = getattr(config, "retain_pages", True)

        # Instantiate or reuse HTTP client
        if http_client is not None:
            self.http_client = http_client
        else:
            default_headers: dict[str, str] = {}
            if config.custom_headers:
                default_headers.update(
                    {str(k): str(v) for k, v in config.custom_headers.items() if str(k).strip()}
                )
            if config.cookies and str(config.cookies).strip():
                default_headers["Cookie"] = str(config.cookies).strip()
            if config.auth_username:
                import base64

                token = base64.b64encode(
                    f"{config.auth_username}:{config.auth_password or ''}".encode("utf-8")
                ).decode("ascii")
                default_headers["Authorization"] = f"Basic {token}"

            self.http_client = HttpClient(
                user_agent=config.user_agent,
                timeout=config.timeout,
                max_redirects=config.max_redirects,
                verify_ssl=config.verify_ssl,
                default_headers=default_headers or None,
            )

        # Robot User-Agent product token for urllib.robotparser
        self._robot_user_agent = self._extract_robot_user_agent(config.user_agent)

        # Canonical seed URL tracking (updated if root seed redirects to www/non-www variant)
        self._canonical_seed_url: str = config.seed_url

        # Per-host pacing scheduling (avoids holding lock during delay sleep)
        self._pacing_lock = threading.Lock()
        self._next_allowed_time: dict[str, float] = {}
        self._adaptive_delay: float = 0.0

        # Thread-safe single-flight robots.txt cache
        self._robots_lock = threading.Lock()
        self._robots_cache: dict[str, urllib.robotparser.RobotFileParser] = {}
        self._robots_raw_cache: dict[str, str] = {}
        self._robots_fetching: dict[str, threading.Event] = {}
        self._site_artifacts_lock = threading.Lock()
        self._site_artifacts: list[dict[str, Any]] = []
        self._seed_snapshot_lock = threading.Lock()
        self._seed_snapshot: dict[str, Any] | None = None
        # Optional local JS rendering counters
        self._js_render_lock = threading.Lock()
        self._js_rendered_count: int = 0
        self._js_fallback_count: int = 0
        self._js_reserved_count: int = 0
        self._js_skipped_cap_count: int = 0
        self._js_backend: str = "disabled"
        self._js_playwright_available: bool = False
        # Structural accessibility findings & image URLs collected during crawl
        self._a11y_lock = threading.Lock()
        self._a11y_by_url: dict[str, dict[str, Any]] = {}
        self._image_sources: list[tuple[str, str]] = []  # (image_url, source_page_url)

    def cancel(self) -> None:
        """Signal cancellation for this crawler instance."""
        self.cancellation_token.cancel()

    def pause(self) -> None:
        """Signal pause for this crawler instance."""
        self.cancellation_token.pause()

    def resume(self) -> None:
        """Signal resume for this crawler instance."""
        self.cancellation_token.resume()

    @property
    def is_paused(self) -> bool:
        """True if crawler is currently paused."""
        return self.cancellation_token.is_paused

    @staticmethod
    def _extract_robot_user_agent(user_agent: str) -> str:
        """Extract product token suitable for urllib.robotparser from a User-Agent string.

        Examples:
            'Mozilla/5.0 (compatible; SEOAuditBot/0.1; +http://localhost/bot)' -> 'SEOAuditBot'
            'SEOAuditBot/1.0' -> 'SEOAuditBot'
            'CustomBot' -> 'CustomBot'
        """
        if not user_agent or not user_agent.strip():
            return "*"
        match = re.search(r"compatible;\s*([A-Za-z0-9_-]+)", user_agent, re.IGNORECASE)
        if match:
            return match.group(1)
        token = user_agent.split("/")[0].strip()
        return token or "*"

    def _wait_for_host(self, host: str) -> None:
        """Enforce polite per-host request pacing and adaptive congestion throttling."""
        if not self.cancellation_token.wait_if_paused():
            return
        effective_delay = max(self.config.request_delay, self._adaptive_delay)
        if effective_delay <= 0.0 or not host:
            return

        with self._pacing_lock:
            now = time.monotonic()
            next_time = self._next_allowed_time.get(host, now)
            scheduled_time = max(now, next_time)
            self._next_allowed_time[host] = scheduled_time + effective_delay
            delay = scheduled_time - now

        if delay > 0:
            self.cancellation_token._event.wait(timeout=delay)

    def _build_robots_url(self, url: str) -> str:
        """Construct the robots.txt URL preserving scheme and network location (including port)."""
        parsed = urllib.parse.urlsplit(url.strip())
        scheme = parsed.scheme.lower() or "https"
        netloc = parsed.netloc.lower()
        return f"{scheme}://{netloc}/robots.txt"

    def _get_robots_cache_key(self, url: str) -> str:
        """Cache key distinguishing scheme, host, and port."""
        parsed = urllib.parse.urlsplit(url.strip())
        scheme = parsed.scheme.lower() or "https"
        netloc = parsed.netloc.lower()
        return f"{scheme}://{netloc}"

    def _fetch_robots_txt(self, robots_url: str) -> urllib.robotparser.RobotFileParser:
        """Fetch and parse robots.txt according to RFC 9309 status code rules."""
        allow_rp = urllib.robotparser.RobotFileParser()
        allow_rp.allow_all = True
        allow_rp.last_checked = time.time()

        disallow_rp = urllib.robotparser.RobotFileParser()
        disallow_rp.disallow_all = True
        disallow_rp.last_checked = time.time()

        try:
            resp = self.http_client.get(robots_url, timeout=min(self.config.timeout, 5.0))
        except Exception:
            # Network failure or unreachable: temporarily unreachable -> complete disallow
            return disallow_rp

        # RFC 9309: 2xx Success
        if resp.status_code == 200:
            raw_robots = resp.text or ""
            origin_key = self._get_robots_cache_key(robots_url)
            if origin_key:
                with self._robots_lock:
                    self._robots_raw_cache[origin_key] = raw_robots
            self._record_site_artifact(
                artifact_type="robots_txt",
                url=robots_url,
                status_code=resp.status_code,
                content_type=resp.headers.get("content-type", "") if resp.headers else "",
                content=raw_robots,
                parsed=self._parse_robots_ai_summary(raw_robots),
            )
            if raw_robots:
                rp = urllib.robotparser.RobotFileParser()
                rp.parse(raw_robots.splitlines())
                return rp
            return allow_rp

        # RFC 9309 Section 2.3.1.2: 4xx Client Errors -> unavailable, assume all allowed
        if resp.status_code is not None and 400 <= resp.status_code < 500:
            self._record_site_artifact(
                artifact_type="robots_txt",
                url=robots_url,
                status_code=resp.status_code,
                content_type=resp.headers.get("content-type", "") if resp.headers else "",
                content="",
                parsed={"exists": False, "ai_bots": {}},
            )
            return allow_rp

        # RFC 9309 Section 2.3.1.2: 5xx Server Errors -> temporarily unreachable, disallow
        if resp.status_code is not None and 500 <= resp.status_code < 600:
            return disallow_rp

        # Network failure or unreachable without HTTP status code -> assume all disallowed
        if not resp.is_success:
            return disallow_rp

        return allow_rp

    def _get_robots_parser(self, url: str) -> urllib.robotparser.RobotFileParser:
        """Retrieve or fetch the cached RobotFileParser for the URL's host."""
        cache_key = self._get_robots_cache_key(url)
        if not cache_key:
            allow_rp = urllib.robotparser.RobotFileParser()
            allow_rp.allow_all = True
            return allow_rp

        while True:
            with self._robots_lock:
                if cache_key in self._robots_cache:
                    return self._robots_cache[cache_key]

                event = self._robots_fetching.get(cache_key)
                if event is None:
                    event = threading.Event()
                    self._robots_fetching[cache_key] = event
                    is_fetcher = True
                else:
                    is_fetcher = False

            if is_fetcher:
                robots_url = self._build_robots_url(url)
                try:
                    rp = self._fetch_robots_txt(robots_url)
                finally:
                    with self._robots_lock:
                        self._robots_cache[cache_key] = rp
                        self._robots_fetching.pop(cache_key, None)
                        event.set()
                return rp
            else:
                if self.cancellation_token.is_cancelled:
                    disallow_rp = urllib.robotparser.RobotFileParser()
                    disallow_rp.disallow_all = True
                    return disallow_rp
                event.wait(timeout=min(self.config.timeout, 5.0))

    @staticmethod
    def _match_robots_disallow_line(robots_text: str, url: str, user_agent: str = "*") -> str | None:
        """Return 'Line:N <pattern>' for the winning RFC 9309 Disallow rule, or None if allowed."""
        from engine.crawler.robots import evaluate_robots_rule

        allowed, matched_line = evaluate_robots_rule(robots_text, user_agent, url)
        return None if allowed else matched_line

    @staticmethod
    def _parse_image_dimensions(data: bytes, content_type: str = "") -> str:
        """Parse intrinsic image dimensions (WxH) from header bytes using pure stdlib."""
        import struct

        if not data or len(data) < 10:
            return ""
        # PNG
        if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
            w, h = struct.unpack(">II", data[16:24])
            return f"{w}x{h}" if w > 0 and h > 0 else ""
        # GIF
        if data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
            w, h = struct.unpack("<HH", data[6:10])
            return f"{w}x{h}" if w > 0 and h > 0 else ""
        # WebP
        if len(data) >= 30 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            chunk = data[12:16]
            if chunk == b"VP8X" and len(data) >= 30:
                w = int.from_bytes(data[24:27], "little") + 1
                h = int.from_bytes(data[27:30], "little") + 1
                return f"{w}x{h}" if w > 0 and h > 0 else ""
            if chunk == b"VP8 " and len(data) >= 30:
                w = struct.unpack("<H", data[26:28])[0] & 0x3FFF
                h = struct.unpack("<H", data[28:30])[0] & 0x3FFF
                return f"{w}x{h}" if w > 0 and h > 0 else ""
            if chunk == b"VP8L" and len(data) >= 25:
                bits = struct.unpack("<I", data[21:25])[0]
                w = (bits & 0x3FFF) + 1
                h = ((bits >> 14) & 0x3FFF) + 1
                return f"{w}x{h}" if w > 0 and h > 0 else ""
        # JPEG (SOF0..SOF3, SOF5..SOF7, SOF9..SOF11, SOF13..SOF15)
        if data[:2] == b"\xff\xd8":
            i = 2
            n = len(data)
            while i + 9 < n:
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                    i += 2
                    continue
                if marker in (
                    0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                    0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
                ):
                    h, w = struct.unpack(">HH", data[i + 5 : i + 9])
                    return f"{w}x{h}" if w > 0 and h > 0 else ""
                if i + 4 > n:
                    break
                seg_len = struct.unpack(">H", data[i + 2 : i + 4])[0]
                if seg_len < 2:
                    break
                i += 2 + seg_len
        return ""

    def _is_allowed_by_robots(self, url: str) -> bool:
        """Check whether fetching url is allowed by the host's robots.txt under RFC 9309."""
        if not self.config.respect_robots_txt:
            return True

        rp = self._get_robots_parser(url)
        # Preserve RFC 9309 network/5xx disallow-all and 4xx allow-all parser states.
        if getattr(rp, "disallow_all", False):
            return False
        if getattr(rp, "allow_all", False):
            return True

        cache_key = self._get_robots_cache_key(url)
        with self._robots_lock:
            raw_robots = self._robots_raw_cache.get(cache_key)
        if raw_robots is not None:
            from engine.crawler.robots import evaluate_robots_rule

            allowed, _matched = evaluate_robots_rule(raw_robots, self._robot_user_agent, url)
            return allowed

        return rp.can_fetch(self._robot_user_agent, url)

    def _is_url_excluded(self, url: str) -> bool:
        """Check if URL matches any excluded pattern in config."""
        if not self.config.excluded_patterns:
            return False
        for pattern in self.config.excluded_patterns:
            if pattern in url:
                return True
            try:
                if re.search(pattern, url):
                    return True
            except re.error:
                pass
        return False

    def _is_internal_crawl_target(self, url: str) -> bool:
        """Check if URL belongs to internal crawl scope, supporting www canonical redirects."""
        target_host = get_hostname(url)
        if not target_host:
            return False

        bases = [self.config.seed_url]
        if self._canonical_seed_url != self.config.seed_url:
            bases.append(self._canonical_seed_url)

        for base in bases:
            if is_internal_url(url, base, allow_subdomains=self.config.allow_subdomains):
                return True
            base_host = get_hostname(base)
            if base_host:
                # www and non-www canonical equivalence (e.g. example.com <-> www.example.com)
                if target_host == f"www.{base_host}" or base_host == f"www.{target_host}":
                    return True
        return False

    def _should_skip_extension(self, url: str) -> bool:
        """Check if URL points to a non-HTML static asset based on path extension."""
        if self.config.crawl_non_html:
            return False
        try:
            parsed = urllib.parse.urlsplit(url)
            path_lower = parsed.path.lower()
            return any(path_lower.endswith(ext) for ext in _NON_HTML_EXTENSIONS)
        except ValueError:
            return False

    @staticmethod
    def _is_html_response(content_type: str, content: bytes) -> bool:
        """Determine whether a response body should be parsed as HTML."""
        ct = content_type.lower() if content_type else ""
        if ct:
            return "html" in ct or "xhtml" in ct
        # If Content-Type is missing, inspect the raw content
        if not content:
            return True
        sample = content[:1024].lstrip()
        # Null bytes or non-HTML magic headers indicate binary data
        if b"\x00" in sample:
            return False
        if sample.startswith((b"%PDF", b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"PK\x03\x04")):
            return False
        sample_lower = sample.lower()
        if (
            sample_lower.startswith(b"<!doctype html")
            or sample_lower.startswith(b"<html")
            or b"<head" in sample_lower
            or b"<body" in sample_lower
            or b"<title" in sample_lower
        ):
            return True
        return False

    def _crawl_single_page(self, url: str, depth: int) -> CrawledPage:
        """Execute HTTP retrieval and HTML extraction for a single URL."""
        if self.cancellation_token.is_cancelled or not self.cancellation_token.wait_if_paused():
            return CrawledPage(
                url=url,
                final_url=url,
                status_code=None,
                depth=depth,
                content_type="",
                response_time_ms=0.0,
                headers={},
                redirect_history=[],
                content_length=0,
                html_data=None,
                success=False,
                error="Crawl cancelled",
                error_type="Cancelled",
            )

        if self._is_url_excluded(url):
            return CrawledPage(
                url=url,
                final_url=url,
                status_code=None,
                depth=depth,
                content_type="",
                response_time_ms=0.0,
                headers={},
                redirect_history=[],
                content_length=0,
                html_data=None,
                success=False,
                error="Excluded by pattern configuration",
                error_type="ExcludedPattern",
            )

        host = get_hostname(url) or ""
        self._wait_for_host(host)

        if self.cancellation_token.is_cancelled:
            return CrawledPage(
                url=url,
                final_url=url,
                status_code=None,
                depth=depth,
                content_type="",
                response_time_ms=0.0,
                headers={},
                redirect_history=[],
                content_length=0,
                html_data=None,
                success=False,
                error="Crawl cancelled",
                error_type="Cancelled",
            )

        # Check robots.txt under RFC 9309 rules
        if not self._is_allowed_by_robots(url):
            return CrawledPage(
                url=url,
                final_url=url,
                status_code=None,
                depth=depth,
                content_type="",
                response_time_ms=0.0,
                headers={},
                redirect_history=[],
                content_length=0,
                html_data=None,
                success=False,
                error="Blocked by robots.txt",
                error_type="RobotsDisallowed",
            )

        resp: HttpResponse = self.http_client.get(url)
        content_length = len(resp.content)

        # If seed URL redirects to canonical www or non-www equivalent, update canonical base
        if depth == 0 and resp.final_url and resp.is_success:
            if self._is_internal_crawl_target(resp.final_url):
                self._canonical_seed_url = resp.final_url

        # Handle adaptive rate throttling on 429
        if resp.status_code == 429:
            with self._pacing_lock:
                self._adaptive_delay = min(5.0, max(self._adaptive_delay, 1.0) * 1.5)
        elif resp.is_success and self._adaptive_delay > 0.0:
            with self._pacing_lock:
                self._adaptive_delay = max(0.0, self._adaptive_delay - 0.2)

        # Handle failed HTTP or network responses
        if not resp.is_success:
            return CrawledPage(
                url=url,
                final_url=resp.final_url,
                status_code=resp.status_code,
                depth=depth,
                content_type=resp.content_type,
                response_time_ms=resp.response_time_ms,
                headers=resp.headers,
                redirect_history=resp.redirect_history,
                content_length=content_length,
                html_data=None,
                success=False,
                error=resp.error,
                error_type=resp.error_type,
            )

        # Non-HTML content: record metadata without parsing
        if not self._is_html_response(resp.content_type, resp.content):
            return CrawledPage(
                url=url,
                final_url=resp.final_url,
                status_code=resp.status_code,
                depth=depth,
                content_type=resp.content_type,
                response_time_ms=resp.response_time_ms,
                headers=resp.headers,
                redirect_history=resp.redirect_history,
                content_length=content_length,
                html_data=None,
                success=True,
            )

        # Parse HTML content (optionally rendered via local headless browser)
        html_source: bytes | str = resp.content
        if getattr(self.config, "render_js", False) and resp.status_code == 200:
            cap = max(0, int(getattr(self.config, "max_js_renders", 25)))
            allow_render = False
            with self._js_render_lock:
                if self._js_reserved_count < cap:
                    self._js_reserved_count += 1
                    allow_render = True
                else:
                    self._js_skipped_cap_count += 1
            if allow_render:
                from engine.crawler.js_renderer import render_url_locally

                rendered = render_url_locally(
                    resp.final_url,
                    timeout_seconds=min(45.0, max(float(self.config.timeout), 25.0)),
                    virtual_time_budget_ms=3500,
                )
                with self._js_render_lock:
                    self._js_backend = rendered.backend
                    if rendered.success and rendered.html.strip():
                        self._js_rendered_count += 1
                        html_source = rendered.html.encode("utf-8", errors="replace")
                    else:
                        self._js_fallback_count += 1
                        logger.warning(
                            "JS render fallback to static HTML for %s: %s",
                            resp.final_url,
                            rendered.error,
                        )

        html_data = parse_html(
            html_source,
            base_url=resp.final_url,
            allow_subdomains=self.config.allow_subdomains,
        )

        # Run lightweight local accessibility scan & queue unique image URLs for broken-image check
        if getattr(self.config, "fetch_site_artifacts", True) and resp.status_code == 200:
            try:
                from engine.crawler.accessibility_checks import scan_html_accessibility

                raw_text = (
                    html_source.decode("utf-8", errors="replace")
                    if isinstance(html_source, (bytes, bytearray))
                    else str(html_source)
                )
                with self._seed_snapshot_lock:
                    if self._seed_snapshot is None or url == self._canonical_seed_url or resp.final_url == self._canonical_seed_url:
                        self._seed_snapshot = {
                            "url": resp.final_url or url,
                            "html": raw_text,
                            "headers": dict(resp.headers or {}),
                        }
                a11y_res = scan_html_accessibility(raw_text)
                if a11y_res:
                    with self._a11y_lock:
                        self._a11y_by_url[url] = a11y_res
                if html_data.images:
                    with self._a11y_lock:
                        for img in html_data.images:
                            iurl = getattr(img, "src", "") or getattr(img, "url", "") or ""
                            if iurl.startswith(("http://", "https://")):
                                self._image_sources.append((iurl, url))
            except Exception:
                pass

        discovered_internal: list[str] = []
        for link in html_data.links:
            norm = normalize_url(link.url)
            if (
                norm
                and is_valid_url(norm)
                and not self._should_skip_extension(norm)
                and not self._is_url_excluded(norm)
                and self._is_internal_crawl_target(norm)
            ):
                discovered_internal.append(norm)

        return CrawledPage(
            url=url,
            final_url=resp.final_url,
            status_code=resp.status_code,
            depth=depth,
            content_type=resp.content_type,
            response_time_ms=resp.response_time_ms,
            headers=resp.headers,
            redirect_history=resp.redirect_history,
            content_length=content_length,
            html_data=html_data,
            success=True,
            discovered_links=discovered_internal,
        )

    def run(self) -> CrawlResult:
        """Execute the crawl following BFS order with bounded concurrency."""
        start_time = time.time()
        stats = CrawlStats(start_time=start_time)
        errors: list[str] = []

        # Handle max_pages == 0 immediately unless explicitly unlimited
        if self.config.max_pages == 0 and not self.config.unlimited_pages:
            stats.end_time = time.time()
            stats.duration_seconds = 0.0
            return CrawlResult(
                config=self.config,
                status=CrawlStatus.MAX_PAGES_REACHED,
                pages=[],
                discovered_urls=set(),
                errors=[],
                stats=stats,
            )

        # Validate and sanitize seed URL
        sanitized_seed = sanitize_seed_url(self.config.seed_url)
        if not is_valid_url(sanitized_seed):
            errors.append(f"Invalid seed URL: {self.config.seed_url!r}")
            stats.end_time = time.time()
            stats.duration_seconds = round(stats.end_time - start_time, 2)
            return CrawlResult(
                config=self.config,
                status=CrawlStatus.FAILED,
                pages=[],
                discovered_urls=set(),
                errors=errors,
                stats=stats,
            )

        raw_seed = sanitized_seed
        if getattr(self.config, "strip_tracking", True):
            raw_seed = strip_tracking_params(raw_seed)
        self.config.seed_url = raw_seed

        norm_seed = normalize_url(raw_seed)
        if not norm_seed:
            errors.append(f"Could not normalize seed URL: {raw_seed!r}")
            stats.end_time = time.time()
            stats.duration_seconds = round(stats.end_time - start_time, 2)
            return CrawlResult(
                config=self.config,
                status=CrawlStatus.FAILED,
                pages=[],
                discovered_urls=set(),
                errors=errors,
                stats=stats,
            )

        self._canonical_seed_url = norm_seed

        crawled_pages: list[CrawledPage] = []
        visited_urls: set[str] = set()
        discovered_urls: set[str] = {norm_seed}
        stats.urls_discovered = 1

        # Current level URLs to crawl: list of (url, depth)
        current_level: list[tuple[str, int]] = [(norm_seed, 0)]
        status = CrawlStatus.COMPLETED

        # Check for persistent queue recovery / resume
        is_resumed = False
        if self.queue_repo is not None and self.audit_run_id is not None:
            pending_items = self.queue_repo.get_pending_urls_for_resume(self.audit_run_id)
            if pending_items:
                is_resumed = True
                current_level = pending_items
                discovered_urls = self.queue_repo.get_discovered_urls(self.audit_run_id)
                stats.urls_discovered = len(discovered_urls)
                try:
                    with self.queue_repo._read_conn() as conn:
                        crawled_rows = conn.execute(
                            "SELECT url FROM crawl_queue WHERE audit_run_id = ? AND status = 'crawled';",
                            (self.audit_run_id,),
                        ).fetchall()
                        visited_urls.update(str(r[0]) for r in crawled_rows)
                        stats.pages_crawled = len(visited_urls)
                except Exception:
                    pass
            else:
                self.queue_repo.enqueue_urls(
                    self.audit_run_id, [(norm_seed, 0)], initial_status="queued"
                )

        # Discover XML sitemaps if configured and not resuming
        if (
            not is_resumed
            and not self.cancellation_token.is_cancelled
            and getattr(self.config, "discover_sitemaps", True)
        ):
            try:
                from engine.crawler.sitemap import SitemapDiscovery

                sitemap_discovery = SitemapDiscovery(
                    norm_seed,
                    self.http_client,
                    allow_subdomains=self.config.allow_subdomains,
                    max_urls=max(100, self.config.max_pages * 5),
                )
                rp = self._get_robots_parser(norm_seed)
                if not self.cancellation_token.is_cancelled:
                    sitemaps_override = rp.site_maps() if rp is not None else None
                    sitemap_res = sitemap_discovery.discover_and_parse(
                        sitemaps_override=sitemaps_override,
                        cancellation_token=self.cancellation_token,
                    )
                else:
                    sitemap_res = None
                if sitemap_res is not None and not self.cancellation_token.is_cancelled:
                    stats.sitemaps_discovered = sitemap_res.sitemap_urls_found
                    self._record_site_artifact(
                        artifact_type="sitemap",
                        url=sitemap_res.sitemap_urls_found[0] if sitemap_res.sitemap_urls_found else f"{self._get_robots_cache_key(norm_seed)}/sitemap.xml",
                        status_code=200 if sitemap_res.sitemap_urls_found else 404,
                        content_type="application/xml" if sitemap_res.sitemap_urls_found else "",
                        content="",
                        parsed={
                            "sitemaps_found": list(sitemap_res.sitemap_urls_found),
                            "discovered_url_count": len(sitemap_res.discovered_page_urls),
                            "discovered_urls": list(sitemap_res.discovered_page_urls)[:5000],
                        },
                    )
                    sm_to_persist: list[tuple[str, int]] = []
                    for sm_url in sitemap_res.discovered_page_urls:
                        if getattr(self.config, "strip_tracking", True):
                            sm_url = strip_tracking_params(sm_url)
                        if getattr(self.config, "avoid_url_traps", True) and is_url_trap(sm_url):
                            continue
                        if sm_url not in discovered_urls:
                            discovered_urls.add(sm_url)
                            current_level.append((sm_url, 1))
                            sm_to_persist.append((sm_url, 1))
                    if self.queue_repo is not None and self.audit_run_id is not None and sm_to_persist:
                        self.queue_repo.enqueue_urls(
                            self.audit_run_id, sm_to_persist, initial_status="queued"
                        )
            except Exception as sm_err:
                logger.debug("Sitemap discovery encountered an error: %s", sm_err)

        # Fetch optional site-level AI/GEO artifact (/llms.txt) when enabled
        if (
            not is_resumed
            and not self.cancellation_token.is_cancelled
            and getattr(self.config, "fetch_site_artifacts", True)
        ):
            self._fetch_llms_txt_artifact(norm_seed)
            if getattr(self.config, "render_js", False):
                from engine.crawler.js_renderer import detect_renderer_capabilities

                caps = detect_renderer_capabilities()
                self._record_site_artifact(
                    artifact_type="rendering_info",
                    url=norm_seed,
                    status_code=200 if caps.is_available else None,
                    content_type="",
                    content="",
                    parsed={
                        "enabled": True,
                        "playwright_available": caps.playwright_available,
                        "browser_binary": caps.browser_binary,
                        "backend": caps.backend_name,
                    },
                )

        concurrency = max(1, self.config.concurrency)

        while current_level:
            if not self.cancellation_token.wait_if_paused() or self.cancellation_token.is_cancelled:
                status = CrawlStatus.CANCELLED
                break

            # Filter out URLs already visited or beyond max_pages
            to_crawl: list[tuple[str, int]] = []
            is_limited = not self.config.unlimited_pages and self.config.max_pages is not None and self.config.max_pages >= 0
            for item in current_level:
                u, d = item
                if u not in visited_urls:
                    if is_limited and stats.pages_crawled + len(to_crawl) >= self.config.max_pages:
                        break
                    visited_urls.add(u)
                    to_crawl.append((u, d))

            if not to_crawl:
                if is_limited and stats.pages_crawled >= self.config.max_pages and current_level:
                    status = CrawlStatus.MAX_PAGES_REACHED
                break

            next_level: list[tuple[str, int]] = []
            chunk_size = max(20, concurrency * 4)

            for chunk_start in range(0, len(to_crawl), chunk_size):
                if not self.cancellation_token.wait_if_paused() or self.cancellation_token.is_cancelled:
                    status = CrawlStatus.CANCELLED
                    break

                chunk = to_crawl[chunk_start : chunk_start + chunk_size]
                max_workers = min(concurrency, len(chunk))

                if max_workers == 1:
                    # Deterministic single-threaded execution
                    for u, d in chunk:
                        if self.cancellation_token.is_cancelled:
                            status = CrawlStatus.CANCELLED
                            break

                        page = self._crawl_single_page(u, d)
                        self._process_crawled_page(
                            page, d, stats, visited_urls, discovered_urls, next_level, errors, crawled_pages
                        )

                        if is_limited and stats.pages_crawled >= self.config.max_pages:
                            status = CrawlStatus.MAX_PAGES_REACHED
                            break
                else:
                    # Concurrent execution with bounded thread pool per chunk
                    with ThreadPoolExecutor(max_workers=max_workers) as executor:
                        future_to_item = {
                            executor.submit(self._crawl_single_page, u, d): (u, d)
                            for u, d in chunk
                        }

                        for future in as_completed(future_to_item):
                            if self.cancellation_token.is_cancelled:
                                status = CrawlStatus.CANCELLED
                                for f in future_to_item:
                                    f.cancel()
                                executor.shutdown(wait=False, cancel_futures=True)
                                break

                            u, d = future_to_item[future]
                            try:
                                page = future.result()
                            except Exception as err:
                                page = CrawledPage(
                                    url=u,
                                    final_url=u,
                                    status_code=None,
                                    depth=d,
                                    content_type="",
                                    response_time_ms=0.0,
                                    headers={},
                                    redirect_history=[],
                                    content_length=0,
                                    html_data=None,
                                    success=False,
                                    error=str(err),
                                    error_type="ExecutionError",
                                )

                            self._process_crawled_page(
                                page, d, stats, visited_urls, discovered_urls, next_level, errors, crawled_pages
                            )

                            if is_limited and stats.pages_crawled >= self.config.max_pages:
                                status = CrawlStatus.MAX_PAGES_REACHED
                                break

                if status in (CrawlStatus.CANCELLED, CrawlStatus.MAX_PAGES_REACHED):
                    break

            if status in (CrawlStatus.CANCELLED, CrawlStatus.MAX_PAGES_REACHED):
                break

            current_level = next_level

        stats.end_time = time.time()
        stats.duration_seconds = round(stats.end_time - start_time, 2)
        stats.urls_discovered = len(discovered_urls)

        # Verify unique crawled image URLs (configurable limit, bounded concurrency, explicit error classification)
        broken_images: list[dict[str, Any]] = []
        image_check_errors: list[dict[str, Any]] = []
        image_metadata: list[dict[str, Any]] = []
        blocked_resources: list[dict[str, Any]] = []
        unique_images: list[tuple[str, str]] = []
        images_skipped_cap = 0
        images_checked = 0
        if getattr(self.config, "fetch_site_artifacts", True) and self._image_sources:
            seen_imgs: set[str] = set()
            for img_url, src_url in self._image_sources:
                if img_url not in seen_imgs:
                    seen_imgs.add(img_url)
                    unique_images.append((img_url, src_url))

            # Check robots.txt blocks for same-origin image/subresource URLs before probing
            seed_origin = self._get_robots_cache_key(norm_seed)
            probe_candidates: list[tuple[str, str]] = []
            for img_url, src_url in unique_images:
                img_origin = self._get_robots_cache_key(img_url)
                if self.config.respect_robots_txt and img_origin and img_origin == seed_origin:
                    if not self._is_allowed_by_robots(img_url):
                        raw_robots = self._robots_raw_cache.get(img_origin, "")
                        matched_line = self._match_robots_disallow_line(raw_robots, img_url) or ""
                        blocked_resources.append(
                            {
                                "resource_url": img_url,
                                "source_url": src_url,
                                "matched_robots_line": matched_line,
                            }
                        )
                        continue
                probe_candidates.append((img_url, src_url))

            img_cap = max(0, int(getattr(self.config, "max_image_checks", 1000)))
            if img_cap > 0 and len(probe_candidates) > img_cap:
                to_check = probe_candidates[:img_cap]
                images_skipped_cap = len(probe_candidates) - img_cap
            else:
                to_check = probe_candidates

            img_timeout = min(self.config.timeout, 5.0)
            img_workers = min(4, max(1, self.config.concurrency), max(1, len(to_check)))

            def _classify_img_exc(exc: Exception) -> str:
                msg = str(exc).lower()
                if isinstance(exc, TimeoutError) or "timeout" in msg or "timed out" in msg:
                    return "timeout"
                if "name resolution" in msg or "getaddrinfo" in msg or "nodename" in msg or "dns" in msg:
                    return "dns_error"
                if isinstance(exc, ConnectionError) or "connection" in msg or "refused" in msg:
                    return "connection_error"
                return "network_error"

            def _probe_image(item: tuple[str, str]) -> dict[str, Any]:
                i_url, s_url = item
                try:
                    img_resp = self.http_client.get(i_url, timeout=img_timeout)
                    if img_resp.status_code is not None and img_resp.status_code >= 400:
                        return {
                            "image_url": i_url,
                            "source_url": s_url,
                            "status_code": img_resp.status_code,
                            "error_type": "http_error",
                            "error": img_resp.error,
                        }
                    if img_resp.status_code is None and img_resp.error:
                        err_text = (img_resp.error or "").lower()
                        e_type = (
                            "timeout"
                            if "timeout" in err_text or "timed out" in err_text
                            else "dns_error"
                            if "getaddrinfo" in err_text or "name resolution" in err_text or "dns" in err_text
                            else (img_resp.error_type or "network_error").lower()
                        )
                        return {
                            "image_url": i_url,
                            "source_url": s_url,
                            "status_code": None,
                            "error_type": e_type,
                            "error": img_resp.error,
                        }
                    raw_body = img_resp.content or b""
                    c_type = (img_resp.content_type or "").lower()
                    cl_header = img_resp.get_header("content-length") if hasattr(img_resp, "get_header") else None
                    size_bytes = len(raw_body)
                    if size_bytes == 0 and cl_header:
                        try:
                            size_bytes = int(cl_header)
                        except (TypeError, ValueError):
                            size_bytes = 0
                    dims = self._parse_image_dimensions(raw_body, c_type)
                    return {
                        "image_url": i_url,
                        "source_url": s_url,
                        "status_code": img_resp.status_code,
                        "error_type": None,
                        "error": None,
                        "content_type": c_type,
                        "size_bytes": size_bytes,
                        "dimensions": dims,
                    }
                except Exception as exc:
                    return {
                        "image_url": i_url,
                        "source_url": s_url,
                        "status_code": None,
                        "error_type": _classify_img_exc(exc),
                        "error": str(exc),
                    }

            if to_check and not self.cancellation_token.is_cancelled:
                if img_workers == 1:
                    probe_results = []
                    for item in to_check:
                        if self.cancellation_token.is_cancelled:
                            break
                        probe_results.append(_probe_image(item))
                else:
                    probe_results = []
                    with ThreadPoolExecutor(max_workers=img_workers) as img_exec:
                        futs = [img_exec.submit(_probe_image, item) for item in to_check]
                        for fut in as_completed(futs):
                            if self.cancellation_token.is_cancelled:
                                for f in futs:
                                    f.cancel()
                                img_exec.shutdown(wait=False, cancel_futures=True)
                                break
                            probe_results.append(fut.result())

                images_checked = len(probe_results)
                for res in probe_results:
                    st_code = res.get("status_code")
                    err_type = res.get("error_type")
                    i_url = res["image_url"]
                    s_url = res["source_url"]
                    if st_code is not None and st_code >= 400:
                        broken_images.append(
                            {
                                "image_url": i_url,
                                "source_url": s_url,
                                "status_code": st_code,
                            }
                        )
                    elif err_type is not None:
                        err_msg = res.get("error")
                        image_check_errors.append(
                            {
                                "image_url": i_url,
                                "source_url": s_url,
                                "error_type": err_type,
                                "error": err_msg or err_type,
                            }
                        )
                        logger.warning(
                            "Image check failed (%s) for %s (page %s): %s",
                            err_type,
                            i_url,
                            s_url,
                            err_msg,
                        )
                    else:
                        image_metadata.append(
                            {
                                "image_url": i_url,
                                "source_url": s_url,
                                "status_code": st_code,
                                "content_type": res.get("content_type", ""),
                                "size_bytes": int(res.get("size_bytes") or 0),
                                "dimensions": res.get("dimensions", ""),
                            }
                        )

        image_verification_summary = {
            "unique_images_found": len(unique_images),
            "images_checked": images_checked,
            "images_skipped_cap": images_skipped_cap,
            "max_image_checks": max(0, int(getattr(self.config, "max_image_checks", 1000))),
            "broken_count": len(broken_images),
            "blocked_robots_count": len(blocked_resources),
            "heavy_count_100kb": sum(1 for m in image_metadata if int(m.get("size_bytes") or 0) > 102_400),
            "network_error_count": len(image_check_errors),
            "timeout_count": sum(1 for e in image_check_errors if e.get("error_type") == "timeout"),
            "dns_error_count": sum(1 for e in image_check_errors if e.get("error_type") == "dns_error"),
        }

        if (
            getattr(self.config, "render_js", False)
            or self._a11y_by_url
            or self._seed_snapshot
            or broken_images
            or image_check_errors
            or unique_images
            or blocked_resources
        ):
            from engine.crawler.js_renderer import detect_renderer_capabilities

            caps = detect_renderer_capabilities()
            # Collect site-level DNS/SPF/SSL/404/CDN/security/resource diagnostics
            # embedded inside rendering_info.parsed["site_diagnostics"] so ZERO DB migration is needed.
            site_diagnostics_payload: dict[str, Any] = {}
            if self.config.fetch_site_artifacts and status == CrawlStatus.COMPLETED and (crawled_pages or self._seed_snapshot):
                try:
                    from engine.crawler.site_diagnostics import collect_site_diagnostics

                    if crawled_pages:
                        seed_page_obj = next(
                            (p for p in crawled_pages if p.url == norm_seed or p.final_url == norm_seed),
                            crawled_pages[0],
                        )
                        seed_url_str = seed_page_obj.final_url or seed_page_obj.url or norm_seed
                        seed_html_str = getattr(seed_page_obj, "raw_html", "") or ""
                        seed_hdrs = getattr(seed_page_obj, "headers", None) or {}
                    else:
                        snap = self._seed_snapshot or {}
                        seed_url_str = str(snap.get("url") or norm_seed)
                        seed_html_str = str(snap.get("html") or "")
                        seed_hdrs = dict(snap.get("headers") or {})

                    if isinstance(seed_html_str, (bytes, bytearray)):
                        seed_html_str = seed_html_str.decode("utf-8", errors="replace")
                    site_diagnostics_payload = collect_site_diagnostics(
                        seed_url=seed_url_str,
                        seed_html=seed_html_str,
                        seed_headers=seed_hdrs,
                        http_client=self.http_client,
                    )
                    from engine.crawler.link_location import classify_links_in_html
                    from engine.crawler.sitebulb_parity import (
                        analyze_cookies_and_consent,
                        analyze_performance_diagnostics,
                        analyze_security_depth,
                        detect_tech_stack,
                    )

                    site_diagnostics_payload["sitebulb_parity"] = {
                        "url": seed_url_str,
                        "link_locations": classify_links_in_html(seed_html_str)["by_location"],
                        "security_depth": analyze_security_depth(seed_url_str, seed_html_str, seed_hdrs),
                        "tech_stack": detect_tech_stack(seed_html_str, seed_hdrs),
                        "cookies": analyze_cookies_and_consent(seed_html_str, seed_hdrs),
                        "performance": analyze_performance_diagnostics(seed_html_str, seed_hdrs),
                    }
                except Exception as diag_exc:
                    logger.warning("Site diagnostics collection skipped for %s: %s", norm_seed, diag_exc)

            with self._js_render_lock:
                self._record_site_artifact(
                    artifact_type="rendering_info",
                    url=norm_seed,
                    status_code=200 if caps.is_available else None,
                    content_type="",
                    content="",
                    parsed={
                        "enabled": bool(getattr(self.config, "render_js", False)),
                        "playwright_available": caps.playwright_available,
                        "browser_binary": caps.browser_binary,
                        "backend": caps.backend_name,
                        "max_js_renders": max(0, int(getattr(self.config, "max_js_renders", 25))),
                        "rendered_pages": self._js_rendered_count,
                        "fallback_pages": self._js_fallback_count,
                        "skipped_cap_pages": self._js_skipped_cap_count,
                        "a11y_by_url": dict(self._a11y_by_url),
                        "broken_images": broken_images,
                        "image_check_errors": image_check_errors,
                        "image_metadata": image_metadata,
                        "blocked_resources": blocked_resources,
                        "image_verification": image_verification_summary,
                        "site_diagnostics": site_diagnostics_payload,
                    },
                )

        return CrawlResult(
            config=self.config,
            status=status,
            pages=crawled_pages,
            discovered_urls=discovered_urls,
            errors=errors,
            stats=stats,
            site_artifacts=list(self._site_artifacts),
        )

    def _process_crawled_page(
        self,
        page: CrawledPage,
        d: int,
        stats: CrawlStats,
        visited_urls: set[str],
        discovered_urls: set[str],
        next_level: list[tuple[str, int]],
        errors: list[str],
        crawled_pages: list[CrawledPage],
    ) -> None:
        """Process completed page crawl, persist to queue, update metrics, and discover links."""
        if self.retain_pages:
            crawled_pages.append(page)
        self._update_stats_for_page(stats, page)
        if page.final_url:
            norm_final = normalize_url(page.final_url)
            if norm_final:
                visited_urls.add(norm_final)
                if norm_final not in discovered_urls:
                    discovered_urls.add(norm_final)

        if self.on_page_crawled is not None:
            try:
                self.on_page_crawled(page)
            except Exception:
                pass

        if self.queue_repo is not None and self.audit_run_id is not None:
            if page.success:
                try:
                    self.queue_repo.mark_crawled(self.audit_run_id, page.url, page.status_code)
                except Exception:
                    pass
            else:
                is_transient = (
                    page.error_type in ("Timeout", "ConnectionError", "NetworkError", "ExecutionError")
                    or "timeout" in (page.error or "").lower()
                )
                max_ret = getattr(self.config, "max_retries", 2)
                try:
                    retried = self.queue_repo.mark_failed(
                        self.audit_run_id,
                        page.url,
                        page.error or "Fetch failed",
                        page.status_code,
                        retry=is_transient,
                        max_retries=max_ret,
                    )
                    if retried:
                        visited_urls.discard(page.url)
                        next_level.append((page.url, d))
                except Exception:
                    pass

        if (
            not page.success
            and page.error
            and page.error_type not in ("Cancelled", "RobotsDisallowed")
        ):
            errors.append(f"{page.url}: {page.error}")

        # Enqueue discovered links if within depth limit
        if page.success and d < self.config.max_depth:
            new_urls_to_persist: list[tuple[str, int]] = []
            for discovered in page.discovered_links:
                if getattr(self.config, "strip_tracking", True):
                    discovered = strip_tracking_params(discovered)
                if getattr(self.config, "avoid_url_traps", True) and is_url_trap(discovered):
                    continue
                if discovered not in discovered_urls:
                    discovered_urls.add(discovered)
                    next_level.append((discovered, d + 1))
                    new_urls_to_persist.append((discovered, d + 1))
            if self.queue_repo is not None and self.audit_run_id is not None and new_urls_to_persist:
                try:
                    self.queue_repo.enqueue_urls(
                        self.audit_run_id, new_urls_to_persist, initial_status="queued"
                    )
                except Exception:
                    pass

    def _update_stats_for_page(self, stats: CrawlStats, page: CrawledPage) -> None:
        """Update aggregate counters when a page completes."""
        stats.pages_crawled += 1
        if page.success:
            stats.pages_success += 1
        elif page.error_type == "RobotsDisallowed":
            stats.pages_skipped += 1
        else:
            stats.pages_failed += 1

        if page.html_data is not None:
            stats.internal_links_found += len(page.html_data.internal_links)
            stats.external_links_found += len(page.html_data.external_links)

    _AI_BOT_TOKENS = (
        "GPTBot",
        "OAI-SearchBot",
        "ChatGPT-User",
        "ClaudeBot",
        "Claude-SearchBot",
        "PerplexityBot",
        "Google-Extended",
        "Applebot-Extended",
        "CCBot",
        "Bytespider",
        "Meta-ExternalAgent",
    )

    def _record_site_artifact(
        self,
        *,
        artifact_type: str,
        url: str,
        status_code: int | None,
        content_type: str,
        content: str,
        parsed: dict[str, Any],
    ) -> None:
        """Record a deduplicated site-level artifact for persistence after crawl."""
        entry = {
            "artifact_type": artifact_type,
            "url": url,
            "status_code": status_code,
            "content_type": content_type,
            "content": content[:200_000],
            "parsed": parsed,
        }
        with self._site_artifacts_lock:
            self._site_artifacts = [
                a
                for a in self._site_artifacts
                if not (a["artifact_type"] == artifact_type and a["url"] == url)
            ]
            self._site_artifacts.append(entry)

    @classmethod
    def _parse_robots_ai_summary(cls, robots_text: str) -> dict[str, Any]:
        """Parse robots.txt for AI crawler bot directives and sitemap declarations."""
        rp = urllib.robotparser.RobotFileParser()
        lines = robots_text.splitlines()
        rp.parse(lines)
        ai_bots: dict[str, str] = {}
        explicit_agents: set[str] = set()
        for raw_line in lines:
            line = raw_line.split("#", 1)[0].strip()
            if line.lower().startswith("user-agent:"):
                agent = line.split(":", 1)[1].strip().lower()
                if agent:
                    explicit_agents.add(agent)
        for bot in cls._AI_BOT_TOKENS:
            allowed = rp.can_fetch(bot, "/")
            explicit = bot.lower() in explicit_agents
            if explicit and not allowed:
                ai_bots[bot] = "blocked"
            elif explicit and allowed:
                ai_bots[bot] = "allowed"
            elif not allowed:
                ai_bots[bot] = "blocked_by_wildcard"
            else:
                ai_bots[bot] = "default_allowed"
        return {
            "exists": True,
            "has_sitemap": bool(rp.site_maps()),
            "sitemaps": list(rp.site_maps() or []),
            "ai_bots": ai_bots,
            "line_count": len(lines),
        }

    def _fetch_llms_txt_artifact(self, seed_url: str) -> None:
        """Non-blockingly fetch /llms.txt for optional GEO/AI Search readiness checks."""
        origin = self._get_robots_cache_key(seed_url)
        if not origin:
            return
        llms_url = f"{origin}/llms.txt"
        try:
            resp = self.http_client.get(llms_url, timeout=min(self.config.timeout, 5.0))
        except Exception:
            return

        status = resp.status_code
        ct = (resp.headers.get("content-type", "") if resp.headers else "").lower()
        body = resp.text or ""
        is_valid_text = (
            status == 200
            and bool(body.strip())
            and "html" not in ct
            and not body.lstrip()[:64].lower().startswith(("<!doctype", "<html"))
        )
        has_h1 = any(line.lstrip().startswith("# ") for line in body.splitlines()) if is_valid_text else False
        link_count = body.count("](") if is_valid_text else 0
        self._record_site_artifact(
            artifact_type="llms_txt",
            url=llms_url,
            status_code=status,
            content_type=ct,
            content=body if is_valid_text else "",
            parsed={
                "exists": is_valid_text,
                "has_h1_title": has_h1,
                "link_count": link_count,
                "char_count": len(body) if is_valid_text else 0,
            },
        )


__all__ = [
    "CancellationToken",
    "CrawlConfig",
    "CrawlResult",
    "CrawlStats",
    "CrawlStatus",
    "CrawledPage",
    "Crawler",
]
