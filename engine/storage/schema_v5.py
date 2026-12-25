"""Database schema revision v5 for SEO TOP AUDIT Intelligence Modules (Phases 06-14).

Introduces additive tables without modifying any existing v1-v4 tables or records:
- keywords (Phase 06: discovered/extracted/seed/imported keywords)
- keyword_metrics (Phase 07: provider-independent metrics with strict provenance)
- serp_snapshots (Phase 08: historical SERP observations & features)
- competitors (Phase 10: competitor domains linked to projects/audits)
- backlinks (Phase 12: external backlink datasets — never confused with internal links)
"""

from __future__ import annotations

from typing import Final

from engine.storage.migrations import Migration

_V5_STATEMENTS: Final[tuple[str, ...]] = (
    # -------------------------------------------------------------------------
    # 1. Keywords (Phase 06)
    # -------------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS keywords (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        audit_run_id TEXT NOT NULL,
        term TEXT NOT NULL,
        normalized_term TEXT NOT NULL,
        origin TEXT NOT NULL CHECK (
            origin IN ('extracted_content', 'seed', 'imported_provider', 'external_verified', 'opportunity_suggested')
        ),
        extractor TEXT NOT NULL DEFAULT 'builtin_statistical',
        source_fields_json TEXT DEFAULT '[]' CHECK (json_valid(source_fields_json)),
        page_urls_json TEXT DEFAULT '[]' CHECK (json_valid(page_urls_json)),
        page_count INTEGER NOT NULL DEFAULT 0,
        frequency INTEGER NOT NULL DEFAULT 0,
        relevance_score REAL NOT NULL DEFAULT 0.0,
        cluster TEXT NOT NULL DEFAULT 'general',
        intent TEXT NOT NULL DEFAULT 'informational' CHECK (
            intent IN ('informational', 'commercial', 'transactional', 'navigational', 'local')
        ),
        country TEXT,
        language TEXT,
        is_cannibalized INTEGER NOT NULL DEFAULT 0 CHECK (is_cannibalized IN (0, 1)),
        created_at TEXT NOT NULL,
        FOREIGN KEY (audit_run_id) REFERENCES audit_runs(id) ON DELETE CASCADE
    );
    """,
    (
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_keywords_audit_norm_origin "
        "ON keywords(audit_run_id, normalized_term, origin);"
    ),
    "CREATE INDEX IF NOT EXISTS idx_keywords_audit_run ON keywords(audit_run_id);",
    "CREATE INDEX IF NOT EXISTS idx_keywords_audit_intent ON keywords(audit_run_id, intent);",
    "CREATE INDEX IF NOT EXISTS idx_keywords_audit_cluster ON keywords(audit_run_id, cluster);",
    # -------------------------------------------------------------------------
    # 2. Keyword Metrics (Phase 07)
    # -------------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS keyword_metrics (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        keyword_id INTEGER NOT NULL,
        audit_run_id TEXT NOT NULL,
        search_volume INTEGER,
        keyword_difficulty REAL,
        competition REAL,
        cpc REAL,
        trend_json TEXT DEFAULT '[]' CHECK (json_valid(trend_json)),
        source TEXT NOT NULL DEFAULT 'none',
        availability_status TEXT NOT NULL CHECK (
            availability_status IN ('verified_external', 'imported_provider', 'local_estimate', 'unavailable')
        ),
        confidence TEXT NOT NULL DEFAULT 'none' CHECK (
            confidence IN ('high', 'medium', 'low', 'none')
        ),
        country TEXT,
        language TEXT,
        fetched_at TEXT NOT NULL,
        FOREIGN KEY (keyword_id) REFERENCES keywords(id) ON DELETE CASCADE,
        FOREIGN KEY (audit_run_id) REFERENCES audit_runs(id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_kw_metrics_audit ON keyword_metrics(audit_run_id);",
    "CREATE INDEX IF NOT EXISTS idx_kw_metrics_keyword ON keyword_metrics(keyword_id);",
    # -------------------------------------------------------------------------
    # 3. SERP Snapshots (Phase 08)
    # -------------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS serp_snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        audit_run_id TEXT,
        project_id TEXT NOT NULL,
        keyword TEXT NOT NULL,
        country TEXT,
        language TEXT,
        position INTEGER NOT NULL,
        url TEXT NOT NULL,
        domain TEXT NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        description TEXT NOT NULL DEFAULT '',
        serp_features_json TEXT DEFAULT '[]' CHECK (json_valid(serp_features_json)),
        source TEXT NOT NULL,
        observed_at TEXT NOT NULL,
        FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
        FOREIGN KEY (audit_run_id) REFERENCES audit_runs(id) ON DELETE SET NULL
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_serp_project_kw ON serp_snapshots(project_id, keyword);",
    "CREATE INDEX IF NOT EXISTS idx_serp_observed ON serp_snapshots(observed_at DESC);",
    # -------------------------------------------------------------------------
    # 4. Competitors (Phase 10)
    # -------------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS competitors (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id TEXT NOT NULL,
        domain TEXT NOT NULL,
        audit_run_id TEXT,
        source TEXT NOT NULL DEFAULT 'manual',
        created_at TEXT NOT NULL,
        FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
        FOREIGN KEY (audit_run_id) REFERENCES audit_runs(id) ON DELETE SET NULL
    );
    """,
    (
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_competitors_project_domain "
        "ON competitors(project_id, domain);"
    ),
    # -------------------------------------------------------------------------
    # 5. External Backlinks (Phase 12)
    # -------------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS backlinks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id TEXT NOT NULL,
        source_url TEXT NOT NULL,
        source_domain TEXT NOT NULL,
        target_url TEXT NOT NULL,
        anchor_text TEXT NOT NULL DEFAULT '',
        is_nofollow INTEGER NOT NULL DEFAULT 0 CHECK (is_nofollow IN (0, 1)),
        link_status TEXT NOT NULL DEFAULT 'unknown',
        link_type TEXT NOT NULL DEFAULT 'text',
        source TEXT NOT NULL DEFAULT 'imported_dataset',
        first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL,
        is_lost INTEGER NOT NULL DEFAULT 0 CHECK (is_lost IN (0, 1)),
        FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_backlinks_project ON backlinks(project_id);",
    "CREATE INDEX IF NOT EXISTS idx_backlinks_source_domain ON backlinks(project_id, source_domain);",
    (
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_backlinks_project_edge "
        "ON backlinks(project_id, source_url, target_url);"
    ),
)

MIGRATION_V5: Final[Migration] = Migration.create(
    version=5,
    name="intelligence_modules_schema",
    statements=_V5_STATEMENTS,
)
