"""Regression tests for ZULLAD four-PDF audit accuracy & reporting fixes."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from engine.analyzer.models import IssueCategory, IssueSeverity
from engine.reports.client_report import ClientReportGenerator
from engine.reports.data_loader import AuditReportData, compute_template_adjusted_score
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


def _flatten_text(flowables: list[object]) -> str:
    parts: list[str] = []

    def _walk(obj: object) -> None:
        if obj is None:
            return
        if hasattr(obj, "text") and isinstance(obj.text, str):
            parts.append(obj.text)
        if hasattr(obj, "_cellvalues"):
            for row in obj._cellvalues:
                for cell in row:
                    _walk(cell)
        if hasattr(obj, "_content"):
            for item in obj._content:
                _walk(item)

    for f in flowables:
        _walk(f)
    return "\n".join(parts)


def _make_sample_report_data(*, render_js: bool) -> AuditReportData:
    now = datetime.now(timezone.utc).isoformat()
    run = AuditRun(
        id="11111111-2222-3333-4444-555555555555",
        project_id="proj-1",
        seed_url="https://www.zullad.com/",
        status=AuditStatus.COMPLETED,
        started_at=now,
        completed_at=now,
        config={"render_js": render_js, "max_pages": 100},
    )
    project = Project(
        id="proj-1",
        name="www.zullad.com",
        domain="www.zullad.com",
        created_at=now,
        updated_at=now,
    )
    p1 = PageRecord(
        id=1,
        audit_run_id=run.id,
        url="https://www.zullad.com/contact",
        final_url="https://www.zullad.com/contact",
        status_code=200,
        depth=1,
        content_type="text/html",
        response_time_ms=100.0,
        content_length=1000,
        success=True,
        is_html=True,
    )
    p2 = PageRecord(
        id=2,
        audit_run_id=run.id,
        url="https://www.zullad.com/contact?pack=site-vitrine",
        final_url="https://www.zullad.com/contact?pack=site-vitrine",
        status_code=200,
        depth=2,
        content_type="text/html",
        response_time_ms=100.0,
        content_length=1000,
        success=True,
        is_html=True,
    )
    meta = {
        1: PageSeoMetadata(
            page_id=1,
            audit_run_id=run.id,
            canonical_url="https://www.zullad.com/contact",
        ),
        2: PageSeoMetadata(
            page_id=2,
            audit_run_id=run.id,
            canonical_url="https://www.zullad.com/contact",
        ),
    }
    issues = [
        IssueRecord(
            id=1,
            audit_run_id=run.id,
            page_id=1,
            code="form_field_without_label",
            category="accessibility",
            severity="critical",
            message="1 form field(s) lack an accessible label.",
            details={},
        ),
        IssueRecord(
            id=2,
            audit_run_id=run.id,
            page_id=2,
            code="form_field_without_label",
            category="accessibility",
            severity="critical",
            message="1 form field(s) lack an accessible label.",
            details={},
        ),
        IssueRecord(
            id=3,
            audit_run_id=run.id,
            page_id=1,
            code="noindex_directive",
            category="indexability",
            severity="info",
            message="Page has noindex.",
            details={},
        ),
    ]
    artifacts = []
    if render_js:
        artifacts.append(
            SiteArtifactRecord(
                audit_run_id=run.id,
                artifact_type="rendering_info",
                url=run.seed_url,
                status_code=200,
                content="",
                parsed={
                    "enabled": True,
                    "backend": "headless_browser (chrome.exe)",
                    "rendered_pages": 50,
                    "fallback_pages": 16,
                    "max_js_renders": 66,
                    "skipped_cap_pages": 0,
                },
            )
        )
    return AuditReportData(
        audit_run=run,
        project=project,
        domain="www.zullad.com",
        seed_url=run.seed_url,
        audit_date="December 24, 2026",
        pages=[p1, p2],
        metadata=meta,
        links=[],
        issues=issues,
        site_artifacts=artifacts,
        pages_by_id={1: p1, 2: p2},
        pages_by_url={p1.url: p1, p2.url: p2},
        issues_by_category={
            "accessibility": issues[:2],
            "indexability": issues[2:],
        },
        issues_by_severity={"critical": issues[:2], "info": issues[2:]},
        issues_by_code={
            "form_field_without_label": issues[:2],
            "noindex_directive": issues[2:],
        },
        total_pages_crawled=2,
        successful_pages_count=2,
        pages_with_issues_count=2,
        total_issues_count=3,
        critical_issues_count=2,
        warning_issues_count=0,
        info_issues_count=1,
        health_score=88.0,
        template_adjusted_score=88.0,
        unique_critical_rules_count=1,
        unique_warning_rules_count=0,
        passed_checks_count=89,
        total_checks_count=90,
        benchmark_score=88.0,
        benchmark_grade="B",
        module_scores={"Accessibility": 88.0, "Crawl & Indexability": 100.0},
    )


def test_client_report_displays_crawl_mode_and_overall_health_label() -> None:
    static_text = _flatten_text(ClientReportGenerator(_make_sample_report_data(render_js=False)).build_flowables())
    assert "Standard Static HTTP" in static_text
    assert "Overall Health Score:" in static_text
    assert "Module Average:" not in static_text

    js_text = _flatten_text(ClientReportGenerator(_make_sample_report_data(render_js=True)).build_flowables())
    assert "JavaScript-Rendered" in js_text
    assert "50 rendered, 16 static fallback" in js_text


def test_developer_report_reflects_js_mode_and_canonical_dedup_inventory() -> None:
    dev_js_text = _flatten_text(DeveloperReportGenerator(_make_sample_report_data(render_js=True)).build_flowables())
    assert "without executing client-side JavaScript" not in dev_js_text
    assert "50 page(s) rendered, 16 static fallback(s)" in dev_js_text
    assert "Raw / Unique" in dev_js_text
    assert "2 / 1" in dev_js_text
    assert "Confirmed" in dev_js_text
    assert "Optional / Info" in dev_js_text


def test_noindex_info_never_reduces_health_score() -> None:
    issues_with_noindex = [
        IssueRecord(
            id=1,
            audit_run_id="r1",
            page_id=1,
            code="noindex_directive",
            category=IssueCategory.INDEXABILITY.value,
            severity=IssueSeverity.INFO.value,
            message="Intentional noindex alias",
            details={},
        )
    ]
    score = compute_template_adjusted_score(issues_with_noindex, 10, {1: "https://www.zullad.com/blog"})
    assert score == 100.0
