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
from typing import Any, TextIO
from urllib.parse import urlparse

from engine.analyzer.engine import AnalysisEngine
from engine.audit.coordinator import run_audit
from engine.crawler.crawler import CancellationToken, CrawlConfig
from engine.reports.data_loader import ReportDataLoader
from engine.reports.models import ReportType
from engine.reports.service import generate_client_report, generate_developer_report
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.repositories import AuditRunRepository, ProjectRepository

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

        self.emit_ack(request_id, "get_system_status", "ok", data=status_data)

    def _handle_start_audit(self, request_id: str, cmd: dict[str, Any]) -> None:
        """Start a new crawl and analysis in a background worker thread."""
        if self.db is None:
            self.emit_error(
                request_id,
                "NOT_INITIALIZED",
                "Database not initialized. Call init first.",
            )
            return

        seed_url = cmd.get("seed_url")
        if not seed_url or not isinstance(seed_url, str):
            self.emit_error(request_id, "MISSING_FIELD", "Missing or invalid 'seed_url'.")
            return

        with self._state_lock:
            if self._active_worker is not None and self._active_worker.is_alive():
                self.emit_error(
                    request_id,
                    "ALREADY_RUNNING",
                    f"An audit is already actively running: '{self._active_audit_id}'.",
                    audit_run_id=self._active_audit_id,
                )
                return

            cancellation_token = CancellationToken()
            self._active_token = cancellation_token
            self._active_request_id = request_id
            self._active_audit_id = None

        # Build CrawlConfig from optional configuration overrides
        raw_config = cmd.get("config") or {}
        try:
            crawl_config = CrawlConfig(
                seed_url=seed_url,
                max_pages=int(raw_config.get("max_pages", 100)),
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
                self.emit_ack(
                    request_id,
                    "run_analysis",
                    "completed",
                    audit_run_id=audit_run_id,
                    data={"issues_count": len(issues)},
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

        self.emit_ack(request_id, "generate_report", "generating", audit_run_id=audit_run_id)

        def _worker() -> None:
            try:
                assert self.db is not None
                r_type = ReportType(str(raw_type).lower())
                if r_type == ReportType.CLIENT:
                    result = generate_client_report(
                        self.db, audit_run_id, output_path=output_path
                    )
                else:
                    result = generate_developer_report(
                        self.db, audit_run_id, output_path=output_path
                    )

                self.emit_event({
                    "type": "report_generated",
                    "request_id": request_id,
                    "audit_run_id": audit_run_id,
                    "report_type": r_type.value,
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
            if not token.is_cancelled and crawl_result.pages:
                try:
                    engine = AnalysisEngine(self.db)
                    engine.run_analysis(audit_run_id, persist=True)
                    # Compute Health Score using DataLoader
                    report_data = ReportDataLoader.load(self.db, audit_run_id)
                    health_score = report_data.health_score
                except Exception as an_err:
                    logger.warning(
                        "Automated analysis failed after crawl %s: %s",
                        audit_run_id,
                        an_err,
                    )

            # 3. Emit final progress update
            self.emit_event({
                "type": "progress",
                "request_id": request_id,
                "audit_run_id": audit_run_id,
                "crawled_count": len(crawl_result.pages),
                "current_url": None,
                "status_code": None,
                "response_time_ms": None,
                "success": True,
            })

            final_status = "cancelled" if token.is_cancelled else crawl_result.status.value

            # 4. Emit finished event
            self.emit_event({
                "type": "finished",
                "request_id": request_id,
                "audit_run_id": audit_run_id,
                "status": final_status,
                "pages_crawled": len(crawl_result.pages),
                "discovered_count": len(crawl_result.discovered_urls),
                "errors_count": len(crawl_result.errors),
                "health_score": health_score,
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
        parsed = urlparse(seed_url)
        domain = parsed.hostname or seed_url
        domain = domain.lower().strip()

        # Check existing projects for domain match
        existing_projects = project_repo.list_projects()
        for p in existing_projects:
            if p.domain == domain:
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
