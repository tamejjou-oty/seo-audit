"""Regression tests for D: storage paths, historical audit protection, and JS renderer guards."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from engine.crawler.crawler import CrawlConfig, CrawlStats
from engine.crawler.js_renderer import (
    BLOCKED_RESOURCE_TYPES,
    DEFAULT_MAX_CONCURRENT_RENDERS,
    _RENDER_SEMAPHORE,
)
from engine.storage.database import DatabaseManager
from engine.storage.models import AuditStatus, IssueRecord
from engine.storage.paths import (
    DEFAULT_DATA_DIR,
    DEFAULT_DB_PATH,
    DEFAULT_EXPORTS_DIR,
    DEFAULT_LOGS_DIR,
    DEFAULT_REPORTS_DIR,
    PROJECT_ROOT,
)
from engine.storage.repositories import (
    AuditRunRepository,
    CompletedAuditProtectedError,
    IssueRepository,
    ProjectRepository,
)


def test_default_storage_paths_are_absolute_and_independent_of_cwd(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    for p in (DEFAULT_DATA_DIR, DEFAULT_DB_PATH, DEFAULT_REPORTS_DIR, DEFAULT_EXPORTS_DIR, DEFAULT_LOGS_DIR):
        assert p.is_absolute()
        assert PROJECT_ROOT in p.parents or p == PROJECT_ROOT
    assert DEFAULT_DB_PATH.name == "seo_audit.db"
    assert DEFAULT_DATA_DIR.name == "data"


def test_completed_audit_history_is_protected(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "protect_test.db")
    db.initialize_database()
    try:
        proj_repo = ProjectRepository(db)
        run_repo = AuditRunRepository(db)
        issue_repo = IssueRepository(db)

        proj = proj_repo.create_project("Protected Site", "https://example.com")
        run1 = run_repo.create_audit_run(proj.id, "https://example.com", CrawlConfig(seed_url="https://example.com"))
        run_repo.update_completion(run1.id, AuditStatus.COMPLETED, stats=CrawlStats(pages_crawled=2))

        issue_repo.replace_issues(
            run1.id,
            [
                IssueRecord(
                    audit_run_id=run1.id,
                    page_id=None,
                    code="title_missing",
                    category="indexability",
                    severity="critical",
                    message="Missing title",
                    details={},
                )
            ],
            allow_replace_completed=True,
        )

        # Protected operations must refuse by default
        with pytest.raises(CompletedAuditProtectedError):
            run_repo.update_status(run1.id, AuditStatus.FAILED)

        with pytest.raises(CompletedAuditProtectedError):
            run_repo.update_completion(run1.id, AuditStatus.FAILED, stats=CrawlStats(pages_crawled=0))

        with pytest.raises(CompletedAuditProtectedError):
            issue_repo.replace_issues(run1.id, [])

        with pytest.raises(CompletedAuditProtectedError):
            run_repo.delete_audit_run(run1.id)

        with pytest.raises(CompletedAuditProtectedError):
            proj_repo.delete_project(proj.id)

        # New audit run in the same project succeeds without touching historical run1
        run2 = run_repo.create_audit_run(proj.id, "https://example.com", CrawlConfig(seed_url="https://example.com"))
        assert run2.id != run1.id
        run_repo.update_completion(run2.id, AuditStatus.COMPLETED, stats=CrawlStats(pages_crawled=3))

        stored1 = run_repo.get_audit_run_by_id(run1.id)
        assert stored1 is not None
        assert stored1.status == AuditStatus.COMPLETED
        assert stored1.stats.pages_crawled == 2
        assert issue_repo.count_issues(run1.id) == 1

        # Explicit override still allows intentional deletion
        assert run_repo.delete_audit_run(run2.id, allow_delete_completed=True) is True
        assert run_repo.delete_audit_run(run1.id, allow_delete_completed=True) is True
        assert proj_repo.delete_project(proj.id) is True
    finally:
        db.close()


def test_js_renderer_resource_and_concurrency_guards() -> None:
    assert DEFAULT_MAX_CONCURRENT_RENDERS >= 1
    assert _RENDER_SEMAPHORE is not None
    assert {"image", "media", "font"}.issubset(BLOCKED_RESOURCE_TYPES)
    assert "document" not in BLOCKED_RESOURCE_TYPES
    assert "script" not in BLOCKED_RESOURCE_TYPES
