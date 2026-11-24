"""Comprehensive test suite for the SEO TOP AUDIT data export engine.

Verifies:
- CSV and TSV formatting with UTF-8 BOM (\xef\xbb\xbf).
- Arabic and Unicode preservation.
- Escaping of quotes, commas, tabs, and multiline values.
- Empty dataset exports (BOM + headers only, row_count == 0).
- Large dataset streaming.
- Strict audit_run_id isolation.
- Filtered versus unfiltered exports across pages, links, and issues.
- DesktopBridge IPC integration and parameter validation.
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest

from engine.crawler.crawler import CrawlConfig
from engine.desktop_bridge import DesktopBridge
from engine.export.models import DatasetType, ExportFormat
from engine.export.service import export_dataset
from engine.storage.database import DatabaseManager
from engine.storage.models import LinkRecord, PageRecord, PageSeoMetadata
from engine.storage.repositories import (
    AuditRunRepository,
    IssueRepository,
    LinkRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
)


@pytest.fixture
def db(tmp_path: Path) -> DatabaseManager:
    """Fixture providing an initialized SQLite database in a temporary directory."""
    db_file = tmp_path / "test_export.db"
    manager = DatabaseManager(str(db_file))
    manager.initialize_database()
    yield manager
    manager.close()


@pytest.fixture
def sample_audit(db: DatabaseManager) -> tuple[str, str]:
    """Helper creating a parent project and an audit run, returning (project_id, audit_run_id)."""
    proj_repo = ProjectRepository(db)
    proj = proj_repo.create_project(name="Export Test Site", domain="export-test.com")

    audit_repo = AuditRunRepository(db)
    audit = audit_repo.create_audit_run(
        project_id=proj.id,
        seed_url="https://export-test.com",
        config=CrawlConfig(seed_url="https://export-test.com"),
    )
    return proj.id, audit.id


def _add_page(
    page_repo: PageRepository,
    audit_run_id: str,
    url: str,
    final_url: str | None = None,
    status_code: int = 200,
    depth: int = 0,
    content_type: str = "text/html; charset=utf-8",
    response_time_ms: float = 123.45,
    content_length: int = 5432,
    success: bool = True,
) -> PageRecord:
    rec = PageRecord(
        audit_run_id=audit_run_id,
        url=url,
        final_url=final_url or url,
        status_code=status_code,
        depth=depth,
        content_type=content_type,
        response_time_ms=response_time_ms,
        content_length=content_length,
        success=success,
    )
    return page_repo.insert_page(rec)


def _add_link(
    link_repo: LinkRepository,
    audit_run_id: str,
    source_page_id: int,
    url: str,
    raw_href: str | None = None,
    anchor_text: str = "",
    is_internal: bool = True,
    is_nofollow: bool = False,
    is_sponsored: bool = False,
    is_ugc: bool = False,
) -> LinkRecord:
    rec = LinkRecord(
        audit_run_id=audit_run_id,
        source_page_id=source_page_id,
        url=url,
        raw_href=raw_href or url,
        anchor_text=anchor_text,
        is_internal=is_internal,
        is_nofollow=is_nofollow,
        is_sponsored=is_sponsored,
        is_ugc=is_ugc,
    )
    return link_repo.insert_link(rec)


def _add_metadata(
    seo_repo: PageSeoMetadataRepository,
    page_id: int,
    audit_run_id: str,
    title: str | None = None,
    meta_description: str | None = None,
    canonical_url: str | None = None,
    h1_count: int = 0,
    word_count: int = 0,
) -> PageSeoMetadata:
    meta = PageSeoMetadata(
        page_id=page_id,
        audit_run_id=audit_run_id,
        title=title,
        meta_description=meta_description,
        canonical_url=canonical_url,
        h1_count=h1_count,
        word_count=word_count,
    )
    return seo_repo.insert_metadata(meta)


# =============================================================================
# 1. Format & Encoding Tests (CSV, TSV, UTF-8 BOM, Escaping)
# =============================================================================


def test_csv_export_format_and_utf8_bom(db: DatabaseManager, sample_audit: tuple[str, str], tmp_path: Path) -> None:
    """Verifies that CSV export writes UTF-8 BOM and valid comma-delimited rows."""
    _, audit_id = sample_audit

    page_repo = PageRepository(db)
    p1 = _add_page(page_repo, audit_id, "https://export-test.com/")

    seo_repo = PageSeoMetadataRepository(db)
    _add_metadata(
        seo_repo=seo_repo,
        page_id=p1.id,
        audit_run_id=audit_id,
        title="Homepage Title",
        meta_description="Homepage meta description",
        canonical_url="https://export-test.com/",
        h1_count=1,
        word_count=450,
    )

    out_file = tmp_path / "pages.csv"
    res = export_dataset(
        db=db,
        audit_run_id=audit_id,
        dataset_type=DatasetType.PAGES,
        file_format=ExportFormat.CSV,
        output_path=out_file,
    )

    assert res.file_path == out_file
    assert res.row_count == 1
    assert out_file.exists()

    # Verify UTF-8 BOM at the very beginning of the raw bytes
    raw_bytes = out_file.read_bytes()
    assert raw_bytes.startswith(b"\xef\xbb\xbf"), "Export file must start with UTF-8 BOM"

    # Read back with standard csv.reader
    with open(out_file, "r", encoding="utf-8-sig") as f:
        reader = list(csv.reader(f, delimiter=","))

    assert len(reader) == 2  # 1 header + 1 data row
    headers = reader[0]
    data = reader[1]

    assert "URL" in headers
    assert "Title" in headers
    assert data[headers.index("URL")] == "https://export-test.com/"
    assert data[headers.index("Title")] == "Homepage Title"
    assert data[headers.index("Word Count")] == "450"
    assert data[headers.index("Success")] == "true"


def test_tsv_export_format_and_tab_delimiters(db: DatabaseManager, sample_audit: tuple[str, str], tmp_path: Path) -> None:
    """Verifies that TSV export uses tab delimiters with UTF-8 BOM."""
    _, audit_id = sample_audit

    page_repo = PageRepository(db)
    _add_page(page_repo, audit_id, "https://export-test.com/about", depth=1)

    out_file = tmp_path / "pages.tsv"
    res = export_dataset(
        db=db,
        audit_run_id=audit_id,
        dataset_type=DatasetType.PAGES,
        file_format=ExportFormat.TSV,
        output_path=out_file,
    )

    assert res.file_format == ExportFormat.TSV
    assert res.row_count == 1

    # Verify UTF-8 BOM
    raw_bytes = out_file.read_bytes()
    assert raw_bytes.startswith(b"\xef\xbb\xbf")

    # Read back with tab delimiter
    with open(out_file, "r", encoding="utf-8-sig") as f:
        reader = list(csv.reader(f, delimiter="\t"))

    assert len(reader) == 2
    headers = reader[0]
    data = reader[1]
    assert data[headers.index("URL")] == "https://export-test.com/about"


def test_arabic_and_multilingual_unicode_preservation(
    db: DatabaseManager, sample_audit: tuple[str, str], tmp_path: Path
) -> None:
    """Verifies complete preservation of Arabic text and non-ASCII Unicode."""
    _, audit_id = sample_audit

    page_repo = PageRepository(db)
    p1 = _add_page(page_repo, audit_id, "https://export-test.com/ar/about")

    seo_repo = PageSeoMetadataRepository(db)
    _add_metadata(
        seo_repo=seo_repo,
        page_id=p1.id,
        audit_run_id=audit_id,
        title="تقرير تدقيق تحسين محركات البحث — تجربة",
        meta_description="وصف الميتا باللغة العربية مع نصوص متعددة اللغات: 日本語 & Ümlaut",
    )

    link_repo = LinkRepository(db)
    _add_link(
        link_repo,
        audit_id,
        p1.id,
        "https://export-test.com/ar/contact",
        raw_href="/ar/contact",
        anchor_text="اتصل بنا الآن",
        is_internal=True,
    )

    # Export Pages
    pages_csv = tmp_path / "arabic_pages.csv"
    res_p = export_dataset(
        db=db,
        audit_run_id=audit_id,
        dataset_type=DatasetType.PAGES,
        output_path=pages_csv,
    )
    assert res_p.row_count == 1

    with open(pages_csv, "r", encoding="utf-8-sig") as f:
        reader = list(csv.reader(f))
    headers = reader[0]
    row = reader[1]
    assert row[headers.index("Title")] == "تقرير تدقيق تحسين محركات البحث — تجربة"
    assert "日本語" in row[headers.index("Meta Description")]
    assert "Ümlaut" in row[headers.index("Meta Description")]

    # Export Links
    links_csv = tmp_path / "arabic_links.csv"
    res_l = export_dataset(
        db=db,
        audit_run_id=audit_id,
        dataset_type=DatasetType.LINKS,
        output_path=links_csv,
    )
    assert res_l.row_count == 1

    with open(links_csv, "r", encoding="utf-8-sig") as f:
        l_reader = list(csv.reader(f))
    l_headers = l_reader[0]
    l_row = l_reader[1]
    assert l_row[l_headers.index("Anchor Text")] == "اتصل بنا الآن"


def test_escaping_quotes_commas_tabs_and_newlines(
    db: DatabaseManager, sample_audit: tuple[str, str], tmp_path: Path
) -> None:
    """Verifies that quotes, commas, tabs, and multiline values are correctly escaped."""
    _, audit_id = sample_audit

    page_repo = PageRepository(db)
    p1 = _add_page(page_repo, audit_id, "https://export-test.com/weird-page")

    complex_title = 'Title with "double quotes", commas, and \t tabs'
    complex_desc = "Line 1\nLine 2\r\nLine 3 with, comma and \"quotes\""

    seo_repo = PageSeoMetadataRepository(db)
    _add_metadata(
        seo_repo=seo_repo,
        page_id=p1.id,
        audit_run_id=audit_id,
        title=complex_title,
        meta_description=complex_desc,
    )

    # 1. Test CSV escaping
    csv_file = tmp_path / "escaped.csv"
    export_dataset(
        db=db,
        audit_run_id=audit_id,
        dataset_type=DatasetType.PAGES,
        file_format=ExportFormat.CSV,
        output_path=csv_file,
    )

    with open(csv_file, "r", encoding="utf-8-sig", newline="") as f:
        reader = list(csv.reader(f))
    headers = reader[0]
    data = reader[1]
    assert data[headers.index("Title")] == complex_title
    assert data[headers.index("Meta Description")] == complex_desc

    # 2. Test TSV escaping
    tsv_file = tmp_path / "escaped.tsv"
    export_dataset(
        db=db,
        audit_run_id=audit_id,
        dataset_type=DatasetType.PAGES,
        file_format=ExportFormat.TSV,
        output_path=tsv_file,
    )

    with open(tsv_file, "r", encoding="utf-8-sig", newline="") as f:
        tsv_reader = list(csv.reader(f, delimiter="\t"))
    tsv_headers = tsv_reader[0]
    tsv_data = tsv_reader[1]
    assert tsv_data[tsv_headers.index("Title")] == complex_title
    assert tsv_data[tsv_headers.index("Meta Description")] == complex_desc


def test_empty_dataset_export_has_headers_and_zero_rows(
    db: DatabaseManager, sample_audit: tuple[str, str], tmp_path: Path
) -> None:
    """Verifies that an empty dataset generates a valid file with UTF-8 BOM, headers, and 0 data rows."""
    _, audit_id = sample_audit

    for d_type in (DatasetType.PAGES, DatasetType.LINKS, DatasetType.ISSUES):
        out_file = tmp_path / f"empty_{d_type.value}.csv"
        res = export_dataset(
            db=db,
            audit_run_id=audit_id,
            dataset_type=d_type,
            output_path=out_file,
        )

        assert res.row_count == 0
        assert out_file.exists()

        raw_bytes = out_file.read_bytes()
        assert raw_bytes.startswith(b"\xef\xbb\xbf")

        with open(out_file, "r", encoding="utf-8-sig") as f:
            lines = list(csv.reader(f))

        assert len(lines) == 1, f"Expected only header row for empty {d_type.value}"
        assert len(lines[0]) > 0


# =============================================================================
# 2. Strict Audit Isolation Tests
# =============================================================================


def test_strict_audit_isolation(db: DatabaseManager, tmp_path: Path) -> None:
    """Verifies that data from one audit run is never leaked into another audit's export."""
    proj_repo = ProjectRepository(db)
    proj = proj_repo.create_project(name="Isolation Test", domain="iso-test.com")

    audit_repo = AuditRunRepository(db)
    audit1 = audit_repo.create_audit_run(
        project_id=proj.id,
        seed_url="https://iso-test.com/run1",
        config=CrawlConfig(seed_url="https://iso-test.com/run1"),
    )
    audit2 = audit_repo.create_audit_run(
        project_id=proj.id,
        seed_url="https://iso-test.com/run2",
        config=CrawlConfig(seed_url="https://iso-test.com/run2"),
    )

    page_repo = PageRepository(db)
    p1 = _add_page(page_repo, audit1.id, "https://iso-test.com/shared-path", status_code=200)
    p2 = _add_page(page_repo, audit2.id, "https://iso-test.com/shared-path", status_code=404)

    link_repo = LinkRepository(db)
    _add_link(link_repo, audit1.id, p1.id, "https://iso-test.com/link-1", anchor_text="Audit 1 Link")
    _add_link(link_repo, audit2.id, p2.id, "https://iso-test.com/link-2", anchor_text="Audit 2 Link")

    issue_repo = IssueRepository(db)
    issue_repo.create_issue(
        audit_run_id=audit1.id,
        page_id=p1.id,
        code="audit_1_issue",
        category="content",
        severity="critical",
        message="Critical issue in Audit 1",
    )
    issue_repo.create_issue(
        audit_run_id=audit2.id,
        page_id=p2.id,
        code="audit_2_issue",
        category="links",
        severity="warning",
        message="Warning issue in Audit 2",
    )

    # 1. Export Audit 1 Pages
    f1_pages = tmp_path / "a1_pages.csv"
    res1_p = export_dataset(db=db, audit_run_id=audit1.id, dataset_type="pages", output_path=f1_pages)
    assert res1_p.row_count == 1
    with open(f1_pages, "r", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    assert rows[1][rows[0].index("Status Code")] == "200"

    # 2. Export Audit 2 Pages
    f2_pages = tmp_path / "a2_pages.csv"
    res2_p = export_dataset(db=db, audit_run_id=audit2.id, dataset_type="pages", output_path=f2_pages)
    assert res2_p.row_count == 1
    with open(f2_pages, "r", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    assert rows[1][rows[0].index("Status Code")] == "404"

    # 3. Export Links
    f1_links = tmp_path / "a1_links.csv"
    export_dataset(db=db, audit_run_id=audit1.id, dataset_type="links", output_path=f1_links)
    with open(f1_links, "r", encoding="utf-8-sig") as f:
        l_rows = list(csv.reader(f))
    assert l_rows[1][l_rows[0].index("Anchor Text")] == "Audit 1 Link"

    # 4. Export Issues
    f1_issues = tmp_path / "a1_issues.csv"
    export_dataset(db=db, audit_run_id=audit1.id, dataset_type="issues", output_path=f1_issues)
    with open(f1_issues, "r", encoding="utf-8-sig") as f:
        i_rows = list(csv.reader(f))
    assert i_rows[1][i_rows[0].index("Code")] == "audit_1_issue"


# =============================================================================
# 3. Filtered vs Unfiltered Export Tests
# =============================================================================


def test_pages_filtering_status_code_and_search(
    db: DatabaseManager, sample_audit: tuple[str, str], tmp_path: Path
) -> None:
    """Verifies that pages exports accurately apply status_code and search filters."""
    _, audit_id = sample_audit

    page_repo = PageRepository(db)
    _add_page(page_repo, audit_id, "https://site.com/", status_code=200)
    _add_page(page_repo, audit_id, "https://site.com/broken", status_code=404)
    _add_page(page_repo, audit_id, "https://site.com/error", status_code=500)
    _add_page(page_repo, audit_id, "https://site.com/about", status_code=200)

    # 1. Unfiltered: 4 pages
    res_all = export_dataset(db=db, audit_run_id=audit_id, dataset_type="pages", output_path=tmp_path / "all.csv")
    assert res_all.row_count == 4

    # 2. Filter status_code=200: 2 pages
    res_200 = export_dataset(
        db=db,
        audit_run_id=audit_id,
        dataset_type="pages",
        filters={"status_code": 200},
        output_path=tmp_path / "status_200.csv",
    )
    assert res_200.row_count == 2

    # 3. Filter status_code=404: 1 page
    res_404 = export_dataset(
        db=db,
        audit_run_id=audit_id,
        dataset_type="pages",
        filters={"status_code": 404},
        output_path=tmp_path / "status_404.csv",
    )
    assert res_404.row_count == 1

    # 4. Filter search="about": 1 page
    res_search = export_dataset(
        db=db,
        audit_run_id=audit_id,
        dataset_type="pages",
        filters={"search": "about"},
        output_path=tmp_path / "search_about.csv",
    )
    assert res_search.row_count == 1

    # 5. Combined filter: search="site.com" AND status_code=500 -> 1 page
    res_comb = export_dataset(
        db=db,
        audit_run_id=audit_id,
        dataset_type="pages",
        filters={"search": "site.com", "status_code": 500},
        output_path=tmp_path / "combined.csv",
    )
    assert res_comb.row_count == 1


def test_links_filtering_internal_nofollow_and_search(
    db: DatabaseManager, sample_audit: tuple[str, str], tmp_path: Path
) -> None:
    """Verifies link filtering by is_internal, is_nofollow, and anchor text search."""
    _, audit_id = sample_audit

    page_repo = PageRepository(db)
    p1 = _add_page(page_repo, audit_id, "https://site.com/p1")

    link_repo = LinkRepository(db)
    _add_link(link_repo, audit_id, p1.id, "https://site.com/about", raw_href="/about", anchor_text="About", is_internal=True, is_nofollow=False)
    _add_link(link_repo, audit_id, p1.id, "https://twitter.com/profile", raw_href="https://twitter.com/profile", anchor_text="Twitter", is_internal=False, is_nofollow=True)
    _add_link(link_repo, audit_id, p1.id, "https://site.com/privacy", raw_href="/privacy", anchor_text="Privacy Policy", is_internal=True, is_nofollow=True)

    # 1. Unfiltered: 3 links
    res_all = export_dataset(db=db, audit_run_id=audit_id, dataset_type="links", output_path=tmp_path / "links_all.csv")
    assert res_all.row_count == 3

    # 2. Filter is_internal=True: 2 links
    res_int = export_dataset(db=db, audit_run_id=audit_id, dataset_type="links", filters={"is_internal": True}, output_path=tmp_path / "links_int.csv")
    assert res_int.row_count == 2

    # 3. Filter is_internal=False: 1 link
    res_ext = export_dataset(db=db, audit_run_id=audit_id, dataset_type="links", filters={"is_internal": False}, output_path=tmp_path / "links_ext.csv")
    assert res_ext.row_count == 1

    # 4. Filter is_nofollow=True: 2 links
    res_nf = export_dataset(db=db, audit_run_id=audit_id, dataset_type="links", filters={"is_nofollow": True}, output_path=tmp_path / "links_nf.csv")
    assert res_nf.row_count == 2

    # 5. Search anchor text "Twitter": 1 link
    res_s = export_dataset(db=db, audit_run_id=audit_id, dataset_type="links", filters={"search": "Twitter"}, output_path=tmp_path / "links_twitter.csv")
    assert res_s.row_count == 1


def test_issues_filtering_category_and_severity(
    db: DatabaseManager, sample_audit: tuple[str, str], tmp_path: Path
) -> None:
    """Verifies issue filtering by category and severity."""
    _, audit_id = sample_audit

    issue_repo = IssueRepository(db)
    issue_repo.create_issue(audit_run_id=audit_id, code="h1_missing", category="content", severity="warning", message="H1 missing")
    issue_repo.create_issue(audit_run_id=audit_id, code="title_missing", category="indexability", severity="critical", message="Title missing")
    issue_repo.create_issue(audit_run_id=audit_id, code="img_no_alt", category="images", severity="info", message="Alt missing")
    issue_repo.create_issue(audit_run_id=audit_id, code="broken_link", category="links", severity="critical", message="Broken link")

    # 1. Unfiltered: 4 issues
    res_all = export_dataset(db=db, audit_run_id=audit_id, dataset_type="issues", output_path=tmp_path / "issues_all.csv")
    assert res_all.row_count == 4

    # 2. Filter severity="critical": 2 issues
    res_crit = export_dataset(db=db, audit_run_id=audit_id, dataset_type="issues", filters={"severity": "critical"}, output_path=tmp_path / "issues_crit.csv")
    assert res_crit.row_count == 2

    # 3. Filter category="content": 1 issue
    res_cont = export_dataset(db=db, audit_run_id=audit_id, dataset_type="issues", filters={"category": "content"}, output_path=tmp_path / "issues_cont.csv")
    assert res_cont.row_count == 1


# =============================================================================
# 4. Large Dataset Streaming Test
# =============================================================================


def test_large_dataset_streaming(db: DatabaseManager, sample_audit: tuple[str, str], tmp_path: Path) -> None:
    """Verifies that large datasets (5,000 pages) stream directly without memory exhaustion."""
    _, audit_id = sample_audit

    # Bulk insert 5,000 pages using raw SQL for speed
    with db.get_connection() as conn:
        conn.executemany(
            """
            INSERT INTO pages (
                audit_run_id, url, final_url, status_code, depth, content_type,
                response_time_ms, content_length, success, is_html, is_redirect,
                redirect_count, crawled_at
            ) VALUES (?, ?, ?, 200, 1, 'text/html', 45.0, 1024, 1, 1, 0, 0, '2026-11-23T18:00:00Z');
            """,
            [(audit_id, f"https://export-test.com/page-{i}", f"https://export-test.com/page-{i}") for i in range(5000)],
        )

    out_file = tmp_path / "large_export.csv"
    res = export_dataset(
        db=db,
        audit_run_id=audit_id,
        dataset_type=DatasetType.PAGES,
        output_path=out_file,
    )

    assert res.row_count == 5000
    assert out_file.stat().st_size > 200_000  # Over 200 KB
    assert out_file.exists()


# =============================================================================
# 5. DesktopBridge IPC Integration Tests
# =============================================================================


def test_desktop_bridge_export_data_protocol(
    db: DatabaseManager, sample_audit: tuple[str, str], tmp_path: Path
) -> None:
    """Verifies DesktopBridge action dispatching, parameter validation, and ack events for export_data."""
    _, audit_id = sample_audit

    page_repo = PageRepository(db)
    _add_page(page_repo, audit_id, "https://export-test.com/bridge-page")

    out_stream = io.StringIO()
    bridge = DesktopBridge(stdout=out_stream, stderr=io.StringIO())
    bridge.db = db

    # 1. Success case: export pages to CSV
    target_csv = str(tmp_path / "bridge_out.csv")
    cmd = {
        "request_id": "req-exp-test-1",
        "action": "export_data",
        "audit_run_id": audit_id,
        "dataset_type": "pages",
        "file_format": "csv",
        "output_path": target_csv,
    }
    bridge.handle_command_line(json.dumps(cmd))

    output = out_stream.getvalue().strip()
    assert output, "Expected bridge to emit output"
    reply = json.loads(output)

    assert reply["type"] == "ack"
    assert reply["action"] == "export_data"
    assert reply["status"] == "ok"
    assert reply["request_id"] == "req-exp-test-1"
    assert reply["data"]["row_count"] == 1
    assert reply["data"]["file_path"] == target_csv
    assert Path(target_csv).exists()

    # 2. Validation error: missing audit_run_id
    out_stream.truncate(0)
    out_stream.seek(0)
    bad_cmd = {
        "request_id": "req-exp-test-2",
        "action": "export_data",
        "audit_run_id": "",
        "dataset_type": "pages",
    }
    bridge.handle_command_line(json.dumps(bad_cmd))
    err_reply = json.loads(out_stream.getvalue().strip())
    assert err_reply["type"] == "error"
    assert err_reply["error_code"] == "MISSING_FIELD"

    # 3. Validation error: unsupported dataset_type
    out_stream.truncate(0)
    out_stream.seek(0)
    bad_type_cmd = {
        "request_id": "req-exp-test-3",
        "action": "export_data",
        "audit_run_id": audit_id,
        "dataset_type": "invalid_dataset",
    }
    bridge.handle_command_line(json.dumps(bad_type_cmd))
    err_reply3 = json.loads(out_stream.getvalue().strip())
    assert err_reply3["type"] == "error"
    assert err_reply3["error_code"] == "INVALID_PARAMETER"

    # 4. Nonexistent audit run
    out_stream.truncate(0)
    out_stream.seek(0)
    bad_audit_cmd = {
        "request_id": "req-exp-test-4",
        "action": "export_data",
        "audit_run_id": "nonexistent-audit-id-999",
        "dataset_type": "pages",
    }
    bridge.handle_command_line(json.dumps(bad_audit_cmd))
    err_reply4 = json.loads(out_stream.getvalue().strip())
    assert err_reply4["type"] == "error"
    assert err_reply4["error_code"] == "AUDIT_NOT_FOUND"


def test_json_export_format(
    db: DatabaseManager, sample_audit: tuple[str, str], tmp_path: Path
) -> None:
    """Verifies exporting pages dataset to JSON format."""
    _, audit_id = sample_audit
    page_repo = PageRepository(db)
    meta_repo = PageSeoMetadataRepository(db)

    p = _add_page(page_repo, audit_id, "https://export-test.com/json-page")
    assert p.id is not None
    meta_repo.insert_metadata(
        PageSeoMetadata(
            page_id=p.id,
            audit_run_id=audit_id,
            title="JSON Test Title — مرحبا",
            titles=["JSON Test Title — مرحبا"],
        )
    )

    out_file = tmp_path / "export.json"
    result = export_dataset(
        db=db,
        audit_run_id=audit_id,
        dataset_type=DatasetType.PAGES,
        file_format=ExportFormat.JSON,
        output_path=out_file,
    )

    assert result.row_count == 1
    assert result.file_format == ExportFormat.JSON
    assert out_file.exists()

    with open(out_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    assert isinstance(data, list)
    assert len(data) == 1
    assert data[0]["URL"] == "https://export-test.com/json-page"
    assert data[0]["Title"] == "JSON Test Title — مرحبا"


def test_html_export_format(
    db: DatabaseManager, sample_audit: tuple[str, str], tmp_path: Path
) -> None:
    """Verifies exporting pages dataset to standalone HTML format."""
    _, audit_id = sample_audit
    page_repo = PageRepository(db)
    _add_page(page_repo, audit_id, "https://export-test.com/html-page")

    out_file = tmp_path / "export.html"
    result = export_dataset(
        db=db,
        audit_run_id=audit_id,
        dataset_type=DatasetType.PAGES,
        file_format=ExportFormat.HTML,
        output_path=out_file,
    )

    assert result.row_count == 1
    assert result.file_format == ExportFormat.HTML
    assert out_file.exists()

    content = out_file.read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in content
    assert "<table" in content
    assert "https://export-test.com/html-page" in content
    assert "filterTable()" in content


def test_xlsx_export_format(
    db: DatabaseManager, sample_audit: tuple[str, str], tmp_path: Path
) -> None:
    """Verifies exporting pages dataset to valid OpenXML XLSX spreadsheet."""
    import zipfile
    import xml.etree.ElementTree as ET

    _, audit_id = sample_audit
    page_repo = PageRepository(db)
    meta_repo = PageSeoMetadataRepository(db)

    p = _add_page(page_repo, audit_id, "https://export-test.com/xlsx-page")
    assert p.id is not None
    meta_repo.insert_metadata(
        PageSeoMetadata(
            page_id=p.id,
            audit_run_id=audit_id,
            title="Excel Export Test",
            titles=["Excel Export Test"],
            word_count=450,
        )
    )

    out_file = tmp_path / "export.xlsx"
    result = export_dataset(
        db=db,
        audit_run_id=audit_id,
        dataset_type=DatasetType.PAGES,
        file_format=ExportFormat.XLSX,
        output_path=out_file,
    )

    assert result.row_count == 1
    assert result.file_format == ExportFormat.XLSX
    assert out_file.exists()

    # Validate OpenXML ZIP structure
    with zipfile.ZipFile(out_file, "r") as zf:
        namelist = zf.namelist()
        assert "[Content_Types].xml" in namelist
        assert "_rels/.rels" in namelist
        assert "xl/workbook.xml" in namelist
        assert "xl/worksheets/sheet1.xml" in namelist

        sheet_xml = zf.read("xl/worksheets/sheet1.xml")
        root = ET.fromstring(sheet_xml)
        assert root.tag.endswith("worksheet")

