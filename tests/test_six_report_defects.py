"""Regression tests for the 6 report completeness & accuracy defects."""

from __future__ import annotations

from pathlib import Path

from engine.export.sitemap_generator import (
    _normalize_compare_url,
    build_sitemap_reconciliation,
    generate_xml_sitemap,
)
from engine.reports.completeness_validator import validate_audit_reports
from engine.reports.priority_policy import get_canonical_priority, get_heuristic_note
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.models import PageRecord, PageSeoMetadata
from engine.storage.repositories import (
    AuditRunRepository,
    IssueRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
    SiteArtifactRepository,
)


def test_defect_1_query_param_canonical_excluded_from_sitemap(tmp_path: Path) -> None:
    assert _normalize_compare_url("https://www.zullad.com/search?page=2") != _normalize_compare_url(
        "https://www.zullad.com/search"
    )
    db = DatabaseManager(str(tmp_path / "d1.db"))
    MigrationRunner(db).migrate()
    proj = ProjectRepository(db).create_project("D1", "https://www.zullad.com")
    run = AuditRunRepository(db).create_audit_run(proj.id, "https://www.zullad.com", {"max_pages": 10})
    pr = PageRepository(db)
    mr = PageSeoMetadataRepository(db)

    p_main = pr.insert_page(PageRecord(audit_run_id=run.id, url="https://www.zullad.com/shop", final_url="https://www.zullad.com/shop", status_code=200, content_type="text/html"))
    p_param = pr.insert_page(PageRecord(audit_run_id=run.id, url="https://www.zullad.com/shop?page=2", final_url="https://www.zullad.com/shop?page=2", status_code=200, content_type="text/html"))
    mr.insert_metadata(PageSeoMetadata(page_id=p_main.id, audit_run_id=run.id, canonical_url="https://www.zullad.com/shop"))
    mr.insert_metadata(PageSeoMetadata(page_id=p_param.id, audit_run_id=run.id, canonical_url="https://www.zullad.com/shop"))

    recon = build_sitemap_reconciliation(db, run.id)
    sm = generate_xml_sitemap(db, run.id, output_dir=tmp_path / "sm")
    assert recon["included_count"] == 1
    assert recon["excluded_count"] == 1
    assert sm.url_count == 1
    assert recon["exclusion_reasons"].get("canonical_points_elsewhere") == 1
    db.close()


def test_defect_3_5_6_canonical_priority_and_heuristics() -> None:
    aria = get_canonical_priority("aria_reference_missing_id", "warning")
    assert aria.dev_priority == "P2"
    assert aria.client_label == "Priority 2"
    assert aria.impact_basis == "accessibility_usability"
    assert "not a direct search indexing blocker" in get_heuristic_note("aria_reference_missing_id")
    assert "heuristic" in get_heuristic_note("title_too_long").lower()
    assert "heuristic" in get_heuristic_note("thin_content").lower()


def test_completeness_validator_on_real_zullad_db() -> None:
    db_path = Path(r"D:\SEO-Audit\qa_outputs\LIVE_FINAL_APPLICATION_TEST\zullad_live.db")
    if not db_path.exists():
        return
    db = DatabaseManager(str(db_path))
    rid = "f7270df1-136f-431f-bfd4-5f206b1b3e9a"
    val = validate_audit_reports(db, rid)
    assert val["status"] == "COMPLETE"
    assert val["total_pages"] == 66
    assert val["total_issues"] == 568
    assert val["js_rendering"]["rendered_pages"] == 10
    assert val["js_rendering"]["skipped_cap_pages"] == 56
    assert all(c["passed"] for c in val["checks"])
    db.close()
