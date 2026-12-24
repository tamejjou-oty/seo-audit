"""Database schema revision v4 for SEO TOP AUDIT.

Introduces:
- site_artifacts table for site-level audit artifacts:
  - robots.txt raw content and parsed directives (including AI crawler rules)
  - llms.txt raw content and validation metadata
  - sitemap XML summaries and discovered URL lists
  - optional JS rendering diagnostics
- Additive only: preserves all existing v1, v2, and v3 data untouched.
"""

from __future__ import annotations

from typing import Final

from engine.storage.migrations import Migration

_V4_STATEMENTS: Final[tuple[str, ...]] = (
    """
    CREATE TABLE IF NOT EXISTS site_artifacts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        audit_run_id TEXT NOT NULL,
        artifact_type TEXT NOT NULL CHECK (
            artifact_type IN ('robots_txt', 'llms_txt', 'sitemap', 'rendering_info')
        ),
        url TEXT NOT NULL,
        status_code INTEGER,
        content_type TEXT NOT NULL DEFAULT '',
        content TEXT NOT NULL DEFAULT '',
        parsed_json TEXT DEFAULT '{}' CHECK (json_valid(parsed_json)),
        fetched_at TEXT NOT NULL,
        FOREIGN KEY (audit_run_id) REFERENCES audit_runs(id) ON DELETE CASCADE
    );
    """,
    (
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_site_artifacts_audit_type_url "
        "ON site_artifacts(audit_run_id, artifact_type, url);"
    ),
    (
        "CREATE INDEX IF NOT EXISTS idx_site_artifacts_audit_type "
        "ON site_artifacts(audit_run_id, artifact_type);"
    ),
)

MIGRATION_V4: Final[Migration] = Migration.create(
    version=4,
    name="site_artifacts_schema",
    statements=_V4_STATEMENTS,
)
