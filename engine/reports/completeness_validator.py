"""Automated Completeness & Consistency Validator for Client and Developer PDFs."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from engine.export.sitemap_generator import build_sitemap_reconciliation, generate_xml_sitemap
from engine.reports.data_loader import ReportDataLoader

if TYPE_CHECKING:
    from engine.storage.database import DatabaseManager


def validate_audit_reports(
    db: DatabaseManager,
    audit_run_id: str,
    *,
    sitemap_url_count: int | None = None,
) -> dict[str, Any]:
    """Validate internal consistency across DB, sitemap policy, and report data."""
    data = ReportDataLoader().load(db, audit_run_id)
    recon = build_sitemap_reconciliation(db, audit_run_id, only_indexable=True, only_canonical=True)

    rend = next((a for a in data.site_artifacts if a.artifact_type == "rendering_info"), None)
    rp = rend.parsed if (rend and isinstance(rend.parsed, dict)) else {}
    js_enabled = bool(rp.get("enabled"))
    rendered_n = int(rp.get("rendered_pages") or 0)
    fallback_n = int(rp.get("fallback_pages") or 0)
    skipped_n = int(rp.get("skipped_cap_pages") or 0)

    total_pages = len(data.pages)
    total_issues = len(data.issues)
    sev_sum = data.critical_issues_count + data.warning_issues_count + data.info_issues_count

    checks: list[dict[str, Any]] = [
        {
            "check": "severity_totals_match_issue_count",
            "passed": sev_sum == total_issues,
            "actual": f"{data.critical_issues_count}+{data.warning_issues_count}+{data.info_issues_count}={sev_sum}",
            "expected": str(total_issues),
        },
        {
            "check": "sitemap_reconciliation_sum_matches_pages",
            "passed": (recon["included_count"] + recon["excluded_count"]) == total_pages,
            "actual": f"{recon['included_count']}+{recon['excluded_count']}",
            "expected": str(total_pages),
        },
        {
            "check": "sitemap_matches_generator_output",
            "passed": (sitemap_url_count is None) or (sitemap_url_count == recon["included_count"]),
            "actual": str(sitemap_url_count),
            "expected": str(recon["included_count"]),
        },
        {
            "check": "js_render_telemetry_consistent",
            "passed": (not js_enabled) or ((rendered_n + fallback_n + skipped_n) == total_pages),
            "actual": f"rendered={rendered_n}, fallback={fallback_n}, skipped_cap={skipped_n}",
            "expected": f"sum=={total_pages} (when enabled)",
        },
    ]

    all_passed = all(c["passed"] for c in checks)
    return {
        "audit_run_id": audit_run_id,
        "domain": data.domain,
        "status": "COMPLETE" if all_passed else "INCOMPLETE",
        "total_pages": total_pages,
        "total_issues": total_issues,
        "sitemap_included": recon["included_count"],
        "sitemap_excluded": recon["excluded_count"],
        "js_rendering": {
            "enabled": js_enabled,
            "rendered_pages": rendered_n,
            "fallback_pages": fallback_n,
            "skipped_cap_pages": skipped_n,
            "max_js_renders": rp.get("max_js_renders"),
        },
        "checks": checks,
    }
