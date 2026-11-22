"""Database schema revision v2 for SEO TOP AUDIT.

Introduces:
- subresources table for embedded page subresources (scripts, stylesheets, images, videos, audio, etc.)
- composite indexes for fast lookup by page_id, (page_id, url), audit_run_id, and resource_type
- unique index for deterministic duplicate handling
"""

from __future__ import annotations

from typing import Final

from engine.storage.migrations import Migration

_V2_STATEMENTS: Final[tuple[str, ...]] = (
    # -------------------------------------------------------------------------
    # 1. Subresources Table
    # -------------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS subresources (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        audit_run_id TEXT NOT NULL,
        page_id INTEGER NOT NULL,
        url TEXT NOT NULL,
        raw_url TEXT NOT NULL,
        tag TEXT NOT NULL,
        attribute TEXT NOT NULL,
        resource_type TEXT NOT NULL,
        content_class TEXT NOT NULL CHECK (content_class IN ('active', 'passive')),
        descriptor TEXT,
        FOREIGN KEY (audit_run_id) REFERENCES audit_runs(id) ON DELETE CASCADE,
        FOREIGN KEY (audit_run_id, page_id) REFERENCES pages(audit_run_id, id) ON DELETE CASCADE
    );
    """,
    # -------------------------------------------------------------------------
    # 2. Performance & Deduplication Indexes
    # -------------------------------------------------------------------------
    (
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_subresources_page_reference "
        "ON subresources(page_id, url, tag, attribute, resource_type, COALESCE(descriptor, ''));"
    ),
    "CREATE INDEX IF NOT EXISTS idx_subresources_page_url ON subresources(page_id, url);",
    "CREATE INDEX IF NOT EXISTS idx_subresources_audit_run_id ON subresources(audit_run_id);",
    (
        "CREATE INDEX IF NOT EXISTS idx_subresources_audit_type "
        "ON subresources(audit_run_id, resource_type);"
    ),
    (
        "CREATE INDEX IF NOT EXISTS idx_subresources_page_resource_type "
        "ON subresources(page_id, resource_type);"
    ),
)

MIGRATION_V2: Final[Migration] = Migration.create(
    version=2,
    name="subresources_schema",
    statements=_V2_STATEMENTS,
)
