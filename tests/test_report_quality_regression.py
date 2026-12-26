"""Regression tests for Developer/Client PDF template quality & bug fixes."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from engine.reports.client_report import ClientReportGenerator
from engine.reports.developer_report import DeveloperReportGenerator
from engine.reports.i18n_kb import DEV_STEP_BY_STEP
from engine.reports.knowledge_base import ISSUE_TECHNICAL_KNOWLEDGE, extract_evidence
from engine.reports.snapshot_sections import _truncate_word_boundary
from engine.reports.styles import ReportStyles


def test_no_hardcoded_project_names_in_templates() -> None:
    forbidden = ("hospidar", "nurse-services-view", "healthcare services", "zullad")
    for code, steps in DEV_STEP_BY_STEP.items():
        joined = " ".join(steps).lower()
        for token in forbidden:
            assert token not in joined, f"Leaked '{token}' in DEV_STEP_BY_STEP[{code}]"
    for code, entry in ISSUE_TECHNICAL_KNOWLEDGE.items():
        joined = " ".join(str(v) for v in entry.values()).lower()
        for token in forbidden:
            assert token not in joined, f"Leaked '{token}' in ISSUE_TECHNICAL_KNOWLEDGE[{code}]"


def test_extract_evidence_og_url_vs_canonical() -> None:
    details = {
        "url": "https://example.org/packs/starter",
        "og_url": "https://example.org",
        "canonical_url": "https://example.org/packs/starter",
    }
    measured, expected, context = extract_evidence(details)
    assert measured == "https://example.org"
    assert expected == "https://example.org/packs/starter"
    assert measured != expected
    assert "canonical" in context.lower()


def test_truncate_word_boundary_never_cuts_mid_word() -> None:
    text = "ZULLAD accompagne startups, PME et entreprises pour le developpement web et mobile"
    result = _truncate_word_boundary(text, 40)
    assert result.endswith("...")
    assert len(result) <= 40
    # Ensure last word before '...' is a complete word from the original text
    last_word = result[:-3].strip().split()[-1]
    assert last_word in text.split()


def test_url_style_uses_ltr_word_wrap() -> None:
    styles = ReportStyles.get_instance()
    assert styles.table_cell_url.wordWrap == "LTR"


def test_rendering_mode_description_js_on_vs_static() -> None:
    base_data = dict(
        domain="example.org",
        audit_date="December 25, 2026",
        project=SimpleNamespace(name="example.org"),
        audit_run=SimpleNamespace(
            id="run-1",
            seed_url="https://example.org/",
            status=SimpleNamespace(value="completed"),
            started_at="2026-12-25T10:00:00",
            completed_at="2026-12-25T10:01:00",
            config={"render_js": False},
            stats=SimpleNamespace(duration_seconds=1.2, urls_discovered=1),
        ),
        pages=[],
        pages_by_id={},
        pages_by_url={},
        metadata={},
        links=[],
        issues_by_code={},
        issues_by_category={},
        module_scores={"Accessibility": 99.8, "Images & Assets": 97.5},
        site_diagnostics={},
        keywords=[],
        total_pages_crawled=1,
        successful_pages_count=1,
        redirect_pages_count=0,
        error_pages_count=0,
        blocked_pages_count=0,
        pages_with_issues_count=0,
        critical_issues_count=0,
        warning_issues_count=0,
        info_issues_count=0,
        unique_critical_rules_count=0,
        unique_warning_rules_count=0,
        health_score=98.7,
        benchmark_score=98.7,
        benchmark_grade="A",
        passed_checks_count=90,
        total_checks_count=94,
    )

    # Static HTTP mode
    static_data = SimpleNamespace(site_artifacts=[], **base_data)
    dev_static = DeveloperReportGenerator(static_data)
    tbl_static = dev_static._build_category_scorecard_table()
    static_text = " ".join(
        cell.text for row in tbl_static._cellvalues for cell in row if hasattr(cell, "text")
    )
    assert "static HTTP HTML only" in static_text
    assert "99.8%" in static_text

    # JS Rendering ON mode
    js_art = SimpleNamespace(
        artifact_type="rendering_info",
        parsed={"enabled": True, "backend": "headless_browser", "rendered_pages": 1, "fallback_pages": 0},
    )
    js_data = SimpleNamespace(site_artifacts=[js_art], **{**base_data, "audit_run": SimpleNamespace(**{**base_data["audit_run"].__dict__, "config": {"render_js": True}})})
    dev_js = DeveloperReportGenerator(js_data)
    tbl_js = dev_js._build_category_scorecard_table()
    js_text = " ".join(
        cell.text for row in tbl_js._cellvalues for cell in row if hasattr(cell, "text")
    )
    assert "DOM collected via local headless browser" in js_text
    assert "static HTTP" not in js_text

    # Client report uses identical 1-decimal precision (99.8%, 97.5%)
    client_gen = ClientReportGenerator(js_data)
    client_tbl = client_gen._build_benchmark_module_summary()
    client_text = " ".join(
        cell.text
        for item in getattr(client_tbl, "_content", [])
        if hasattr(item, "_cellvalues")
        for row in item._cellvalues
        for cell in row
        if hasattr(cell, "text")
    )
    assert "99.8%" in client_text
    assert "97.5%" in client_text


def test_detailed_findings_sorted_by_severity_then_priority() -> None:
    def _iss(code: str, sev: str, cat: str, pid: int):
        return SimpleNamespace(code=code, severity=sev, category=cat, page_id=pid, message=code, details={"url": f"https://example.org/{pid}"})

    issues_by_code = {
        "llms_txt_missing": [_iss("llms_txt_missing", "info", "ai_search", 1)],
        "title_too_short": [_iss("title_too_short", "warning", "content", 1)],
        "aria_reference_missing_id": [_iss("aria_reference_missing_id", "warning", "accessibility", 1)],
        "broken_image": [_iss("broken_image", "critical", "images", 1), _iss("broken_image", "critical", "images", 2)],
        "form_field_without_label": [_iss("form_field_without_label", "critical", "accessibility", 1)],
    }
    data = SimpleNamespace(
        domain="example.org",
        audit_date="December 25, 2026",
        project=SimpleNamespace(name="example.org"),
        audit_run=SimpleNamespace(id="r1", seed_url="https://example.org/", status=SimpleNamespace(value="completed"), config={}),
        pages=[],
        pages_by_id={},
        pages_by_url={},
        metadata={},
        links=[],
        issues_by_code=issues_by_code,
        issues_by_category={},
        site_artifacts=[],
    )
    gen = DeveloperReportGenerator(data)
    flowables = gen._build_detailed_findings()
    texts = []
    for f in flowables:
        if hasattr(f, "_content"):
            for sub in f._content:
                if hasattr(sub, "text") and "[" in sub.text and "]" in sub.text:
                    texts.append(sub.text)
    order = [
        next(c for c in ("broken_image", "form_field_without_label", "aria_reference_missing_id", "title_too_short", "llms_txt_missing") if c in t)
        for t in texts
        if any(f"<code>{c}</code>" in t for c in ("broken_image", "form_field_without_label", "aria_reference_missing_id", "title_too_short", "llms_txt_missing"))
    ]
    assert order == [
        "broken_image",
        "form_field_without_label",
        "aria_reference_missing_id",
        "title_too_short",
        "llms_txt_missing",
    ]
