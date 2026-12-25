"""Regression tests for JS renderer concurrency, timeouts, crashes, empty DOM, and Client PDF INFO wording."""

from __future__ import annotations

import subprocess
import threading
import time
from unittest.mock import patch

from engine.crawler import js_renderer
from engine.reports.client_report import ClientReportGenerator
from engine.reports.data_loader import AuditReportData
from engine.storage.models import AuditRun, AuditStatus, IssueRecord, PageRecord, Project


def _fake_caps() -> js_renderer.RendererCapabilities:
    return js_renderer.RendererCapabilities(playwright_available=False, browser_binary=r"C:\Chrome\chrome.exe")


def test_default_js_concurrency_is_serialized() -> None:
    assert js_renderer.DEFAULT_MAX_CONCURRENT_RENDERS == 1


def test_render_semaphore_bounds_concurrency() -> None:
    lock = threading.Lock()
    active = 0
    peak = 0

    class _FakeProc:
        pid = 1234
        returncode = 0

        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def communicate(self, timeout=None):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.05)
            with lock:
                active -= 1
            return ("<html><body><h1>OK</h1></body></html>", "")

        def poll(self):
            return 0

    with (
        patch.object(js_renderer, "detect_renderer_capabilities", return_value=_fake_caps()),
        patch.object(js_renderer.subprocess, "Popen", _FakeProc),
    ):
        threads = [
            threading.Thread(target=js_renderer.render_url_locally, args=(f"https://example.com/{i}",))
            for i in range(4)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    assert peak == 1


def test_render_timeout_kills_process_tree_and_returns_failure() -> None:
    killed: list[int] = []

    class _TimeoutProc:
        pid = 9999
        returncode = None

        def __init__(self, *_args, **_kwargs) -> None:
            self._calls = 0

        def communicate(self, timeout=None):
            self._calls += 1
            if self._calls == 1:
                raise subprocess.TimeoutExpired(cmd="chrome", timeout=timeout or 15.0)
            return ("", "")

        def poll(self):
            return None

    with (
        patch.object(js_renderer, "detect_renderer_capabilities", return_value=_fake_caps()),
        patch.object(js_renderer.subprocess, "Popen", _TimeoutProc),
        patch.object(js_renderer, "_kill_process_tree", side_effect=lambda p: killed.append(p.pid)),
    ):
        res = js_renderer.render_url_locally("https://example.com/slow", timeout_seconds=5.0)

    assert res.success is False
    assert "timed out" in (res.error or "").lower()
    assert killed == [9999]


def test_render_browser_crash_returns_failure() -> None:
    class _CrashProc:
        pid = 4321
        returncode = 1

        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def communicate(self, timeout=None):
            return ("", "Chrome crashed fatally")

        def poll(self):
            return 1

    with (
        patch.object(js_renderer, "detect_renderer_capabilities", return_value=_fake_caps()),
        patch.object(js_renderer.subprocess, "Popen", _CrashProc),
    ):
        res = js_renderer.render_url_locally("https://example.com/crash")

    assert res.success is False
    assert "crashed" in (res.error or "").lower()


def test_render_empty_dom_returns_failure() -> None:
    class _EmptyProc:
        pid = 5678
        returncode = 0

        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def communicate(self, timeout=None):
            return ("   \n\t  ", "")

        def poll(self):
            return 0

    with (
        patch.object(js_renderer, "detect_renderer_capabilities", return_value=_fake_caps()),
        patch.object(js_renderer.subprocess, "Popen", _EmptyProc),
    ):
        res = js_renderer.render_url_locally("https://example.com/empty")

    assert res.success is False
    assert "empty dom" in (res.error or "").lower()


def test_render_success_returns_html() -> None:
    class _OkProc:
        pid = 2468
        returncode = 0

        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def communicate(self, timeout=None):
            return ("<html><body><h1>Rendered</h1></body></html>", "")

        def poll(self):
            return 0

    with (
        patch.object(js_renderer, "detect_renderer_capabilities", return_value=_fake_caps()),
        patch.object(js_renderer.subprocess, "Popen", _OkProc),
    ):
        res = js_renderer.render_url_locally("https://example.com/ok")

    assert res.success is True
    assert "<h1>Rendered</h1>" in res.html


def test_client_report_info_finding_uses_no_fix_required_wording() -> None:
    run = AuditRun(
        id="run-info-1",
        project_id="proj-1",
        seed_url="https://example.com",
        status=AuditStatus.COMPLETED,
        started_at="2026-12-24T11:00:00Z",
        completed_at="2026-12-24T11:01:00Z",
        config={"max_pages": 10, "max_depth": 2},
        stats={"urls_discovered": 1, "duration_seconds": 1.0},
    )
    page = PageRecord(
        id=1,
        audit_run_id="run-info-1",
        url="https://example.com/",
        final_url="https://example.com/",
        status_code=200,
        depth=0,
        content_type="text/html",
        response_time_ms=50.0,
        headers={},
        redirect_history=[],
        content_length=500,
        success=True,
        error=None,
        error_type=None,
        crawled_at="2026-12-24T11:00:00Z",
    )
    iss_info = IssueRecord(
        id=1,
        audit_run_id="run-info-1",
        page_id=1,
        code="llms_txt_missing",
        category="ai_search",
        severity="info",
        message="Optional /llms.txt not found",
        details={"url": "https://example.com/llms.txt"},
        created_at="2026-12-24T11:00:00Z",
    )
    data = AuditReportData(
        project=Project(
            id="proj-1",
            name="Example",
            domain="example.com",
            created_at="2026-12-24T11:00:00Z",
            updated_at="2026-12-24T11:00:00Z",
        ),
        audit_run=run,
        domain="example.com",
        seed_url="https://example.com",
        audit_date="December 24, 2026",
        pages=[page],
        metadata={},
        links=[],
        issues=[iss_info],
        issues_by_category={"ai_search": [iss_info]},
        issues_by_code={"llms_txt_missing": [iss_info]},
        site_artifacts=[],
    )
    def _collect_text(obj: object) -> list[str]:
        texts: list[str] = []
        txt = getattr(obj, "text", None)
        if isinstance(txt, str):
            texts.append(txt)
        cellvalues = getattr(obj, "_cellvalues", None)
        if cellvalues:
            for row in cellvalues:
                for cell in row:
                    texts.extend(_collect_text(cell))
        content = getattr(obj, "_content", None)
        if content:
            for item in content:
                texts.extend(_collect_text(item))
        return texts

    all_text = "\n".join(_collect_text(type("W", (), {"_content": ClientReportGenerator(data).build_flowables()})()))
    assert "No fix required if intentional" in all_text
