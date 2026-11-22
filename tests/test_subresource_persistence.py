"""Comprehensive test suite for Phase 7.3.8.7.17: Subresource Persistence & Pipeline Integration.

Verifies:
1. Schema & Migration v2:
   - Fresh database migration creates subresources table with constraints.
   - Incremental migration from v1 to v2 succeeds cleanly.
   - Foreign key cascade: deleting an audit_run cascades to delete subresources.
   - Foreign key cascade: deleting a page cascades to delete subresources.
   - Unique constraint deduplication on (page_id, url, tag, attribute, resource_type, descriptor).
   - Expected indexes exist in SQLite schema.
2. Domain Models & Eligibility:
   - is_eligible_subresource_url() accepts valid HTTP/HTTPS and rejects data:, blob:,
     javascript:, relative, and malformed URLs.
   - SubresourceRecord dataclass serialization, from_row(), and from_subresource_info().
3. SubresourceRepository:
   - Single insert and bulk insert with INSERT OR IGNORE deduplication.
   - Retrieval by page_id and by audit_run_id with optional type and class filters.
   - Subresource counts (total and by page).
   - Cross-audit isolation.
   - Dual connection modes (DatabaseManager and raw sqlite3.Connection).
4. AuditBatchWriter Integration:
   - Persistence of subresources from CrawledPageData.html_data.subresources.
   - Correct page_id mapping after page insertion.
   - Ineligible URL filtering during batch flush.
   - Atomic transaction rollback on flush failure.
   - Empty subresource handling across multiple batches.
5. AnalysisEngine & AuditAnalysisContext:
   - Single-query loading of subresources in AnalysisEngine.load_context().
   - AuditAnalysisContext cached properties: subresources_by_page_id, active_subresources,
     passive_subresources.
   - Backward-compatible default initialization of AuditAnalysisContext.
6. End-to-End Pipeline:
   - parse_html -> CrawledPageData -> AuditBatchWriter -> SQLite -> AnalysisEngine.load_context().
"""

from __future__ import annotations

import sqlite3
import pytest

from engine.analyzer.engine import AnalysisEngine
from engine.analyzer.models import AuditAnalysisContext
from engine.crawler.crawler import CancellationToken, CrawlConfig, CrawledPage
from engine.crawler.html_parser import SubresourceInfo, parse_html
from engine.storage.batch_writer import AuditBatchWriter
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.models import (
    AuditRun,
    PageRecord,
    Project,
    SubresourceRecord,
    is_eligible_subresource_url,
)
from engine.storage.repositories import (
    AuditRunRepository,
    PageRepository,
    ProjectRepository,
    SubresourceRepository,
)
from engine.storage.schema_v1 import MIGRATION_V1
from engine.storage.schema_v2 import MIGRATION_V2


@pytest.fixture
def db() -> DatabaseManager:
    """Fixture providing an initialized shared in-memory database with all migrations applied."""
    manager = DatabaseManager(":memory:")
    manager.initialize_database()
    yield manager
    manager.close()


@pytest.fixture
def test_context(db: DatabaseManager) -> tuple[str, str]:
    """Helper fixture creating a project and an audit run."""
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)

    proj = p_repo.create_project("Test Subresources Project", "example.com")
    run = a_repo.create_audit_run(
        project_id=proj.id,
        seed_url="https://example.com",
        config=CrawlConfig(seed_url="https://example.com"),
    )
    return proj.id, run.id


# =============================================================================
# 1. Schema & Migration Tests
# =============================================================================


class TestSubresourceSchemaAndMigration:
    """Verifies SQLite schema creation, constraints, migrations, and indexes."""

    def test_migration_v2_applied_on_fresh_db(self, db: DatabaseManager) -> None:
        """Verifies that Migration v2 creates the subresources table with expected columns."""
        with db.get_connection() as conn:
            columns = {
                row["name"]: row["type"].upper()
                for row in conn.execute("PRAGMA table_info(subresources);").fetchall()
            }
            assert "id" in columns
            assert "audit_run_id" in columns
            assert "page_id" in columns
            assert "url" in columns
            assert "raw_url" in columns
            assert "tag" in columns
            assert "attribute" in columns
            assert "resource_type" in columns
            assert "content_class" in columns
            assert "descriptor" in columns

    def test_content_class_check_constraint(
        self, db: DatabaseManager, test_context: tuple[str, str]
    ) -> None:
        """Verifies CHECK constraint restricts content_class to 'active' or 'passive'."""
        _, audit_id = test_context
        page_repo = PageRepository(db)
        page = page_repo.insert_page(
            PageRecord(
                audit_run_id=audit_id,
                url="https://example.com/page1",
                final_url="https://example.com/page1",
                status_code=200,
            )
        )

        with db.get_connection() as conn:
            # Valid active insert
            conn.execute(
                """
                INSERT INTO subresources (audit_run_id, page_id, url, raw_url, tag, attribute, resource_type, content_class)
                VALUES (?, ?, 'https://example.com/s.js', '/s.js', 'script', 'src', 'script', 'active');
                """,
                (audit_id, page.id),
            )
            # Valid passive insert
            conn.execute(
                """
                INSERT INTO subresources (audit_run_id, page_id, url, raw_url, tag, attribute, resource_type, content_class)
                VALUES (?, ?, 'https://example.com/i.png', '/i.png', 'img', 'src', 'image', 'passive');
                """,
                (audit_id, page.id),
            )
            # Invalid content_class raises IntegrityError
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    """
                    INSERT INTO subresources (audit_run_id, page_id, url, raw_url, tag, attribute, resource_type, content_class)
                    VALUES (?, ?, 'https://example.com/x.bin', '/x.bin', 'object', 'data', 'object', 'invalid_class');
                    """,
                    (audit_id, page.id),
                )

    def test_incremental_migration_from_v1_to_v2(self) -> None:
        """Verifies incremental migration onto a v1 database cleanly introduces v2 schema."""
        raw_db = DatabaseManager(":memory:")
        try:
            # Apply only Migration 1 manually
            runner_v1 = MigrationRunner(raw_db, migrations=[MIGRATION_V1])
            applied_v1 = runner_v1.migrate()
            assert applied_v1 == [1]

            # Verify subresources table does not exist in v1
            with raw_db.get_connection() as conn:
                res = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='subresources';"
                ).fetchone()
                assert res is None

            # Now run full migrations including Migration 2
            runner_v2 = MigrationRunner(raw_db, migrations=[MIGRATION_V1, MIGRATION_V2])
            applied_v2 = runner_v2.migrate()
            assert applied_v2 == [2]

            # Verify subresources table exists now
            with raw_db.get_connection() as conn:
                res = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='subresources';"
                ).fetchone()
                assert res is not None
        finally:
            raw_db.close()

    def test_subresource_indexes_exist(self, db: DatabaseManager) -> None:
        """Verifies all required performance and unique indexes are defined."""
        with db.get_connection() as conn:
            indexes = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='subresources';"
                ).fetchall()
            }
            assert "uq_subresources_page_reference" in indexes
            assert "idx_subresources_page_url" in indexes
            assert "idx_subresources_audit_run_id" in indexes
            assert "idx_subresources_audit_type" in indexes
            assert "idx_subresources_page_resource_type" in indexes

    def test_foreign_key_cascade_on_audit_deletion(
        self, db: DatabaseManager, test_context: tuple[str, str]
    ) -> None:
        """Verifies deleting an audit run cascades to delete all its subresources."""
        proj_id, audit_id = test_context
        page_repo = PageRepository(db)
        sub_repo = SubresourceRepository(db)
        audit_repo = AuditRunRepository(db)

        page = page_repo.insert_page(
            PageRecord(
                audit_run_id=audit_id,
                url="https://example.com/p1",
                final_url="https://example.com/p1",
                status_code=200,
            )
        )
        sub_repo.insert_subresource(
            SubresourceRecord(
                audit_run_id=audit_id,
                page_id=page.id,
                url="https://example.com/bundle.js",
                raw_url="/bundle.js",
                tag="script",
                attribute="src",
                resource_type="script",
                content_class="active",
            )
        )
        assert sub_repo.count_subresources(audit_id) == 1

        # Delete the audit run
        with db.transaction() as conn:
            conn.execute("DELETE FROM audit_runs WHERE id = ?;", (audit_id,))
        assert sub_repo.count_subresources(audit_id) == 0

    def test_foreign_key_cascade_on_page_deletion(
        self, db: DatabaseManager, test_context: tuple[str, str]
    ) -> None:
        """Verifies deleting a page cascades to delete all its subresources."""
        _, audit_id = test_context
        page_repo = PageRepository(db)
        sub_repo = SubresourceRepository(db)

        page = page_repo.insert_page(
            PageRecord(
                audit_run_id=audit_id,
                url="https://example.com/p2",
                final_url="https://example.com/p2",
                status_code=200,
            )
        )
        sub_repo.insert_subresource(
            SubresourceRecord(
                audit_run_id=audit_id,
                page_id=page.id,
                url="https://example.com/style.css",
                raw_url="/style.css",
                tag="link",
                attribute="href",
                resource_type="stylesheet",
                content_class="active",
            )
        )
        assert sub_repo.count_subresources(audit_id, page_id=page.id) == 1

        # Delete the page
        with db.transaction() as conn:
            conn.execute("DELETE FROM pages WHERE id = ?;", (page.id,))
        assert sub_repo.count_subresources(audit_id, page_id=page.id) == 0


# =============================================================================
# 2. Domain Models & URL Eligibility Tests
# =============================================================================


class TestSubresourceModelsAndEligibility:
    """Verifies URL eligibility filtering and SubresourceRecord dataclass methods."""

    def test_is_eligible_subresource_url_accepts_valid_http_https(self) -> None:
        """Verifies that resolved HTTP and HTTPS URLs are accepted."""
        assert is_eligible_subresource_url("http://example.com/script.js") is True
        assert is_eligible_subresource_url("https://cdn.example.com/style.css?v=2") is True
        assert is_eligible_subresource_url("https://example.com:8080/img.png#hash") is True
        assert is_eligible_subresource_url("  https://example.com/trimmed.js  ") is True

    def test_is_eligible_subresource_url_rejects_ineligible_targets(self) -> None:
        """Verifies data:, blob:, javascript:, relative, and malformed URLs are rejected."""
        # Non-network schemes
        assert is_eligible_subresource_url("data:image/png;base64,iVBORw0KGgoAAAANSUhEUg==") is False
        assert is_eligible_subresource_url("blob:https://example.com/uuid-blob-1234") is False
        assert is_eligible_subresource_url("javascript:void(0)") is False
        assert is_eligible_subresource_url("file:///etc/passwd") is False
        assert is_eligible_subresource_url("about:blank") is False

        # Unresolved relative URLs
        assert is_eligible_subresource_url("/assets/app.js") is False
        assert is_eligible_subresource_url("../style.css") is False
        assert is_eligible_subresource_url("logo.png") is False

        # Empty and whitespace
        assert is_eligible_subresource_url("") is False
        assert is_eligible_subresource_url("   ") is False
        assert is_eligible_subresource_url(None) is False  # type: ignore[arg-type]

    def test_subresource_record_serialization_and_factories(self) -> None:
        """Verifies SubresourceRecord to_dict, from_row, and from_subresource_info."""
        info = SubresourceInfo(
            url="https://example.com/script.js",
            raw_url="/script.js",
            tag="script",
            attribute="src",
            resource_type="script",
            content_class="active",
            descriptor=None,
        )

        rec = SubresourceRecord.from_subresource_info(
            audit_run_id="audit-123",
            page_id=42,
            subresource=info,
        )

        assert rec.audit_run_id == "audit-123"
        assert rec.page_id == 42
        assert rec.url == "https://example.com/script.js"
        assert rec.raw_url == "/script.js"
        assert rec.tag == "script"
        assert rec.attribute == "src"
        assert rec.resource_type == "script"
        assert rec.content_class == "active"
        assert rec.descriptor is None

        d = rec.to_dict()
        assert d["page_id"] == 42
        assert d["url"] == "https://example.com/script.js"
        assert d["content_class"] == "active"

        # Test from_row reconstruction
        row_dict = {
            "id": 1,
            "audit_run_id": "audit-123",
            "page_id": 42,
            "url": "https://example.com/script.js",
            "raw_url": "/script.js",
            "tag": "script",
            "attribute": "src",
            "resource_type": "script",
            "content_class": "active",
            "descriptor": "2x",
        }
        reconstructed = SubresourceRecord.from_row(row_dict)
        assert reconstructed.id == 1
        assert reconstructed.descriptor == "2x"


# =============================================================================
# 3. SubresourceRepository Tests
# =============================================================================


class TestSubresourceRepository:
    """Verifies CRUD, bulk insert, deduplication, and query operations."""

    def test_single_insert_and_get_by_page(
        self, db: DatabaseManager, test_context: tuple[str, str]
    ) -> None:
        """Verifies single subresource insertion and retrieval by page_id."""
        _, audit_id = test_context
        page_repo = PageRepository(db)
        sub_repo = SubresourceRepository(db)

        page = page_repo.insert_page(
            PageRecord(
                audit_run_id=audit_id,
                url="https://example.com/page1",
                final_url="https://example.com/page1",
                status_code=200,
            )
        )
        rec = SubresourceRecord(
            audit_run_id=audit_id,
            page_id=page.id,
            url="https://example.com/app.js",
            raw_url="/app.js",
            tag="script",
            attribute="src",
            resource_type="script",
            content_class="active",
        )
        inserted = sub_repo.insert_subresource(rec)
        assert inserted.id is not None

        items = sub_repo.get_subresources_by_page(page.id)
        assert len(items) == 1
        assert items[0].url == "https://example.com/app.js"
        assert items[0].id == inserted.id

    def test_bulk_insert_deduplication_and_filtering(
        self, db: DatabaseManager, test_context: tuple[str, str]
    ) -> None:
        """Verifies bulk insert filters ineligible URLs and deduplicates via INSERT OR IGNORE."""
        _, audit_id = test_context
        page_repo = PageRepository(db)
        sub_repo = SubresourceRepository(db)

        page = page_repo.insert_page(
            PageRecord(
                audit_run_id=audit_id,
                url="https://example.com/page-bulk",
                final_url="https://example.com/page-bulk",
                status_code=200,
            )
        )

        records = [
            # Valid item 1
            SubresourceRecord(
                audit_run_id=audit_id,
                page_id=page.id,
                url="https://example.com/lib.js",
                raw_url="/lib.js",
                tag="script",
                attribute="src",
                resource_type="script",
                content_class="active",
            ),
            # Duplicate of item 1 on the same page
            SubresourceRecord(
                audit_run_id=audit_id,
                page_id=page.id,
                url="https://example.com/lib.js",
                raw_url="/lib.js",
                tag="script",
                attribute="src",
                resource_type="script",
                content_class="active",
            ),
            # Ineligible data: URI
            SubresourceRecord(
                audit_run_id=audit_id,
                page_id=page.id,
                url="data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
                raw_url="data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
                tag="img",
                attribute="src",
                resource_type="image",
                content_class="passive",
            ),
            # Valid item 2
            SubresourceRecord(
                audit_run_id=audit_id,
                page_id=page.id,
                url="https://example.com/hero.jpg",
                raw_url="/hero.jpg",
                tag="img",
                attribute="src",
                resource_type="image",
                content_class="passive",
            ),
            # Valid item 3 (different attribute/descriptor on same URL)
            SubresourceRecord(
                audit_run_id=audit_id,
                page_id=page.id,
                url="https://example.com/hero.jpg",
                raw_url="/hero.jpg",
                tag="img",
                attribute="srcset",
                resource_type="image",
                content_class="passive",
                descriptor="2x",
            ),
        ]

        inserted = sub_repo.insert_subresources_bulk(records)
        assert len(inserted) == 3  # lib.js (1), hero.jpg (src), hero.jpg (srcset 2x)

        persisted = sub_repo.get_subresources_by_page(page.id)
        assert len(persisted) == 3

    def test_bulk_insert_empty_list_returns_empty(
        self, db: DatabaseManager, test_context: tuple[str, str]
    ) -> None:
        """Verifies bulk inserting an empty list returns empty list and does not error."""
        sub_repo = SubresourceRepository(db)
        assert sub_repo.insert_subresources_bulk([]) == []

    def test_filter_by_resource_type_and_content_class(
        self, db: DatabaseManager, test_context: tuple[str, str]
    ) -> None:
        """Verifies filtering by resource_type and content_class in get_subresources_for_audit."""
        _, audit_id = test_context
        page_repo = PageRepository(db)
        sub_repo = SubresourceRepository(db)

        page = page_repo.insert_page(
            PageRecord(
                audit_run_id=audit_id,
                url="https://example.com/filtered",
                final_url="https://example.com/filtered",
                status_code=200,
            )
        )

        sub_repo.insert_subresources_bulk(
            [
                SubresourceRecord(
                    audit_run_id=audit_id,
                    page_id=page.id,
                    url="https://example.com/script1.js",
                    raw_url="/script1.js",
                    tag="script",
                    attribute="src",
                    resource_type="script",
                    content_class="active",
                ),
                SubresourceRecord(
                    audit_run_id=audit_id,
                    page_id=page.id,
                    url="https://example.com/style.css",
                    raw_url="/style.css",
                    tag="link",
                    attribute="href",
                    resource_type="stylesheet",
                    content_class="active",
                ),
                SubresourceRecord(
                    audit_run_id=audit_id,
                    page_id=page.id,
                    url="https://example.com/photo.jpg",
                    raw_url="/photo.jpg",
                    tag="img",
                    attribute="src",
                    resource_type="image",
                    content_class="passive",
                ),
            ]
        )

        all_items = sub_repo.get_subresources_for_audit(audit_id)
        assert len(all_items) == 3

        scripts = sub_repo.get_subresources_for_audit(audit_id, resource_type="script")
        assert len(scripts) == 1
        assert scripts[0].url == "https://example.com/script1.js"

        active = sub_repo.get_subresources_for_audit(audit_id, content_class="active")
        assert len(active) == 2

        passive = sub_repo.get_subresources_for_audit(audit_id, content_class="passive")
        assert len(passive) == 1
        assert passive[0].url == "https://example.com/photo.jpg"

    def test_count_subresources(
        self, db: DatabaseManager, test_context: tuple[str, str]
    ) -> None:
        """Verifies count_subresources returns total and page-filtered counts."""
        _, audit_id = test_context
        page_repo = PageRepository(db)
        sub_repo = SubresourceRepository(db)

        p1 = page_repo.insert_page(
            PageRecord(
                audit_run_id=audit_id,
                url="https://example.com/p1",
                final_url="https://example.com/p1",
                status_code=200,
            )
        )
        p2 = page_repo.insert_page(
            PageRecord(
                audit_run_id=audit_id,
                url="https://example.com/p2",
                final_url="https://example.com/p2",
                status_code=200,
            )
        )

        sub_repo.insert_subresources_bulk(
            [
                SubresourceRecord(
                    audit_run_id=audit_id,
                    page_id=p1.id,
                    url="https://example.com/s1.js",
                    raw_url="/s1.js",
                    tag="script",
                    attribute="src",
                    resource_type="script",
                    content_class="active",
                ),
                SubresourceRecord(
                    audit_run_id=audit_id,
                    page_id=p1.id,
                    url="https://example.com/s2.js",
                    raw_url="/s2.js",
                    tag="script",
                    attribute="src",
                    resource_type="script",
                    content_class="active",
                ),
                SubresourceRecord(
                    audit_run_id=audit_id,
                    page_id=p2.id,
                    url="https://example.com/s3.js",
                    raw_url="/s3.js",
                    tag="script",
                    attribute="src",
                    resource_type="script",
                    content_class="active",
                ),
            ]
        )

        assert sub_repo.count_subresources(audit_id) == 3
        assert sub_repo.count_subresources(audit_id, page_id=p1.id) == 2
        assert sub_repo.count_subresources(audit_id, page_id=p2.id) == 1

    def test_cross_audit_isolation(
        self, db: DatabaseManager, test_context: tuple[str, str]
    ) -> None:
        """Verifies subresources belonging to Audit A are never returned when querying Audit B."""
        proj_id, audit_a = test_context
        a_repo = AuditRunRepository(db)
        run_b = a_repo.create_audit_run(
            project_id=proj_id,
            seed_url="https://example.com/b",
            config=CrawlConfig(seed_url="https://example.com/b"),
        )
        audit_b = run_b.id

        page_repo = PageRepository(db)
        sub_repo = SubresourceRepository(db)

        p_a = page_repo.insert_page(
            PageRecord(
                audit_run_id=audit_a,
                url="https://example.com/a",
                final_url="https://example.com/a",
                status_code=200,
            )
        )
        p_b = page_repo.insert_page(
            PageRecord(
                audit_run_id=audit_b,
                url="https://example.com/b",
                final_url="https://example.com/b",
                status_code=200,
            )
        )

        sub_repo.insert_subresource(
            SubresourceRecord(
                audit_run_id=audit_a,
                page_id=p_a.id,
                url="https://example.com/a.js",
                raw_url="/a.js",
                tag="script",
                attribute="src",
                resource_type="script",
                content_class="active",
            )
        )
        sub_repo.insert_subresource(
            SubresourceRecord(
                audit_run_id=audit_b,
                page_id=p_b.id,
                url="https://example.com/b.js",
                raw_url="/b.js",
                tag="script",
                attribute="src",
                resource_type="script",
                content_class="active",
            )
        )

        items_a = sub_repo.get_subresources_for_audit(audit_a)
        assert len(items_a) == 1
        assert items_a[0].url == "https://example.com/a.js"

        items_b = sub_repo.get_subresources_for_audit(audit_b)
        assert len(items_b) == 1
        assert items_b[0].url == "https://example.com/b.js"

    def test_dual_connection_mode(
        self, db: DatabaseManager, test_context: tuple[str, str]
    ) -> None:
        """Verifies repository functions when initialized with a raw sqlite3.Connection inside a transaction."""
        _, audit_id = test_context
        page_repo = PageRepository(db)
        page = page_repo.insert_page(
            PageRecord(
                audit_run_id=audit_id,
                url="https://example.com/raw-conn",
                final_url="https://example.com/raw-conn",
                status_code=200,
            )
        )

        with db.transaction() as conn:
            raw_sub_repo = SubresourceRepository(conn)
            raw_sub_repo.insert_subresource(
                SubresourceRecord(
                    audit_run_id=audit_id,
                    page_id=page.id,
                    url="https://example.com/raw.js",
                    raw_url="/raw.js",
                    tag="script",
                    attribute="src",
                    resource_type="script",
                    content_class="active",
                )
            )

        # Confirm read from DatabaseManager
        persisted = SubresourceRepository(db).get_subresources_by_page(page.id)
        assert len(persisted) == 1
        assert persisted[0].url == "https://example.com/raw.js"


# =============================================================================
# 4. AuditBatchWriter Integration Tests
# =============================================================================


class TestSubresourceBatchWriterIntegration:
    """Verifies that AuditBatchWriter persists subresources atomically alongside pages."""

    def test_batch_writer_persists_subresources(
        self, db: DatabaseManager, test_context: tuple[str, str]
    ) -> None:
        """Verifies subresources in CrawledPageData.html_data are persisted with assigned page_id."""
        _, audit_id = test_context
        writer = AuditBatchWriter(db, audit_id, CancellationToken(), batch_size=5)

        html = """
        <!DOCTYPE html>
        <html>
        <head>
            <script src="/js/app.js"></script>
            <link rel="stylesheet" href="/css/site.css">
        </head>
        <body>
            <img src="/img/logo.png" alt="Logo">
        </body>
        </html>
        """
        parsed = parse_html(html, "https://example.com/landing")
        crawled_page = CrawledPage(
            url="https://example.com/landing",
            final_url="https://example.com/landing",
            status_code=200,
            depth=0,
            content_type="text/html; charset=utf-8",
            response_time_ms=10.0,
            headers={"content-type": "text/html; charset=utf-8"},
            redirect_history=[],
            content_length=len(html.encode("utf-8")),
            html_data=parsed,
            success=True,
        )

        writer.on_page_crawled(crawled_page)
        writer.flush()

        page_repo = PageRepository(db)
        sub_repo = SubresourceRepository(db)

        page = page_repo.get_page_by_url(audit_id, "https://example.com/landing")
        assert page is not None

        subresources = sub_repo.get_subresources_by_page(page.id)
        assert len(subresources) == 3

        urls = {s.url for s in subresources}
        assert "https://example.com/js/app.js" in urls
        assert "https://example.com/css/site.css" in urls
        assert "https://example.com/img/logo.png" in urls

        # Verify page_id was correctly linked
        for s in subresources:
            assert s.page_id == page.id
            assert s.audit_run_id == audit_id

    def test_batch_writer_filters_ineligible_urls(
        self, db: DatabaseManager, test_context: tuple[str, str]
    ) -> None:
        """Verifies data:, blob:, and invalid subresources are skipped during batch flush."""
        _, audit_id = test_context
        writer = AuditBatchWriter(db, audit_id, CancellationToken(), batch_size=5)

        html = """
        <!DOCTYPE html>
        <html>
        <body>
            <img src="data:image/png;base64,iVBORw0KGgoAAAANSUhEUg==">
            <img src="https://example.com/valid.jpg">
        </body>
        </html>
        """
        parsed = parse_html(html, "https://example.com/test-filter")
        crawled_page = CrawledPage(
            url="https://example.com/test-filter",
            final_url="https://example.com/test-filter",
            status_code=200,
            depth=0,
            content_type="text/html; charset=utf-8",
            response_time_ms=10.0,
            headers={"content-type": "text/html; charset=utf-8"},
            redirect_history=[],
            content_length=len(html.encode("utf-8")),
            html_data=parsed,
            success=True,
        )

        writer.on_page_crawled(crawled_page)
        writer.flush()

        page = PageRepository(db).get_page_by_url(audit_id, "https://example.com/test-filter")
        assert page is not None

        subresources = SubresourceRepository(db).get_subresources_by_page(page.id)
        assert len(subresources) == 1
        assert subresources[0].url == "https://example.com/valid.jpg"

    def test_batch_writer_handles_empty_subresources(
        self, db: DatabaseManager, test_context: tuple[str, str]
    ) -> None:
        """Verifies pages with no subresources flush cleanly without errors."""
        _, audit_id = test_context
        writer = AuditBatchWriter(db, audit_id, CancellationToken(), batch_size=2)

        html = "<html><head><title>No Subresources</title></head><body><p>Hello</p></body></html>"
        parsed = parse_html(html, "https://example.com/empty-sub")
        crawled_page = CrawledPage(
            url="https://example.com/empty-sub",
            final_url="https://example.com/empty-sub",
            status_code=200,
            depth=0,
            content_type="text/html; charset=utf-8",
            response_time_ms=10.0,
            headers={"content-type": "text/html; charset=utf-8"},
            redirect_history=[],
            content_length=len(html.encode("utf-8")),
            html_data=parsed,
            success=True,
        )

        writer.on_page_crawled(crawled_page)
        writer.flush()

        page = PageRepository(db).get_page_by_url(audit_id, "https://example.com/empty-sub")
        assert page is not None
        assert SubresourceRepository(db).count_subresources(audit_id, page_id=page.id) == 0

    def test_batch_writer_atomic_rollback_on_subresource_failure(
        self, db: DatabaseManager, test_context: tuple[str, str]
    ) -> None:
        """Verifies that an error during subresource insertion rolls back entire batch atomically."""
        _, audit_id = test_context
        token = CancellationToken()
        writer = AuditBatchWriter(db, audit_id, token, batch_size=1)

        html = "<html><head><script src='/app.js'></script></head><body>Hello</body></html>"
        parsed = parse_html(html, "https://example.com/fail-sub")
        crawled_page = CrawledPage(
            url="https://example.com/fail-sub",
            final_url="https://example.com/fail-sub",
            status_code=200,
            depth=0,
            content_type="text/html; charset=utf-8",
            response_time_ms=10.0,
            headers={"content-type": "text/html; charset=utf-8"},
            redirect_history=[],
            content_length=len(html.encode("utf-8")),
            html_data=parsed,
            success=True,
        )

        orig_bulk_insert = SubresourceRepository.insert_subresources_bulk

        def failing_bulk_insert(self: SubresourceRepository, records: any) -> list[SubresourceRecord]:
            raise sqlite3.OperationalError("Simulated subresource disk failure")

        SubresourceRepository.insert_subresources_bulk = failing_bulk_insert  # type: ignore[assignment]
        try:
            writer.on_page_crawled(crawled_page)

            # Error was flagged and cancellation token triggered
            assert token.is_cancelled is True
            assert writer.has_persistence_error is True
            assert writer.unpersisted_count == 1

            # Atomic transaction rollback check: neither page nor subresources were persisted
            assert PageRepository(db).get_page_by_url(audit_id, "https://example.com/fail-sub") is None
            assert SubresourceRepository(db).count_subresources(audit_id) == 0
        finally:
            SubresourceRepository.insert_subresources_bulk = orig_bulk_insert  # type: ignore[assignment]


# =============================================================================
# 5. AnalysisEngine & AuditAnalysisContext Tests
# =============================================================================


class TestAnalysisEngineAndContextIntegration:
    """Verifies that AnalysisEngine.load_context() loads subresources into AuditAnalysisContext."""

    def test_load_context_populates_subresources_and_cached_lookups(
        self, db: DatabaseManager, test_context: tuple[str, str]
    ) -> None:
        """Verifies subresources are loaded in a single query and indexed by cached properties."""
        _, audit_id = test_context
        page_repo = PageRepository(db)
        sub_repo = SubresourceRepository(db)

        p1 = page_repo.insert_page(
            PageRecord(
                audit_run_id=audit_id,
                url="https://example.com/p1",
                final_url="https://example.com/p1",
                status_code=200,
            )
        )
        p2 = page_repo.insert_page(
            PageRecord(
                audit_run_id=audit_id,
                url="https://example.com/p2",
                final_url="https://example.com/p2",
                status_code=200,
            )
        )

        sub_repo.insert_subresources_bulk(
            [
                SubresourceRecord(
                    audit_run_id=audit_id,
                    page_id=p1.id,
                    url="https://example.com/script1.js",
                    raw_url="/script1.js",
                    tag="script",
                    attribute="src",
                    resource_type="script",
                    content_class="active",
                ),
                SubresourceRecord(
                    audit_run_id=audit_id,
                    page_id=p1.id,
                    url="https://example.com/style1.css",
                    raw_url="/style1.css",
                    tag="link",
                    attribute="href",
                    resource_type="stylesheet",
                    content_class="active",
                ),
                SubresourceRecord(
                    audit_run_id=audit_id,
                    page_id=p2.id,
                    url="https://example.com/photo.png",
                    raw_url="/photo.png",
                    tag="img",
                    attribute="src",
                    resource_type="image",
                    content_class="passive",
                ),
            ]
        )

        engine = AnalysisEngine(db)
        context = engine.load_context(audit_id)

        assert len(context.subresources) == 3

        # Test subresources_by_page_id
        by_page = context.subresources_by_page_id
        assert len(by_page[p1.id]) == 2
        assert len(by_page[p2.id]) == 1

        # Test active_subresources
        active = context.active_subresources
        assert len(active) == 2
        active_urls = {s.url for s in active}
        assert "https://example.com/script1.js" in active_urls
        assert "https://example.com/style1.css" in active_urls

        # Test passive_subresources
        passive = context.passive_subresources
        assert len(passive) == 1
        assert passive[0].url == "https://example.com/photo.png"

    def test_default_audit_analysis_context_backward_compatibility(self) -> None:
        """Verifies default AuditAnalysisContext initializes with empty subresource structures."""
        ctx = AuditAnalysisContext(audit_run_id="test-run")
        assert ctx.subresources == []
        assert ctx.subresources_by_page_id == {}
        assert ctx.active_subresources == []
        assert ctx.passive_subresources == []


# =============================================================================
# 6. End-to-End Pipeline Integration Test
# =============================================================================


class TestEndToEndSubresourcePipeline:
    """Verifies complete data flow: HTML -> Parser -> Crawler/Persistence -> SQLite -> AnalysisContext."""

    def test_end_to_end_subresource_pipeline(
        self, db: DatabaseManager, test_context: tuple[str, str]
    ) -> None:
        """Verifies that subresources extracted from HTML are saved to SQLite and loaded into context."""
        _, audit_id = test_context

        html_content = """
        <!DOCTYPE html>
        <html lang="en">
        <head>
            <meta charset="utf-8">
            <title>E2E Pipeline Page</title>
            <link rel="stylesheet" href="http://insecure.example.com/theme.css">
            <script src="https://secure.example.com/app.js"></script>
        </head>
        <body>
            <h1>E2E Test</h1>
            <img src="http://insecure.example.com/banner.jpg" alt="Banner">
            <video poster="https://secure.example.com/thumb.jpg">
                <source src="http://insecure.example.com/clip.mp4" type="video/mp4">
            </video>
            <iframe src="http://insecure.example.com/embed.html"></iframe>
        </body>
        </html>
        """

        # 1. Parse HTML
        parsed = parse_html(html_content, base_url="https://secure.example.com/page")
        assert len(parsed.subresources) > 0

        # 2. Stage via AuditBatchWriter
        crawled = CrawledPage(
            url="https://secure.example.com/page",
            final_url="https://secure.example.com/page",
            status_code=200,
            depth=0,
            content_type="text/html; charset=utf-8",
            response_time_ms=10.0,
            headers={"content-type": "text/html; charset=utf-8"},
            redirect_history=[],
            content_length=len(html_content.encode("utf-8")),
            html_data=parsed,
            success=True,
        )
        writer = AuditBatchWriter(db, audit_id, CancellationToken(), batch_size=10)
        writer.on_page_crawled(crawled)
        writer.flush()

        # 3. Load via AnalysisEngine
        engine = AnalysisEngine(db)
        context = engine.load_context(audit_id)

        # 4. Verify context data
        assert len(context.pages) == 1
        page_id = context.pages[0].id
        assert page_id is not None

        page_subresources = context.subresources_by_page_id.get(page_id, [])
        assert len(page_subresources) == 6

        # Active subresources: script, theme.css, iframe
        active = context.active_subresources
        assert len(active) == 3
        active_types = {s.resource_type for s in active}
        assert active_types == {"script", "stylesheet", "iframe"}

        # Passive subresources: banner.jpg, thumb.jpg (video poster), clip.mp4 (video source)
        passive = context.passive_subresources
        assert len(passive) == 3
        passive_types = {s.resource_type for s in passive}
        assert passive_types == {"image", "video"}

        # Insecure subresources checkable for future mixed content rules
        insecure_urls = [s.url for s in page_subresources if s.url.startswith("http://")]
        assert len(insecure_urls) == 4
        assert "http://insecure.example.com/theme.css" in insecure_urls
        assert "http://insecure.example.com/banner.jpg" in insecure_urls
        assert "http://insecure.example.com/clip.mp4" in insecure_urls
        assert "http://insecure.example.com/embed.html" in insecure_urls
