"""Comprehensive offline tests for Project and AuditRun repositories and models.

Verifies:
- AuditStatus enum parsing and validation
- Project data model serialization and row construction
- AuditRun data model serialization and CrawlConfig/CrawlStats reconstruction
- ProjectRepository CRUD: create, get, list with pagination, update, delete
- Cascade deletion of audit runs when a parent project is deleted
- AuditRunRepository CRUD: create pending, get by ID, list by project
- Status transitions including max_pages_reached, completed, cancelled, failed
- update_completion storing stats, errors, and discovered URLs
- mark_orphaned_as_interrupted for unclean application shutdowns
- Foreign key enforcement (linking audit run to nonexistent project fails)
- Dual mode operation: passing DatabaseManager or raw sqlite3.Connection
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

import pytest

from engine.crawler.crawler import CrawlConfig, CrawlStats
from engine.storage.database import DatabaseManager
from engine.storage.models import AuditRun, AuditStatus, Project
from engine.storage.repositories import AuditRunRepository, ProjectRepository


@pytest.fixture
def db() -> DatabaseManager:
    """Fixture providing an initialized shared in-memory database."""
    manager = DatabaseManager(":memory:")
    manager.initialize_database()
    yield manager
    manager.close()


# =============================================================================
# 1. Domain Model Tests
# =============================================================================


def test_audit_status_enum_values_and_parsing() -> None:
    """Verifies that AuditStatus accepts all valid statuses and rejects invalid ones."""
    assert AuditStatus.PENDING.value == "pending"
    assert AuditStatus.RUNNING.value == "running"
    assert AuditStatus.COMPLETED.value == "completed"
    assert AuditStatus.MAX_PAGES_REACHED.value == "max_pages_reached"
    assert AuditStatus.CANCELLED.value == "cancelled"
    assert AuditStatus.FAILED.value == "failed"
    assert AuditStatus.INTERRUPTED.value == "interrupted"

    # Case-insensitive from_str parsing
    assert AuditStatus.from_str("RUNNING") == AuditStatus.RUNNING
    assert AuditStatus.from_str("max_pages_reached") == AuditStatus.MAX_PAGES_REACHED

    with pytest.raises(ValueError, match="Invalid audit status 'unknown'"):
        AuditStatus.from_str("unknown")


def test_project_model_to_dict_and_from_row() -> None:
    """Verifies Project serialization, deserialization, and row parsing."""
    pid = str(uuid.uuid4())
    proj = Project(
        id=pid,
        name="Main Site",
        domain="example.com",
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T12:00:00Z",
        settings={"max_crawl_depth": 3, "custom_ua": "TestBot"},
    )

    data = proj.to_dict()
    assert data["id"] == pid
    assert data["name"] == "Main Site"
    assert data["settings"]["max_crawl_depth"] == 3

    # Construct from dict/row with JSON string settings
    row: dict[str, Any] = {
        "id": pid,
        "name": "Main Site",
        "domain": "example.com",
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T12:00:00Z",
        "settings_json": '{"tag": "seo"}',
    }
    from_row = Project.from_row(row)
    assert from_row.settings == {"tag": "seo"}

    # Fallback on corrupt settings_json
    row_corrupt = dict(row, settings_json="{broken json")
    from_corrupt = Project.from_row(row_corrupt)
    assert from_corrupt.settings == {}


def test_audit_run_model_to_dict_and_from_row() -> None:
    """Verifies AuditRun model roundtrip with CrawlConfig and CrawlStats."""
    aid = str(uuid.uuid4())
    pid = str(uuid.uuid4())
    cfg = CrawlConfig(seed_url="https://example.com", max_pages=25)
    stats = CrawlStats(pages_crawled=10, pages_success=9, pages_failed=1)

    run = AuditRun(
        id=aid,
        project_id=pid,
        seed_url="https://example.com",
        status=AuditStatus.MAX_PAGES_REACHED,
        started_at="2026-01-01T10:00:00Z",
        completed_at="2026-01-01T10:05:00Z",
        config=cfg,
        stats=stats,
        errors=["https://example.com/bad: 404"],
        discovered_urls=["https://example.com/p1", "https://example.com/p2"],
    )

    d = run.to_dict()
    assert d["status"] == "max_pages_reached"
    assert d["config"]["max_pages"] == 25
    assert d["stats"]["pages_crawled"] == 10

    # Reconstruct from row
    row: dict[str, Any] = {
        "id": aid,
        "project_id": pid,
        "seed_url": "https://example.com",
        "status": "max_pages_reached",
        "started_at": "2026-01-01T10:00:00Z",
        "completed_at": "2026-01-01T10:05:00Z",
        "config_json": '{"seed_url": "https://example.com", "max_pages": 25}',
        "stats_json": '{"pages_crawled": 10, "pages_success": 9, "pages_failed": 1}',
        "errors_json": '["https://example.com/bad: 404"]',
        "discovered_urls_json": '["https://example.com/p1"]',
    }
    reconstructed = AuditRun.from_row(row)
    assert reconstructed.status == AuditStatus.MAX_PAGES_REACHED
    assert isinstance(reconstructed.config, CrawlConfig)
    assert reconstructed.config.max_pages == 25
    assert isinstance(reconstructed.stats, CrawlStats)
    assert reconstructed.stats.pages_crawled == 10
    assert reconstructed.errors == ["https://example.com/bad: 404"]
    assert reconstructed.discovered_urls == ["https://example.com/p1"]


# =============================================================================
# 2. ProjectRepository Tests
# =============================================================================


def test_create_and_get_project(db: DatabaseManager) -> None:
    """Verifies creating a project and retrieving it by ID."""
    repo = ProjectRepository(db)

    proj = repo.create_project(
        name="Acme Corporate",
        domain="Acme.COM ",
        settings={"env": "production"},
    )

    assert proj.name == "Acme Corporate"
    assert proj.domain == "acme.com"  # Lowercased and stripped
    assert proj.settings == {"env": "production"}

    fetched = repo.get_project_by_id(proj.id)
    assert fetched is not None
    assert fetched.id == proj.id
    assert fetched.name == "Acme Corporate"
    assert fetched.domain == "acme.com"
    assert fetched.settings == {"env": "production"}


def test_create_project_with_custom_uuid(db: DatabaseManager) -> None:
    """Verifies creating a project with an explicit UUID."""
    repo = ProjectRepository(db)
    custom_id = str(uuid.uuid4())

    proj = repo.create_project("Custom Proj", "custom.org", project_id=custom_id)
    assert proj.id == custom_id

    fetched = repo.get_project_by_id(custom_id)
    assert fetched is not None
    assert fetched.id == custom_id


def test_create_project_validation_errors(db: DatabaseManager) -> None:
    """Verifies that invalid project names or domains are rejected."""
    repo = ProjectRepository(db)

    with pytest.raises(ValueError, match="Project name cannot be empty"):
        repo.create_project("   ", "example.com")

    with pytest.raises(ValueError, match="Project domain cannot be empty"):
        repo.create_project("Valid Name", "   ")


def test_get_project_not_found_returns_none(db: DatabaseManager) -> None:
    """Verifies that querying a nonexistent project ID returns None."""
    repo = ProjectRepository(db)
    assert repo.get_project_by_id("non-existent-id") is None


def test_list_projects_ordering_and_pagination(db: DatabaseManager) -> None:
    """Verifies list_projects ordering by created_at DESC and pagination."""
    repo = ProjectRepository(db)

    p1 = repo.create_project("P1", "p1.com")
    p2 = repo.create_project("P2", "p2.com")
    p3 = repo.create_project("P3", "p3.com")

    # All projects (newest first)
    all_projs = repo.list_projects()
    assert len(all_projs) == 3
    assert [p.id for p in all_projs] == [p3.id, p2.id, p1.id]

    # Pagination: limit 2, offset 1
    page = repo.list_projects(limit=2, offset=1)
    assert len(page) == 2
    assert [p.id for p in page] == [p2.id, p1.id]


def test_update_project(db: DatabaseManager) -> None:
    """Verifies updating project fields."""
    repo = ProjectRepository(db)
    proj = repo.create_project("Original", "orig.com", settings={"v": 1})

    # Partial update: name and settings
    updated = repo.update_project(
        proj.id,
        name="Updated Name",
        settings={"v": 2, "notify": True},
    )
    assert updated is not None
    assert updated.name == "Updated Name"
    assert updated.domain == "orig.com"
    assert updated.settings == {"v": 2, "notify": True}
    assert updated.updated_at >= proj.updated_at

    # Update domain
    updated2 = repo.update_project(proj.id, domain="NewDomain.COM")
    assert updated2 is not None
    assert updated2.domain == "newdomain.com"

    # Nonexistent returns None
    assert repo.update_project("fake-id", name="Test") is None

    # Empty name or domain raises ValueError
    with pytest.raises(ValueError, match="Project name cannot be empty"):
        repo.update_project(proj.id, name="   ")

    with pytest.raises(ValueError, match="Project domain cannot be empty"):
        repo.update_project(proj.id, domain="   ")


def test_delete_project_cascades_to_audit_runs(db: DatabaseManager) -> None:
    """Verifies that deleting a project cascades and removes associated audit runs."""
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)

    proj = p_repo.create_project("Delete Me", "deleteme.com")
    run = a_repo.create_audit_run(
        project_id=proj.id,
        seed_url="https://deleteme.com",
        config=CrawlConfig(seed_url="https://deleteme.com"),
    )

    # Both exist
    assert p_repo.get_project_by_id(proj.id) is not None
    assert a_repo.get_audit_run_by_id(run.id) is not None

    # Delete project
    deleted = p_repo.delete_project(proj.id)
    assert deleted is True

    # Both project and child audit run are deleted
    assert p_repo.get_project_by_id(proj.id) is None
    assert a_repo.get_audit_run_by_id(run.id) is None

    # Deleting nonexistent returns False
    assert p_repo.delete_project("fake-id") is False


def test_delete_audit_run_cascades_to_crawl_data(db: DatabaseManager) -> None:
    """Verifies that deleting an audit run removes it and its crawl data, leaving other runs intact."""
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)

    proj = p_repo.create_project("Run Delete Test", "rundelete.com")
    run1 = a_repo.create_audit_run(
        project_id=proj.id,
        seed_url="https://rundelete.com/1",
        config=CrawlConfig(seed_url="https://rundelete.com/1"),
    )
    run2 = a_repo.create_audit_run(
        project_id=proj.id,
        seed_url="https://rundelete.com/2",
        config=CrawlConfig(seed_url="https://rundelete.com/2"),
    )

    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO pages (audit_run_id, url, final_url, status_code, crawled_at) VALUES (?, ?, ?, ?, ?);",
            (run1.id, "https://rundelete.com/page1", "https://rundelete.com/page1", 200, "2026-11-23T00:00:00Z"),
        )
        conn.execute(
            "INSERT INTO pages (audit_run_id, url, final_url, status_code, crawled_at) VALUES (?, ?, ?, ?, ?);",
            (run2.id, "https://rundelete.com/page2", "https://rundelete.com/page2", 200, "2026-11-23T00:00:00Z"),
        )

    assert a_repo.get_audit_run_by_id(run1.id) is not None
    assert a_repo.get_audit_run_by_id(run2.id) is not None

    assert a_repo.delete_audit_run(run1.id) is True

    assert a_repo.get_audit_run_by_id(run1.id) is None
    assert a_repo.get_audit_run_by_id(run2.id) is not None
    assert p_repo.get_project_by_id(proj.id) is not None

    with db.get_connection() as conn:
        r1_pages = conn.execute("SELECT COUNT(*) FROM pages WHERE audit_run_id = ?;", (run1.id,)).fetchone()[0]
        r2_pages = conn.execute("SELECT COUNT(*) FROM pages WHERE audit_run_id = ?;", (run2.id,)).fetchone()[0]
        assert r1_pages == 0
        assert r2_pages == 1

    assert a_repo.delete_audit_run("non-existent-id") is False
    assert a_repo.delete_audit_run("") is False


# =============================================================================
# 3. AuditRunRepository Tests
# =============================================================================


def test_create_and_get_audit_run(db: DatabaseManager) -> None:
    """Verifies creating an audit run with initial pending status."""
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)

    proj = p_repo.create_project("Audit Test", "audit.com")
    cfg = CrawlConfig(seed_url="https://audit.com", max_pages=15, timeout=10.0)

    run = a_repo.create_audit_run(
        project_id=proj.id,
        seed_url="https://audit.com",
        config=cfg,
    )

    assert run.project_id == proj.id
    assert run.seed_url == "https://audit.com"
    assert run.status == AuditStatus.PENDING
    assert run.completed_at is None
    assert isinstance(run.config, CrawlConfig)
    assert run.config.max_pages == 15

    fetched = a_repo.get_audit_run_by_id(run.id)
    assert fetched is not None
    assert fetched.id == run.id
    assert fetched.status == AuditStatus.PENDING
    assert fetched.config.max_pages == 15


def test_create_audit_run_foreign_key_violation(db: DatabaseManager) -> None:
    """Verifies that creating an audit run with nonexistent project_id raises error."""
    a_repo = AuditRunRepository(db)
    cfg = CrawlConfig(seed_url="https://audit.com")

    fake_project_id = str(uuid.uuid4())
    with pytest.raises(sqlite3.IntegrityError):
        a_repo.create_audit_run(
            project_id=fake_project_id,
            seed_url="https://audit.com",
            config=cfg,
        )


def test_create_audit_run_input_validation(db: DatabaseManager) -> None:
    """Verifies validation on project_id and seed_url."""
    a_repo = AuditRunRepository(db)
    cfg = CrawlConfig(seed_url="https://audit.com")

    with pytest.raises(ValueError, match="project_id cannot be empty"):
        a_repo.create_audit_run("   ", "https://audit.com", cfg)

    with pytest.raises(ValueError, match="seed_url cannot be empty"):
        a_repo.create_audit_run(str(uuid.uuid4()), "   ", cfg)


def test_list_audit_runs_for_project(db: DatabaseManager) -> None:
    """Verifies listing audit runs for a specific project with pagination."""
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)

    p1 = p_repo.create_project("Project 1", "p1.com")
    p2 = p_repo.create_project("Project 2", "p2.com")

    cfg = CrawlConfig(seed_url="https://p1.com")
    r1 = a_repo.create_audit_run(p1.id, "https://p1.com", cfg)
    r2 = a_repo.create_audit_run(p1.id, "https://p1.com/sub", cfg)
    r3 = a_repo.create_audit_run(p2.id, "https://p2.com", cfg)

    p1_runs = a_repo.list_audit_runs_for_project(p1.id)
    assert len(p1_runs) == 2
    assert [r.id for r in p1_runs] == [r2.id, r1.id]

    p2_runs = a_repo.list_audit_runs_for_project(p2.id)
    assert len(p2_runs) == 1
    assert p2_runs[0].id == r3.id

    # Pagination
    paginated = a_repo.list_audit_runs_for_project(p1.id, limit=1, offset=1)
    assert len(paginated) == 1
    assert paginated[0].id == r1.id


def test_update_status_transitions(db: DatabaseManager) -> None:
    """Verifies status transitions to all valid audit statuses."""
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)

    proj = p_repo.create_project("P", "p.com")
    run = a_repo.create_audit_run(proj.id, "https://p.com", CrawlConfig("https://p.com"))

    # To running
    assert a_repo.update_status(run.id, AuditStatus.RUNNING) is True
    assert a_repo.get_audit_run_by_id(run.id).status == AuditStatus.RUNNING

    # To max_pages_reached
    assert a_repo.update_status(run.id, "max_pages_reached") is True
    assert a_repo.get_audit_run_by_id(run.id).status == AuditStatus.MAX_PAGES_REACHED

    # To completed
    assert a_repo.update_status(run.id, AuditStatus.COMPLETED) is True
    assert a_repo.get_audit_run_by_id(run.id).status == AuditStatus.COMPLETED

    # Completed audit is protected unless explicitly overridden
    with pytest.raises(ValueError, match="protected from modification"):
        a_repo.update_status(run.id, AuditStatus.CANCELLED)

    # To cancelled (explicit override)
    assert a_repo.update_status(run.id, AuditStatus.CANCELLED, allow_modify_completed=True) is True
    assert a_repo.get_audit_run_by_id(run.id).status == AuditStatus.CANCELLED

    # To failed
    assert a_repo.update_status(run.id, AuditStatus.FAILED) is True
    assert a_repo.get_audit_run_by_id(run.id).status == AuditStatus.FAILED

    # Invalid status raises ValueError
    with pytest.raises(ValueError, match="Invalid audit status 'invalid_status'"):
        a_repo.update_status(run.id, "invalid_status")

    # Nonexistent run returns False
    assert a_repo.update_status("fake-id", AuditStatus.RUNNING) is False


def test_update_completion(db: DatabaseManager) -> None:
    """Verifies update_completion updates status, stats, errors, and discovered URLs."""
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)

    proj = p_repo.create_project("P", "p.com")
    run = a_repo.create_audit_run(proj.id, "https://p.com", CrawlConfig("https://p.com"))

    stats = CrawlStats(
        pages_crawled=20,
        pages_success=18,
        pages_failed=2,
        duration_seconds=5.25,
    )
    errors = ["https://p.com/404: Not Found", "https://p.com/500: Server Error"]
    discovered = {"https://p.com/1", "https://p.com/2"}

    success = a_repo.update_completion(
        audit_run_id=run.id,
        status=AuditStatus.MAX_PAGES_REACHED,
        completed_at="2026-01-01T15:30:00Z",
        stats=stats,
        errors=errors,
        discovered_urls=discovered,
    )
    assert success is True

    fetched = a_repo.get_audit_run_by_id(run.id)
    assert fetched is not None
    assert fetched.status == AuditStatus.MAX_PAGES_REACHED
    assert fetched.completed_at == "2026-01-01T15:30:00Z"
    assert isinstance(fetched.stats, CrawlStats)
    assert fetched.stats.pages_crawled == 20
    assert fetched.stats.duration_seconds == 5.25
    assert fetched.errors == errors
    assert fetched.discovered_urls == ["https://p.com/1", "https://p.com/2"]


def test_mark_orphaned_as_interrupted(db: DatabaseManager) -> None:
    """Verifies that only 'running' audits are marked 'interrupted' on recovery."""
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)

    proj = p_repo.create_project("P", "p.com")
    cfg = CrawlConfig("https://p.com")

    # Run 1: pending (should NOT be touched)
    r_pending = a_repo.create_audit_run(proj.id, "https://p.com/1", cfg)

    # Run 2: running (MUST be marked interrupted)
    r_running1 = a_repo.create_audit_run(proj.id, "https://p.com/2", cfg)
    a_repo.update_status(r_running1.id, AuditStatus.RUNNING)

    # Run 3: running (MUST be marked interrupted)
    r_running2 = a_repo.create_audit_run(proj.id, "https://p.com/3", cfg)
    a_repo.update_status(r_running2.id, AuditStatus.RUNNING)

    # Run 4: completed (should NOT be touched)
    r_completed = a_repo.create_audit_run(proj.id, "https://p.com/4", cfg)
    a_repo.update_status(r_completed.id, AuditStatus.COMPLETED)

    # Execute recovery pass
    interrupted_count = a_repo.mark_orphaned_as_interrupted()
    assert interrupted_count == 2

    # Verify states
    assert a_repo.get_audit_run_by_id(r_pending.id).status == AuditStatus.PENDING
    assert a_repo.get_audit_run_by_id(r_completed.id).status == AuditStatus.COMPLETED

    r1_updated = a_repo.get_audit_run_by_id(r_running1.id)
    assert r1_updated.status == AuditStatus.INTERRUPTED
    assert r1_updated.completed_at is not None
    assert any("interrupted" in err.lower() for err in r1_updated.errors)

    r2_updated = a_repo.get_audit_run_by_id(r_running2.id)
    assert r2_updated.status == AuditStatus.INTERRUPTED

    # Second pass finds 0 orphans
    assert a_repo.mark_orphaned_as_interrupted() == 0


def test_repositories_with_manual_connection(db: DatabaseManager) -> None:
    """Verifies that repositories can operate using an existing raw sqlite3.Connection."""
    with db.transaction() as conn:
        p_repo = ProjectRepository(conn)
        a_repo = AuditRunRepository(conn)

        proj = p_repo.create_project("Tx Proj", "tx.org")
        run = a_repo.create_audit_run(
            proj.id,
            "https://tx.org",
            CrawlConfig("https://tx.org"),
        )
        assert proj.id is not None
        assert run.id is not None

    # Verify committed
    p_repo_query = ProjectRepository(db)
    assert p_repo_query.get_project_by_id(proj.id) is not None


def test_audit_runs_count_and_pagination(db: DatabaseManager) -> None:
    """Verifies count_audit_runs and list_all_audit_runs across projects and with pagination."""
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)

    # Initial empty state
    assert a_repo.count_audit_runs() == 0
    assert a_repo.list_all_audit_runs() == []

    p1 = p_repo.create_project("Project 1", "p1.example.com")
    p2 = p_repo.create_project("Project 2", "p2.example.com")

    # Add 3 runs to p1
    r1_1 = a_repo.create_audit_run(p1.id, "https://p1.example.com/1", CrawlConfig("https://p1.example.com/1"))
    r1_2 = a_repo.create_audit_run(p1.id, "https://p1.example.com/2", CrawlConfig("https://p1.example.com/2"))
    r1_3 = a_repo.create_audit_run(p1.id, "https://p1.example.com/3", CrawlConfig("https://p1.example.com/3"))

    # Add 2 runs to p2
    r2_1 = a_repo.create_audit_run(p2.id, "https://p2.example.com/1", CrawlConfig("https://p2.example.com/1"))
    r2_2 = a_repo.create_audit_run(p2.id, "https://p2.example.com/2", CrawlConfig("https://p2.example.com/2"))

    # Total counts
    assert a_repo.count_audit_runs() == 5
    assert a_repo.count_audit_runs(p1.id) == 3
    assert a_repo.count_audit_runs(p2.id) == 2
    assert a_repo.count_audit_runs("non-existent-uuid") == 0

    # Paginated listing across all projects
    page1 = a_repo.list_all_audit_runs(limit=2, offset=0)
    assert len(page1) == 2

    page2 = a_repo.list_all_audit_runs(limit=2, offset=2)
    assert len(page2) == 2

    page3 = a_repo.list_all_audit_runs(limit=2, offset=4)
    assert len(page3) == 1

    page4 = a_repo.list_all_audit_runs(limit=2, offset=10)
    assert len(page4) == 0

    # Ensure all 5 unique runs retrieved without duplication across pages
    all_retrieved_ids = [r.id for r in page1] + [r.id for r in page2] + [r.id for r in page3]
    assert len(all_retrieved_ids) == 5
    assert len(set(all_retrieved_ids)) == 5
    expected_ids = {r1_1.id, r1_2.id, r1_3.id, r2_1.id, r2_2.id}
    assert set(all_retrieved_ids) == expected_ids

    # Unlimited (limit=None) across all projects and with offset
    all_runs = a_repo.list_all_audit_runs(limit=None)
    assert len(all_runs) == 5
    assert [r.id for r in all_runs] == [r.id for r in sorted(all_runs, key=lambda x: x.started_at, reverse=True)]

    offset_runs = a_repo.list_all_audit_runs(limit=None, offset=2)
    assert len(offset_runs) == 3
    assert [r.id for r in offset_runs] == [r.id for r in all_runs[2:]]

    # Unlimited (limit=None) for a specific project
    p1_all_runs = a_repo.list_audit_runs_for_project(p1.id, limit=None)
    assert len(p1_all_runs) == 3
    assert {r.id for r in p1_all_runs} == {r1_1.id, r1_2.id, r1_3.id}

    p1_offset_runs = a_repo.list_audit_runs_for_project(p1.id, limit=None, offset=1)
    assert len(p1_offset_runs) == 2
    assert [r.id for r in p1_offset_runs] == [r.id for r in p1_all_runs[1:]]


# =============================================================================
# 4. Stage B: Discovered URLs Memory Optimization Tests
# =============================================================================


def test_stage_b_lazy_discovered_urls_and_total_count(db: DatabaseManager) -> None:
    """Verifies AuditRun lazy discovered URLs deserialization and total count calculation."""
    aid = str(uuid.uuid4())
    pid = str(uuid.uuid4())
    row_data = {
        "id": aid,
        "project_id": pid,
        "seed_url": "https://example.com",
        "status": "completed",
        "started_at": "2026-01-01T10:00:00Z",
        "completed_at": "2026-01-01T10:05:00Z",
        "config_json": '{"seed_url": "https://example.com"}',
        "stats_json": '{"pages_crawled": 5, "urls_discovered": 500}',
        "errors_json": "[]",
        "discovered_urls_json": '["https://example.com/p1", "https://example.com/p2"]',
        "discovered_urls_count": 2,
    }

    # Case 1: include_discovered_urls=False (metadata mode)
    run_meta = AuditRun.from_row(row_data, include_discovered_urls=False)
    assert run_meta.discovered_urls == []
    # stats.urls_discovered has priority when > 0
    assert run_meta.total_discovered_urls == 500
    assert run_meta.is_discovered_urls_complete is False
    assert run_meta.to_dict()["discovered_urls_count"] == 500
    assert run_meta.to_dict()["discovered_urls"] == []
    assert run_meta.to_dict()["discovered_urls_complete"] is False

    # Case 2: include_discovered_urls=True (inspection mode with sample)
    run_full = AuditRun.from_row(row_data, include_discovered_urls=True)
    assert run_full.discovered_urls == ["https://example.com/p1", "https://example.com/p2"]
    assert run_full.total_discovered_urls == 500
    assert run_full.is_discovered_urls_complete is False
    assert run_full.to_dict()["discovered_urls_count"] == 500
    assert run_full.to_dict()["discovered_urls_complete"] is False
    assert len(run_full.to_dict()["discovered_urls"]) == 2

    # Case 3: stats.urls_discovered is 0, falls back to discovered_urls_count
    row_no_stats = dict(row_data, stats_json='{"pages_crawled": 1, "urls_discovered": 0}')
    run_fallback = AuditRun.from_row(row_no_stats, include_discovered_urls=False)
    assert run_fallback.discovered_urls == []
    assert run_fallback.total_discovered_urls == 2

    # Case 4: discovered_urls_count is None, falls back to in-memory len(discovered_urls)
    row_in_mem = dict(row_data, stats_json="{}", discovered_urls_count=None)
    run_in_mem = AuditRun.from_row(row_in_mem, include_discovered_urls=True)
    assert run_in_mem.total_discovered_urls == 2
    assert run_in_mem.is_discovered_urls_complete is True


def test_stage_b_new_audit_exactly_1000_urls(db: DatabaseManager) -> None:
    """Verifies that an audit with exactly 1,000 URLs is stored completely with complete=True."""
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)

    proj = p_repo.create_project("Exact 1000 Proj", "exact1000.com")
    run = a_repo.create_audit_run(proj.id, "https://exact1000.com", CrawlConfig("https://exact1000.com"))

    urls = [f"https://exact1000.com/page-{i:04d}" for i in range(1000)]
    stats = CrawlStats(pages_crawled=50, urls_discovered=1000)

    success = a_repo.update_completion(
        audit_run_id=run.id,
        status=AuditStatus.COMPLETED,
        stats=stats,
        discovered_urls=urls,
    )
    assert success is True

    # Retrieve with include_discovered_urls=True
    full_run = a_repo.get_audit_run_by_id(run.id, include_discovered_urls=True)
    assert full_run is not None
    assert len(full_run.discovered_urls) == 1000
    assert full_run.total_discovered_urls == 1000
    assert full_run.is_discovered_urls_complete is True
    assert full_run.is_stored_discovered_urls_complete is True
    assert full_run.to_dict()["discovered_urls_complete"] is True

    # Check stats flags
    assert isinstance(full_run.stats, CrawlStats) or isinstance(full_run.stats, dict)


def test_stage_b_new_audit_over_1000_urls_explicit_completeness(db: DatabaseManager) -> None:
    """Verifies that audits with > 1,000 URLs explicitly mark stored collections as sampled and incomplete."""
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)

    proj = p_repo.create_project("Big Proj", "bigsample.com")
    run = a_repo.create_audit_run(proj.id, "https://bigsample.com", CrawlConfig("https://bigsample.com"))

    urls = [f"https://bigsample.com/page-{i:04d}" for i in range(1500)]
    stats = CrawlStats(pages_crawled=80, urls_discovered=1500)

    a_repo.update_completion(
        audit_run_id=run.id,
        status=AuditStatus.COMPLETED,
        stats=stats,
        discovered_urls=urls,
    )

    # 1. Inspection mode (include_discovered_urls=True)
    full_run = a_repo.get_audit_run_by_id(run.id, include_discovered_urls=True)
    assert full_run is not None
    # Stored URLs bounded to 1,000
    assert len(full_run.discovered_urls) == 1000
    # Authoritative count is exact
    assert full_run.total_discovered_urls == 1500
    # Explicit completeness indicators confirm sampling
    assert full_run.is_discovered_urls_complete is False
    assert full_run.is_stored_discovered_urls_complete is False
    assert full_run.to_dict()["discovered_urls_complete"] is False
    assert full_run.to_dict()["discovered_urls_count"] == 1500

    # 2. Metadata mode (include_discovered_urls=False)
    meta_run = a_repo.get_audit_run_by_id(run.id, include_discovered_urls=False)
    assert meta_run is not None
    assert meta_run.discovered_urls == []
    assert meta_run.total_discovered_urls == 1500
    assert meta_run.is_discovered_urls_complete is False
    assert meta_run.is_stored_discovered_urls_complete is False
    assert meta_run.to_dict()["discovered_urls_complete"] is False


def test_stage_b_legacy_record_complete_list_retrieval_and_fallback(db: DatabaseManager) -> None:
    """Verifies full retrieval of legacy records holding complete URL lists and resilient count fallback."""
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)

    proj = p_repo.create_project("Legacy Complete Proj", "legacycomplete.com")
    aid1 = str(uuid.uuid4())
    aid2 = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    legacy_urls = [f"https://legacycomplete.com/item-{i}" for i in range(250)]
    legacy_json = json.dumps(legacy_urls)

    with db.get_connection() as conn:
        # Legacy record 1: stats_json has NO urls_discovered key
        conn.execute(
            """
            INSERT INTO audit_runs (
                id, project_id, seed_url, status, started_at, completed_at,
                config_json, stats_json, errors_json, discovered_urls_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                aid1,
                proj.id,
                "https://legacycomplete.com/1",
                "completed",
                now,
                now,
                '{"seed_url": "https://legacycomplete.com/1"}',
                '{"pages_crawled": 50}',
                "[]",
                legacy_json,
            ),
        )
        # Legacy record 2: stats_json contains "urls_discovered": 0 while JSON array is non-empty
        conn.execute(
            """
            INSERT INTO audit_runs (
                id, project_id, seed_url, status, started_at, completed_at,
                config_json, stats_json, errors_json, discovered_urls_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                aid2,
                proj.id,
                "https://legacycomplete.com/2",
                "completed",
                now,
                now,
                '{"seed_url": "https://legacycomplete.com/2"}',
                '{"pages_crawled": 50, "urls_discovered": 0}',
                "[]",
                legacy_json,
            ),
        )

    # 1. Full retrieval of legacy record 1 (stats missing urls_discovered)
    run1_full = a_repo.get_audit_run_by_id(aid1, include_discovered_urls=True)
    assert run1_full is not None
    assert len(run1_full.discovered_urls) == 250
    assert run1_full.total_discovered_urls == 250
    assert run1_full.is_discovered_urls_complete is True
    assert run1_full.is_stored_discovered_urls_complete is True
    assert run1_full.to_dict()["discovered_urls_complete"] is True

    # 2. Metadata retrieval of legacy record 1
    run1_meta = a_repo.get_audit_run_by_id(aid1, include_discovered_urls=False)
    assert run1_meta is not None
    assert run1_meta.discovered_urls == []
    assert run1_meta.total_discovered_urls == 250
    assert run1_meta.is_stored_discovered_urls_complete is True

    # 3. Full retrieval of legacy record 2 (stats has urls_discovered: 0)
    run2_full = a_repo.get_audit_run_by_id(aid2, include_discovered_urls=True)
    assert run2_full is not None
    assert len(run2_full.discovered_urls) == 250
    assert run2_full.total_discovered_urls == 250
    assert run2_full.is_discovered_urls_complete is True

    # 4. Metadata retrieval of legacy record 2 (must NOT return 0!)
    run2_meta = a_repo.get_audit_run_by_id(aid2, include_discovered_urls=False)
    assert run2_meta is not None
    assert run2_meta.discovered_urls == []
    assert run2_meta.total_discovered_urls == 250
    assert run2_meta.to_dict()["discovered_urls_count"] == 250


def test_stage_b_count_fallback_matrix() -> None:
    """Verifies that total_discovered_urls never returns zero when URLs exist in any layer."""
    aid = str(uuid.uuid4())
    pid = str(uuid.uuid4())
    cfg = CrawlConfig("https://example.com")

    # Case A: Modern crawl with stats > 0
    run_modern = AuditRun(
        id=aid, project_id=pid, seed_url="https://example.com", status=AuditStatus.COMPLETED,
        started_at="", completed_at="", config=cfg,
        stats=CrawlStats(urls_discovered=5000), discovered_urls_count=1000, discovered_urls=[],
    )
    assert run_modern.total_discovered_urls == 5000

    # Case B: Legacy stats=0, SQL count > 0, in-memory empty
    run_sql = AuditRun(
        id=aid, project_id=pid, seed_url="https://example.com", status=AuditStatus.COMPLETED,
        started_at="", completed_at="", config=cfg,
        stats=CrawlStats(urls_discovered=0), discovered_urls_count=42, discovered_urls=[],
    )
    assert run_sql.total_discovered_urls == 42

    # Case C: Legacy stats missing/0, SQL count None, in-memory non-empty
    run_mem = AuditRun(
        id=aid, project_id=pid, seed_url="https://example.com", status=AuditStatus.COMPLETED,
        started_at="", completed_at="", config=cfg,
        stats=CrawlStats(urls_discovered=0), discovered_urls_count=None, discovered_urls=["u1", "u2", "u3"],
    )
    assert run_mem.total_discovered_urls == 3

    # Case D: Empty audit (actually 0 discovered)
    run_empty = AuditRun(
        id=aid, project_id=pid, seed_url="https://example.com", status=AuditStatus.COMPLETED,
        started_at="", completed_at="", config=cfg,
        stats=CrawlStats(urls_discovered=0), discovered_urls_count=0, discovered_urls=[],
    )
    assert run_empty.total_discovered_urls == 0
    assert run_empty.is_discovered_urls_complete is True


def test_stage_b_update_completion_bounds_large_crawls(db: DatabaseManager) -> None:
    """Verifies that large discovered URL sets are bounded in SQLite while preserving exact stats count."""
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)

    proj = p_repo.create_project("Big Project", "big.com")
    run = a_repo.create_audit_run(proj.id, "https://big.com", CrawlConfig("https://big.com"))

    # Generate 2,500 discovered URLs
    urls = [f"https://big.com/item-{i}" for i in range(2500)]
    stats = CrawlStats(pages_crawled=100, urls_discovered=2500)

    success = a_repo.update_completion(
        audit_run_id=run.id,
        status=AuditStatus.COMPLETED,
        stats=stats,
        discovered_urls=urls,
    )
    assert success is True

    # Check direct database content
    with db.get_connection() as conn:
        row = conn.execute(
            "SELECT stats_json, discovered_urls_json, json_array_length(discovered_urls_json) as array_len FROM audit_runs WHERE id = ?;",
            (run.id,),
        ).fetchone()
        assert row is not None
        stored_stats = json.loads(row["stats_json"])
        assert stored_stats["urls_discovered"] == 2500
        # Discovered URLs should be bounded to 1,000 items in SQLite
        assert row["array_len"] == 1000
        stored_urls = json.loads(row["discovered_urls_json"])
        assert len(stored_urls) == 1000

    # Retrieve with get_audit_run_by_id (default include_discovered_urls=True)
    full_run = a_repo.get_audit_run_by_id(run.id)
    assert full_run is not None
    assert len(full_run.discovered_urls) == 1000
    assert full_run.total_discovered_urls == 2500
    assert full_run.to_dict()["discovered_urls_count"] == 2500

    # Retrieve with get_audit_run_by_id (include_discovered_urls=False)
    meta_run = a_repo.get_audit_run_by_id(run.id, include_discovered_urls=False)
    assert meta_run is not None
    assert meta_run.discovered_urls == []
    assert meta_run.total_discovered_urls == 2500
    assert meta_run.to_dict()["discovered_urls_count"] == 2500


def test_stage_b_list_audit_runs_skips_deserialization(db: DatabaseManager) -> None:
    """Verifies that listing audit runs defaults to include_discovered_urls=False for memory safety."""
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)

    proj = p_repo.create_project("Listing Project", "listing.com")
    run1 = a_repo.create_audit_run(proj.id, "https://listing.com/1", CrawlConfig("https://listing.com/1"))
    run2 = a_repo.create_audit_run(proj.id, "https://listing.com/2", CrawlConfig("https://listing.com/2"))

    urls1 = [f"https://listing.com/1/u-{i}" for i in range(50)]
    urls2 = [f"https://listing.com/2/u-{i}" for i in range(75)]

    a_repo.update_completion(run1.id, AuditStatus.COMPLETED, stats=CrawlStats(urls_discovered=50), discovered_urls=urls1)
    a_repo.update_completion(run2.id, AuditStatus.COMPLETED, stats=CrawlStats(urls_discovered=75), discovered_urls=urls2)

    # list_audit_runs_for_project (default include_discovered_urls=False)
    runs = a_repo.list_audit_runs_for_project(proj.id)
    assert len(runs) == 2
    for r in runs:
        assert r.discovered_urls == []
        assert r.total_discovered_urls in (50, 75)
        assert r.to_dict()["discovered_urls_count"] in (50, 75)

    # list_all_audit_runs (default include_discovered_urls=False)
    all_runs = a_repo.list_all_audit_runs()
    assert len(all_runs) >= 2
    for r in all_runs:
        assert r.discovered_urls == []

    # Explicit include_discovered_urls=True
    runs_with_urls = a_repo.list_audit_runs_for_project(proj.id, include_discovered_urls=True)
    assert len(runs_with_urls) == 2
    by_id = {r.id: r for r in runs_with_urls}
    assert len(by_id[run1.id].discovered_urls) == 50
    assert len(by_id[run2.id].discovered_urls) == 75


def test_stage_b_legacy_audit_record_fallback(db: DatabaseManager) -> None:
    """Verifies backward compatibility with older database records where stats had no urls_discovered."""
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)

    proj = p_repo.create_project("Legacy Proj", "legacy.com")
    aid = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    # Insert raw legacy record: stats_json has no urls_discovered, but discovered_urls_json has 3 items
    with db.get_connection() as conn:
        conn.execute(
            """
            INSERT INTO audit_runs (
                id, project_id, seed_url, status, started_at, completed_at,
                config_json, stats_json, errors_json, discovered_urls_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                aid,
                proj.id,
                "https://legacy.com",
                "completed",
                now,
                now,
                '{"seed_url": "https://legacy.com"}',
                '{"pages_crawled": 3}',  # No urls_discovered
                "[]",
                '["https://legacy.com/a", "https://legacy.com/b", "https://legacy.com/c"]',
            ),
        )

    # Query with default include_discovered_urls=False
    runs = a_repo.list_audit_runs_for_project(proj.id)
    assert len(runs) == 1
    legacy_run = runs[0]
    assert legacy_run.id == aid
    assert legacy_run.discovered_urls == []
    # SQL json_array_length successfully extracted 3 as discovered_urls_count
    assert legacy_run.discovered_urls_count == 3
    assert legacy_run.total_discovered_urls == 3
    assert legacy_run.to_dict()["discovered_urls_count"] == 3


def test_stage_b_ten_mandatory_regression_scenarios(db: DatabaseManager) -> None:
    """Verifies all mandatory regression scenarios for count and completeness semantics."""
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)
    proj = p_repo.create_project("Mandatory Scenarios Proj", "scenarios.com")
    now = datetime.now(timezone.utc).isoformat()

    def insert_raw_audit(aid: str, seed: str, stats_json: str, urls_json: str) -> None:
        with db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO audit_runs (
                    id, project_id, seed_url, status, started_at, completed_at,
                    config_json, stats_json, errors_json, discovered_urls_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    aid,
                    proj.id,
                    seed,
                    "completed",
                    now,
                    now,
                    json.dumps({"seed_url": seed}),
                    stats_json,
                    "[]",
                    urls_json,
                ),
            )

    urls_250 = [f"https://scenarios.com/u{i}" for i in range(250)]

    # 1. Stats count 250; SQL array length 250
    aid1 = str(uuid.uuid4())
    insert_raw_audit(aid1, "https://scenarios.com/1", json.dumps({"pages_crawled": 50, "urls_discovered": 250}), json.dumps(urls_250))
    run1 = a_repo.get_audit_run_by_id(aid1, include_discovered_urls=False)
    assert run1 is not None
    assert run1.total_discovered_urls == 250
    assert run1.discovered_urls_complete is True
    assert run1.to_dict()["discovered_urls_complete"] is True

    # 2. Stats count 0; SQL array length 250
    aid2 = str(uuid.uuid4())
    insert_raw_audit(aid2, "https://scenarios.com/2", json.dumps({"pages_crawled": 50, "urls_discovered": 0}), json.dumps(urls_250))
    run2 = a_repo.get_audit_run_by_id(aid2, include_discovered_urls=False)
    assert run2 is not None
    assert run2.total_discovered_urls == 250
    assert run2.discovered_urls_complete is True
    assert run2.to_dict()["discovered_urls_complete"] is True

    # 3. Stats count missing; SQL array length 250
    aid3 = str(uuid.uuid4())
    insert_raw_audit(aid3, "https://scenarios.com/3", json.dumps({"pages_crawled": 50}), json.dumps(urls_250))
    run3 = a_repo.get_audit_run_by_id(aid3, include_discovered_urls=False)
    assert run3 is not None
    assert run3.total_discovered_urls == 250
    assert run3.discovered_urls_complete is True
    assert run3.to_dict()["discovered_urls_complete"] is True

    # 4. Stats count 250; SQL array length 0
    aid4 = str(uuid.uuid4())
    insert_raw_audit(aid4, "https://scenarios.com/4", json.dumps({"pages_crawled": 50, "urls_discovered": 250}), "[]")
    run4 = a_repo.get_audit_run_by_id(aid4, include_discovered_urls=False)
    assert run4 is not None
    assert run4.total_discovered_urls == 250
    assert run4.discovered_urls_complete is False
    assert run4.to_dict()["discovered_urls_complete"] is False

    # 5. Legacy record: stats count 100; complete SQL array length 250
    aid5 = str(uuid.uuid4())
    insert_raw_audit(aid5, "https://scenarios.com/5", json.dumps({"pages_crawled": 50, "urls_discovered": 100}), json.dumps(urls_250))
    run5 = a_repo.get_audit_run_by_id(aid5, include_discovered_urls=False)
    assert run5 is not None
    assert run5.total_discovered_urls == 250
    assert run5.discovered_urls_complete is True
    assert run5.to_dict()["discovered_urls_complete"] is True

    # 6. Stats count missing; full in-memory list length 250
    cfg = CrawlConfig("https://scenarios.com/6")
    run6 = AuditRun(
        id=str(uuid.uuid4()), project_id=proj.id, seed_url="https://scenarios.com/6",
        status=AuditStatus.COMPLETED, started_at=now, completed_at=now, config=cfg,
        stats=CrawlStats(), discovered_urls_count=None, discovered_urls=urls_250,
    )
    assert run6.total_discovered_urls == 250
    assert run6.discovered_urls_complete is True
    assert run6.to_dict()["discovered_urls_complete"] is True

    # 7. Modern sampled record: exact total 2500; stored sample length 1000; sampling metadata true
    aid7 = str(uuid.uuid4())
    urls_1000 = [f"https://scenarios.com/sample{i}" for i in range(1000)]
    insert_raw_audit(
        aid7,
        "https://scenarios.com/7",
        json.dumps({"pages_crawled": 100, "urls_discovered": 2500, "discovered_urls_sampled": True, "discovered_urls_sample_limit": 1000}),
        json.dumps(urls_1000),
    )
    run7 = a_repo.get_audit_run_by_id(aid7, include_discovered_urls=False)
    assert run7 is not None
    assert run7.total_discovered_urls == 2500
    assert run7.discovered_urls_complete is False
    assert run7.to_dict()["discovered_urls_complete"] is False

    # 8. Modern record with an absent/empty stored URL list but authoritative stats count 250
    aid8 = str(uuid.uuid4())
    insert_raw_audit(
        aid8,
        "https://scenarios.com/8",
        json.dumps({"pages_crawled": 20, "urls_discovered": 250, "discovered_urls_sampled": False}),
        "[]",
    )
    run8 = a_repo.get_audit_run_by_id(aid8, include_discovered_urls=False)
    assert run8 is not None
    assert run8.total_discovered_urls == 250
    assert run8.discovered_urls_complete is False
    assert run8.to_dict()["discovered_urls_complete"] is False

    # 9. Metadata-only retrieval versus full-list retrieval must report the same persisted completeness and exact total
    run7_full = a_repo.get_audit_run_by_id(aid7, include_discovered_urls=True)
    assert run7_full is not None
    assert run7_full.total_discovered_urls == run7.total_discovered_urls == 2500
    assert run7_full.discovered_urls_complete == run7.discovered_urls_complete is False
    assert run7_full.to_dict()["discovered_urls_complete"] == run7.to_dict()["discovered_urls_complete"] is False

    run5_full = a_repo.get_audit_run_by_id(aid5, include_discovered_urls=True)
    assert run5_full is not None
    assert run5_full.total_discovered_urls == run5.total_discovered_urls == 250
    assert run5_full.discovered_urls_complete == run5.discovered_urls_complete is True
    assert run5_full.to_dict()["discovered_urls_complete"] == run5.to_dict()["discovered_urls_complete"] is True

    # 10. to_dict() must expose the exact same contract for discovered_urls_complete across all cases
    for r in [run1, run2, run3, run4, run5, run6, run7, run8, run7_full, run5_full]:
        assert r.to_dict()["discovered_urls_complete"] == r.discovered_urls_complete
