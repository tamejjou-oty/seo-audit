"""Comprehensive tests for the SEO TOP AUDIT transformation features:
- Schema v4 site_artifacts migration & repository
- Optional local JS renderer capability detection
- New GEO/AI Search, Performance, Sitemap & Hreflang rules (82 total)
- Knowledge Base 100% parity across all active rules
- Multi-sheet styled XLSX Audit Workbook (6 sheets, valid OpenXML)
- Full export & PDF report smoke verification (CSV, TSV, JSON, HTML, XLSX, Client PDF, Dev PDF)
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from engine.analyzer.engine import AnalysisEngine
from engine.analyzer.models import IssueCategory, IssueSeverity
from engine.analyzer.rules import ALL_RULES
from engine.crawler.crawler import CrawlConfig
from engine.crawler.js_renderer import detect_renderer_capabilities
from engine.export import DatasetType, ExportFormat, export_dataset
from engine.reports.knowledge_base import ISSUE_CLIENT_KNOWLEDGE, ISSUE_TECHNICAL_KNOWLEDGE
from engine.reports.service import generate_client_report, generate_developer_report
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.models import (
    PageRecord,
    PageSeoMetadata,
    SiteArtifactRecord,
    SubresourceRecord,
)
from engine.storage.repositories import (
    AuditRunRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
    SiteArtifactRepository,
    SubresourceRepository,
)


def _setup_enriched_db(tmp_path: Path) -> tuple[DatabaseManager, str]:
    db_path = tmp_path / "test_transform.db"
    db = DatabaseManager(db_path)
    MigrationRunner(db).migrate()

    proj = ProjectRepository(db).create_project("Test Site", "https://example.com")
    run = AuditRunRepository(db).create_audit_run(
        proj.id, "https://example.com/", CrawlConfig(seed_url="https://example.com/")
    )

    page_repo = PageRepository(db)
    meta_repo = PageSeoMetadataRepository(db)
    sub_repo = SubresourceRepository(db)
    art_repo = SiteArtifactRepository(db)

    # 1. Homepage: large uncompressed HTML, no Cache-Control, low words + 12 scripts + 8 CSS
    p1 = page_repo.insert_page(
        PageRecord(
            audit_run_id=run.id,
            url="https://example.com/",
            final_url="https://example.com/",
            status_code=200,
            depth=0,
            content_type="text/html",
            content_length=15_000,
            success=True,
            is_html=True,
            headers={},  # no content-encoding, no cache-control
        )
    )
    meta_repo.insert_metadata(
        PageSeoMetadata(
            page_id=p1.id,  # type: ignore[arg-type]
            audit_run_id=run.id,
            title="Example Home",
            meta_description="Example description for testing.",
            canonical_url="https://example.com/",
            word_count=15,
            text_sample="You need to enable JavaScript to run this app.",
            hreflangs=[{"hreflang": "fr", "href": "https://example.com/fr/"}],
        )
    )
    subs = [
        SubresourceRecord(
            audit_run_id=run.id,
            page_id=p1.id,  # type: ignore[arg-type]
            url=f"https://example.com/static/app{i}.js",
            raw_url=f"/static/app{i}.js",
            tag="script",
            attribute="src",
            resource_type="script",
            content_class="active",
        )
        for i in range(12)
    ] + [
        SubresourceRecord(
            audit_run_id=run.id,
            page_id=p1.id,  # type: ignore[arg-type]
            url=f"https://example.com/static/style{i}.css",
            raw_url=f"/static/style{i}.css",
            tag="link",
            attribute="href",
            resource_type="stylesheet",
            content_class="active",
        )
        for i in range(8)
    ]
    sub_repo.insert_subresources_bulk(subs)

    # 2. Sitemap URL that is noindex
    p2 = page_repo.insert_page(
        PageRecord(
            audit_run_id=run.id,
            url="https://example.com/hidden",
            final_url="https://example.com/hidden",
            status_code=200,
            depth=1,
            content_type="text/html",
            content_length=1200,
            success=True,
            is_html=True,
            headers={"content-encoding": "gzip", "cache-control": "max-age=300"},
        )
    )
    meta_repo.insert_metadata(
        PageSeoMetadata(
            page_id=p2.id,  # type: ignore[arg-type]
            audit_run_id=run.id,
            title="Hidden",
            robots_directives=["noindex"],
            word_count=200,
        )
    )

    # 3. Sitemap URL returning 404
    page_repo.insert_page(
        PageRecord(
            audit_run_id=run.id,
            url="https://example.com/missing",
            final_url="https://example.com/missing",
            status_code=404,
            depth=1,
            content_type="text/html",
            success=False,
            is_html=True,
            error="HTTP 404 Not Found",
        )
    )

    # Site artifacts: robots.txt blocking GPTBot, missing llms.txt, sitemap listing hidden + missing
    art_repo.upsert_artifact(
        SiteArtifactRecord(
            audit_run_id=run.id,
            artifact_type="robots_txt",
            url="https://example.com/robots.txt",
            status_code=200,
            content_type="text/plain",
            content="User-agent: GPTBot\nDisallow: /\n",
            parsed={"exists": True, "ai_bots": {"GPTBot": "blocked", "OAI-SearchBot": "default_allowed"}},
        )
    )
    art_repo.upsert_artifact(
        SiteArtifactRecord(
            audit_run_id=run.id,
            artifact_type="llms_txt",
            url="https://example.com/llms.txt",
            status_code=404,
            content_type="text/html",
            content="",
            parsed={"exists": False, "has_h1_title": False, "link_count": 0, "char_count": 0},
        )
    )
    art_repo.upsert_artifact(
        SiteArtifactRecord(
            audit_run_id=run.id,
            artifact_type="sitemap",
            url="https://example.com/sitemap.xml",
            status_code=200,
            content_type="application/xml",
            content="",
            parsed={
                "sitemaps_found": ["https://example.com/sitemap.xml"],
                "discovered_url_count": 3,
                "discovered_urls": [
                    "https://example.com/",
                    "https://example.com/hidden",
                    "https://example.com/missing",
                ],
            },
        )
    )
    return db, run.id


def test_rule_registry_and_knowledge_base_full_parity() -> None:
    codes = [r.code for r in ALL_RULES]
    assert len(codes) == len(set(codes)) == 94
    assert set(codes).issubset(set(ISSUE_TECHNICAL_KNOWLEDGE))
    assert set(codes).issubset(set(ISSUE_CLIENT_KNOWLEDGE))

    # Every AI / GEO rule MUST be strictly INFO (never penalize Health Score)
    ai_rules = [r for r in ALL_RULES if r.category == IssueCategory.AI_SEARCH]
    assert len(ai_rules) == 4
    assert all(r.default_severity == IssueSeverity.INFO for r in ai_rules)


def test_js_renderer_capability_detection_safe() -> None:
    caps = detect_renderer_capabilities()
    assert isinstance(caps.playwright_available, bool)
    assert isinstance(caps.is_available, bool)
    assert isinstance(caps.backend_name, str)


def test_new_rules_detect_expected_findings(tmp_path: Path) -> None:
    db, run_id = _setup_enriched_db(tmp_path)
    try:
        issues = AnalysisEngine(db).run_analysis(run_id, persist=True)
        codes = {i.code for i in issues}

        # AI / GEO (INFO only)
        assert "llms_txt_missing" in codes
        assert "ai_crawlers_blocked_robots" in codes
        assert "js_rendering_dependent" in codes
        for i in issues:
            if i.category == IssueCategory.AI_SEARCH.value:
                assert i.severity == "info"

        # Performance
        assert "response_uncompressed" in codes
        assert "missing_cache_control" in codes
        assert "excessive_scripts" in codes
        assert "excessive_stylesheets" in codes

        # Sitemap & Hreflang
        assert "sitemap_contains_noindex" in codes
        assert "sitemap_contains_non_200" in codes
        assert "hreflang_missing_self_reference" in codes
    finally:
        db.close()


def test_multisheet_xlsx_workbook_and_all_exports(tmp_path: Path) -> None:
    db, run_id = _setup_enriched_db(tmp_path)
    try:
        AnalysisEngine(db).run_analysis(run_id, persist=True)

        # Multi-sheet XLSX Audit Workbook
        wb_res = export_dataset(
            db, run_id, DatasetType.WORKBOOK, ExportFormat.XLSX, output_path=tmp_path / "audit.xlsx"
        )
        assert wb_res.file_path.exists()
        assert wb_res.file_size_bytes > 0

        with zipfile.ZipFile(wb_res.file_path, "r") as zf:
            names = set(zf.namelist())
            assert "xl/styles.xml" in names
            for i in range(1, 7):
                sheet_name = f"xl/worksheets/sheet{i}.xml"
                assert sheet_name in names
                xml_bytes = zf.read(sheet_name)
                ET.fromstring(xml_bytes)  # validates well-formed OpenXML
                text = xml_bytes.decode("utf-8")
                assert "autoFilter" in text
                assert 'state="frozen"' in text
            wb_xml = zf.read("xl/workbook.xml").decode("utf-8")
            for expected in ("Summary", "Category_Scorecard", "Issues", "Pages", "Links", "Site_Artifacts"):
                assert f'name="{expected}"' in wb_xml

        # CSV, TSV, JSON, HTML exports
        csv_res = export_dataset(db, run_id, DatasetType.ISSUES, ExportFormat.CSV, output_path=tmp_path / "issues.csv")
        tsv_res = export_dataset(db, run_id, DatasetType.PAGES, ExportFormat.TSV, output_path=tmp_path / "pages.tsv")
        json_res = export_dataset(db, run_id, DatasetType.ISSUES, ExportFormat.JSON, output_path=tmp_path / "issues.json")
        html_res = export_dataset(db, run_id, DatasetType.PAGES, ExportFormat.HTML, output_path=tmp_path / "pages.html")

        assert csv_res.file_path.exists() and csv_res.row_count > 0
        assert tsv_res.file_path.exists() and tsv_res.row_count == 3
        assert html_res.file_path.exists() and "<table" in html_res.file_path.read_text(encoding="utf-8")
        parsed_json = json.loads(json_res.file_path.read_text(encoding="utf-8"))
        assert isinstance(parsed_json, list) and len(parsed_json) > 0

        # Client & Developer PDF Reports
        client_pdf = generate_client_report(db, run_id, output_path=tmp_path / "client.pdf")
        dev_pdf = generate_developer_report(db, run_id, output_path=tmp_path / "dev.pdf")
        client_path = Path(client_pdf.pdf_path)
        dev_path = Path(dev_pdf.pdf_path)
        assert client_path.exists() and client_path.read_bytes().startswith(b"%PDF")
        assert dev_path.exists() and dev_path.read_bytes().startswith(b"%PDF")
    finally:
        db.close()
