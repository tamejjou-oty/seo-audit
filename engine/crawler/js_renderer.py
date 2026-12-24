"""Optional local headless browser JavaScript rendering helper.

Uses zero mandatory external Python packages or paid services:
1. If ``playwright`` is installed in the Python environment, uses Playwright Chromium.
2. Otherwise, falls back to a locally installed Chromium/Chrome/Edge executable
   invoked in headless mode with ``--dump-dom`` (and ``CREATE_NO_WINDOW`` on Windows).
3. Static HTTP crawling works completely independently when rendering is disabled
   or unavailable.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Final

logger = logging.getLogger(__name__)

# Cap concurrent headless browser renders to prevent RAM spikes on large crawls.
DEFAULT_MAX_CONCURRENT_RENDERS: Final[int] = max(
    1,
    int(os.environ.get("SEO_AUDIT_MAX_JS_CONCURRENCY", "2") or "2"),
)
_RENDER_SEMAPHORE = threading.BoundedSemaphore(DEFAULT_MAX_CONCURRENT_RENDERS)

# Resource types blocked during Playwright rendering (heavy, non-SEO assets).
BLOCKED_RESOURCE_TYPES: Final[frozenset[str]] = frozenset({"image", "media", "font"})

_WINDOWS_BROWSER_CANDIDATES: Final[tuple[str, ...]] = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
)

_PATH_BROWSER_NAMES: Final[tuple[str, ...]] = (
    "chromium",
    "chromium-browser",
    "google-chrome",
    "chrome",
    "msedge",
)


@dataclass(frozen=True, slots=True)
class RendererCapabilities:
    """Reports which local JS rendering backends are available."""

    playwright_available: bool
    browser_binary: str | None

    @property
    def is_available(self) -> bool:
        return self.playwright_available or bool(self.browser_binary)

    @property
    def backend_name(self) -> str:
        if self.playwright_available:
            return "playwright"
        if self.browser_binary:
            return f"headless_browser ({Path(self.browser_binary).name})"
        return "unavailable"


@dataclass(frozen=True, slots=True)
class RenderedPageResult:
    """Result of attempting to render a page with a local headless browser."""

    url: str
    success: bool
    backend: str
    html: str = ""
    error: str | None = None


def detect_renderer_capabilities() -> RendererCapabilities:
    """Inspect local system for Playwright or a Chromium-based browser binary."""
    pw_ok = False
    try:
        import importlib.util

        pw_ok = importlib.util.find_spec("playwright") is not None
    except Exception:
        pw_ok = False

    browser_bin: str | None = None
    for name in _PATH_BROWSER_NAMES:
        found = shutil.which(name)
        if found:
            browser_bin = found
            break

    if browser_bin is None and sys.platform == "win32":
        for candidate in _WINDOWS_BROWSER_CANDIDATES:
            if os.path.isfile(candidate):
                browser_bin = candidate
                break

    return RendererCapabilities(
        playwright_available=pw_ok,
        browser_binary=browser_bin,
    )


def render_url_locally(
    url: str,
    *,
    timeout_seconds: float = 15.0,
    virtual_time_budget_ms: int = 5000,
) -> RenderedPageResult:
    """Render a URL to DOM HTML using a local browser backend if available.

    Never raises; returns ``RenderedPageResult(success=False, ...)`` on failure.
    """
    caps = detect_renderer_capabilities()
    if not caps.is_available:
        return RenderedPageResult(
            url=url,
            success=False,
            backend="unavailable",
            error="No local Playwright installation or Chromium/Chrome/Edge browser found.",
        )

    with _RENDER_SEMAPHORE:
        if caps.playwright_available:
            try:
                from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]

                with sync_playwright() as p:
                    browser = p.chromium.launch(
                        headless=True,
                        args=[
                            "--disable-gpu",
                            "--disable-dev-shm-usage",
                            "--disable-extensions",
                            "--js-flags=--max-old-space-size=512",
                        ],
                    )
                    try:
                        context = browser.new_context()
                        page = context.new_page()

                        def _block_heavy_assets(route: object) -> None:
                            try:
                                req = getattr(route, "request")
                                if getattr(req, "resource_type", "") in BLOCKED_RESOURCE_TYPES:
                                    getattr(route, "abort")()
                                else:
                                    getattr(route, "continue_")()
                            except Exception:
                                pass

                        page.route("**/*", _block_heavy_assets)
                        page.goto(url, wait_until="networkidle", timeout=int(timeout_seconds * 1000))
                        rendered_html = page.content()
                        context.close()
                    finally:
                        browser.close()
                return RenderedPageResult(
                    url=url,
                    success=True,
                    backend="playwright",
                    html=rendered_html,
                )
            except Exception as exc:
                logger.warning("Playwright rendering failed for %s: %s", url, exc)
                if not caps.browser_binary:
                    return RenderedPageResult(
                        url=url,
                        success=False,
                        backend="playwright",
                        error=str(exc),
                    )

        assert caps.browser_binary is not None
        cmd = [
            caps.browser_binary,
            "--headless=new",
            "--disable-gpu",
            "--disable-dev-shm-usage",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--blink-settings=imagesEnabled=false",
            "--js-flags=--max-old-space-size=512",
            f"--virtual-time-budget={max(1000, int(virtual_time_budget_ms))}",
            "--dump-dom",
            url,
        ]
        kwargs: dict[str, object] = {
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": max(5.0, float(timeout_seconds)),
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x0800_0000)

        try:
            proc = subprocess.run(cmd, **kwargs)  # type: ignore[arg-type]
            if proc.returncode != 0 and not (proc.stdout or "").strip():
                return RenderedPageResult(
                    url=url,
                    success=False,
                    backend=caps.backend_name,
                    error=(proc.stderr or f"Browser exited with code {proc.returncode}").strip()[:500],
                )
            return RenderedPageResult(
                url=url,
                success=True,
                backend=caps.backend_name,
                html=proc.stdout or "",
            )
        except subprocess.TimeoutExpired:
            return RenderedPageResult(
                url=url,
                success=False,
                backend=caps.backend_name,
                error=f"Local browser render timed out after {timeout_seconds:.1f}s.",
            )
        except Exception as exc:
            return RenderedPageResult(
                url=url,
                success=False,
                backend=caps.backend_name,
                error=str(exc),
            )
