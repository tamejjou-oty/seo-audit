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

import sqlite3
import uuid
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

    # To cancelled
    assert a_repo.update_status(run.id, AuditStatus.CANCELLED) is True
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
