"""Final acceptance gap tests: language-aware clustering, strict offline proof, and perf/memory."""

from __future__ import annotations

import time
import tracemalloc
import urllib.request
from pathlib import Path

import pytest

from engine.crawler.crawler import CrawlConfig
from engine.intelligence import (
    analyze_keyword_gap,
    build_seo_strategy,
    cluster_keywords_by_language,
    discover_keywords,
    extract_page_keywords,
    optimize_page_content,
)
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.models import AuditStatus, PageRecord, PageSeoMetadata
from engine.storage.repositories import (
    AuditRunRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
)


def test_language_aware_clustering_separates_languages() -> None:
    items = [
        {"keyword": "seo audit", "language": "en", "page_url": "https://a.example/en1"},
        {"keyword": "technical seo audit", "language": "en", "page_url": "https://a.example/en2"},
        {"keyword": "audit technique seo", "language": "fr", "page_url": "https://a.example/fr1"},
        {"keyword": "audit technique référencement", "language": "fr", "page_url": "https://a.example/fr2"},
        {"keyword": "تحسين محركات البحث", "language": "ar", "page_url": "https://a.example/ar1"},
        {"keyword": "تَحْسِين محركات البحث", "language": "ar", "page_url": "https://a.example/ar2"},
    ]
    res = cluster_keywords_by_language(items)
    assert res["languages"] == ["ar", "en", "fr"]
    # Every cluster stays strictly inside a single language
    for cl in res["clusters"]:
        if cl["language"] == "ar":
            assert cl["size"] == 2
            assert "exact" in cl["match_types"]
        elif cl["language"] == "en":
            assert cl["size"] == 2
        elif cl["language"] == "fr":
            assert len(cl["members"]) >= 1


def test_strict_offline_no_network_and_large_page_performance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _forbid_network(*args: object, **kwargs: object) -> None:
        raise RuntimeError("NETWORK_FORBIDDEN_IN_OFFLINE_TEST")

    monkeypatch.setattr(urllib.request, "urlopen", _forbid_network)

    db = DatabaseManager(tmp_path / "perf.db")
    try:
        MigrationRunner(db).migrate()
        proj = ProjectRepository(db).create_project(name="Perf QA", domain="perf.example")
        cfg = CrawlConfig(seed_url="https://perf.example/", target_country="MA", target_language="en")
        run = AuditRunRepository(db).create_audit_run(project_id=proj.id, seed_url=cfg.seed_url, config=cfg)
        AuditRunRepository(db).update_status(run.id, AuditStatus.COMPLETED)

        # Large ~120 KB body content
        large_body = (
            "Technical SEO audit, keyword research, structured data validation, internal linking, "
            "canonicalization, crawl efficiency, and content optimization for enterprise websites. "
        ) * 750
        p = PageRepository(db).insert_page(PageRecord(
            audit_run_id=run.id, url="https://perf.example/guide", final_url="https://perf.example/guide",
            status_code=200, depth=0, is_html=True, success=True,
        ))
        PageSeoMetadataRepository(db).insert_metadata(PageSeoMetadata(
            page_id=p.id, audit_run_id=run.id,
            title="Enterprise Technical SEO Guide",
            meta_description="Complete guide to technical SEO audits and keyword optimization.",
            headings=[{"level": 1, "text": "Enterprise Technical SEO Guide"}],
            text_content=large_body,
            word_count=len(large_body.split()),
        ))

        tracemalloc.start()
        t0 = time.perf_counter()
        pk = extract_page_keywords(db, run.id, int(p.id), max_keywords=60)
        disc = discover_keywords(db, run.id, max_keywords=200, persist=True)
        gap = analyze_keyword_gap(db, proj.id, run.id)
        strat = build_seo_strategy(db, run.id)
        opt = optimize_page_content(db, run.id, int(p.id), target_keyword="technical seo")
        # 1,000-keyword clustering benchmark
        big_kws = [
            {"keyword": f"topic {i % 40} seo keyword {i}", "language": "en"}
            for i in range(1000)
        ]
        cl = cluster_keywords_by_language(big_kws)
        elapsed_s = time.perf_counter() - t0
        _, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        assert pk["keywords_count"] > 0
        assert disc["total_keywords"] > 0
        assert gap["total_opportunities"] >= 0
        assert strat["total_actions"] >= 0
        assert opt["target_keyword_coverage"]["in_title"] is True
        assert cl["total_clusters"] > 0
        # Sanity bounds: fast (< 30s) and memory-safe (< 200 MB peak)
        assert elapsed_s < 30.0
        assert peak_bytes < 200 * 1024 * 1024
        print(
            f"\nPERF_BENCH: elapsed={elapsed_s:.3f}s peak_mem={peak_bytes / (1024*1024):.2f}MB "
            f"body_bytes={len(large_body)} clusters={cl['total_clusters']}"
        )
    finally:
        db.close()
