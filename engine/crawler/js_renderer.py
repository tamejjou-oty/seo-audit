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

# Serialize headless browser renders by default (1 at a time) so short-lived
# Chrome processes do not contend on Windows profile locks or CPU/RAM and cascade timeouts.
DEFAULT_MAX_CONCURRENT_RENDERS: Final[int] = max(
    1,
    int(os.environ.get("SEO_AUDIT_MAX_JS_CONCURRENCY", "1") or "1"),
)
_RENDER_SEMAPHORE = threading.BoundedSemaphore(DEFAULT_MAX_CONCURRENT_RENDERS)


def _kill_process_tree(proc: subprocess.Popen[str]) -> None:
    """Terminate a timed-out browser subprocess and all of its child processes."""
    if sys.platform == "win32":
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=5.0,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x0800_0000),
            )
            return
        except Exception:
            pass
    try:
        proc.kill()
    except Exception:
        pass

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
                    launch_kwargs: dict[str, object] = {
                        "headless": True,
                        "args": [
                            "--disable-gpu",
                            "--disable-dev-shm-usage",
                            "--disable-extensions",
                            "--js-flags=--max-old-space-size=512",
                        ],
                    }
                    # Reuse already-installed local Chrome/Edge if Playwright's bundled Chromium isn't downloaded
                    if caps.browser_binary:
                        launch_kwargs["executable_path"] = caps.browser_binary

                    browser = p.chromium.launch(**launch_kwargs)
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
                        # Use domcontentloaded + short settle instead of networkidle so SPA analytics/SSE never hang
                        page.goto(url, wait_until="domcontentloaded", timeout=int(timeout_seconds * 1000))
                        page.wait_for_timeout(1500)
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
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
            "--disable-default-apps",
            "--mute-audio",
            "--blink-settings=imagesEnabled=false",
            "--js-flags=--max-old-space-size=512",
            f"--virtual-time-budget={max(1000, int(virtual_time_budget_ms))}",
            "--dump-dom",
            url,
        ]
        popen_kwargs: dict[str, object] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x0800_0000)

        proc: subprocess.Popen[str] | None = None
        try:
            proc = subprocess.Popen(cmd, **popen_kwargs)  # type: ignore[arg-type]
            stdout_html, stderr_text = proc.communicate(timeout=max(5.0, float(timeout_seconds)))
            stdout_html = stdout_html or ""
            if not stdout_html.strip():
                err_msg = (
                    (stderr_text or "").strip()[:500]
                    if proc.returncode != 0
                    else "Local browser returned empty DOM output."
                )
                return RenderedPageResult(
                    url=url,
                    success=False,
                    backend=caps.backend_name,
                    error=err_msg or f"Browser exited with code {proc.returncode}",
                )
            return RenderedPageResult(
                url=url,
                success=True,
                backend=caps.backend_name,
                html=stdout_html,
            )
        except subprocess.TimeoutExpired:
            if proc is not None:
                _kill_process_tree(proc)
                try:
                    proc.communicate(timeout=3.0)
                except Exception:
                    pass
            return RenderedPageResult(
                url=url,
                success=False,
                backend=caps.backend_name,
                error=f"Local browser render timed out after {timeout_seconds:.1f}s.",
            )
        except Exception as exc:
            if proc is not None and proc.poll() is None:
                _kill_process_tree(proc)
            return RenderedPageResult(
                url=url,
                success=False,
                backend=caps.backend_name,
                error=str(exc),
            )


def execute_custom_js(
    url: str,
    script: str,
    *,
    timeout_seconds: float = 20.0,
) -> dict[str, object]:
    """Execute a custom JavaScript snippet against a rendered page using Playwright.

    Returns a structured dict with ``ok``, ``url``, ``result``, and ``error``.
    Gracefully reports unavailability if Playwright is not installed.
    """
    if not script or not script.strip():
        return {"ok": False, "url": url, "result": None, "error": "JavaScript snippet is empty."}
    caps = detect_renderer_capabilities()
    if not caps.playwright_available:
        return {
            "ok": False,
            "url": url,
            "result": None,
            "error": "Custom JavaScript execution requires Playwright (install with: pip install playwright && playwright install chromium).",
        }
    with _RENDER_SEMAPHORE:
        try:
            from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]

            with sync_playwright() as p:
                launch_kwargs: dict[str, object] = {"headless": True}
                if caps.browser_binary:
                    launch_kwargs["executable_path"] = caps.browser_binary
                browser = p.chromium.launch(**launch_kwargs)
                try:
                    page = browser.new_page()
                    page.goto(url, wait_until="domcontentloaded", timeout=int(timeout_seconds * 1000))
                    page.wait_for_timeout(1200)
                    value = page.evaluate(script)
                    return {"ok": True, "url": url, "result": value, "error": None}
                finally:
                    browser.close()
        except Exception as exc:
            return {"ok": False, "url": url, "result": None, "error": str(exc)}


class PersistentBrowserSession:
    """Reusable Playwright Chromium session to avoid relaunching Chrome per URL."""

    def __init__(self, *, timeout_seconds: float = 20.0, settle_ms: int = 1200) -> None:
        self.timeout_seconds = timeout_seconds
        self.settle_ms = settle_ms
        self._pw = None
        self._browser = None
        self.caps = detect_renderer_capabilities()

    def start(self) -> None:
        if not self.caps.playwright_available:
            raise RuntimeError("Playwright is not installed.")
        from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]

        self._pw = sync_playwright().start()
        kwargs: dict[str, object] = {
            "headless": True,
            "args": ["--disable-gpu", "--disable-dev-shm-usage", "--disable-extensions"],
        }
        if self.caps.browser_binary:
            kwargs["executable_path"] = self.caps.browser_binary
        self._browser = self._pw.chromium.launch(**kwargs)

    def render(self, url: str) -> RenderedPageResult:
        if self._browser is None:
            self.start()
        context = self._browser.new_context()
        try:
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=int(self.timeout_seconds * 1000))
            page.wait_for_timeout(self.settle_ms)
            return RenderedPageResult(url=url, success=True, backend="playwright_persistent", html=page.content())
        except Exception as exc:
            return RenderedPageResult(url=url, success=False, backend="playwright_persistent", error=str(exc))
        finally:
            try:
                context.close()
            except Exception:
                pass

    def close(self) -> None:
        try:
            if self._browser is not None:
                self._browser.close()
        except Exception:
            pass
        try:
            if self._pw is not None:
                self._pw.stop()
        except Exception:
            pass
        self._browser = None
        self._pw = None

    def __enter__(self) -> "PersistentBrowserSession":
        self.start()
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


