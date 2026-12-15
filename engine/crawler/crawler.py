"""Core SEO crawler engine foundation.

Coordinates URL discovery, breadth-first scheduling, concurrency, HTTP fetching,
HTML parsing, robots.txt compliance, and crawl telemetry.
"""

from __future__ import annotations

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
            self.http_client = HttpClient(
                user_agent=config.user_agent,
                timeout=config.timeout,
                max_redirects=config.max_redirects,
                verify_ssl=config.verify_ssl,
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
        self._robots_fetching: dict[str, threading.Event] = {}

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
            if resp.text:
                rp = urllib.robotparser.RobotFileParser()
                rp.parse(resp.text.splitlines())
                return rp
            return allow_rp

        # RFC 9309 Section 2.3.1.2: 4xx Client Errors -> unavailable, assume all allowed
        if resp.status_code is not None and 400 <= resp.status_code < 500:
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

    def _is_allowed_by_robots(self, url: str) -> bool:
        """Check whether fetching url is allowed by the host's robots.txt under RFC 9309."""
        if not self.config.respect_robots_txt:
            return True

        rp = self._get_robots_parser(url)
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

        # Parse HTML content
        html_data = parse_html(
            resp.content,
            base_url=resp.final_url,
            allow_subdomains=self.config.allow_subdomains,
        )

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
        self.config.seed_url = sanitized_seed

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
        if not is_resumed and getattr(self.config, "discover_sitemaps", True):
            try:
                from engine.crawler.sitemap import SitemapDiscovery

                sitemap_discovery = SitemapDiscovery(
                    norm_seed,
                    self.http_client,
                    allow_subdomains=self.config.allow_subdomains,
                    max_urls=max(100, self.config.max_pages * 5),
                )
                rp = self._get_robots_parser(norm_seed)
                sitemaps_override = rp.site_maps() if rp is not None else None
                sitemap_res = sitemap_discovery.discover_and_parse(sitemaps_override=sitemaps_override)
                stats.sitemaps_discovered = sitemap_res.sitemap_urls_found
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

        return CrawlResult(
            config=self.config,
            status=status,
            pages=crawled_pages,
            discovered_urls=discovered_urls,
            errors=errors,
            stats=stats,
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
                        next_level.append((page.url, d))
                except Exception:
                    pass

        if not page.success and page.error and page.error_type != "Cancelled":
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
        else:
            stats.pages_failed += 1

        if page.html_data is not None:
            stats.internal_links_found += len(page.html_data.internal_links)
            stats.external_links_found += len(page.html_data.external_links)


__all__ = [
    "CancellationToken",
    "CrawlConfig",
    "CrawlResult",
    "CrawlStats",
    "CrawlStatus",
    "CrawledPage",
    "Crawler",
]
