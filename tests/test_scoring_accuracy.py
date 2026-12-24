"""Regression tests proving fair, linear, de-duplicated scoring & exact recovery.

Verifies:
1. Introducing a real critical issue decreases score deterministically.
2. Fixing that issue restores the exact deducted points.
3. Fixing all issues yields 100 (Grade A).
4. Overlapping rules (insecure_image + mixed_content_passive) do not double-penalize.
5. INFO / optional / ai_search / notice-level style rules cause 0.0 deduction.
6. Repeated calls with identical inputs produce identical scores.
"""

from __future__ import annotations

from engine.reports.data_loader import (
    compute_benchmark_scorecard,
    compute_template_adjusted_score,
    score_to_grade,
)
from engine.storage.models import IssueRecord


def _iss(code: str, category: str, severity: str, page_id: int | None) -> IssueRecord:
    return IssueRecord(
        audit_run_id="run-test",
        page_id=page_id,
        code=code,
        category=category,
        severity=severity,
        message=f"Test finding for {code}",
    )


def test_score_recovery_exact_on_fix() -> None:
    total_pages = 100
    clean_score = compute_template_adjusted_score([], total_pages)
    assert clean_score == 100
    assert score_to_grade(clean_score) == "A"

    # Introduce 1 real critical issue affecting 10/100 pages (10%) -> -2.4 pts
    crit_issues = [_iss("http_error_status", "http", "critical", pid) for pid in range(1, 11)]
    degraded = compute_template_adjusted_score(crit_issues, total_pages)
    assert degraded == 97.6

    # Fix 5 pages -> -1.2 pts
    partial = crit_issues[:5]
    assert compute_template_adjusted_score(partial, total_pages) == 98.8

    # Fix all pages -> exact recovery to 100
    assert compute_template_adjusted_score([], total_pages) == 100


def test_no_double_penalty_for_overlapping_rules() -> None:
    total_pages = 50
    single = [_iss("mixed_content_passive", "security", "warning", 1)]
    both = [
        _iss("mixed_content_passive", "security", "warning", 1),
        _iss("insecure_image", "images", "warning", 1),
    ]
    assert compute_template_adjusted_score(single, total_pages) == compute_template_adjusted_score(
        both, total_pages
    )


def test_info_ai_search_and_notice_rules_never_penalize() -> None:
    total_pages = 20
    advisories = [
        _iss("llms_txt_missing", "ai_search", "info", None),
        _iss("ai_crawlers_blocked_robots", "ai_search", "info", None),
        _iss("title_too_long", "content", "warning", 1),
        _iss("meta_description_too_long", "content", "warning", 2),
        _iss("h1_duplicate", "content", "warning", 3),
        _iss("canonical_missing", "indexability", "info", 4),
        _iss("noindex_directive", "indexability", "info", 5),
        _iss("low_text_ratio", "content", "info", 6),
    ]
    assert compute_template_adjusted_score(advisories, total_pages) == 100
    sc = compute_benchmark_scorecard(advisories, total_pages)
    assert sc["benchmark_score"] == 100
    assert sc["benchmark_grade"] == "A"


def test_benchmark_scorecard_determinism_and_consistency() -> None:
    issues = [
        _iss("title_missing", "indexability", "critical", 1),
        _iss("thin_content", "content", "warning", 2),
        _iss("thin_content", "content", "warning", 3),
    ]
    s1 = compute_benchmark_scorecard(issues, 80)
    s2 = compute_benchmark_scorecard(issues, 80)
    assert s1 == s2
    assert s1["benchmark_score"] == compute_template_adjusted_score(issues, 80)
    assert s1["total_checks"] == 90
    assert s1["passed_checks"] == 88


def test_canonical_parameter_variants_deduplicated_in_scoring() -> None:
    # 19 URL variants all sharing canonical https://example.com/contact
    issues = [_iss("form_field_without_label", "accessibility", "critical", pid) for pid in range(1, 20)]
    canon_map = {pid: "https://example.com/contact" for pid in range(1, 20)}
    single_issue = [_iss("form_field_without_label", "accessibility", "critical", 1)]
    single_canon = {1: "https://example.com/contact"}
    assert compute_template_adjusted_score(issues, 60, canon_map) == compute_template_adjusted_score(
        single_issue, 60, single_canon
    )


def test_ai_search_findings_never_reduce_health_score() -> None:
    issues = [
        _iss("ai_search_llms_txt_missing", "ai_search", "warning", 1),
        _iss("ai_search_bot_blocked", "ai_search", "critical", 2),
        _iss("ai_search_js_only_content", "AI_SEARCH", "warning", 3),
    ]
    assert compute_template_adjusted_score(issues, 10) == 100
