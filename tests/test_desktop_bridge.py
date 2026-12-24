"""Comprehensive unit and integration tests for DesktopBridge and NDJSON IPC protocol."""

from __future__ import annotations

import io
import json
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from unittest.mock import patch

import pytest

from engine.audit.coordinator import run_audit
from engine.crawler.crawler import CrawlConfig, CrawlResult, CrawlStats, CrawlStatus
from engine.crawler.http_client import HttpResponse
from engine.desktop_bridge import PROTOCOL_VERSION, DesktopBridge
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.models import AuditStatus, IssueRecord, LinkRecord, PageRecord, PageSeoMetadata
from engine.storage.repositories import (
    AuditRunRepository,
    IssueRepository,
    LinkRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
)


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
    assert status_ev["data"]["completed_audits_count"] == 0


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

    # 1. Verify synchronous ack event
    events = stream.get_events()
    ack_ev = next(e for e in events if e.get("request_id") == "req-rep" and e.get("type") == "ack")
    assert ack_ev["action"] == "generate_report"
    assert ack_ev["status"] == "generating"
    assert ack_ev["audit_run_id"] == audit.id

    # 2. Verify asynchronous report_generated event
    rep_ev = stream.wait_for_event(
        lambda ev: ev.get("request_id") == "req-rep" and ev.get("type") == "report_generated",
        timeout=5.0,
    )
    assert rep_ev is not None
    assert rep_ev["audit_run_id"] == audit.id
    assert rep_ev["report_type"] == "client"
    assert rep_ev["domain"] == "reportproj.com"
    assert rep_ev["output_path"] == str(Path(out_file).resolve())
    assert rep_ev["page_count"] >= 1

    # 3. Verify PDF file on disk and magic header signature
    p = Path(out_file)
    assert p.exists()
    assert p.stat().st_size > 0
    with open(out_file, "rb") as f:
        assert f.read(5) == b"%PDF-"


def test_generate_developer_report_action(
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
    proj = proj_repo.create_project(name="Dev Proj", domain="devreport.com")
    audit_repo = AuditRunRepository(bridge.db)
    audit = audit_repo.create_audit_run(
        project_id=proj.id,
        seed_url="https://devreport.com",
        config=CrawlConfig(seed_url="https://devreport.com"),
    )

    out_file = str(tmp_path / "custom_developer_report.pdf")
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-dev-rep",
            "action": "generate_report",
            "audit_run_id": audit.id,
            "report_type": "developer",
            "output_path": out_file,
        })
    )

    # 1. Verify synchronous ack event
    events = stream.get_events()
    ack_ev = next(e for e in events if e.get("request_id") == "req-dev-rep" and e.get("type") == "ack")
    assert ack_ev["action"] == "generate_report"
    assert ack_ev["status"] == "generating"
    assert ack_ev["audit_run_id"] == audit.id

    # 2. Verify asynchronous report_generated event
    rep_ev = stream.wait_for_event(
        lambda ev: ev.get("request_id") == "req-dev-rep" and ev.get("type") == "report_generated",
        timeout=5.0,
    )
    assert rep_ev is not None
    assert rep_ev["audit_run_id"] == audit.id
    assert rep_ev["report_type"] == "developer"
    assert rep_ev["domain"] == "devreport.com"
    assert rep_ev["output_path"] == str(Path(out_file).resolve())
    assert rep_ev["page_count"] >= 1

    # 3. Verify PDF file on disk and magic header signature
    p = Path(out_file)
    assert p.exists()
    assert p.stat().st_size > 0
    with open(out_file, "rb") as f:
        assert f.read(5) == b"%PDF-"


def test_generate_report_nonexistent_audit_error(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
    tmp_path: Path,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )

    out_file = str(tmp_path / "nonexistent_report.pdf")
    nonexistent_id = "nonexistent-audit-9999"
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-err-audit",
            "action": "generate_report",
            "audit_run_id": nonexistent_id,
            "report_type": "client",
            "output_path": out_file,
        })
    )

    # 1. Verify initial ack
    events = stream.get_events()
    ack_ev = next(e for e in events if e.get("request_id") == "req-err-audit" and e.get("type") == "ack")
    assert ack_ev["action"] == "generate_report"
    assert ack_ev["status"] == "generating"

    # 2. Verify asynchronous error event
    err_ev = stream.wait_for_event(
        lambda ev: ev.get("request_id") == "req-err-audit" and ev.get("type") == "error",
        timeout=5.0,
    )
    assert err_ev is not None
    assert err_ev["error_code"] == "REPORT_FAILED"
    assert err_ev["audit_run_id"] == nonexistent_id
    assert "not found" in err_ev["message"].lower()
    assert not Path(out_file).exists()


def test_generate_report_invalid_type_error(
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
    proj = proj_repo.create_project(name="Type Proj", domain="typeproj.com")
    audit_repo = AuditRunRepository(bridge.db)
    audit = audit_repo.create_audit_run(
        project_id=proj.id,
        seed_url="https://typeproj.com",
        config=CrawlConfig(seed_url="https://typeproj.com"),
    )

    out_file = str(tmp_path / "invalid_type_report.pdf")
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-err-type",
            "action": "generate_report",
            "audit_run_id": audit.id,
            "report_type": "unsupported_format",
            "output_path": out_file,
        })
    )

    # 1. Verify initial ack
    events = stream.get_events()
    ack_ev = next(e for e in events if e.get("request_id") == "req-err-type" and e.get("type") == "ack")
    assert ack_ev["action"] == "generate_report"
    assert ack_ev["status"] == "generating"

    # 2. Verify asynchronous error event
    err_ev = stream.wait_for_event(
        lambda ev: ev.get("request_id") == "req-err-type" and ev.get("type") == "error",
        timeout=5.0,
    )
    assert err_ev is not None
    assert err_ev["error_code"] == "REPORT_FAILED"
    assert err_ev["audit_run_id"] == audit.id
    assert "not a valid reporttype" in err_ev["message"].lower() or "unsupported_format" in err_ev["message"].lower()
    assert not Path(out_file).exists()


def test_generate_report_missing_audit_id_and_not_initialized(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream

    # 1. Not initialized
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-rep-noinit",
            "action": "generate_report",
            "audit_run_id": "audit-123",
        })
    )
    events = stream.get_events()
    ev_noinit = next(e for e in events if e.get("request_id") == "req-rep-noinit")
    assert ev_noinit["type"] == "error"
    assert ev_noinit["error_code"] == "NOT_INITIALIZED"

    # 2. Initialized but missing audit_run_id
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-rep-missing",
            "action": "generate_report",
        })
    )
    events = stream.get_events()
    ev_missing = next(e for e in events if e.get("request_id") == "req-rep-missing")
    assert ev_missing["type"] == "error"
    assert ev_missing["error_code"] == "MISSING_FIELD"

    # 3. Invalid audit_run_id type (boolean or integer)
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-rep-badtype",
            "action": "generate_report",
            "audit_run_id": 12345,
        })
    )
    events = stream.get_events()
    ev_badtype = next(e for e in events if e.get("request_id") == "req-rep-badtype")
    assert ev_badtype["type"] == "error"
    assert ev_badtype["error_code"] == "MISSING_FIELD"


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


# =============================================================================
# Phase 7.3.1 Read Query Actions Tests
# =============================================================================


def test_list_projects_empty(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )
    bridge.handle_command_line(
        json.dumps({"request_id": "req-lp-empty", "action": "list_projects"})
    )

    events = stream.get_events()
    lp_ev = next(e for e in events if e.get("request_id") == "req-lp-empty")
    assert lp_ev["type"] == "ack"
    assert lp_ev["action"] == "list_projects"
    assert lp_ev["status"] == "ok"
    assert lp_ev["data"]["projects"] == []
    assert lp_ev["data"]["count"] == 0


def test_list_projects_multiple_with_audit_counts(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None
    proj_repo = ProjectRepository(bridge.db)
    audit_repo = AuditRunRepository(bridge.db)

    p1 = proj_repo.create_project(name="Site Alpha", domain="alpha.com")
    p2 = proj_repo.create_project(name="Site Beta", domain="beta.com")

    # Create 2 audits for p1 and 0 for p2
    audit_repo.create_audit_run(
        project_id=p1.id,
        seed_url="https://alpha.com",
        config=CrawlConfig(seed_url="https://alpha.com"),
    )
    audit_repo.create_audit_run(
        project_id=p1.id,
        seed_url="https://alpha.com/sub",
        config=CrawlConfig(seed_url="https://alpha.com/sub"),
    )

    bridge.handle_command_line(
        json.dumps({"request_id": "req-lp-multi", "action": "list_projects"})
    )
    events = stream.get_events()
    lp_ev = next(e for e in events if e.get("request_id") == "req-lp-multi")
    assert lp_ev["status"] == "ok"
    projects = lp_ev["data"]["projects"]
    assert len(projects) == 2

    # Map projects by id
    p_map = {p["id"]: p for p in projects}
    assert p1.id in p_map
    assert p2.id in p_map

    assert p_map[p1.id]["name"] == "Site Alpha"
    assert p_map[p1.id]["domain"] == "alpha.com"
    assert p_map[p1.id]["audit_count"] == 2
    assert "created_at" in p_map[p1.id]
    assert "updated_at" in p_map[p1.id]

    assert p_map[p2.id]["name"] == "Site Beta"
    assert p_map[p2.id]["domain"] == "beta.com"
    assert p_map[p2.id]["audit_count"] == 0


def test_list_projects_pagination_and_invalid_params(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None
    proj_repo = ProjectRepository(bridge.db)
    for i in range(5):
        proj_repo.create_project(name=f"Site {i}", domain=f"site{i}.com")

    # Limit = 2, offset = 0
    bridge.handle_command_line(
        json.dumps({"request_id": "req-p1", "action": "list_projects", "limit": 2, "offset": 0})
    )
    # Limit = 2, offset = 2
    bridge.handle_command_line(
        json.dumps({"request_id": "req-p2", "action": "list_projects", "limit": 2, "offset": 2})
    )
    # Invalid negative limit
    bridge.handle_command_line(
        json.dumps({"request_id": "req-p-err1", "action": "list_projects", "limit": -1})
    )
    # Invalid string offset
    bridge.handle_command_line(
        json.dumps({"request_id": "req-p-err2", "action": "list_projects", "offset": "invalid"})
    )
    # Invalid boolean limit
    bridge.handle_command_line(
        json.dumps({"request_id": "req-p-err3", "action": "list_projects", "limit": True})
    )

    events = stream.get_events()
    ev1 = next(e for e in events if e.get("request_id") == "req-p1")
    assert ev1["status"] == "ok"
    assert len(ev1["data"]["projects"]) == 2

    ev2 = next(e for e in events if e.get("request_id") == "req-p2")
    assert ev2["status"] == "ok"
    assert len(ev2["data"]["projects"]) == 2

    # Check invalid params
    err1 = next(e for e in events if e.get("request_id") == "req-p-err1")
    assert err1["type"] == "error"
    assert err1["error_code"] == "INVALID_PARAMETER"

    err2 = next(e for e in events if e.get("request_id") == "req-p-err2")
    assert err2["type"] == "error"
    assert err2["error_code"] == "INVALID_PARAMETER"

    err3 = next(e for e in events if e.get("request_id") == "req-p-err3")
    assert err3["type"] == "error"
    assert err3["error_code"] == "INVALID_PARAMETER"


def test_list_audit_runs_empty_and_all(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )
    # 1. Empty audit runs
    bridge.handle_command_line(
        json.dumps({"request_id": "req-lar-empty", "action": "list_audit_runs"})
    )
    events = stream.get_events()
    ev_empty = next(e for e in events if e.get("request_id") == "req-lar-empty")
    assert ev_empty["status"] == "ok"
    assert ev_empty["data"]["audit_runs"] == []
    assert ev_empty["data"]["count"] == 0
    assert ev_empty["data"]["total"] == 0

    # 2. Add audit runs
    assert bridge.db is not None
    proj_repo = ProjectRepository(bridge.db)
    audit_repo = AuditRunRepository(bridge.db)
    p = proj_repo.create_project(name="Audit Host", domain="host.com")
    run1 = audit_repo.create_audit_run(
        project_id=p.id,
        seed_url="https://host.com",
        config=CrawlConfig(seed_url="https://host.com"),
    )
    audit_repo.update_status(run1.id, AuditStatus.COMPLETED)

    bridge.handle_command_line(
        json.dumps({"request_id": "req-lar-all", "action": "list_audit_runs"})
    )
    events = stream.get_events()
    ev_all = next(e for e in events if e.get("request_id") == "req-lar-all")
    assert ev_all["status"] == "ok"
    assert ev_all["data"]["total"] == 1
    assert ev_all["data"]["count"] == 1
    runs = ev_all["data"]["audit_runs"]
    assert len(runs) == 1
    r0 = runs[0]
    assert r0["id"] == run1.id
    assert r0["project_id"] == p.id
    assert r0["seed_url"] == "https://host.com"
    assert r0["status"] == "completed"
    assert "started_at" in r0
    assert "stats" in r0
    assert "pages_crawled" in r0
    assert "discovered_count" in r0
    assert "errors_count" in r0


def test_list_audit_runs_filtered_by_project(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None
    proj_repo = ProjectRepository(bridge.db)
    audit_repo = AuditRunRepository(bridge.db)

    p1 = proj_repo.create_project(name="Site 1", domain="site1.com")
    p2 = proj_repo.create_project(name="Site 2", domain="site2.com")

    run_p1_a = audit_repo.create_audit_run(p1.id, "https://site1.com", CrawlConfig(seed_url="https://site1.com"))
    run_p1_b = audit_repo.create_audit_run(p1.id, "https://site1.com/sub", CrawlConfig(seed_url="https://site1.com/sub"))
    run_p2 = audit_repo.create_audit_run(p2.id, "https://site2.com", CrawlConfig(seed_url="https://site2.com"))

    # Query with project_id = p1.id
    bridge.handle_command_line(
        json.dumps({"request_id": "req-filter-p1", "action": "list_audit_runs", "project_id": p1.id})
    )
    # Query with project_id = p2.id
    bridge.handle_command_line(
        json.dumps({"request_id": "req-filter-p2", "action": "list_audit_runs", "project_id": p2.id})
    )
    # Query with nonexistent project_id
    bridge.handle_command_line(
        json.dumps({"request_id": "req-filter-none", "action": "list_audit_runs", "project_id": "nonexistent-id"})
    )

    events = stream.get_events()
    ev_p1 = next(e for e in events if e.get("request_id") == "req-filter-p1")
    assert ev_p1["status"] == "ok"
    assert len(ev_p1["data"]["audit_runs"]) == 2
    assert ev_p1["data"]["count"] == 2
    assert ev_p1["data"]["total"] == 2
    assert {r["id"] for r in ev_p1["data"]["audit_runs"]} == {run_p1_a.id, run_p1_b.id}

    ev_p2 = next(e for e in events if e.get("request_id") == "req-filter-p2")
    assert ev_p2["status"] == "ok"
    assert len(ev_p2["data"]["audit_runs"]) == 1
    assert ev_p2["data"]["count"] == 1
    assert ev_p2["data"]["total"] == 1
    assert ev_p2["data"]["audit_runs"][0]["id"] == run_p2.id

    ev_none = next(e for e in events if e.get("request_id") == "req-filter-none")
    assert ev_none["status"] == "ok"
    assert ev_none["data"]["audit_runs"] == []
    assert ev_none["data"]["count"] == 0
    assert ev_none["data"]["total"] == 0


def test_list_audit_runs_pagination_and_invalid_params(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None
    p = ProjectRepository(bridge.db).create_project("Site P", "p.com")
    audit_repo = AuditRunRepository(bridge.db)
    for i in range(4):
        audit_repo.create_audit_run(p.id, f"https://p.com/{i}", CrawlConfig(seed_url=f"https://p.com/{i}"))

    # Valid pagination: limit=2, offset=1
    bridge.handle_command_line(
        json.dumps({"request_id": "req-page", "action": "list_audit_runs", "limit": 2, "offset": 1})
    )
    # Invalid limit < 0
    bridge.handle_command_line(
        json.dumps({"request_id": "req-lar-inv1", "action": "list_audit_runs", "limit": -1})
    )
    # Invalid offset < 0
    bridge.handle_command_line(
        json.dumps({"request_id": "req-lar-inv2", "action": "list_audit_runs", "offset": -10})
    )
    # Invalid project_id empty string
    bridge.handle_command_line(
        json.dumps({"request_id": "req-lar-inv3", "action": "list_audit_runs", "project_id": "   "})
    )
    # Invalid project_id non-string
    bridge.handle_command_line(
        json.dumps({"request_id": "req-lar-inv4", "action": "list_audit_runs", "project_id": 123})
    )

    events = stream.get_events()
    ev_page = next(e for e in events if e.get("request_id") == "req-page")
    assert ev_page["status"] == "ok"
    assert len(ev_page["data"]["audit_runs"]) == 2
    assert ev_page["data"]["count"] == 2
    assert ev_page["data"]["total"] == 4
    assert ev_page["data"]["limit"] == 2
    assert ev_page["data"]["offset"] == 1

    inv1 = next(e for e in events if e.get("request_id") == "req-lar-inv1")
    assert inv1["type"] == "error"
    assert inv1["error_code"] == "INVALID_PARAMETER"

    inv2 = next(e for e in events if e.get("request_id") == "req-lar-inv2")
    assert inv2["type"] == "error"
    assert inv2["error_code"] == "INVALID_PARAMETER"

    inv3 = next(e for e in events if e.get("request_id") == "req-lar-inv3")
    assert inv3["type"] == "error"
    assert inv3["error_code"] == "INVALID_PARAMETER"

    inv4 = next(e for e in events if e.get("request_id") == "req-lar-inv4")
    assert inv4["type"] == "error"
    assert inv4["error_code"] == "INVALID_PARAMETER"


def test_list_audit_runs_unlimited_mode_limit_zero(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None
    proj_repo = ProjectRepository(bridge.db)
    audit_repo = AuditRunRepository(bridge.db)

    p1 = proj_repo.create_project("Project Alpha", "alpha.com")
    p2 = proj_repo.create_project("Project Beta", "beta.com")

    # Create 6 audit runs for p1 and 4 for p2 (total 10)
    p1_runs = [
        audit_repo.create_audit_run(p1.id, f"https://alpha.com/{i}", CrawlConfig(seed_url=f"https://alpha.com/{i}"))
        for i in range(6)
    ]
    p2_runs = [
        audit_repo.create_audit_run(p2.id, f"https://beta.com/{i}", CrawlConfig(seed_url=f"https://beta.com/{i}"))
        for i in range(4)
    ]

    # 1. Unlimited mode across all projects (limit=0)
    bridge.handle_command_line(
        json.dumps({"request_id": "req-unlimited-all", "action": "list_audit_runs", "limit": 0})
    )

    # 2. Unlimited mode with project filter (limit=0, project_id=p1.id)
    bridge.handle_command_line(
        json.dumps({"request_id": "req-unlimited-p1", "action": "list_audit_runs", "limit": 0, "project_id": p1.id})
    )

    # 3. Unlimited mode with offset (limit=0, offset=3)
    bridge.handle_command_line(
        json.dumps({"request_id": "req-unlimited-offset", "action": "list_audit_runs", "limit": 0, "offset": 3})
    )

    # 4. Standard positive limit (limit=3) continues working
    bridge.handle_command_line(
        json.dumps({"request_id": "req-limited-pos", "action": "list_audit_runs", "limit": 3})
    )

    # 5. Negative limit remains rejected
    bridge.handle_command_line(
        json.dumps({"request_id": "req-neg-limit", "action": "list_audit_runs", "limit": -5})
    )

    events = stream.get_events()

    # Verify unlimited all
    ev_all = next(e for e in events if e.get("request_id") == "req-unlimited-all")
    assert ev_all["status"] == "ok"
    assert ev_all["data"]["total"] == 10
    assert ev_all["data"]["count"] == 10
    assert ev_all["data"]["limit"] == 0
    assert ev_all["data"]["offset"] == 0
    assert len(ev_all["data"]["audit_runs"]) == 10

    # Verify unlimited project filtered
    ev_p1 = next(e for e in events if e.get("request_id") == "req-unlimited-p1")
    assert ev_p1["status"] == "ok"
    assert ev_p1["data"]["total"] == 6
    assert ev_p1["data"]["count"] == 6
    assert ev_p1["data"]["limit"] == 0
    assert len(ev_p1["data"]["audit_runs"]) == 6
    assert {r["id"] for r in ev_p1["data"]["audit_runs"]} == {r.id for r in p1_runs}

    # Verify unlimited with offset
    ev_off = next(e for e in events if e.get("request_id") == "req-unlimited-offset")
    assert ev_off["status"] == "ok"
    assert ev_off["data"]["total"] == 10
    assert ev_off["data"]["count"] == 7
    assert ev_off["data"]["limit"] == 0
    assert ev_off["data"]["offset"] == 3
    assert len(ev_off["data"]["audit_runs"]) == 7

    # Verify standard positive limit
    ev_pos = next(e for e in events if e.get("request_id") == "req-limited-pos")
    assert ev_pos["status"] == "ok"
    assert ev_pos["data"]["total"] == 10
    assert ev_pos["data"]["count"] == 3
    assert ev_pos["data"]["limit"] == 3
    assert len(ev_pos["data"]["audit_runs"]) == 3

    # Verify negative limit rejection
    ev_neg = next(e for e in events if e.get("request_id") == "req-neg-limit")
    assert ev_neg["type"] == "error"
    assert ev_neg["error_code"] == "INVALID_PARAMETER"


def test_get_audit_details_success(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None
    proj = ProjectRepository(bridge.db).create_project(name="Details Site", domain="details.com")
    audit_repo = AuditRunRepository(bridge.db)
    audit = audit_repo.create_audit_run(
        project_id=proj.id,
        seed_url="https://details.com",
        config=CrawlConfig(seed_url="https://details.com"),
    )
    audit_repo.update_completion(
        audit.id,
        status=AuditStatus.COMPLETED,
        stats={"pages_crawled": 1, "duration_seconds": 1.5},
        errors=[],
        discovered_urls=["https://details.com/about"],
    )

    # Insert page
    page_repo = PageRepository(bridge.db)
    p_rec = page_repo.insert_page(
        PageRecord(
            audit_run_id=audit.id,
            url="https://details.com",
            final_url="https://details.com",
            status_code=200,
        )
    )

    # Insert links
    link_repo = LinkRepository(bridge.db)
    link_repo.insert_link(
        LinkRecord(
            audit_run_id=audit.id,
            source_page_id=p_rec.id,
            url="https://details.com/about",
            raw_href="/about",
            is_internal=True,
        )
    )
    link_repo.insert_link(
        LinkRecord(
            audit_run_id=audit.id,
            source_page_id=p_rec.id,
            url="https://external.com",
            raw_href="https://external.com",
            is_internal=False,
        )
    )

    # Insert issues
    issue_repo = IssueRepository(bridge.db)
    issue_repo.create_issue(
        audit_run_id=audit.id,
        page_id=p_rec.id,
        code="TITLE_MISSING",
        category="Content",
        severity="critical",
        message="Title is missing",
    )
    issue_repo.create_issue(
        audit_run_id=audit.id,
        page_id=p_rec.id,
        code="IMG_NO_ALT",
        category="Content",
        severity="warning",
        message="Image missing alt",
    )
    issue_repo.create_issue(
        audit_run_id=audit.id,
        page_id=p_rec.id,
        code="NOINDEX",
        category="Indexability",
        severity="info",
        message="Page has noindex",
    )

    # Execute get_audit_details
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-details",
            "action": "get_audit_details",
            "audit_run_id": audit.id,
        })
    )

    events = stream.get_events()
    ev = next(e for e in events if e.get("request_id") == "req-details")
    assert ev["type"] == "ack"
    assert ev["action"] == "get_audit_details"
    assert ev["status"] == "ok"
    assert ev["audit_run_id"] == audit.id

    data = ev["data"]
    assert data["audit_run"]["id"] == audit.id
    assert data["audit_run"]["status"] == "completed"
    assert data["audit_run"]["seed_url"] == "https://details.com"
    assert data["audit_run"]["discovered_urls_count"] == 1
    assert data["audit_run"]["stats"]["pages_crawled"] == 1

    assert data["project"]["id"] == proj.id
    assert data["project"]["name"] == "Details Site"
    assert data["project"]["domain"] == "details.com"

    assert data["pages_count"] == 1
    # Authoritative template-adjusted score: 1 critical (24.0) + 1 warning (8.0) + 1 info (0.0) -> 68
    assert data["health_score"] == 68

    assert data["links_count"]["total"] == 2
    assert data["links_count"]["internal"] == 1
    assert data["links_count"]["external"] == 1

    assert data["issues_count"]["total"] == 3
    assert data["issues_count"]["by_severity"]["critical"] == 1
    assert data["issues_count"]["by_severity"]["warning"] == 1
    assert data["issues_count"]["by_severity"]["info"] == 1
    assert data["issues_count"]["by_category"]["Content"] == 2
    assert data["issues_count"]["by_category"]["Indexability"] == 1


def test_get_audit_details_not_found(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-not-found",
            "action": "get_audit_details",
            "audit_run_id": "missing-uuid-1234",
        })
    )

    events = stream.get_events()
    ev = next(e for e in events if e.get("request_id") == "req-not-found")
    assert ev["type"] == "error"
    assert ev["error_code"] == "AUDIT_NOT_FOUND"
    assert ev["audit_run_id"] == "missing-uuid-1234"
    assert "not found" in ev["message"]


def test_get_audit_details_missing_or_invalid_id(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )

    # Missing audit_run_id
    bridge.handle_command_line(
        json.dumps({"request_id": "req-m1", "action": "get_audit_details"})
    )
    # Empty string audit_run_id
    bridge.handle_command_line(
        json.dumps({"request_id": "req-m2", "action": "get_audit_details", "audit_run_id": "   "})
    )
    # Non-string audit_run_id
    bridge.handle_command_line(
        json.dumps({"request_id": "req-m3", "action": "get_audit_details", "audit_run_id": 9999})
    )

    events = stream.get_events()
    for req in ("req-m1", "req-m2", "req-m3"):
        ev = next(e for e in events if e.get("request_id") == req)
        assert ev["type"] == "error"
        assert ev["error_code"] == "MISSING_FIELD"


def test_query_actions_not_initialized(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
) -> None:
    bridge, stream = bridge_and_stream

    bridge.handle_command_line(json.dumps({"request_id": "req-u1", "action": "list_projects"}))
    bridge.handle_command_line(json.dumps({"request_id": "req-u2", "action": "list_audit_runs"}))
    bridge.handle_command_line(
        json.dumps({"request_id": "req-u3", "action": "get_audit_details", "audit_run_id": "any-id"})
    )
    bridge.handle_command_line(
        json.dumps({"request_id": "req-u4", "action": "list_pages", "audit_run_id": "any-id"})
    )
    bridge.handle_command_line(
        json.dumps({"request_id": "req-u5", "action": "list_issues", "audit_run_id": "any-id"})
    )
    bridge.handle_command_line(
        json.dumps({"request_id": "req-u6", "action": "get_page_details", "audit_run_id": "any-id", "page_id": 1})
    )
    bridge.handle_command_line(
        json.dumps({"request_id": "req-u7", "action": "list_links", "audit_run_id": "any-id"})
    )

    events = stream.get_events()
    for req in ("req-u1", "req-u2", "req-u3", "req-u4", "req-u5", "req-u6", "req-u7"):
        ev = next(e for e in events if e.get("request_id") == req)
        assert ev["type"] == "error"
        assert ev["error_code"] == "NOT_INITIALIZED"


def test_query_actions_do_not_mutate_database(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None

    # Populate 1 project, 1 audit, 1 page, 1 link, 1 issue
    p = ProjectRepository(bridge.db).create_project("Read Only", "ro.com")
    audit = AuditRunRepository(bridge.db).create_audit_run(
        p.id, "https://ro.com", CrawlConfig(seed_url="https://ro.com")
    )
    page = PageRepository(bridge.db).insert_page(
        PageRecord(audit_run_id=audit.id, url="https://ro.com", final_url="https://ro.com", status_code=200)
    )
    LinkRepository(bridge.db).insert_link(
        LinkRecord(audit_run_id=audit.id, source_page_id=page.id, url="https://ro.com/sub", raw_href="/sub")
    )
    IssueRepository(bridge.db).create_issue(
        audit_run_id=audit.id, page_id=page.id, code="TEST", category="Test", severity="info", message="Test"
    )

    def _get_counts() -> tuple[int, int, int, int, int]:
        assert bridge.db is not None
        with bridge.db.get_connection() as conn:
            p_cnt = conn.execute("SELECT count(*) FROM projects;").fetchone()[0]
            a_cnt = conn.execute("SELECT count(*) FROM audit_runs;").fetchone()[0]
            pg_cnt = conn.execute("SELECT count(*) FROM pages;").fetchone()[0]
            l_cnt = conn.execute("SELECT count(*) FROM links;").fetchone()[0]
            i_cnt = conn.execute("SELECT count(*) FROM issues;").fetchone()[0]
        return (p_cnt, a_cnt, pg_cnt, l_cnt, i_cnt)

    counts_before = _get_counts()

    # Repeatedly run read queries
    for i in range(3):
        bridge.handle_command_line(json.dumps({"request_id": f"lp-{i}", "action": "list_projects"}))
        bridge.handle_command_line(json.dumps({"request_id": f"lar-{i}", "action": "list_audit_runs"}))
        bridge.handle_command_line(
            json.dumps({"request_id": f"gad-{i}", "action": "get_audit_details", "audit_run_id": audit.id})
        )
        bridge.handle_command_line(
            json.dumps({"request_id": f"lpg-{i}", "action": "list_pages", "audit_run_id": audit.id})
        )
        bridge.handle_command_line(
            json.dumps({"request_id": f"lis-{i}", "action": "list_issues", "audit_run_id": audit.id})
        )
        bridge.handle_command_line(
            json.dumps({"request_id": f"gpd-{i}", "action": "get_page_details", "audit_run_id": audit.id, "page_id": page.id})
        )
        bridge.handle_command_line(
            json.dumps({"request_id": f"llk-{i}", "action": "list_links", "audit_run_id": audit.id})
        )

    counts_after = _get_counts()
    assert counts_before == counts_after == (1, 1, 1, 1, 1)


def test_get_system_status_completed_audits_count(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None
    proj_repo = ProjectRepository(bridge.db)
    audit_repo = AuditRunRepository(bridge.db)
    p = proj_repo.create_project(name="Stats Project", domain="stats.com")

    # 1. Zero completed audits initially
    bridge.handle_command_line(
        json.dumps({"request_id": "status-0", "action": "get_system_status"})
    )
    events = stream.get_events()
    ev0 = next(e for e in events if e.get("request_id") == "status-0")
    assert ev0["status"] == "ok"
    assert ev0["data"]["initialized"] is True
    assert ev0["data"]["db_path"] == test_db_path
    assert ev0["data"]["protocol_version"] == PROTOCOL_VERSION
    assert ev0["data"]["active_audit"] is None
    assert ev0["data"]["projects_count"] == 1
    assert ev0["data"]["completed_audits_count"] == 0

    # 2. Add 1 completed audit
    a1 = audit_repo.create_audit_run(
        project_id=p.id,
        seed_url="https://stats.com/1",
        config=CrawlConfig(seed_url="https://stats.com/1"),
    )
    audit_repo.update_status(a1.id, AuditStatus.COMPLETED)

    bridge.handle_command_line(
        json.dumps({"request_id": "status-1", "action": "get_system_status"})
    )
    events = stream.get_events()
    ev1 = next(e for e in events if e.get("request_id") == "status-1")
    assert ev1["data"]["completed_audits_count"] == 1

    # 3. Add 1 max_pages_reached audit
    a2 = audit_repo.create_audit_run(
        project_id=p.id,
        seed_url="https://stats.com/2",
        config=CrawlConfig(seed_url="https://stats.com/2"),
    )
    audit_repo.update_status(a2.id, AuditStatus.MAX_PAGES_REACHED)

    bridge.handle_command_line(
        json.dumps({"request_id": "status-2", "action": "get_system_status"})
    )
    events = stream.get_events()
    ev2 = next(e for e in events if e.get("request_id") == "status-2")
    assert ev2["data"]["completed_audits_count"] == 2

    # 4. Add audits with other statuses that should NOT be counted
    excluded_statuses = [
        AuditStatus.FAILED,
        AuditStatus.CANCELLED,
        AuditStatus.RUNNING,
        AuditStatus.PENDING,
        AuditStatus.INTERRUPTED,
    ]
    for idx, st in enumerate(excluded_statuses):
        ax = audit_repo.create_audit_run(
            project_id=p.id,
            seed_url=f"https://stats.com/excluded/{idx}",
            config=CrawlConfig(seed_url=f"https://stats.com/excluded/{idx}"),
        )
        audit_repo.update_status(ax.id, st)

    bridge.handle_command_line(
        json.dumps({"request_id": "status-excluded", "action": "get_system_status"})
    )
    events = stream.get_events()
    ev_ex = next(e for e in events if e.get("request_id") == "status-excluded")
    assert ev_ex["data"]["completed_audits_count"] == 2

    # 5. Add 10 more completed audits (total becomes 12, demonstrating count beyond 10-page limit)
    for i in range(10):
        extra = audit_repo.create_audit_run(
            project_id=p.id,
            seed_url=f"https://stats.com/extra/{i}",
            config=CrawlConfig(seed_url=f"https://stats.com/extra/{i}"),
        )
        audit_repo.update_status(extra.id, AuditStatus.COMPLETED)

    bridge.handle_command_line(
        json.dumps({"request_id": "status-12", "action": "get_system_status"})
    )
    events = stream.get_events()
    ev12 = next(e for e in events if e.get("request_id") == "status-12")
    assert ev12["data"]["completed_audits_count"] == 12
    assert ev12["data"]["projects_count"] == 1
    assert ev12["data"]["active_audit"] is None


# -----------------------------------------------------------------------------
# Site Audit Read Query Actions (list_pages, list_issues, get_page_details)
# -----------------------------------------------------------------------------


def test_list_pages_success_and_pagination(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "init-1", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None

    proj = ProjectRepository(bridge.db).create_project(name="Pages Site", domain="pages.com")
    audit = AuditRunRepository(bridge.db).create_audit_run(
        project_id=proj.id,
        seed_url="https://pages.com",
        config=CrawlConfig(seed_url="https://pages.com"),
    )
    page_repo = PageRepository(bridge.db)
    inserted_pages = []
    for idx in range(1, 6):
        p = page_repo.insert_page(
            PageRecord(
                audit_run_id=audit.id,
                url=f"https://pages.com/page-{idx}",
                final_url=f"https://pages.com/page-{idx}",
                status_code=200 if idx != 4 else 404,
                depth=idx,
                response_time_ms=10.0 * idx,
            )
        )
        inserted_pages.append(p)

    # 1. Page 1 (limit 2, offset 0)
    bridge.handle_command_line(
        json.dumps({
            "request_id": "pages-p1",
            "action": "list_pages",
            "audit_run_id": audit.id,
            "limit": 2,
            "offset": 0,
        })
    )
    events = stream.get_events()
    ev1 = next(e for e in events if e.get("request_id") == "pages-p1")
    assert ev1["type"] == "ack"
    assert ev1["action"] == "list_pages"
    assert ev1["status"] == "ok"
    assert ev1["audit_run_id"] == audit.id
    d1 = ev1["data"]
    assert d1["total"] == 5
    assert d1["limit"] == 2
    assert d1["offset"] == 0
    assert len(d1["pages"]) == 2
    assert d1["pages"][0]["id"] == inserted_pages[0].id
    assert d1["pages"][1]["id"] == inserted_pages[1].id
    # Ensure large payload arrays (discovered_links, headers) are not included
    assert "discovered_links" not in d1["pages"][0]
    assert "headers" not in d1["pages"][0]

    # 2. Page 2 (limit 2, offset 2)
    bridge.handle_command_line(
        json.dumps({
            "request_id": "pages-p2",
            "action": "list_pages",
            "audit_run_id": audit.id,
            "limit": 2,
            "offset": 2,
        })
    )
    events = stream.get_events()
    ev2 = next(e for e in events if e.get("request_id") == "pages-p2")
    d2 = ev2["data"]
    assert d2["total"] == 5
    assert len(d2["pages"]) == 2
    assert d2["pages"][0]["id"] == inserted_pages[2].id
    assert d2["pages"][1]["id"] == inserted_pages[3].id

    # 3. Page 3 (limit 2, offset 4)
    bridge.handle_command_line(
        json.dumps({
            "request_id": "pages-p3",
            "action": "list_pages",
            "audit_run_id": audit.id,
            "limit": 2,
            "offset": 4,
        })
    )
    events = stream.get_events()
    ev3 = next(e for e in events if e.get("request_id") == "pages-p3")
    d3 = ev3["data"]
    assert d3["total"] == 5
    assert len(d3["pages"]) == 1
    assert d3["pages"][0]["id"] == inserted_pages[4].id

    # 4. Beyond total offset
    bridge.handle_command_line(
        json.dumps({
            "request_id": "pages-p4",
            "action": "list_pages",
            "audit_run_id": audit.id,
            "limit": 2,
            "offset": 10,
        })
    )
    events = stream.get_events()
    ev4 = next(e for e in events if e.get("request_id") == "pages-p4")
    assert ev4["data"]["total"] == 5
    assert ev4["data"]["pages"] == []


def test_list_pages_filters_status_code_and_search(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "init-filters", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None

    proj = ProjectRepository(bridge.db).create_project(name="Filter Site", domain="filter.com")
    audit = AuditRunRepository(bridge.db).create_audit_run(
        project_id=proj.id,
        seed_url="https://filter.com",
        config=CrawlConfig(seed_url="https://filter.com"),
    )
    page_repo = PageRepository(bridge.db)
    p_home = page_repo.insert_page(
        PageRecord(audit_run_id=audit.id, url="https://filter.com/", final_url="https://filter.com/", status_code=200)
    )
    p_blog = page_repo.insert_page(
        PageRecord(audit_run_id=audit.id, url="https://filter.com/blog/article-1", final_url="https://filter.com/blog/article-1", status_code=200)
    )
    p_404 = page_repo.insert_page(
        PageRecord(audit_run_id=audit.id, url="https://filter.com/missing-page", final_url="https://filter.com/missing-page", status_code=404)
    )
    p_redir = page_repo.insert_page(
        PageRecord(audit_run_id=audit.id, url="https://filter.com/old-blog", final_url="https://filter.com/blog/article-1", status_code=301, is_redirect=True)
    )

    # 1. Filter status_code = 404
    bridge.handle_command_line(
        json.dumps({
            "request_id": "filter-status",
            "action": "list_pages",
            "audit_run_id": audit.id,
            "status_code": 404,
        })
    )
    events = stream.get_events()
    ev_status = next(e for e in events if e.get("request_id") == "filter-status")
    assert ev_status["data"]["total"] == 1
    assert len(ev_status["data"]["pages"]) == 1
    assert ev_status["data"]["pages"][0]["id"] == p_404.id

    # 2. Filter search = "blog" (matches /blog/article-1 and /old-blog by final_url or url)
    bridge.handle_command_line(
        json.dumps({
            "request_id": "filter-search",
            "action": "list_pages",
            "audit_run_id": audit.id,
            "search": "blog",
        })
    )
    events = stream.get_events()
    ev_search = next(e for e in events if e.get("request_id") == "filter-search")
    assert ev_search["data"]["total"] == 2
    matched_ids = {p["id"] for p in ev_search["data"]["pages"]}
    assert matched_ids == {p_blog.id, p_redir.id}

    # 3. Combined filter: search = "blog" AND status_code = 200
    bridge.handle_command_line(
        json.dumps({
            "request_id": "filter-combined",
            "action": "list_pages",
            "audit_run_id": audit.id,
            "status_code": 200,
            "search": "blog",
        })
    )
    events = stream.get_events()
    ev_comb = next(e for e in events if e.get("request_id") == "filter-combined")
    assert ev_comb["data"]["total"] == 1
    assert ev_comb["data"]["pages"][0]["id"] == p_blog.id

    # 4. Search matching no records
    bridge.handle_command_line(
        json.dumps({
            "request_id": "filter-empty",
            "action": "list_pages",
            "audit_run_id": audit.id,
            "search": "nonexistent-xyz",
        })
    )
    events = stream.get_events()
    ev_empty = next(e for e in events if e.get("request_id") == "filter-empty")
    assert ev_empty["data"]["total"] == 0
    assert ev_empty["data"]["pages"] == []


def test_list_pages_validation_and_errors(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "init-err", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None
    proj = ProjectRepository(bridge.db).create_project(name="Err Site", domain="err.com")
    audit = AuditRunRepository(bridge.db).create_audit_run(
        project_id=proj.id,
        seed_url="https://err.com",
        config=CrawlConfig(seed_url="https://err.com"),
    )

    # Missing audit_run_id
    bridge.handle_command_line(json.dumps({"request_id": "err-m1", "action": "list_pages"}))
    # Blank audit_run_id
    bridge.handle_command_line(json.dumps({"request_id": "err-m2", "action": "list_pages", "audit_run_id": "   "}))
    # Nonexistent audit_run_id
    bridge.handle_command_line(json.dumps({"request_id": "err-m3", "action": "list_pages", "audit_run_id": "fake-uuid"}))
    # Invalid limit (< 1)
    bridge.handle_command_line(json.dumps({"request_id": "err-lim-0", "action": "list_pages", "audit_run_id": audit.id, "limit": 0}))
    # Invalid limit (> 200)
    bridge.handle_command_line(json.dumps({"request_id": "err-lim-201", "action": "list_pages", "audit_run_id": audit.id, "limit": 201}))
    # Invalid limit boolean
    bridge.handle_command_line(json.dumps({"request_id": "err-lim-bool", "action": "list_pages", "audit_run_id": audit.id, "limit": True}))
    # Invalid offset (< 0)
    bridge.handle_command_line(json.dumps({"request_id": "err-off-neg", "action": "list_pages", "audit_run_id": audit.id, "offset": -1}))
    # Invalid offset boolean
    bridge.handle_command_line(json.dumps({"request_id": "err-off-bool", "action": "list_pages", "audit_run_id": audit.id, "offset": True}))
    # Invalid status_code
    bridge.handle_command_line(json.dumps({"request_id": "err-sc-99", "action": "list_pages", "audit_run_id": audit.id, "status_code": 99}))
    # Invalid search non-string
    bridge.handle_command_line(json.dumps({"request_id": "err-search-num", "action": "list_pages", "audit_run_id": audit.id, "search": 1234}))

    events = stream.get_events()
    ev_m1 = next(e for e in events if e.get("request_id") == "err-m1")
    assert ev_m1["error_code"] == "MISSING_FIELD"
    ev_m2 = next(e for e in events if e.get("request_id") == "err-m2")
    assert ev_m2["error_code"] == "MISSING_FIELD"
    ev_m3 = next(e for e in events if e.get("request_id") == "err-m3")
    assert ev_m3["error_code"] == "AUDIT_NOT_FOUND"

    for req in ("err-lim-0", "err-lim-201", "err-lim-bool", "err-off-neg", "err-off-bool", "err-sc-99", "err-search-num"):
        ev = next(e for e in events if e.get("request_id") == req)
        assert ev["error_code"] == "INVALID_PARAMETER"


def test_list_issues_success_and_pagination(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "init-iss", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None

    proj = ProjectRepository(bridge.db).create_project(name="Issues Site", domain="iss.com")
    audit = AuditRunRepository(bridge.db).create_audit_run(
        project_id=proj.id,
        seed_url="https://iss.com",
        config=CrawlConfig(seed_url="https://iss.com"),
    )
    page = PageRepository(bridge.db).insert_page(
        PageRecord(audit_run_id=audit.id, url="https://iss.com", final_url="https://iss.com", status_code=200)
    )

    issue_repo = IssueRepository(bridge.db)
    for i in range(1, 7):
        issue_repo.create_issue(
            audit_run_id=audit.id,
            page_id=page.id,
            code=f"ISSUE_{i}",
            category="content" if i <= 3 else "links",
            severity="critical" if i % 2 == 1 else "warning",
            message=f"Diagnostic issue {i}",
            details={"index": i},
        )

    # 1. Page 1 (limit 3, offset 0)
    bridge.handle_command_line(
        json.dumps({
            "request_id": "iss-p1",
            "action": "list_issues",
            "audit_run_id": audit.id,
            "limit": 3,
            "offset": 0,
        })
    )
    events = stream.get_events()
    ev1 = next(e for e in events if e.get("request_id") == "iss-p1")
    assert ev1["type"] == "ack"
    assert ev1["action"] == "list_issues"
    assert ev1["status"] == "ok"
    assert ev1["audit_run_id"] == audit.id
    d1 = ev1["data"]
    assert d1["total"] == 6
    assert d1["limit"] == 3
    assert d1["offset"] == 0
    assert len(d1["issues"]) == 3
    assert d1["issues"][0]["code"] == "ISSUE_1"
    assert d1["issues"][0]["details"] == {"index": 1}

    # 2. Page 2 (limit 3, offset 3)
    bridge.handle_command_line(
        json.dumps({
            "request_id": "iss-p2",
            "action": "list_issues",
            "audit_run_id": audit.id,
            "limit": 3,
            "offset": 3,
        })
    )
    events = stream.get_events()
    ev2 = next(e for e in events if e.get("request_id") == "iss-p2")
    d2 = ev2["data"]
    assert d2["total"] == 6
    assert len(d2["issues"]) == 3
    assert d2["issues"][0]["code"] == "ISSUE_4"


def test_list_issues_filters_category_severity_page(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "init-iss-filters", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None

    proj = ProjectRepository(bridge.db).create_project(name="Filter Issues", domain="fi.com")
    audit = AuditRunRepository(bridge.db).create_audit_run(
        project_id=proj.id,
        seed_url="https://fi.com",
        config=CrawlConfig(seed_url="https://fi.com"),
    )
    page1 = PageRepository(bridge.db).insert_page(
        PageRecord(audit_run_id=audit.id, url="https://fi.com/1", final_url="https://fi.com/1", status_code=200)
    )
    page2 = PageRepository(bridge.db).insert_page(
        PageRecord(audit_run_id=audit.id, url="https://fi.com/2", final_url="https://fi.com/2", status_code=200)
    )

    issue_repo = IssueRepository(bridge.db)
    issue_repo.create_issue(
        audit_run_id=audit.id, page_id=page1.id, code="C_CRIT", category="content", severity="critical", message="Crit"
    )
    issue_repo.create_issue(
        audit_run_id=audit.id, page_id=page1.id, code="C_WARN", category="content", severity="warning", message="Warn"
    )
    issue_repo.create_issue(
        audit_run_id=audit.id, page_id=page2.id, code="L_CRIT", category="links", severity="critical", message="Link crit"
    )
    issue_repo.create_issue(
        audit_run_id=audit.id, page_id=page2.id, code="H_INFO", category="http", severity="info", message="Http info"
    )

    # 1. Category filter (case-insensitive)
    bridge.handle_command_line(
        json.dumps({"request_id": "f-cat", "action": "list_issues", "audit_run_id": audit.id, "category": "Content"})
    )
    events = stream.get_events()
    ev_cat = next(e for e in events if e.get("request_id") == "f-cat")
    assert ev_cat["data"]["total"] == 2
    assert {i["code"] for i in ev_cat["data"]["issues"]} == {"C_CRIT", "C_WARN"}

    # 2. Severity filter
    bridge.handle_command_line(
        json.dumps({"request_id": "f-sev", "action": "list_issues", "audit_run_id": audit.id, "severity": "critical"})
    )
    events = stream.get_events()
    ev_sev = next(e for e in events if e.get("request_id") == "f-sev")
    assert ev_sev["data"]["total"] == 2
    assert {i["code"] for i in ev_sev["data"]["issues"]} == {"C_CRIT", "L_CRIT"}

    # 3. Page ID filter
    bridge.handle_command_line(
        json.dumps({"request_id": "f-page", "action": "list_issues", "audit_run_id": audit.id, "page_id": page2.id})
    )
    events = stream.get_events()
    ev_page = next(e for e in events if e.get("request_id") == "f-page")
    assert ev_page["data"]["total"] == 2
    assert {i["code"] for i in ev_page["data"]["issues"]} == {"L_CRIT", "H_INFO"}

    # 4. Combined filter (category=content, severity=critical)
    bridge.handle_command_line(
        json.dumps({
            "request_id": "f-comb",
            "action": "list_issues",
            "audit_run_id": audit.id,
            "category": "content",
            "severity": "critical",
        })
    )
    events = stream.get_events()
    ev_comb = next(e for e in events if e.get("request_id") == "f-comb")
    assert ev_comb["data"]["total"] == 1
    assert ev_comb["data"]["issues"][0]["code"] == "C_CRIT"

    # 5. Empty result filter
    bridge.handle_command_line(
        json.dumps({
            "request_id": "f-none",
            "action": "list_issues",
            "audit_run_id": audit.id,
            "category": "images",
        })
    )
    events = stream.get_events()
    ev_none = next(e for e in events if e.get("request_id") == "f-none")
    assert ev_none["data"]["total"] == 0
    assert ev_none["data"]["issues"] == []

    # 6. "all" and empty string filters behave as unfiltered (return all 4 issues)
    bridge.handle_command_line(
        json.dumps({
            "request_id": "f-all",
            "action": "list_issues",
            "audit_run_id": audit.id,
            "category": "all",
            "severity": "ALL",
        })
    )
    events = stream.get_events()
    ev_all = next(e for e in events if e.get("request_id") == "f-all")
    assert ev_all["data"]["total"] == 4
    assert len(ev_all["data"]["issues"]) == 4

    bridge.handle_command_line(
        json.dumps({
            "request_id": "f-empty-str",
            "action": "list_issues",
            "audit_run_id": audit.id,
            "category": "  ",
            "severity": "",
        })
    )
    events = stream.get_events()
    ev_empty = next(e for e in events if e.get("request_id") == "f-empty-str")
    assert ev_empty["data"]["total"] == 4
    assert len(ev_empty["data"]["issues"]) == 4


def test_list_issues_validation_and_errors(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "init-iss-err", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None
    proj = ProjectRepository(bridge.db).create_project(name="Err Issues", domain="erri.com")
    audit = AuditRunRepository(bridge.db).create_audit_run(
        project_id=proj.id,
        seed_url="https://erri.com",
        config=CrawlConfig(seed_url="https://erri.com"),
    )

    # Missing audit_run_id
    bridge.handle_command_line(json.dumps({"request_id": "iss-err-m1", "action": "list_issues"}))
    # Nonexistent audit_run_id
    bridge.handle_command_line(json.dumps({"request_id": "iss-err-m2", "action": "list_issues", "audit_run_id": "fake-run"}))
    # Invalid limit (< 1 or > 500)
    bridge.handle_command_line(json.dumps({"request_id": "iss-err-lim-0", "action": "list_issues", "audit_run_id": audit.id, "limit": 0}))
    bridge.handle_command_line(json.dumps({"request_id": "iss-err-lim-501", "action": "list_issues", "audit_run_id": audit.id, "limit": 501}))
    # Invalid offset
    bridge.handle_command_line(json.dumps({"request_id": "iss-err-off", "action": "list_issues", "audit_run_id": audit.id, "offset": -1}))
    # Invalid category
    bridge.handle_command_line(json.dumps({"request_id": "iss-err-cat", "action": "list_issues", "audit_run_id": audit.id, "category": "nonexistent_cat"}))
    # Invalid severity
    bridge.handle_command_line(json.dumps({"request_id": "iss-err-sev", "action": "list_issues", "audit_run_id": audit.id, "severity": "fatal"}))
    # Invalid page_id
    bridge.handle_command_line(json.dumps({"request_id": "iss-err-pid", "action": "list_issues", "audit_run_id": audit.id, "page_id": 0}))

    events = stream.get_events()
    ev_m1 = next(e for e in events if e.get("request_id") == "iss-err-m1")
    assert ev_m1["error_code"] == "MISSING_FIELD"
    ev_m2 = next(e for e in events if e.get("request_id") == "iss-err-m2")
    assert ev_m2["error_code"] == "AUDIT_NOT_FOUND"

    for req in ("iss-err-lim-0", "iss-err-lim-501", "iss-err-off", "iss-err-cat", "iss-err-sev", "iss-err-pid"):
        ev = next(e for e in events if e.get("request_id") == req)
        assert ev["error_code"] == "INVALID_PARAMETER"


def test_get_page_details_success(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "init-gpd", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None

    proj = ProjectRepository(bridge.db).create_project(name="Details Site", domain="det.com")
    audit = AuditRunRepository(bridge.db).create_audit_run(
        project_id=proj.id,
        seed_url="https://det.com",
        config=CrawlConfig(seed_url="https://det.com"),
    )
    page_repo = PageRepository(bridge.db)
    p_target = page_repo.insert_page(
        PageRecord(audit_run_id=audit.id, url="https://det.com/target", final_url="https://det.com/target", status_code=200)
    )
    p_source1 = page_repo.insert_page(
        PageRecord(audit_run_id=audit.id, url="https://det.com/source-1", final_url="https://det.com/source-1", status_code=200)
    )
    p_source2 = page_repo.insert_page(
        PageRecord(audit_run_id=audit.id, url="https://det.com/source-2", final_url="https://det.com/source-2", status_code=200)
    )

    # Insert SEO metadata for target page
    meta_repo = PageSeoMetadataRepository(bridge.db)
    meta_repo.insert_metadata(
        PageSeoMetadata(
            page_id=p_target.id,
            audit_run_id=audit.id,
            title="Target Page Title",
            meta_description="Target page description",
            h1_count=1,
            word_count=450,
        )
    )

    # Insert issues (2 on target page, 1 on source1 page)
    issue_repo = IssueRepository(bridge.db)
    issue_repo.create_issue(
        audit_run_id=audit.id, page_id=p_target.id, code="SLOW_RESPONSE", category="http", severity="warning", message="Slow page"
    )
    issue_repo.create_issue(
        audit_run_id=audit.id, page_id=p_target.id, code="MISSING_ALT", category="images", severity="info", message="Alt missing"
    )
    issue_repo.create_issue(
        audit_run_id=audit.id, page_id=p_source1.id, code="OTHER", category="content", severity="warning", message="Other page issue"
    )

    # Insert links:
    # Inlinks to target page (source1 -> target, source2 -> target)
    link_repo = LinkRepository(bridge.db)
    link_repo.insert_link(
        LinkRecord(audit_run_id=audit.id, source_page_id=p_source1.id, target_page_id=p_target.id, url=p_target.url, raw_href="/target")
    )
    link_repo.insert_link(
        LinkRecord(audit_run_id=audit.id, source_page_id=p_source2.id, target_page_id=p_target.id, url=p_target.url, raw_href="/target")
    )
    # Outlinks from target page (target -> source1, target -> external)
    link_repo.insert_link(
        LinkRecord(audit_run_id=audit.id, source_page_id=p_target.id, target_page_id=p_source1.id, url=p_source1.url, raw_href="/source-1", is_internal=True)
    )
    link_repo.insert_link(
        LinkRecord(audit_run_id=audit.id, source_page_id=p_target.id, url="https://external.org", raw_href="https://external.org", is_internal=False)
    )

    # Call get_page_details
    bridge.handle_command_line(
        json.dumps({
            "request_id": "gpd-success",
            "action": "get_page_details",
            "audit_run_id": audit.id,
            "page_id": p_target.id,
        })
    )
    events = stream.get_events()
    ev = next(e for e in events if e.get("request_id") == "gpd-success")
    assert ev["type"] == "ack"
    assert ev["action"] == "get_page_details"
    assert ev["status"] == "ok"
    assert ev["audit_run_id"] == audit.id

    data = ev["data"]
    assert data["audit_run_id"] == audit.id
    assert data["page_id"] == p_target.id
    assert data["page"]["id"] == p_target.id
    assert data["page"]["url"] == "https://det.com/target"

    # Verify metadata
    assert data["seo_metadata"] is not None
    assert data["seo_metadata"]["title"] == "Target Page Title"
    assert data["seo_metadata"]["meta_description"] == "Target page description"
    assert data["seo_metadata"]["word_count"] == 450

    # Verify issues (only 2 belonging to target page)
    assert len(data["issues"]) == 2
    issue_codes = {iss["code"] for iss in data["issues"]}
    assert issue_codes == {"SLOW_RESPONSE", "MISSING_ALT"}

    # Verify link counts
    assert data["inlinks_count"] == 2
    assert data["outlinks_count"] == 2
    assert data["links_count"]["inlinks"] == 2
    assert data["links_count"]["outlinks"] == 2


def test_get_page_details_sparse_page(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    """Test get_page_details on a page with no metadata, no issues, and no links."""
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "init-sparse", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None

    proj = ProjectRepository(bridge.db).create_project(name="Sparse Site", domain="sparse.com")
    audit = AuditRunRepository(bridge.db).create_audit_run(
        project_id=proj.id,
        seed_url="https://sparse.com",
        config=CrawlConfig(seed_url="https://sparse.com"),
    )
    page = PageRepository(bridge.db).insert_page(
        PageRecord(audit_run_id=audit.id, url="https://sparse.com/bare", final_url="https://sparse.com/bare", status_code=404)
    )

    bridge.handle_command_line(
        json.dumps({
            "request_id": "gpd-sparse",
            "action": "get_page_details",
            "audit_run_id": audit.id,
            "page_id": page.id,
        })
    )
    events = stream.get_events()
    ev = next(e for e in events if e.get("request_id") == "gpd-sparse")
    assert ev["status"] == "ok"
    data = ev["data"]
    assert data["page"]["id"] == page.id
    assert data["seo_metadata"] is None
    assert data["issues"] == []
    assert data["inlinks_count"] == 0
    assert data["outlinks_count"] == 0


def test_get_page_details_validation_and_cross_audit(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "init-cross", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None

    proj = ProjectRepository(bridge.db).create_project(name="Cross Site", domain="cross.com")
    audit1 = AuditRunRepository(bridge.db).create_audit_run(
        project_id=proj.id,
        seed_url="https://cross.com/1",
        config=CrawlConfig(seed_url="https://cross.com/1"),
    )
    audit2 = AuditRunRepository(bridge.db).create_audit_run(
        project_id=proj.id,
        seed_url="https://cross.com/2",
        config=CrawlConfig(seed_url="https://cross.com/2"),
    )
    page_repo = PageRepository(bridge.db)
    page1 = page_repo.insert_page(
        PageRecord(audit_run_id=audit1.id, url="https://cross.com/1", final_url="https://cross.com/1", status_code=200)
    )
    page2 = page_repo.insert_page(
        PageRecord(audit_run_id=audit2.id, url="https://cross.com/2", final_url="https://cross.com/2", status_code=200)
    )

    # 1. Missing page_id
    bridge.handle_command_line(
        json.dumps({"request_id": "gpd-m-pid", "action": "get_page_details", "audit_run_id": audit1.id})
    )
    # 2. Invalid page_id (0, negative, bool, non-numeric string)
    bridge.handle_command_line(
        json.dumps({"request_id": "gpd-zero", "action": "get_page_details", "audit_run_id": audit1.id, "page_id": 0})
    )
    bridge.handle_command_line(
        json.dumps({"request_id": "gpd-bool", "action": "get_page_details", "audit_run_id": audit1.id, "page_id": True})
    )
    bridge.handle_command_line(
        json.dumps({"request_id": "gpd-str-bad", "action": "get_page_details", "audit_run_id": audit1.id, "page_id": "invalid"})
    )
    # 3. Nonexistent page_id
    bridge.handle_command_line(
        json.dumps({"request_id": "gpd-notfound", "action": "get_page_details", "audit_run_id": audit1.id, "page_id": 999999})
    )
    # 4. Page belonging to DIFFERENT audit run (page2 belongs to audit2, queried against audit1)
    bridge.handle_command_line(
        json.dumps({"request_id": "gpd-cross", "action": "get_page_details", "audit_run_id": audit1.id, "page_id": page2.id})
    )
    # 5. String-formatted page_id ("123") works if valid
    bridge.handle_command_line(
        json.dumps({"request_id": "gpd-str-good", "action": "get_page_details", "audit_run_id": audit1.id, "page_id": str(page1.id)})
    )

    events = stream.get_events()
    ev_m = next(e for e in events if e.get("request_id") == "gpd-m-pid")
    assert ev_m["error_code"] == "MISSING_FIELD"

    for req in ("gpd-zero", "gpd-bool", "gpd-str-bad"):
        ev = next(e for e in events if e.get("request_id") == req)
        assert ev["error_code"] == "INVALID_PARAMETER"

    ev_nf = next(e for e in events if e.get("request_id") == "gpd-notfound")
    assert ev_nf["error_code"] == "PAGE_NOT_FOUND"

    ev_cross = next(e for e in events if e.get("request_id") == "gpd-cross")
    assert ev_cross["error_code"] == "PAGE_NOT_FOUND"
    assert "does not belong to audit run" in ev_cross["message"]

    ev_good = next(e for e in events if e.get("request_id") == "gpd-str-good")
    assert ev_good["status"] == "ok"
    assert ev_good["data"]["page_id"] == page1.id


# -----------------------------------------------------------------------------
# Links Read Query Actions (list_links)
# -----------------------------------------------------------------------------


def test_list_links_empty_audit(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "init-llk-empty", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None
    proj = ProjectRepository(bridge.db).create_project(name="Empty Links", domain="empty-links.com")
    audit = AuditRunRepository(bridge.db).create_audit_run(
        project_id=proj.id,
        seed_url="https://empty-links.com",
        config=CrawlConfig(seed_url="https://empty-links.com"),
    )

    bridge.handle_command_line(
        json.dumps({"request_id": "llk-empty", "action": "list_links", "audit_run_id": audit.id})
    )
    events = stream.get_events()
    ev = next(e for e in events if e.get("request_id") == "llk-empty")
    assert ev["type"] == "ack"
    assert ev["action"] == "list_links"
    assert ev["status"] == "ok"
    assert ev["audit_run_id"] == audit.id
    assert ev["data"]["audit_run_id"] == audit.id
    assert ev["data"]["items"] == []
    assert ev["data"]["links"] == []
    assert ev["data"]["total"] == 0
    assert ev["data"]["limit"] == 50
    assert ev["data"]["offset"] == 0


def test_list_links_pagination_and_destinations(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "init-llk-dest", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None
    proj = ProjectRepository(bridge.db).create_project(name="Dest Site", domain="dest.com")
    audit = AuditRunRepository(bridge.db).create_audit_run(
        project_id=proj.id,
        seed_url="https://dest.com",
        config=CrawlConfig(seed_url="https://dest.com"),
    )

    page_repo = PageRepository(bridge.db)
    link_repo = LinkRepository(bridge.db)

    # 1. Source page
    p_src = page_repo.insert_page(
        PageRecord(audit_run_id=audit.id, url="https://dest.com/home", final_url="https://dest.com/home", status_code=200)
    )
    # 2. Crawled destination page
    p_dest = page_repo.insert_page(
        PageRecord(audit_run_id=audit.id, url="https://dest.com/about", final_url="https://dest.com/about-us", status_code=200)
    )

    # Insert 4 links:
    # Link 1: Internal, pointing to crawled page
    l1 = link_repo.insert_link(
        LinkRecord(
            audit_run_id=audit.id,
            source_page_id=p_src.id,
            target_page_id=p_dest.id,
            url="https://dest.com/about",
            raw_href="/about",
            anchor_text="About Company",
            is_internal=True,
            is_nofollow=False,
        )
    )
    # Link 2: Internal, pointing to uncrawled page (target_page_id is None)
    l2 = link_repo.insert_link(
        LinkRecord(
            audit_run_id=audit.id,
            source_page_id=p_src.id,
            target_page_id=None,
            url="https://dest.com/uncrawled",
            raw_href="/uncrawled",
            anchor_text="Uncrawled Section",
            is_internal=True,
            is_nofollow=False,
        )
    )
    # Link 3: External link (is_internal=False, target_page_id=None)
    l3 = link_repo.insert_link(
        LinkRecord(
            audit_run_id=audit.id,
            source_page_id=p_src.id,
            target_page_id=None,
            url="https://external.org/partner",
            raw_href="https://external.org/partner",
            anchor_text="External Partner",
            rel="noopener noreferrer",
            is_internal=False,
            is_nofollow=False,
        )
    )
    # Link 4: Another link for pagination test
    l4 = link_repo.insert_link(
        LinkRecord(
            audit_run_id=audit.id,
            source_page_id=p_src.id,
            target_page_id=p_dest.id,
            url="https://dest.com/about#team",
            raw_href="/about#team",
            anchor_text="Our Team",
            is_internal=True,
            is_nofollow=False,
        )
    )

    # Page 1: limit 2, offset 0
    bridge.handle_command_line(
        json.dumps({"request_id": "llk-p1", "action": "list_links", "audit_run_id": audit.id, "limit": 2, "offset": 0})
    )
    # Page 2: limit 2, offset 2
    bridge.handle_command_line(
        json.dumps({"request_id": "llk-p2", "action": "list_links", "audit_run_id": audit.id, "limit": 2, "offset": 2})
    )

    events = stream.get_events()
    ev1 = next(e for e in events if e.get("request_id") == "llk-p1")
    assert ev1["status"] == "ok"
    assert ev1["data"]["total"] == 4
    assert ev1["data"]["limit"] == 2
    assert ev1["data"]["offset"] == 0
    assert len(ev1["data"]["items"]) == 2

    # Check Link 1 (crawled destination):
    item1 = ev1["data"]["items"][0]
    assert item1["id"] == l1.id
    assert item1["source_page_id"] == p_src.id
    assert item1["source_url"] == "https://dest.com/home"
    assert item1["target_page_id"] == p_dest.id
    assert item1["url"] == "https://dest.com/about"
    assert item1["target_url"] == "https://dest.com/about"
    assert item1["anchor_text"] == "About Company"
    assert item1["is_internal"] is True
    assert item1["target_status_code"] == 200
    assert item1["target_final_url"] == "https://dest.com/about-us"

    # Check Link 2 (uncrawled destination):
    item2 = ev1["data"]["items"][1]
    assert item2["id"] == l2.id
    assert item2["target_page_id"] is None
    assert item2["url"] == "https://dest.com/uncrawled"
    assert item2["target_status_code"] is None
    assert item2["target_final_url"] is None

    # Check Page 2:
    ev2 = next(e for e in events if e.get("request_id") == "llk-p2")
    assert ev2["status"] == "ok"
    assert ev2["data"]["total"] == 4
    assert ev2["data"]["limit"] == 2
    assert ev2["data"]["offset"] == 2
    assert len(ev2["data"]["items"]) == 2

    # Check Link 3 (external link):
    item3 = ev2["data"]["items"][0]
    assert item3["id"] == l3.id
    assert item3["is_internal"] is False
    assert item3["target_page_id"] is None
    assert item3["target_status_code"] is None
    assert item3["url"] == "https://external.org/partner"
    assert item3["rel"] == "noopener noreferrer"

    # Check Link 4:
    item4 = ev2["data"]["items"][1]
    assert item4["id"] == l4.id
    assert item4["anchor_text"] == "Our Team"


def test_list_links_filtering(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "init-llk-flt", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None
    proj = ProjectRepository(bridge.db).create_project(name="Filter Site", domain="filt.com")
    audit = AuditRunRepository(bridge.db).create_audit_run(
        project_id=proj.id,
        seed_url="https://filt.com",
        config=CrawlConfig(seed_url="https://filt.com"),
    )

    page_repo = PageRepository(bridge.db)
    link_repo = LinkRepository(bridge.db)

    p1 = page_repo.insert_page(
        PageRecord(audit_run_id=audit.id, url="https://filt.com/page1", final_url="https://filt.com/page1", status_code=200)
    )
    p2 = page_repo.insert_page(
        PageRecord(audit_run_id=audit.id, url="https://filt.com/page2", final_url="https://filt.com/page2", status_code=200)
    )
    p3 = page_repo.insert_page(
        PageRecord(audit_run_id=audit.id, url="https://filt.com/pricing", final_url="https://filt.com/pricing", status_code=200)
    )

    # L1: internal, follow from p1 to p2
    link_repo.insert_link(
        LinkRecord(
            audit_run_id=audit.id,
            source_page_id=p1.id,
            target_page_id=p2.id,
            url="https://filt.com/page2",
            raw_href="/page2",
            anchor_text="Read Page 2",
            is_internal=True,
            is_nofollow=False,
            is_sponsored=False,
            is_ugc=False,
        )
    )
    # L2: internal, nofollow from p1 to p3
    link_repo.insert_link(
        LinkRecord(
            audit_run_id=audit.id,
            source_page_id=p1.id,
            target_page_id=p3.id,
            url="https://filt.com/pricing",
            raw_href="/pricing",
            anchor_text="Check Pricing Plans",
            is_internal=True,
            is_nofollow=True,
            is_sponsored=False,
            is_ugc=False,
        )
    )
    # L3: external, sponsored from p2 to sponsor
    link_repo.insert_link(
        LinkRecord(
            audit_run_id=audit.id,
            source_page_id=p2.id,
            target_page_id=None,
            url="https://sponsor.com/offer",
            raw_href="https://sponsor.com/offer",
            anchor_text="Exclusive Sponsor Offer",
            is_internal=False,
            is_nofollow=True,
            is_sponsored=True,
            is_ugc=False,
        )
    )
    # L4: external, ugc from p2 to blog
    link_repo.insert_link(
        LinkRecord(
            audit_run_id=audit.id,
            source_page_id=p2.id,
            target_page_id=None,
            url="https://community.org/forum",
            raw_href="https://community.org/forum",
            anchor_text="User Forum Discussion",
            is_internal=False,
            is_nofollow=False,
            is_sponsored=False,
            is_ugc=True,
        )
    )

    # 1. is_internal=True
    bridge.handle_command_line(
        json.dumps({"request_id": "f-int", "action": "list_links", "audit_run_id": audit.id, "is_internal": True})
    )
    # 2. is_internal=False
    bridge.handle_command_line(
        json.dumps({"request_id": "f-ext", "action": "list_links", "audit_run_id": audit.id, "is_internal": False})
    )
    # 3. source_page_id=p1.id
    bridge.handle_command_line(
        json.dumps({"request_id": "f-src", "action": "list_links", "audit_run_id": audit.id, "source_page_id": p1.id})
    )
    # 4. target_page_id=p3.id
    bridge.handle_command_line(
        json.dumps({"request_id": "f-tgt", "action": "list_links", "audit_run_id": audit.id, "target_page_id": p3.id})
    )
    # 5. is_nofollow=True
    bridge.handle_command_line(
        json.dumps({"request_id": "f-nf", "action": "list_links", "audit_run_id": audit.id, "is_nofollow": True})
    )
    # 6. is_sponsored=True
    bridge.handle_command_line(
        json.dumps({"request_id": "f-spon", "action": "list_links", "audit_run_id": audit.id, "is_sponsored": True})
    )
    # 7. is_ugc=True
    bridge.handle_command_line(
        json.dumps({"request_id": "f-ugc", "action": "list_links", "audit_run_id": audit.id, "is_ugc": True})
    )
    # 8. search anchor text: "Pricing"
    bridge.handle_command_line(
        json.dumps({"request_id": "f-srch-anchor", "action": "list_links", "audit_run_id": audit.id, "search": "Pricing"})
    )
    # 9. search URL: "sponsor.com"
    bridge.handle_command_line(
        json.dumps({"request_id": "f-srch-url", "action": "list_links", "audit_run_id": audit.id, "search": "sponsor.com"})
    )

    events = stream.get_events()
    ev_int = next(e for e in events if e.get("request_id") == "f-int")
    assert ev_int["data"]["total"] == 2
    assert all(i["is_internal"] is True for i in ev_int["data"]["items"])

    ev_ext = next(e for e in events if e.get("request_id") == "f-ext")
    assert ev_ext["data"]["total"] == 2
    assert all(i["is_internal"] is False for i in ev_ext["data"]["items"])

    ev_src = next(e for e in events if e.get("request_id") == "f-src")
    assert ev_src["data"]["total"] == 2
    assert all(i["source_page_id"] == p1.id for i in ev_src["data"]["items"])

    ev_tgt = next(e for e in events if e.get("request_id") == "f-tgt")
    assert ev_tgt["data"]["total"] == 1
    assert ev_tgt["data"]["items"][0]["target_page_id"] == p3.id

    ev_nf = next(e for e in events if e.get("request_id") == "f-nf")
    assert ev_nf["data"]["total"] == 2
    assert all(i["is_nofollow"] is True for i in ev_nf["data"]["items"])

    ev_spon = next(e for e in events if e.get("request_id") == "f-spon")
    assert ev_spon["data"]["total"] == 1
    assert ev_spon["data"]["items"][0]["is_sponsored"] is True

    ev_ugc = next(e for e in events if e.get("request_id") == "f-ugc")
    assert ev_ugc["data"]["total"] == 1
    assert ev_ugc["data"]["items"][0]["is_ugc"] is True

    ev_sa = next(e for e in events if e.get("request_id") == "f-srch-anchor")
    assert ev_sa["data"]["total"] == 1
    assert "Pricing" in ev_sa["data"]["items"][0]["anchor_text"]

    ev_su = next(e for e in events if e.get("request_id") == "f-srch-url")
    assert ev_su["data"]["total"] == 1
    assert "sponsor.com" in ev_su["data"]["items"][0]["url"]


def test_list_links_audit_isolation(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "init-llk-iso", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None
    proj = ProjectRepository(bridge.db).create_project(name="Iso Site", domain="iso.com")
    audit1 = AuditRunRepository(bridge.db).create_audit_run(
        project_id=proj.id,
        seed_url="https://iso.com/1",
        config=CrawlConfig(seed_url="https://iso.com/1"),
    )
    audit2 = AuditRunRepository(bridge.db).create_audit_run(
        project_id=proj.id,
        seed_url="https://iso.com/2",
        config=CrawlConfig(seed_url="https://iso.com/2"),
    )

    page_repo = PageRepository(bridge.db)
    link_repo = LinkRepository(bridge.db)

    p1 = page_repo.insert_page(
        PageRecord(audit_run_id=audit1.id, url="https://iso.com/1", final_url="https://iso.com/1", status_code=200)
    )
    p2 = page_repo.insert_page(
        PageRecord(audit_run_id=audit2.id, url="https://iso.com/2", final_url="https://iso.com/2", status_code=200)
    )

    link_repo.insert_link(
        LinkRecord(
            audit_run_id=audit1.id,
            source_page_id=p1.id,
            url="https://iso.com/1/child",
            raw_href="/1/child",
            anchor_text="Audit 1 Link",
        )
    )
    link_repo.insert_link(
        LinkRecord(
            audit_run_id=audit2.id,
            source_page_id=p2.id,
            url="https://iso.com/2/child",
            raw_href="/2/child",
            anchor_text="Audit 2 Link",
        )
    )

    bridge.handle_command_line(
        json.dumps({"request_id": "iso-1", "action": "list_links", "audit_run_id": audit1.id})
    )
    bridge.handle_command_line(
        json.dumps({"request_id": "iso-2", "action": "list_links", "audit_run_id": audit2.id})
    )

    events = stream.get_events()
    ev1 = next(e for e in events if e.get("request_id") == "iso-1")
    assert ev1["data"]["total"] == 1
    assert ev1["data"]["items"][0]["anchor_text"] == "Audit 1 Link"

    ev2 = next(e for e in events if e.get("request_id") == "iso-2")
    assert ev2["data"]["total"] == 1
    assert ev2["data"]["items"][0]["anchor_text"] == "Audit 2 Link"


def test_list_links_validation_and_errors(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "init-llk-err", "action": "init", "db_path": test_db_path})
    )
    assert bridge.db is not None
    proj = ProjectRepository(bridge.db).create_project(name="Err Links", domain="errl.com")
    audit = AuditRunRepository(bridge.db).create_audit_run(
        project_id=proj.id,
        seed_url="https://errl.com",
        config=CrawlConfig(seed_url="https://errl.com"),
    )

    # 1. Missing audit_run_id
    bridge.handle_command_line(json.dumps({"request_id": "llk-m1", "action": "list_links"}))
    # 2. Blank audit_run_id
    bridge.handle_command_line(json.dumps({"request_id": "llk-m2", "action": "list_links", "audit_run_id": "   "}))
    # 3. Nonexistent audit_run_id
    bridge.handle_command_line(json.dumps({"request_id": "llk-m3", "action": "list_links", "audit_run_id": "nonexistent-audit"}))

    # 4. Invalid limit (< 1, > 200, bool)
    bridge.handle_command_line(json.dumps({"request_id": "llk-lim-0", "action": "list_links", "audit_run_id": audit.id, "limit": 0}))
    bridge.handle_command_line(json.dumps({"request_id": "llk-lim-201", "action": "list_links", "audit_run_id": audit.id, "limit": 201}))
    bridge.handle_command_line(json.dumps({"request_id": "llk-lim-bool", "action": "list_links", "audit_run_id": audit.id, "limit": True}))

    # 5. Invalid offset (< 0, bool)
    bridge.handle_command_line(json.dumps({"request_id": "llk-off-neg", "action": "list_links", "audit_run_id": audit.id, "offset": -1}))
    bridge.handle_command_line(json.dumps({"request_id": "llk-off-bool", "action": "list_links", "audit_run_id": audit.id, "offset": True}))

    # 6. Invalid source_page_id (0, negative, bool)
    bridge.handle_command_line(json.dumps({"request_id": "llk-src-0", "action": "list_links", "audit_run_id": audit.id, "source_page_id": 0}))
    bridge.handle_command_line(json.dumps({"request_id": "llk-src-neg", "action": "list_links", "audit_run_id": audit.id, "source_page_id": -5}))
    bridge.handle_command_line(json.dumps({"request_id": "llk-src-bool", "action": "list_links", "audit_run_id": audit.id, "source_page_id": True}))

    # 7. Invalid target_page_id (0, negative, bool)
    bridge.handle_command_line(json.dumps({"request_id": "llk-tgt-0", "action": "list_links", "audit_run_id": audit.id, "target_page_id": 0}))
    bridge.handle_command_line(json.dumps({"request_id": "llk-tgt-neg", "action": "list_links", "audit_run_id": audit.id, "target_page_id": -10}))
    bridge.handle_command_line(json.dumps({"request_id": "llk-tgt-bool", "action": "list_links", "audit_run_id": audit.id, "target_page_id": True}))

    # 8. Invalid boolean filters (is_internal, is_nofollow, is_sponsored, is_ugc)
    bridge.handle_command_line(json.dumps({"request_id": "llk-int-str", "action": "list_links", "audit_run_id": audit.id, "is_internal": "yes"}))
    bridge.handle_command_line(json.dumps({"request_id": "llk-nf-num", "action": "list_links", "audit_run_id": audit.id, "is_nofollow": 1}))
    bridge.handle_command_line(json.dumps({"request_id": "llk-spon-str", "action": "list_links", "audit_run_id": audit.id, "is_sponsored": "false"}))
    bridge.handle_command_line(json.dumps({"request_id": "llk-ugc-num", "action": "list_links", "audit_run_id": audit.id, "is_ugc": 0}))

    # 9. Invalid search (non-string)
    bridge.handle_command_line(json.dumps({"request_id": "llk-srch-num", "action": "list_links", "audit_run_id": audit.id, "search": 12345}))

    # 10. Maximum limit enforcement (limit=200 succeeds)
    bridge.handle_command_line(json.dumps({"request_id": "llk-lim-max", "action": "list_links", "audit_run_id": audit.id, "limit": 200}))

    events = stream.get_events()
    ev_m1 = next(e for e in events if e.get("request_id") == "llk-m1")
    assert ev_m1["error_code"] == "MISSING_FIELD"
    ev_m2 = next(e for e in events if e.get("request_id") == "llk-m2")
    assert ev_m2["error_code"] == "MISSING_FIELD"
    ev_m3 = next(e for e in events if e.get("request_id") == "llk-m3")
    assert ev_m3["error_code"] == "AUDIT_NOT_FOUND"

    invalid_param_reqs = (
        "llk-lim-0",
        "llk-lim-201",
        "llk-lim-bool",
        "llk-off-neg",
        "llk-off-bool",
        "llk-src-0",
        "llk-src-neg",
        "llk-src-bool",
        "llk-tgt-0",
        "llk-tgt-neg",
        "llk-tgt-bool",
        "llk-int-str",
        "llk-nf-num",
        "llk-spon-str",
        "llk-ugc-num",
        "llk-srch-num",
    )
    for req in invalid_param_reqs:
        ev = next(e for e in events if e.get("request_id") == req)
        assert ev["error_code"] == "INVALID_PARAMETER"

    ev_max = next(e for e in events if e.get("request_id") == "llk-lim-max")
    assert ev_max["status"] == "ok"
    assert ev_max["data"]["limit"] == 200


def test_stage_a_desktop_bridge_handles_streaming_crawl_result(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    """Verifies desktop bridge correctly processes streaming CrawlResult with pages=[] and stats.pages_crawled > 0."""
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path}))

    db = DatabaseManager(test_db_path)
    proj = ProjectRepository(db).create_project("Streaming Proj", "stream.com")

    fake_stats = CrawlStats(
        pages_crawled=2,
        pages_success=2,
        pages_failed=0,
        urls_discovered=5,
    )
    fake_result = CrawlResult(
        config=CrawlConfig(seed_url="https://stream.com"),
        status=CrawlStatus.COMPLETED,
        pages=[],  # Stage A streaming mode: pages list is empty
        discovered_urls={"https://stream.com", "https://stream.com/p1"},
        errors=[],
        stats=fake_stats,
    )

    with patch("engine.desktop_bridge.run_audit", return_value=("stream-aid-1", fake_result)):
        with patch("engine.desktop_bridge.AnalysisEngine.run_analysis") as mock_analyze:
            bridge.handle_command_line(
                json.dumps({
                    "request_id": "req-stream-audit",
                    "action": "start_audit",
                    "project_id": proj.id,
                    "seed_url": "https://stream.com",
                })
            )

            fin_ev = stream.wait_for_event_type("finished", timeout=3.0)
            assert fin_ev is not None
            assert fin_ev["request_id"] == "req-stream-audit"
            assert fin_ev["pages_crawled"] == 2
            assert fin_ev["status"] == "completed"
            assert mock_analyze.called, "AnalysisEngine.run_analysis should be invoked when pages_crawled > 0"


def test_stage_a_desktop_bridge_zero_page_crawl_skips_analysis(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    """Verifies that zero-page crawls (e.g. max_pages=0 or immediate cancel) cleanly skip analysis."""
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(json.dumps({"request_id": "req-init-z", "action": "init", "db_path": test_db_path}))

    db = DatabaseManager(test_db_path)
    proj = ProjectRepository(db).create_project("Zero Proj", "zero.com")

    fake_stats = CrawlStats(pages_crawled=0, urls_discovered=1)
    fake_result = CrawlResult(
        config=CrawlConfig(seed_url="https://zero.com", max_pages=0),
        status=CrawlStatus.MAX_PAGES_REACHED,
        pages=[],
        discovered_urls={"https://zero.com"},
        errors=[],
        stats=fake_stats,
    )

    with patch("engine.desktop_bridge.run_audit", return_value=("zero-aid-1", fake_result)):
        with patch("engine.desktop_bridge.AnalysisEngine.run_analysis") as mock_analyze:
            bridge.handle_command_line(
                json.dumps({
                    "request_id": "req-zero-audit",
                    "action": "start_audit",
                    "project_id": proj.id,
                    "seed_url": "https://zero.com",
                })
            )

            fin_ev = stream.wait_for_event_type("finished", timeout=3.0)
            assert fin_ev is not None
            assert fin_ev["pages_crawled"] == 0
            assert fin_ev["health_score"] is None
            assert not mock_analyze.called, "AnalysisEngine.run_analysis should NOT be invoked when pages_crawled == 0"


def test_stage_b_desktop_bridge_audit_history_and_details_discovered_counts(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    """Verifies that list_audit_runs and get_audit_details return accurate discovered_urls counts without loading URL arrays."""
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(json.dumps({"request_id": "req-init-b", "action": "init", "db_path": test_db_path}))

    db = DatabaseManager(test_db_path)
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)

    proj = p_repo.create_project("Stage B Proj", "stageb.com")
    run = a_repo.create_audit_run(proj.id, "https://stageb.com", CrawlConfig("https://stageb.com"))

    urls = [f"https://stageb.com/page-{i}" for i in range(1200)]
    stats = CrawlStats(pages_crawled=50, urls_discovered=1200)

    a_repo.update_completion(
        audit_run_id=run.id,
        status=AuditStatus.COMPLETED,
        stats=stats,
        discovered_urls=urls,
    )

    # 1. Test list_audit_runs returns exact discovered_count
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-list-b",
            "action": "list_audit_runs",
            "project_id": proj.id,
        })
    )
    events = stream.get_events()
    list_ack = next(e for e in events if e.get("request_id") == "req-list-b")
    assert list_ack["status"] == "ok"
    audit_summary = list_ack["data"]["audit_runs"][0]
    assert audit_summary["id"] == run.id
    assert audit_summary["discovered_count"] == 1200
    assert audit_summary["pages_crawled"] == 50
    # Ensure discovered_urls array is NOT present in the summary
    assert "discovered_urls" not in audit_summary

    # 2. Test get_audit_details returns exact discovered_urls_count and explicit completeness
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-details-b",
            "action": "get_audit_details",
            "audit_run_id": run.id,
        })
    )
    events = stream.get_events()
    details_ack = next(e for e in events if e.get("request_id") == "req-details-b")
    assert details_ack["status"] == "ok"
    run_details = details_ack["data"]["audit_run"]
    assert run_details["id"] == run.id
    assert run_details["discovered_urls_count"] == 1200
    # Confirms that large audit (>1,000) is explicitly marked as not complete (sampled)
    assert run_details["discovered_urls_complete"] is False
    # Ensure raw discovered_urls array is NOT present in the audit_run dict
    assert "discovered_urls" not in run_details

    # 3. Test a small audit (<= 1,000 URLs) has discovered_urls_complete = True
    small_run = a_repo.create_audit_run(proj.id, "https://stageb.com/small", CrawlConfig("https://stageb.com/small"))
    small_urls = [f"https://stageb.com/small/{i}" for i in range(25)]
    a_repo.update_completion(
        audit_run_id=small_run.id,
        status=AuditStatus.COMPLETED,
        stats=CrawlStats(pages_crawled=5, urls_discovered=25),
        discovered_urls=small_urls,
    )

    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-details-small",
            "action": "get_audit_details",
            "audit_run_id": small_run.id,
        })
    )
    events = stream.get_events()
    small_ack = next(e for e in events if e.get("request_id") == "req-details-small")
    assert small_ack["status"] == "ok"
    small_details = small_ack["data"]["audit_run"]
    assert small_details["discovered_urls_count"] == 25
    assert small_details["discovered_urls_complete"] is True
    assert "discovered_urls" not in small_details

    # 4. Verify to_dict() and Desktop Bridge expose identical semantics across records
    large_fetched = a_repo.get_audit_run_by_id(run.id, include_discovered_urls=False)
    assert large_fetched is not None
    assert run_details["discovered_urls_complete"] == large_fetched.to_dict()["discovered_urls_complete"] == False
    assert run_details["discovered_urls_count"] == large_fetched.to_dict()["discovered_urls_count"] == 1200

    small_fetched = a_repo.get_audit_run_by_id(small_run.id, include_discovered_urls=False)
    assert small_fetched is not None
    assert small_details["discovered_urls_complete"] == small_fetched.to_dict()["discovered_urls_complete"] == True
    assert small_details["discovered_urls_count"] == small_fetched.to_dict()["discovered_urls_count"] == 25

    # 5. Legacy record with stats count 100 and complete array 250 exposed identically
    legacy_aid = str(uuid.uuid4())
    legacy_urls = [f"https://stageb.com/leg/{i}" for i in range(250)]
    now = datetime.now(timezone.utc).isoformat()
    with db.get_connection() as conn:
        conn.execute(
            """
            INSERT INTO audit_runs (
                id, project_id, seed_url, status, started_at, completed_at,
                config_json, stats_json, errors_json, discovered_urls_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                legacy_aid,
                proj.id,
                "https://stageb.com/leg",
                "completed",
                now,
                now,
                json.dumps({"seed_url": "https://stageb.com/leg"}),
                json.dumps({"pages_crawled": 50, "urls_discovered": 100}),
                "[]",
                json.dumps(legacy_urls),
            ),
        )

    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-details-legacy",
            "action": "get_audit_details",
            "audit_run_id": legacy_aid,
        })
    )
    events = stream.get_events()
    legacy_ack = next(e for e in events if e.get("request_id") == "req-details-legacy")
    assert legacy_ack["status"] == "ok"
    legacy_details = legacy_ack["data"]["audit_run"]
    legacy_fetched = a_repo.get_audit_run_by_id(legacy_aid, include_discovered_urls=False)
    assert legacy_fetched is not None
    # Both bridge and model report 250 URLs and complete=True
    assert legacy_details["discovered_urls_count"] == legacy_fetched.to_dict()["discovered_urls_count"] == 250
    assert legacy_details["discovered_urls_complete"] == legacy_fetched.to_dict()["discovered_urls_complete"] == True


def test_delete_project_action(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )

    assert bridge.db is not None
    p_repo = ProjectRepository(bridge.db)
    proj = p_repo.create_project(name="To Delete", domain="todelete.com")

    # 1. Successful deletion
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-del-1",
            "action": "delete_project",
            "project_id": proj.id,
        })
    )
    events = stream.get_events()
    del_ack = next(e for e in events if e.get("request_id") == "req-del-1")
    assert del_ack["type"] == "ack"
    assert del_ack["action"] == "delete_project"
    assert del_ack["status"] == "ok"
    assert del_ack["data"]["deleted"] is True
    assert del_ack["data"]["project_id"] == proj.id
    assert p_repo.get_project_by_id(proj.id) is None

    # 2. Deleting already-deleted returns PROJECT_NOT_FOUND error
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-del-2",
            "action": "delete_project",
            "project_id": proj.id,
        })
    )
    events = stream.get_events()
    not_found_err = next(e for e in events if e.get("request_id") == "req-del-2")
    assert not_found_err["type"] == "error"
    assert not_found_err["error_code"] == "PROJECT_NOT_FOUND"

    # 3. Missing project_id returns MISSING_FIELD error
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-del-3",
            "action": "delete_project",
            "project_id": "   ",
        })
    )
    events = stream.get_events()
    missing_err = next(e for e in events if e.get("request_id") == "req-del-3")
    assert missing_err["type"] == "error"
    assert missing_err["error_code"] == "MISSING_FIELD"


def test_delete_audit_run_action(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )

    assert bridge.db is not None
    p_repo = ProjectRepository(bridge.db)
    a_repo = AuditRunRepository(bridge.db)
    proj = p_repo.create_project(name="Run Parent", domain="runparent.com")
    run1 = a_repo.create_audit_run(proj.id, "https://runparent.com/1", CrawlConfig(seed_url="https://runparent.com/1"))
    run2 = a_repo.create_audit_run(proj.id, "https://runparent.com/2", CrawlConfig(seed_url="https://runparent.com/2"))

    # 1. Successful deletion of run1
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-del-run-1",
            "action": "delete_audit_run",
            "audit_run_id": run1.id,
        })
    )
    events = stream.get_events()
    del_ack = next(e for e in events if e.get("request_id") == "req-del-run-1")
    assert del_ack["type"] == "ack"
    assert del_ack["action"] == "delete_audit_run"
    assert del_ack["status"] == "ok"
    assert del_ack["data"]["deleted"] is True
    assert del_ack["data"]["audit_run_id"] == run1.id

    assert a_repo.get_audit_run_by_id(run1.id) is None
    assert a_repo.get_audit_run_by_id(run2.id) is not None
    assert p_repo.get_project_by_id(proj.id) is not None

    # 2. Deleting already-deleted returns AUDIT_NOT_FOUND error
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-del-run-2",
            "action": "delete_audit_run",
            "audit_run_id": run1.id,
        })
    )
    events = stream.get_events()
    not_found_err = next(e for e in events if e.get("request_id") == "req-del-run-2")
    assert not_found_err["type"] == "error"
    assert not_found_err["error_code"] == "AUDIT_NOT_FOUND"

    # 3. Missing audit_run_id returns MISSING_FIELD error
    bridge.handle_command_line(
        json.dumps({
            "request_id": "req-del-run-3",
            "action": "delete_audit_run",
            "audit_run_id": "",
        })
    )
    events = stream.get_events()
    missing_err = next(e for e in events if e.get("request_id") == "req-del-run-3")
    assert missing_err["type"] == "error"
    assert missing_err["error_code"] == "MISSING_FIELD"


def test_pause_and_resume_audit(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )

    # 1. Pause and resume without active audit return NO_ACTIVE_AUDIT
    bridge.handle_command_line(json.dumps({"request_id": "req-p1", "action": "pause_audit"}))
    events = stream.get_events()
    err = next(e for e in events if e.get("request_id") == "req-p1")
    assert err["type"] == "error"
    assert err["error_code"] == "NO_ACTIVE_AUDIT"

    bridge.handle_command_line(json.dumps({"request_id": "req-r1", "action": "resume_audit"}))
    events = stream.get_events()
    err2 = next(e for e in events if e.get("request_id") == "req-r1")
    assert err2["type"] == "error"
    assert err2["error_code"] == "NO_ACTIVE_AUDIT"


def test_ipc_start_audit_immediate_ack_and_state(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )

    from unittest.mock import patch
    from engine.crawler.crawler import CrawlConfig, CrawlResult, CrawlStatus, CrawlStats

    cfg = CrawlConfig(seed_url="https://example.com")
    mock_result = CrawlResult(
        config=cfg,
        status=CrawlStatus.COMPLETED,
        stats=CrawlStats(pages_crawled=1),
        pages=[],
        discovered_urls={"https://example.com"},
        errors=[],
    )

    with patch("engine.desktop_bridge.run_audit", return_value=("audit-mock-1", mock_result)):
        with patch("engine.desktop_bridge.AnalysisEngine"):
            bridge.handle_command_line(
                json.dumps({
                    "request_id": "req-start-imm",
                    "action": "start_audit",
                    "seed_url": "https://example.com",
                })
            )

        events = stream.get_events()
        # Verify immediate ACK was emitted with status 'starting'
        start_ack = next(e for e in events if e.get("request_id") == "req-start-imm" and e.get("type") == "ack")
        assert start_ack["action"] == "start_audit"
        assert start_ack["status"] == "starting"

        # Wait for worker thread to exit
        if bridge._active_worker:
            bridge._active_worker.join(timeout=2.0)


def test_ipc_start_audit_reclaims_dead_worker(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    import threading
    bridge, stream = bridge_and_stream
    bridge.handle_command_line(
        json.dumps({"request_id": "req-init", "action": "init", "db_path": test_db_path})
    )

    # Simulate a dead worker thread that already finished
    dead_worker = threading.Thread(target=lambda: None)
    dead_worker.start()
    dead_worker.join()

    with bridge._state_lock:
        bridge._active_worker = dead_worker
        bridge._active_audit_id = "old-dead-audit"

    from unittest.mock import patch
    from engine.crawler.crawler import CrawlConfig, CrawlResult, CrawlStatus, CrawlStats
    cfg = CrawlConfig(seed_url="https://new-example.com")
    mock_result = CrawlResult(
        config=cfg,
        status=CrawlStatus.COMPLETED,
        stats=CrawlStats(pages_crawled=1),
        pages=[],
        discovered_urls={"https://new-example.com"},
        errors=[],
    )

    with patch("engine.desktop_bridge.run_audit", return_value=("audit-new-1", mock_result)):
        with patch("engine.desktop_bridge.AnalysisEngine"):
            bridge.handle_command_line(
                json.dumps({
                    "request_id": "req-start-reclaim",
                    "action": "start_audit",
                    "seed_url": "https://new-example.com",
                })
            )

        events = stream.get_events()
        reclaim_ack = next(e for e in events if e.get("request_id") == "req-start-reclaim" and e.get("type") == "ack")
        assert reclaim_ack["action"] == "start_audit"
        assert reclaim_ack["status"] == "starting"

        if bridge._active_worker:
            bridge._active_worker.join(timeout=2.0)


def test_ipc_stdout_purity(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
) -> None:
    bridge, stream = bridge_and_stream

    # Send multiple diverse commands
    bridge.handle_command_line(
        json.dumps({"request_id": "req-purity-1", "action": "init", "db_path": test_db_path})
    )
    bridge.handle_command_line(
        json.dumps({"request_id": "req-purity-2", "action": "get_system_status"})
    )
    bridge.handle_command_line(
        json.dumps({"request_id": "req-purity-3", "action": "list_projects"})
    )
    bridge.handle_command_line(
        json.dumps({"request_id": "req-purity-4", "action": "list_audit_runs"})
    )

    with stream._lock:
        raw_output = "".join(stream._lines)
    lines = [line.strip() for line in raw_output.splitlines() if line.strip()]
    assert len(lines) >= 4

    # Every single line must strictly be valid JSON
    for line in lines:
        parsed = json.loads(line)
        assert isinstance(parsed, dict)
        assert "type" in parsed


def test_ipc_structured_logging(
    bridge_and_stream: tuple[DesktopBridge, MockStream],
    test_db_path: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    bridge, stream = bridge_and_stream
    import logging
    caplog.set_level(logging.INFO, logger="desktop_bridge")

    bridge.handle_command_line(
        json.dumps({"request_id": "req-log-1", "action": "init", "db_path": test_db_path})
    )
    bridge.handle_command_line(
        json.dumps({"request_id": "req-log-2", "action": "get_system_status"})
    )
    bridge.handle_command_line(
        json.dumps({"request_id": "req-log-3", "action": "unknown_test_action"})
    )

    # Check for [IPC] structured log tags
    log_records = caplog.text
    assert "[IPC] [PY_RECV] action=init request_id=req-log-1" in log_records
    assert "[IPC] [PY_RECV] action=get_system_status request_id=req-log-2" in log_records
    assert "[IPC] [PY_ACK] action=get_system_status request_id=req-log-2 status=ok" in log_records
    assert "[IPC] [PY_RECV] action=unknown_test_action request_id=req-log-3" in log_records
    assert "[IPC] [PY_ERR] request_id=req-log-3 error_code=UNKNOWN_ACTION" in log_records





