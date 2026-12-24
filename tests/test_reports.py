"""Tests for Phase 6: Professional SEO PDF Reporting System.

Verifies:
- Client Report generation (executive overview, KPI grid, severity distribution,
  categorized findings, strategic recommendations).
- Developer Report generation (crawl matrix, issue inventory, detailed technical findings,
  measured vs expected evidence, actionable repair guidance, technical appendices A-C).
- Handling of empty audits (0 pages, 0 issues) and clean audits (pages with 0 issues).
- Multiple severity levels and categories aggregation.
- Safe handling of missing optional metadata (None stats, project, completed_at).
- Long URLs and text wrapping without clipping.
- Absence of developer syntax/code in client reports.
- Presence of actionable technical guidance and measured/expected values in developer reports.
- Audit run data isolation between multiple runs.
- Non-existent audit ID error handling.
- Output file collision avoidance and custom output path handling.
- Immutability of database records during report generation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from reportlab.platypus import KeepTogether, Paragraph, Table

from engine.analyzer.engine import AnalysisEngine
from engine.crawler.crawler import CrawlConfig
from engine.reports.client_report import ClientReportGenerator
from engine.reports.data_loader import ReportDataLoader, compute_health_score
from engine.reports.developer_report import DeveloperReportGenerator
from engine.reports.models import ReportType
from engine.reports.service import (
    ReportService,
    generate_client_report,
    generate_developer_report,
)
from engine.storage.database import DatabaseManager
from engine.storage.models import (
    AuditRun,
    AuditStatus,
    CrawlStats,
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
def sample_project(db: DatabaseManager) -> str:
    """Fixture creating a test project."""
    repo = ProjectRepository(db)
    proj = repo.create_project(name="Acme Corp Website", domain="acme.com")
    return proj.id


def _create_audit_run(
    db: DatabaseManager,
    project_id: str,
    seed_url: str = "https://acme.com/",
    status: AuditStatus = AuditStatus.COMPLETED,
    stats: CrawlStats | None = None,
) -> AuditRun:
    repo = AuditRunRepository(db)
    run = repo.create_audit_run(
        project_id=project_id,
        seed_url=seed_url,
        config=CrawlConfig(seed_url=seed_url),
    )
    if stats is None:
        stats = CrawlStats(
            pages_crawled=3,
            pages_failed=0,
            duration_seconds=4.5,
            urls_discovered=10,
        )
    repo.update_completion(
        run.id,
        status=status,
        stats=stats,
        discovered_urls=[f"https://acme.com/u{i}" for i in range(stats.urls_discovered)],
    )
    fetched = repo.get_audit_run_by_id(run.id)
    assert fetched is not None
    return fetched


def _make_page_record(
    audit_run_id: str,
    url: str,
    *,
    status_code: int | None = 200,
    final_url: str | None = None,
    response_time_ms: float = 100.0,
    content_type: str = "text/html",
    content_length: int = 10000,
    is_html: bool = True,
    depth: int = 0,
    success: bool = True,
    is_redirect: bool = False,
    redirect_count: int = 0,
    redirect_history: list[dict[str, Any]] | None = None,
    error: str | None = None,
    error_type: str | None = None,
) -> PageRecord:
    return PageRecord(
        audit_run_id=audit_run_id,
        url=url,
        final_url=final_url or url,
        status_code=status_code,
        depth=depth,
        content_type=content_type,
        response_time_ms=response_time_ms,
        content_length=content_length,
        success=success,
        is_html=is_html,
        is_redirect=is_redirect,
        redirect_count=redirect_count,
        redirect_history=redirect_history or [],
        error=error,
        error_type=error_type,
    )


def _seed_audit_with_findings(
    db: DatabaseManager,
    project_id: str,
) -> tuple[AuditRun, list[PageRecord], list[IssueRecord]]:
    """Seed an audit run with multiple pages, metadata, links, and known issues."""
    run = _create_audit_run(db, project_id)
    page_repo = PageRepository(db)
    meta_repo = PageSeoMetadataRepository(db)
    link_repo = LinkRepository(db)

    # 1. Page 1: Homepage (status 200, missing meta description, multiple H1)
    p1 = page_repo.insert_page(
        _make_page_record(
            audit_run_id=run.id,
            url="https://acme.com/",
            status_code=200,
            response_time_ms=120.0,
            content_type="text/html",
            content_length=15000,
            is_html=True,
            depth=0,
            success=True,
        )
    )
    meta_repo.insert_metadata(
        PageSeoMetadata(
            page_id=p1.id,
            audit_run_id=run.id,
            title="Acme Corp - World Leader in Solutions",
            titles=["Acme Corp - World Leader in Solutions"],
            meta_description=None,
            meta_descriptions=[],
            h1_count=2,
            headings=[
                {"tag": "h1", "text": "Acme Corp"},
                {"tag": "h1", "text": "Welcome to Acme"},
            ],
            canonical_url="https://acme.com/",
            canonical_urls=["https://acme.com/"],
            lang="en",
            images_missing_alt_count=2,
            images_empty_alt_count=0,
        )
    )

    # 2. Page 2: About page (status 200, missing title tag, broken link)
    p2 = page_repo.insert_page(
        _make_page_record(
            audit_run_id=run.id,
            url="https://acme.com/about",
            status_code=200,
            response_time_ms=95.0,
            content_type="text/html",
            content_length=8000,
            is_html=True,
            depth=1,
            success=True,
        )
    )
    meta_repo.insert_metadata(
        PageSeoMetadata(
            page_id=p2.id,
            audit_run_id=run.id,
            title=None,
            titles=[],
            meta_description="Learn more about Acme Corp and our mission.",
            meta_descriptions=["Learn more about Acme Corp and our mission."],
            h1_count=1,
            headings=[{"tag": "h1", "text": "About Us"}],
            canonical_url="https://acme.com/about",
            canonical_urls=["https://acme.com/about"],
            lang="en",
            images_missing_alt_count=0,
            images_empty_alt_count=0,
        )
    )

    # 3. Page 3: Broken contact page (status 404, not success)
    p3 = page_repo.insert_page(
        _make_page_record(
            audit_run_id=run.id,
            url="https://acme.com/contact-old",
            status_code=404,
            response_time_ms=45.0,
            content_type="text/html",
            content_length=1200,
            is_html=True,
            depth=1,
            success=False,
            error="HTTP 404 Not Found",
        )
    )

    # Links: Page 1 links to Page 2 and Page 3 (internal broken link)
    link_repo.insert_links_bulk(
        [
            LinkRecord(
                audit_run_id=run.id,
                source_page_id=p1.id,
                target_page_id=p2.id,
                url="https://acme.com/about",
                raw_href="/about",
                anchor_text="About Company",
                is_internal=True,
            ),
            LinkRecord(
                audit_run_id=run.id,
                source_page_id=p1.id,
                target_page_id=p3.id,
                url="https://acme.com/contact-old",
                raw_href="/contact-old",
                anchor_text="Contact Support",
                is_internal=True,
            ),
        ]
    )

    # Analyze crawl to generate issues
    engine = AnalysisEngine(db)
    issues = engine.run_analysis(run.id)
    assert len(issues) > 0

    pages = page_repo.list_pages(run.id, limit=100)
    return run, pages, issues


# =============================================================================
# Core Report Generation Tests
# =============================================================================


def test_generate_client_report_success(
    db: DatabaseManager, sample_project: str, tmp_path: Path
) -> None:
    """Verifies successful generation of a professional executive Client PDF report."""
    run, pages, issues = _seed_audit_with_findings(db, sample_project)

    out_file = tmp_path / "client_report.pdf"
    result = generate_client_report(
        db=db,
        audit_run_id=run.id,
        output_path=out_file,
    )

    assert result.report_type == "client"
    assert result.audit_run_id == run.id
    assert result.domain == "acme.com"
    assert result.project_name == "Acme Corp Website"
    assert result.total_pages == len(pages)
    assert result.total_issues == len(issues)
    assert result.critical_issues > 0
    assert result.page_count >= 1
    assert result.file_size_bytes > 0
    assert Path(result.pdf_path).exists()

    # Validate PDF binary format
    pdf_bytes = out_file.read_bytes()
    assert pdf_bytes.startswith(b"%PDF-")
    assert b"%%EOF" in pdf_bytes


def test_generate_developer_report_success(
    db: DatabaseManager, sample_project: str, tmp_path: Path
) -> None:
    """Verifies successful generation of a technical Developer PDF report with appendices."""
    run, pages, issues = _seed_audit_with_findings(db, sample_project)

    out_file = tmp_path / "dev_report.pdf"
    result = generate_developer_report(
        db=db,
        audit_run_id=run.id,
        output_path=out_file,
    )

    assert result.report_type == "developer"
    assert result.audit_run_id == run.id
    assert result.domain == "acme.com"
    assert result.total_pages == len(pages)
    assert result.total_issues == len(issues)
    assert result.page_count >= 1
    assert result.file_size_bytes > 0
    assert Path(result.pdf_path).exists()

    pdf_bytes = out_file.read_bytes()
    assert pdf_bytes.startswith(b"%PDF-")
    assert b"%%EOF" in pdf_bytes


def test_empty_audit_report_generation(
    db: DatabaseManager, sample_project: str, tmp_path: Path
) -> None:
    """Verifies report generation handles an empty audit (0 pages, 0 issues) gracefully."""
    run = _create_audit_run(
        db,
        sample_project,
        seed_url="https://empty.com/",
        stats=CrawlStats(pages_crawled=0, pages_failed=0, duration_seconds=0.1),
    )

    data = ReportDataLoader.load(db, run.id)
    assert data.total_pages_crawled == 0
    assert data.health_score is None

    # Client report on empty audit
    c_out = tmp_path / "empty_client.pdf"
    c_res = generate_client_report(db, run.id, output_path=c_out)
    assert c_res.total_pages == 0
    assert c_res.total_issues == 0
    assert c_out.exists()
    assert c_out.stat().st_size > 0

    # Verify Client Report text displays "N/A — No pages crawled"
    gen = ClientReportGenerator(data)
    flowables = gen.build_flowables()
    text = _extract_all_text(flowables)
    assert "N/A — No pages crawled" in text

    # Developer report on empty audit
    d_out = tmp_path / "empty_dev.pdf"
    d_res = generate_developer_report(db, run.id, output_path=d_out)
    assert d_res.total_pages == 0
    assert d_res.total_issues == 0
    assert d_out.exists()
    assert d_out.stat().st_size > 0


def test_zero_issues_report_generation(
    db: DatabaseManager, sample_project: str, tmp_path: Path
) -> None:
    """Verifies clean website with pages crawled but 0 issues renders 100% health correctly."""
    run = _create_audit_run(db, sample_project, seed_url="https://clean.com/")
    page_repo = PageRepository(db)
    meta_repo = PageSeoMetadataRepository(db)

    # 1 perfect page
    p = page_repo.insert_page(
        _make_page_record(
            audit_run_id=run.id,
            url="https://clean.com/",
            status_code=200,
            response_time_ms=80.0,
            content_type="text/html",
            content_length=12000,
            is_html=True,
            depth=0,
            success=True,
        )
    )
    meta_repo.insert_metadata(
        PageSeoMetadata(
            page_id=p.id,
            audit_run_id=run.id,
            title="Clean Website - Professional Clean Services",
            titles=["Clean Website - Professional Clean Services"],
            meta_description="A descriptive and persuasive meta description tag for testing.",
            meta_descriptions=["A descriptive and persuasive meta description tag for testing."],
            h1_count=1,
            headings=[{"tag": "h1", "text": "Clean Website Services"}],
            canonical_url="https://clean.com/",
            canonical_urls=["https://clean.com/"],
            lang="en",
            images_missing_alt_count=0,
            images_empty_alt_count=0,
        )
    )

    data = ReportDataLoader.load(db, run.id)
    assert data.total_pages_crawled == 1
    assert data.total_issues_count == 0
    assert data.health_score == 100

    out_file = tmp_path / "clean_client.pdf"
    res = generate_client_report(db, run.id, output_path=out_file)
    assert res.total_issues == 0
    assert out_file.exists()


def test_multiple_severity_levels_and_categories(
    db: DatabaseManager, sample_project: str
) -> None:
    """Verifies that ReportDataLoader accurately indexes issues by severity and category."""
    run = _create_audit_run(db, sample_project)
    issue_repo = IssueRepository(db)

    # Insert explicit issues of each severity and category
    issue_repo.create_issues_bulk(
        [
            IssueRecord(
                audit_run_id=run.id,
                page_id=None,
                code="title_missing",
                category="indexability",
                severity="critical",
                message="Critical title missing",
                details={},
            ),
            IssueRecord(
                audit_run_id=run.id,
                page_id=None,
                code="h1_multiple",
                category="content",
                severity="warning",
                message="Warning multiple H1",
                details={},
            ),
            IssueRecord(
                audit_run_id=run.id,
                page_id=None,
                code="title_too_short",
                category="content",
                severity="info",
                message="Info title too short",
                details={},
            ),
        ]
    )

    data = ReportDataLoader.load(db, run.id)
    assert data.total_issues_count == 3
    assert data.critical_issues_count == 1
    assert data.warning_issues_count == 1
    assert data.info_issues_count == 1
    assert len(data.issues_by_category["indexability"]) == 1
    assert len(data.issues_by_category["content"]) == 2
    assert len(data.issues_by_category["images"]) == 0


def test_long_urls_and_text_wrapping(
    db: DatabaseManager, sample_project: str, tmp_path: Path
) -> None:
    """Verifies that extremely long URLs (>250 chars) wrap gracefully without throwing errors."""
    run = _create_audit_run(db, sample_project)
    page_repo = PageRepository(db)
    meta_repo = PageSeoMetadataRepository(db)
    issue_repo = IssueRepository(db)

    long_url = (
        "https://acme.com/products/catalog/categories/enterprise-grade-solutions/"
        "subcategory/deeply-nested-item-identifier-with-extraordinary-length-for-testing?"
        "ref=organic_campaign_tracking_parameter_value_2026&source=search_engine_bot"
        "&session_token=abcdef1234567890abcdef1234567890"
    )

    p = page_repo.insert_page(
        _make_page_record(
            audit_run_id=run.id,
            url=long_url,
            status_code=200,
            response_time_ms=110.0,
            content_type="text/html",
            content_length=10000,
            is_html=True,
            depth=3,
            success=True,
        )
    )
    meta_repo.insert_metadata(
        PageSeoMetadata(
            page_id=p.id,
            audit_run_id=run.id,
            title="Long URL Page Title For Testing Purposes",
            titles=["Long URL Page Title For Testing Purposes"],
            meta_description="A valid meta description for the long URL page.",
            meta_descriptions=["A valid meta description for the long URL page."],
            h1_count=1,
            headings=[{"tag": "h1", "text": "Long URL Page"}],
            canonical_url=long_url,
            canonical_urls=[long_url],
            lang="en",
        )
    )
    issue_repo.create_issue(
        audit_run_id=run.id,
        page_id=p.id,
        code="title_duplicate",
        category="content",
        severity="warning",
        message="Duplicate title on long URL",
        details={"url": long_url, "length": 42},
    )

    out_file = tmp_path / "long_url_report.pdf"
    res = generate_developer_report(db, run.id, output_path=out_file)
    assert out_file.exists()
    assert res.file_size_bytes > 0


def test_missing_optional_metadata(
    db: DatabaseManager, tmp_path: Path
) -> None:
    """Verifies report generation when stats are None, and completed_at is None."""
    proj_repo = ProjectRepository(db)
    proj = proj_repo.create_project(name="Standalone", domain="standalone.com")

    run_repo = AuditRunRepository(db)
    run = run_repo.create_audit_run(
        project_id=proj.id,
        seed_url="https://standalone.com/",
        config=CrawlConfig(seed_url="https://standalone.com/"),
    )
    # Status remains PENDING, completed_at=None
    data = ReportDataLoader.load(db, run.id)
    assert data.audit_run.completed_at is None
    assert data.domain == "standalone.com"

    # Also test data when stats is explicitly None and project is explicitly None
    object.__setattr__(data.audit_run, "stats", None)
    object.__setattr__(data, "project", None)

    out_c = tmp_path / "standalone_client.pdf"
    res_c = generate_client_report(db, run.id, output_path=out_c)
    assert res_c.project_name == "Standalone"
    assert out_c.exists()

    # Generator with no project and no stats
    gen_c = ClientReportGenerator(data)
    flowables_c = gen_c.build_flowables()
    assert len(flowables_c) > 0

    gen_d = DeveloperReportGenerator(data)
    flowables_d = gen_d.build_flowables()
    assert len(flowables_d) > 0

    out_d = tmp_path / "standalone_dev.pdf"
    res_d = generate_developer_report(db, run.id, output_path=out_d)
    assert res_d.total_pages == 0
    assert out_d.exists()


def _extract_all_text(objs: list[object]) -> str:
    texts: list[str] = []
    for obj in objs:
        if isinstance(obj, Paragraph):
            texts.append(obj.text)
        elif isinstance(obj, KeepTogether):
            texts.append(_extract_all_text(obj._content))
        elif isinstance(obj, Table):
            for row in obj._cellvalues:
                for cell in row:
                    if isinstance(cell, list):
                        texts.append(_extract_all_text(cell))
                    elif isinstance(cell, Paragraph):
                        texts.append(cell.text)
                    elif isinstance(cell, str):
                        texts.append(cell)
    return " ".join(texts)


def test_client_report_does_not_contain_developer_repair_syntax(
    db: DatabaseManager, sample_project: str
) -> None:
    """Verifies Client Report flowables do NOT leak code snippets, SQL, or repair instructions."""
    run, _, _ = _seed_audit_with_findings(db, sample_project)
    data = ReportDataLoader.load(db, run.id)
    generator = ClientReportGenerator(data)
    flowables = generator.build_flowables()

    all_client_text = _extract_all_text(flowables)

    # Disallowed developer / technical repair syntax in client report
    disallowed_terms = [
        "<title>",
        "<link rel=",
        "<meta name=",
        ".htaccess",
        "nginx.conf",
        "mod_rewrite",
        "SELECT *",
        "UPDATE ",
        "INSERT INTO",
    ]
    for term in disallowed_terms:
        assert term not in all_client_text, (
            f"Developer repair syntax '{term}' should NOT appear in Client Report"
        )


def test_developer_report_contains_actionable_repair_guidance(
    db: DatabaseManager, sample_project: str
) -> None:
    """Verifies Developer Report contains technical repair guidance and diagnostic terms."""
    run, _, _ = _seed_audit_with_findings(db, sample_project)
    data = ReportDataLoader.load(db, run.id)
    generator = DeveloperReportGenerator(data)
    flowables = generator.build_flowables()

    all_dev_text = _extract_all_text(flowables)

    assert "Technical Impact:" in all_dev_text
    assert "Repair Guidance:" in all_dev_text
    assert "Appendix A" in all_dev_text
    assert "Appendix B" in all_dev_text
    assert "Appendix C" in all_dev_text


def test_audit_isolation(
    db: DatabaseManager, sample_project: str
) -> None:
    """Verifies that data from Run 1 does not leak into report for Run 2."""
    run1, pages1, issues1 = _seed_audit_with_findings(db, sample_project)

    # Create Run 2 with 1 clean page and 0 issues
    run2 = _create_audit_run(db, sample_project, seed_url="https://acme.com/sub")
    page_repo = PageRepository(db)
    p2 = page_repo.insert_page(
        _make_page_record(
            audit_run_id=run2.id,
            url="https://acme.com/sub/clean",
            status_code=200,
            response_time_ms=50.0,
            content_type="text/html",
            content_length=5000,
            is_html=True,
            depth=0,
            success=True,
        )
    )

    data1 = ReportDataLoader.load(db, run1.id)
    data2 = ReportDataLoader.load(db, run2.id)

    assert data1.total_pages_crawled == len(pages1)
    assert data1.total_issues_count == len(issues1)

    assert data2.total_pages_crawled == 1
    assert data2.total_issues_count == 0
    assert data2.pages[0].id == p2.id


def test_invalid_audit_id_raises_value_error(db: DatabaseManager) -> None:
    """Verifies that an unknown audit ID raises ValueError."""
    with pytest.raises(ValueError, match="not found"):
        generate_client_report(db, "non_existent_run_id_12345")


def test_output_collision_avoidance(
    db: DatabaseManager, sample_project: str, tmp_path: Path
) -> None:
    """Verifies that saving report with duplicate default name appends increment counter."""
    run = _create_audit_run(db, sample_project)
    service = ReportService(default_dir=tmp_path)

    # First report
    res1 = service.generate_report(db, run.id, ReportType.CLIENT)
    p1 = Path(res1.pdf_path)
    assert p1.exists()

    # Second report for same audit run into same dir
    res2 = service.generate_report(db, run.id, ReportType.CLIENT)
    p2 = Path(res2.pdf_path)
    assert p2.exists()

    assert p1 != p2
    assert p2.stem.endswith("_1")


def test_service_custom_output_path(
    db: DatabaseManager, sample_project: str, tmp_path: Path
) -> None:
    """Verifies that custom explicit output path is honored."""
    run = _create_audit_run(db, sample_project)
    custom_target = tmp_path / "custom_folder" / "my_custom_report.pdf"

    res = generate_client_report(db, run.id, output_path=custom_target)
    assert Path(res.pdf_path) == custom_target.resolve()
    assert custom_target.exists()


def test_report_generation_does_not_mutate_stored_data(
    db: DatabaseManager, sample_project: str, tmp_path: Path
) -> None:
    """Verifies that generating reports has zero side effects on stored audit data."""
    run, pages, issues = _seed_audit_with_findings(db, sample_project)
    page_repo = PageRepository(db)
    issue_repo = IssueRepository(db)

    count_pages_before = page_repo.count_pages(run.id)
    count_issues_before = issue_repo.count_issues(run.id)

    # Generate both reports
    generate_client_report(db, run.id, output_path=tmp_path / "r1.pdf")
    generate_developer_report(db, run.id, output_path=tmp_path / "r2.pdf")

    assert page_repo.count_pages(run.id) == count_pages_before
    assert issue_repo.count_issues(run.id) == count_issues_before


def test_invalid_report_type_raises_value_error(
    db: DatabaseManager, sample_project: str
) -> None:
    """Verifies that invalid report type string raises ValueError."""
    run = _create_audit_run(db, sample_project)
    service = ReportService()
    with pytest.raises(ValueError):
        service.generate_report(db, run.id, "unknown_report_type")


# =============================================================================
# Focused Verification Tests: Health Score & Audit Run Isolation
# =============================================================================


def test_health_score_exact_formula_and_info_invariance(
    db: DatabaseManager, sample_project: str
) -> None:
    """Verifies authoritative template-adjusted Health Score formula and info invariance.

    Authoritative formula (compute_template_adjusted_score):
        critical group deduction = 24.0 * (unique_affected_pages / total_pages)
        warning group deduction  =  8.0 * (unique_affected_pages / total_pages)
        info / notice / ai_search = 0.0
    Legacy formula (compute_health_score) is also verified directly for backwards compatibility.
    """
    run = _create_audit_run(db, sample_project)
    page_repo = PageRepository(db)
    issue_repo = IssueRepository(db)

    # Insert 10 pages
    for i in range(10):
        page_repo.insert_page(
            _make_page_record(
                audit_run_id=run.id,
                url=f"https://acme.com/page{i}",
            )
        )

    # 2 critical issues (5.0 each = 10.0) + 4 warnings (1.5 each = 6.0)
    # Total penalty = 16.0. Deduction = (16.0 / 10) * 10.0 = 16.0.
    # Expected health_score = 100 - 16 = 84.
    issues_batch = [
        IssueRecord(
            audit_run_id=run.id,
            page_id=None,
            code="crit_1",
            category="indexability",
            severity="critical",
            message="Crit 1",
            details={},
        ),
        IssueRecord(
            audit_run_id=run.id,
            page_id=None,
            code="crit_2",
            category="indexability",
            severity="critical",
            message="Crit 2",
            details={},
        ),
    ]
    for w in range(4):
        issues_batch.append(
            IssueRecord(
                audit_run_id=run.id,
                page_id=None,
                code=f"warn_{w}",
                category="content",
                severity="warning",
                message=f"Warn {w}",
                details={},
            )
        )
    issue_repo.create_issues_bulk(issues_batch)

    data = ReportDataLoader.load(db, run.id)
    assert data.total_pages_crawled == 10
    assert data.critical_issues_count == 2
    assert data.warning_issues_count == 4
    assert data.info_issues_count == 0
    # 2 critical groups (1/10 each -> 4.8) + 4 warning groups (1/10 each -> 3.2) = 8.0 -> 92
    assert data.health_score == 92
    assert compute_health_score(2, 4, 10) == 84

    # Now add 15 informational notices (severity="info")
    info_batch = [
        IssueRecord(
            audit_run_id=run.id,
            page_id=None,
            code=f"info_{idx}",
            category="content",
            severity="info",
            message=f"Info {idx}",
            details={},
        )
        for idx in range(15)
    ]
    issue_repo.create_issues_bulk(info_batch)

    data_after_info = ReportDataLoader.load(db, run.id)
    assert data_after_info.info_issues_count == 15
    # Crucial assertion: Info notices have 0 weight and do not penalize the score
    assert data_after_info.health_score == 92
    assert data_after_info.health_score == data.health_score


def test_health_score_clamping_and_empty_audits(
    db: DatabaseManager, sample_project: str
) -> None:
    """Verifies score clamping at lower bound (0) and safe handling of 0-page audits."""
    # 1. Lower bound clamping: Massive penalties cannot drive score below 0
    run_heavy = _create_audit_run(db, sample_project, seed_url="https://heavy.com/")
    page_repo = PageRepository(db)
    issue_repo = IssueRepository(db)

    p = page_repo.insert_page(
        _make_page_record(audit_run_id=run_heavy.id, url="https://heavy.com/")
    )
    # 25 critical issues on 1 page: penalty = 125, deduction = 1250, 100 - 1250 = -1150 -> 0
    heavy_issues = [
        IssueRecord(
            audit_run_id=run_heavy.id,
            page_id=p.id,
            code=f"crit_{k}",
            category="http",
            severity="critical",
            message=f"Heavy crit {k}",
            details={},
        )
        for k in range(25)
    ]
    issue_repo.create_issues_bulk(heavy_issues)

    data_heavy = ReportDataLoader.load(db, run_heavy.id)
    assert data_heavy.health_score == 0

    # 2. Empty audit (0 pages) produces unavailable (None) Health Score without ZeroDivisionError
    run_empty = _create_audit_run(
        db, sample_project, seed_url="https://empty2.com/",
        stats=CrawlStats(pages_crawled=0, pages_failed=0, duration_seconds=0.0)
    )
    data_empty = ReportDataLoader.load(db, run_empty.id)
    assert data_empty.total_pages_crawled == 0
    assert data_empty.health_score is None


def test_site_wide_vs_page_level_findings_and_page_counting(
    db: DatabaseManager, sample_project: str
) -> None:
    """Verifies that site-wide and page-level findings are handled without double counting."""
    run = _create_audit_run(db, sample_project)
    page_repo = PageRepository(db)
    issue_repo = IssueRepository(db)

    # Insert 5 pages
    p_records = [
        page_repo.insert_page(
            _make_page_record(audit_run_id=run.id, url=f"https://acme.com/p{i}")
        )
        for i in range(5)
    ]

    # Page 0 has TWO issues (1 critical, 1 warning)
    # Page 1 has ONE issue (1 warning)
    # Pages 2, 3, 4 have 0 issues
    # Plus ONE site-wide issue (page_id=None, critical)
    mixed_issues = [
        IssueRecord(
            audit_run_id=run.id,
            page_id=p_records[0].id,
            code="title_missing",
            category="indexability",
            severity="critical",
            message="Missing title",
            details={},
        ),
        IssueRecord(
            audit_run_id=run.id,
            page_id=p_records[0].id,
            code="h1_missing",
            category="content",
            severity="warning",
            message="Missing H1",
            details={},
        ),
        IssueRecord(
            audit_run_id=run.id,
            page_id=p_records[1].id,
            code="image_missing_alt",
            category="images",
            severity="warning",
            message="Missing alt",
            details={},
        ),
        IssueRecord(
            audit_run_id=run.id,
            page_id=None,  # Site-wide finding
            code="redirect_chain",
            category="links",
            severity="critical",
            message="Global redirect chain",
            details={},
        ),
    ]
    issue_repo.create_issues_bulk(mixed_issues)

    data = ReportDataLoader.load(db, run.id)
    assert data.total_pages_crawled == 5

    # Exactly 2 unique pages have issues (p0 and p1) - site-wide finding does NOT inflate page count
    assert data.pages_with_issues_count == 2

    # Issue totals: 2 critical (1 page-level + 1 site-wide), 2 warnings
    assert data.critical_issues_count == 2
    assert data.warning_issues_count == 2
    assert data.total_issues_count == 4

    # Authoritative template-adjusted formula:
    # 2 critical groups (1/5 each -> 4.8 * 2 = 9.6) + 2 warning groups (1/5 each -> 1.6 * 2 = 3.2)
    # deduction = 12.8 -> health_score = 87.2
    assert data.health_score == 87.2
    assert compute_health_score(2, 2, 5) == 74


def test_multiple_occurrences_of_same_rule_on_different_pages(
    db: DatabaseManager, sample_project: str
) -> None:
    """Verifies that the same issue code occurring across multiple pages is aggregated correctly."""
    run = _create_audit_run(db, sample_project)
    page_repo = PageRepository(db)
    issue_repo = IssueRepository(db)

    # 3 distinct pages, all suffering from title_missing (critical)
    p1 = page_repo.insert_page(_make_page_record(run.id, "https://acme.com/a"))
    p2 = page_repo.insert_page(_make_page_record(run.id, "https://acme.com/b"))
    p3 = page_repo.insert_page(_make_page_record(run.id, "https://acme.com/c"))

    issue_repo.create_issues_bulk(
        [
            IssueRecord(
                audit_run_id=run.id,
                page_id=p1.id,
                code="title_missing",
                category="indexability",
                severity="critical",
                message="Title missing",
                details={},
            ),
            IssueRecord(
                audit_run_id=run.id,
                page_id=p2.id,
                code="title_missing",
                category="indexability",
                severity="critical",
                message="Title missing",
                details={},
            ),
            IssueRecord(
                audit_run_id=run.id,
                page_id=p3.id,
                code="title_missing",
                category="indexability",
                severity="critical",
                message="Title missing",
                details={},
            ),
        ]
    )

    data = ReportDataLoader.load(db, run.id)
    assert data.total_pages_crawled == 3
    assert data.critical_issues_count == 3
    assert data.pages_with_issues_count == 3
    assert len(data.issues_by_code["title_missing"]) == 3

    # Authoritative template-adjusted formula: 1 critical group affecting 3/3 pages -> 24.0 deduction -> 76
    assert data.health_score == 76
    assert compute_health_score(3, 0, 3) == 50


def test_client_report_explains_health_score_not_google_ranking(
    db: DatabaseManager, sample_project: str
) -> None:
    """Verifies Client Report clearly explains Health Score meaning without Google claims."""
    run, _, _ = _seed_audit_with_findings(db, sample_project)
    data = ReportDataLoader.load(db, run.id)
    gen = ClientReportGenerator(data)
    flowables = gen.build_flowables()

    all_text = _extract_all_text(flowables)

    # Confirms presence of diagnostic benchmark disclaimer
    assert "Health Score is an internal diagnostic benchmark" in all_text
    assert "not an official Google ranking score" in all_text

    # Confirms it does not claim to be an official ranking metric
    cleansed = all_text.replace("not an official Google ranking score", "")
    assert "official Google ranking" not in cleansed


def test_data_loader_strict_audit_isolation_comprehensive(
    db: DatabaseManager, sample_project: str
) -> None:
    """Verifies complete database query isolation between multiple audit runs."""
    page_repo = PageRepository(db)
    meta_repo = PageSeoMetadataRepository(db)
    link_repo = LinkRepository(db)
    issue_repo = IssueRepository(db)

    # Run A
    run_a = _create_audit_run(db, sample_project, seed_url="https://site-a.com/")
    p_a = page_repo.insert_page(_make_page_record(run_a.id, "https://site-a.com/"))
    meta_repo.insert_metadata(
        PageSeoMetadata(
            page_id=p_a.id,
            audit_run_id=run_a.id,
            title="Site A Title",
            titles=["Site A Title"],
        )
    )
    link_repo.insert_link(
        LinkRecord(
            audit_run_id=run_a.id,
            source_page_id=p_a.id,
            url="https://site-a.com/sub",
            raw_href="/sub",
            is_internal=True,
        )
    )
    issue_repo.create_issue(
        audit_run_id=run_a.id,
        code="title_missing",
        category="indexability",
        severity="critical",
        message="Site A Issue",
    )

    # Run B
    run_b = _create_audit_run(db, sample_project, seed_url="https://site-b.com/")
    p_b1 = page_repo.insert_page(_make_page_record(run_b.id, "https://site-b.com/1"))
    p_b2 = page_repo.insert_page(_make_page_record(run_b.id, "https://site-b.com/2"))
    p_b3 = page_repo.insert_page(_make_page_record(run_b.id, "https://site-b.com/3"))
    meta_repo.insert_metadata(
        PageSeoMetadata(
            page_id=p_b1.id,
            audit_run_id=run_b.id,
            title="Site B Title",
            titles=["Site B Title"],
        )
    )
    link_repo.insert_link(
        LinkRecord(
            audit_run_id=run_b.id,
            source_page_id=p_b1.id,
            url="https://site-b.com/2",
            raw_href="/2",
            is_internal=True,
        )
    )
    link_repo.insert_link(
        LinkRecord(
            audit_run_id=run_b.id,
            source_page_id=p_b2.id,
            url="https://site-b.com/3",
            raw_href="/3",
            is_internal=True,
        )
    )
    issue_repo.create_issue(
        audit_run_id=run_b.id,
        code="h1_missing",
        category="content",
        severity="warning",
        message="Site B Issue 1",
    )
    issue_repo.create_issue(
        audit_run_id=run_b.id,
        code="image_missing_alt",
        category="images",
        severity="warning",
        message="Site B Issue 2",
    )

    # Load Run A
    data_a = ReportDataLoader.load(db, run_a.id)
    assert data_a.total_pages_crawled == 1
    assert len(data_a.pages) == 1
    assert data_a.pages[0].id == p_a.id
    assert len(data_a.links) == 1
    assert len(data_a.issues) == 1
    assert data_a.issues[0].code == "title_missing"

    # Load Run B
    data_b = ReportDataLoader.load(db, run_b.id)
    assert data_b.total_pages_crawled == 3
    assert len(data_b.pages) == 3
    assert {p.id for p in data_b.pages} == {p_b1.id, p_b2.id, p_b3.id}
    assert len(data_b.links) == 2
    assert len(data_b.issues) == 2
    assert {i.code for i in data_b.issues} == {"h1_missing", "image_missing_alt"}


def test_health_score_exact_specification_examples(
    db: DatabaseManager, sample_project: str
) -> None:
    """Verifies all exact specification examples for the implemented Health Score formula:

    Score = clamp(100 - (((crit * 5.0) + (warn * 1.5)) / max(1, pages)) * 10.0, 0, 100)

    Specification Examples:
    - 10 critical issues / 1000 pages = 99.5
    - 10 critical issues / 10 pages = 50
    - 30 critical issues / 1 page = 0
    - 0 issues / 1 page = 100
    - 0 pages = None (N/A)
    """
    page_repo = PageRepository(db)
    issue_repo = IssueRepository(db)

    # Example 1: 10 critical issues / 1000 pages = 99.5
    run_1000 = _create_audit_run(db, sample_project, seed_url="https://ex1.com/")
    # Bulk insert 1000 pages
    pages_1000 = [
        _make_page_record(run_1000.id, f"https://ex1.com/p{i}")
        for i in range(1000)
    ]
    page_repo.insert_pages_bulk(pages_1000)
    crit_10 = [
        IssueRecord(
            audit_run_id=run_1000.id,
            page_id=None,
            code=f"c_{i}",
            category="indexability",
            severity="critical",
            message="Crit",
            details={},
        )
        for i in range(10)
    ]
    issue_repo.create_issues_bulk(crit_10)

    data_1000 = ReportDataLoader.load(db, run_1000.id)
    assert data_1000.total_pages_crawled == 1000
    assert data_1000.critical_issues_count == 10
    # 10 critical groups * (24.0 * 1/1000) = 0.24 -> rounded 99.8
    assert data_1000.health_score == 99.8
    assert compute_health_score(10, 0, 1000) == 99.5

    # Example 2: 10 critical issues / 10 pages = 76 (legacy: 50)
    run_10 = _create_audit_run(db, sample_project, seed_url="https://ex2.com/")
    pages_10 = [
        _make_page_record(run_10.id, f"https://ex2.com/p{i}")
        for i in range(10)
    ]
    page_repo.insert_pages_bulk(pages_10)
    crit_10_run2 = [
        IssueRecord(
            audit_run_id=run_10.id,
            page_id=None,
            code=f"c_{i}",
            category="indexability",
            severity="critical",
            message="Crit",
            details={},
        )
        for i in range(10)
    ]
    issue_repo.create_issues_bulk(crit_10_run2)

    data_10 = ReportDataLoader.load(db, run_10.id)
    assert data_10.total_pages_crawled == 10
    assert data_10.critical_issues_count == 10
    # 10 critical groups * (24.0 * 1/10) = 24.0 -> 76
    assert data_10.health_score == 76
    assert compute_health_score(10, 0, 10) == 50

    # Example 3: 30 critical issues / 1 page = 0
    run_1 = _create_audit_run(db, sample_project, seed_url="https://ex3.com/")
    page_repo.insert_page(_make_page_record(run_1.id, "https://ex3.com/p1"))
    crit_30 = [
        IssueRecord(
            audit_run_id=run_1.id,
            page_id=None,
            code=f"c_{i}",
            category="indexability",
            severity="critical",
            message="Crit",
            details={},
        )
        for i in range(30)
    ]
    issue_repo.create_issues_bulk(crit_30)

    data_1 = ReportDataLoader.load(db, run_1.id)
    assert data_1.total_pages_crawled == 1
    assert data_1.critical_issues_count == 30
    assert data_1.health_score == 0

    # Example 4: Clean audit with 1 page and 0 issues = 100
    run_clean = _create_audit_run(db, sample_project, seed_url="https://ex4.com/")
    page_repo.insert_page(_make_page_record(run_clean.id, "https://ex4.com/p1"))
    data_clean = ReportDataLoader.load(db, run_clean.id)
    assert data_clean.total_pages_crawled == 1
    assert data_clean.health_score == 100

    # Example 5: Empty audit with 0 pages = None (N/A)
    run_empty = _create_audit_run(db, sample_project, seed_url="https://ex5.com/")
    data_empty = ReportDataLoader.load(db, run_empty.id)
    assert data_empty.total_pages_crawled == 0
    assert data_empty.health_score is None


def test_empty_audit_pdf_components_display_na(
    db: DatabaseManager, sample_project: str
) -> None:
    """Verifies that PDF components render N/A without misleading green 100% indicators."""
    run_empty = _create_audit_run(db, sample_project, seed_url="https://empty-pdf.com/")
    data = ReportDataLoader.load(db, run_empty.id)
    assert data.health_score is None

    # 1. KPI summary grid table text contains "N/A"
    from engine.reports.components import create_kpi_summary_grid, create_severity_bar_drawing
    kpi_grid = create_kpi_summary_grid(data)
    grid_text = _extract_all_text([kpi_grid])
    assert "N/A" in grid_text
    assert "100%" not in grid_text

    # 2. Severity bar drawing displays "N/A — No pages crawled"
    bar = create_severity_bar_drawing(0, 0, 0, total_pages=0)
    # Inspect String shapes inside drawing
    labels = [shape.text for shape in bar.contents if hasattr(shape, "text")]
    assert "N/A — No pages crawled" in labels
    assert "100% Clean — No Detected Issues" not in labels


def test_reports_with_security_and_social_categories(
    db: DatabaseManager, sample_project: str, tmp_path: Path
) -> None:
    """Verifies that Client and Developer PDF reports generate cleanly with Security and Social issues."""
    run = _create_audit_run(db, sample_project, seed_url="https://sec-social-test.com/")
    page_repo = PageRepository(db)
    issue_repo = IssueRepository(db)

    p1 = page_repo.insert_page(_make_page_record(run.id, "https://sec-social-test.com/page1"))
    assert p1.id is not None

    issue_repo.create_issue(
        audit_run_id=run.id,
        page_id=p1.id,
        code="mixed_content_active",
        category="security",
        severity="critical",
        message="Active mixed content script loaded over HTTP",
        details={"subresource_url": "http://insecure.com/app.js"},
    )
    issue_repo.create_issue(
        audit_run_id=run.id,
        page_id=p1.id,
        code="open_graph_missing",
        category="social",
        severity="info",
        message="Page lacks og:image metadata",
        details={"missing_og_tags": ["og:image"]},
    )

    client_path = tmp_path / "client_report.pdf"
    dev_path = tmp_path / "dev_report.pdf"

    res_client = generate_client_report(db, run.id, output_path=client_path)
    res_dev = generate_developer_report(db, run.id, output_path=dev_path)

    assert client_path.exists()
    assert client_path.stat().st_size > 1000
    assert dev_path.exists()
    assert dev_path.stat().st_size > 1000
    assert res_client.pdf_path == str(client_path)
    assert res_dev.pdf_path == str(dev_path)


def test_reports_include_structured_data_and_international_categories(
    db: DatabaseManager, sample_project: str, tmp_path: Path
) -> None:
    """Verify that reports cleanly format structured_data and international findings."""
    run = _create_audit_run(db, sample_project, seed_url="https://schema-intl-test.com/")
    page_repo = PageRepository(db)
    issue_repo = IssueRepository(db)

    p1 = page_repo.insert_page(_make_page_record(run.id, "https://schema-intl-test.com/product/1"))
    assert p1.id is not None

    issue_repo.create_issue(
        audit_run_id=run.id,
        page_id=p1.id,
        code="json_ld_syntax_error",
        category="structured_data",
        severity="critical",
        message="Unparseable JSON-LD syntax in ld+json script",
        details={"error": "Expecting ',' delimiter: line 1 column 45"},
    )
    issue_repo.create_issue(
        audit_run_id=run.id,
        page_id=p1.id,
        code="hreflang_invalid",
        category="international",
        severity="critical",
        message="Invalid hreflang language code 'eng-usa'",
        details={"raw_hreflang": "eng-usa"},
    )
    issue_repo.create_issue(
        audit_run_id=run.id,
        page_id=p1.id,
        code="hreflang_missing_x_default",
        category="international",
        severity="warning",
        message="Missing hreflang x-default alternate tag",
    )

    client_path = tmp_path / "client_report_schema.pdf"
    dev_path = tmp_path / "dev_report_schema.pdf"

    res_client = generate_client_report(db, run.id, output_path=client_path)
    res_dev = generate_developer_report(db, run.id, output_path=dev_path)

    assert client_path.exists()
    assert client_path.stat().st_size > 1000
    assert dev_path.exists()
    assert dev_path.stat().st_size > 1000
    assert res_client.pdf_path == str(client_path)
    assert res_dev.pdf_path == str(dev_path)


def test_report_page_status_buckets_are_disjoint_and_exhaustive(
    db: DatabaseManager, sample_project: str
) -> None:
    """Status buckets separate success, redirect, error, and robots-blocked."""
    run = _create_audit_run(
        db,
        sample_project,
        seed_url="https://buckets.example.com/",
    )
    page_repo = PageRepository(db)

    page_repo.insert_page(_make_page_record(run.id, "https://buckets.example.com/"))
    page_repo.insert_page(
        _make_page_record(
            run.id,
            "https://buckets.example.com/old",
            final_url="https://buckets.example.com/new",
            status_code=200,
            success=True,
            is_redirect=True,
            redirect_count=1,
            redirect_history=[
                {
                    "url": "https://buckets.example.com/old",
                    "status_code": 301,
                    "target_url": "https://buckets.example.com/new",
                }
            ],
        )
    )
    page_repo.insert_page(
        _make_page_record(
            run.id,
            "https://buckets.example.com/missing",
            status_code=404,
            success=False,
            error="HTTP 404: Not Found",
        )
    )
    page_repo.insert_page(
        _make_page_record(
            run.id,
            "https://buckets.example.com/offline",
            status_code=None,
            is_html=False,
            success=False,
            error="Connection timed out",
            error_type="NetworkError",
        )
    )
    page_repo.insert_page(
        _make_page_record(
            run.id,
            "https://buckets.example.com/blocked",
            status_code=None,
            is_html=False,
            success=False,
            error="Blocked by robots.txt",
            error_type="RobotsDisallowed",
        )
    )

    data = ReportDataLoader.load(db, run.id)

    assert data.total_pages_crawled == 5
    assert data.successful_pages_count == 1
    assert data.redirect_pages_count == 1
    assert data.error_pages_count == 2
    assert data.blocked_pages_count == 1
    assert (
        data.successful_pages_count
        + data.redirect_pages_count
        + data.error_pages_count
        + data.blocked_pages_count
        == data.total_pages_crawled
    )


def test_developer_report_appendix_a_and_c_robots_blocked(
    db: DatabaseManager, sample_project: str
) -> None:
    """Appendix A must label RobotsDisallowed as ROBOTS BLOCKED (not ERR),
    and Appendix C must not list robots-blocked targets as broken internal links.
    """
    from engine.reports.developer_report import DeveloperReportGenerator

    run = _create_audit_run(db, sample_project, seed_url="https://robots-app.example.com/")
    page_repo = PageRepository(db)
    link_repo = LinkRepository(db)

    home = page_repo.insert_page(
        _make_page_record(run.id, "https://robots-app.example.com/", status_code=200)
    )
    blocked = page_repo.insert_page(
        _make_page_record(
            run.id,
            "https://robots-app.example.com/private/",
            status_code=None,
            is_html=False,
            success=False,
            error="Disallowed by robots.txt",
            error_type="RobotsDisallowed",
        )
    )
    broken = page_repo.insert_page(
        _make_page_record(
            run.id,
            "https://robots-app.example.com/missing/",
            status_code=404,
            success=False,
            error="HTTP 404 Not Found",
        )
    )
    link_repo.insert_link(
        LinkRecord(
            audit_run_id=run.id,
            source_page_id=home.id,
            target_page_id=blocked.id,
            url=blocked.url,
            raw_href="/private/",
            is_internal=True,
            anchor_text="Private",
        )
    )
    link_repo.insert_link(
        LinkRecord(
            audit_run_id=run.id,
            source_page_id=home.id,
            target_page_id=broken.id,
            url=broken.url,
            raw_href="/missing/",
            is_internal=True,
            anchor_text="Missing",
        )
    )

    data = ReportDataLoader.load(db, run.id)
    gen = DeveloperReportGenerator(data)
    appendices = gen._build_technical_appendices()

    # Collect text rendered into Table cells across all appendices
    def _collect_text(obj: object) -> list[str]:
        out: list[str] = []
        if hasattr(obj, "text") and isinstance(obj.text, str):
            out.append(obj.text)
        if hasattr(obj, "_cellvalues"):
            for row in obj._cellvalues:
                for cell in row:
                    out.extend(_collect_text(cell))
        return out

    all_text = "\n".join(t for f in appendices for t in _collect_text(f))
    assert "ROBOTS BLOCKED" in all_text
    assert "HTTP 404" in all_text
    # Ensure the robots-blocked URL is not listed inside Appendix C broken links
    app_c_idx = next(
        i for i, f in enumerate(appendices) if "Appendix C" in str(getattr(f, "text", ""))
    )
    broken_table_text = "\n".join(_collect_text(appendices[app_c_idx + 1]))
    assert "/missing/" in broken_table_text
    assert "/private/" not in broken_table_text


def test_extract_evidence_canonical_redirect_distinguishes_hops() -> None:
    """Canonical redirect evidence must distinguish initial 3xx from final 200 OK."""
    from engine.reports.knowledge_base import extract_evidence

    measured, expected, context = extract_evidence(
        {
            "canonical_url": "https://example.com/blog",
            "target_status": 301,
            "redirect_status": 301,
            "final_status": 200,
            "final_url": "https://example.com/blog/",
        }
    )
    assert "301" in measured
    assert "200" in measured
    assert "no redirect" in expected.lower()
    assert "Initial response: HTTP 301" in context
    assert "final: HTTP 200" in context
    assert "https://example.com/blog/" in context


def test_developer_report_aggregates_sitewide_info_findings(
    db: DatabaseManager, sample_project: str
) -> None:
    """Repetitive INFO findings (>= 10 pages) are aggregated into a concise summary."""
    from engine.reports.developer_report import DeveloperReportGenerator

    run = _create_audit_run(db, sample_project, seed_url="https://info-agg.example.com/")
    page_repo = PageRepository(db)
    issue_repo = IssueRepository(db)

    issues: list[IssueRecord] = []
    for idx in range(12):
        page = page_repo.insert_page(
            _make_page_record(run.id, f"https://info-agg.example.com/p{idx}", status_code=200)
        )
        issues.append(
            IssueRecord(
                audit_run_id=run.id,
                page_id=page.id,
                code="missing_manifest",
                category="images",
                severity="info",
                message="Missing web app manifest",
                details={"url": page.url},
            )
        )
    issue_repo.create_issues_bulk(issues)

    data = ReportDataLoader.load(db, run.id)
    assert data.info_issues_count == 12
    # INFO findings do not reduce Health Score
    assert data.health_score == 100

    gen = DeveloperReportGenerator(data)
    findings_flowables = gen._build_detailed_findings()

    def _collect_text(obj: object) -> list[str]:
        out: list[str] = []
        if hasattr(obj, "text") and isinstance(obj.text, str):
            out.append(obj.text)
        if hasattr(obj, "_content") and isinstance(obj._content, list):
            for child in obj._content:
                out.extend(_collect_text(child))
        return out

    rendered = "\n".join(t for f in findings_flowables for t in _collect_text(f))
    assert "Site-wide informational finding:" in rendered
    assert "<b>12</b> page(s)" in rendered


def test_client_report_plain_language_and_sections(
    db: DatabaseManager, sample_project: str
) -> None:
    """Client Report must use plain language, avoid jargon/exaggerated claims,
    and include What Is Working Well, Scope & Limitations, and Priority 1/2/3.
    """
    run = _create_audit_run(db, sample_project, seed_url="https://client-quality.example.com/")
    page_repo = PageRepository(db)
    issue_repo = IssueRepository(db)

    p1 = page_repo.insert_page(
        _make_page_record(run.id, "https://client-quality.example.com/", status_code=200)
    )
    p2 = page_repo.insert_page(
        _make_page_record(run.id, "https://client-quality.example.com/about", status_code=200)
    )
    issue_repo.create_issues_bulk(
        [
            IssueRecord(
                audit_run_id=run.id,
                page_id=p1.id,
                code="title_duplicate",
                category="content",
                severity="warning",
                message="Duplicate title",
                details={"url": p1.url},
            ),
            IssueRecord(
                audit_run_id=run.id,
                page_id=p2.id,
                code="security_headers_missing",
                category="security",
                severity="info",
                message="Missing headers",
                details={"url": p2.url},
            ),
            IssueRecord(
                audit_run_id=run.id,
                page_id=p2.id,
                code="missing_manifest",
                category="images",
                severity="info",
                message="Missing manifest",
                details={"url": p2.url},
            ),
            IssueRecord(
                audit_run_id=run.id,
                page_id=p1.id,
                code="structured_data_missing",
                category="structured_data",
                severity="info",
                message="Missing structured data",
                details={"url": p1.url},
            ),
        ]
    )

    data = ReportDataLoader.load(db, run.id)
    text = _extract_all_text(ClientReportGenerator(data).build_flowables())

    assert "What Is Working Well" in text
    assert "Report Scope &amp; Limitations" in text or "Report Scope & Limitations" in text
    assert "Priority 1" in text
    assert "Priority 2" in text
    assert "Priority 3" in text

    # No jargon or exaggerated ranking claims in client-facing text
    lower_text = text.lower()
    for forbidden in (
        "keyword cannibalization",
        "ranking equity",
        "json-ld",
        "microdata",
        "hsts",
        "monthly technical audits",
    ):
        assert forbidden not in lower_text, f"Found forbidden jargon in Client Report: {forbidden}"


def test_developer_report_includes_methodology_and_validation_sections(
    db: DatabaseManager, sample_project: str
) -> None:
    """Developer Report must preserve technical detail and document methodology/validation."""
    from engine.reports.developer_report import DeveloperReportGenerator

    run, _, _ = _seed_audit_with_findings(db, sample_project)
    data = ReportDataLoader.load(db, run.id)
    text = _extract_all_text(DeveloperReportGenerator(data).build_flowables())

    assert "Health Score Methodology" in text
    assert "Validation, Manual Verification &amp; Limitations" in text or (
        "Validation, Manual Verification & Limitations" in text
    )


