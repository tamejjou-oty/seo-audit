"""Unit tests for CrawlQueueRepository and schema v3 migration."""

from __future__ import annotations

import pytest

from engine.crawler.crawler import CrawlConfig
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.models import CrawlQueueRecord, CrawlQueueStatus
from engine.storage.repositories import (
    AuditRunRepository,
    CrawlQueueRepository,
    ProjectRepository,
)


@pytest.fixture
def db() -> DatabaseManager:
    """Provide a fresh in-memory database with all migrations applied."""
    manager = DatabaseManager(":memory:")
    runner = MigrationRunner(manager)
    runner.migrate()
    try:
        yield manager
    finally:
        manager.close()


@pytest.fixture
def setup_audit(db: DatabaseManager) -> str:
    """Create a project and pending audit run for testing."""
    proj_repo = ProjectRepository(db)
    proj = proj_repo.create_project("Test Site", "https://example.com")
    audit_repo = AuditRunRepository(db)
    config = CrawlConfig(seed_url="https://example.com")
    audit = audit_repo.create_audit_run(proj.id, "https://example.com", config=config)
    return audit.id


def test_crawl_queue_enqueue_and_deduplication(db: DatabaseManager, setup_audit: str) -> None:
    audit_id = setup_audit
    repo = CrawlQueueRepository(db)

    # Insert 3 URLs
    inserted = repo.enqueue_urls(
        audit_id,
        [
            ("https://example.com", 0),
            ("https://example.com/about", 1),
            ("https://example.com/contact", 1),
        ],
    )
    assert inserted == 3

    # Attempt to insert duplicates - should be ignored
    dup_inserted = repo.enqueue_urls(
        audit_id,
        [
            ("https://example.com/about", 1),
            ("https://example.com/services", 1),
        ],
    )
    assert dup_inserted == 1

    discovered = repo.get_discovered_urls(audit_id)
    assert len(discovered) == 4
    assert "https://example.com/services" in discovered


def test_crawl_queue_lifecycle_and_retry(db: DatabaseManager, setup_audit: str) -> None:
    audit_id = setup_audit
    repo = CrawlQueueRepository(db)

    repo.enqueue_urls(
        audit_id,
        [
            ("https://example.com", 0),
            ("https://example.com/page1", 1),
        ],
    )

    # Fetch pending
    batch = repo.fetch_pending_batch(audit_id, limit=10)
    assert len(batch) == 2
    assert batch[0].url == "https://example.com"
    assert batch[0].depth == 0

    # Mark crawling
    repo.mark_crawling(audit_id, [batch[0].id])
    batch_after_crawling = repo.fetch_pending_batch(audit_id, limit=10)
    assert len(batch_after_crawling) == 1
    assert batch_after_crawling[0].url == "https://example.com/page1"

    # Mark first page as crawled
    repo.mark_crawled(audit_id, "https://example.com", http_status=200)

    # Mark second page as failed with retry enabled
    retried = repo.mark_failed(
        audit_id,
        "https://example.com/page1",
        error_message="Timed out after 15s",
        retry=True,
        max_retries=2,
    )
    assert retried is True

    # Check that page1 is queued again
    batch_retry = repo.fetch_pending_batch(audit_id, limit=10)
    assert len(batch_retry) == 1
    assert batch_retry[0].url == "https://example.com/page1"
    assert batch_retry[0].retry_count == 1

    # Second failure with max_retries reached
    retried_2 = repo.mark_failed(
        audit_id,
        "https://example.com/page1",
        error_message="Timed out again",
        retry=True,
        max_retries=1,
    )
    assert retried_2 is False

    stats = repo.get_queue_stats(audit_id)
    assert stats["crawled"] == 1
    assert stats["failed"] == 1
    assert stats["total"] == 2


def test_crawl_queue_resume_recovery(db: DatabaseManager, setup_audit: str) -> None:
    audit_id = setup_audit
    repo = CrawlQueueRepository(db)

    repo.enqueue_urls(
        audit_id,
        [
            ("https://example.com", 0),
            ("https://example.com/a", 1),
            ("https://example.com/b", 1),
        ],
    )

    batch = repo.fetch_pending_batch(audit_id, limit=2)
    # Mark them as 'crawling' (simulating crash or unexpected interrupt while in progress)
    repo.mark_crawling(audit_id, [b.id for b in batch if b.id is not None])

    # Resume recovery resets 'crawling' back to 'queued' and returns all pending
    pending = repo.get_pending_urls_for_resume(audit_id)
    assert len(pending) == 3
    assert pending[0] == ("https://example.com", 0)
