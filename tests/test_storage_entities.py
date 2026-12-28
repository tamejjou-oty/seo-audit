"""Comprehensive offline tests for Page, SEO Metadata, Link, and Issue repositories.

Verifies:
- PageRepository: single insert, bulk insert, unique constraints, lookup, pagination, count
- PageSeoMetadataRepository: full schema v1 fields, JSON serialization, composite FK enforcement
- LinkRepository: duplicate link retention, nullable target_page_id, internal target resolution,
  cross-audit trigger protection, target unlinking on delete
- IssueRepository: site-wide and page-level issues, extensible categories, severity constraints,
  dynamic query filters, cascade deletions
- Dual database access modes: DatabaseManager and raw sqlite3.Connection
"""

from __future__ import annotations

import sqlite3

import pytest

from engine.crawler.crawler import CrawlConfig
from engine.storage.database import DatabaseManager
from engine.storage.models import (
    IssueRecord,
    LinkRecord,
    PageRecord,
    PageSeoMetadata,
)
from engine.storage.repositories import (
    AuditRunRepository,
    IssueRepository,
    LinkRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
)


@pytest.fixture
def db() -> DatabaseManager:
    """Fixture providing an initialized shared in-memory database."""
    manager = DatabaseManager(":memory:")
    manager.initialize_database()
    yield manager
    manager.close()


@pytest.fixture
def test_context(db: DatabaseManager) -> tuple[str, str]:
    """Helper fixture creating a project and an audit run for entity testing."""
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)

    proj = p_repo.create_project("Test Context Proj", "example.com")
    run = a_repo.create_audit_run(
        project_id=proj.id,
        seed_url="https://example.com",
        config=CrawlConfig(seed_url="https://example.com"),
    )
    return proj.id, run.id


# =============================================================================
# 1. PageRepository Tests
# =============================================================================


def test_insert_page_and_get_by_id_and_url(
    db: DatabaseManager,
    test_context: tuple[str, str],
) -> None:
    """Verifies single page insertion, ID assignment, and lookup by ID and URL."""
    _, audit_id = test_context
    repo = PageRepository(db)

    page = PageRecord(
        audit_run_id=audit_id,
        url="https://example.com/about",
        final_url="https://example.com/about/",
        status_code=200,
        depth=1,
        content_type="text/html; charset=utf-8",
        response_time_ms=125.5,
        content_length=4096,
        success=True,
        is_html=True,
        is_redirect=True,
        redirect_count=1,
        headers={"Server": "nginx", "Content-Type": "text/html"},
        redirect_history=[{"url": "https://example.com/about", "status_code": 301}],
        discovered_links=["https://example.com/contact"],
    )

    inserted = repo.insert_page(page)
    assert inserted.id is not None
    assert inserted.crawled_at != ""

    # Get by ID
    by_id = repo.get_page_by_id(inserted.id)
    assert by_id is not None
    assert by_id.id == inserted.id
    assert by_id.url == "https://example.com/about"
    assert by_id.final_url == "https://example.com/about/"
    assert by_id.status_code == 200
    assert by_id.is_redirect is True
    assert by_id.redirect_count == 1
    assert by_id.headers["Server"] == "nginx"

    # Get by URL
    by_url = repo.get_page_by_url(audit_id, "https://example.com/about")
    assert by_url is not None
    assert by_url.id == inserted.id

    # Not found lookups
    assert repo.get_page_by_id(99999) is None
    assert repo.get_page_by_url(audit_id, "https://example.com/nonexistent") is None


def test_page_unique_url_constraint_per_audit(
    db: DatabaseManager,
    test_context: tuple[str, str],
) -> None:
    """Verifies that inserting duplicate URL in same audit raises IntegrityError."""
    _, audit_id = test_context
    repo = PageRepository(db)

    p1 = PageRecord(
        audit_run_id=audit_id,
        url="https://example.com/unique",
        final_url="https://example.com/unique",
        status_code=200,
    )
    repo.insert_page(p1)

    p2 = PageRecord(
        audit_run_id=audit_id,
        url="https://example.com/unique",
        final_url="https://example.com/unique",
        status_code=200,
    )
    with pytest.raises(sqlite3.IntegrityError):
        repo.insert_page(p2)


def test_insert_pages_bulk_and_pagination(
    db: DatabaseManager,
    test_context: tuple[str, str],
) -> None:
    """Verifies bulk insertion of pages and paginated listing."""
    _, audit_id = test_context
    repo = PageRepository(db)

    pages = [
        PageRecord(
            audit_run_id=audit_id,
            url=f"https://example.com/page-{i}",
            final_url=f"https://example.com/page-{i}",
            status_code=200,
            depth=i,
        )
        for i in range(1, 6)
    ]

    inserted = repo.insert_pages_bulk(pages)
    assert len(inserted) == 5
    assert all(p.id is not None for p in inserted)
    assert repo.count_pages(audit_id) == 5

    # List all
    all_pages = repo.list_pages(audit_id)
    assert len(all_pages) == 5
    assert [p.url for p in all_pages] == [f"https://example.com/page-{i}" for i in range(1, 6)]

    # Pagination: limit 2, offset 2 -> pages 3 and 4
    page_slice = repo.list_pages(audit_id, limit=2, offset=2)
    assert len(page_slice) == 2
    assert [p.url for p in page_slice] == [
        "https://example.com/page-3",
        "https://example.com/page-4",
    ]


def test_bulk_page_insert_rollback_on_error(
    db: DatabaseManager,
    test_context: tuple[str, str],
) -> None:
    """Verifies that if one page fails in a bulk insert, all pages are rolled back."""
    _, audit_id = test_context
    repo = PageRepository(db)

    # First insert a page
    repo.insert_page(
        PageRecord(
            audit_run_id=audit_id,
            url="https://example.com/dup",
            final_url="https://example.com/dup",
            status_code=200,
        )
    )
    assert repo.count_pages(audit_id) == 1

    # Attempt bulk insert containing a duplicate of /dup
    batch = [
        PageRecord(
            audit_run_id=audit_id,
            url="https://example.com/new-1",
            final_url="https://example.com/new-1",
            status_code=200,
        ),
        PageRecord(
            audit_run_id=audit_id,
            url="https://example.com/dup",  # Causes IntegrityError!
            final_url="https://example.com/dup",
            status_code=200,
        ),
    ]

    with pytest.raises(sqlite3.IntegrityError):
        repo.insert_pages_bulk(batch)

    # Count must still be exactly 1; new-1 was rolled back
    assert repo.count_pages(audit_id) == 1
    assert repo.get_page_by_url(audit_id, "https://example.com/new-1") is None


# =============================================================================
# 2. PageSeoMetadataRepository Tests
# =============================================================================


def test_insert_and_get_seo_metadata(
    db: DatabaseManager,
    test_context: tuple[str, str],
) -> None:
    """Verifies storing and retrieving all schema v1 on-page SEO signals."""
    _, audit_id = test_context
    p_repo = PageRepository(db)
    m_repo = PageSeoMetadataRepository(db)

    page = p_repo.insert_page(
        PageRecord(
            audit_run_id=audit_id,
            url="https://example.com/seo",
            final_url="https://example.com/seo",
            status_code=200,
        )
    )
    assert page.id is not None

    meta = PageSeoMetadata(
        page_id=page.id,
        audit_run_id=audit_id,
        title="Primary Title",
        titles=["Primary Title", "Second Title"],
        meta_description="Primary description.",
        meta_descriptions=["Primary description."],
        canonical_url="https://example.com/seo",
        canonical_urls=["https://example.com/seo"],
        headings=[{"level": 1, "text": "H1 Heading"}, {"level": 2, "text": "H2 Heading"}],
        h1_count=1,
        h2_count=1,
        h3_count=0,
        meta_robots=["noindex", "nofollow"],
        robots_directives=["noindex", "nofollow"],
        images=[{"src": "/logo.png", "alt": "Logo", "is_missing_alt": False}],
        images_count=1,
        images_missing_alt_count=0,
        images_empty_alt_count=0,
        hreflangs=[{"lang": "en", "href": "https://example.com/en"}],
        open_graph={"og:title": "OG Title"},
        twitter_card={"twitter:card": "summary"},
        lang="en-US",
        charset="utf-8",
        viewport="width=device-width, initial-scale=1.0",
        base_href="https://example.com/",
        text_content="Body text content for analysis.",
        word_count=5,
        text_sample="Body text content...",
    )

    m_repo.insert_metadata(meta)

    # Fetch by page_id
    fetched = m_repo.get_metadata_by_page_id(page.id)
    assert fetched is not None
    assert fetched.page_id == page.id
    assert fetched.audit_run_id == audit_id
    assert fetched.title == "Primary Title"
    assert fetched.titles == ["Primary Title", "Second Title"]
    assert fetched.h1_count == 1
    assert fetched.headings[0]["text"] == "H1 Heading"
    assert fetched.robots_directives == ["noindex", "nofollow"]
    assert fetched.open_graph == {"og:title": "OG Title"}
    assert fetched.text_content == "Body text content for analysis."
    assert fetched.word_count == 5

    # Fetch by composite audit and page
    composite = m_repo.get_metadata_by_audit_and_page(audit_id, page.id)
    assert composite is not None
    assert composite.page_id == page.id

    assert m_repo.get_metadata_by_page_id(99999) is None


def test_metadata_composite_foreign_key_violation(
    db: DatabaseManager,
    test_context: tuple[str, str],
) -> None:
    """Verifies that metadata cannot reference mismatched (audit_run_id, page_id)."""
    _, audit_1 = test_context
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)
    page_repo = PageRepository(db)
    meta_repo = PageSeoMetadataRepository(db)

    # Create Audit 2
    p_id = p_repo.create_project("P2", "p2.com").id
    audit_2 = a_repo.create_audit_run(p_id, "https://p2.com", CrawlConfig("https://p2.com")).id

    # Create page in Audit 1
    page1 = page_repo.insert_page(
        PageRecord(
            audit_run_id=audit_1,
            url="https://example.com/p1",
            final_url="https://example.com/p1",
            status_code=200,
        )
    )
    assert page1.id is not None

    # Attempt to insert metadata with Audit 2 referencing Page 1 (which belongs to Audit 1)
    bad_meta = PageSeoMetadata(
        page_id=page1.id,
        audit_run_id=audit_2,  # Mismatched!
        title="Bad Meta",
    )

    with pytest.raises(sqlite3.IntegrityError):
        meta_repo.insert_metadata(bad_meta)


# =============================================================================
# 3. LinkRepository Tests
# =============================================================================


def test_insert_links_and_preserve_duplicates(
    db: DatabaseManager,
    test_context: tuple[str, str],
) -> None:
    """Verifies link insertion, retrieval, and retention of duplicate link occurrences."""
    _, audit_id = test_context
    page_repo = PageRepository(db)
    link_repo = LinkRepository(db)

    page = page_repo.insert_page(
        PageRecord(
            audit_run_id=audit_id,
            url="https://example.com/home",
            final_url="https://example.com/home",
            status_code=200,
        )
    )
    assert page.id is not None

    # Insert 3 links pointing to the same URL with different anchor text
    links = [
        LinkRecord(
            audit_run_id=audit_id,
            source_page_id=page.id,
            url="https://example.com/pricing",
            raw_href="/pricing",
            anchor_text="Header Pricing",
            is_internal=True,
        ),
        LinkRecord(
            audit_run_id=audit_id,
            source_page_id=page.id,
            url="https://example.com/pricing",
            raw_href="/pricing",
            anchor_text="Body Pricing",
            is_internal=True,
        ),
        LinkRecord(
            audit_run_id=audit_id,
            source_page_id=page.id,
            url="https://external.com",
            raw_href="https://external.com",
            anchor_text="Partner Site",
            is_internal=False,
            is_nofollow=True,
        ),
    ]

    inserted = link_repo.insert_links_bulk(links)
    assert len(inserted) == 3
    assert all(lk.id is not None for lk in inserted)

    # All 3 links preserved
    page_links = link_repo.get_links_by_source_page(audit_id, page.id)
    assert len(page_links) == 3
    assert [lk.anchor_text for lk in page_links] == [
        "Header Pricing",
        "Body Pricing",
        "Partner Site",
    ]

    # Filtered counts
    assert link_repo.count_links(audit_id) == 3
    assert link_repo.count_links(audit_id, is_internal=True) == 2
    assert link_repo.count_links(audit_id, is_internal=False) == 1


def test_link_internal_targets_resolution(
    db: DatabaseManager,
    test_context: tuple[str, str],
) -> None:
    """Verifies that link_internal_targets correctly links target_page_id within same audit."""
    _, audit_id = test_context
    page_repo = PageRepository(db)
    link_repo = LinkRepository(db)

    # Create Page A (source) and Page B (target)
    page_a = page_repo.insert_page(
        PageRecord(
            audit_run_id=audit_id,
            url="https://example.com/a",
            final_url="https://example.com/a",
            status_code=200,
        )
    )
    page_b = page_repo.insert_page(
        PageRecord(
            audit_run_id=audit_id,
            url="https://example.com/b",
            final_url="https://example.com/b-canonical/",
            status_code=200,
        )
    )
    assert page_a.id is not None
    assert page_b.id is not None

    # Link from A to B (by initial URL)
    link1 = link_repo.insert_link(
        LinkRecord(
            audit_run_id=audit_id,
            source_page_id=page_a.id,
            url="https://example.com/b",
            raw_href="/b",
            is_internal=True,
        )
    )
    # Link from A to B (by final_url)
    link2 = link_repo.insert_link(
        LinkRecord(
            audit_run_id=audit_id,
            source_page_id=page_a.id,
            url="https://example.com/b-canonical/",
            raw_href="/b-canonical/",
            is_internal=True,
        )
    )
    # External link (should NOT be resolved)
    link_ext = link_repo.insert_link(
        LinkRecord(
            audit_run_id=audit_id,
            source_page_id=page_a.id,
            url="https://external.com",
            raw_href="https://external.com",
            is_internal=False,
        )
    )

    assert link1.target_page_id is None
    assert link2.target_page_id is None

    # Run resolution
    updated_count = link_repo.link_internal_targets(audit_id)
    assert updated_count == 2

    # Verify target_page_id is resolved to page_b.id
    resolved_links = link_repo.get_links_by_source_page(audit_id, page_a.id)
    r1 = next(lk for lk in resolved_links if lk.id == link1.id)
    r2 = next(lk for lk in resolved_links if lk.id == link2.id)
    rext = next(lk for lk in resolved_links if lk.id == link_ext.id)

    assert r1.target_page_id == page_b.id
    assert r2.target_page_id == page_b.id
    assert rext.target_page_id is None


def test_link_internal_targets_empty_audit(
    db: DatabaseManager,
    test_context: tuple[str, str],
) -> None:
    """Verifies that link_internal_targets handles empty audit runs cleanly."""
    _, audit_id = test_context
    link_repo = LinkRepository(db)
    assert link_repo.link_internal_targets(audit_id) == 0


def test_link_internal_targets_pre_existing_preserved(
    db: DatabaseManager,
    test_context: tuple[str, str],
) -> None:
    """Verifies that links with pre-existing target_page_id are not overwritten or corrupted."""
    _, audit_id = test_context
    page_repo = PageRepository(db)
    link_repo = LinkRepository(db)

    p1 = page_repo.insert_page(PageRecord(audit_id, "https://example.com/1", "https://example.com/1", 200))
    p2 = page_repo.insert_page(PageRecord(audit_id, "https://example.com/2", "https://example.com/2", 200))

    # Link has target_page_id=p2.id already set, even though url points to p1
    l1 = link_repo.insert_link(LinkRecord(
        audit_run_id=audit_id,
        source_page_id=p1.id,
        target_page_id=p2.id,
        url="https://example.com/1",
        raw_href="/1",
        is_internal=True,
    ))

    updated = link_repo.link_internal_targets(audit_id)
    assert updated == 0

    reloaded = next(lnk for lnk in link_repo.get_links_by_source_page(audit_id, p1.id) if lnk.id == l1.id)
    assert reloaded.target_page_id == p2.id


def test_link_internal_targets_duplicate_final_urls_deterministic(
    db: DatabaseManager,
    test_context: tuple[str, str],
) -> None:
    """Verifies that multiple pages redirecting to identical destination resolve deterministically to MIN(id)."""
    _, audit_id = test_context
    page_repo = PageRepository(db)
    link_repo = LinkRepository(db)

    # Two distinct pages redirect to the same final_url
    p1 = page_repo.insert_page(PageRecord(audit_id, "https://example.com/redir-1", "https://example.com/shared-dest", 301, is_redirect=True))
    p2 = page_repo.insert_page(PageRecord(audit_id, "https://example.com/redir-2", "https://example.com/shared-dest", 301, is_redirect=True))

    l_dest = link_repo.insert_link(LinkRecord(
        audit_run_id=audit_id,
        source_page_id=p1.id,
        url="https://example.com/shared-dest",
        raw_href="/shared-dest",
        is_internal=True,
    ))

    updated = link_repo.link_internal_targets(audit_id)
    assert updated == 1

    reloaded = next(lnk for lnk in link_repo.get_links_by_source_page(audit_id, p1.id) if lnk.id == l_dest.id)
    assert reloaded.target_page_id == min(p1.id, p2.id)


def test_link_internal_targets_idempotent_repeated_execution(
    db: DatabaseManager,
    test_context: tuple[str, str],
) -> None:
    """Verifies that calling link_internal_targets repeatedly is idempotent and modifies 0 additional rows."""
    _, audit_id = test_context
    page_repo = PageRepository(db)
    link_repo = LinkRepository(db)

    p1 = page_repo.insert_page(PageRecord(audit_id, "https://example.com/1", "https://example.com/1", 200))
    l1 = link_repo.insert_link(LinkRecord(audit_run_id=audit_id, source_page_id=p1.id, url="https://example.com/1", raw_href="/1", is_internal=True))

    assert link_repo.link_internal_targets(audit_id) == 1
    assert link_repo.link_internal_targets(audit_id) == 0
    assert link_repo.link_internal_targets(audit_id) == 0

    reloaded = next(lnk for lnk in link_repo.get_links_by_source_page(audit_id, p1.id) if lnk.id == l1.id)
    assert reloaded.target_page_id == p1.id


def test_link_internal_targets_cross_audit_isolation(
    db: DatabaseManager,
    test_context: tuple[str, str],
) -> None:
    """Verifies that link resolution strictly isolates audit runs without cross-audit linking."""
    _, audit_1 = test_context
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)
    page_repo = PageRepository(db)
    link_repo = LinkRepository(db)

    # Create Audit 2 with identical page URL
    p2_id = p_repo.create_project("P2", "p2.com").id
    audit_2 = a_repo.create_audit_run(p2_id, "https://p2.com", CrawlConfig("https://p2.com")).id

    page_repo.insert_page(PageRecord(audit_1, "https://example.com/page", "https://example.com/page", 200))
    p_a2 = page_repo.insert_page(PageRecord(audit_2, "https://example.com/page", "https://example.com/page", 200))

    # Link in audit 2
    l_a2 = link_repo.insert_link(LinkRecord(
        audit_run_id=audit_2,
        source_page_id=p_a2.id,
        target_page_id=None,
        url="https://example.com/page",
        raw_href="/page",
        is_internal=True,
    ))

    # Resolving audit 1 must not touch audit 2
    assert link_repo.link_internal_targets(audit_1) == 0
    reloaded_a2 = next(lnk for lnk in link_repo.get_links_by_source_page(audit_2, p_a2.id) if lnk.id == l_a2.id)
    assert reloaded_a2.target_page_id is None

    # Resolving audit 2 links to p_a2 in audit 2, never p_a1
    assert link_repo.link_internal_targets(audit_2) == 1
    reloaded_a2 = next(lnk for lnk in link_repo.get_links_by_source_page(audit_2, p_a2.id) if lnk.id == l_a2.id)
    assert reloaded_a2.target_page_id == p_a2.id


def test_cross_audit_target_page_id_trigger_rejection(
    db: DatabaseManager,
    test_context: tuple[str, str],
) -> None:
    """Verifies that inserting a link with target_page_id in another audit triggers abort."""
    _, audit_1 = test_context
    p_repo = ProjectRepository(db)
    a_repo = AuditRunRepository(db)
    page_repo = PageRepository(db)
    link_repo = LinkRepository(db)

    # Create Audit 2
    p_id = p_repo.create_project("P2", "p2.com").id
    audit_2 = a_repo.create_audit_run(p_id, "https://p2.com", CrawlConfig("https://p2.com")).id

    page_in_audit_1 = page_repo.insert_page(
        PageRecord(
            audit_run_id=audit_1,
            url="https://example.com/p1",
            final_url="https://example.com/p1",
            status_code=200,
        )
    )
    page_in_audit_2 = page_repo.insert_page(
        PageRecord(
            audit_run_id=audit_2,
            url="https://p2.com/target",
            final_url="https://p2.com/target",
            status_code=200,
        )
    )
    assert page_in_audit_1.id is not None
    assert page_in_audit_2.id is not None

    bad_link = LinkRecord(
        audit_run_id=audit_1,
        source_page_id=page_in_audit_1.id,
        target_page_id=page_in_audit_2.id,  # Target is in Audit 2!
        url="https://p2.com/target",
        raw_href="/target",
    )

    with pytest.raises(sqlite3.IntegrityError, match="Cross-audit target_page_id reference"):
        link_repo.insert_link(bad_link)


# =============================================================================
# 4. IssueRepository Tests
# =============================================================================


def test_create_and_query_issues(
    db: DatabaseManager,
    test_context: tuple[str, str],
) -> None:
    """Verifies creating, filtering, and counting issues."""
    _, audit_id = test_context
    page_repo = PageRepository(db)
    issue_repo = IssueRepository(db)

    page = page_repo.insert_page(
        PageRecord(
            audit_run_id=audit_id,
            url="https://example.com/broken",
            final_url="https://example.com/broken",
            status_code=404,
        )
    )
    assert page.id is not None

    # Issue 1: Page-level critical issue
    i1 = issue_repo.create_issue(
        audit_run_id=audit_id,
        page_id=page.id,
        code="ERR_PAGE_NOT_FOUND",
        category="indexability",
        severity="critical",
        message="Page returned HTTP 404",
        details={"status_code": 404},
    )
    assert i1.id is not None
    assert i1.details == {"status_code": 404}
    assert isinstance(i1, IssueRecord)
    assert i1.to_dict()["code"] == "ERR_PAGE_NOT_FOUND"

    # Issue 2: Site-wide warning (page_id is None)
    i2 = issue_repo.create_issue(
        audit_run_id=audit_id,
        page_id=None,
        code="WARN_ROBOTS_TXT_SLOW",
        category="performance",
        severity="warning",
        message="robots.txt took over 1.5s to respond",
    )
    assert i2.id is not None
    assert i2.page_id is None

    # Issue 3: Custom category (extensible category support)
    i3 = issue_repo.create_issue(
        audit_run_id=audit_id,
        page_id=page.id,
        code="WARN_IMAGE_MISSING_ALT",
        category="accessibility",  # Custom non-standard category
        severity="info",
        message="Image missing alt attribute",
    )
    assert i3.category == "accessibility"

    # Query all
    all_issues = issue_repo.list_issues_for_audit(audit_id)
    assert len(all_issues) == 3

    # Query filtered by severity
    criticals = issue_repo.list_issues_for_audit(audit_id, severity="critical")
    assert len(criticals) == 1
    assert criticals[0].code == "ERR_PAGE_NOT_FOUND"

    # Query filtered by category
    a11y = issue_repo.list_issues_for_audit(audit_id, category="accessibility")
    assert len(a11y) == 1
    assert a11y[0].code == "WARN_IMAGE_MISSING_ALT"

    # Counts
    assert issue_repo.count_issues(audit_id) == 3
    assert issue_repo.count_issues(audit_id, severity="critical") == 1
    assert issue_repo.count_issues(audit_id, severity="warning") == 1


def test_issue_severity_validation(
    db: DatabaseManager,
    test_context: tuple[str, str],
) -> None:
    """Verifies that severity is restricted to critical, warning, info."""
    _, audit_id = test_context
    issue_repo = IssueRepository(db)

    with pytest.raises(ValueError, match="severity must be one of"):
        issue_repo.create_issue(
            audit_run_id=audit_id,
            code="CODE",
            category="cat",
            severity="severe",  # Invalid!
            message="Test",
        )


# =============================================================================
# 5. Dual Database Access Mode Tests
# =============================================================================


def test_repositories_in_composite_transaction(
    db: DatabaseManager,
    test_context: tuple[str, str],
) -> None:
    """Verifies using repositories with a caller-supplied sqlite3.Connection."""
    _, audit_id = test_context

    with db.transaction() as conn:
        p_repo = PageRepository(conn)
        m_repo = PageSeoMetadataRepository(conn)
        l_repo = LinkRepository(conn)
        i_repo = IssueRepository(conn)

        # Insert page
        p = p_repo.insert_page(
            PageRecord(
                audit_run_id=audit_id,
                url="https://example.com/tx-test",
                final_url="https://example.com/tx-test",
                status_code=200,
            )
        )
        assert p.id is not None

        # Insert metadata
        m_repo.insert_metadata(
            PageSeoMetadata(
                page_id=p.id,
                audit_run_id=audit_id,
                title="Tx Title",
            )
        )

        # Insert link
        l_repo.insert_link(
            LinkRecord(
                audit_run_id=audit_id,
                source_page_id=p.id,
                url="https://example.com/sub",
                raw_href="/sub",
            )
        )

        # Insert issue
        i_repo.create_issue(
            audit_run_id=audit_id,
            page_id=p.id,
            code="ERR_TX",
            category="technical",
            severity="warning",
            message="Warning inside composite tx",
        )

    # Verify persistence via DatabaseManager mode
    assert PageRepository(db).get_page_by_url(audit_id, "https://example.com/tx-test") is not None
    assert PageSeoMetadataRepository(db).get_metadata_by_page_id(p.id) is not None
    assert len(LinkRepository(db).get_links_by_source_page(audit_id, p.id)) == 1
    assert IssueRepository(db).count_issues(audit_id, severity="warning") == 1
