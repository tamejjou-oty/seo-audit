"""Desktop Application Bridge for SEO TOP AUDIT.

Provides a robust, process-isolated NDJSON (newline-delimited JSON) protocol over
standard I/O (stdin/stdout) supervised by the Tauri Rust host.

Architecture:
- The command loop reads one JSON command per stdin line and never blocks on long operations.
- Long-running audit, analysis, and report tasks run in background worker threads.
- Cancellation requests immediately signal the active worker via a thread-safe CancellationToken.
- All JSON events to stdout are emitted atomically under a mutex lock and flushed immediately.
- Diagnostics, tracebacks, and logs are directed strictly to stderr.
- Graceful EOF and shutdown support ensures clean resource release and process termination.
"""

from __future__ import annotations

import json
import logging
import sys
import threading
import time
from dataclasses import asdict
from typing import Any, TextIO
from urllib.parse import urlparse

from engine.analyzer.engine import AnalysisEngine
from engine.analyzer.models import IssueCategory, IssueSeverity
from engine.audit.coordinator import run_audit
from engine.common.url_utils import sanitize_seed_url
from engine.comparison import ComparisonError, compare_audit_runs, export_comparison
from engine.crawler.crawler import CancellationToken, CrawlConfig, CrawlStats
from engine.export import export_dataset
from engine.reports.data_loader import (
    ReportDataLoader,
    compute_template_adjusted_score,
)
from engine.reports.models import ReportType
from engine.reports.service import generate_client_report, generate_developer_report
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.models import IssueRecord
from engine.storage.repositories import (
    AuditRunRepository,
    IssueRepository,
    LinkRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
    SiteArtifactRepository,
)

PROTOCOL_VERSION = "1.0"

# Configure bridge diagnostics strictly to stderr
logger = logging.getLogger("desktop_bridge")
if not logger.handlers:
    _stderr_handler = logging.StreamHandler(sys.stderr)
    _stderr_handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] [desktop_bridge] %(message)s")
    )
    logger.addHandler(_stderr_handler)
    logger.setLevel(logging.INFO)


class DesktopBridge:
    """Manages the bidirectional NDJSON IPC interface between Tauri and the SEO engine."""

    def __init__(
        self,
        *,
        stdout: TextIO | None = None,
        stderr: TextIO | None = None,
        progress_throttle_seconds: float = 0.1,
    ) -> None:
        self.stdout = stdout if stdout is not None else sys.stdout
        self.stderr = stderr if stderr is not None else sys.stderr
        self.progress_throttle_seconds = progress_throttle_seconds

        self._stdout_lock = threading.Lock()
        self._state_lock = threading.Lock()

        # Database state
        self.db: DatabaseManager | None = None
        self.db_path: str | None = None

        # Active audit tracking
        self._active_audit_id: str | None = None
        self._active_token: CancellationToken | None = None
        self._active_worker: threading.Thread | None = None
        self._active_request_id: str | None = None

        # Lifecycle state
        self._is_shutting_down = False
        self._stop_requested = False

    # -------------------------------------------------------------------------
    # Thread-Safe Stdout Emission
    # -------------------------------------------------------------------------

    def emit_event(self, event: dict[str, Any]) -> None:
        """Serialize and atomically write a JSON event to stdout followed by newline and flush."""
        payload = json.dumps(event, ensure_ascii=False) + "\n"
        with self._stdout_lock:
            try:
                self.stdout.write(payload)
                self.stdout.flush()
            except Exception as exc:
                logger.error("Failed to write to stdout: %s", exc)

    def emit_ack(
        self,
        request_id: str,
        action: str,
        status: str,
        *,
        audit_run_id: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        """Emit a standard acknowledgement event."""
        logger.info("[IPC] [PY_ACK] action=%s request_id=%s status=%s", action, request_id, status)
        event: dict[str, Any] = {
            "type": "ack",
            "request_id": request_id,
            "action": action,
            "status": status,
        }
        if audit_run_id is not None:
            event["audit_run_id"] = audit_run_id
        if data is not None:
            event["data"] = data
        self.emit_event(event)

    def emit_error(
        self,
        request_id: str | None,
        error_code: str,
        message: str,
        *,
        audit_run_id: str | None = None,
    ) -> None:
        """Emit a structured machine-readable error event."""
        logger.warning(
            "[IPC] [PY_ERR] request_id=%s error_code=%s message=%s",
            request_id,
            error_code,
            message,
        )
        event: dict[str, Any] = {
            "type": "error",
            "request_id": request_id,
            "error_code": error_code,
            "message": message,
        }
        if audit_run_id is not None:
            event["audit_run_id"] = audit_run_id
        self.emit_event(event)

    # -------------------------------------------------------------------------
    # Command Dispatcher
    # -------------------------------------------------------------------------

    def handle_command_line(self, line: str) -> None:
        """Parse and process a single command line string."""
        clean_line = line.strip()
        if not clean_line:
            return

        try:
            cmd = json.loads(clean_line)
        except Exception as exc:
            self.emit_error(None, "INVALID_JSON", f"Malformed JSON: {exc}")
            return

        if not isinstance(cmd, dict):
            self.emit_error(None, "INVALID_COMMAND", "Command must be a JSON object.")
            return

        request_id = cmd.get("request_id")
        action = cmd.get("action")

        if not action or not isinstance(action, str):
            self.emit_error(request_id, "MISSING_ACTION", "Missing or non-string 'action'.")
            return

        if not request_id or not isinstance(request_id, str):
            self.emit_error(None, "MISSING_REQUEST_ID", "Missing or non-string 'request_id'.")
            return

        logger.info("[IPC] [PY_RECV] action=%s request_id=%s", action, request_id)

        handler = getattr(self, f"_handle_{action}", None)
        if handler is None or not callable(handler):
            self.emit_error(request_id, "UNKNOWN_ACTION", f"Unsupported action: '{action}'.")
            return

        try:
            handler(request_id, cmd)
        except Exception as exc:
            logger.exception("Unexpected error dispatching action '%s': %s", action, exc)
            self.emit_error(request_id, "INTERNAL_ERROR", f"Handler failed: {exc}")

    # -------------------------------------------------------------------------
    # Action Handlers
    # -------------------------------------------------------------------------

    def _handle_init(self, request_id: str, cmd: dict[str, Any]) -> None:
        """Initialize SQLite database, apply pending migrations, and recover orphaned audits."""
        db_path = cmd.get("db_path")
        if not db_path or not isinstance(db_path, str):
            self.emit_error(request_id, "MISSING_FIELD", "Missing or invalid 'db_path'.")
            return

        with self._state_lock:
            # Prevent re-initialization while an audit worker is active
            worker_alive = self._active_worker is not None and self._active_worker.is_alive()
            token_active = self._active_token is not None and not self._active_token.is_cancelled
            if worker_alive or token_active:
                self.emit_error(
                    request_id,
                    "ALREADY_RUNNING",
                    "Cannot re-initialize database while an audit is actively running.",
                    audit_run_id=self._active_audit_id,
                )
                return

            try:
                # Prepare and migrate new database before replacing existing
                new_db = DatabaseManager(db_path)
                runner = MigrationRunner(new_db)
                runner.migrate()

                audit_repo = AuditRunRepository(new_db)
                recovered_count = audit_repo.mark_orphaned_as_interrupted()

                # Atomically swap database references
                old_db = self.db
                self.db = new_db
                self.db_path = db_path

                if old_db is not None:
                    try:
                        old_db.close()
                    except Exception as close_exc:
                        logger.warning("Error closing previous database: %s", close_exc)

                self.emit_event({
                    "type": "ready",
                    "request_id": request_id,
                    "db_path": db_path,
                    "recovered_audits": recovered_count,
                    "protocol_version": PROTOCOL_VERSION,
                })
                logger.info(
                    "Engine initialized with '%s' (recovered %d audits)",
                    db_path,
                    recovered_count,
                )
            except Exception as exc:
                logger.exception("Failed to initialize database '%s': %s", db_path, exc)
                self.emit_error(
                    request_id,
                    "INIT_FAILED",
                    f"Database initialization failed: {exc}",
                )

    def _handle_get_system_status(self, request_id: str, _cmd: dict[str, Any]) -> None:
        """Report current engine, database, and active audit status."""
        with self._state_lock:
            active_audit_id = self._active_audit_id
            is_running = self._active_worker is not None and self._active_worker.is_alive()

        status_data: dict[str, Any] = {
            "initialized": self.db is not None,
            "db_path": self.db_path,
            "protocol_version": PROTOCOL_VERSION,
            "active_audit": {
                "audit_run_id": active_audit_id,
                "is_running": is_running,
            }
            if is_running
            else None,
        }

        if self.db is not None:
            try:
                proj_repo = ProjectRepository(self.db)
                projects = proj_repo.list_projects()
                status_data["projects_count"] = len(projects)
            except Exception as exc:
                logger.warning("Could not read project count for status: %s", exc)
                status_data["projects_count"] = None

            try:
                with self.db.get_connection() as conn:
                    row = conn.execute(
                        "SELECT COUNT(*) FROM audit_runs WHERE status IN ('completed', 'max_pages_reached');"
                    ).fetchone()
                    status_data["completed_audits_count"] = int(row[0]) if row else 0
            except Exception as exc:
                logger.warning("Could not read completed audits count for status: %s", exc)
                status_data["completed_audits_count"] = None

        try:
            from engine.crawler.js_renderer import detect_renderer_capabilities

            caps = detect_renderer_capabilities()
            status_data["js_renderer"] = {
                "available": caps.is_available,
                "backend": caps.backend_name,
                "playwright_available": caps.playwright_available,
            }
        except Exception:
            status_data["js_renderer"] = {"available": False, "backend": "unavailable"}

        self.emit_ack(request_id, "get_system_status", "ok", data=status_data)

    def _handle_list_projects(self, request_id: str, cmd: dict[str, Any]) -> None:
        """List stored projects with their audit run counts."""
        if self.db is None:
            self.emit_error(
                request_id,
                "NOT_INITIALIZED",
                "Database not initialized. Call init first.",
            )
            return

        # Validate optional limit parameter
        raw_limit = cmd.get("limit")
        limit: int | None = None
        if raw_limit is not None:
            if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or raw_limit < 0:
                self.emit_error(
                    request_id,
                    "INVALID_PARAMETER",
                    "Parameter 'limit' must be a non-negative integer.",
                )
                return
            limit = raw_limit

        # Validate optional offset parameter
        raw_offset = cmd.get("offset")
        offset = 0
        if raw_offset is not None:
            if isinstance(raw_offset, bool) or not isinstance(raw_offset, int) or raw_offset < 0:
                self.emit_error(
                    request_id,
                    "INVALID_PARAMETER",
                    "Parameter 'offset' must be a non-negative integer.",
                )
                return
            offset = raw_offset

        try:
            proj_repo = ProjectRepository(self.db)
            audit_repo = AuditRunRepository(self.db)
            projects = proj_repo.list_projects(limit=limit, offset=offset)

            projects_data: list[dict[str, Any]] = []
            for p in projects:
                p_dict = p.to_dict()
                p_dict["audit_count"] = audit_repo.count_audit_runs(p.id)
                projects_data.append(p_dict)

            self.emit_ack(
                request_id,
                "list_projects",
                "ok",
                data={"projects": projects_data, "count": len(projects_data)},
            )
        except Exception as exc:
            logger.exception("Failed to list projects: %s", exc)
            self.emit_error(
                request_id,
                "QUERY_FAILED",
                f"Failed to list projects: {exc}",
            )

    def _handle_list_audit_runs(self, request_id: str, cmd: dict[str, Any]) -> None:
        """List audit history with optional project filtering and pagination."""
        if self.db is None:
            self.emit_error(
                request_id,
                "NOT_INITIALIZED",
                "Database not initialized. Call init first.",
            )
            return

        project_id = cmd.get("project_id")
        if project_id is not None:
            if not isinstance(project_id, str) or not project_id.strip():
                self.emit_error(
                    request_id,
                    "INVALID_PARAMETER",
                    "Parameter 'project_id' must be a non-empty string.",
                )
                return
            project_id = project_id.strip()

        # Validate optional limit parameter (default 50)
        raw_limit = cmd.get("limit")
        limit: int = 50
        if raw_limit is not None:
            if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or raw_limit < 0:
                self.emit_error(
                    request_id,
                    "INVALID_PARAMETER",
                    "Parameter 'limit' must be a non-negative integer.",
                )
                return
            limit = raw_limit

        # Validate optional offset parameter (default 0)
        raw_offset = cmd.get("offset")
        offset = 0
        if raw_offset is not None:
            if isinstance(raw_offset, bool) or not isinstance(raw_offset, int) or raw_offset < 0:
                self.emit_error(
                    request_id,
                    "INVALID_PARAMETER",
                    "Parameter 'offset' must be a non-negative integer.",
                )
                return
            offset = raw_offset

        try:
            audit_repo = AuditRunRepository(self.db)
            total = audit_repo.count_audit_runs(project_id)
            repo_limit: int | None = None if limit == 0 else limit
            if project_id is not None:
                audit_runs = audit_repo.list_audit_runs_for_project(
                    project_id,
                    limit=repo_limit,
                    offset=offset,
                )
            else:
                audit_runs = audit_repo.list_all_audit_runs(
                    limit=repo_limit,
                    offset=offset,
                )

            summaries: list[dict[str, Any]] = []
            for run in audit_runs:
                stats_data = (
                    asdict(run.stats)
                    if isinstance(run.stats, CrawlStats)
                    else (run.stats or {})
                )
                status_str = (
                    run.status.value
                    if hasattr(run.status, "value")
                    else str(run.status)
                )
                summaries.append({
                    "id": run.id,
                    "project_id": run.project_id,
                    "seed_url": run.seed_url,
                    "status": status_str,
                    "started_at": run.started_at,
                    "completed_at": run.completed_at,
                    "stats": stats_data,
                    "pages_crawled": stats_data.get("pages_crawled", 0),
                    "discovered_count": run.total_discovered_urls,
                    "errors_count": (
                        len(run.errors)
                        if isinstance(run.errors, list)
                        else 0
                    ),
                })

            self.emit_ack(
                request_id,
                "list_audit_runs",
                "ok",
                data={
                    "audit_runs": summaries,
                    "count": len(summaries),
                    "total": total,
                    "limit": limit,
                    "offset": offset,
                },
            )
        except Exception as exc:
            logger.exception("Failed to list audit runs: %s", exc)
            self.emit_error(
                request_id,
                "QUERY_FAILED",
                f"Failed to list audit runs: {exc}",
            )

    def _handle_get_audit_details(self, request_id: str, cmd: dict[str, Any]) -> None:
        """Retrieve complete metadata, statistics, and issue counts for a specific audit run."""
        if self.db is None:
            self.emit_error(
                request_id,
                "NOT_INITIALIZED",
                "Database not initialized. Call init first.",
            )
            return

        audit_run_id = cmd.get("audit_run_id")
        if not audit_run_id or not isinstance(audit_run_id, str) or not audit_run_id.strip():
            self.emit_error(request_id, "MISSING_FIELD", "Missing or invalid 'audit_run_id'.")
            return
        audit_run_id = audit_run_id.strip()

        try:
            audit_repo = AuditRunRepository(self.db)
            audit_run = audit_repo.get_audit_run_by_id(audit_run_id, include_discovered_urls=False)
            if audit_run is None:
                self.emit_error(
                    request_id,
                    "AUDIT_NOT_FOUND",
                    f"Audit run '{audit_run_id}' not found.",
                    audit_run_id=audit_run_id,
                )
                return

            # Associated project lookup
            proj_repo = ProjectRepository(self.db)
            project = proj_repo.get_project_by_id(audit_run.project_id)
            project_data = project.to_dict() if project else None

            # Model serialization
            stats_data = (
                asdict(audit_run.stats)
                if isinstance(audit_run.stats, CrawlStats)
                else (audit_run.stats or {})
            )
            config_data = (
                asdict(audit_run.config)
                if isinstance(audit_run.config, CrawlConfig)
                else (audit_run.config or {})
            )
            status_str = (
                audit_run.status.value
                if hasattr(audit_run.status, "value")
                else str(audit_run.status)
            )

            # Page count via PageRepository
            page_repo = PageRepository(self.db)
            pages_count = page_repo.count_pages(audit_run_id)

            # Link counts via LinkRepository
            link_repo = LinkRepository(self.db)
            total_links = link_repo.count_links(audit_run_id)
            internal_links = link_repo.count_links(audit_run_id, is_internal=True)
            external_links = link_repo.count_links(audit_run_id, is_internal=False)

            # Issue counts via IssueRepository
            issue_repo = IssueRepository(self.db)
            total_issues = issue_repo.count_issues(audit_run_id)
            critical_issues = issue_repo.count_issues(audit_run_id, severity="critical")
            warning_issues = issue_repo.count_issues(audit_run_id, severity="warning")
            info_issues = issue_repo.count_issues(audit_run_id, severity="info")

            # Category issue counts via lightweight SQL GROUP BY
            with self.db.get_connection() as conn:
                cat_rows = conn.execute(
                    "SELECT category, COUNT(*) FROM issues WHERE audit_run_id = ? GROUP BY category;",
                    (audit_run_id,),
                ).fetchall()
                by_category = {str(r[0]): int(r[1]) for r in cat_rows}

            try:
                all_issues = issue_repo.list_issues_for_audit(audit_run_id)
                meta_repo = PageSeoMetadataRepository(self.db)
                canon_by_pid = {
                    m.page_id: m.canonical_url
                    for m in meta_repo.list_metadata_for_audit(audit_run_id)
                    if m.canonical_url and str(m.canonical_url).strip()
                }
                health_score = compute_template_adjusted_score(all_issues, pages_count, canon_by_pid)
            except Exception:
                health_score = None

            site_artifacts_summary: list[dict[str, Any]] = []
            try:
                artifacts = SiteArtifactRepository(self.db).list_artifacts(audit_run_id)
                for art in artifacts:
                    site_artifacts_summary.append(
                        {
                            "artifact_type": art.artifact_type,
                            "url": art.url,
                            "status_code": art.status_code,
                            "content_type": art.content_type,
                            "parsed": art.parsed,
                            "fetched_at": art.fetched_at,
                        }
                    )
            except Exception:
                site_artifacts_summary = []

            details_data: dict[str, Any] = {
                "audit_run": {
                    "id": audit_run.id,
                    "project_id": audit_run.project_id,
                    "seed_url": audit_run.seed_url,
                    "status": status_str,
                    "started_at": audit_run.started_at,
                    "completed_at": audit_run.completed_at,
                    "config": config_data,
                    "stats": stats_data,
                    "errors": audit_run.errors,
                    "discovered_urls_count": audit_run.total_discovered_urls,
                    "discovered_urls_complete": audit_run.discovered_urls_complete,
                },
                "project": project_data,
                "pages_count": pages_count,
                "health_score": health_score,
                "links_count": {
                    "total": total_links,
                    "internal": internal_links,
                    "external": external_links,
                },
                "issues_count": {
                    "total": total_issues,
                    "by_severity": {
                        "critical": critical_issues,
                        "warning": warning_issues,
                        "info": info_issues,
                    },
                    "by_category": by_category,
                },
                "site_artifacts": site_artifacts_summary,
            }

            self.emit_ack(
                request_id,
                "get_audit_details",
                "ok",
                audit_run_id=audit_run_id,
                data=details_data,
            )
        except Exception as exc:
            logger.exception("Failed to get audit details for %s: %s", audit_run_id, exc)
            self.emit_error(
                request_id,
                "QUERY_FAILED",
                f"Failed to get audit details: {exc}",
                audit_run_id=audit_run_id,
            )

    def _handle_list_pages(self, request_id: str, cmd: dict[str, Any]) -> None:
        """Retrieve paginated crawled page records for a specific audit run."""
        if self.db is None:
            self.emit_error(
                request_id,
                "NOT_INITIALIZED",
                "Database not initialized. Call init first.",
            )
            return

        audit_run_id = cmd.get("audit_run_id")
        if not audit_run_id or not isinstance(audit_run_id, str) or not audit_run_id.strip():
            self.emit_error(request_id, "MISSING_FIELD", "Missing or invalid 'audit_run_id'.")
            return
        audit_run_id = audit_run_id.strip()

        try:
            audit_repo = AuditRunRepository(self.db)
            audit_run = audit_repo.get_audit_run_by_id(audit_run_id, include_discovered_urls=False)
            if audit_run is None:
                self.emit_error(
                    request_id,
                    "AUDIT_NOT_FOUND",
                    f"Audit run '{audit_run_id}' not found.",
                    audit_run_id=audit_run_id,
                )
                return

            # Validate limit parameter (default 50, range 1-200)
            raw_limit = cmd.get("limit")
            limit = 50
            if raw_limit is not None:
                if (
                    isinstance(raw_limit, bool)
                    or not isinstance(raw_limit, int)
                    or raw_limit < 1
                    or raw_limit > 200
                ):
                    self.emit_error(
                        request_id,
                        "INVALID_PARAMETER",
                        "Parameter 'limit' must be an integer between 1 and 200.",
                        audit_run_id=audit_run_id,
                    )
                    return
                limit = raw_limit

            # Validate offset parameter (default 0, non-negative)
            raw_offset = cmd.get("offset")
            offset = 0
            if raw_offset is not None:
                if (
                    isinstance(raw_offset, bool)
                    or not isinstance(raw_offset, int)
                    or raw_offset < 0
                ):
                    self.emit_error(
                        request_id,
                        "INVALID_PARAMETER",
                        "Parameter 'offset' must be a non-negative integer.",
                        audit_run_id=audit_run_id,
                    )
                    return
                offset = raw_offset

            # Validate optional status_code filter
            raw_status_code = cmd.get("status_code")
            status_code: int | None = None
            if raw_status_code is not None:
                if (
                    isinstance(raw_status_code, bool)
                    or not isinstance(raw_status_code, int)
                    or raw_status_code < 100
                    or raw_status_code > 599
                ):
                    self.emit_error(
                        request_id,
                        "INVALID_PARAMETER",
                        "Parameter 'status_code' must be a valid HTTP status code integer (100-599).",
                        audit_run_id=audit_run_id,
                    )
                    return
                status_code = raw_status_code

            # Validate optional search filter
            raw_search = cmd.get("search")
            search: str | None = None
            if raw_search is not None:
                if not isinstance(raw_search, str):
                    self.emit_error(
                        request_id,
                        "INVALID_PARAMETER",
                        "Parameter 'search' must be a string.",
                        audit_run_id=audit_run_id,
                    )
                    return
                search_cleaned = raw_search.strip()
                if search_cleaned:
                    search = search_cleaned

            # Query database
            if status_code is None and search is None:
                page_repo = PageRepository(self.db)
                total = page_repo.count_pages(audit_run_id)
                pages = page_repo.list_pages(audit_run_id, limit=limit, offset=offset)
                page_records = [
                    {
                        "id": p.id,
                        "audit_run_id": p.audit_run_id,
                        "url": p.url,
                        "final_url": p.final_url,
                        "status_code": p.status_code,
                        "depth": p.depth,
                        "content_type": p.content_type,
                        "response_time_ms": p.response_time_ms,
                        "content_length": p.content_length,
                        "success": p.success,
                        "is_html": p.is_html,
                        "is_redirect": p.is_redirect,
                        "redirect_count": p.redirect_count,
                        "error": p.error,
                        "error_type": p.error_type,
                        "crawled_at": p.crawled_at,
                    }
                    for p in pages
                ]
            else:
                conditions = ["audit_run_id = ?"]
                params: list[Any] = [audit_run_id]

                if status_code is not None:
                    conditions.append("status_code = ?")
                    params.append(status_code)

                if search is not None:
                    conditions.append("(url LIKE ? OR final_url LIKE ?)")
                    pattern = f"%{search}%"
                    params.extend([pattern, pattern])

                where_clause = " AND ".join(conditions)

                with self.db.get_connection() as conn:
                    count_sql = f"SELECT COUNT(*) FROM pages WHERE {where_clause};"
                    total = int(conn.execute(count_sql, tuple(params)).fetchone()[0])

                    select_sql = f"""
                        SELECT id, audit_run_id, url, final_url, status_code, depth,
                               content_type, response_time_ms, content_length, success,
                               is_html, is_redirect, redirect_count, error, error_type, crawled_at
                        FROM pages
                        WHERE {where_clause}
                        ORDER BY id ASC
                        LIMIT ? OFFSET ?;
                    """
                    rows = conn.execute(select_sql, tuple(params + [limit, offset])).fetchall()
                    page_records = [
                        {
                            "id": r[0],
                            "audit_run_id": r[1],
                            "url": r[2],
                            "final_url": r[3],
                            "status_code": r[4],
                            "depth": r[5],
                            "content_type": r[6],
                            "response_time_ms": r[7],
                            "content_length": r[8],
                            "success": bool(r[9]),
                            "is_html": bool(r[10]),
                            "is_redirect": bool(r[11]),
                            "redirect_count": r[12],
                            "error": r[13],
                            "error_type": r[14],
                            "crawled_at": r[15],
                        }
                        for r in rows
                    ]

            self.emit_ack(
                request_id,
                "list_pages",
                "ok",
                audit_run_id=audit_run_id,
                data={
                    "audit_run_id": audit_run_id,
                    "pages": page_records,
                    "total": total,
                    "limit": limit,
                    "offset": offset,
                },
            )
        except Exception as exc:
            logger.exception("Failed to list pages for audit %s: %s", audit_run_id, exc)
            self.emit_error(
                request_id,
                "QUERY_FAILED",
                f"Failed to list pages: {exc}",
                audit_run_id=audit_run_id,
            )

    def _handle_list_issues(self, request_id: str, cmd: dict[str, Any]) -> None:
        """Retrieve paginated issues for a specific audit run with optional filtering."""
        if self.db is None:
            self.emit_error(
                request_id,
                "NOT_INITIALIZED",
                "Database not initialized. Call init first.",
            )
            return

        audit_run_id = cmd.get("audit_run_id")
        if not audit_run_id or not isinstance(audit_run_id, str) or not audit_run_id.strip():
            self.emit_error(request_id, "MISSING_FIELD", "Missing or invalid 'audit_run_id'.")
            return
        audit_run_id = audit_run_id.strip()

        try:
            audit_repo = AuditRunRepository(self.db)
            audit_run = audit_repo.get_audit_run_by_id(audit_run_id, include_discovered_urls=False)
            if audit_run is None:
                self.emit_error(
                    request_id,
                    "AUDIT_NOT_FOUND",
                    f"Audit run '{audit_run_id}' not found.",
                    audit_run_id=audit_run_id,
                )
                return

            # Validate limit parameter (default 50, range 1-500)
            raw_limit = cmd.get("limit")
            limit = 50
            if raw_limit is not None:
                if (
                    isinstance(raw_limit, bool)
                    or not isinstance(raw_limit, int)
                    or raw_limit < 1
                    or raw_limit > 500
                ):
                    self.emit_error(
                        request_id,
                        "INVALID_PARAMETER",
                        "Parameter 'limit' must be an integer between 1 and 500.",
                        audit_run_id=audit_run_id,
                    )
                    return
                limit = raw_limit

            # Validate offset parameter (default 0, non-negative)
            raw_offset = cmd.get("offset")
            offset = 0
            if raw_offset is not None:
                if (
                    isinstance(raw_offset, bool)
                    or not isinstance(raw_offset, int)
                    or raw_offset < 0
                ):
                    self.emit_error(
                        request_id,
                        "INVALID_PARAMETER",
                        "Parameter 'offset' must be a non-negative integer.",
                        audit_run_id=audit_run_id,
                    )
                    return
                offset = raw_offset

            # Validate optional category filter
            raw_category = cmd.get("category")
            category: str | None = None
            if raw_category is not None:
                if not isinstance(raw_category, str):
                    self.emit_error(
                        request_id,
                        "INVALID_PARAMETER",
                        "Parameter 'category' must be a string.",
                        audit_run_id=audit_run_id,
                    )
                    return
                cat_cleaned = raw_category.strip().lower()
                if cat_cleaned in ("", "all"):
                    category = None
                else:
                    valid_categories = {c.value for c in IssueCategory}
                    if cat_cleaned not in valid_categories:
                        self.emit_error(
                            request_id,
                            "INVALID_PARAMETER",
                            f"Invalid category '{raw_category}'. Must be one of: {', '.join(sorted(valid_categories))}.",
                            audit_run_id=audit_run_id,
                        )
                        return
                    category = cat_cleaned

            # Validate optional severity filter
            raw_severity = cmd.get("severity")
            severity: str | None = None
            if raw_severity is not None:
                if not isinstance(raw_severity, str):
                    self.emit_error(
                        request_id,
                        "INVALID_PARAMETER",
                        "Parameter 'severity' must be a string.",
                        audit_run_id=audit_run_id,
                    )
                    return
                sev_cleaned = raw_severity.strip().lower()
                if sev_cleaned in ("", "all"):
                    severity = None
                else:
                    valid_severities = {s.value for s in IssueSeverity}
                    if sev_cleaned not in valid_severities:
                        self.emit_error(
                            request_id,
                            "INVALID_PARAMETER",
                            f"Invalid severity '{raw_severity}'. Must be one of: {', '.join(sorted(valid_severities))}.",
                            audit_run_id=audit_run_id,
                        )
                        return
                    severity = sev_cleaned

            # Validate optional page_id filter
            raw_page_id = cmd.get("page_id")
            page_id: int | None = None
            if raw_page_id is not None:
                if (
                    isinstance(raw_page_id, bool)
                    or not isinstance(raw_page_id, int)
                    or raw_page_id < 1
                ):
                    self.emit_error(
                        request_id,
                        "INVALID_PARAMETER",
                        "Parameter 'page_id' must be a positive integer.",
                        audit_run_id=audit_run_id,
                    )
                    return
                page_id = raw_page_id

            # Query issues
            conditions = ["audit_run_id = ?"]
            params_list: list[Any] = [audit_run_id]

            if page_id is not None:
                conditions.append("page_id = ?")
                params_list.append(page_id)
            if category is not None:
                conditions.append("LOWER(category) = ?")
                params_list.append(category)
            if severity is not None:
                conditions.append("LOWER(severity) = ?")
                params_list.append(severity)

            where_clause = " AND ".join(conditions)
            with self.db.get_connection() as conn:
                count_sql = f"SELECT COUNT(*) FROM issues WHERE {where_clause};"
                total = int(conn.execute(count_sql, tuple(params_list)).fetchone()[0])

                select_sql = f"""
                    SELECT * FROM issues
                    WHERE {where_clause}
                    ORDER BY id ASC
                    LIMIT ? OFFSET ?;
                """
                rows = conn.execute(select_sql, tuple(params_list + [limit, offset])).fetchall()
                issues = [IssueRecord.from_row(r) for r in rows]

            self.emit_ack(
                request_id,
                "list_issues",
                "ok",
                audit_run_id=audit_run_id,
                data={
                    "audit_run_id": audit_run_id,
                    "issues": [iss.to_dict() for iss in issues],
                    "total": total,
                    "limit": limit,
                    "offset": offset,
                },
            )
        except Exception as exc:
            logger.exception("Failed to list issues for audit %s: %s", audit_run_id, exc)
            self.emit_error(
                request_id,
                "QUERY_FAILED",
                f"Failed to list issues: {exc}",
                audit_run_id=audit_run_id,
            )

    def _handle_get_page_details(self, request_id: str, cmd: dict[str, Any]) -> None:
        """Retrieve complete details for a page including metadata, issues, and link counts."""
        if self.db is None:
            self.emit_error(
                request_id,
                "NOT_INITIALIZED",
                "Database not initialized. Call init first.",
            )
            return

        audit_run_id = cmd.get("audit_run_id")
        if not audit_run_id or not isinstance(audit_run_id, str) or not audit_run_id.strip():
            self.emit_error(request_id, "MISSING_FIELD", "Missing or invalid 'audit_run_id'.")
            return
        audit_run_id = audit_run_id.strip()

        # Validate page_id
        raw_page_id = cmd.get("page_id")
        if raw_page_id is None:
            self.emit_error(
                request_id,
                "MISSING_FIELD",
                "Missing required field 'page_id'.",
                audit_run_id=audit_run_id,
            )
            return

        if isinstance(raw_page_id, bool):
            self.emit_error(
                request_id,
                "INVALID_PARAMETER",
                "Parameter 'page_id' must be a positive integer.",
                audit_run_id=audit_run_id,
            )
            return

        page_id: int
        if isinstance(raw_page_id, int):
            page_id = raw_page_id
        elif isinstance(raw_page_id, str) and raw_page_id.strip().isdigit():
            page_id = int(raw_page_id.strip())
        else:
            self.emit_error(
                request_id,
                "INVALID_PARAMETER",
                "Parameter 'page_id' must be a positive integer.",
                audit_run_id=audit_run_id,
            )
            return

        if page_id < 1:
            self.emit_error(
                request_id,
                "INVALID_PARAMETER",
                "Parameter 'page_id' must be a positive integer.",
                audit_run_id=audit_run_id,
            )
            return

        try:
            audit_repo = AuditRunRepository(self.db)
            audit_run = audit_repo.get_audit_run_by_id(audit_run_id, include_discovered_urls=False)
            if audit_run is None:
                self.emit_error(
                    request_id,
                    "AUDIT_NOT_FOUND",
                    f"Audit run '{audit_run_id}' not found.",
                    audit_run_id=audit_run_id,
                )
                return

            page_repo = PageRepository(self.db)
            page = page_repo.get_page_by_id(page_id)
            if page is None:
                self.emit_error(
                    request_id,
                    "PAGE_NOT_FOUND",
                    f"Page '{page_id}' not found.",
                    audit_run_id=audit_run_id,
                )
                return

            if page.audit_run_id != audit_run_id:
                self.emit_error(
                    request_id,
                    "PAGE_NOT_FOUND",
                    f"Page '{page_id}' does not belong to audit run '{audit_run_id}'.",
                    audit_run_id=audit_run_id,
                )
                return

            meta_repo = PageSeoMetadataRepository(self.db)
            metadata = meta_repo.get_metadata_by_audit_and_page(audit_run_id, page_id)

            issue_repo = IssueRepository(self.db)
            issues = issue_repo.list_issues_for_audit(audit_run_id, page_id=page_id)

            with self.db.get_connection() as conn:
                inlinks_count = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM links WHERE audit_run_id = ? AND target_page_id = ?;",
                        (audit_run_id, page_id),
                    ).fetchone()[0]
                )
                outlinks_count = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM links WHERE audit_run_id = ? AND source_page_id = ?;",
                        (audit_run_id, page_id),
                    ).fetchone()[0]
                )

            details_data = {
                "audit_run_id": audit_run_id,
                "page_id": page.id,
                "page": page.to_dict(),
                "seo_metadata": metadata.to_dict() if metadata is not None else None,
                "issues": [iss.to_dict() for iss in issues],
                "inlinks_count": inlinks_count,
                "outlinks_count": outlinks_count,
                "links_count": {
                    "inlinks": inlinks_count,
                    "outlinks": outlinks_count,
                },
            }

            self.emit_ack(
                request_id,
                "get_page_details",
                "ok",
                audit_run_id=audit_run_id,
                data=details_data,
            )
        except Exception as exc:
            logger.exception(
                "Failed to get page details for audit %s, page %s: %s",
                audit_run_id,
                page_id,
                exc,
            )
            self.emit_error(
                request_id,
                "QUERY_FAILED",
                f"Failed to get page details: {exc}",
                audit_run_id=audit_run_id,
            )

    def _handle_list_links(self, request_id: str, cmd: dict[str, Any]) -> None:
        """Retrieve paginated link records for a specific audit run with optional filtering."""
        if self.db is None:
            self.emit_error(
                request_id,
                "NOT_INITIALIZED",
                "Database not initialized. Call init first.",
            )
            return

        audit_run_id = cmd.get("audit_run_id")
        if not audit_run_id or not isinstance(audit_run_id, str) or not audit_run_id.strip():
            self.emit_error(request_id, "MISSING_FIELD", "Missing or invalid 'audit_run_id'.")
            return
        audit_run_id = audit_run_id.strip()

        try:
            audit_repo = AuditRunRepository(self.db)
            audit_run = audit_repo.get_audit_run_by_id(audit_run_id, include_discovered_urls=False)
            if audit_run is None:
                self.emit_error(
                    request_id,
                    "AUDIT_NOT_FOUND",
                    f"Audit run '{audit_run_id}' not found.",
                    audit_run_id=audit_run_id,
                )
                return

            # Validate limit parameter (default 50, range 1-200)
            raw_limit = cmd.get("limit")
            limit = 50
            if raw_limit is not None:
                if (
                    isinstance(raw_limit, bool)
                    or not isinstance(raw_limit, int)
                    or raw_limit < 1
                    or raw_limit > 200
                ):
                    self.emit_error(
                        request_id,
                        "INVALID_PARAMETER",
                        "Parameter 'limit' must be an integer between 1 and 200.",
                        audit_run_id=audit_run_id,
                    )
                    return
                limit = raw_limit

            # Validate offset parameter (default 0, non-negative)
            raw_offset = cmd.get("offset")
            offset = 0
            if raw_offset is not None:
                if (
                    isinstance(raw_offset, bool)
                    or not isinstance(raw_offset, int)
                    or raw_offset < 0
                ):
                    self.emit_error(
                        request_id,
                        "INVALID_PARAMETER",
                        "Parameter 'offset' must be a non-negative integer.",
                        audit_run_id=audit_run_id,
                    )
                    return
                offset = raw_offset

            # Validate optional source_page_id filter
            raw_source_page_id = cmd.get("source_page_id")
            source_page_id: int | None = None
            if raw_source_page_id is not None:
                if (
                    isinstance(raw_source_page_id, bool)
                    or not isinstance(raw_source_page_id, int)
                    or raw_source_page_id < 1
                ):
                    self.emit_error(
                        request_id,
                        "INVALID_PARAMETER",
                        "Parameter 'source_page_id' must be a positive integer.",
                        audit_run_id=audit_run_id,
                    )
                    return
                source_page_id = raw_source_page_id

            # Validate optional target_page_id filter
            raw_target_page_id = cmd.get("target_page_id")
            target_page_id: int | None = None
            if raw_target_page_id is not None:
                if (
                    isinstance(raw_target_page_id, bool)
                    or not isinstance(raw_target_page_id, int)
                    or raw_target_page_id < 1
                ):
                    self.emit_error(
                        request_id,
                        "INVALID_PARAMETER",
                        "Parameter 'target_page_id' must be a positive integer.",
                        audit_run_id=audit_run_id,
                    )
                    return
                target_page_id = raw_target_page_id

            # Validate optional boolean filters
            bool_filters: dict[str, bool | None] = {}
            for field_name in ("is_internal", "is_nofollow", "is_sponsored", "is_ugc"):
                raw_val = cmd.get(field_name)
                if raw_val is not None:
                    if not isinstance(raw_val, bool):
                        self.emit_error(
                            request_id,
                            "INVALID_PARAMETER",
                            f"Parameter '{field_name}' must be a boolean.",
                            audit_run_id=audit_run_id,
                        )
                        return
                    bool_filters[field_name] = raw_val
                else:
                    bool_filters[field_name] = None

            # Validate optional search filter
            raw_search = cmd.get("search")
            search: str | None = None
            if raw_search is not None:
                if not isinstance(raw_search, str):
                    self.emit_error(
                        request_id,
                        "INVALID_PARAMETER",
                        "Parameter 'search' must be a string.",
                        audit_run_id=audit_run_id,
                    )
                    return
                search_cleaned = raw_search.strip()
                if search_cleaned:
                    search = search_cleaned

            # Query database
            link_repo = LinkRepository(self.db)
            items, total = link_repo.list_links(
                audit_run_id=audit_run_id,
                limit=limit,
                offset=offset,
                source_page_id=source_page_id,
                target_page_id=target_page_id,
                is_internal=bool_filters["is_internal"],
                is_nofollow=bool_filters["is_nofollow"],
                is_sponsored=bool_filters["is_sponsored"],
                is_ugc=bool_filters["is_ugc"],
                search=search,
            )

            self.emit_ack(
                request_id,
                "list_links",
                "ok",
                audit_run_id=audit_run_id,
                data={
                    "audit_run_id": audit_run_id,
                    "items": items,
                    "links": items,
                    "total": total,
                    "limit": limit,
                    "offset": offset,
                },
            )
        except Exception as exc:
            logger.exception("Failed to list links for audit %s: %s", audit_run_id, exc)
            self.emit_error(
                request_id,
                "QUERY_FAILED",
                f"Failed to list links: {exc}",
                audit_run_id=audit_run_id,
            )

    def _handle_start_audit(self, request_id: str, cmd: dict[str, Any]) -> None:
        """Start a new crawl and analysis in a background worker thread."""
        if self.db is None:
            self.emit_error(
                request_id,
                "NOT_INITIALIZED",
                "Database not initialized. Call init first.",
            )
            return

        raw_seed = cmd.get("seed_url")
        if not raw_seed or not isinstance(raw_seed, str) or not raw_seed.strip():
            self.emit_error(request_id, "MISSING_FIELD", "Missing or invalid 'seed_url'.")
            return

        seed_url = sanitize_seed_url(raw_seed)
        if not seed_url:
            self.emit_error(request_id, "INVALID_URL", f"Invalid seed URL: {raw_seed!r}")
            return

        with self._state_lock:
            if self._active_worker is not None:
                if self._active_worker.is_alive():
                    self.emit_error(
                        request_id,
                        "ALREADY_RUNNING",
                        f"An audit is already actively running: '{self._active_audit_id}'.",
                        audit_run_id=self._active_audit_id,
                    )
                    return
                # Reclaim state from finished or dead worker thread
                self._active_worker = None
                self._active_token = None
                self._active_audit_id = None
                self._active_request_id = None

            cancellation_token = CancellationToken()
            self._active_token = cancellation_token
            self._active_request_id = request_id
            self._active_audit_id = None

        # Build CrawlConfig from optional configuration overrides
        raw_config = cmd.get("config") or {}
        try:
            raw_max_pages = raw_config.get("max_pages")
            if raw_max_pages is not None:
                max_pages_val = int(raw_max_pages)
                # If 0 is passed or unlimited_pages flag is set, enable unlimited queue exhaustion
                unlimited = (max_pages_val == 0) or bool(raw_config.get("unlimited_pages", False))
            else:
                max_pages_val = 100000
                unlimited = False

            crawl_config = CrawlConfig(
                seed_url=seed_url,
                max_pages=max_pages_val,
                unlimited_pages=unlimited,
                max_depth=int(raw_config.get("max_depth", 5)),
                timeout=float(raw_config.get("timeout", 15.0)),
                concurrency=int(raw_config.get("concurrency", 2)),
                user_agent=str(raw_config.get("user_agent", crawl_config_default_ua())),
                allow_subdomains=bool(raw_config.get("allow_subdomains", False)),
                respect_robots_txt=bool(raw_config.get("respect_robots_txt", True)),
                request_delay=float(raw_config.get("request_delay", 0.0)),
                crawl_non_html=bool(raw_config.get("crawl_non_html", False)),
                verify_ssl=bool(raw_config.get("verify_ssl", True)),
                excluded_patterns=list(raw_config.get("excluded_patterns", [])),
                discover_sitemaps=bool(raw_config.get("discover_sitemaps", True)),
                max_retries=int(raw_config.get("max_retries", 2)),
                strip_tracking=bool(raw_config.get("strip_tracking", True)),
                avoid_url_traps=bool(raw_config.get("avoid_url_traps", True)),
                render_js=bool(raw_config.get("render_js", False)),
                max_js_renders=max(0, int(raw_config.get("max_js_renders", 25))),
                target_country=(
                    str(raw_config.get("target_country")).strip().upper()
                    if raw_config.get("target_country")
                    else None
                ),
                target_language=(
                    str(raw_config.get("target_language")).strip().lower()
                    if raw_config.get("target_language")
                    else None
                ),
                auth_username=str(raw_config.get("auth_username")).strip() if raw_config.get("auth_username") else None,
                auth_password=str(raw_config.get("auth_password")) if raw_config.get("auth_password") else None,
                cookies=str(raw_config.get("cookies")).strip() if raw_config.get("cookies") else None,
                custom_headers=(
                    dict(raw_config.get("custom_headers"))
                    if isinstance(raw_config.get("custom_headers"), dict)
                    else {}
                ),
                list_mode_urls=(
                    list(raw_config.get("list_mode_urls"))
                    if isinstance(raw_config.get("list_mode_urls"), list)
                    else []
                ),
            )
        except Exception as cfg_err:
            self._clear_preflight_state(cancellation_token, request_id)
            self.emit_error(
                request_id,
                "INVALID_CONFIG",
                f"Invalid crawl configuration: {cfg_err}",
            )
            return

        # Resolve or create target project
        project_id = cmd.get("project_id")
        try:
            resolved_project_id = self._resolve_or_create_project(project_id, seed_url)
        except Exception as proj_err:
            self._clear_preflight_state(cancellation_token, request_id)
            self.emit_error(
                request_id,
                "PROJECT_ERROR",
                f"Failed to resolve project: {proj_err}",
            )
            return

        # Emit acknowledgement that audit is launching
        self.emit_ack(request_id, "start_audit", "starting")

        # Spawn background worker
        worker = threading.Thread(
            target=self._run_audit_worker,
            args=(request_id, resolved_project_id, crawl_config, cancellation_token),
            daemon=True,
            name=f"AuditWorker-{request_id}",
        )
        with self._state_lock:
            self._active_worker = worker

        worker.start()

    def _handle_cancel_audit(self, request_id: str, cmd: dict[str, Any]) -> None:
        """Cancel the currently active audit."""
        target_audit_id = cmd.get("audit_run_id")

        with self._state_lock:
            token = self._active_token
            current_audit_id = self._active_audit_id
            worker_alive = self._active_worker is not None and self._active_worker.is_alive()

        if not worker_alive or token is None:
            self.emit_error(request_id, "NO_ACTIVE_AUDIT", "No audit is currently running.")
            return

        if target_audit_id and current_audit_id and target_audit_id != current_audit_id:
            self.emit_error(
                request_id,
                "AUDIT_MISMATCH",
                (
                    f"Target audit '{target_audit_id}' does not match "
                    f"active audit '{current_audit_id}'."
                ),
                audit_run_id=current_audit_id,
            )
            return

        token.cancel()
        logger.info("Cancellation requested for audit '%s'", current_audit_id)
        self.emit_ack(request_id, "cancel_audit", "cancelling", audit_run_id=current_audit_id)

    def _handle_pause_audit(self, request_id: str, _cmd: dict[str, Any]) -> None:
        """Pause the currently active audit."""
        with self._state_lock:
            token = self._active_token
            current_audit_id = self._active_audit_id
            worker_alive = self._active_worker is not None and self._active_worker.is_alive()

        if not worker_alive or token is None:
            self.emit_error(request_id, "NO_ACTIVE_AUDIT", "No audit is currently running.")
            return

        token.pause()
        logger.info("Pause requested for audit '%s'", current_audit_id)
        self.emit_ack(request_id, "pause_audit", "paused", audit_run_id=current_audit_id)

    def _handle_resume_audit(self, request_id: str, _cmd: dict[str, Any]) -> None:
        """Resume the currently paused audit."""
        with self._state_lock:
            token = self._active_token
            current_audit_id = self._active_audit_id
            worker_alive = self._active_worker is not None and self._active_worker.is_alive()

        if not worker_alive or token is None:
            self.emit_error(request_id, "NO_ACTIVE_AUDIT", "No audit is currently running.")
            return

        token.resume()
        logger.info("Resume requested for audit '%s'", current_audit_id)
        self.emit_ack(request_id, "resume_audit", "resumed", audit_run_id=current_audit_id)

    def _handle_run_analysis(self, request_id: str, cmd: dict[str, Any]) -> None:
        """Run SEO analysis rules against stored crawl data in a background thread."""
        if self.db is None:
            self.emit_error(
                request_id,
                "NOT_INITIALIZED",
                "Database not initialized. Call init first.",
            )
            return

        audit_run_id = cmd.get("audit_run_id")
        if not audit_run_id or not isinstance(audit_run_id, str):
            self.emit_error(request_id, "MISSING_FIELD", "Missing or invalid 'audit_run_id'.")
            return

        rule_codes = cmd.get("rule_codes")

        self.emit_ack(request_id, "run_analysis", "starting", audit_run_id=audit_run_id)

        def _worker() -> None:
            try:
                assert self.db is not None
                engine = AnalysisEngine(self.db)
                issues = engine.run_analysis(audit_run_id, rule_codes=rule_codes, persist=True)
                rule_errors = dict(engine.last_rule_errors)
                self.emit_ack(
                    request_id,
                    "run_analysis",
                    "completed",
                    audit_run_id=audit_run_id,
                    data={
                        "issues_count": len(issues),
                        "rule_errors": rule_errors,
                        "rule_errors_count": len(rule_errors),
                    },
                )
            except Exception as exc:
                logger.exception("Analysis failed for audit %s: %s", audit_run_id, exc)
                self.emit_error(
                    request_id,
                    "ANALYSIS_FAILED",
                    f"Analysis failed: {exc}",
                    audit_run_id=audit_run_id,
                )

        threading.Thread(target=_worker, daemon=True, name=f"AnalysisWorker-{request_id}").start()

    def _handle_generate_report(self, request_id: str, cmd: dict[str, Any]) -> None:
        """Generate a Client or Developer PDF report in a background thread."""
        if self.db is None:
            self.emit_error(
                request_id,
                "NOT_INITIALIZED",
                "Database not initialized. Call init first.",
            )
            return

        audit_run_id = cmd.get("audit_run_id")
        if not audit_run_id or not isinstance(audit_run_id, str):
            self.emit_error(request_id, "MISSING_FIELD", "Missing or invalid 'audit_run_id'.")
            return

        raw_type = cmd.get("report_type", "client")
        output_path = cmd.get("output_path")
        raw_lang = str(cmd.get("language") or "en").strip().lower()
        report_lang = raw_lang if raw_lang in ("en", "fr", "ar") else "en"

        self.emit_ack(request_id, "generate_report", "generating", audit_run_id=audit_run_id)

        def _worker() -> None:
            try:
                assert self.db is not None
                r_type = ReportType(str(raw_type).lower())
                if r_type == ReportType.CLIENT:
                    result = generate_client_report(
                        self.db, audit_run_id, output_path=output_path, language=report_lang
                    )
                else:
                    result = generate_developer_report(
                        self.db, audit_run_id, output_path=output_path, language=report_lang
                    )

                self.emit_event({
                    "type": "report_generated",
                    "request_id": request_id,
                    "audit_run_id": audit_run_id,
                    "report_type": r_type.value,
                    "language": report_lang,
                    "output_path": str(result.pdf_path),
                    "page_count": result.page_count,
                    "domain": result.domain,
                })
            except Exception as exc:
                logger.exception("Report generation failed for audit %s: %s", audit_run_id, exc)
                self.emit_error(
                    request_id,
                    "REPORT_FAILED",
                    f"Report generation failed: {exc}",
                    audit_run_id=audit_run_id,
                )

        threading.Thread(target=_worker, daemon=True, name=f"ReportWorker-{request_id}").start()

    def _handle_export_data(self, request_id: str, cmd: dict[str, Any]) -> None:
        """Export dataset (pages, links, issues) to CSV or TSV format."""
        if self.db is None:
            self.emit_error(
                request_id,
                "NOT_INITIALIZED",
                "Database not initialized. Call init first.",
            )
            return

        audit_run_id = cmd.get("audit_run_id")
        if not audit_run_id or not isinstance(audit_run_id, str) or not audit_run_id.strip():
            self.emit_error(request_id, "MISSING_FIELD", "Missing or invalid 'audit_run_id'.")
            return
        audit_run_id = audit_run_id.strip()

        dataset_type = cmd.get("dataset_type")
        if not dataset_type or not isinstance(dataset_type, str) or not dataset_type.strip():
            self.emit_error(
                request_id,
                "MISSING_FIELD",
                "Missing or invalid 'dataset_type'. Must be 'pages', 'links', or 'issues'.",
                audit_run_id=audit_run_id,
            )
            return
        clean_dataset_type = dataset_type.strip().lower()
        if clean_dataset_type not in ("pages", "links", "issues", "workbook"):
            self.emit_error(
                request_id,
                "INVALID_PARAMETER",
                f"Unsupported dataset_type '{dataset_type}'. Must be 'pages', 'links', 'issues', or 'workbook'.",
                audit_run_id=audit_run_id,
            )
            return

        raw_format = cmd.get("file_format", "csv")
        clean_format = str(raw_format).strip().lower() if raw_format else "csv"
        if clean_format not in ("csv", "tsv", "json", "xlsx", "html"):
            self.emit_error(
                request_id,
                "INVALID_PARAMETER",
                f"Unsupported file_format '{raw_format}'. Must be 'csv', 'tsv', 'json', 'xlsx', or 'html'.",
                audit_run_id=audit_run_id,
            )
            return

        output_path = cmd.get("output_path")
        if output_path is not None and not isinstance(output_path, str):
            self.emit_error(
                request_id,
                "INVALID_PARAMETER",
                "Parameter 'output_path' must be a string if provided.",
                audit_run_id=audit_run_id,
            )
            return

        filters = cmd.get("filters")
        if filters is not None and not isinstance(filters, dict):
            self.emit_error(
                request_id,
                "INVALID_PARAMETER",
                "Parameter 'filters' must be an object if provided.",
                audit_run_id=audit_run_id,
            )
            return

        try:
            result = export_dataset(
                db=self.db,
                audit_run_id=audit_run_id,
                dataset_type=clean_dataset_type,
                file_format=clean_format,
                output_path=output_path,
                filters=filters,
            )

            self.emit_ack(
                request_id,
                "export_data",
                "ok",
                audit_run_id=audit_run_id,
                data={
                    "file_path": str(result.file_path),
                    "filename": result.file_path.name,
                    "dataset_type": result.dataset_type.value,
                    "file_format": result.file_format.value,
                    "row_count": result.row_count,
                    "file_size_bytes": result.file_size_bytes,
                    "generated_at": result.generated_at,
                },
            )
        except ValueError as v_err:
            msg = str(v_err)
            err_code = "AUDIT_NOT_FOUND" if "not found" in msg.lower() else "INVALID_PARAMETER"
            self.emit_error(
                request_id,
                err_code,
                msg,
                audit_run_id=audit_run_id,
            )
        except Exception as exc:
            logger.exception("Export failed for audit %s: %s", audit_run_id, exc)
            self.emit_error(
                request_id,
                "EXPORT_FAILED",
                f"Export failed: {exc}",
                audit_run_id=audit_run_id,
            )

    def _handle_delete_project(self, request_id: str, cmd: dict[str, Any]) -> None:
        """Delete a project and cascade delete all its audit runs."""
        if self.db is None:
            self.emit_error(request_id, "NOT_INITIALIZED", "Database is not initialized.")
            return

        project_id = cmd.get("project_id")
        if not project_id or not isinstance(project_id, str) or not project_id.strip():
            self.emit_error(request_id, "MISSING_FIELD", "Missing or invalid 'project_id'.")
            return

        clean_project_id = project_id.strip()

        with self._state_lock:
            worker_alive = self._active_worker is not None and self._active_worker.is_alive()
            active_audit_id = self._active_audit_id

        if worker_alive and active_audit_id:
            try:
                run_repo = AuditRunRepository(self.db)
                active_run = run_repo.get_audit_run_by_id(active_audit_id, include_discovered_urls=False)
                if active_run and active_run.project_id == clean_project_id:
                    self.emit_error(
                        request_id,
                        "AUDIT_RUNNING",
                        f"Cannot delete project '{clean_project_id}' while an audit is actively running.",
                        audit_run_id=active_audit_id,
                    )
                    return
            except Exception as check_err:
                logger.warning("Error checking active audit project during delete: %s", check_err)

        try:
            repo = ProjectRepository(self.db)
            deleted = repo.delete_project(clean_project_id, allow_delete_completed=True)
            if not deleted:
                self.emit_error(request_id, "PROJECT_NOT_FOUND", f"Project '{clean_project_id}' not found.")
                return

            self.emit_ack(
                request_id,
                "delete_project",
                "ok",
                data={"deleted": True, "project_id": clean_project_id},
            )
        except Exception as exc:
            logger.exception("Error deleting project %s: %s", clean_project_id, exc)
            self.emit_error(request_id, "DELETE_FAILED", f"Failed to delete project: {exc}")

    def _handle_delete_audit_run(self, request_id: str, cmd: dict[str, Any]) -> None:
        """Delete an individual audit run and cascade delete its crawl data."""
        if self.db is None:
            self.emit_error(request_id, "NOT_INITIALIZED", "Database is not initialized.")
            return

        audit_run_id = cmd.get("audit_run_id")
        if not audit_run_id or not isinstance(audit_run_id, str) or not audit_run_id.strip():
            self.emit_error(request_id, "MISSING_FIELD", "Missing or invalid 'audit_run_id'.")
            return

        clean_audit_id = audit_run_id.strip()

        with self._state_lock:
            worker_alive = self._active_worker is not None and self._active_worker.is_alive()
            active_audit_id = self._active_audit_id

        if worker_alive and active_audit_id == clean_audit_id:
            self.emit_error(
                request_id,
                "AUDIT_RUNNING",
                f"Cannot delete audit '{clean_audit_id}' while it is actively running.",
                audit_run_id=clean_audit_id,
            )
            return

        try:
            repo = AuditRunRepository(self.db)
            deleted = repo.delete_audit_run(clean_audit_id, allow_delete_completed=True)
            if not deleted:
                self.emit_error(request_id, "AUDIT_NOT_FOUND", f"Audit run '{clean_audit_id}' not found.")
                return

            self.emit_ack(
                request_id,
                "delete_audit_run",
                "ok",
                data={"deleted": True, "audit_run_id": clean_audit_id},
            )
        except Exception as exc:
            logger.exception("Error deleting audit run %s: %s", clean_audit_id, exc)
            self.emit_error(request_id, "DELETE_FAILED", f"Failed to delete audit run: {exc}")

    def _handle_shutdown(self, request_id: str, _cmd: dict[str, Any]) -> None:
        """Gracefully cancel active work and signal loop termination."""
        self._stop_requested = True
        self._cancel_and_wait_active_audit(timeout=3.0)
        self.emit_event({
            "type": "shutdown_complete",
            "request_id": request_id,
        })

    # -------------------------------------------------------------------------
    # Background Audit Execution & Progress Throttling
    # -------------------------------------------------------------------------

    def _run_audit_worker(
        self,
        request_id: str,
        project_id: str,
        config: CrawlConfig,
        token: CancellationToken,
    ) -> None:
        """Worker thread executing the crawler, analyzer, and final result delivery."""
        assert self.db is not None
        audit_run_id: str | None = None
        last_emit_time = 0.0

        def _on_progress(event: dict[str, Any]) -> None:
            nonlocal last_emit_time
            now = time.time()
            if now - last_emit_time >= self.progress_throttle_seconds:
                last_emit_time = now
                self.emit_event({
                    "type": "progress",
                    "request_id": request_id,
                    "audit_run_id": event.get("audit_run_id"),
                    "crawled_count": event.get("crawled_count"),
                    "current_url": event.get("url"),
                    "status_code": event.get("status_code"),
                    "response_time_ms": event.get("response_time_ms"),
                    "success": event.get("success"),
                    "queue_size": event.get("queue_size"),
                    "crawl_speed": event.get("crawl_speed"),
                    "eta_seconds": event.get("eta_seconds"),
                })

        try:
            # 1. Run audit crawl pipeline
            audit_run_id, crawl_result = run_audit(
                self.db,
                project_id,
                config,
                cancellation_token=token,
                on_progress=_on_progress,
            )

            with self._state_lock:
                self._active_audit_id = audit_run_id

            # 2. Run analysis automatically if crawl completed or hit max pages
            health_score: float | None = None
            analysis_error: str | None = None
            rule_errors: dict[str, str] = {}
            if not token.is_cancelled and crawl_result.stats.pages_crawled > 0:
                try:
                    engine = AnalysisEngine(self.db)
                    engine.run_analysis(audit_run_id, persist=True)
                    rule_errors = dict(engine.last_rule_errors)
                    # Compute Health Score using DataLoader
                    report_data = ReportDataLoader.load(self.db, audit_run_id)
                    health_score = report_data.health_score
                except Exception as an_err:
                    analysis_error = str(an_err)
                    logger.exception(
                        "Automated analysis failed after crawl %s: %s",
                        audit_run_id,
                        an_err,
                    )

            # 3. Emit final progress update
            self.emit_event({
                "type": "progress",
                "request_id": request_id,
                "audit_run_id": audit_run_id,
                "crawled_count": crawl_result.stats.pages_crawled,
                "current_url": None,
                "status_code": None,
                "response_time_ms": None,
                "success": True,
            })

            final_status = "cancelled" if token.is_cancelled else crawl_result.status.value
            all_errors = list(crawl_result.errors)
            if analysis_error:
                all_errors.append(f"Automated analysis failed: {analysis_error}")
            elif rule_errors:
                failed_codes = ", ".join(sorted(rule_errors.keys()))
                all_errors.append(
                    f"Analysis completed with {len(rule_errors)} rule error(s): {failed_codes}"
                )

            # 4. Emit finished event
            self.emit_event({
                "type": "finished",
                "request_id": request_id,
                "audit_run_id": audit_run_id,
                "project_id": project_id,
                "status": final_status,
                "pages_crawled": crawl_result.stats.pages_crawled,
                "discovered_count": len(crawl_result.discovered_urls),
                "errors_count": len(all_errors),
                "errors": all_errors,
                "error_message": all_errors[0] if all_errors else None,
                "health_score": health_score,
                "analysis_failed": bool(analysis_error),
                "analysis_error": analysis_error,
                "rule_errors": rule_errors,
                "rule_errors_count": len(rule_errors),
            })

        except Exception as exc:
            logger.exception("Audit execution failed for project %s: %s", project_id, exc)
            self.emit_error(
                request_id,
                "AUDIT_FAILED",
                f"Audit failed: {exc}",
                audit_run_id=audit_run_id,
            )

        finally:
            with self._state_lock:
                if self._active_token is token:
                    self._active_token = None
                    self._active_audit_id = None
                    self._active_worker = None
                    self._active_request_id = None

    # -------------------------------------------------------------------------
    # Helper Utilities
    # -------------------------------------------------------------------------

    def _clear_preflight_state(
        self, token: CancellationToken, request_id: str
    ) -> None:
        """Safely clear active audit state if pre-flight setup fails before worker launch."""
        with self._state_lock:
            if self._active_token is token and self._active_request_id == request_id:
                self._active_token = None
                self._active_request_id = None
                self._active_worker = None
                self._active_audit_id = None

    def _resolve_or_create_project(self, project_id: str | None, seed_url: str) -> str:
        """Resolve an existing project or create one for the seed_url hostname."""
        assert self.db is not None
        project_repo = ProjectRepository(self.db)

        if project_id:
            proj = project_repo.get_project_by_id(project_id)
            if proj is not None:
                return proj.id
            raise ValueError(f"Specified project '{project_id}' does not exist.")

        # Derive domain from seed_url
        clean_seed = sanitize_seed_url(seed_url)
        parsed = urlparse(clean_seed)
        domain = parsed.hostname or clean_seed
        domain = domain.lower().strip()

        # Check existing projects for domain match (matching clean domains even if legacy projects have decorative symbols)
        decorative = " \t\r\n↗→▶►🔗🌐●•›»-*–—"
        existing_projects = project_repo.list_projects()
        for p in existing_projects:
            clean_p_domain = p.domain.lstrip(decorative).rstrip(decorative).lower()
            if p.domain == domain or clean_p_domain == domain:
                return p.id

        # Create new project profile
        new_project = project_repo.create_project(name=domain, domain=domain)
        return new_project.id

    def _cancel_and_wait_active_audit(self, timeout: float = 3.0) -> None:
        """Signal active cancellation token and wait for the worker thread to exit."""
        with self._state_lock:
            token = self._active_token
            worker = self._active_worker

        if token is not None:
            token.cancel()

        if worker is not None and worker.is_alive():
            worker.join(timeout=timeout)

    # -------------------------------------------------------------------------
    # Main Stdin Loop & EOF Handling
    # -------------------------------------------------------------------------

    def run_loop(self, input_stream: TextIO | None = None) -> None:
        """Read NDJSON commands from input_stream until EOF or shutdown is requested."""
        stream = input_stream if input_stream is not None else sys.stdin

        logger.info("Desktop bridge started (Protocol v%s)", PROTOCOL_VERSION)

        for line in stream:
            if self._stop_requested:
                break
            self.handle_command_line(line)

        # Stdin EOF reached or shutdown requested
        self.handle_eof()

    def handle_eof(self) -> None:
        """Handle EOF on stdin by cancelling active work and cleaning up resources."""
        with self._state_lock:
            if self._is_shutting_down:
                return
            self._is_shutting_down = True

        logger.info("Stdin EOF encountered: performing clean shutdown.")
        self._cancel_and_wait_active_audit(timeout=3.0)

        if self.db is not None:
            try:
                self.db.close()
            except Exception as exc:
                logger.warning("Error closing database during shutdown: %s", exc)

        logger.info("Desktop bridge shutdown complete.")

    def _handle_compare_audit_runs(self, request_id: str, cmd: dict[str, Any]) -> None:
        """Compare two persisted audit runs read-only and return structured diff telemetry."""
        if self.db is None:
            self.emit_error(
                request_id,
                "NOT_INITIALIZED",
                "Database not initialized. Call init first.",
            )
            return

        previous_run_id = cmd.get("previous_run_id")
        current_run_id = cmd.get("current_run_id")
        if not previous_run_id or not isinstance(previous_run_id, str) or not previous_run_id.strip():
            self.emit_error(request_id, "MISSING_FIELD", "Missing or invalid 'previous_run_id'.")
            return
        if not current_run_id or not isinstance(current_run_id, str) or not current_run_id.strip():
            self.emit_error(request_id, "MISSING_FIELD", "Missing or invalid 'current_run_id'.")
            return

        allow_cross_domain = bool(cmd.get("allow_cross_domain", False))
        try:
            comparison = compare_audit_runs(
                self.db,
                previous_run_id.strip(),
                current_run_id.strip(),
                allow_cross_domain=allow_cross_domain,
            )
            self.emit_ack(
                request_id,
                "compare_audit_runs",
                "ok",
                audit_run_id=current_run_id.strip(),
                data=comparison,
            )
        except ComparisonError as exc:
            self.emit_error(request_id, exc.code, exc.message)
        except Exception as exc:
            logger.exception("Failed to compare audit runs %s vs %s: %s", previous_run_id, current_run_id, exc)
            self.emit_error(request_id, "COMPARISON_FAILED", f"Comparison failed: {exc}")

    def _handle_export_comparison(self, request_id: str, cmd: dict[str, Any]) -> None:
        """Export a crawl comparison between two audit runs to JSON, CSV, or PDF."""
        if self.db is None:
            self.emit_error(
                request_id,
                "NOT_INITIALIZED",
                "Database not initialized. Call init first.",
            )
            return

        previous_run_id = cmd.get("previous_run_id")
        current_run_id = cmd.get("current_run_id")
        raw_format = cmd.get("format") or cmd.get("file_format") or "json"
        output_path = cmd.get("output_path")

        if not previous_run_id or not isinstance(previous_run_id, str) or not previous_run_id.strip():
            self.emit_error(request_id, "MISSING_FIELD", "Missing or invalid 'previous_run_id'.")
            return
        if not current_run_id or not isinstance(current_run_id, str) or not current_run_id.strip():
            self.emit_error(request_id, "MISSING_FIELD", "Missing or invalid 'current_run_id'.")
            return

        fmt = str(raw_format).strip().lower()
        if fmt not in ("json", "csv", "pdf"):
            self.emit_error(
                request_id,
                "INVALID_PARAMETER",
                f"Unsupported comparison export format '{raw_format}'. Expected json, csv, or pdf.",
            )
            return

        try:
            comparison = compare_audit_runs(
                self.db,
                previous_run_id.strip(),
                current_run_id.strip(),
                allow_cross_domain=bool(cmd.get("allow_cross_domain", False)),
            )
            out_file = export_comparison(
                comparison,
                fmt,
                output_path=output_path if isinstance(output_path, str) and output_path.strip() else None,
            )
            self.emit_ack(
                request_id,
                "export_comparison",
                "ok",
                audit_run_id=current_run_id.strip(),
                data={
                    "output_path": str(out_file),
                    "format": fmt,
                    "file_size_bytes": out_file.stat().st_size,
                },
            )
        except ComparisonError as exc:
            self.emit_error(request_id, exc.code, exc.message)
        except Exception as exc:
            logger.exception("Failed to export comparison %s vs %s (%s): %s", previous_run_id, current_run_id, fmt, exc)
            self.emit_error(request_id, "EXPORT_FAILED", f"Comparison export failed: {exc}")

    # -----------------------------------------------------------------------
    # Intelligence Suite Handlers (Phases 06-14)
    # -----------------------------------------------------------------------

    def _require_db(self, request_id: str) -> bool:
        if self.db is None:
            self.emit_error(request_id, "NOT_INITIALIZED", "Database not initialized. Call init first.")
            return False
        return True

    def _handle_discover_keywords(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        audit_run_id = str(cmd.get("audit_run_id") or "").strip()
        if not audit_run_id:
            self.emit_error(request_id, "MISSING_FIELD", "Missing 'audit_run_id'.")
            return
        try:
            from engine.intelligence import discover_keywords

            res = discover_keywords(
                self.db,
                audit_run_id,
                seed_keywords=cmd.get("seed_keywords") if isinstance(cmd.get("seed_keywords"), list) else None,
                country=cmd.get("country"),
                language=cmd.get("language"),
                max_keywords=int(cmd.get("max_keywords", 200)),
                persist=bool(cmd.get("persist", True)),
            )
            self.emit_ack(request_id, "discover_keywords", "ok", audit_run_id=audit_run_id, data=res)
        except Exception as exc:
            self.emit_error(request_id, "INTELLIGENCE_ERROR", f"Keyword discovery failed: {exc}")

    def _handle_list_keywords(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        audit_run_id = str(cmd.get("audit_run_id") or "").strip()
        if not audit_run_id:
            self.emit_error(request_id, "MISSING_FIELD", "Missing 'audit_run_id'.")
            return
        try:
            from engine.intelligence import list_keywords

            res = list_keywords(
                self.db,
                audit_run_id,
                search=cmd.get("search"),
                intent=cmd.get("intent"),
                origin=cmd.get("origin"),
                cluster=cmd.get("cluster"),
                cannibalized_only=bool(cmd.get("cannibalized_only", False)),
                limit=int(cmd.get("limit", 200)),
                offset=int(cmd.get("offset", 0)),
            )
            self.emit_ack(request_id, "list_keywords", "ok", audit_run_id=audit_run_id, data=res)
        except Exception as exc:
            self.emit_error(request_id, "INTELLIGENCE_ERROR", f"Listing keywords failed: {exc}")

    def _handle_export_keywords(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        audit_run_id = str(cmd.get("audit_run_id") or "").strip()
        if not audit_run_id:
            self.emit_error(request_id, "MISSING_FIELD", "Missing 'audit_run_id'.")
            return
        try:
            from engine.intelligence import export_keywords

            fmt = str(cmd.get("format") or "csv").strip().lower()
            out_file = export_keywords(self.db, audit_run_id, fmt=fmt, output_path=cmd.get("output_path"))
            self.emit_ack(
                request_id,
                "export_keywords",
                "ok",
                audit_run_id=audit_run_id,
                data={"output_path": str(out_file), "format": fmt, "file_size_bytes": out_file.stat().st_size},
            )
        except Exception as exc:
            self.emit_error(request_id, "EXPORT_FAILED", f"Keyword export failed: {exc}")

    def _handle_import_keyword_metrics(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        audit_run_id = str(cmd.get("audit_run_id") or "").strip()
        records = cmd.get("records")
        if not audit_run_id or not isinstance(records, list):
            self.emit_error(request_id, "INVALID_PARAMETER", "Provide 'audit_run_id' and list 'records'.")
            return
        try:
            from engine.intelligence import import_keyword_metrics

            res = import_keyword_metrics(
                self.db,
                audit_run_id,
                records,
                source=str(cmd.get("source") or "imported_csv"),
                country=cmd.get("country"),
                language=cmd.get("language"),
            )
            self.emit_ack(request_id, "import_keyword_metrics", "ok", audit_run_id=audit_run_id, data=res)
        except Exception as exc:
            self.emit_error(request_id, "INTELLIGENCE_ERROR", f"Keyword metrics import failed: {exc}")

    def _handle_import_serp_snapshots(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        project_id = str(cmd.get("project_id") or "").strip()
        snapshots = cmd.get("snapshots")
        if not project_id or not isinstance(snapshots, list):
            self.emit_error(request_id, "INVALID_PARAMETER", "Provide 'project_id' and list 'snapshots'.")
            return
        try:
            from engine.intelligence import import_serp_snapshots

            res = import_serp_snapshots(
                self.db,
                project_id,
                snapshots,
                audit_run_id=cmd.get("audit_run_id"),
                source=str(cmd.get("source") or "imported_serp"),
            )
            self.emit_ack(request_id, "import_serp_snapshots", "ok", data=res)
        except Exception as exc:
            self.emit_error(request_id, "INTELLIGENCE_ERROR", f"SERP import failed: {exc}")

    def _handle_analyze_serp(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        project_id = str(cmd.get("project_id") or "").strip()
        target_domain = str(cmd.get("target_domain") or "").strip()
        if not project_id or not target_domain:
            self.emit_error(request_id, "MISSING_FIELD", "Provide 'project_id' and 'target_domain'.")
            return
        try:
            from engine.intelligence import analyze_serp

            res = analyze_serp(self.db, project_id, target_domain, keyword=cmd.get("keyword"))
            self.emit_ack(request_id, "analyze_serp", "ok", data=res)
        except Exception as exc:
            self.emit_error(request_id, "INTELLIGENCE_ERROR", f"SERP analysis failed: {exc}")

    def _handle_compute_organic_visibility(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        audit_run_id = str(cmd.get("audit_run_id") or "").strip()
        target_domain = str(cmd.get("target_domain") or "").strip()
        if not audit_run_id or not target_domain:
            self.emit_error(request_id, "MISSING_FIELD", "Provide 'audit_run_id' and 'target_domain'.")
            return
        try:
            from engine.intelligence import compute_organic_visibility

            res = compute_organic_visibility(self.db, audit_run_id, target_domain)
            self.emit_ack(request_id, "compute_organic_visibility", "ok", audit_run_id=audit_run_id, data=res)
        except Exception as exc:
            self.emit_error(request_id, "INTELLIGENCE_ERROR", f"Visibility calculation failed: {exc}")

    def _handle_add_competitor(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        project_id = str(cmd.get("project_id") or "").strip()
        domain = str(cmd.get("domain") or "").strip()
        if not project_id or not domain:
            self.emit_error(request_id, "MISSING_FIELD", "Provide 'project_id' and 'domain'.")
            return
        try:
            from engine.intelligence import add_competitor

            res = add_competitor(
                self.db,
                project_id,
                domain,
                audit_run_id=cmd.get("audit_run_id"),
                source=str(cmd.get("source") or "manual"),
            )
            self.emit_ack(request_id, "add_competitor", "ok", data=res)
        except Exception as exc:
            self.emit_error(request_id, "INTELLIGENCE_ERROR", f"Add competitor failed: {exc}")

    def _handle_analyze_competitors(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        project_id = str(cmd.get("project_id") or "").strip()
        audit_run_id = str(cmd.get("audit_run_id") or "").strip()
        if not project_id or not audit_run_id:
            self.emit_error(request_id, "MISSING_FIELD", "Provide 'project_id' and 'audit_run_id'.")
            return
        try:
            from engine.intelligence import analyze_competitors

            res = analyze_competitors(self.db, project_id, audit_run_id)
            self.emit_ack(request_id, "analyze_competitors", "ok", audit_run_id=audit_run_id, data=res)
        except Exception as exc:
            self.emit_error(request_id, "INTELLIGENCE_ERROR", f"Competitor analysis failed: {exc}")

    def _handle_analyze_keyword_gap(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        project_id = str(cmd.get("project_id") or "").strip()
        audit_run_id = str(cmd.get("audit_run_id") or "").strip()
        if not project_id or not audit_run_id:
            self.emit_error(request_id, "MISSING_FIELD", "Provide 'project_id' and 'audit_run_id'.")
            return
        try:
            from engine.intelligence import analyze_keyword_gap

            res = analyze_keyword_gap(self.db, project_id, audit_run_id)
            self.emit_ack(request_id, "analyze_keyword_gap", "ok", audit_run_id=audit_run_id, data=res)
        except Exception as exc:
            self.emit_error(request_id, "INTELLIGENCE_ERROR", f"Keyword gap analysis failed: {exc}")

    def _handle_import_backlinks(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        project_id = str(cmd.get("project_id") or "").strip()
        records = cmd.get("records")
        if not project_id or not isinstance(records, list):
            self.emit_error(request_id, "INVALID_PARAMETER", "Provide 'project_id' and list 'records'.")
            return
        try:
            from engine.intelligence import import_backlinks

            res = import_backlinks(self.db, project_id, records, source=str(cmd.get("source") or "imported_dataset"))
            self.emit_ack(request_id, "import_backlinks", "ok", data=res)
        except Exception as exc:
            self.emit_error(request_id, "INTELLIGENCE_ERROR", f"Backlink import failed: {exc}")

    def _handle_analyze_backlinks(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        project_id = str(cmd.get("project_id") or "").strip()
        if not project_id:
            self.emit_error(request_id, "MISSING_FIELD", "Provide 'project_id'.")
            return
        try:
            from engine.intelligence import analyze_backlinks

            res = analyze_backlinks(self.db, project_id)
            self.emit_ack(request_id, "analyze_backlinks", "ok", data=res)
        except Exception as exc:
            self.emit_error(request_id, "INTELLIGENCE_ERROR", f"Backlink analysis failed: {exc}")

    def _handle_build_seo_strategy(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        audit_run_id = str(cmd.get("audit_run_id") or "").strip()
        if not audit_run_id:
            self.emit_error(request_id, "MISSING_FIELD", "Provide 'audit_run_id'.")
            return
        try:
            from engine.intelligence import build_seo_strategy

            res = build_seo_strategy(self.db, audit_run_id)
            self.emit_ack(request_id, "build_seo_strategy", "ok", audit_run_id=audit_run_id, data=res)
        except Exception as exc:
            self.emit_error(request_id, "INTELLIGENCE_ERROR", f"SEO strategy failed: {exc}")

    def _handle_optimize_page_content(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        audit_run_id = str(cmd.get("audit_run_id") or "").strip()
        page_id = cmd.get("page_id")
        if not audit_run_id or page_id is None:
            self.emit_error(request_id, "MISSING_FIELD", "Provide 'audit_run_id' and 'page_id'.")
            return
        try:
            from engine.intelligence import optimize_page_content

            res = optimize_page_content(
                self.db,
                audit_run_id,
                int(page_id),
                target_keyword=cmd.get("target_keyword"),
            )
            self.emit_ack(request_id, "optimize_page_content", "ok", audit_run_id=audit_run_id, data=res)
        except Exception as exc:
            self.emit_error(request_id, "INTELLIGENCE_ERROR", f"Content optimization failed: {exc}")

    def _handle_check_ollama_status(self, request_id: str, cmd: dict[str, Any]) -> None:
        from engine.intelligence import check_ollama_status

        res = check_ollama_status(base_url=str(cmd.get("base_url") or "http://localhost:11434"))
        self.emit_ack(request_id, "check_ollama_status", "ok", data=res)

    def _handle_extract_page_keywords(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        audit_run_id = str(cmd.get("audit_run_id") or "").strip()
        page_id = cmd.get("page_id")
        if not audit_run_id or page_id is None:
            self.emit_error(request_id, "MISSING_FIELD", "Provide 'audit_run_id' and 'page_id'.")
            return
        try:
            from engine.intelligence import extract_page_keywords

            res = extract_page_keywords(
                self.db,
                audit_run_id,
                int(page_id),
                max_keywords=int(cmd.get("max_keywords", 60)),
            )
            self.emit_ack(request_id, "extract_page_keywords", "ok", audit_run_id=audit_run_id, data=res)
        except Exception as exc:
            self.emit_error(request_id, "INTELLIGENCE_ERROR", f"Page keyword extraction failed: {exc}")

    # -------------------------------------------------------------------------
    # v2 Pro Suite Handlers
    # -------------------------------------------------------------------------

    def _handle_generate_xml_sitemap(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        audit_run_id = str(cmd.get("audit_run_id") or "").strip()
        if not audit_run_id:
            self.emit_error(request_id, "MISSING_FIELD", "Missing 'audit_run_id'.")
            return
        try:
            from engine.export.sitemap_generator import generate_xml_sitemap

            res = generate_xml_sitemap(
                self.db,
                audit_run_id,
                output_dir=cmd.get("output_dir"),
                only_indexable=bool(cmd.get("only_indexable", True)),
                only_canonical=bool(cmd.get("only_canonical", True)),
                include_lastmod=bool(cmd.get("include_lastmod", True)),
                include_priority=bool(cmd.get("include_priority", True)),
                changefreq=cmd.get("changefreq", "weekly"),
            )
            self.emit_ack(request_id, "generate_xml_sitemap", "ok", audit_run_id=audit_run_id, data=res.to_dict())
        except Exception as exc:
            self.emit_error(request_id, "SITEMAP_ERROR", f"XML sitemap generation failed: {exc}")

    def _handle_detect_near_duplicates(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        audit_run_id = str(cmd.get("audit_run_id") or "").strip()
        if not audit_run_id:
            self.emit_error(request_id, "MISSING_FIELD", "Missing 'audit_run_id'.")
            return
        try:
            from engine.intelligence.near_duplicate import detect_near_duplicates_for_audit

            res = detect_near_duplicates_for_audit(
                self.db,
                audit_run_id,
                min_similarity=float(cmd.get("min_similarity", 85.0)),
            )
            self.emit_ack(request_id, "detect_near_duplicates", "ok", audit_run_id=audit_run_id, data=res)
        except Exception as exc:
            self.emit_error(request_id, "NEAR_DUP_ERROR", f"Near duplicate detection failed: {exc}")

    def _handle_compute_segmentation(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        audit_run_id = str(cmd.get("audit_run_id") or "").strip()
        if not audit_run_id:
            self.emit_error(request_id, "MISSING_FIELD", "Missing 'audit_run_id'.")
            return
        try:
            from engine.intelligence.segmentation import compute_segmentation_report

            res = compute_segmentation_report(
                self.db,
                audit_run_id,
                segments=cmd.get("segments"),
            )
            self.emit_ack(request_id, "compute_segmentation", "ok", audit_run_id=audit_run_id, data=res)
        except Exception as exc:
            self.emit_error(request_id, "SEGMENT_ERROR", f"Segmentation failed: {exc}")

    def _handle_analyze_semantic_clusters(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        audit_run_id = str(cmd.get("audit_run_id") or "").strip()
        if not audit_run_id:
            self.emit_error(request_id, "MISSING_FIELD", "Missing 'audit_run_id'.")
            return
        try:
            from engine.intelligence.semantic_clustering import (
                analyze_semantic_clustering_for_audit,
            )

            res = analyze_semantic_clustering_for_audit(
                self.db,
                audit_run_id,
                min_similarity=float(cmd.get("min_similarity", 0.35)),
            )
            self.emit_ack(request_id, "analyze_semantic_clusters", "ok", audit_run_id=audit_run_id, data=res)
        except Exception as exc:
            self.emit_error(request_id, "SEMANTIC_ERROR", f"Semantic clustering failed: {exc}")

    def _handle_audit_spelling(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        audit_run_id = str(cmd.get("audit_run_id") or "").strip()
        if not audit_run_id:
            self.emit_error(request_id, "MISSING_FIELD", "Missing 'audit_run_id'.")
            return
        try:
            from engine.intelligence.spelling_grammar import audit_spelling_for_run

            res = audit_spelling_for_run(
                self.db,
                audit_run_id,
                languagetool_endpoint=cmd.get("languagetool_endpoint"),
                language=str(cmd.get("language") or "auto"),
            )
            self.emit_ack(request_id, "audit_spelling", "ok", audit_run_id=audit_run_id, data=res)
        except Exception as exc:
            self.emit_error(request_id, "SPELLING_ERROR", f"Spelling audit failed: {exc}")

    def _handle_export_looker_dataset(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        audit_run_id = str(cmd.get("audit_run_id") or "").strip()
        if not audit_run_id:
            self.emit_error(request_id, "MISSING_FIELD", "Missing 'audit_run_id'.")
            return
        try:
            from engine.export.looker_export import export_looker_dataset

            res = export_looker_dataset(
                self.db,
                audit_run_id,
                fmt=str(cmd.get("format") or "csv"),
                output_dir=cmd.get("output_dir"),
            )
            self.emit_ack(request_id, "export_looker_dataset", "ok", audit_run_id=audit_run_id, data=res)
        except Exception as exc:
            self.emit_error(request_id, "LOOKER_EXPORT_ERROR", f"Looker export failed: {exc}")

    def _handle_run_custom_extraction(self, request_id: str, cmd: dict[str, Any]) -> None:
        try:
            from engine.crawler.custom_extraction import extract_from_pages

            pages = cmd.get("pages") or []
            rules = cmd.get("rules") or []
            res = extract_from_pages(pages, rules)
            self.emit_ack(request_id, "run_custom_extraction", "ok", data=res)
        except Exception as exc:
            self.emit_error(request_id, "EXTRACTION_ERROR", f"Custom extraction failed: {exc}")

    def _handle_execute_custom_js(self, request_id: str, cmd: dict[str, Any]) -> None:
        url = str(cmd.get("url") or "").strip()
        script = str(cmd.get("script") or "")
        if not url:
            self.emit_error(request_id, "MISSING_FIELD", "Missing 'url'.")
            return
        from engine.crawler.js_renderer import execute_custom_js

        res = execute_custom_js(url, script)
        self.emit_ack(request_id, "execute_custom_js", "ok", data=res)

    def _handle_list_schedules(self, request_id: str, _cmd: dict[str, Any]) -> None:
        from engine.automation.scheduler import CrawlScheduler

        self.emit_ack(request_id, "list_schedules", "ok", data={"schedules": CrawlScheduler().list_schedules()})

    def _handle_add_schedule(self, request_id: str, cmd: dict[str, Any]) -> None:
        url = str(cmd.get("url") or "").strip()
        if not url:
            self.emit_error(request_id, "MISSING_FIELD", "Missing 'url'.")
            return
        try:
            from engine.automation.scheduler import CrawlScheduler

            item = CrawlScheduler().add_schedule(
                url=url,
                frequency=str(cmd.get("frequency") or "weekly"),
                name=cmd.get("name"),
                max_pages=int(cmd.get("max_pages", 5000)),
                render_js=bool(cmd.get("render_js", False)),
                notify_email=cmd.get("notify_email"),
                webhook_url=cmd.get("webhook_url"),
            )
            self.emit_ack(request_id, "add_schedule", "ok", data={"schedule": item})
        except Exception as exc:
            self.emit_error(request_id, "SCHEDULE_ERROR", f"Failed to add schedule: {exc}")

    def _handle_remove_schedule(self, request_id: str, cmd: dict[str, Any]) -> None:
        from engine.automation.scheduler import CrawlScheduler

        ok = CrawlScheduler().remove_schedule(str(cmd.get("schedule_id") or ""))
        self.emit_ack(request_id, "remove_schedule", "ok", data={"removed": ok})

    def _handle_toggle_schedule(self, request_id: str, cmd: dict[str, Any]) -> None:
        from engine.automation.scheduler import CrawlScheduler

        updated = CrawlScheduler().toggle_schedule(
            str(cmd.get("schedule_id") or ""), bool(cmd.get("enabled", True))
        )
        self.emit_ack(request_id, "toggle_schedule", "ok", data={"schedule": updated})

    def _handle_get_integrations_settings(self, request_id: str, _cmd: dict[str, Any]) -> None:
        from engine.integrations.settings_store import SettingsStore

        self.emit_ack(request_id, "get_integrations_settings", "ok", data=SettingsStore().load_masked())

    def _handle_save_integrations_settings(self, request_id: str, cmd: dict[str, Any]) -> None:
        from engine.integrations.settings_store import SettingsStore

        patch = cmd.get("settings") or {}
        masked = SettingsStore().update(patch if isinstance(patch, dict) else {})
        self.emit_ack(request_id, "save_integrations_settings", "ok", data=masked)

    def _handle_disconnect_google(self, request_id: str, _cmd: dict[str, Any]) -> None:
        from engine.integrations.settings_store import SettingsStore

        self.emit_ack(request_id, "disconnect_google", "ok", data=SettingsStore().disconnect_google())

    def _handle_ai_provider_status(self, request_id: str, _cmd: dict[str, Any]) -> None:
        from engine.integrations.ai_providers import list_provider_statuses
        from engine.integrations.settings_store import SettingsStore

        raw = SettingsStore().load_raw()
        self.emit_ack(request_id, "ai_provider_status", "ok", data=list_provider_statuses(raw.get("ai", {})))

    def _handle_ai_generate(self, request_id: str, cmd: dict[str, Any]) -> None:
        from engine.integrations.ai_providers import generate_ai_response
        from engine.integrations.settings_store import SettingsStore

        raw = SettingsStore().load_raw()
        res = generate_ai_response(
            str(cmd.get("prompt") or ""),
            raw.get("ai", {}),
            provider=cmd.get("provider"),
        )
        self.emit_ack(request_id, "ai_generate", "ok", data=res)

    def _handle_google_status(self, request_id: str, _cmd: dict[str, Any]) -> None:
        from engine.integrations.google_connectors import get_google_connection_status
        from engine.integrations.settings_store import SettingsStore

        raw = SettingsStore().load_raw()
        self.emit_ack(
            request_id,
            "google_status",
            "ok",
            data=get_google_connection_status(raw.get("google", {})),
        )

    def _handle_google_pagespeed(self, request_id: str, cmd: dict[str, Any]) -> None:
        from engine.integrations.google_connectors import fetch_pagespeed_insights
        from engine.integrations.settings_store import SettingsStore

        raw = SettingsStore().load_raw()
        api_key = raw.get("google", {}).get("pagespeed_api_key") or None
        res = fetch_pagespeed_insights(
            str(cmd.get("url") or ""),
            strategy=str(cmd.get("strategy") or "mobile"),
            api_key=api_key,
        )
        self.emit_ack(request_id, "google_pagespeed", "ok", data=res)

    def _handle_google_gsc_query(self, request_id: str, cmd: dict[str, Any]) -> None:
        from engine.integrations.google_connectors import fetch_search_console_performance
        from engine.integrations.settings_store import SettingsStore

        raw = SettingsStore().load_raw()
        res = fetch_search_console_performance(
            raw.get("google", {}),
            start_date=str(cmd.get("start_date") or "2026-11-01"),
            end_date=str(cmd.get("end_date") or "2026-12-01"),
        )
        self.emit_ack(request_id, "google_gsc_query", "ok", data=res)

    def _handle_google_ga4_query(self, request_id: str, cmd: dict[str, Any]) -> None:
        from engine.integrations.google_connectors import fetch_ga4_page_metrics
        from engine.integrations.settings_store import SettingsStore

        raw = SettingsStore().load_raw()
        res = fetch_ga4_page_metrics(raw.get("google", {}))
        self.emit_ack(request_id, "google_ga4_query", "ok", data=res)

    def _handle_send_notification_test(self, request_id: str, cmd: dict[str, Any]) -> None:
        from engine.automation.notifications import (
            send_email_notification,
            send_webhook_notification,
        )
        from engine.integrations.settings_store import SettingsStore

        cfg = SettingsStore().load_raw().get("notifications", {})
        channel = str(cmd.get("channel") or "webhook").lower()
        if channel == "email":
            res = send_email_notification(
                smtp_host=str(cfg.get("smtp_host") or ""),
                smtp_port=int(cfg.get("smtp_port") or 587),
                username=str(cfg.get("smtp_username") or ""),
                password=str(cfg.get("smtp_password") or ""),
                from_email=str(cfg.get("from_email") or ""),
                to_email=str(cfg.get("to_email") or ""),
                subject="SEO TOP AUDIT v2 — Test Notification",
                body_text="Your email notification integration is configured and working.",
                use_tls=bool(cfg.get("use_tls", True)),
            )
        else:
            res = send_webhook_notification(
                str(cfg.get("webhook_url") or ""),
                {"event": "test", "app": "SEO TOP AUDIT v2", "message": "Webhook test successful."},
            )
        self.emit_ack(request_id, "send_notification_test", "ok", data=res)

    def _handle_get_sitebulb_parity_diagnostics(self, request_id: str, cmd: dict[str, Any]) -> None:
        if not self._require_db(request_id):
            return
        audit_run_id = str(cmd.get("audit_run_id") or "").strip()
        if not audit_run_id:
            self.emit_error(request_id, "MISSING_FIELD", "Missing 'audit_run_id'.")
            return
        try:
            arts = SiteArtifactRepository(self.db).list_artifacts(audit_run_id)
            rendering = next((a for a in arts if a.artifact_type == "rendering_info"), None)
            parsed = rendering.parsed if (rendering and isinstance(rendering.parsed, dict)) else {}
            sd = parsed.get("site_diagnostics") if isinstance(parsed.get("site_diagnostics"), dict) else {}
            parity = sd.get("sitebulb_parity")
            self.emit_ack(
                request_id,
                "get_sitebulb_parity_diagnostics",
                "ok",
                audit_run_id=audit_run_id,
                data={"available": bool(parity), "parity": parity or None},
            )
        except Exception as exc:
            self.emit_error(request_id, "PARITY_DIAG_ERROR", f"Failed to load parity diagnostics: {exc}")


def crawl_config_default_ua() -> str:
    """Return default User-Agent string from crawler module."""
    from engine.crawler.http_client import DEFAULT_USER_AGENT
    return DEFAULT_USER_AGENT


def main() -> None:
    """CLI entry point for running the bridge as a standalone process."""
    # Ensure Windows console uses UTF-8 without buffering issues
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    bridge = DesktopBridge()
    bridge.run_loop(sys.stdin)


if __name__ == "__main__":
    main()
