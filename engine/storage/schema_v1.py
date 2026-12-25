"""Initial database schema revision (v1) for SEO TOP AUDIT.

Defines core tables:
- projects
- audit_runs (with 'max_pages_reached' status and JSON validation)
- pages (with composite unique constraints for audit isolation)
- page_seo_metadata (1:1 with crawled pages, text_content, word_count, headings)
- links (surrogate PK, target_page_id ON DELETE SET NULL, isolation triggers)
- issues (unconstrained extensible category check, composite FKs)
- All required performance indexes
"""

from __future__ import annotations

from typing import Final

from engine.storage.migrations import Migration

_V1_STATEMENTS: Final[tuple[str, ...]] = (
    # -------------------------------------------------------------------------
    # 1. Projects
    # -------------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS projects (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        domain TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        settings_json TEXT DEFAULT '{}' CHECK (json_valid(settings_json))
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_projects_domain ON projects(domain);",
    "CREATE INDEX IF NOT EXISTS idx_projects_created_at ON projects(created_at DESC);",
    # -------------------------------------------------------------------------
    # 2. Audit Runs
    # -------------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS audit_runs (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        seed_url TEXT NOT NULL,
        status TEXT NOT NULL CHECK (
            status IN (
                'pending',
                'running',
                'completed',
                'max_pages_reached',
                'cancelled',
                'failed',
                'interrupted'
            )
        ),
        started_at TEXT NOT NULL,
        completed_at TEXT,
        config_json TEXT NOT NULL CHECK (json_valid(config_json)),
        stats_json TEXT DEFAULT '{}' CHECK (json_valid(stats_json)),
        errors_json TEXT DEFAULT '[]' CHECK (json_valid(errors_json)),
        discovered_urls_json TEXT DEFAULT '[]' CHECK (json_valid(discovered_urls_json)),
        FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_audit_runs_project_id ON audit_runs(project_id);",
    "CREATE INDEX IF NOT EXISTS idx_audit_runs_status ON audit_runs(status);",
    "CREATE INDEX IF NOT EXISTS idx_audit_runs_started_at ON audit_runs(started_at DESC);",
    # -------------------------------------------------------------------------
    # 3. Pages
    # -------------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS pages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        audit_run_id TEXT NOT NULL,
        url TEXT NOT NULL,
        final_url TEXT NOT NULL,
        status_code INTEGER,
        depth INTEGER NOT NULL DEFAULT 0,
        content_type TEXT NOT NULL DEFAULT '',
        response_time_ms REAL NOT NULL DEFAULT 0.0,
        content_length INTEGER NOT NULL DEFAULT 0,
        success INTEGER NOT NULL DEFAULT 1 CHECK (success IN (0, 1)),
        is_html INTEGER NOT NULL DEFAULT 1 CHECK (is_html IN (0, 1)),
        is_redirect INTEGER NOT NULL DEFAULT 0 CHECK (is_redirect IN (0, 1)),
        redirect_count INTEGER NOT NULL DEFAULT 0,
        error TEXT,
        error_type TEXT,
        headers_json TEXT DEFAULT '{}' CHECK (json_valid(headers_json)),
        redirect_history_json TEXT DEFAULT '[]' CHECK (json_valid(redirect_history_json)),
        discovered_links_json TEXT DEFAULT '[]' CHECK (json_valid(discovered_links_json)),
        crawled_at TEXT NOT NULL,
        FOREIGN KEY (audit_run_id) REFERENCES audit_runs(id) ON DELETE CASCADE,
        CONSTRAINT uq_pages_audit_url UNIQUE (audit_run_id, url),
        CONSTRAINT uq_pages_audit_id UNIQUE (audit_run_id, id)
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_pages_audit_run_id ON pages(audit_run_id);",
    "CREATE INDEX IF NOT EXISTS idx_pages_status_code ON pages(audit_run_id, status_code);",
    "CREATE INDEX IF NOT EXISTS idx_pages_depth ON pages(audit_run_id, depth);",
    "CREATE INDEX IF NOT EXISTS idx_pages_is_html ON pages(audit_run_id, is_html);",
    "CREATE INDEX IF NOT EXISTS idx_pages_is_redirect ON pages(audit_run_id, is_redirect);",
    # -------------------------------------------------------------------------
    # 4. Page SEO Metadata
    # -------------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS page_seo_metadata (
        page_id INTEGER PRIMARY KEY,
        audit_run_id TEXT NOT NULL,
        title TEXT,
        titles_json TEXT DEFAULT '[]' CHECK (json_valid(titles_json)),
        meta_description TEXT,
        meta_descriptions_json TEXT DEFAULT '[]' CHECK (json_valid(meta_descriptions_json)),
        canonical_url TEXT,
        canonical_urls_json TEXT DEFAULT '[]' CHECK (json_valid(canonical_urls_json)),
        headings_json TEXT DEFAULT '[]' CHECK (json_valid(headings_json)),
        h1_count INTEGER NOT NULL DEFAULT 0,
        h2_count INTEGER NOT NULL DEFAULT 0,
        h3_count INTEGER NOT NULL DEFAULT 0,
        meta_robots_json TEXT DEFAULT '[]' CHECK (json_valid(meta_robots_json)),
        robots_directives_json TEXT DEFAULT '[]' CHECK (json_valid(robots_directives_json)),
        images_json TEXT DEFAULT '[]' CHECK (json_valid(images_json)),
        images_count INTEGER NOT NULL DEFAULT 0,
        images_missing_alt_count INTEGER NOT NULL DEFAULT 0,
        images_empty_alt_count INTEGER NOT NULL DEFAULT 0,
        hreflangs_json TEXT DEFAULT '[]' CHECK (json_valid(hreflangs_json)),
        open_graph_json TEXT DEFAULT '{}' CHECK (json_valid(open_graph_json)),
        twitter_card_json TEXT DEFAULT '{}' CHECK (json_valid(twitter_card_json)),
        lang TEXT,
        charset TEXT,
        viewport TEXT,
        base_href TEXT,
        text_content TEXT NOT NULL DEFAULT '',
        word_count INTEGER NOT NULL DEFAULT 0,
        text_sample TEXT NOT NULL DEFAULT '',
        FOREIGN KEY (audit_run_id, page_id) REFERENCES pages(audit_run_id, id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_page_seo_audit ON page_seo_metadata(audit_run_id);",
    (
        "CREATE INDEX IF NOT EXISTS idx_page_seo_word_count "
        "ON page_seo_metadata(audit_run_id, word_count);"
    ),
    # -------------------------------------------------------------------------
    # 5. Links
    # -------------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS links (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        audit_run_id TEXT NOT NULL,
        source_page_id INTEGER NOT NULL,
        target_page_id INTEGER,
        url TEXT NOT NULL,
        raw_href TEXT NOT NULL,
        anchor_text TEXT NOT NULL DEFAULT '',
        rel TEXT,
        target_attr TEXT,
        is_internal INTEGER NOT NULL CHECK (is_internal IN (0, 1)),
        is_nofollow INTEGER NOT NULL CHECK (is_nofollow IN (0, 1)),
        is_sponsored INTEGER NOT NULL CHECK (is_sponsored IN (0, 1)),
        is_ugc INTEGER NOT NULL CHECK (is_ugc IN (0, 1)),
        FOREIGN KEY (audit_run_id) REFERENCES audit_runs(id) ON DELETE CASCADE,
        FOREIGN KEY (audit_run_id, source_page_id)
            REFERENCES pages(audit_run_id, id) ON DELETE CASCADE,
        FOREIGN KEY (target_page_id) REFERENCES pages(id) ON DELETE SET NULL
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_links_audit_source ON links(audit_run_id, source_page_id);",
    "CREATE INDEX IF NOT EXISTS idx_links_audit_target ON links(audit_run_id, target_page_id);",
    "CREATE INDEX IF NOT EXISTS idx_links_audit_target_url ON links(audit_run_id, url);",
    """
    CREATE TRIGGER IF NOT EXISTS trg_links_validate_target_audit_insert
    BEFORE INSERT ON links
    WHEN NEW.target_page_id IS NOT NULL
    BEGIN
        SELECT RAISE(ABORT, 'Cross-audit target_page_id reference forbidden')
        WHERE (SELECT audit_run_id FROM pages WHERE id = NEW.target_page_id) != NEW.audit_run_id;
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_links_validate_target_audit_update
    BEFORE UPDATE OF target_page_id, audit_run_id ON links
    WHEN NEW.target_page_id IS NOT NULL
    BEGIN
        SELECT RAISE(ABORT, 'Cross-audit target_page_id reference forbidden')
        WHERE (SELECT audit_run_id FROM pages WHERE id = NEW.target_page_id) != NEW.audit_run_id;
    END;
    """,
    # -------------------------------------------------------------------------
    # 6. Issues
    # -------------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS issues (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        audit_run_id TEXT NOT NULL,
        page_id INTEGER,
        code TEXT NOT NULL,
        category TEXT NOT NULL CHECK (length(category) > 0),
        severity TEXT NOT NULL CHECK (severity IN ('critical', 'warning', 'info')),
        message TEXT NOT NULL,
        details_json TEXT DEFAULT '{}' CHECK (json_valid(details_json)),
        created_at TEXT NOT NULL,
        FOREIGN KEY (audit_run_id) REFERENCES audit_runs(id) ON DELETE CASCADE,
        FOREIGN KEY (audit_run_id, page_id) REFERENCES pages(audit_run_id, id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_issues_audit_severity ON issues(audit_run_id, severity);",
    "CREATE INDEX IF NOT EXISTS idx_issues_audit_code ON issues(audit_run_id, code);",
    "CREATE INDEX IF NOT EXISTS idx_issues_page ON issues(page_id);",
)

MIGRATION_V1: Final[Migration] = Migration.create(
    version=1,
    name="initial_schema",
    statements=_V1_STATEMENTS,
)


def _get_all_migrations() -> tuple[Migration, ...]:
    from engine.storage.schema_v2 import MIGRATION_V2
    from engine.storage.schema_v3 import MIGRATION_V3
    from engine.storage.schema_v4 import MIGRATION_V4
    from engine.storage.schema_v5 import MIGRATION_V5

    return (MIGRATION_V1, MIGRATION_V2, MIGRATION_V3, MIGRATION_V4, MIGRATION_V5)


ALL_MIGRATIONS: Final[tuple[Migration, ...]] = _get_all_migrations()
