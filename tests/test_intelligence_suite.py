"""Comprehensive tests for SEO Intelligence Suite (Phases 06-14) and Country/Language Targeting."""

from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from engine.crawler.crawler import CrawlConfig
from engine.intelligence import (
    add_competitor,
    analyze_backlinks,
    analyze_competitors,
    analyze_keyword_gap,
    analyze_serp,
    build_seo_strategy,
    check_ollama_status,
    compute_organic_visibility,
    discover_keywords,
    export_keywords,
    import_backlinks,
    import_keyword_metrics,
    import_serp_snapshots,
    list_competitors,
    list_keywords,
    optimize_page_content,
)
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.models import AuditStatus, IssueRecord, PageRecord, PageSeoMetadata
from engine.storage.repositories import (
    AuditRunRepository,
    IssueRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
)


def _setup_sample_db(tmp_path: Path) -> tuple[DatabaseManager, str, str, int]:
    db = DatabaseManager(tmp_path / "intel.db")
    MigrationRunner(db).migrate()
    project = ProjectRepository(db).create_project(name="Acme SEO", domain="acme.example")
    cfg = CrawlConfig(
        seed_url="https://acme.example/",
        target_country="ma",
        target_language="FR",
    )
    assert cfg.target_country == "MA"
    assert cfg.target_language == "fr"
    run = AuditRunRepository(db).create_audit_run(project_id=project.id, seed_url=cfg.seed_url, config=cfg)
    AuditRunRepository(db).update_status(run.id, AuditStatus.COMPLETED)

    p_repo = PageRepository(db)
    m_repo = PageSeoMetadataRepository(db)
    p1 = p_repo.insert_page(PageRecord(
        audit_run_id=run.id, url="https://acme.example/", final_url="https://acme.example/",
        status_code=200, depth=0, is_html=True, success=True,
    ))
    p2 = p_repo.insert_page(PageRecord(
        audit_run_id=run.id, url="https://acme.example/services-seo", final_url="https://acme.example/services-seo",
        status_code=200, depth=1, is_html=True, success=True,
    ))
    m_repo.insert_metadata(PageSeoMetadata(
        page_id=p1.id, audit_run_id=run.id,
        title="Agence SEO Casablanca | Audit Technique",
        meta_description="Services audit SEO technique et optimisation site web au Maroc.",
        headings=[{"level": 1, "text": "Agence SEO Casablanca"}],
        text_content="Agence SEO Casablanca spécialisée en audit technique, stratégie de contenu et optimisation SEO.",
        word_count=15,
        images_count=2,
        images_missing_alt_count=1,
    ))
    m_repo.insert_metadata(PageSeoMetadata(
        page_id=p2.id, audit_run_id=run.id,
        title="Agence SEO Casablanca | Services SEO",
        meta_description="Découvrez nos services SEO pour entreprises au Maroc.",
        headings=[{"level": 1, "text": "Agence SEO Casablanca"}],
        text_content="Services SEO complets pour améliorer votre visibilité organique au Maroc.",
        word_count=11,
    ))
    IssueRepository(db).replace_issues(
        run.id,
        [IssueRecord(
            audit_run_id=run.id, page_id=p1.id, code="thin_content",
            category="content", severity="warning",
            message="Page has only 15 words.", details={"url": p1.url},
        )],
        allow_replace_completed=True,
    )
    return db, project.id, run.id, int(p1.id)


def test_crawl_config_country_language_validation() -> None:
    cfg = CrawlConfig(seed_url="https://example.com", target_country="us", target_language="EN")
    assert cfg.target_country == "US"
    assert cfg.target_language == "en"
    with pytest.raises(ValueError, match="target_country"):
        CrawlConfig(seed_url="https://example.com", target_country="USA")
    with pytest.raises(ValueError, match="target_language"):
        CrawlConfig(seed_url="https://example.com", target_language="english")


def test_schema_v5_and_full_intelligence_pipeline(tmp_path: Path) -> None:
    db, project_id, run_id, p1_id = _setup_sample_db(tmp_path)
    try:
        # Phase 06: Keyword discovery
        disc = discover_keywords(
            db, run_id, seed_keywords=["agence seo casablanca", "nonexistent seed keyword"], persist=True,
        )
        assert disc["country"] == "MA"
        assert disc["language"] == "fr"
        assert disc["total_keywords"] > 0
        assert disc["cannibalized_count"] >= 1
        assert disc["missing_seed_count"] == 1

        # Default metrics MUST be unavailable (never fabricated)
        listed = list_keywords(db, run_id, limit=50)
        assert listed["total"] > 0
        assert all(it["metrics"]["availability_status"] == "unavailable" for it in listed["items"])
        assert all(it["metrics"]["search_volume"] is None for it in listed["items"])

        # Phase 06 exports: CSV, JSON, XLSX
        csv_p = export_keywords(db, run_id, "csv", tmp_path / "kw.csv")
        json_p = export_keywords(db, run_id, "json", tmp_path / "kw.json")
        xlsx_p = export_keywords(db, run_id, "xlsx", tmp_path / "kw.xlsx")
        assert csv_p.stat().st_size > 50
        assert json.loads(json_p.read_text(encoding="utf-8"))["total"] == listed["total"]
        assert zipfile.is_zipfile(xlsx_p)

        # Phase 07: Import external keyword metrics with explicit provenance
        imp = import_keyword_metrics(
            db, run_id,
            [{"keyword": "agence seo casablanca", "search_volume": 1200, "keyword_difficulty": 42, "cpc": 1.8}],
            source="imported_csv_test", country="MA", language="fr",
        )
        assert imp["imported_metrics"] == 1

        # Phase 08: SERP defaults to unavailable before import
        assert analyze_serp(db, project_id, "acme.example")["availability_status"] == "unavailable"
        import_serp_snapshots(db, project_id, [
            {"keyword": "agence seo casablanca", "position": 2, "url": "https://acme.example/", "title": "Acme", "serp_features": ["local_pack"]},
            {"keyword": "agence seo casablanca", "position": 1, "url": "https://rival.example/", "title": "Rival"},
        ], audit_run_id=run_id)
        serp = analyze_serp(db, project_id, "acme.example")
        assert serp["availability_status"] == "observed_or_imported"
        assert serp["target_rankings_count"] == 1
        assert serp["serp_features"]["local_pack"] == 1
        assert serp["competing_domains"][0]["domain"] == "rival.example"

        # Phase 09: Organic visibility & traffic estimate (only when rank + volume exist)
        vis = compute_organic_visibility(db, run_id, "acme.example")
        assert vis["traffic_availability_status"] == "local_estimate"
        assert vis["estimated_monthly_traffic"] == 180.0  # 1200 * 0.15 (pos 2)
        assert vis["ranking_distribution"]["top_3"] == 1

        # Phase 10 & 11: Competitors & Keyword Gap
        add_competitor(db, project_id, "https://www.rival.example")
        assert len(list_competitors(db, project_id)) == 1
        comp = analyze_competitors(db, project_id, run_id)
        assert comp["competitors_count"] == 1
        gap = analyze_keyword_gap(db, project_id, run_id)
        assert gap["by_type"].get("cannibalization", 0) >= 1
        assert gap["by_type"].get("missing_seed_coverage", 0) == 1

        # Phase 12: Backlinks default unavailable, never confuse internal links
        assert analyze_backlinks(db, project_id)["availability_status"] == "unavailable"
        import_backlinks(db, project_id, [
            {"source_url": "https://blog.example/post", "target_url": "https://acme.example/", "anchor_text": "acme seo", "is_nofollow": False},
            {"source_url": "https://news.example/article", "target_url": "https://acme.example/", "anchor_text": "seo agency", "is_nofollow": True},
        ])
        bl = analyze_backlinks(db, project_id)
        assert bl["availability_status"] == "imported_dataset"
        assert bl["total_backlinks"] == 2
        assert bl["referring_domains_count"] == 2
        assert bl["follow_count"] == 1
        assert bl["nofollow_count"] == 1

        # Phase 13: SEO Strategy Engine traceable to real findings
        strat = build_seo_strategy(db, run_id)
        assert strat["total_actions"] >= 2
        assert any("thin_content" in a["finding"] for a in strat["actions"])

        # Phase 14: Page & Content Optimization (never modifies crawled content)
        opt = optimize_page_content(db, run_id, p1_id, target_keyword="agence seo casablanca")
        assert opt["target_keyword_coverage"]["in_title"] is True
        assert opt["target_keyword_coverage"]["in_h1"] is True
        assert opt["existing_content"]["images_missing_alt_count"] == 1
        assert any("alt text" in r.lower() for r in opt["recommendations"])

        # Optional Ollama status check never raises
        ol = check_ollama_status(timeout=0.5)
        assert "available" in ol
    finally:
        db.close()


def test_real_backup_db_v5_upgrade_and_keyword_discovery(tmp_path: Path) -> None:
    """Copy backup DB into tmp_path, migrate v4->v5, verify old data preserved & keywords extracted."""
    bak_src = Path(r"D:\SEO-Audit\backups\backup_20261225_042612_pre_phase02_data\data\seo_audit.db")
    if not bak_src.is_file():
        pytest.skip("Backup DB not present on this machine.")
    tmp_db = tmp_path / "copy_seo_audit.db"
    with sqlite3.connect(f"file:{bak_src.as_posix()}?mode=ro", uri=True) as src:
        with sqlite3.connect(tmp_db) as dst:
            src.backup(dst)

    db = DatabaseManager(tmp_db)
    try:
        MigrationRunner(db).migrate()
        with db.get_connection() as conn:
            ic = conn.execute("PRAGMA integrity_check").fetchone()[0]
            pages_cnt = conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0]
            latest_run = conn.execute(
                "SELECT id FROM audit_runs WHERE status='completed' ORDER BY started_at DESC LIMIT 1"
            ).fetchone()[0]
        assert ic == "ok"
        assert pages_cnt == 407

        res = discover_keywords(db, latest_run, max_keywords=50, persist=True)
        assert res["pages_analyzed"] > 0
        assert res["total_keywords"] > 0
        assert all(i["metrics"]["availability_status"] == "unavailable" for i in res["items"])
        strat = build_seo_strategy(db, latest_run)
        assert strat["total_actions"] > 0
    finally:
        db.close()
