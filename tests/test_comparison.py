"""Tests for crawl-to-crawl comparison engine, comparability reliability, exports, and IPC."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from engine.comparison import ComparisonError, compare_audit_runs, export_comparison
from engine.desktop_bridge import DesktopBridge
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.models import (
    AuditStatus,
    IssueRecord,
    LinkRecord,
    PageRecord,
    PageSeoMetadata,
    SiteArtifactRecord,
)
from engine.storage.repositories import (
    AuditRunRepository,
    IssueRepository,
    LinkRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
    SiteArtifactRepository,
)


def _create_db(tmp_path: Path) -> DatabaseManager:
    db = DatabaseManager(str(tmp_path / "compare_test.db"))
    MigrationRunner(db).migrate()
    return db


def _seed_two_runs(
    db: DatabaseManager,
    domain: str = "example.com",
    *,
    prev_config: dict | None = None,
    curr_config: dict | None = None,
    prev_render_artifact: dict | None = None,
    curr_render_artifact: dict | None = None,
    prev_extra_issues: list[tuple[str, str, str, str]] | None = None,
    curr_extra_issues: list[tuple[str, str, str, str]] | None = None,
) -> tuple[str, str]:
    proj_repo = ProjectRepository(db)
    run_repo = AuditRunRepository(db)
    page_repo = PageRepository(db)
    meta_repo = PageSeoMetadataRepository(db)
    link_repo = LinkRepository(db)
    issue_repo = IssueRepository(db)
    art_repo = SiteArtifactRepository(db)

    proj = proj_repo.create_project(name=domain, domain=domain)

    # Previous run
    r1 = run_repo.create_audit_run(
        proj.id,
        f"https://{domain}/",
        prev_config if prev_config is not None else {"render_js": False, "ruleset_version": "test-v1"},
    )
    if prev_render_artifact is not None:
        art_repo.upsert_artifact(SiteArtifactRecord(
            audit_run_id=r1.id,
            artifact_type="rendering_info",
            url=f"https://{domain}/",
            parsed=prev_render_artifact,
        ))

    p1_home = page_repo.insert_page(PageRecord(audit_run_id=r1.id, url=f"https://{domain}/", final_url=f"https://{domain}/", status_code=200))
    p1_about = page_repo.insert_page(PageRecord(audit_run_id=r1.id, url=f"https://{domain}/about", final_url=f"https://{domain}/about", status_code=200))
    p1_old = page_repo.insert_page(PageRecord(audit_run_id=r1.id, url=f"https://{domain}/old", final_url=f"https://{domain}/old", status_code=200))

    meta_repo.insert_metadata(PageSeoMetadata(
        audit_run_id=r1.id,
        page_id=p1_home.id,
        title="Home v1",
        meta_description="Desc v1",
        headings=[{"level": 1, "text": "Welcome"}],
        h1_count=1,
        canonical_url=f"https://{domain}/",
        robots_directives=[],
        word_count=300,
        structured_data=[{"@type": "WebSite"}],
    ))
    meta_repo.insert_metadata(PageSeoMetadata(
        audit_run_id=r1.id,
        page_id=p1_about.id,
        title="About",
        meta_description="About us",
        headings=[{"level": 1, "text": "About"}],
        h1_count=1,
        canonical_url=f"https://{domain}/about",
        robots_directives=[],
        word_count=150,
    ))
    meta_repo.insert_metadata(PageSeoMetadata(
        audit_run_id=r1.id,
        page_id=p1_old.id,
        title="Old Page",
        word_count=50,
    ))

    link_repo.insert_links_bulk([
        LinkRecord(
            audit_run_id=r1.id,
            source_page_id=p1_home.id,
            url=f"https://{domain}/about",
            raw_href="/about",
            is_internal=True,
        )
    ])

    r1_issues = [
        IssueRecord(
            audit_run_id=r1.id,
            page_id=p1_home.id,
            code="h1_missing",
            category="content",
            severity="warning",
            message="Missing H1 on old crawl",
        ),
        IssueRecord(
            audit_run_id=r1.id,
            page_id=p1_about.id,
            code="meta_description_too_short",
            category="metadata",
            severity="warning",
            message="Meta description too short",
        ),
    ]
    for code, cat, sev, msg in prev_extra_issues or []:
        r1_issues.append(IssueRecord(
            audit_run_id=r1.id, page_id=p1_home.id, code=code, category=cat, severity=sev, message=msg
        ))
    issue_repo.create_issues_bulk(r1_issues)
    run_repo.update_status(r1.id, AuditStatus.COMPLETED)

    # Current run
    r2 = run_repo.create_audit_run(
        proj.id,
        f"https://{domain}/",
        curr_config if curr_config is not None else {"render_js": False, "ruleset_version": "test-v1"},
    )
    if curr_render_artifact is not None:
        art_repo.upsert_artifact(SiteArtifactRecord(
            audit_run_id=r2.id,
            artifact_type="rendering_info",
            url=f"https://{domain}/",
            parsed=curr_render_artifact,
        ))

    p2_home = page_repo.insert_page(PageRecord(audit_run_id=r2.id, url=f"https://{domain}/", final_url=f"https://{domain}/", status_code=200))
    p2_about = page_repo.insert_page(PageRecord(audit_run_id=r2.id, url=f"https://{domain}/about", final_url=f"https://{domain}/about", status_code=200))
    p2_new = page_repo.insert_page(PageRecord(audit_run_id=r2.id, url=f"https://{domain}/new", final_url=f"https://{domain}/new", status_code=200))

    meta_repo.insert_metadata(PageSeoMetadata(
        audit_run_id=r2.id,
        page_id=p2_home.id,
        title="Home v2",
        meta_description="Desc v2",
        headings=[{"level": 1, "text": "Welcome Updated"}],
        h1_count=1,
        canonical_url=f"https://{domain}/",
        robots_directives=[],
        word_count=450,
        structured_data=[{"@type": "WebSite"}, {"@type": "Organization"}],
    ))
    meta_repo.insert_metadata(PageSeoMetadata(
        audit_run_id=r2.id,
        page_id=p2_about.id,
        title="About",
        meta_description="About us",
        headings=[{"level": 1, "text": "About"}],
        h1_count=1,
        canonical_url=f"https://{domain}/about",
        robots_directives=[],
        word_count=150,
    ))
    meta_repo.insert_metadata(PageSeoMetadata(
        audit_run_id=r2.id,
        page_id=p2_new.id,
        title="New Page",
        word_count=220,
    ))

    link_repo.insert_links_bulk([
        LinkRecord(
            audit_run_id=r2.id,
            source_page_id=p2_home.id,
            url=f"https://{domain}/about",
            raw_href="/about",
            is_internal=True,
        ),
        LinkRecord(
            audit_run_id=r2.id,
            source_page_id=p2_home.id,
            url=f"https://{domain}/new",
            raw_href="/new",
            is_internal=True,
        ),
    ])

    r2_issues = [
        IssueRecord(
            audit_run_id=r2.id,
            page_id=p2_about.id,
            code="meta_description_too_short",
            category="metadata",
            severity="warning",
            message="Meta description too short",
        ),
        IssueRecord(
            audit_run_id=r2.id,
            page_id=p2_new.id,
            code="broken_image",
            category="images",
            severity="critical",
            message="Image returned 404",
        ),
    ]
    for code, cat, sev, msg in curr_extra_issues or []:
        r2_issues.append(IssueRecord(
            audit_run_id=r2.id, page_id=p2_home.id, code=code, category=cat, severity=sev, message=msg
        ))
    issue_repo.create_issues_bulk(r2_issues)
    run_repo.update_status(r2.id, AuditStatus.COMPLETED)

    return r1.id, r2.id


def test_compare_same_mode_verified_ruleset_confirmed(tmp_path: Path) -> None:
    db = _create_db(tmp_path)
    r1_id, r2_id = _seed_two_runs(db)

    cmp_data = compare_audit_runs(db, r1_id, r2_id)
    sm = cmp_data["summary"]

    assert cmp_data["comparability"]["status"] == "comparable"
    assert cmp_data["comparability"]["is_fully_comparable"] is True
    assert cmp_data["health_score"]["is_comparable"] is True

    assert sm["new_pages"] == 1
    assert sm["removed_pages"] == 1
    assert sm["changed_pages"] == 1
    assert sm["unchanged_pages"] == 1
    assert sm["confirmed_fixed_issues"] == 1
    assert sm["confirmed_new_issues"] == 1
    assert sm["possibly_fixed_issues"] == 0
    assert sm["possibly_new_issues"] == 0
    assert sm["persistent_issues"] == 1


def test_compare_unverified_ruleset_marks_uncertain(tmp_path: Path) -> None:
    db = _create_db(tmp_path)
    r1_id, r2_id = _seed_two_runs(
        db,
        prev_config={"render_js": False},
        curr_config={"render_js": False},
    )
    cmp_data = compare_audit_runs(db, r1_id, r2_id)
    assert cmp_data["comparability"]["status"] == "unverified_ruleset"
    assert cmp_data["comparability"]["is_mode_compatible"] is True
    assert cmp_data["comparability"]["is_ruleset_compatible"] is False
    assert cmp_data["summary"]["confirmed_fixed_issues"] == 0
    assert cmp_data["summary"]["confirmed_new_issues"] == 0
    assert cmp_data["summary"]["possibly_fixed_issues"] == 1
    assert cmp_data["summary"]["possibly_new_issues"] == 1
    assert cmp_data["health_score"]["display_direction"] == "not_comparable"


def test_compare_transient_rule_always_uncertain(tmp_path: Path) -> None:
    db = _create_db(tmp_path)
    r1_id, r2_id = _seed_two_runs(
        db,
        prev_extra_issues=[("slow_response", "performance", "warning", "TTFB 2500ms")],
    )
    cmp_data = compare_audit_runs(db, r1_id, r2_id)
    slow_iss = next(i for i in cmp_data["issues"] if i["code"] == "slow_response")
    assert slow_iss["classification"] == "POSSIBLY_FIXED"
    assert slow_iss["is_uncertain"] is True
    assert "transient" in slow_iss["certainty_reason"].lower()


def test_compare_partial_js_rendering_flagged(tmp_path: Path) -> None:
    db = _create_db(tmp_path)
    r1_id, r2_id = _seed_two_runs(
        db,
        prev_config={"render_js": True, "ruleset_version": "test-v1"},
        curr_config={"render_js": True, "ruleset_version": "test-v1"},
        prev_render_artifact={"enabled": True, "rendered_pages": 1, "fallback_pages": 2},
        curr_render_artifact={"enabled": True, "rendered_pages": 3, "fallback_pages": 0},
    )
    cmp_data = compare_audit_runs(db, r1_id, r2_id)
    assert cmp_data["comparability"]["status"] == "partial_rendering"
    assert cmp_data["comparability"]["is_mode_compatible"] is False
    assert cmp_data["summary"]["possibly_fixed_issues"] == 1
    assert cmp_data["summary"]["possibly_new_issues"] == 1


def test_compare_mixed_ruleset_detected(tmp_path: Path) -> None:
    db = _create_db(tmp_path)
    r1_id, r2_id = _seed_two_runs(
        db,
        prev_config={"render_js": False, "ruleset_version": "test-v1"},
        curr_config={"render_js": False, "ruleset_version": "test-v1"},
        curr_extra_issues=[("title_duplicate_brand_suffix", "metadata", "warning", "Duplicate brand suffix")],
    )
    cmp_data = compare_audit_runs(db, r1_id, r2_id)
    assert cmp_data["comparability"]["status"] == "mixed_ruleset"
    assert cmp_data["comparability"]["is_ruleset_compatible"] is False
    dup_iss = next(i for i in cmp_data["issues"] if i["code"] == "title_duplicate_brand_suffix")
    assert dup_iss["classification"] == "POSSIBLY_NEW"


def test_compare_rejects_same_run_and_domain_mismatch(tmp_path: Path) -> None:
    db = _create_db(tmp_path)
    r1_id, _ = _seed_two_runs(db, domain="alpha.test")
    r3_id, _ = _seed_two_runs(db, domain="beta.test")

    with pytest.raises(ComparisonError) as same_exc:
        compare_audit_runs(db, r1_id, r1_id)
    assert same_exc.value.code == "SAME_AUDIT_RUN"

    with pytest.raises(ComparisonError) as dom_exc:
        compare_audit_runs(db, r1_id, r3_id)
    assert dom_exc.value.code == "DOMAIN_MISMATCH"


def test_export_comparison_json_csv_pdf(tmp_path: Path) -> None:
    db = _create_db(tmp_path)
    r1_id, r2_id = _seed_two_runs(
        db,
        prev_config={"render_js": False},
        curr_config={"render_js": True},
    )
    cmp_data = compare_audit_runs(db, r1_id, r2_id)

    json_path = export_comparison(cmp_data, "json", tmp_path / "out.json")
    loaded = json.loads(json_path.read_text(encoding="utf-8"))
    assert loaded["comparability"]["status"] == "cross_mode"
    assert loaded["summary"]["possibly_fixed_issues"] == 1

    csv_path = export_comparison(cmp_data, "csv", tmp_path / "out.csv")
    with csv_path.open("r", encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))
    assert rows[0][2] == "classification"
    assert rows[0][-1] == "certainty_reason"
    assert rows[1][0] == "meta"

    pdf_path = export_comparison(cmp_data, "pdf", tmp_path / "out.pdf")
    assert pdf_path.exists()
    assert pdf_path.read_bytes()[:4] == b"%PDF"


def test_desktop_bridge_compare_and_export(tmp_path: Path) -> None:
    db = _create_db(tmp_path)
    r1_id, r2_id = _seed_two_runs(db)

    emitted: list[dict] = []
    bridge = DesktopBridge()
    bridge.db = db
    bridge.emit_event = lambda ev: emitted.append(ev)  # type: ignore[method-assign]

    bridge.handle_command_line(json.dumps({
        "request_id": "req-cmp-1",
        "action": "compare_audit_runs",
        "previous_run_id": r1_id,
        "current_run_id": r2_id,
    }))
    assert emitted[-1]["type"] == "ack"
    assert emitted[-1]["action"] == "compare_audit_runs"
    assert emitted[-1]["data"]["comparability"]["status"] == "comparable"

    bridge.handle_command_line(json.dumps({
        "request_id": "req-exp-1",
        "action": "export_comparison",
        "previous_run_id": r1_id,
        "current_run_id": r2_id,
        "format": "json",
        "output_path": str(tmp_path / "bridge_cmp.json"),
    }))
    assert emitted[-1]["type"] == "ack"
    assert emitted[-1]["action"] == "export_comparison"
    assert Path(emitted[-1]["data"]["output_path"]).exists()


def test_real_sample_cross_mode_js_vs_static_readonly() -> None:
    db_path = Path(r"D:\SEO-Audit\data\seo_audit.db")
    if not db_path.exists():
        pytest.skip("Production D: database not available")
    db = DatabaseManager(str(db_path))
    js_id = "046d98f6-498d-4f84-924c-cf34cdfdc3cb"
    st_id = "3e37e949-0626-4e39-ade3-fe8fd5f3c3cf"
    try:
        cmp_data = compare_audit_runs(db, js_id, st_id)
    except ComparisonError as exc:
        pytest.skip(f"Sample benchmark runs unavailable: {exc}")

    assert cmp_data["comparability"]["status"] == "cross_mode"
    assert cmp_data["comparability"]["is_mode_compatible"] is False
    assert cmp_data["comparability"]["is_ruleset_compatible"] is False
    assert cmp_data["health_score"]["mode_compatible"] is False
    assert cmp_data["health_score"]["display_direction"] == "not_comparable"
    assert cmp_data["summary"]["confirmed_fixed_issues"] == 0
    assert cmp_data["summary"]["confirmed_new_issues"] == 0
    assert cmp_data["summary"]["possibly_fixed_issues"] == 49
    assert cmp_data["summary"]["possibly_new_issues"] == 61
    assert cmp_data["summary"]["changed_pages"] == 66


def test_real_sample_same_mode_js_runs_readonly() -> None:
    db_path = Path(r"D:\SEO-Audit\data\seo_audit.db")
    if not db_path.exists():
        pytest.skip("Production D: database not available")
    db = DatabaseManager(str(db_path))
    prev_id = "7f9a7792-9228-4607-868c-b97b25b82109"
    curr_id = "046d98f6-498d-4f84-924c-cf34cdfdc3cb"
    try:
        cmp_data = compare_audit_runs(db, prev_id, curr_id)
    except ComparisonError as exc:
        pytest.skip(f"Sample benchmark runs unavailable: {exc}")

    # 7f9a7792 had 10 rendered / 56 fallback vs 046d98f6 66 rendered / 0 fallback
    assert cmp_data["comparability"]["is_fully_comparable"] is False
    assert cmp_data["summary"]["confirmed_fixed_issues"] == 0
    assert cmp_data["summary"]["confirmed_new_issues"] == 0


def test_seo_fix_validation_rejects_incomplete_fixes(tmp_path: Path) -> None:
    """Changed value or vanished rule code must remain PERSISTENT if current state still violates SEO rules."""
    db = _create_db(tmp_path)
    proj = ProjectRepository(db).create_project(name="fixcheck.test", domain="fixcheck.test")
    run_repo = AuditRunRepository(db)
    page_repo = PageRepository(db)
    meta_repo = PageSeoMetadataRepository(db)
    issue_repo = IssueRepository(db)

    r1 = run_repo.create_audit_run(proj.id, "https://fixcheck.test/", {"render_js": False, "ruleset_version": "v1"})
    p1 = page_repo.insert_page(PageRecord(audit_run_id=r1.id, url="https://fixcheck.test/", final_url="https://fixcheck.test/", status_code=200))
    meta_repo.insert_metadata(PageSeoMetadata(
        audit_run_id=r1.id,
        page_id=p1.id,
        title="A" * 80,
        meta_description="Short",
        headings=[{"level": 1, "text": "H" * 85}],
        h1_count=1,
        canonical_url="",
        word_count=250,
    ))
    issue_repo.create_issues_bulk([
        IssueRecord(audit_run_id=r1.id, page_id=p1.id, code="h1_too_long", category="content", severity="warning", message="H1 85 chars"),
        IssueRecord(audit_run_id=r1.id, page_id=p1.id, code="canonical_missing", category="indexability", severity="warning", message="No canonical"),
        IssueRecord(audit_run_id=r1.id, page_id=p1.id, code="title_too_long", category="metadata", severity="warning", message="Title 80 chars"),
        IssueRecord(audit_run_id=r1.id, page_id=p1.id, code="meta_description_too_short", category="metadata", severity="warning", message="Meta 5 chars"),
    ])
    run_repo.update_status(r1.id, AuditStatus.COMPLETED)

    # Current run: all 4 issue codes "vanished", but only meta_description is ACTUALLY fixed!
    r2 = run_repo.create_audit_run(proj.id, "https://fixcheck.test/", {"render_js": False, "ruleset_version": "v1"})
    p2 = page_repo.insert_page(PageRecord(audit_run_id=r2.id, url="https://fixcheck.test/", final_url="https://fixcheck.test/", status_code=200))
    meta_repo.insert_metadata(PageSeoMetadata(
        audit_run_id=r2.id,
        page_id=p2.id,
        title="B" * 75,  # Changed, STILL too long (>60)
        meta_description="This is a completely valid, descriptive meta description that clearly satisfies the 70 to 160 character SEO requirement.",
        headings=[{"level": 1, "text": "X" * 92}],  # Changed, STILL too long (>70)
        h1_count=1,
        canonical_url="https://fixcheck.test/wrong-target",  # Added, WRONG target!
        word_count=260,
    ))
    run_repo.update_status(r2.id, AuditStatus.COMPLETED)

    cmp_data = compare_audit_runs(db, r1.id, r2.id)
    by_code = {i["code"]: i for i in cmp_data["issues"]}

    assert by_code["h1_too_long"]["classification"] == "PERSISTENT"
    assert by_code["h1_too_long"]["validation_status"] == "violated"
    assert "92 chars" in by_code["h1_too_long"]["certainty_reason"]

    assert by_code["canonical_missing"]["classification"] == "PERSISTENT"
    assert by_code["canonical_missing"]["validation_status"] == "violated"
    assert "wrong-target" in by_code["canonical_missing"]["certainty_reason"]

    assert by_code["title_too_long"]["classification"] == "PERSISTENT"
    assert by_code["title_too_long"]["validation_status"] == "violated"

    assert by_code["meta_description_too_short"]["classification"] == "VERIFIED_FIXED"
    assert by_code["meta_description_too_short"]["validation_status"] == "satisfied"
    assert cmp_data["summary"]["verified_fixed_issues"] == 1
    assert cmp_data["summary"]["reclassified_persistent_issues"] == 3
    assert by_code["meta_description_too_short"]["previous_url"] == "https://fixcheck.test/"
    assert by_code["meta_description_too_short"]["current_url"] == "https://fixcheck.test/"
    assert by_code["meta_description_too_short"]["rule_threshold"] != ""
