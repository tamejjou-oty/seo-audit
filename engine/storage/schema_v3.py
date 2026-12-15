"""Database schema revision v3 for SEO TOP AUDIT.

Introduces:
- crawl_queue table for persistent, transactional URL discovery, queue state, and resume
- composite indexes for high-throughput atomic queue polling, retry tracking, and deduplication
"""

from __future__ import annotations

from typing import Final

from engine.storage.migrations import Migration

_V3_STATEMENTS: Final[tuple[str, ...]] = (
    # -------------------------------------------------------------------------
    # 1. Crawl Queue Table
    # -------------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS crawl_queue (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        audit_run_id TEXT NOT NULL,
        url TEXT NOT NULL,
        depth INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL CHECK (
            status IN ('discovered', 'queued', 'crawling', 'crawled', 'excluded', 'failed', 'duplicate')
        ),
        discovered_at TEXT NOT NULL,
        crawled_at TEXT,
        http_status INTEGER,
        error_message TEXT,
        retry_count INTEGER NOT NULL DEFAULT 0,
        FOREIGN KEY (audit_run_id) REFERENCES audit_runs(id) ON DELETE CASCADE
    );
    """,
    # -------------------------------------------------------------------------
    # 2. Performance & Deduplication Indexes
    # -------------------------------------------------------------------------
    (
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_crawl_queue_audit_url "
        "ON crawl_queue(audit_run_id, url);"
    ),
    (
        "CREATE INDEX IF NOT EXISTS idx_crawl_queue_audit_status "
        "ON crawl_queue(audit_run_id, status);"
    ),
    (
        "CREATE INDEX IF NOT EXISTS idx_crawl_queue_audit_depth_status "
        "ON crawl_queue(audit_run_id, status, depth, id);"
    ),
)

MIGRATION_V3: Final[Migration] = Migration.create(
    version=3,
    name="crawl_queue_schema",
    statements=_V3_STATEMENTS,
)
