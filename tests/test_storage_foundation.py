"""Comprehensive test suite for Phase 1: SQLite Storage Foundation.

Verifies:
- Database path classification (disk, URI, and shared in-memory)
- Guaranteed connection cleanup on success and exception
- Explicit transaction commits and rollbacks
- Shared in-memory database anchor lifecycle
- Disk directory creation and single WAL mode initialization
- Runtime JSON1 capability probe
- Deterministic SHA-256 migration checksums
- Atomic migration execution and rollback
- Detection of tampered or altered applied migrations
- Schema v1 constraints: max_pages_reached, cross-audit triggers, target page unlinking,
  duplicate link preservation, and text_content separation.
"""

from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

import pytest

from engine.storage.database import (
    DatabaseManager,
    SQLiteFeatureError,
    classify_database_path,
)
from engine.storage.migrations import (
    Migration,
    MigrationIntegrityError,
    MigrationRunner,
    compute_migration_checksum,
)
from engine.storage.schema_v1 import MIGRATION_V1
from engine.storage.schema_v2 import MIGRATION_V2
from engine.storage.schema_v3 import MIGRATION_V3

# =============================================================================
# 1. Path Classification Tests
# =============================================================================


def test_path_classification_default_memory() -> None:
    """Verifies that None or ':memory:' maps to a shared in-memory URI."""
    c1 = classify_database_path(":memory:")
    assert c1.is_memory is True
    assert c1.is_disk is False
    assert c1.is_uri is True
    assert c1.fs_directory is None
    assert c1.resolved_path.startswith("file:mem_")
    assert "mode=memory&cache=shared" in c1.resolved_path

    c2 = classify_database_path(None)
    assert c2.is_memory is True
    assert c2.is_disk is False
    assert c2.is_uri is True
    assert c2.fs_directory is None
    assert c2.resolved_path != c1.resolved_path  # Unique per instance


def test_path_classification_custom_memory_uri() -> None:
    """Verifies that custom file memory URIs are recognized as in-memory targets."""
    uri = "file:custom_mem?mode=memory&cache=shared"
    c = classify_database_path(uri)
    assert c.is_memory is True
    assert c.is_disk is False
    assert c.is_uri is True
    assert c.fs_directory is None
    assert c.resolved_path == uri


def test_path_classification_windows_disk_path() -> None:
    """Verifies standard Windows filesystem paths."""
    p = r"D:\SEO-Audit\data\prod.db"
    c = classify_database_path(p)
    assert c.is_memory is False
    assert c.is_disk is True
    assert c.is_uri is False
    assert c.fs_directory == Path(r"D:\SEO-Audit\data")
    assert c.resolved_path == p


def test_path_classification_file_disk_uri() -> None:
    """Verifies disk-backed SQLite file URIs."""
    uri = "file:D:/SEO-Audit/data/audit.db"
    c = classify_database_path(uri)
    assert c.is_memory is False
    assert c.is_disk is True
    assert c.is_uri is True
    assert c.fs_directory is not None
    assert c.fs_directory.as_posix().lower().endswith("seo-audit/data")


# =============================================================================
# 2. Connection Lifecycle & Cleanup Tests
# =============================================================================


class _TrackedConnection(sqlite3.Connection):
    """Subclass to track connection closure count."""

    close_count: int = 0

    def close(self) -> None:
        _TrackedConnection.close_count += 1
        super().close()


def test_connection_guaranteed_closed_on_success() -> None:
    """Verifies that get_connection() reliably closes connection on normal exit."""
    _TrackedConnection.close_count = 0
    db = DatabaseManager(":memory:")
    try:

        def tracked_create() -> sqlite3.Connection:
            return sqlite3.connect(
                db.db_path,
                uri=True,
                isolation_level=None,
                factory=_TrackedConnection,
            )

        db.create_connection = tracked_create  # type: ignore[method-assign]

        with db.get_connection() as conn:
            conn.execute("SELECT 1;")

        assert _TrackedConnection.close_count == 1
    finally:
        db.close()


def test_connection_guaranteed_closed_on_error() -> None:
    """Verifies that get_connection() reliably closes connection on exception."""
    _TrackedConnection.close_count = 0
    db = DatabaseManager(":memory:")
    try:

        def tracked_create() -> sqlite3.Connection:
            return sqlite3.connect(
                db.db_path,
                uri=True,
                isolation_level=None,
                factory=_TrackedConnection,
            )

        db.create_connection = tracked_create  # type: ignore[method-assign]

        with pytest.raises(RuntimeError, match="deliberate error"):
            with db.get_connection() as conn:
                conn.execute("SELECT 1;")
                raise RuntimeError("deliberate error")

        assert _TrackedConnection.close_count == 1
    finally:
        db.close()


def test_transaction_commits_and_closes() -> None:
    """Verifies that transaction() commits changes and closes the connection."""
    db = DatabaseManager(":memory:")
    try:
        with db.transaction() as conn:
            conn.execute("CREATE TABLE t (val INT);")
            conn.execute("INSERT INTO t VALUES (42);")

        with db.get_connection() as conn:
            row = conn.execute("SELECT val FROM t;").fetchone()
            assert row[0] == 42
    finally:
        db.close()


def test_transaction_rolls_back_and_closes_on_error() -> None:
    """Verifies that transaction() rolls back and closes on exception."""
    db = DatabaseManager(":memory:")
    try:
        with db.transaction() as conn:
            conn.execute("CREATE TABLE t (val INT);")

        with pytest.raises(ValueError, match="abort tx"):
            with db.transaction() as conn:
                conn.execute("INSERT INTO t VALUES (100);")
                raise ValueError("abort tx")

        with db.get_connection() as conn:
            count = conn.execute("SELECT COUNT(*) FROM t;").fetchone()[0]
            assert count == 0
    finally:
        db.close()


# =============================================================================
# 3. Shared In-Memory Persistence & Anchor Tests
# =============================================================================


def test_shared_in_memory_persistence_across_connections() -> None:
    """Verifies that multiple independent connections share the same in-memory DB."""
    db = DatabaseManager(":memory:")
    try:
        # Connection 1: DDL
        with db.get_connection() as conn1:
            conn1.execute("CREATE TABLE shared_demo (id INT PRIMARY KEY, name TEXT);")

        # Connection 2: Insert
        with db.get_connection() as conn2:
            conn2.execute("INSERT INTO shared_demo VALUES (1, 'alpha');")

        # Connection 3: Insert more
        with db.get_connection() as conn3:
            conn3.execute("INSERT INTO shared_demo VALUES (2, 'beta');")

        # Connection 4: Query
        with db.get_connection() as conn4:
            rows = conn4.execute("SELECT id, name FROM shared_demo ORDER BY id;").fetchall()
            assert len(rows) == 2
            assert rows[0][1] == "alpha"
            assert rows[1][1] == "beta"
    finally:
        db.close()

    # After anchor is closed, a new connection to that URI finds an empty database
    new_conn = sqlite3.connect(db.db_path, uri=True)
    try:
        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            new_conn.execute("SELECT * FROM shared_demo;")
    finally:
        new_conn.close()


# =============================================================================
# 4. Disk Database Setup & WAL Mode Tests
# =============================================================================


def test_disk_database_directory_creation_and_wal_mode(tmp_path: Path) -> None:
    """Verifies directory creation and one-time WAL configuration for disk databases."""
    db_file = tmp_path / "nested" / "deeply" / "audit.db"
    assert not db_file.parent.exists()

    db = DatabaseManager(db_file)
    applied = db.initialize_database()
    assert 1 in applied

    # Directory was created
    assert db_file.parent.exists()
    assert db_file.exists()

    # Check that WAL mode was enabled on disk
    with db.get_connection() as conn:
        journal_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert journal_mode.lower() == "wal"

        foreign_keys = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        assert foreign_keys == 1

        busy_timeout = conn.execute("PRAGMA busy_timeout;").fetchone()[0]
        assert busy_timeout == 30000


# =============================================================================
# 5. Runtime JSON Capability Probe Tests
# =============================================================================


def test_json_runtime_check_success() -> None:
    """Verifies that runtime environment supports json_valid()."""
    db = DatabaseManager(":memory:")
    try:
        with db.get_connection() as conn:
            # Should not raise
            db._verify_json_support(conn)
    finally:
        db.close()


def test_json_runtime_check_failure_raises_sqlite_feature_error() -> None:
    """Verifies that SQLiteFeatureError is raised if json_valid is unavailable."""
    db = DatabaseManager(":memory:")
    try:
        conn = db.create_connection()

        class _MockConn:
            def execute(self, sql: str) -> None:
                raise sqlite3.OperationalError("no such function: json_valid")

        with pytest.raises(SQLiteFeatureError, match="lacks required JSON1 extension"):
            db._verify_json_support(_MockConn())  # type: ignore[arg-type]
    finally:
        conn.close()
        db.close()


# =============================================================================
# 6. Migration Framework & Checksum Tests
# =============================================================================


def test_deterministic_checksum_computation() -> None:
    """Verifies byte-level deterministic SHA-256 calculation."""
    stmts1 = (
        "CREATE TABLE test (id INT);",
        "INSERT INTO test VALUES ('value   with   spaces');",
    )
    h1 = compute_migration_checksum(1, "test_mig", stmts1)
    h2 = compute_migration_checksum(1, "test_mig", stmts1)
    assert h1 == h2

    # Preserves whitespace inside string literals
    stmts_altered_space = (
        "CREATE TABLE test (id INT);",
        "INSERT INTO test VALUES ('value with spaces');",
    )
    assert compute_migration_checksum(1, "test_mig", stmts_altered_space) != h1

    # Order sensitive
    stmts_reversed = (
        "INSERT INTO test VALUES ('value   with   spaces');",
        "CREATE TABLE test (id INT);",
    )
    assert compute_migration_checksum(1, "test_mig", stmts_reversed) != h1

    # Version sensitive
    assert compute_migration_checksum(2, "test_mig", stmts1) != h1


def test_migration_runner_applies_v1_schema() -> None:
    """Verifies fresh migration application and idempotent subsequent run."""
    db = DatabaseManager(":memory:")
    try:
        runner = MigrationRunner(db)
        applied = runner.migrate()
        assert applied == [1, 2, 3, 4, 5]

        # Verify schema_migrations record
        with db.get_connection() as conn:
            row1 = conn.execute(
                "SELECT version, name, checksum FROM schema_migrations WHERE version = 1;"
            ).fetchone()
            assert row1 is not None
            assert row1["version"] == 1
            assert row1["name"] == "initial_schema"
            assert row1["checksum"] == MIGRATION_V1.checksum

            row2 = conn.execute(
                "SELECT version, name, checksum FROM schema_migrations WHERE version = 2;"
            ).fetchone()
            assert row2 is not None
            assert row2["version"] == 2
            assert row2["name"] == "subresources_schema"
            assert row2["checksum"] == MIGRATION_V2.checksum

            row3 = conn.execute(
                "SELECT version, name, checksum FROM schema_migrations WHERE version = 3;"
            ).fetchone()
            assert row3 is not None
            assert row3["version"] == 3
            assert row3["name"] == "crawl_queue_schema"
            assert row3["checksum"] == MIGRATION_V3.checksum

        # Subsequent run is a no-op
        applied_again = runner.migrate()
        assert applied_again == []
    finally:
        db.close()


def test_migration_integrity_detection_on_tamper() -> None:
    """Verifies that modifying an already-applied migration triggers MigrationIntegrityError."""
    db = DatabaseManager(":memory:")
    try:
        runner = MigrationRunner(db)
        runner.migrate()

        # Construct a tampered migration v1
        tampered_v1 = Migration.create(
            version=1,
            name="initial_schema",
            statements=("CREATE TABLE tampered (id INT);",),
        )

        tampered_runner = MigrationRunner(db, migrations=[tampered_v1])
        with pytest.raises(MigrationIntegrityError, match="Migration checksum mismatch for v1"):
            tampered_runner.migrate()
    finally:
        db.close()


def test_migration_missing_from_code_raises_integrity_error() -> None:
    """Verifies detection when database contains a migration unknown to code."""
    db = DatabaseManager(":memory:")
    try:
        runner = MigrationRunner(db)
        runner.migrate()

        # Insert phantom migration v99 directly in database
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO schema_migrations "
                "VALUES (99, 'phantom', '2026-01-01T00:00:00Z', 'hash');"
            )

        with pytest.raises(MigrationIntegrityError, match="applied migration v99.*missing"):
            runner.migrate()
    finally:
        db.close()


def test_migration_atomic_rollback_on_failure() -> None:
    """Verifies that an error during a migration rolls back all statements cleanly."""
    db = DatabaseManager(":memory:")
    try:
        broken_migration = Migration.create(
            version=2,
            name="broken_migration",
            statements=(
                "CREATE TABLE rollback_test_ok (id INT PRIMARY KEY);",
                "INVALID SQL SYNTAX HERE THAT MUST FAIL;",
            ),
        )

        runner = MigrationRunner(db, migrations=[MIGRATION_V1, broken_migration])

        with pytest.raises(sqlite3.OperationalError):
            runner.migrate()

        # rollback_test_ok must NOT exist
        with db.get_connection() as conn:
            with pytest.raises(sqlite3.OperationalError, match="no such table"):
                conn.execute("SELECT * FROM rollback_test_ok;")

            # schema_migrations must not have version 2
            row = conn.execute(
                "SELECT version FROM schema_migrations WHERE version = 2;"
            ).fetchone()
            assert row is None
    finally:
        db.close()


# =============================================================================
# 7. Schema V1 Constraints & Business Rules Tests
# =============================================================================


def test_max_pages_reached_audit_status_accepted() -> None:
    """Verifies that max_pages_reached is accepted and invalid statuses are rejected."""
    db = DatabaseManager(":memory:")
    try:
        db.initialize_database()

        project_id = str(uuid.uuid4())
        audit_id_1 = str(uuid.uuid4())
        audit_id_2 = str(uuid.uuid4())

        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO projects (id, name, domain, created_at, updated_at, settings_json)
                VALUES (?, 'Proj', 'example.com', '2026-01-01', '2026-01-01', '{}');
                """,
                (project_id,),
            )
            # max_pages_reached is valid
            conn.execute(
                """
                INSERT INTO audit_runs (id, project_id, seed_url, status, started_at, config_json)
                VALUES (?, ?, 'https://example.com', 'max_pages_reached', '2026-01-01', '{}');
                """,
                (audit_id_1, project_id),
            )

            # completed is valid
            conn.execute(
                """
                INSERT INTO audit_runs (id, project_id, seed_url, status, started_at, config_json)
                VALUES (?, ?, 'https://example.com', 'completed', '2026-01-01', '{}');
                """,
                (audit_id_2, project_id),
            )

        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT status FROM audit_runs WHERE id = ?;", (audit_id_1,)
            ).fetchone()
            assert row["status"] == "max_pages_reached"

        # Invalid status rejected by CHECK constraint
        with pytest.raises(sqlite3.IntegrityError):
            with db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO audit_runs (
                        id, project_id, seed_url, status, started_at, config_json
                    ) VALUES (
                        'bad-id', ?, 'https://example.com', 'bogus_status', '2026-01-01', '{}'
                    );
                    """,
                    (project_id,),
                )
    finally:
        db.close()


def test_cross_audit_target_page_reference_blocked_by_trigger() -> None:
    """Verifies that cross-audit target references are aborted by triggers."""
    db = DatabaseManager(":memory:")
    try:
        db.initialize_database()

        p_id = str(uuid.uuid4())
        audit_1 = str(uuid.uuid4())
        audit_2 = str(uuid.uuid4())

        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO projects (id, name, domain, created_at, updated_at)
                VALUES (?, 'P', 'example.com', '2026-01-01', '2026-01-01');
                """,
                (p_id,),
            )
            conn.execute(
                """
                INSERT INTO audit_runs (id, project_id, seed_url, status, started_at, config_json)
                VALUES (?, ?, 'https://a.com', 'completed', '2026-01-01', '{}');
                """,
                (audit_1, p_id),
            )
            conn.execute(
                """
                INSERT INTO audit_runs (id, project_id, seed_url, status, started_at, config_json)
                VALUES (?, ?, 'https://b.com', 'completed', '2026-01-01', '{}');
                """,
                (audit_2, p_id),
            )

            # Page 1 in Audit 1
            conn.execute(
                """
                INSERT INTO pages (id, audit_run_id, url, final_url, crawled_at)
                VALUES (1, ?, 'https://a.com/p1', 'https://a.com/p1', '2026-01-01');
                """,
                (audit_1,),
            )
            # Page 2 in Audit 2
            conn.execute(
                """
                INSERT INTO pages (id, audit_run_id, url, final_url, crawled_at)
                VALUES (2, ?, 'https://b.com/p2', 'https://b.com/p2', '2026-01-01');
                """,
                (audit_2,),
            )

        # Attempt to insert link in Audit 1 pointing to Page 2 (belonging to Audit 2)
        match_msg = "Cross-audit target_page_id reference forbidden"
        with pytest.raises(sqlite3.IntegrityError, match=match_msg):
            with db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO links (
                        audit_run_id, source_page_id, target_page_id, url, raw_href,
                        is_internal, is_nofollow, is_sponsored, is_ugc
                    ) VALUES (?, 1, 2, 'https://b.com/p2', '/p2', 1, 0, 0, 0);
                    """,
                    (audit_1,),
                )
    finally:
        db.close()


def test_target_page_deletion_sets_null_and_preserves_url() -> None:
    """Verifies that deleting target page unlinks target_page_id without touching audit_run_id."""
    db = DatabaseManager(":memory:")
    try:
        db.initialize_database()

        p_id = str(uuid.uuid4())
        audit_id = str(uuid.uuid4())

        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO projects (id, name, domain, created_at, updated_at)
                VALUES (?, 'P', 'example.com', '2026-01-01', '2026-01-01');
                """,
                (p_id,),
            )
            conn.execute(
                """
                INSERT INTO audit_runs (id, project_id, seed_url, status, started_at, config_json)
                VALUES (?, ?, 'https://a.com', 'completed', '2026-01-01', '{}');
                """,
                (audit_id, p_id),
            )
            conn.execute(
                """
                INSERT INTO pages (id, audit_run_id, url, final_url, crawled_at)
                VALUES (10, ?, 'https://a.com/source', 'https://a.com/source', '2026-01-01');
                """,
                (audit_id,),
            )
            conn.execute(
                """
                INSERT INTO pages (id, audit_run_id, url, final_url, crawled_at)
                VALUES (20, ?, 'https://a.com/target', 'https://a.com/target', '2026-01-01');
                """,
                (audit_id,),
            )
            conn.execute(
                """
                INSERT INTO links (
                    id, audit_run_id, source_page_id, target_page_id, url, raw_href,
                    anchor_text, is_internal, is_nofollow, is_sponsored, is_ugc
                ) VALUES (500, ?, 10, 20, 'https://a.com/target', '/target', 'Target', 1, 0, 0, 0);
                """,
                (audit_id,),
            )

        # Delete Target Page (id=20)
        with db.transaction() as conn:
            conn.execute("DELETE FROM pages WHERE id = 20;")

        # Verify link behavior
        with db.get_connection() as conn:
            link = conn.execute(
                """
                SELECT id, audit_run_id, source_page_id, target_page_id, url, anchor_text
                FROM links WHERE id = 500;
                """
            ).fetchone()
            assert link is not None
            assert link["audit_run_id"] == audit_id  # audit_run_id NOT set to NULL
            assert link["source_page_id"] == 10
            assert link["target_page_id"] is None  # target_page_id correctly set to NULL
            assert link["url"] == "https://a.com/target"  # target URL preserved
            assert link["anchor_text"] == "Target"
    finally:
        db.close()


def test_audit_run_cascade_deletes_all_child_records() -> None:
    """Verifies that deleting an audit run cascades to pages, metadata, links, and issues."""
    db = DatabaseManager(":memory:")
    try:
        db.initialize_database()

        p_id = str(uuid.uuid4())
        audit_1 = str(uuid.uuid4())
        audit_2 = str(uuid.uuid4())

        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO projects (id, name, domain, created_at, updated_at)
                VALUES (?, 'P', 'example.com', '2026-01-01', '2026-01-01');
                """,
                (p_id,),
            )
            conn.execute(
                """
                INSERT INTO audit_runs (id, project_id, seed_url, status, started_at, config_json)
                VALUES (?, ?, 'https://a.com', 'completed', '2026-01-01', '{}');
                """,
                (audit_1, p_id),
            )
            conn.execute(
                """
                INSERT INTO audit_runs (id, project_id, seed_url, status, started_at, config_json)
                VALUES (?, ?, 'https://b.com', 'completed', '2026-01-01', '{}');
                """,
                (audit_2, p_id),
            )

            # Audit 1 records
            conn.execute(
                """
                INSERT INTO pages (id, audit_run_id, url, final_url, crawled_at)
                VALUES (1, ?, 'https://a.com/1', 'https://a.com/1', '2026-01-01');
                """,
                (audit_1,),
            )
            conn.execute(
                "INSERT INTO page_seo_metadata (page_id, audit_run_id) VALUES (1, ?);",
                (audit_1,),
            )
            conn.execute(
                """
                INSERT INTO links (
                    id, audit_run_id, source_page_id, url, raw_href,
                    is_internal, is_nofollow, is_sponsored, is_ugc
                ) VALUES (1, ?, 1, 'https://a.com/1', '/1', 1, 0, 0, 0);
                """,
                (audit_1,),
            )
            conn.execute(
                """
                INSERT INTO issues (
                    id, audit_run_id, page_id, code, category, severity, message, created_at
                ) VALUES (1, ?, 1, 'ERR', 'tech', 'critical', 'msg', '2026-01-01');
                """,
                (audit_1,),
            )

            # Audit 2 records
            conn.execute(
                """
                INSERT INTO pages (id, audit_run_id, url, final_url, crawled_at)
                VALUES (2, ?, 'https://b.com/2', 'https://b.com/2', '2026-01-01');
                """,
                (audit_2,),
            )

        # Delete Audit 1
        with db.transaction() as conn:
            conn.execute("DELETE FROM audit_runs WHERE id = ?;", (audit_1,))

        with db.get_connection() as conn:
            # Audit 1 children completely deleted
            p1_count = conn.execute(
                "SELECT COUNT(*) FROM pages WHERE audit_run_id = ?;", (audit_1,)
            ).fetchone()[0]
            assert p1_count == 0

            meta_count = conn.execute(
                "SELECT COUNT(*) FROM page_seo_metadata WHERE audit_run_id = ?;", (audit_1,)
            ).fetchone()[0]
            assert meta_count == 0

            links_count = conn.execute(
                "SELECT COUNT(*) FROM links WHERE audit_run_id = ?;", (audit_1,)
            ).fetchone()[0]
            assert links_count == 0

            issues_count = conn.execute(
                "SELECT COUNT(*) FROM issues WHERE audit_run_id = ?;", (audit_1,)
            ).fetchone()[0]
            assert issues_count == 0

            # Audit 2 children untouched
            p2_count = conn.execute(
                "SELECT COUNT(*) FROM pages WHERE audit_run_id = ?;", (audit_2,)
            ).fetchone()[0]
            assert p2_count == 1
    finally:
        db.close()


def test_duplicate_links_on_same_page_preserved() -> None:
    """Verifies that multiple occurrences of links on the same page are retained."""
    db = DatabaseManager(":memory:")
    try:
        db.initialize_database()

        p_id = str(uuid.uuid4())
        audit_id = str(uuid.uuid4())

        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO projects (id, name, domain, created_at, updated_at)
                VALUES (?, 'P', 'example.com', '2026-01-01', '2026-01-01');
                """,
                (p_id,),
            )
            conn.execute(
                """
                INSERT INTO audit_runs (id, project_id, seed_url, status, started_at, config_json)
                VALUES (?, ?, 'https://a.com', 'completed', '2026-01-01', '{}');
                """,
                (audit_id, p_id),
            )
            conn.execute(
                """
                INSERT INTO pages (id, audit_run_id, url, final_url, crawled_at)
                VALUES (1, ?, 'https://a.com/p', 'https://a.com/p', '2026-01-01');
                """,
                (audit_id,),
            )

            # 3 links on Page 1 pointing to same target URL with different anchor text
            for idx, anchor in enumerate(["Header Logo", "Body Link", "Footer Navigation"], 1):
                conn.execute(
                    """
                    INSERT INTO links (
                        id, audit_run_id, source_page_id, url, raw_href, anchor_text,
                        is_internal, is_nofollow, is_sponsored, is_ugc
                    ) VALUES (?, ?, 1, 'https://a.com/target', '/target', ?, 1, 0, 0, 0);
                    """,
                    (idx, audit_id, anchor),
                )

        with db.get_connection() as conn:
            rows = conn.execute(
                "SELECT id, anchor_text FROM links WHERE source_page_id = 1 ORDER BY id;"
            ).fetchall()
            assert len(rows) == 3
            assert [r["anchor_text"] for r in rows] == [
                "Header Logo",
                "Body Link",
                "Footer Navigation",
            ]
    finally:
        db.close()


def test_text_content_and_word_count_separated_in_metadata() -> None:
    """Verifies that text_content, word_count, and text_sample are distinct typed columns."""
    db = DatabaseManager(":memory:")
    try:
        db.initialize_database()

        p_id = str(uuid.uuid4())
        audit_id = str(uuid.uuid4())
        body_text = "This is a detailed paragraph of body text extracted from the document."

        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO projects (id, name, domain, created_at, updated_at)
                VALUES (?, 'P', 'example.com', '2026-01-01', '2026-01-01');
                """,
                (p_id,),
            )
            conn.execute(
                """
                INSERT INTO audit_runs (id, project_id, seed_url, status, started_at, config_json)
                VALUES (?, ?, 'https://a.com', 'completed', '2026-01-01', '{}');
                """,
                (audit_id, p_id),
            )
            conn.execute(
                """
                INSERT INTO pages (id, audit_run_id, url, final_url, crawled_at)
                VALUES (10, ?, 'https://a.com/p', 'https://a.com/p', '2026-01-01');
                """,
                (audit_id,),
            )
            conn.execute(
                """
                INSERT INTO page_seo_metadata (
                    page_id, audit_run_id, text_content, word_count, text_sample
                ) VALUES (10, ?, ?, ?, ?);
                """,
                (audit_id, body_text, 11, body_text[:20]),
            )

        with db.get_connection() as conn:
            row = conn.execute(
                """
                SELECT text_content, word_count, text_sample
                FROM page_seo_metadata WHERE page_id = 10;
                """
            ).fetchone()
            assert row["text_content"] == body_text
            assert isinstance(row["word_count"], int)
            assert row["word_count"] == 11
            assert row["text_sample"] == body_text[:20]
    finally:
        db.close()
