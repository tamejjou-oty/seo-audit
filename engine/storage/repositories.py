"""Data access repositories for Project and AuditRun entities.

Provides typed, transaction-safe CRUD and query operations adhering
to database foreign keys, constraints, and JSON schemas.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Generator, Sequence

from engine.crawler.crawler import CrawlConfig, CrawlStats
from engine.storage.database import DatabaseManager
from engine.storage.models import (
    AuditRun,
    AuditStatus,
    CrawlQueueRecord,
    CrawlQueueStatus,
    IssueRecord,
    LinkRecord,
    PageRecord,
    PageSeoMetadata,
    Project,
    SiteArtifactRecord,
    SubresourceRecord,
    is_eligible_subresource_url,
)


class CompletedAuditProtectedError(ValueError):
    """Raised when attempting to modify or delete a completed historical audit without explicit override."""


def _now_utc_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class _RepositoryBase:
    """Shared database/connection abstraction for repositories."""

    def __init__(self, db_or_conn: DatabaseManager | sqlite3.Connection) -> None:
        self._target = db_or_conn

    @contextmanager
    def _read_conn(self) -> Generator[sqlite3.Connection, None, None]:
        """Provide a connection for read operations."""
        if isinstance(self._target, sqlite3.Connection):
            yield self._target
        else:
            with self._target.get_connection() as conn:
                yield conn

    @contextmanager
    def _write_conn(self) -> Generator[sqlite3.Connection, None, None]:
        """Provide a connection with transaction management for write operations."""
        if isinstance(self._target, sqlite3.Connection):
            yield self._target
        else:
            with self._target.transaction() as conn:
                yield conn


class ProjectRepository(_RepositoryBase):
    """Repository managing Project lifecycle and queries."""

    def create_project(
        self,
        name: str,
        domain: str,
        *,
        settings: dict[str, Any] | None = None,
        project_id: str | None = None,
    ) -> Project:
        """Create and persist a new project profile.

        Raises:
            ValueError: If name or domain are empty or invalid.
        """
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Project name cannot be empty")

        clean_domain = domain.strip().lower()
        if not clean_domain:
            raise ValueError("Project domain cannot be empty")

        pid = str(uuid.UUID(project_id)) if project_id else str(uuid.uuid4())
        now = _now_utc_iso()
        settings_dict = settings or {}
        settings_json = json.dumps(settings_dict)

        sql = """
        INSERT INTO projects (id, name, domain, created_at, updated_at, settings_json)
        VALUES (?, ?, ?, ?, ?, ?);
        """

        with self._write_conn() as conn:
            conn.execute(sql, (pid, clean_name, clean_domain, now, now, settings_json))

        return Project(
            id=pid,
            name=clean_name,
            domain=clean_domain,
            created_at=now,
            updated_at=now,
            settings=settings_dict,
        )

    def get_project_by_id(self, project_id: str) -> Project | None:
        """Fetch project by ID or return None if not found."""
        sql = "SELECT * FROM projects WHERE id = ?;"
        with self._read_conn() as conn:
            row = conn.execute(sql, (project_id,)).fetchone()
            if row is None:
                return None
            return Project.from_row(row)

    def list_projects(
        self,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[Project]:
        """List projects ordered by created_at descending."""
        if limit is not None:
            sql = "SELECT * FROM projects ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?;"
            params: tuple[Any, ...] = (max(0, limit), max(0, offset))
        else:
            sql = "SELECT * FROM projects ORDER BY created_at DESC, rowid DESC;"
            params = ()

        with self._read_conn() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [Project.from_row(r) for r in rows]

    def update_project(
        self,
        project_id: str,
        *,
        name: str | None = None,
        domain: str | None = None,
        settings: dict[str, Any] | None = None,
    ) -> Project | None:
        """Update existing project fields. Returns updated Project or None if not found.

        Raises:
            ValueError: If provided name or domain are empty strings.
        """
        existing = self.get_project_by_id(project_id)
        if existing is None:
            return None

        new_name = existing.name
        if name is not None:
            clean_name = name.strip()
            if not clean_name:
                raise ValueError("Project name cannot be empty")
            new_name = clean_name

        new_domain = existing.domain
        if domain is not None:
            clean_domain = domain.strip().lower()
            if not clean_domain:
                raise ValueError("Project domain cannot be empty")
            new_domain = clean_domain

        new_settings = settings if settings is not None else existing.settings
        now = _now_utc_iso()
        settings_json = json.dumps(new_settings)

        sql = """
        UPDATE projects
        SET name = ?, domain = ?, updated_at = ?, settings_json = ?
        WHERE id = ?;
        """

        with self._write_conn() as conn:
            conn.execute(sql, (new_name, new_domain, now, settings_json, project_id))

        return Project(
            id=project_id,
            name=new_name,
            domain=new_domain,
            created_at=existing.created_at,
            updated_at=now,
            settings=new_settings,
        )

    def delete_project(
        self,
        project_id: str,
        *,
        allow_delete_completed: bool = False,
    ) -> bool:
        """Delete project and cascade delete all its audit runs.

        By default, protects projects that contain completed historical audits
        unless ``allow_delete_completed=True`` is explicitly passed.

        Returns:
            True if project existed and was deleted, False otherwise.
        """
        clean_id = project_id.strip()
        if not clean_id:
            return False

        with self._write_conn() as conn:
            if not allow_delete_completed:
                completed_row = conn.execute(
                    "SELECT COUNT(*) FROM audit_runs WHERE project_id = ? AND status = ?;",
                    (clean_id, AuditStatus.COMPLETED.value),
                ).fetchone()
                if completed_row and int(completed_row[0]) > 0:
                    raise CompletedAuditProtectedError(
                        f"Project '{clean_id}' contains {int(completed_row[0])} completed "
                        "historical audit(s). Pass allow_delete_completed=True to delete."
                    )
            cursor = conn.execute("DELETE FROM projects WHERE id = ?;", (clean_id,))
            return cursor.rowcount > 0


class AuditRunRepository(_RepositoryBase):
    """Repository managing AuditRun lifecycle, status updates, and queries."""

    METADATA_COLUMNS: str = (
        "id, project_id, seed_url, status, started_at, completed_at, "
        "config_json, stats_json, errors_json, '[]' AS discovered_urls_json, "
        "COALESCE(json_array_length(CASE WHEN discovered_urls_json IS NOT NULL AND json_valid(discovered_urls_json) THEN discovered_urls_json ELSE '[]' END), 0) AS discovered_urls_count"
    )

    FULL_COLUMNS: str = (
        "id, project_id, seed_url, status, started_at, completed_at, "
        "config_json, stats_json, errors_json, discovered_urls_json, "
        "COALESCE(json_array_length(CASE WHEN discovered_urls_json IS NOT NULL AND json_valid(discovered_urls_json) THEN discovered_urls_json ELSE '[]' END), 0) AS discovered_urls_count"
    )

    def create_audit_run(
        self,
        project_id: str,
        seed_url: str,
        config: CrawlConfig | dict[str, Any],
        *,
        audit_run_id: str | None = None,
    ) -> AuditRun:
        """Create and persist an audit run in 'pending' status.

        Raises:
            ValueError: If project_id or seed_url are empty.
            sqlite3.IntegrityError: If project_id does not reference an existing project.
        """
        clean_project_id = project_id.strip()
        if not clean_project_id:
            raise ValueError("project_id cannot be empty")

        clean_seed_url = seed_url.strip()
        if not clean_seed_url:
            raise ValueError("seed_url cannot be empty")

        aid = str(uuid.UUID(audit_run_id)) if audit_run_id else str(uuid.uuid4())
        now = _now_utc_iso()

        config_data = asdict(config) if isinstance(config, CrawlConfig) else dict(config)
        config_json = json.dumps(config_data)
        stats_json = json.dumps({})
        errors_json = json.dumps([])
        disc_urls_json = json.dumps([])

        sql = """
        INSERT INTO audit_runs (
            id, project_id, seed_url, status, started_at, completed_at,
            config_json, stats_json, errors_json, discovered_urls_json
        ) VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?);
        """

        with self._write_conn() as conn:
            conn.execute(
                sql,
                (
                    aid,
                    clean_project_id,
                    clean_seed_url,
                    AuditStatus.PENDING.value,
                    now,
                    config_json,
                    stats_json,
                    errors_json,
                    disc_urls_json,
                ),
            )

        return AuditRun(
            id=aid,
            project_id=clean_project_id,
            seed_url=clean_seed_url,
            status=AuditStatus.PENDING,
            started_at=now,
            completed_at=None,
            config=config,
            stats=CrawlStats(),
            errors=[],
            discovered_urls=[],
        )

    def get_audit_run_by_id(
        self,
        audit_run_id: str,
        *,
        include_discovered_urls: bool = True,
    ) -> AuditRun | None:
        """Fetch audit run by ID or return None if not found.

        Args:
            audit_run_id: Unique UUID string of the audit run.
            include_discovered_urls: When True (default), retrieves discovered_urls from SQLite.
                For audits <= 1,000 URLs and legacy audits, this contains the complete collection.
                For new large audits (> 1,000 URLs), this contains a deterministic bounded sample
                of the first 1,000 sorted URLs (run.is_discovered_urls_complete == False),
                while run.total_discovered_urls provides the authoritative exact count.
                When False, leaves discovered_urls empty to eliminate JSON deserialization.
        """
        cols = self.FULL_COLUMNS if include_discovered_urls else self.METADATA_COLUMNS
        sql = f"SELECT {cols} FROM audit_runs WHERE id = ?;"
        with self._read_conn() as conn:
            row = conn.execute(sql, (audit_run_id,)).fetchone()
            if row is None:
                return None
            return AuditRun.from_row(row, include_discovered_urls=include_discovered_urls)

    def list_audit_runs_for_project(
        self,
        project_id: str,
        *,
        limit: int | None = None,
        offset: int = 0,
        include_discovered_urls: bool = False,
    ) -> list[AuditRun]:
        """List audit runs for a given project ordered by started_at descending.

        Args:
            project_id: ID of the parent project.
            limit: Maximum records to return, or None for unlimited.
            offset: Number of records to skip.
            include_discovered_urls: When False (default), selects metadata columns and avoids
                loading discovered_urls_json into memory. Discovered URL counts are computed
                authoritatively via stats or SQL json_array_length without string materialization.
        """
        cols = self.FULL_COLUMNS if include_discovered_urls else self.METADATA_COLUMNS
        if limit is not None:
            sql = f"""
            SELECT {cols} FROM audit_runs
            WHERE project_id = ?
            ORDER BY started_at DESC, rowid DESC
            LIMIT ? OFFSET ?;
            """
            params: tuple[Any, ...] = (project_id, max(0, limit), max(0, offset))
        else:
            sql = f"""
            SELECT {cols} FROM audit_runs
            WHERE project_id = ?
            ORDER BY started_at DESC, rowid DESC;
            """
            params = (project_id,)

        with self._read_conn() as conn:
            rows = conn.execute(sql, params).fetchall()
            if limit is None and offset > 0:
                rows = rows[offset:]
            return [
                AuditRun.from_row(r, include_discovered_urls=include_discovered_urls)
                for r in rows
            ]

    def list_all_audit_runs(
        self,
        *,
        limit: int | None = None,
        offset: int = 0,
        include_discovered_urls: bool = False,
    ) -> list[AuditRun]:
        """List all audit runs across all projects ordered by started_at descending.

        Args:
            limit: Maximum records to return, or None for unlimited.
            offset: Number of records to skip.
            include_discovered_urls: When False (default), selects metadata columns without
                deserializing discovered_urls_json. Exact counts remain authoritative.
        """
        cols = self.FULL_COLUMNS if include_discovered_urls else self.METADATA_COLUMNS
        if limit is not None:
            sql = f"""
            SELECT {cols} FROM audit_runs
            ORDER BY started_at DESC, rowid DESC
            LIMIT ? OFFSET ?;
            """
            params: tuple[Any, ...] = (max(0, limit), max(0, offset))
        else:
            sql = f"""
            SELECT {cols} FROM audit_runs
            ORDER BY started_at DESC, rowid DESC;
            """
            params = ()

        with self._read_conn() as conn:
            rows = conn.execute(sql, params).fetchall()
            if limit is None and offset > 0:
                rows = rows[offset:]
            return [
                AuditRun.from_row(r, include_discovered_urls=include_discovered_urls)
                for r in rows
            ]

    def count_audit_runs(self, project_id: str | None = None) -> int:
        """Count total audit runs, optionally filtered by project_id."""
        clean_project_id = project_id.strip() if project_id else None
        if clean_project_id:
            sql = "SELECT COUNT(*) FROM audit_runs WHERE project_id = ?;"
            params: tuple[Any, ...] = (clean_project_id,)
        else:
            sql = "SELECT COUNT(*) FROM audit_runs;"
            params = ()

        with self._read_conn() as conn:
            row = conn.execute(sql, params).fetchone()
            return int(row[0]) if row else 0

    def update_status(
        self,
        audit_run_id: str,
        status: AuditStatus | str,
        *,
        allow_modify_completed: bool = False,
    ) -> bool:
        """Update audit run status. Returns True if updated, False if run not found.

        Raises:
            ValueError: If status is not a recognized AuditStatus.
            CompletedAuditProtectedError: If attempting to change a completed audit
                without ``allow_modify_completed=True``.
        """
        audit_status = status if isinstance(status, AuditStatus) else AuditStatus.from_str(status)

        with self._write_conn() as conn:
            if not allow_modify_completed:
                existing = conn.execute(
                    "SELECT status FROM audit_runs WHERE id = ?;", (audit_run_id,)
                ).fetchone()
                if existing and existing["status"] == AuditStatus.COMPLETED.value:
                    raise CompletedAuditProtectedError(
                        f"Audit run '{audit_run_id}' is completed and protected from modification."
                    )
            cursor = conn.execute(
                "UPDATE audit_runs SET status = ? WHERE id = ?;",
                (audit_status.value, audit_run_id),
            )
            return cursor.rowcount > 0

    def update_completion(
        self,
        audit_run_id: str,
        status: AuditStatus | str,
        *,
        completed_at: str | None = None,
        stats: CrawlStats | dict[str, Any] | None = None,
        errors: list[str] | None = None,
        discovered_urls: Sequence[str] | set[str] | None = None,
        max_stored_discovered_urls: int | None = 1000,
        allow_modify_completed: bool = False,
    ) -> bool:
        """Update audit run upon crawl finalization (completion, limit, cancel, or failure).

        Returns:
            True if audit run was found and updated, False otherwise.
        """
        audit_status = status if isinstance(status, AuditStatus) else AuditStatus.from_str(status)
        finished_at = completed_at or _now_utc_iso()

        raw_discovered = list(discovered_urls or [])
        supplied_urls_count = len(raw_discovered)

        # 1. Determine authoritative total discovered count
        stats_data = asdict(stats) if isinstance(stats, CrawlStats) else dict(stats or {})
        existing_stats_urls = stats_data.get("urls_discovered")
        try:
            parsed_stats_urls = max(0, int(existing_stats_urls or 0))
        except (ValueError, TypeError):
            parsed_stats_urls = 0

        authoritative_total = max(parsed_stats_urls, supplied_urls_count)
        stats_data["urls_discovered"] = authoritative_total

        # 2. Persisted SQLite JSON storage (bounded to max_stored_discovered_urls if set)
        disc_list = sorted(raw_discovered)
        if max_stored_discovered_urls is not None and len(disc_list) > max_stored_discovered_urls:
            stored_disc_urls = disc_list[:max_stored_discovered_urls]
        else:
            stored_disc_urls = disc_list
        disc_json = json.dumps(stored_disc_urls)
        stored_count = len(stored_disc_urls)

        # 3. Completeness / sampling determination:
        # A stored collection is sampled/incomplete if fewer URLs were stored than the authoritative total.
        is_sampled = (stored_count < authoritative_total) if authoritative_total > 0 else False
        is_complete = not is_sampled

        stats_data["discovered_urls_sampled"] = is_sampled
        stats_data["discovered_urls_complete"] = is_complete
        stats_data["discovered_urls_sample_limit"] = (
            max_stored_discovered_urls if is_sampled else None
        )
        stats_json = json.dumps(stats_data)

        errors_list = list(errors or [])
        errors_json = json.dumps(errors_list)

        sql = """
        UPDATE audit_runs
        SET status = ?, completed_at = ?, stats_json = ?, errors_json = ?,
            discovered_urls_json = ?
        WHERE id = ?;
        """

        with self._write_conn() as conn:
            if not allow_modify_completed:
                existing = conn.execute(
                    "SELECT status FROM audit_runs WHERE id = ?;", (audit_run_id,)
                ).fetchone()
                if existing and existing["status"] == AuditStatus.COMPLETED.value:
                    raise CompletedAuditProtectedError(
                        f"Audit run '{audit_run_id}' is completed and protected from modification."
                    )
            cursor = conn.execute(
                sql,
                (
                    audit_status.value,
                    finished_at,
                    stats_json,
                    errors_json,
                    disc_json,
                    audit_run_id,
                ),
            )
            return cursor.rowcount > 0

    def mark_orphaned_as_interrupted(self) -> int:
        """Mark any audit runs currently stuck in 'running' status as 'interrupted'.

        Appends a descriptive error message to errors_json explaining the interruption.

        Returns:
            Count of audit runs updated.
        """
        now = _now_utc_iso()
        interruption_msg = "Audit interrupted by application restart or unexpected termination"

        with self._write_conn() as conn:
            cursor = conn.execute(
                "SELECT id, errors_json FROM audit_runs WHERE status = ?;",
                (AuditStatus.RUNNING.value,),
            )
            orphans = cursor.fetchall()

            if not orphans:
                return 0

            for orphan in orphans:
                aid = orphan["id"]
                raw_errors = orphan["errors_json"]
                try:
                    current_errors = json.loads(raw_errors) if raw_errors else []
                except (json.JSONDecodeError, TypeError):
                    current_errors = []

                if interruption_msg not in current_errors:
                    current_errors.append(interruption_msg)

                conn.execute(
                    """
                    UPDATE audit_runs
                    SET status = ?, completed_at = ?, errors_json = ?
                    WHERE id = ?;
                    """,
                    (
                        AuditStatus.INTERRUPTED.value,
                        now,
                        json.dumps(current_errors),
                        aid,
                    ),
                )

            return len(orphans)

    def delete_audit_run(
        self,
        audit_run_id: str,
        *,
        allow_delete_completed: bool = False,
    ) -> bool:
        """Delete an audit run and cascade delete all its associated crawl data.

        Foreign key cascades defined in schema will automatically delete rows
        in pages, page_seo_metadata, links, issues, and subresources.

        By default, protects completed historical audits from accidental deletion
        unless ``allow_delete_completed=True`` is explicitly passed.

        Returns:
            True if audit run existed and was deleted, False otherwise.
        """
        clean_id = audit_run_id.strip()
        if not clean_id:
            return False

        with self._write_conn() as conn:
            if not allow_delete_completed:
                existing = conn.execute(
                    "SELECT status FROM audit_runs WHERE id = ?;", (clean_id,)
                ).fetchone()
                if existing and existing["status"] == AuditStatus.COMPLETED.value:
                    raise CompletedAuditProtectedError(
                        f"Audit run '{clean_id}' is completed and protected from deletion. "
                        "Pass allow_delete_completed=True to delete."
                    )
            cursor = conn.execute("DELETE FROM audit_runs WHERE id = ?;", (clean_id,))
            return cursor.rowcount > 0


class PageRepository(_RepositoryBase):
    """Repository managing PageRecord persistence, lookups, and batch insertion."""

    def insert_page(self, page: PageRecord) -> PageRecord:
        """Insert a single visited page. Sets page.id and returns the updated page.

        Raises:
            ValueError: If audit_run_id or url are empty.
            sqlite3.IntegrityError: If (audit_run_id, url) constraint is violated.
        """
        if not page.audit_run_id.strip():
            raise ValueError("audit_run_id cannot be empty")
        if not page.url.strip():
            raise ValueError("url cannot be empty")

        crawled_at = page.crawled_at or _now_utc_iso()
        headers_json = json.dumps(page.headers)
        redirects_json = json.dumps(page.redirect_history)
        disc_links_json = json.dumps(page.discovered_links)

        sql = """
        INSERT INTO pages (
            audit_run_id, url, final_url, status_code, depth, content_type,
            response_time_ms, content_length, success, is_html, is_redirect,
            redirect_count, error, error_type, headers_json, redirect_history_json,
            discovered_links_json, crawled_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """

        with self._write_conn() as conn:
            cursor = conn.execute(
                sql,
                (
                    page.audit_run_id,
                    page.url,
                    page.final_url or page.url,
                    page.status_code,
                    page.depth,
                    page.content_type,
                    page.response_time_ms,
                    page.content_length,
                    1 if page.success else 0,
                    1 if page.is_html else 0,
                    1 if page.is_redirect else 0,
                    page.redirect_count,
                    page.error,
                    page.error_type,
                    headers_json,
                    redirects_json,
                    disc_links_json,
                    crawled_at,
                ),
            )
            page.id = cursor.lastrowid
            page.crawled_at = crawled_at

        return page

    def insert_pages_bulk(self, pages: Sequence[PageRecord]) -> list[PageRecord]:
        """Bulk insert pages in a single transaction. Sets page.id on each record."""
        if not pages:
            return []

        sql = """
        INSERT INTO pages (
            audit_run_id, url, final_url, status_code, depth, content_type,
            response_time_ms, content_length, success, is_html, is_redirect,
            redirect_count, error, error_type, headers_json, redirect_history_json,
            discovered_links_json, crawled_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """

        now = _now_utc_iso()
        inserted: list[PageRecord] = []

        with self._write_conn() as conn:
            for p in pages:
                if not p.audit_run_id.strip():
                    raise ValueError("audit_run_id cannot be empty")
                if not p.url.strip():
                    raise ValueError("url cannot be empty")

                crawled_at = p.crawled_at or now
                cursor = conn.execute(
                    sql,
                    (
                        p.audit_run_id,
                        p.url,
                        p.final_url or p.url,
                        p.status_code,
                        p.depth,
                        p.content_type,
                        p.response_time_ms,
                        p.content_length,
                        1 if p.success else 0,
                        1 if p.is_html else 0,
                        1 if p.is_redirect else 0,
                        p.redirect_count,
                        p.error,
                        p.error_type,
                        json.dumps(p.headers),
                        json.dumps(p.redirect_history),
                        json.dumps(p.discovered_links),
                        crawled_at,
                    ),
                )
                p.id = cursor.lastrowid
                p.crawled_at = crawled_at
                inserted.append(p)

        return inserted

    def get_page_by_id(self, page_id: int) -> PageRecord | None:
        """Fetch a page by its primary key ID."""
        sql = "SELECT * FROM pages WHERE id = ?;"
        with self._read_conn() as conn:
            row = conn.execute(sql, (page_id,)).fetchone()
            if row is None:
                return None
            return PageRecord.from_row(row)

    def get_page_by_url(self, audit_run_id: str, url: str) -> PageRecord | None:
        """Fetch a page by unique (audit_run_id, url)."""
        sql = "SELECT * FROM pages WHERE audit_run_id = ? AND url = ?;"
        with self._read_conn() as conn:
            row = conn.execute(sql, (audit_run_id, url)).fetchone()
            if row is None:
                return None
            return PageRecord.from_row(row)

    def list_pages(
        self,
        audit_run_id: str,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[PageRecord]:
        """List pages for an audit run ordered by ID ascending."""
        if limit is not None:
            sql = "SELECT * FROM pages WHERE audit_run_id = ? ORDER BY id ASC LIMIT ? OFFSET ?;"
            params: tuple[Any, ...] = (audit_run_id, max(0, limit), max(0, offset))
        else:
            sql = "SELECT * FROM pages WHERE audit_run_id = ? ORDER BY id ASC;"
            params = (audit_run_id,)

        with self._read_conn() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [PageRecord.from_row(r) for r in rows]

    def count_pages(self, audit_run_id: str) -> int:
        """Count total pages recorded for an audit run."""
        sql = "SELECT COUNT(*) FROM pages WHERE audit_run_id = ?;"
        with self._read_conn() as conn:
            return int(conn.execute(sql, (audit_run_id,)).fetchone()[0])


def _serialize_open_graph_with_metadata(m: PageSeoMetadata) -> str:
    """Pack extended metadata (structured data, favicon, manifest, raw canonicals) into open_graph_json."""
    og = dict(m.open_graph) if m.open_graph else {}
    if m.structured_data:
        og["__structured_data__"] = json.dumps(m.structured_data)
    if m.structured_data_raw:
        og["__structured_data_raw__"] = json.dumps(m.structured_data_raw)
    if m.structured_data_errors:
        og["__structured_data_errors__"] = json.dumps(m.structured_data_errors)
    if m.microdata_types:
        og["__microdata_types__"] = json.dumps(m.microdata_types)
    if m.favicon_url:
        og["__favicon_url__"] = m.favicon_url
    if m.manifest_url:
        og["__manifest_url__"] = m.manifest_url
    if m.raw_canonical_urls:
        og["__raw_canonical_urls__"] = json.dumps(m.raw_canonical_urls)
    if m.html_byte_size:
        og["__html_byte_size__"] = str(m.html_byte_size)
    return json.dumps(og)


class PageSeoMetadataRepository(_RepositoryBase):
    """Repository managing PageSeoMetadata persistence and retrieval."""

    def insert_metadata(self, metadata: PageSeoMetadata) -> PageSeoMetadata:
        """Insert an on-page SEO metadata record.

        Raises:
            sqlite3.IntegrityError: If page_id does not reference an existing page in audit_run_id.
        """
        sql = """
        INSERT INTO page_seo_metadata (
            page_id, audit_run_id, title, titles_json, meta_description,
            meta_descriptions_json, canonical_url, canonical_urls_json,
            headings_json, h1_count, h2_count, h3_count, meta_robots_json,
            robots_directives_json, images_json, images_count,
            images_missing_alt_count, images_empty_alt_count, hreflangs_json,
            open_graph_json, twitter_card_json, lang, charset, viewport,
            base_href, text_content, word_count, text_sample
        ) VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?, ?
        );
        """

        params = (
            metadata.page_id,
            metadata.audit_run_id,
            metadata.title,
            json.dumps(metadata.titles),
            metadata.meta_description,
            json.dumps(metadata.meta_descriptions),
            metadata.canonical_url,
            json.dumps(metadata.canonical_urls),
            json.dumps(metadata.headings),
            metadata.h1_count,
            metadata.h2_count,
            metadata.h3_count,
            json.dumps(metadata.meta_robots),
            json.dumps(metadata.robots_directives),
            json.dumps(metadata.images),
            metadata.images_count,
            metadata.images_missing_alt_count,
            metadata.images_empty_alt_count,
            json.dumps(metadata.hreflangs),
            _serialize_open_graph_with_metadata(metadata),
            json.dumps(metadata.twitter_card),
            metadata.lang,
            metadata.charset,
            metadata.viewport,
            metadata.base_href,
            metadata.text_content,
            metadata.word_count,
            metadata.text_sample,
        )

        with self._write_conn() as conn:
            conn.execute(sql, params)

        return metadata

    def insert_metadata_bulk(self, records: Sequence[PageSeoMetadata]) -> None:
        """Bulk insert SEO metadata records inside a single transaction."""
        if not records:
            return

        sql = """
        INSERT INTO page_seo_metadata (
            page_id, audit_run_id, title, titles_json, meta_description,
            meta_descriptions_json, canonical_url, canonical_urls_json,
            headings_json, h1_count, h2_count, h3_count, meta_robots_json,
            robots_directives_json, images_json, images_count,
            images_missing_alt_count, images_empty_alt_count, hreflangs_json,
            open_graph_json, twitter_card_json, lang, charset, viewport,
            base_href, text_content, word_count, text_sample
        ) VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?, ?
        );
        """

        with self._write_conn() as conn:
            for m in records:
                params = (
                    m.page_id,
                    m.audit_run_id,
                    m.title,
                    json.dumps(m.titles),
                    m.meta_description,
                    json.dumps(m.meta_descriptions),
                    m.canonical_url,
                    json.dumps(m.canonical_urls),
                    json.dumps(m.headings),
                    m.h1_count,
                    m.h2_count,
                    m.h3_count,
                    json.dumps(m.meta_robots),
                    json.dumps(m.robots_directives),
                    json.dumps(m.images),
                    m.images_count,
                    m.images_missing_alt_count,
                    m.images_empty_alt_count,
                    json.dumps(m.hreflangs),
                    _serialize_open_graph_with_metadata(m),
                    json.dumps(m.twitter_card),
                    m.lang,
                    m.charset,
                    m.viewport,
                    m.base_href,
                    m.text_content,
                    m.word_count,
                    m.text_sample,
                )
                conn.execute(sql, params)

    def get_metadata_by_page_id(self, page_id: int) -> PageSeoMetadata | None:
        """Retrieve SEO metadata for a page by page_id."""
        sql = "SELECT * FROM page_seo_metadata WHERE page_id = ?;"
        with self._read_conn() as conn:
            row = conn.execute(sql, (page_id,)).fetchone()
            if row is None:
                return None
            return PageSeoMetadata.from_row(row)

    def get_metadata_by_audit_and_page(
        self,
        audit_run_id: str,
        page_id: int,
    ) -> PageSeoMetadata | None:
        """Retrieve SEO metadata enforcing composite audit/page lookup."""
        sql = "SELECT * FROM page_seo_metadata WHERE audit_run_id = ? AND page_id = ?;"
        with self._read_conn() as conn:
            row = conn.execute(sql, (audit_run_id, page_id)).fetchone()
            if row is None:
                return None
            return PageSeoMetadata.from_row(row)

    def list_metadata_for_audit(self, audit_run_id: str) -> list[PageSeoMetadata]:
        """Retrieve all SEO metadata records for an audit run."""
        sql = "SELECT * FROM page_seo_metadata WHERE audit_run_id = ? ORDER BY page_id ASC;"
        with self._read_conn() as conn:
            rows = conn.execute(sql, (audit_run_id,)).fetchall()
            return [PageSeoMetadata.from_row(r) for r in rows]


class LinkRepository(_RepositoryBase):
    """Repository managing hyperlink persistence, lookups, and target resolution."""

    def insert_link(self, link: LinkRecord) -> LinkRecord:
        """Insert a single link. Preserves duplicates; sets link.id."""
        if not link.audit_run_id.strip():
            raise ValueError("audit_run_id cannot be empty")
        if not link.url.strip():
            raise ValueError("url cannot be empty")

        sql = """
        INSERT INTO links (
            audit_run_id, source_page_id, target_page_id, url, raw_href,
            anchor_text, rel, target_attr, is_internal, is_nofollow,
            is_sponsored, is_ugc
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """

        with self._write_conn() as conn:
            cursor = conn.execute(
                sql,
                (
                    link.audit_run_id,
                    link.source_page_id,
                    link.target_page_id,
                    link.url,
                    link.raw_href,
                    link.anchor_text,
                    link.rel,
                    link.target_attr,
                    1 if link.is_internal else 0,
                    1 if link.is_nofollow else 0,
                    1 if link.is_sponsored else 0,
                    1 if link.is_ugc else 0,
                ),
            )
            link.id = cursor.lastrowid

        return link

    def insert_links_bulk(self, links: Sequence[LinkRecord]) -> list[LinkRecord]:
        """Bulk insert links inside a single transaction. Sets link.id on each."""
        if not links:
            return []

        sql = """
        INSERT INTO links (
            audit_run_id, source_page_id, target_page_id, url, raw_href,
            anchor_text, rel, target_attr, is_internal, is_nofollow,
            is_sponsored, is_ugc
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """

        inserted: list[LinkRecord] = []
        with self._write_conn() as conn:
            for lk in links:
                if not lk.audit_run_id.strip():
                    raise ValueError("audit_run_id cannot be empty")
                if not lk.url.strip():
                    raise ValueError("url cannot be empty")

                cursor = conn.execute(
                    sql,
                    (
                        lk.audit_run_id,
                        lk.source_page_id,
                        lk.target_page_id,
                        lk.url,
                        lk.raw_href,
                        lk.anchor_text,
                        lk.rel,
                        lk.target_attr,
                        1 if lk.is_internal else 0,
                        1 if lk.is_nofollow else 0,
                        1 if lk.is_sponsored else 0,
                        1 if lk.is_ugc else 0,
                    ),
                )
                lk.id = cursor.lastrowid
                inserted.append(lk)

        return inserted

    def get_links_by_source_page(
        self,
        audit_run_id: str,
        source_page_id: int,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[LinkRecord]:
        """Retrieve all links originating from a source page."""
        if limit is not None:
            sql = """
            SELECT * FROM links
            WHERE audit_run_id = ? AND source_page_id = ?
            ORDER BY id ASC LIMIT ? OFFSET ?;
            """
            params: tuple[Any, ...] = (audit_run_id, source_page_id, max(0, limit), max(0, offset))
        else:
            sql = """
            SELECT * FROM links
            WHERE audit_run_id = ? AND source_page_id = ?
            ORDER BY id ASC;
            """
            params = (audit_run_id, source_page_id)

        with self._read_conn() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [LinkRecord.from_row(r) for r in rows]

    def get_links_for_audit(
        self,
        audit_run_id: str,
        *,
        is_internal: bool | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[LinkRecord]:
        """List links for an audit run with optional internal/external filter."""
        conditions = ["audit_run_id = ?"]
        params_list: list[Any] = [audit_run_id]

        if is_internal is not None:
            conditions.append("is_internal = ?")
            params_list.append(1 if is_internal else 0)

        where_clause = " AND ".join(conditions)
        if limit is not None:
            sql = f"SELECT * FROM links WHERE {where_clause} ORDER BY id ASC LIMIT ? OFFSET ?;"
            params_list.extend([max(0, limit), max(0, offset)])
        else:
            sql = f"SELECT * FROM links WHERE {where_clause} ORDER BY id ASC;"

        with self._read_conn() as conn:
            rows = conn.execute(sql, tuple(params_list)).fetchall()
            return [LinkRecord.from_row(r) for r in rows]

    def count_links(
        self,
        audit_run_id: str,
        *,
        is_internal: bool | None = None,
    ) -> int:
        """Count total links recorded for an audit run."""
        if is_internal is not None:
            sql = "SELECT COUNT(*) FROM links WHERE audit_run_id = ? AND is_internal = ?;"
            params = (audit_run_id, 1 if is_internal else 0)
        else:
            sql = "SELECT COUNT(*) FROM links WHERE audit_run_id = ?;"
            params = (audit_run_id,)

        with self._read_conn() as conn:
            return int(conn.execute(sql, params).fetchone()[0])

    def link_internal_targets(self, audit_run_id: str) -> int:
        """Resolve target_page_id for internal links to pages within the same audit run.

        Uses a high-performance, two-pass set-based UPDATE ... FROM strategy:
        1. Exact URL match: joins internal links against pages.url using the
           unique index on (audit_run_id, url).
        2. Final URL match: for any remaining unlinked internal links, joins
           against pages.final_url with deterministic MIN(id) tie-breaking for
           pages that redirected to identical destinations.

        Returns the number of link rows updated.
        """
        pass1_sql = """
        UPDATE links
        SET target_page_id = p.id
        FROM pages p
        WHERE links.audit_run_id = ?
          AND links.is_internal = 1
          AND links.target_page_id IS NULL
          AND p.audit_run_id = links.audit_run_id
          AND p.url = links.url;
        """

        pass2_sql = """
        UPDATE links
        SET target_page_id = p.id
        FROM (
            SELECT final_url, MIN(id) AS id
            FROM pages
            WHERE audit_run_id = ?
            GROUP BY final_url
        ) p
        WHERE links.audit_run_id = ?
          AND links.is_internal = 1
          AND links.target_page_id IS NULL
          AND links.url = p.final_url;
        """

        with self._write_conn() as conn:
            c1 = conn.execute(pass1_sql, (audit_run_id,)).rowcount
            c2 = conn.execute(pass2_sql, (audit_run_id, audit_run_id)).rowcount
            return c1 + c2

    def list_links(
        self,
        audit_run_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
        source_page_id: int | None = None,
        target_page_id: int | None = None,
        is_internal: bool | None = None,
        is_nofollow: bool | None = None,
        is_sponsored: bool | None = None,
        is_ugc: bool | None = None,
        search: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """Query links for an audit run with SQL filtering and pagination.

        Joins source and target page records to provide source_url, target_status_code,
        and target_final_url while preserving links with uncrawled or external targets.

        Returns:
            tuple[list[dict[str, Any]], int]: (paginated_link_records, total_matching_count)
        """
        if not audit_run_id or not audit_run_id.strip():
            raise ValueError("audit_run_id cannot be empty")

        clean_audit_id = audit_run_id.strip()
        conditions = ["l.audit_run_id = ?"]
        params: list[Any] = [clean_audit_id]

        if source_page_id is not None:
            conditions.append("l.source_page_id = ?")
            params.append(source_page_id)

        if target_page_id is not None:
            conditions.append("l.target_page_id = ?")
            params.append(target_page_id)

        if is_internal is not None:
            conditions.append("l.is_internal = ?")
            params.append(1 if is_internal else 0)

        if is_nofollow is not None:
            conditions.append("l.is_nofollow = ?")
            params.append(1 if is_nofollow else 0)

        if is_sponsored is not None:
            conditions.append("l.is_sponsored = ?")
            params.append(1 if is_sponsored else 0)

        if is_ugc is not None:
            conditions.append("l.is_ugc = ?")
            params.append(1 if is_ugc else 0)

        if search is not None:
            clean_search = search.strip()
            if clean_search:
                pattern = f"%{clean_search}%"
                conditions.append(
                    "(l.url LIKE ? OR l.anchor_text LIKE ? OR l.raw_href LIKE ? OR sp.url LIKE ?)"
                )
                params.extend([pattern, pattern, pattern, pattern])

        where_clause = " AND ".join(conditions)

        count_sql = f"""
            SELECT COUNT(*)
            FROM links l
            LEFT JOIN pages sp ON sp.id = l.source_page_id AND sp.audit_run_id = l.audit_run_id
            LEFT JOIN pages tp ON tp.id = l.target_page_id AND tp.audit_run_id = l.audit_run_id
            WHERE {where_clause};
        """

        select_sql = f"""
            SELECT
                l.id,
                l.audit_run_id,
                l.source_page_id,
                sp.url AS source_url,
                l.target_page_id,
                l.url AS target_url,
                l.raw_href,
                l.anchor_text,
                l.rel,
                l.target_attr,
                l.is_internal,
                l.is_nofollow,
                l.is_sponsored,
                l.is_ugc,
                tp.status_code AS target_status_code,
                tp.final_url AS target_final_url
            FROM links l
            LEFT JOIN pages sp ON sp.id = l.source_page_id AND sp.audit_run_id = l.audit_run_id
            LEFT JOIN pages tp ON tp.id = l.target_page_id AND tp.audit_run_id = l.audit_run_id
            WHERE {where_clause}
            ORDER BY l.id ASC
            LIMIT ? OFFSET ?;
        """

        safe_limit = max(1, limit)
        safe_offset = max(0, offset)

        with self._read_conn() as conn:
            total = int(conn.execute(count_sql, tuple(params)).fetchone()[0])
            rows = conn.execute(select_sql, tuple(params + [safe_limit, safe_offset])).fetchall()

            link_records = [
                {
                    "id": r[0],
                    "audit_run_id": r[1],
                    "source_page_id": r[2],
                    "source_url": r[3] or "",
                    "target_page_id": r[4],
                    "url": r[5],
                    "target_url": r[5],
                    "raw_href": r[6],
                    "anchor_text": r[7],
                    "rel": r[8],
                    "target_attr": r[9],
                    "is_internal": bool(r[10]),
                    "is_nofollow": bool(r[11]),
                    "is_sponsored": bool(r[12]),
                    "is_ugc": bool(r[13]),
                    "target_status_code": r[14],
                    "target_final_url": r[15],
                }
                for r in rows
            ]

        return link_records, total


class IssueRepository(_RepositoryBase):
    """Repository managing SEO diagnostic findings and issue violations."""

    def create_issue(
        self,
        audit_run_id: str,
        code: str,
        category: str,
        severity: str,
        message: str,
        *,
        page_id: int | None = None,
        details: dict[str, Any] | None = None,
        created_at: str | None = None,
    ) -> IssueRecord:
        """Create and persist a diagnostic issue record."""
        clean_code = code.strip()
        if not clean_code:
            raise ValueError("code cannot be empty")

        clean_cat = category.strip()
        if not clean_cat:
            raise ValueError("category cannot be empty")

        clean_sev = severity.strip().lower()
        if clean_sev not in ("critical", "warning", "info"):
            raise ValueError("severity must be one of: 'critical', 'warning', 'info'")

        clean_msg = message.strip()
        if not clean_msg:
            raise ValueError("message cannot be empty")

        ts = created_at or _now_utc_iso()
        details_dict = details or {}
        details_json = json.dumps(details_dict)

        sql = """
        INSERT INTO issues (
            audit_run_id, page_id, code, category, severity, message,
            details_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
        """

        with self._write_conn() as conn:
            cursor = conn.execute(
                sql,
                (
                    audit_run_id,
                    page_id,
                    clean_code,
                    clean_cat,
                    clean_sev,
                    clean_msg,
                    details_json,
                    ts,
                ),
            )
            issue_id = cursor.lastrowid

        return IssueRecord(
            id=issue_id,
            audit_run_id=audit_run_id,
            page_id=page_id,
            code=clean_code,
            category=clean_cat,
            severity=clean_sev,
            message=clean_msg,
            details=details_dict,
            created_at=ts,
        )

    def create_issues_bulk(self, issues: Sequence[IssueRecord]) -> list[IssueRecord]:
        """Bulk insert issues inside a single transaction. Sets issue.id on each."""
        if not issues:
            return []

        sql = """
        INSERT INTO issues (
            audit_run_id, page_id, code, category, severity, message,
            details_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
        """

        now = _now_utc_iso()
        inserted: list[IssueRecord] = []

        with self._write_conn() as conn:
            for iss in issues:
                if not iss.code.strip():
                    raise ValueError("code cannot be empty")
                if not iss.category.strip():
                    raise ValueError("category cannot be empty")
                clean_sev = iss.severity.strip().lower()
                if clean_sev not in ("critical", "warning", "info"):
                    raise ValueError("severity must be one of: 'critical', 'warning', 'info'")
                if not iss.message.strip():
                    raise ValueError("message cannot be empty")

                ts = iss.created_at or now
                cursor = conn.execute(
                    sql,
                    (
                        iss.audit_run_id,
                        iss.page_id,
                        iss.code.strip(),
                        iss.category.strip(),
                        clean_sev,
                        iss.message.strip(),
                        json.dumps(iss.details),
                        ts,
                    ),
                )
                iss.id = cursor.lastrowid
                iss.created_at = ts
                inserted.append(iss)

        return inserted

    def replace_issues(
        self,
        audit_run_id: str,
        issues: Sequence[IssueRecord],
        *,
        replace_codes: Sequence[str] | None = None,
        allow_replace_completed: bool = False,
    ) -> list[IssueRecord]:
        """Atomically replace persisted analysis issues for specific rule codes.

        Existing rows for ``audit_run_id`` whose ``code`` is in ``replace_codes``
        are deleted before inserting ``issues``. When ``replace_codes`` is None,
        every issue for the audit run is replaced. Unrelated rule codes (and their
        row IDs) are left untouched so partial re-analysis does not disturb other
        findings. Deletion and insertion run in a single transaction: any failure
        rolls back both changes and restores the previous rows.
        """
        if replace_codes is None:
            normalized_codes: list[str] | None = None
        else:
            normalized_codes = list(
                dict.fromkeys(
                    code.strip()
                    for code in replace_codes
                    if isinstance(code, str) and code.strip()
                )
            )

        sql = """
        INSERT INTO issues (
            audit_run_id, page_id, code, category, severity, message,
            details_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
        """

        def _perform(conn: sqlite3.Connection) -> list[IssueRecord]:
            if not allow_replace_completed:
                run_row = conn.execute(
                    "SELECT status FROM audit_runs WHERE id = ?;", (audit_run_id,)
                ).fetchone()
                if run_row and run_row["status"] == AuditStatus.COMPLETED.value:
                    raise CompletedAuditProtectedError(
                        f"Audit run '{audit_run_id}' is completed; historical issues are protected "
                        "from replacement unless allow_replace_completed=True."
                    )
            if normalized_codes is None:
                conn.execute(
                    "DELETE FROM issues WHERE audit_run_id = ?;",
                    (audit_run_id,),
                )
            elif normalized_codes:
                placeholders = ", ".join("?" for _ in normalized_codes)
                conn.execute(
                    f"DELETE FROM issues WHERE audit_run_id = ? "
                    f"AND code IN ({placeholders});",
                    (audit_run_id, *normalized_codes),
                )

            now = _now_utc_iso()
            inserted: list[IssueRecord] = []
            for iss in issues:
                if iss.audit_run_id != audit_run_id:
                    raise ValueError(
                        "Issue audit_run_id does not match the audit run being replaced"
                    )
                code = iss.code.strip()
                if not code:
                    raise ValueError("code cannot be empty")
                category = iss.category.strip()
                if not category:
                    raise ValueError("category cannot be empty")
                severity = iss.severity.strip().lower()
                if severity not in ("critical", "warning", "info"):
                    raise ValueError(
                        "severity must be one of: 'critical', 'warning', 'info'"
                    )
                message = iss.message.strip()
                if not message:
                    raise ValueError("message cannot be empty")

                ts = iss.created_at or now
                cursor = conn.execute(
                    sql,
                    (
                        audit_run_id,
                        iss.page_id,
                        code,
                        category,
                        severity,
                        message,
                        json.dumps(iss.details),
                        ts,
                    ),
                )
                iss.id = cursor.lastrowid
                iss.created_at = ts
                inserted.append(iss)

            return inserted

        if isinstance(self._target, sqlite3.Connection):
            conn = self._target
            started_transaction = not conn.in_transaction
            if started_transaction:
                conn.execute("BEGIN IMMEDIATE;")
            try:
                inserted = _perform(conn)
                if started_transaction:
                    conn.execute("COMMIT;")
                return inserted
            except Exception:
                if started_transaction and conn.in_transaction:
                    conn.execute("ROLLBACK;")
                raise

        with self._target.transaction() as conn:
            return _perform(conn)

    def get_issue_by_id(self, issue_id: int) -> IssueRecord | None:
        """Fetch an issue by its primary key ID."""
        sql = "SELECT * FROM issues WHERE id = ?;"
        with self._read_conn() as conn:
            row = conn.execute(sql, (issue_id,)).fetchone()
            if row is None:
                return None
            return IssueRecord.from_row(row)

    def list_issues_for_audit(
        self,
        audit_run_id: str,
        *,
        page_id: int | None = None,
        category: str | None = None,
        severity: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[IssueRecord]:
        """List issues for an audit run with optional filtering."""
        conditions = ["audit_run_id = ?"]
        params_list: list[Any] = [audit_run_id]

        if page_id is not None:
            conditions.append("page_id = ?")
            params_list.append(page_id)
        if category is not None:
            conditions.append("category = ?")
            params_list.append(category)
        if severity is not None:
            conditions.append("severity = ?")
            params_list.append(severity.strip().lower())

        where_clause = " AND ".join(conditions)
        if limit is not None:
            sql = f"SELECT * FROM issues WHERE {where_clause} ORDER BY id ASC LIMIT ? OFFSET ?;"
            params_list.extend([max(0, limit), max(0, offset)])
        else:
            sql = f"SELECT * FROM issues WHERE {where_clause} ORDER BY id ASC;"

        with self._read_conn() as conn:
            rows = conn.execute(sql, tuple(params_list)).fetchall()
            return [IssueRecord.from_row(r) for r in rows]

    def count_issues(
        self,
        audit_run_id: str,
        *,
        page_id: int | None = None,
        category: str | None = None,
        severity: str | None = None,
    ) -> int:
        """Count issues matching filter criteria."""
        conditions = ["audit_run_id = ?"]
        params_list: list[Any] = [audit_run_id]

        if page_id is not None:
            conditions.append("page_id = ?")
            params_list.append(page_id)
        if category is not None:
            conditions.append("category = ?")
            params_list.append(category)
        if severity is not None:
            conditions.append("severity = ?")
            params_list.append(severity.strip().lower())

        sql = f"SELECT COUNT(*) FROM issues WHERE {' AND '.join(conditions)};"
        with self._read_conn() as conn:
            return int(conn.execute(sql, tuple(params_list)).fetchone()[0])


class SubresourceRepository(_RepositoryBase):
    """Repository managing SubresourceRecord persistence and queries."""

    def insert_subresource(self, subresource: SubresourceRecord) -> SubresourceRecord:
        """Insert a single subresource record. Skips invalid/ineligible URLs."""
        if not subresource.audit_run_id.strip():
            raise ValueError("audit_run_id cannot be empty")
        if not subresource.url.strip():
            raise ValueError("url cannot be empty")
        if not is_eligible_subresource_url(subresource.url):
            return subresource

        sql = """
        INSERT OR IGNORE INTO subresources (
            audit_run_id, page_id, url, raw_url, tag, attribute,
            resource_type, content_class, descriptor
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
        """

        with self._write_conn() as conn:
            cursor = conn.execute(
                sql,
                (
                    subresource.audit_run_id,
                    subresource.page_id,
                    subresource.url,
                    subresource.raw_url,
                    subresource.tag,
                    subresource.attribute,
                    subresource.resource_type,
                    subresource.content_class,
                    subresource.descriptor,
                ),
            )
            if cursor.rowcount > 0 and cursor.lastrowid:
                subresource.id = cursor.lastrowid

        return subresource

    def insert_subresources_bulk(
        self, subresources: Sequence[SubresourceRecord]
    ) -> list[SubresourceRecord]:
        """Bulk insert subresources inside a single transaction.

        Deduplicates identical references via unique index and skips ineligible URLs.
        Sets subresource.id on newly inserted records.
        """
        if not subresources:
            return []

        sql = """
        INSERT OR IGNORE INTO subresources (
            audit_run_id, page_id, url, raw_url, tag, attribute,
            resource_type, content_class, descriptor
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
        """

        inserted: list[SubresourceRecord] = []
        with self._write_conn() as conn:
            for sub in subresources:
                if not sub.audit_run_id.strip():
                    raise ValueError("audit_run_id cannot be empty")
                if not sub.url.strip():
                    raise ValueError("url cannot be empty")
                if not is_eligible_subresource_url(sub.url):
                    continue

                cursor = conn.execute(
                    sql,
                    (
                        sub.audit_run_id,
                        sub.page_id,
                        sub.url,
                        sub.raw_url,
                        sub.tag,
                        sub.attribute,
                        sub.resource_type,
                        sub.content_class,
                        sub.descriptor,
                    ),
                )
                if cursor.rowcount > 0 and cursor.lastrowid:
                    sub.id = cursor.lastrowid
                    inserted.append(sub)

        return inserted

    def get_subresources_by_page(
        self,
        page_id: int,
        *,
        resource_type: str | None = None,
        content_class: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[SubresourceRecord]:
        """Retrieve all subresources associated with a specific page_id."""
        conditions = ["page_id = ?"]
        params: list[Any] = [page_id]

        if resource_type is not None:
            conditions.append("resource_type = ?")
            params.append(resource_type.strip().lower())

        if content_class is not None:
            conditions.append("content_class = ?")
            params.append(content_class.strip().lower())

        where_clause = " AND ".join(conditions)
        if limit is not None:
            sql = f"SELECT * FROM subresources WHERE {where_clause} ORDER BY id ASC LIMIT ? OFFSET ?;"
            params.extend([max(0, limit), max(0, offset)])
        else:
            sql = f"SELECT * FROM subresources WHERE {where_clause} ORDER BY id ASC;"

        with self._read_conn() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
            return [SubresourceRecord.from_row(r) for r in rows]

    def get_subresources_for_audit(
        self,
        audit_run_id: str,
        *,
        resource_type: str | None = None,
        content_class: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[SubresourceRecord]:
        """Retrieve all subresources belonging to an audit run (single query, avoiding N+1)."""
        if not audit_run_id or not audit_run_id.strip():
            raise ValueError("audit_run_id cannot be empty")

        clean_audit_id = audit_run_id.strip()
        conditions = ["audit_run_id = ?"]
        params: list[Any] = [clean_audit_id]

        if resource_type is not None:
            conditions.append("resource_type = ?")
            params.append(resource_type.strip().lower())

        if content_class is not None:
            conditions.append("content_class = ?")
            params.append(content_class.strip().lower())

        where_clause = " AND ".join(conditions)
        if limit is not None:
            sql = f"SELECT * FROM subresources WHERE {where_clause} ORDER BY id ASC LIMIT ? OFFSET ?;"
            params.extend([max(0, limit), max(0, offset)])
        else:
            sql = f"SELECT * FROM subresources WHERE {where_clause} ORDER BY id ASC;"

        with self._read_conn() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
            return [SubresourceRecord.from_row(r) for r in rows]

    def count_subresources(
        self,
        audit_run_id: str,
        *,
        resource_type: str | None = None,
        content_class: str | None = None,
        page_id: int | None = None,
    ) -> int:
        """Count total subresources recorded for an audit run."""
        if not audit_run_id or not audit_run_id.strip():
            raise ValueError("audit_run_id cannot be empty")

        conditions = ["audit_run_id = ?"]
        params: list[Any] = [audit_run_id.strip()]

        if page_id is not None:
            conditions.append("page_id = ?")
            params.append(page_id)

        if resource_type is not None:
            conditions.append("resource_type = ?")
            params.append(resource_type.strip().lower())

        if content_class is not None:
            conditions.append("content_class = ?")
            params.append(content_class.strip().lower())

        where_clause = " AND ".join(conditions)
        sql = f"SELECT COUNT(*) FROM subresources WHERE {where_clause};"

        with self._read_conn() as conn:
            return int(conn.execute(sql, tuple(params)).fetchone()[0])


class CrawlQueueRepository(_RepositoryBase):
    """Data access repository for persistent crawl queue operations."""

    def enqueue_urls(
        self,
        audit_run_id: str,
        urls_with_depth: Sequence[tuple[str, int]],
        initial_status: str = "discovered",
    ) -> int:
        """Batch insert discovered URLs into the persistent crawl queue.

        Uses INSERT OR IGNORE to guarantee deduplication at database level.
        Returns the number of new records actually inserted.
        """
        if not urls_with_depth:
            return 0

        now_str = _now_utc_iso()
        rows = [
            (audit_run_id, u, d, initial_status, now_str, 0)
            for u, d in urls_with_depth
        ]

        sql = """
        INSERT OR IGNORE INTO crawl_queue (
            audit_run_id, url, depth, status, discovered_at, retry_count
        ) VALUES (?, ?, ?, ?, ?, ?);
        """
        with self._write_conn() as conn:
            cursor = conn.executemany(sql, rows)
            return cursor.rowcount if cursor.rowcount > 0 else 0

    def fetch_pending_batch(
        self,
        audit_run_id: str,
        limit: int = 100,
    ) -> list[CrawlQueueRecord]:
        """Fetch the next batch of pending URLs ordered by depth ASC, id ASC."""
        sql = """
        SELECT * FROM crawl_queue
        WHERE audit_run_id = ? AND status IN ('discovered', 'queued')
        ORDER BY depth ASC, id ASC
        LIMIT ?;
        """
        with self._read_conn() as conn:
            rows = conn.execute(sql, (audit_run_id, max(1, limit))).fetchall()
            return [CrawlQueueRecord.from_row(r) for r in rows]

    def mark_crawling(self, audit_run_id: str, ids: Sequence[int]) -> None:
        """Mark discrete queue records as currently undergoing crawling."""
        if not ids:
            return
        placeholders = ",".join("?" for _ in ids)
        sql = f"""
        UPDATE crawl_queue
        SET status = 'crawling'
        WHERE audit_run_id = ? AND id IN ({placeholders});
        """
        params = [audit_run_id, *ids]
        with self._write_conn() as conn:
            conn.execute(sql, tuple(params))

    def mark_crawled(
        self,
        audit_run_id: str,
        url: str,
        http_status: int | None = None,
        crawled_at: str | None = None,
    ) -> None:
        """Mark a URL record as successfully crawled."""
        now_str = crawled_at or _now_utc_iso()
        sql = """
        UPDATE crawl_queue
        SET status = 'crawled', http_status = ?, crawled_at = ?
        WHERE audit_run_id = ? AND url = ?;
        """
        with self._write_conn() as conn:
            conn.execute(sql, (http_status, now_str, audit_run_id, url))

    def mark_failed(
        self,
        audit_run_id: str,
        url: str,
        error_message: str,
        http_status: int | None = None,
        retry: bool = False,
        max_retries: int = 2,
    ) -> bool:
        """Mark a URL record as failed or re-queue it if retry is enabled.

        Returns True if the URL was re-queued for retry, False if marked failed.
        """
        now_str = _now_utc_iso()
        with self._write_conn() as conn:
            row = conn.execute(
                "SELECT retry_count FROM crawl_queue WHERE audit_run_id = ? AND url = ?;",
                (audit_run_id, url),
            ).fetchone()

            current_retries = int(row[0]) if row is not None else 0
            if retry and current_retries < max_retries:
                conn.execute(
                    """
                    UPDATE crawl_queue
                    SET status = 'queued',
                        retry_count = retry_count + 1,
                        error_message = ?,
                        http_status = ?
                    WHERE audit_run_id = ? AND url = ?;
                    """,
                    (f"Retry #{current_retries + 1}: {error_message}", http_status, audit_run_id, url),
                )
                return True
            else:
                conn.execute(
                    """
                    UPDATE crawl_queue
                    SET status = 'failed',
                        error_message = ?,
                        http_status = ?,
                        crawled_at = ?
                    WHERE audit_run_id = ? AND url = ?;
                    """,
                    (error_message, http_status, now_str, audit_run_id, url),
                )
                return False

    def mark_excluded(self, audit_run_id: str, url: str, reason: str = "") -> None:
        """Mark a URL record as excluded from crawling."""
        sql = """
        UPDATE crawl_queue
        SET status = 'excluded', error_message = ?
        WHERE audit_run_id = ? AND url = ?;
        """
        with self._write_conn() as conn:
            conn.execute(sql, (reason, audit_run_id, url))

    def get_pending_urls_for_resume(self, audit_run_id: str) -> list[tuple[str, int]]:
        """Recover any 'crawling' items back to 'queued' and return all pending URLs."""
        with self._write_conn() as conn:
            conn.execute(
                "UPDATE crawl_queue SET status = 'queued' WHERE audit_run_id = ? AND status = 'crawling';",
                (audit_run_id,),
            )
            rows = conn.execute(
                """
                SELECT url, depth FROM crawl_queue
                WHERE audit_run_id = ? AND status IN ('discovered', 'queued')
                ORDER BY depth ASC, id ASC;
                """,
                (audit_run_id,),
            ).fetchall()
            return [(str(r[0]), int(r[1])) for r in rows]

    def count_pending(self, audit_run_id: str) -> int:
        """Count remaining pending URLs in the queue."""
        sql = """
        SELECT COUNT(*) FROM crawl_queue
        WHERE audit_run_id = ? AND status IN ('discovered', 'queued');
        """
        with self._read_conn() as conn:
            return int(conn.execute(sql, (audit_run_id,)).fetchone()[0])

    def get_queue_stats(self, audit_run_id: str) -> dict[str, int]:
        """Aggregate counts of queue entries grouped by status."""
        sql = """
        SELECT status, COUNT(*) FROM crawl_queue
        WHERE audit_run_id = ?
        GROUP BY status;
        """
        stats: dict[str, int] = {
            "discovered": 0,
            "queued": 0,
            "crawling": 0,
            "crawled": 0,
            "excluded": 0,
            "failed": 0,
            "duplicate": 0,
            "total": 0,
        }
        with self._read_conn() as conn:
            rows = conn.execute(sql, (audit_run_id,)).fetchall()
            for r in rows:
                st = str(r[0])
                cnt = int(r[1])
                stats[st] = cnt
                stats["total"] += cnt
        return stats

    def get_discovered_urls(self, audit_run_id: str) -> set[str]:
        """Return the set of all URLs registered in the crawl queue for this run."""
        sql = "SELECT url FROM crawl_queue WHERE audit_run_id = ?;"
        with self._read_conn() as conn:
            rows = conn.execute(sql, (audit_run_id,)).fetchall()
            return {str(r[0]) for r in rows}


class SiteArtifactRepository(_RepositoryBase):
    """Repository for site-level audit artifacts (robots.txt, llms.txt, sitemaps)."""

    def upsert_artifact(self, artifact: SiteArtifactRecord) -> SiteArtifactRecord:
        """Insert or replace a site artifact for an audit run."""
        sql = """
        INSERT INTO site_artifacts (
            audit_run_id, artifact_type, url, status_code,
            content_type, content, parsed_json, fetched_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(audit_run_id, artifact_type, url) DO UPDATE SET
            status_code = excluded.status_code,
            content_type = excluded.content_type,
            content = excluded.content,
            parsed_json = excluded.parsed_json,
            fetched_at = excluded.fetched_at;
        """
        parsed_json = json.dumps(artifact.parsed or {}, ensure_ascii=False)
        with self._write_conn() as conn:
            conn.execute(
                sql,
                (
                    artifact.audit_run_id,
                    artifact.artifact_type,
                    artifact.url,
                    artifact.status_code,
                    artifact.content_type,
                    artifact.content,
                    parsed_json,
                    artifact.fetched_at,
                ),
            )
            row = conn.execute(
                """
                SELECT * FROM site_artifacts
                WHERE audit_run_id = ? AND artifact_type = ? AND url = ?;
                """,
                (artifact.audit_run_id, artifact.artifact_type, artifact.url),
            ).fetchone()
        return SiteArtifactRecord.from_row(row) if row is not None else artifact

    def list_artifacts(
        self,
        audit_run_id: str,
        artifact_type: str | None = None,
    ) -> list[SiteArtifactRecord]:
        """List site artifacts for an audit run, optionally filtered by type."""
        if artifact_type is not None:
            sql = """
            SELECT * FROM site_artifacts
            WHERE audit_run_id = ? AND artifact_type = ?
            ORDER BY id ASC;
            """
            params: tuple[Any, ...] = (audit_run_id, artifact_type)
        else:
            sql = """
            SELECT * FROM site_artifacts
            WHERE audit_run_id = ?
            ORDER BY artifact_type ASC, id ASC;
            """
            params = (audit_run_id,)

        with self._read_conn() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [SiteArtifactRecord.from_row(r) for r in rows]


