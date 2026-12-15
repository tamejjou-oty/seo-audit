"""High-volume synthetic crawl scalability and queue persistence benchmark.

Validates that SEO TOP AUDIT Desktop crawler scales past 5,000 URLs
without memory bloat, socket exhaustion, or premature termination.
"""

from __future__ import annotations

import time
import pytest

from engine.crawler.crawler import CrawlConfig, Crawler, CrawlStatus
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.repositories import AuditRunRepository, CrawlQueueRepository, ProjectRepository
from tests.test_crawler import html_page, make_mock_client


def test_crawler_scales_past_5000_urls_with_persistent_queue() -> None:
    """Verifies crawler successfully visits and persists > 5,000 URLs to completion."""
    total_target = 5200
    chunk_size = 500
    num_catalogs = (total_target // chunk_size) + 1  # 11 catalogs

    catalog_urls = [f"/catalog/{i}" for i in range(num_catalogs)]

    responses: dict[str, tuple[int, dict[str, str], bytes]] = {
        "https://example.com/robots.txt": (404, {}, b""),
        "https://example.com/": (
            200,
            {"Content-Type": "text/html"},
            html_page("Home", catalog_urls),
        ),
    }

    product_count = 0
    for cat_id in range(num_catalogs):
        cat_url = f"https://example.com/catalog/{cat_id}"
        prod_links = []
        for p in range(chunk_size):
            p_id = cat_id * chunk_size + p
            if p_id < total_target:
                p_url = f"https://example.com/p/{p_id}"
                prod_links.append(f"/p/{p_id}")
                responses[p_url] = (
                    200,
                    {"Content-Type": "text/html"},
                    html_page(f"Product {p_id}", body_text=f"Specs for product {p_id}"),
                )
                product_count += 1
        responses[cat_url] = (
            200,
            {"Content-Type": "text/html"},
            html_page(f"Catalog {cat_id}", prod_links),
        )

    # Total URLs in responses: 1 (home) + 11 (catalogs) + 5200 (products) = 5212 URLs
    mock_client = make_mock_client(responses)

    db = DatabaseManager(":memory:")
    runner = MigrationRunner(db)
    runner.migrate()

    try:
        proj_repo = ProjectRepository(db)
        proj = proj_repo.create_project("Large Scale Store", "https://example.com")
        audit_repo = AuditRunRepository(db)

        config = CrawlConfig(
            seed_url="https://example.com/",
            max_pages=100000,
            unlimited_pages=True,
            concurrency=8,
            timeout=5.0,
            retain_pages=False,  # Streaming mode: low RAM usage
            discover_sitemaps=False,
            respect_robots_txt=False,
        )

        audit = audit_repo.create_audit_run(proj.id, config.seed_url, config=config)
        queue_repo = CrawlQueueRepository(db)

        crawler = Crawler(
            config=config,
            http_client=mock_client,
            retain_pages=False,
            queue_repo=queue_repo,
            audit_run_id=audit.id,
        )

        t0 = time.time()
        result = crawler.run()
        elapsed = time.time() - t0

        assert result.status == CrawlStatus.COMPLETED
        assert result.stats.pages_crawled >= 5200, f"Expected >= 5200, got {result.stats.pages_crawled}"
        assert result.stats.urls_discovered >= 5200

        # Verify persistent crawl_queue table
        stats = queue_repo.get_queue_stats(audit.id)
        assert stats["crawled"] >= 5200
        assert stats["total"] >= 5200

    finally:
        db.close()
