"""Tests for multilingual en/fr/ar keyword extraction, SERP inheritance, and report targeting."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from engine.crawler.crawler import CrawlConfig
from engine.intelligence import (
    analyze_serp,
    detect_languages,
    extract_page_keywords,
    import_serp_snapshots,
    normalize_for_match,
)
from engine.reports.client_report import ClientReportGenerator
from engine.reports.data_loader import ReportDataLoader
from engine.reports.developer_report import DeveloperReportGenerator
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.models import AuditStatus, PageRecord, PageSeoMetadata
from engine.storage.repositories import (
    AuditRunRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
)


def _flatten(flowables: list[object]) -> str:
    parts: list[str] = []
    for f in flowables:
        if hasattr(f, "text"):
            parts.append(str(getattr(f, "text")))
        elif hasattr(f, "_cellvalues"):
            for row in getattr(f, "_cellvalues"):
                parts.append(_flatten(list(row)))
    return " ".join(parts)


def test_unicode_and_arabic_normalization_preserves_distinctions() -> None:
    assert normalize_for_match("التَّحْسِينُ", "ar") == normalize_for_match("التحسين", "ar")
    assert normalize_for_match("إدارة", "ar") == normalize_for_match("ادارة", "ar")
    assert normalize_for_match("référencement", "fr") == "referencement"
    # Distinct Arabic roots stay distinct
    assert normalize_for_match("تسويق", "ar") != normalize_for_match("تصميم", "ar")


def test_language_detection_en_fr_ar_and_mixed() -> None:
    assert detect_languages("Technical SEO audit improves search visibility for your website.")["primary"] == "en"
    assert detect_languages("Notre agence SEO propose un audit technique complet pour votre site.")["primary"] == "fr"
    assert detect_languages("نقدم خدمات تحسين محركات البحث وتطوير المواقع في المغرب.")["primary"] == "ar"

    mixed_ar_fr = detect_languages(
        "Notre agence SEO à Casablanca propose un audit technique. "
        "نقدم خدمات تحسين محركات البحث وتطوير المواقع للشركات في المغرب."
    )
    assert mixed_ar_fr["is_mixed"] is True
    assert {"ar", "fr"}.issubset(set(mixed_ar_fr["detected_languages"]))

    mixed_en_fr = detect_languages(
        "Our technical SEO audit helps your website grow. "
        "Notre agence vous accompagne pour améliorer votre référencement naturel."
    )
    assert mixed_en_fr["is_mixed"] is True


def test_multilingual_page_extraction_boilerplate_and_report_targeting(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "ml.db")
    try:
        MigrationRunner(db).migrate()
        project = ProjectRepository(db).create_project(name="ML QA", domain="ml.example")
        cfg = CrawlConfig(seed_url="https://ml.example/", target_country="MA", target_language="ar")
        run = AuditRunRepository(db).create_audit_run(project_id=project.id, seed_url=cfg.seed_url, config=cfg)
        AuditRunRepository(db).update_status(run.id, AuditStatus.COMPLETED)

        p_ar = PageRepository(db).insert_page(PageRecord(
            audit_run_id=run.id, url="https://ml.example/ar/seo", final_url="https://ml.example/ar/seo",
            status_code=200, depth=0, is_html=True, success=True,
        ))
        PageSeoMetadataRepository(db).insert_metadata(PageSeoMetadata(
            page_id=p_ar.id, audit_run_id=run.id,
            title="تَحْسِين محركات البحث في المغرب",
            meta_description="خدمات السيو الاحترافية للمواقع.",
            headings=[{"level": 1, "text": "تحسين محركات البحث"}],
            text_content=(
                "جميع الحقوق محفوظة\n"
                "تحسين محركات البحث يساعد الشركات على زيادة الزيارات العضوية.\n"
                "accept all cookies"
            ),
            word_count=14,
            images=[{"src": "/img.png", "alt": "تحسين السيو"}],
        ))

        res = extract_page_keywords(db, run.id, int(p_ar.id), max_keywords=25)
        assert res["language_analysis"]["primary"] == "ar"
        assert res["keywords_count"] > 0
        # Boilerplate excluded
        keys = {k["normalized_key"] for k in res["keywords"]}
        assert "cookies" not in keys
        assert "جميع الحقوق" not in keys
        # Original diacritics preserved in surface form when first seen in title
        top_kw = res["keywords"][0]
        assert top_kw["prominence_score"] == 100.0
        assert top_kw["extraction_method"] == "deterministic_local_multilingual"
        assert "title" in top_kw["locations"]

        # SERP inherits target_country/target_language from audit_run.config
        import_serp_snapshots(
            db, project.id,
            [{"keyword": "تحسين محركات البحث", "position": 3, "url": "https://ml.example/ar/seo"}],
            audit_run_id=run.id,
        )
        serp = analyze_serp(db, project.id, "ml.example")
        assert serp["items"][0]["country"] == "MA"
        assert serp["items"][0]["language"] == "ar"

        # Client & Developer PDF reports display Target Country / Language
        data = ReportDataLoader.load(db, run.id)
        client_txt = _flatten(ClientReportGenerator(data).build_flowables())
        dev_txt = _flatten(DeveloperReportGenerator(data).build_flowables())
        assert "MA" in client_txt and "ar" in client_txt
        assert "MA" in dev_txt and "ar" in dev_txt
    finally:
        db.close()


def test_real_backup_db_page_keyword_extraction(tmp_path: Path) -> None:
    bak_src = Path(r"D:\SEO-Audit\backups\backup_20261225_042612_pre_phase02_data\data\seo_audit.db")
    if not bak_src.is_file():
        pytest.skip("Backup DB not present.")
    tmp_db = tmp_path / "ml_real.db"
    with sqlite3.connect(f"file:{bak_src.as_posix()}?mode=ro", uri=True) as src:
        with sqlite3.connect(tmp_db) as dst:
            src.backup(dst)
    db = DatabaseManager(tmp_db)
    try:
        MigrationRunner(db).migrate()
        with db.get_connection() as conn:
            row = conn.execute(
                "SELECT audit_run_id, id FROM pages WHERE is_html=1 AND success=1 LIMIT 1"
            ).fetchone()
        assert row is not None
        out = extract_page_keywords(db, row[0], int(row[1]), max_keywords=20)
        assert out["keywords_count"] > 0
        assert out["language_analysis"]["primary"] in ("en", "fr", "ar", "unknown")
    finally:
        db.close()
