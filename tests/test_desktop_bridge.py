"""Comprehensive unit and integration tests for DesktopBridge and NDJSON IPC protocol."""

from __future__ import annotations

import io
import json
import threading
import time
from pathlib import Path
from typing import Any, Callable
from unittest.mock import patch

import pytest

from engine.audit.coordinator import run_audit
from engine.crawler.crawler import CrawlConfig, CrawlStatus
from engine.crawler.http_client import HttpResponse
from engine.desktop_bridge import PROTOCOL_VERSION, DesktopBridge
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.models import AuditStatus
from engine.storage.repositories import AuditRunRepository, ProjectRepository


class MockStream:
    """Thread-safe stream capturing written lines."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._lines: list[str] = []

    def write(self, s: str) -> int:
        with self._lock:
            self._lines.append(s)
        return len(s)

    def flush(self) -> None:
        pass

    def get_events(self) -> list[dict[str, Any]]:
        with self._lock:
            full_text = "".join(self._lines)
        events = []
        for line in full_text.splitlines():
            line = line.strip()
            if line:
                events.append(json.loads(line))
        return events

    def wait_for_event(
        self,
        predicate: Callable[[dict[str, Any]], bool],
        timeout: float = 3.0,
    ) -> dict[str, Any] | None:
        """Poll until an event matching predicate is received or timeout expires."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            for ev in self.get_events():
                if predicate(ev):
                    return ev
            time.sleep(0.02)
        return None

    def wait_for_event_type(
        self,
        event_type: str,
        timeout: float = 3.0,
    ) -> dict[str, Any] | None:
        """Poll until an event of event_type is received or timeout expires."""
        return self.wait_for_event(lambda ev: ev.get("type") == event_type, timeout=timeout)


@pytest.fixture
def test_db_path(tmp_path: Path) -> str:
    """Return a unique SQLite database file path."""
    return str(tmp_path / "bridge_test.db")


@pytest.fixture
def bridge_and_stream() -> tuple[DesktopBridge, MockStream]:
    """Create a DesktopBridge wired to a thread-safe MockStream."""
    stream = MockStream()
    bridge = DesktopBridge(stdout=stream, stderr=io.StringIO(), progress_throttle_seconds=0.0)
    return bridge, stream


def test_malformed_json(bridge_and_stream: tuple[DesktopBridge, MockStream]) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line("NOT VALID JSON {{{")
    events = stream.get_events()
    assert len(events) == 1
    assert events[0]["type"] == "error"
    assert events[0]["error_code"] == "INVALID_JSON"


def test_missing_action_and_request_id(bridge_and_stream: tuple[DesktopBridge, MockStream]) -> None:
    bridge, stream = bridge_and_stream

    bridge.handle_command_line(json.dumps({"request_id": "req-1"}))
    events = stream.get_events()
    assert events[-1]["error_code"] == "MISSING_ACTION"

    bridge.handle_command_line(json.dumps({"action": "init"}))
    events = stream.get_events()
    assert events[-1]["error_code"] == "MISSING_REQUEST_ID"


def test_unknown_action(bridge_and_stream: tuple[DesktopBridge, MockStream]) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(json.dumps({"request_id": "req-99", "action": "explode_server"}))
    events = stream.get_events()
    assert len(events) == 1
    assert events[0]["type"] == "error"
    assert events[0]["error_code"] == "UNKNOWN_ACTION"


def test_init_and_migrations(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-init",
            "action": "init",
            "db_path": test_db_path,
        })
    )

    events = stream.get_events()
    assert len(events) == 1
    ready_ev = events[0]
    assert ready_ev["type"] == "ready"
    assert ready_ev["request_id"] == "req-init"
    assert ready_ev["db_path"] == test_db_path
    assert ready_ev["recovered_audits"] == 0
    assert ready_ev["protocol_version"] == PROTOCOL_VERSION

    # Verify tables actually exist
    assert bridge.db is not None
    with bridge.db.get_connection() as conn:
        tables = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table';"
            ).fetchall()
        ]
    assert "projects" in tables
    assert "audit_runs" in tables
    assert "pages" in tables


def test_init_orphan_recovery(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    # 1. Manually create an orphaned running audit
    db = DatabaseManager(test_db_path)
    MigrationRunner(db).migrate()
    proj_repo = ProjectRepository(db)
    proj = proj_repo.create_project(name="Orphan Site", domain="orphan.com")
    audit_repo = AuditRunRepository(db)
    audit = audit_repo.create_audit_run(
        project_id=proj.id,
        seed_url="https://orphan.com",
        config=CrawlConfig(seed_url="https://orphan.com"),
    )
    audit_repo.update_status(audit.id, AuditStatus.RUNNING)
    db.close()

    # 2. Boot bridge and run init
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-init-orphan",
            "action": "init",
            "db_path": test_db_path,
        })
    )

    ready_ev = stream.wait_for_event_type("ready")
    assert ready_ev is not None
    assert ready_ev["recovered_audits"] == 1

    # 3. Check DB to ensure status is now INTERRUPTED
    assert bridge.db is not None
    refreshed_audit = AuditRunRepository(bridge.db).get_audit_run_by_id(audit.id)
    assert refreshed_audit is not None
    assert refreshed_audit.status == AuditStatus.INTERRUPTED


def test_get_system_status(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream

    # Before init
    bridge.handle_command_line(
        json.dumps({"request_id": "req-status-1", "action": "get_system_status"})
    )
    events = stream.get_events()
    assert events[0]["status"] == "ok"
    assert events[0]["data"]["initialized"] is False

    # After init
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )
    bridge.handle_command_line(
        json.dumps({"request_id": "req-status-2", "action": "get_system_status"})
    )
    events = stream.get_events()
    status_ev = events[-1]
    assert status_ev["data"]["initialized"] is True
    assert status_ev["data"]["projects_count"] == 0


def test_start_audit_not_initialized(bridge_and_stream: tuple[DesktopBridge, MockStream]) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-start",
            "action": "start_audit",
            "seed_url": "https://example.com",
        })
    )
    events = stream.get_events()
    assert events[0]["type"] == "error"
    assert events[0]["error_code"] == "NOT_INITIALIZED"


def test_start_audit_and_progress_and_finished(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream

    # 1. Initialize
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-init",
            "action": "init",
            "db_path": test_db_path,
        })
    )

    # 2. Mock HTTP responses for polite offline test
    mock_html = """
    <!DOCTYPE html>
    <html lang="en">
    <head><title>Test Home</title><meta name="description" content="A valid test page"></head>
    <body><h1>Welcome</h1><a href="/about">About</a></body>
    </html>
    """

    def mock_get(url: str, **kwargs: Any) -> HttpResponse:
        if url.endswith("/robots.txt"):
            return HttpResponse(
                status_code=404,
                final_url=url,
                body=b"",
                headers={"Content-Type": "text/plain"},
                response_time_ms=5.0,
            )
        return HttpResponse(
            status_code=200,
            final_url=url,
            body=mock_html.encode("utf-8"),
            headers={"Content-Type": "text/html; charset=utf-8"},
            response_time_ms=10.0,
        )

    with patch("engine.crawler.http_client.HttpClient.get", side_effect=mock_get):
        bridge.handle_command_line(
            json.dumps({
                "request_id": "req-audit-1",
                "action": "start_audit",
                "seed_url": "https://testexample.com",
                "config": {"max_pages": 1, "concurrency": 1},
            })
        )

        # Wait for finished event
        finished_ev = stream.wait_for_event_type("finished", timeout=4.0)
        assert finished_ev is not None
        assert finished_ev["request_id"] == "req-audit-1"
        assert finished_ev["status"] == "max_pages_reached"
        assert finished_ev["pages_crawled"] == 1
        assert finished_ev["health_score"] is not None
        assert finished_ev["health_score"] >= 0.0

        # Verify progress events were emitted
        progress_events = [e for e in stream.get_events() if e.get("type") == "progress"]
        assert len(progress_events) >= 1
        assert progress_events[0]["crawled_count"] >= 1


def test_cancel_audit_while_responsive(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )

    crawl_started = threading.Event()

    def slow_mock_get(url: str, **kwargs: Any) -> HttpResponse:
        crawl_started.set()
        time.sleep(0.5)
        return HttpResponse(
            url=url,
            status_code=200,
            final_url=url,
            content=b'<html><body><a href="/p1">P1</a><a href="/p2">P2</a></body></html>',
            headers={"Content-Type": "text/html"},
            response_time_ms=500.0,
        )

    with patch("engine.crawler.http_client.HttpClient.get", side_effect=slow_mock_get):
        bridge.handle_command_line(
            json.dumps({
                "request_id": "req-audit-slow",
                "action": "start_audit",
                "seed_url": "https://slowexample.com",
                "config": {"max_pages": 10, "concurrency": 1},
            })
        )

        assert crawl_started.wait(timeout=2.0), "Crawl did not start"

        # Cancel while crawling
        bridge.handle_command_line(
            json.dumps({
                "request_id": "req-cancel",
                "action": "cancel_audit",
            })
        )

        # Expect cancel ack
        cancel_ack = stream.wait_for_event(
            lambda ev: ev.get("type") == "ack" and ev.get("action") == "cancel_audit",
            timeout=2.0,
        )
        assert cancel_ack is not None
        assert cancel_ack["action"] == "cancel_audit"
        assert cancel_ack["status"] == "cancelling"

        # Expect finished with status cancelled
        finished_ev = stream.wait_for_event_type("finished", timeout=3.0)
        assert finished_ev is not None
        assert finished_ev["status"] == "cancelled"


def test_audit_already_running(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )

    crawl_barrier = threading.Event()
    can_finish = threading.Event()

    def blocked_mock_get(url: str, **kwargs: Any) -> HttpResponse:
        crawl_barrier.set()
        can_finish.wait(timeout=2.0)
        return HttpResponse(
            status_code=200,
            final_url=url,
            body=b"<html><body>Test</body></html>",
            headers={"Content-Type": "text/html"},
            response_time_ms=10.0,
        )

    with patch("engine.crawler.http_client.HttpClient.get", side_effect=blocked_mock_get):
        bridge.handle_command_line(
            json.dumps({
                "request_id": "req-1",
                "action": "start_audit",
                "seed_url": "https://barrier.com",
            })
        )
        assert crawl_barrier.wait(timeout=2.0)

        # Attempt to start second audit concurrently
        bridge.handle_command_line(
            json.dumps({
                "request_id": "req-2",
                "action": "start_audit",
                "seed_url": "https://another.com",
            })
        )

        error_ev = stream.wait_for_event_type("error", timeout=2.0)
        assert error_ev is not None
        assert error_ev["request_id"] == "req-2"
        assert error_ev["error_code"] == "ALREADY_RUNNING"

        can_finish.set()
        stream.wait_for_event_type("finished", timeout=3.0)


def test_reinit_rejected_while_audit_running(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
    tmp_path: Path,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )

    crawl_barrier = threading.Event()
    can_finish = threading.Event()

    def blocked_mock_get(url: str, **kwargs: Any) -> HttpResponse:
        crawl_barrier.set()
        can_finish.wait(timeout=3.0)
        return HttpResponse(
            url=url,
            final_url=url,
            status_code=200,
            content=b"<html><body>Operational Audit</body></html>",
            headers={"Content-Type": "text/html"},
            response_time_ms=10.0,
        )

    second_db_path = str(tmp_path / "second_db.db")

    with patch("engine.crawler.http_client.HttpClient.get", side_effect=blocked_mock_get):
        # 1. Start real background audit
        bridge.handle_command_line(
            json.dumps({
                "request_id": "req-audit-run",
                "action": "start_audit",
                "seed_url": "https://operational.com",
            })
        )
        assert crawl_barrier.wait(timeout=2.0), "Audit worker did not start"

        # Record original database manager
        orig_db = bridge.db
        assert orig_db is not None
        with orig_db.get_connection() as conn:
            assert conn.execute("SELECT 1;").fetchone()[0] == 1

        # 2. Attempt re-initialization while audit is running
        bridge.handle_command_line(
            json.dumps({
                "request_id": "req-reinit",
                "action": "init",
                "db_path": second_db_path,
            })
        )

        # 3. Verify init request was rejected with ALREADY_RUNNING
        reinit_err = stream.wait_for_event(
            lambda ev: ev.get("request_id") == "req-reinit" and ev.get("type") == "error",
            timeout=2.0,
        )
        assert reinit_err is not None
        assert reinit_err["error_code"] == "ALREADY_RUNNING"
        assert "Cannot re-initialize database" in reinit_err["message"]

        # 4. Verify original database remains open and untouched
        assert bridge.db is orig_db
        assert bridge.db_path == test_db_path
        with bridge.db.get_connection() as conn:
            assert conn.execute("SELECT 1;").fetchone()[0] == 1

        # 5. Allow audit to complete and verify finished event
        can_finish.set()
        finished_ev = stream.wait_for_event_type("finished", timeout=4.0)
        assert finished_ev is not None
        assert finished_ev["request_id"] == "req-audit-run"
        assert finished_ev["status"] == "completed"

        # 6. Verify audit data was safely persisted in original DB
        with bridge.db.get_connection() as conn:
            row = conn.execute(
                "SELECT status FROM audit_runs WHERE id = ?;",
                (finished_ev["audit_run_id"],),
            ).fetchone()
            assert row is not None
            assert row[0] == "completed"


def test_preflight_invalid_config_allows_reinit(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
    tmp_path: Path,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init-1", "action": "init", "db_path": test_db_path})
    )
    ready_1 = stream.wait_for_event_type("ready", timeout=2.0)
    assert ready_1 is not None

    # 1. Start audit with invalid config (max_pages < 0)
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-start-bad-cfg",
            "action": "start_audit",
            "seed_url": "https://example.com",
            "config": {"max_pages": -10},
        })
    )

    err_ev = stream.wait_for_event(
        lambda ev: (
            ev.get("request_id") == "req-start-bad-cfg"
            and ev.get("type") == "error"
        ),
        timeout=2.0,
    )
    assert err_ev is not None
    assert err_ev["error_code"] == "INVALID_CONFIG"

    # 2. Subsequent init on new DB must succeed
    second_db_path = str(tmp_path / "second_db_after_cfg_err.db")
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init-2", "action": "init", "db_path": second_db_path})
    )

    ready_2 = stream.wait_for_event(
        lambda ev: ev.get("request_id") == "req-init-2" and ev.get("type") == "ready",
        timeout=2.0,
    )
    assert ready_2 is not None
    assert ready_2["db_path"] == second_db_path
    assert bridge.db_path == second_db_path


def test_preflight_project_error_allows_reinit(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
    tmp_path: Path,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init-1", "action": "init", "db_path": test_db_path})
    )
    ready_1 = stream.wait_for_event_type("ready", timeout=2.0)
    assert ready_1 is not None

    # 1. Start audit with non-existent project_id
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-start-bad-proj",
            "action": "start_audit",
            "seed_url": "https://example.com",
            "project_id": "non-existent-project-uuid",
        })
    )

    err_ev = stream.wait_for_event(
        lambda ev: (
            ev.get("request_id") == "req-start-bad-proj"
            and ev.get("type") == "error"
        ),
        timeout=2.0,
    )
    assert err_ev is not None
    assert err_ev["error_code"] == "PROJECT_ERROR"

    # 2. Subsequent init on new DB must succeed
    second_db_path = str(tmp_path / "second_db_after_proj_err.db")
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init-2", "action": "init", "db_path": second_db_path})
    )

    ready_2 = stream.wait_for_event(
        lambda ev: ev.get("request_id") == "req-init-2" and ev.get("type") == "ready",
        timeout=2.0,
    )
    assert ready_2 is not None
    assert ready_2["db_path"] == second_db_path
    assert bridge.db_path == second_db_path


def test_cancel_no_active_audit(bridge_and_stream: tuple[DesktopBridge, MockStream]) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-canc", "action": "cancel_audit"})
    )
    events = stream.get_events()
    assert events[0]["type"] == "error"
    assert events[0]["error_code"] == "NO_ACTIVE_AUDIT"


def test_run_analysis_action(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )

    # Seed an audit run in DB
    assert bridge.db is not None
    proj_repo = ProjectRepository(bridge.db)
    proj = proj_repo.create_project(name="Test Proj", domain="testproj.com")
    audit_repo = AuditRunRepository(bridge.db)
    audit = audit_repo.create_audit_run(
        project_id=proj.id,
        seed_url="https://testproj.com",
        config=CrawlConfig(seed_url="https://testproj.com"),
    )

    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-analysis",
            "action": "run_analysis",
            "audit_run_id": audit.id,
        })
    )

    # Wait for completion ack
    deadline = time.time() + 3.0
    completed_ack = None
    while time.time() < deadline:
        for ev in stream.get_events():
            if (
                ev.get("type") == "ack"
                and ev.get("action") == "run_analysis"
                and ev.get("status") == "completed"
            ):
                completed_ack = ev
                break
        if completed_ack:
            break
        time.sleep(0.05)

    assert completed_ack is not None
    assert "issues_count" in completed_ack["data"]


def test_generate_report_action(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
    tmp_path: Path,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )

    assert bridge.db is not None
    proj_repo = ProjectRepository(bridge.db)
    proj = proj_repo.create_project(name="Rep Proj", domain="reportproj.com")
    audit_repo = AuditRunRepository(bridge.db)
    audit = audit_repo.create_audit_run(
        project_id=proj.id,
        seed_url="https://reportproj.com",
        config=CrawlConfig(seed_url="https://reportproj.com"),
    )

    out_file = str(tmp_path / "custom_client_report.pdf")
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-rep",
            "action": "generate_report",
            "audit_run_id": audit.id,
            "report_type": "client",
            "output_path": out_file,
        })
    )

    rep_ev = stream.wait_for_event_type("report_generated", timeout=4.0)
    assert rep_ev is not None
    assert rep_ev["request_id"] == "req-rep"
    assert rep_ev["report_type"] == "client"
    assert Path(out_file).exists()
    assert Path(out_file).stat().st_size > 0


def test_worker_exception_handling(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )

    with patch(
        "engine.desktop_bridge.run_audit",
        side_effect=RuntimeError("Simulated engine crash"),
    ):
        bridge.handle_command_line(
            json.dumps({
                "request_id": "req-fail",
                "action": "start_audit",
                "seed_url": "https://fail.com",
            })
        )

        err_ev = stream.wait_for_event_type("error", timeout=3.0)
        assert err_ev is not None
        assert err_ev["request_id"] == "req-fail"
        assert err_ev["error_code"] == "AUDIT_FAILED"
        assert "Simulated engine crash" in err_ev["message"]


def test_shutdown_command(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )
    bridge.handle_command_line(
        json.dumps({"request_id": "req-shut", "action": "shutdown"})
    )

    shut_ev = stream.wait_for_event_type("shutdown_complete", timeout=2.0)
    assert shut_ev is not None
    assert shut_ev["request_id"] == "req-shut"
    assert bridge._stop_requested is True


def test_eof_handling(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, _stream = bridge_and_stream
    input_text = f'{{"request_id": "req-init", "action": "init", "db_path": "{test_db_path}"}}\n'
    in_stream = io.StringIO(input_text)

    # run_loop will read lines and hit EOF naturally
    bridge.run_loop(in_stream)
    assert bridge._is_shutting_down is True


def test_thread_safe_stdout() -> None:
    stream = MockStream()
    bridge = DesktopBridge(stdout=stream, stderr=io.StringIO())

    def writer_worker(idx: int) -> None:
        for j in range(25):
            bridge.emit_event({"thread": idx, "seq": j, "type": "test"})

    threads = [threading.Thread(target=writer_worker, args=(i,)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    events = stream.get_events()
    assert len(events) == 125
    for ev in events:
        assert ev["type"] == "test"


def test_backward_compatibility_run_audit(test_db_path: str) -> None:
    """Verify run_audit works identically when on_progress is omitted or provided."""
    db = DatabaseManager(test_db_path)
    MigrationRunner(db).migrate()
    proj = ProjectRepository(db).create_project(name="Comp Proj", domain="comp.com")

    mock_resp = HttpResponse(
        url="https://comp.com",
        final_url="https://comp.com",
        status_code=200,
        content=b"<html><body>Testing compat</body></html>",
        headers={"Content-Type": "text/html"},
        response_time_ms=5.0,
    )

    with patch("engine.crawler.http_client.HttpClient.get", return_value=mock_resp):
        # 1. Call without on_progress (backward compatibility)
        aid1, res1 = run_audit(db, proj.id, CrawlConfig(seed_url="https://comp.com", max_pages=1))
        assert aid1 is not None
        assert res1.status == CrawlStatus.MAX_PAGES_REACHED

        # 2. Call with on_progress
        progress_calls = []

        def cb(event: dict[str, Any]) -> None:
            progress_calls.append(event)

        aid2, res2 = run_audit(
            db,
            proj.id,
            CrawlConfig(seed_url="https://comp.com", max_pages=1),
            on_progress=cb,
        )
        assert aid2 is not None
        assert len(progress_calls) >= 1
        assert progress_calls[0]["url"] in ("https://comp.com", "https://comp.com/")
        assert progress_calls[0]["status_code"] == 200

    db.close()
