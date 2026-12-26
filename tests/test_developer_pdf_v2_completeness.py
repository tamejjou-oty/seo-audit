"""Regression tests for Developer PDF v2 completeness (Appendices I, J, K, L)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from reportlab.platypus import Paragraph, Table

from engine.export.sitemap_generator import generate_xml_sitemap
from engine.reports.data_loader import ReportDataLoader
from engine.reports.service import generate_client_report, generate_developer_report
from engine.reports.styles import ReportStyles
from engine.reports.v2_sections import build_v2_developer_appendices
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.models import PageRecord, PageSeoMetadata
from engine.storage.repositories import (
    AuditRunRepository,
    IssueRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
)


def _seed(tmp_path: Path) -> tuple[DatabaseManager, str]:
    db = DatabaseManager(str(tmp_path / "dev_pdf_v2.db"))
    MigrationRunner(db).migrate()
    proj = ProjectRepository(db).create_project("PDFQA", "https://example.com")
    run = AuditRunRepository(db).create_audit_run(proj.id, "https://example.com", {"max_pages": 50})
    pr = PageRepository(db)
    mr = PageSeoMetadataRepository(db)
    ir = IssueRepository(db)

    p1 = pr.insert_page(
        PageRecord(
            audit_run_id=run.id,
            url="https://example.com/",
            final_url="https://example.com/",
            status_code=200,
            depth=0,
            content_type="text/html",
            response_time_ms=110.0,
        )
    )
    p2 = pr.insert_page(
        PageRecord(
            audit_run_id=run.id,
            url="https://example.com/blog/post-1",
            final_url="https://example.com/blog/post-1",
            status_code=200,
            depth=1,
            content_type="text/html",
            response_time_ms=150.0,
        )
    )
    p3 = pr.insert_page(
        PageRecord(
            audit_run_id=run.id,
            url="https://example.com/noindex",
            final_url="https://example.com/noindex",
            status_code=200,
            depth=1,
            content_type="text/html",
            response_time_ms=95.0,
        )
    )
    for p, robots, txt in [
        (p1, ["index, follow"], "technical seo audit tool crawls pages links headings"),
        (p2, ["index, follow"], "technical seo audit tool crawls pages links headings fast"),
        (p3, ["noindex, nofollow"], "private admin page not for search engines"),
    ]:
        mr.insert_metadata(
            PageSeoMetadata(
                page_id=p.id,
                audit_run_id=run.id,
                title=f"Title {p.id}",
                meta_description="Sample meta description for completeness test.",
                headings=[{"level": "h1", "text": f"Heading {p.id}"}],
                h1_count=1,
                word_count=len(txt.split()),
                meta_robots=robots,
                robots_directives=robots,
                text_content=txt,
            )
        )
    ir.create_issue(run.id, "thin_content", "content", "warning", "Thin content", page_id=p3.id)
    return db, run.id


def test_developer_appendices_i_j_k_l_completeness(tmp_path: Path) -> None:
    db, run_id = _seed(tmp_path)
    try:
        data = ReportDataLoader().load(db, run_id)
        styles = ReportStyles()
        flowables = build_v2_developer_appendices(data, styles, [])

        text_chunks = [f.text for f in flowables if isinstance(f, Paragraph)]
        joined = "\n".join(text_chunks)
        assert "Appendix I: Complete URL Inventory" in joined
        assert "Appendix J: XML Sitemap Eligibility" in joined
        assert "Appendix K: Pro Suite v2 Advanced Analysis" in joined
        assert "Appendix L: Finding Classification" in joined

        # Verify sitemap eligibility matches generate_xml_sitemap() exactly
        sm = generate_xml_sitemap(db, run_id, output_dir=tmp_path / "sm")
        assert f"<b>{sm.url_count}</b> included" in joined
        assert f"<b>{sm.skipped_count}</b> excluded" in joined

        # Verify zero truncation in URL Inventory & Sitemap tables (header + 3 pages = 4 rows each)
        tables = [f for f in flowables if isinstance(f, Table)]
        assert len(tables[0]._cellvalues) == 4  # Appendix I
        assert len(tables[1]._cellvalues) == 4  # Appendix J

        # Verify approval status governance labels exist across rendered tables
        gov_text = " ".join(
            cell.text
            for tbl in tables
            for row in tbl._cellvalues
            for cell in row
            if isinstance(cell, Paragraph)
        )
        assert "Not approved / approval not recorded" in gov_text
        assert "Detected fact" in gov_text
        assert "Appendix N: Complete Issue-to-URL Register" in joined
    finally:
        db.close()


def test_developer_and_multilingual_client_pdfs_generate(tmp_path: Path) -> None:
    db, run_id = _seed(tmp_path)
    try:
        dev_res = generate_developer_report(db, run_id, output_path=tmp_path / "dev.pdf", language="en")
        assert Path(dev_res.pdf_path).exists()
        assert Path(dev_res.pdf_path).stat().st_size > 10_000

        for lang in ("en", "fr", "ar"):
            c_res = generate_client_report(db, run_id, output_path=tmp_path / f"client_{lang}.pdf", language=lang)
            assert Path(c_res.pdf_path).exists()
            assert Path(c_res.pdf_path).stat().st_size > 10_000
    finally:
        db.close()


def test_appendix_n_chunks_large_ecommerce_issue_urls(tmp_path: Path) -> None:
    """Regression test for ReportLab LayoutError on large e-commerce audits (e.g. zonetech.ma)."""
    db = DatabaseManager(str(tmp_path / "large_ecom.db"))
    MigrationRunner(db).migrate()
    try:
        proj = ProjectRepository(db).create_project("BigStore", "https://bigstore.example")
        run = AuditRunRepository(db).create_audit_run(proj.id, "https://bigstore.example", {"max_pages": 500})
        pr = PageRepository(db)
        ir = IssueRepository(db)
        # Seed 250 long WooCommerce-style product URLs all sharing one issue code
        for i in range(250):
            url = f"https://bigstore.example/produit/categorie-gaming/accessoire-pro-model-{i}-edition-speciale-maroc-casablanca/"
            p = pr.insert_page(
                PageRecord(
                    audit_run_id=run.id,
                    url=url,
                    final_url=url,
                    status_code=200,
                    depth=2,
                    content_type="text/html",
                    response_time_ms=120.0,
                )
            )
            ir.create_issue(
                run.id,
                "internal_link_nofollow",
                "links",
                "warning",
                "Internal nofollow link",
                page_id=p.id,
            )

        out_pdf = tmp_path / "bigstore_dev.pdf"
        res = generate_developer_report(db, run.id, output_path=out_pdf, language="en")
        assert Path(res.pdf_path).exists()
        assert Path(res.pdf_path).stat().st_size > 10_000
        # Verify chunking keeps every table cell well below ReportLab page height
        data = ReportDataLoader().load(db, run.id)
        flowables = build_v2_developer_appendices(data, ReportStyles(), [])
        tables = [f for f in flowables if isinstance(f, Table)]
        # Appendix N should be split into multiple rows/chunks with zero truncation
        n_rows = 0
        for tbl in tables[2:]:  # after Appendix I & J
            n_rows += len(tbl._cellvalues) - 1
            for row in tbl._cellvalues[1:]:
                if len(row) == 3 and isinstance(row[2], Paragraph):
                    assert len(row[2].text) < 2500
        assert n_rows >= 25  # 250 long URLs chunked into ~25+ page-safe rows
    finally:
        db.close()
