"""Comprehensive test suite for SEO TOP AUDIT v2 Pro Suite modules."""

from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from engine.automation.notifications import build_audit_summary_text
from engine.automation.scheduler import CrawlScheduler
from engine.crawler.crawler import CrawlConfig
from engine.crawler.custom_extraction import ExtractionRule, extract_from_pages, run_extraction_rule
from engine.export.looker_export import export_looker_dataset
from engine.export.sitemap_generator import generate_xml_sitemap
from engine.integrations.ai_providers import generate_ai_response, list_provider_statuses
from engine.integrations.google_connectors import (
    fetch_ga4_page_metrics,
    fetch_search_console_performance,
    get_google_connection_status,
)
from engine.integrations.settings_store import SettingsStore
from engine.intelligence.near_duplicate import (
    compute_simhash,
    find_near_duplicate_pairs,
    hamming_distance,
)
from engine.intelligence.segmentation import SegmentRule, auto_detect_segments, compute_segmentation_report
from engine.intelligence.semantic_clustering import cluster_pages_semantically
from engine.intelligence.spelling_grammar import check_text_local
from engine.mcp_server import SeoMcpServer
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.models import AuditRun, IssueRecord, PageRecord, PageSeoMetadata, Project
from engine.storage.repositories import (
    AuditRunRepository,
    IssueRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
)


def _create_seeded_db(tmp_path: Path) -> tuple[DatabaseManager, str]:
    db = DatabaseManager(str(tmp_path / "test_v2.db"))
    MigrationRunner(db).migrate()

    proj = ProjectRepository(db).create_project("Demo", "https://example.com")
    run = AuditRunRepository(db).create_audit_run(
        proj.id,
        "https://example.com",
        {"max_pages": 100},
    )
    page_repo = PageRepository(db)
    meta_repo = PageSeoMetadataRepository(db)
    issue_repo = IssueRepository(db)

    p1 = page_repo.insert_page(
        PageRecord(
            audit_run_id=run.id,
            url="https://example.com/",
            final_url="https://example.com/",
            status_code=200,
            depth=0,
            content_type="text/html",
            response_time_ms=120.0,
        )
    )
    p2 = page_repo.insert_page(
        PageRecord(
            audit_run_id=run.id,
            url="https://example.com/blog/seo-guide",
            final_url="https://example.com/blog/seo-guide",
            status_code=200,
            depth=1,
            content_type="text/html",
            response_time_ms=180.0,
        )
    )
    p3 = page_repo.insert_page(
        PageRecord(
            audit_run_id=run.id,
            url="https://example.com/private-noindex",
            final_url="https://example.com/private-noindex",
            status_code=200,
            depth=1,
            content_type="text/html",
            response_time_ms=100.0,
        )
    )

    meta_repo.insert_metadata(
        PageSeoMetadata(
            page_id=p1.id,
            audit_run_id=run.id,
            title="Example Home Page",
            meta_description="Welcome to example technical SEO homepage",
            headings=[{"level": "h1", "text": "Technical SEO Services"}],
            h1_count=1,
            word_count=200,
            canonical_url="https://example.com/",
            meta_robots="index, follow",
            text_content="technical seo services homepage crawling indexing",
        )
    )
    meta_repo.insert_metadata(
        PageSeoMetadata(
            page_id=p2.id,
            audit_run_id=run.id,
            title="Complete SEO Guide",
            meta_description="Learn technical SEO crawling, indexing and sitemaps",
            headings=[{"level": "h1", "text": "Complete Technical SEO Guide"}],
            h1_count=1,
            word_count=850,
            canonical_url="https://example.com/blog/seo-guide",
            meta_robots="index, follow",
            text_content="learn technical seo crawling indexing and xml sitemaps guide",
        )
    )
    meta_repo.insert_metadata(
        PageSeoMetadata(
            page_id=p3.id,
            audit_run_id=run.id,
            title="Private Admin",
            meta_description="Internal page",
            headings=[{"level": "h1", "text": "Admin"}],
            h1_count=1,
            word_count=50,
            canonical_url="https://example.com/private-noindex",
            meta_robots="noindex, nofollow",
            text_content="private internal admin panel",
        )
    )
    issue_repo.create_issue(
        run.id,
        "title_too_long",
        "content",
        "warning",
        "Title slightly long",
        page_id=p2.id,
    )
    return db, run.id


def test_xml_sitemap_generator_and_index_split(tmp_path: Path) -> None:
    db, run_id = _create_seeded_db(tmp_path)
    try:
        res = generate_xml_sitemap(db, run_id, output_dir=tmp_path / "out")
        assert res.url_count == 2  # excludes noindex page
        assert res.skipped_count >= 1
        assert not res.is_index
        xml_text = Path(res.primary_file).read_text(encoding="utf-8")
        assert "<urlset" in xml_text
        assert "https://example.com/blog/seo-guide" in xml_text
        assert "private-noindex" not in xml_text

        # Test auto-split sitemapindex
        res_idx = generate_xml_sitemap(db, run_id, output_dir=tmp_path / "out2", max_urls_per_file=1)
        assert res_idx.is_index
        assert len(res_idx.files) == 3  # 2 parts + 1 index
        idx_xml = Path(res_idx.primary_file).read_text(encoding="utf-8")
        assert "<sitemapindex" in idx_xml
    finally:
        db.close()


def test_near_duplicate_simhash() -> None:
    txt_a = "technical seo audit tool crawls pages links headings images metadata sitemaps and canonical tags fast"
    txt_b = "technical seo audit tool crawls pages links headings images metadata sitemaps and canonical tags cleanly"
    txt_c = "fresh homemade italian pasta recipe with basil tomatoes olive oil garlic and parmesan cheese"

    fp_a = compute_simhash(txt_a)
    fp_b = compute_simhash(txt_b)
    fp_c = compute_simhash(txt_c)
    assert hamming_distance(fp_a, fp_b) < hamming_distance(fp_a, fp_c)

    res = find_near_duplicate_pairs(
        [
            {"url": "https://a.test/1", "text": txt_a},
            {"url": "https://a.test/2", "text": txt_b},
            {"url": "https://a.test/3", "text": txt_c},
        ],
        min_similarity=75.0,
        min_words=8,
    )
    assert res["pair_count"] >= 1
    assert res["pairs"][0]["url_a"] == "https://a.test/1"
    assert res["pairs"][0]["url_b"] == "https://a.test/2"


def test_custom_extraction_regex_css_xpath() -> None:
    html = '<html><body><div class="price">$49.99</div><a id="cta" href="/buy">Buy Now</a></body></html>'
    r_regex = run_extraction_rule(html, ExtractionRule("Price", "regex", r"\$\d+\.\d{2}"))
    assert r_regex["values"] == ["$49.99"]

    r_css = run_extraction_rule(html, ExtractionRule("PriceCSS", "css", "div.price"))
    assert "$49.99" in r_css["values"]

    r_xpath = run_extraction_rule(html, ExtractionRule("LinkHref", "xpath", "//a[@id='cta']/@href"))
    assert "/buy" in r_xpath["values"]

    batch = extract_from_pages(
        [{"url": "https://x.test", "html": html}],
        [{"name": "HasBuy", "extractor_type": "contains", "expression": "Buy Now"}],
    )
    assert batch["pages_scanned"] == 1
    assert batch["rows"][0]["results"][0]["match_count"] == 1


def test_segmentation_and_semantic_clustering(tmp_path: Path) -> None:
    db, run_id = _create_seeded_db(tmp_path)
    try:
        auto_rules = auto_detect_segments(["https://example.com/", "https://example.com/blog/a", "https://example.com/blog/b"])
        assert len(auto_rules) >= 2
        assert SegmentRule("Blog", "/blog/", "prefix").matches("https://example.com/blog/a")

        seg_res = compute_segmentation_report(db, run_id)
        assert seg_res["total_pages"] == 3
        assert seg_res["segment_count"] >= 2

        clus = cluster_pages_semantically(
            [
                {"url": "https://x.test/1", "text": "python web crawler indexing sitemap canonical robots"},
                {"url": "https://x.test/2", "text": "web crawler sitemap robots indexing optimization guide"},
                {"url": "https://x.test/3", "text": "chocolate cake baking flour sugar oven butter recipe"},
            ],
            min_similarity=0.3,
        )
        assert clus["pages_analyzed"] == 3
        assert clus["pair_count"] >= 1
    finally:
        db.close()


def test_spelling_grammar_local() -> None:
    issues = check_text_local("This is teh best best tool  ever.Next sentence here.")
    types = {i["type"] for i in issues}
    assert "spelling" in types
    assert "repeated_word" in types
    assert "spacing" in types
    assert "punctuation" in types


def test_looker_export(tmp_path: Path) -> None:
    db, run_id = _create_seeded_db(tmp_path)
    try:
        csv_res = export_looker_dataset(db, run_id, fmt="csv", output_dir=tmp_path)
        assert csv_res["row_count"] == 3
        assert Path(csv_res["file_path"]).exists()

        json_res = export_looker_dataset(db, run_id, fmt="json", output_dir=tmp_path)
        parsed = json.loads(Path(json_res["file_path"]).read_text(encoding="utf-8"))
        assert len(parsed) == 3
    finally:
        db.close()


def test_scheduler_and_notifications(tmp_path: Path) -> None:
    sched = CrawlScheduler(store_path=tmp_path / "sched.json")
    item = sched.add_schedule(url="https://example.com", frequency="daily")
    assert len(sched.list_schedules()) == 1
    future = datetime.now(timezone.utc) + timedelta(days=2)
    assert len(sched.get_due_schedules(now=future)) == 1
    sched.mark_executed(item["id"], status="completed")
    assert sched.list_schedules()[0]["last_status"] == "completed"
    assert sched.remove_schedule(item["id"]) is True
    assert len(sched.list_schedules()) == 0

    text = build_audit_summary_text({"target_url": "https://example.com", "health_score": 92.5, "pages_crawled": 10})
    assert "92.5%" in text


def test_settings_store_ai_and_google_optional(tmp_path: Path) -> None:
    store = SettingsStore(path=tmp_path / "settings.json")
    store.update({
        "ai": {"provider": "openai", "openai_api_key": "sk-secret1234"},
        "google": {"connected_email": "me@gmail.com", "oauth_access_token": "ya29-abcd5678", "ga4_property_id": "999"},
    })
    masked = store.load_masked()
    assert masked["ai"]["openai_api_key"] == "***1234"
    assert masked["ai"]["openai_api_key_set"] is True

    # Saving masked value must NOT erase real secret
    store.update({"ai": {"openai_api_key": "***1234", "provider": "ollama"}})
    raw = store.load_raw()
    assert raw["ai"]["openai_api_key"] == "sk-secret1234"

    # Unconfigured provider returns honest error
    res = generate_ai_response("hello", {}, provider="anthropic")
    assert res["ok"] is False

    # Status helpers
    ai_st = list_provider_statuses(raw["ai"])
    assert ai_st["providers"]["openai"]["configured"] is True
    g_st = get_google_connection_status(raw["google"])
    assert g_st["connected"] is True
    assert g_st["ga4"]["ready"] is True

    # Disconnecting Google keeps offline mode clean
    store.disconnect_google()
    g_after = get_google_connection_status(store.load_raw()["google"])
    assert g_after["connected"] is False
    assert fetch_search_console_performance({}, start_date="2026-01-01", end_date="2026-01-02")["ok"] is False
    assert fetch_ga4_page_metrics({})["ok"] is False


def test_mcp_server_and_crawl_config_auth(tmp_path: Path) -> None:
    cfg = CrawlConfig(
        seed_url="https://example.com",
        auth_username="admin",
        auth_password="secret",
        cookies="session=abc",
        custom_headers={"X-Custom": "1"},
        list_mode_urls=["https://example.com/a"],
    )
    assert cfg.auth_username == "admin"
    assert cfg.custom_headers["X-Custom"] == "1"

    db, run_id = _create_seeded_db(tmp_path)
    try:
        mcp = SeoMcpServer(db)
        init_resp = mcp.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert init_resp and init_resp["result"]["serverInfo"]["version"] == "2.0.0"

        list_resp = mcp.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tool_names = {t["name"] for t in list_resp["result"]["tools"]}
        assert "generate_sitemap" in tool_names
        assert "detect_near_duplicates" in tool_names
        assert "segment_audit" in tool_names

        call_resp = mcp.handle_request({
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "list_audits", "arguments": {}},
        })
        assert call_resp["result"]["isError"] is False
        audits = json.loads(call_resp["result"]["content"][0]["text"])
        assert audits[0]["id"] == run_id
    finally:
        db.close()
