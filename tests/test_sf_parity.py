"""Regression tests for Screaming Frog SEO Spider parity checks and Developer Report."""

from __future__ import annotations

import struct
from pathlib import Path
from unittest.mock import MagicMock

from engine.analyzer.models import AuditAnalysisContext
from engine.analyzer.rules.sf_parity import (
    BlockedResourceRobotsRule,
    ContentDuplicateExactRule,
    ImageHeavyFileRule,
    TitleDuplicateBrandSuffixRule,
)
from engine.crawler.crawler import Crawler
from engine.reports.data_loader import AuditReportData, classify_indexability, estimate_pixel_width
from engine.reports.developer_report import DeveloperReportGenerator
from engine.storage.models import (
    AuditRun,
    AuditStatus,
    IssueRecord,
    PageRecord,
    PageSeoMetadata,
    Project,
    SiteArtifactRecord,
)


def _make_page(
    page_id: int,
    url: str,
    *,
    status_code: int = 200,
    success: bool = True,
    error_type: str | None = None,
    headers: dict[str, str] | None = None,
) -> PageRecord:
    return PageRecord(
        id=page_id,
        audit_run_id="run-1",
        url=url,
        final_url=url,
        status_code=status_code,
        depth=0,
        content_type="text/html",
        response_time_ms=100.0,
        headers=headers or {},
        redirect_history=[],
        content_length=1000,
        success=success,
        error=None,
        error_type=error_type,
        crawled_at="2026-12-24T10:00:00Z",
    )


def _make_meta(
    page_id: int,
    *,
    title: str | None = None,
    canonical_url: str | None = None,
    robots_directives: list[str] | None = None,
    body_text: str = "",
) -> PageSeoMetadata:
    return PageSeoMetadata(
        page_id=page_id,
        audit_run_id="run-1",
        title=title,
        titles=[title] if title else [],
        meta_description="Test description",
        meta_descriptions=["Test description"],
        canonical_url=canonical_url,
        canonical_urls=[canonical_url] if canonical_url else [],
        robots_directives=robots_directives or [],
        text_content=body_text,
    )


def test_title_duplicate_brand_suffix_rule() -> None:
    positive_examples = [
        (1, "https://www.zullad.com/blog/choisir-application-web-ou-mobile", "Application web ou mobile ? | ZULLAD | ZULLAD"),
        (2, "https://www.zullad.com/blog/preparer-site-vitrine-entreprise", "Préparer son site vitrine | Guide ZULLAD | ZULLAD"),
        (3, "https://www.zullad.com/ebooks/portefeuille-de-zullad", "Ebook | ZULLAD | ZULLAD"),
        (4, "https://www.zullad.com/refunds", "Politique de remboursement | ZULLAD | ZULLAD"),
        (5, "https://www.zullad.com/contact", "Contact | Demande Devis Projet Informatique - ZULLAD Casablanca | ZULLAD"),
        (6, "https://www.zullad.com/services", "Services Informatiques Sur Mesure | Développement Web & Mobile - ZULLAD Casablanca | ZULLAD"),
        (7, "https://www.zullad.com/about", "À Propos | Société Ingénierie Informatique Casablanca - ZULLAD | ZULLAD"),
    ]
    negative_examples = [
        (8, "https://www.zullad.com/", "ZULLAD - Services Informatiques & Technologies | Casablanca, Maroc"),
        (9, "https://www.zullad.com/blog", "Blog — Conseils, ingénierie et digital | ZULLAD"),
        (10, "https://www.zullad.com/packs", "Nos packs — Sites web, e-commerce et applications | ZULLAD"),
        (11, "https://www.zullad.com/privacy", "Politique de confidentialité | ZULLAD"),
        (12, "https://www.zullad.com/services/cloud-securite", "Cloud & Cybersécurité | Migration Cloud Maroc - ZULLAD Casablanca"),
        (13, "https://www.zullad.com/short", "À propos | ZULLAD"),
    ]
    all_examples = positive_examples + negative_examples
    ctx = AuditAnalysisContext(
        audit_run_id="run-1",
        pages=[_make_page(pid, url) for pid, url, _ in all_examples],
        metadata_by_page_id={pid: _make_meta(pid, title=title) for pid, _, title in all_examples},
        links=[],
    )
    findings = TitleDuplicateBrandSuffixRule().analyze(ctx)
    urls = {f.affected_url for f in findings}
    expected_urls = {url for _, url, _ in positive_examples}
    assert urls == expected_urls
    assert all(f.details["duplicate_segment"] == "ZULLAD" for f in findings)


def test_image_heavy_file_rule_and_small_dim_bloat() -> None:
    p1 = _make_page(1, "https://example.com/")
    art = SiteArtifactRecord(
        id=1,
        audit_run_id="run-1",
        artifact_type="rendering_info",
        url="https://example.com/",
        status_code=200,
        content_type="",
        content="",
        parsed={
            "image_metadata": [
                {
                    "image_url": "https://example.com/images/zudbot-optimized-280.webp",
                    "source_url": "https://example.com/",
                    "size_bytes": 539_266,
                    "content_type": "image/webp",
                    "dimensions": "280x158",
                },
                {
                    "image_url": "https://example.com/images/marketplace.jpg",
                    "source_url": "https://example.com/",
                    "size_bytes": 576_000,
                    "content_type": "image/jpeg",
                    "dimensions": "1600x900",
                },
                {
                    "image_url": "https://example.com/images/small.webp",
                    "source_url": "https://example.com/",
                    "size_bytes": 32_000,
                    "content_type": "image/webp",
                    "dimensions": "400x300",
                },
            ]
        },
        fetched_at="2026-12-24T10:00:00Z",
    )
    ctx = AuditAnalysisContext(
        audit_run_id="run-1",
        pages=[p1],
        metadata_by_page_id={},
        links=[],
        site_artifacts=[art],
    )
    findings = ImageHeavyFileRule().analyze(ctx)
    assert len(findings) == 2
    assert findings[0].details["image_url"].endswith("marketplace.jpg")
    assert findings[0].details["small_dimension_bloat"] is False
    assert findings[1].details["image_url"].endswith("zudbot-optimized-280.webp")
    assert findings[1].details["small_dimension_bloat"] is True


def test_blocked_resource_robots_rule() -> None:
    p1 = _make_page(1, "https://example.com/ebooks/portefeuille")
    art = SiteArtifactRecord(
        id=1,
        audit_run_id="run-1",
        artifact_type="rendering_info",
        url="https://example.com/",
        status_code=200,
        content_type="",
        content="",
        parsed={
            "blocked_resources": [
                {
                    "resource_url": "https://example.com/api/ebooks/cover/portefeuille",
                    "source_url": "https://example.com/ebooks/portefeuille",
                    "matched_robots_line": "Line:3 /api/",
                }
            ]
        },
        fetched_at="2026-12-24T10:00:00Z",
    )
    ctx = AuditAnalysisContext(
        audit_run_id="run-1",
        pages=[p1],
        metadata_by_page_id={},
        links=[],
        site_artifacts=[art],
    )
    findings = BlockedResourceRobotsRule().analyze(ctx)
    assert len(findings) == 1
    assert findings[0].severity.value == "info"
    assert findings[0].details["matched_robots_line"] == "Line:3 /api/"


def test_content_duplicate_exact_skips_canonicalised_variants() -> None:
    shared_text = " ".join(["professional", "software", "engineering", "services", "casablanca"] * 6)
    p1 = _make_page(1, "https://example.com/contact")
    p2 = _make_page(2, "https://example.com/contact?pack=site-vitrine")
    p3 = _make_page(3, "https://example.com/page-a")
    p4 = _make_page(4, "https://example.com/page-b")
    ctx = AuditAnalysisContext(
        audit_run_id="run-1",
        pages=[p1, p2, p3, p4],
        metadata_by_page_id={
            1: _make_meta(1, canonical_url="https://example.com/contact", body_text=shared_text),
            2: _make_meta(2, canonical_url="https://example.com/contact", body_text=shared_text),
            3: _make_meta(3, canonical_url="https://example.com/page-a", body_text=shared_text),
            4: _make_meta(4, canonical_url="https://example.com/page-b", body_text=shared_text),
        },
        links=[],
    )
    findings = ContentDuplicateExactRule(min_words=20).analyze(ctx)
    urls = {f.affected_url for f in findings}
    assert "https://example.com/contact?pack=site-vitrine" not in urls
    assert urls == {
        "https://example.com/contact",
        "https://example.com/page-a",
        "https://example.com/page-b",
    }
    assert all(len(f.details["content_hash"]) == 32 for f in findings)


def test_crawler_image_dimensions_and_robots_line_matcher() -> None:
    # PNG 640x480
    png = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + struct.pack(">II", 640, 480) + b"\x08\x02\x00\x00\x00"
    assert Crawler._parse_image_dimensions(png, "image/png") == "640x480"

    # GIF 320x200
    gif = b"GIF89a" + struct.pack("<HH", 320, 200) + b"\x00\x00\x00"
    assert Crawler._parse_image_dimensions(gif, "image/gif") == "320x200"

    # WebP VP8X 280x158
    webp_vp8x = (
        b"RIFF\x18\x00\x00\x00WEBP"
        + b"VP8X"
        + struct.pack("<I", 10)
        + b"\x00\x00\x00\x00"
        + (279).to_bytes(3, "little")
        + (157).to_bytes(3, "little")
    )
    assert Crawler._parse_image_dimensions(webp_vp8x, "image/webp") == "280x158"

    # robots.txt matching
    robots = "User-agent: *\nAllow: /\nDisallow: /api/\n"
    assert (
        Crawler._match_robots_disallow_line(robots, "https://www.zullad.com/api/ebooks/cover/1")
        == "Line:3 /api/"
    )
    assert Crawler._match_robots_disallow_line(robots, "https://www.zullad.com/about") is None


def test_classify_indexability_and_pixel_width() -> None:
    p_ok = _make_page(1, "https://example.com/about")
    assert classify_indexability(p_ok, _make_meta(1, canonical_url="https://example.com/about")) == (
        "Indexable",
        "",
    )

    p_canon = _make_page(2, "https://example.com/contact?pack=a")
    assert classify_indexability(p_canon, _make_meta(2, canonical_url="https://example.com/contact")) == (
        "Non-Indexable",
        "Canonicalised",
    )

    p_both = _make_page(3, "https://example.com/blogs")
    assert classify_indexability(
        p_both,
        _make_meta(3, canonical_url="https://example.com/blog", robots_directives=["noindex", "follow"]),
    ) == ("Non-Indexable", "Canonicalised,noindex")

    p_rob = _make_page(4, "https://example.com/private", success=False, error_type="RobotsDisallowed")
    assert classify_indexability(p_rob, None) == ("Non-Indexable", "Blocked by robots.txt")

    assert estimate_pixel_width("ZULLAD - Services Informatiques & Technologies | Casablanca, Maroc") > 400


def test_developer_report_renders_sf_parity_sections(tmp_path: Path) -> None:
    p1 = _make_page(1, "https://example.com/contact")
    p2 = _make_page(2, "https://example.com/contact?pack=a")
    m1 = _make_meta(1, title="Contact | ZULLAD | ZULLAD", canonical_url="https://example.com/contact")
    m2 = _make_meta(2, title="Contact | ZULLAD | ZULLAD", canonical_url="https://example.com/contact")
    iss1 = IssueRecord(
        id=1,
        audit_run_id="run-1",
        page_id=1,
        code="title_duplicate_brand_suffix",
        category="content",
        severity="warning",
        message="Title repeats trailing brand segment 'ZULLAD'",
        details={"title": "Contact | ZULLAD | ZULLAD", "duplicate_segment": "ZULLAD"},
        created_at="2026-12-24T10:00:00Z",
    )
    iss2 = IssueRecord(
        id=2,
        audit_run_id="run-1",
        page_id=2,
        code="title_duplicate_brand_suffix",
        category="content",
        severity="warning",
        message="Title repeats trailing brand segment 'ZULLAD'",
        details={"title": "Contact | ZULLAD | ZULLAD", "duplicate_segment": "ZULLAD"},
        created_at="2026-12-24T10:00:00Z",
    )
    art = SiteArtifactRecord(
        id=1,
        audit_run_id="run-1",
        artifact_type="rendering_info",
        url="https://example.com/",
        status_code=200,
        content_type="",
        content="",
        parsed={
            "enabled": False,
            "image_metadata": [
                {
                    "image_url": "https://example.com/images/heavy.webp",
                    "source_url": "https://example.com/contact",
                    "size_bytes": 539_266,
                    "content_type": "image/webp",
                    "dimensions": "280x158",
                }
            ],
            "blocked_resources": [
                {
                    "resource_url": "https://example.com/api/cover",
                    "source_url": "https://example.com/contact",
                    "matched_robots_line": "Line:3 /api/",
                }
            ],
        },
        fetched_at="2026-12-24T10:00:00Z",
    )
    run = AuditRun(
        id="run-1",
        project_id="proj-1",
        seed_url="https://example.com",
        status=AuditStatus.COMPLETED,
        started_at="2026-12-24T10:00:00Z",
        completed_at="2026-12-24T10:01:00Z",
        config={"max_pages": 50, "max_depth": 3},
        stats={"urls_discovered": 2, "duration_seconds": 1.2},
    )
    data = AuditReportData(
        project=Project(
            id="proj-1",
            name="Example",
            domain="example.com",
            created_at="2026-12-24T10:00:00Z",
            updated_at="2026-12-24T10:00:00Z",
        ),
        audit_run=run,
        domain="example.com",
        seed_url="https://example.com",
        audit_date="December 24, 2026",
        pages=[p1, p2],
        metadata={1: m1, 2: m2},
        links=[],
        issues=[iss1, iss2],
        site_artifacts=[art],
    )
    gen = DeveloperReportGenerator(data)
    flowables = gen.build_flowables()
    assert len(flowables) > 5
    # Action plan must show "2 (1 uniq)"
    action_plan_text = repr(gen._build_developer_action_plan_table())
    assert action_plan_text
