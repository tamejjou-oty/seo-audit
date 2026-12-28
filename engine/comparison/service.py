"""Crawl-to-crawl comparison engine.

Compares two persisted SQLite audit runs read-only without any schema migration:
- Validates run existence, non-identity, and domain compatibility.
- Evaluates crawl-mode compatibility, JS rendering coverage, and ruleset version
  compatibility so cross-mode or unverified-ruleset differences are never
  misrepresented as confirmed SEO fixes or regressions.
- Matches pages by normalized URL.
- Computes page-level before/after diffs (status, title, meta description, H1,
  canonical, robots directives, indexability, word count, internal links,
  structured data).
- Classifies issue diffs conservatively as CONFIRMED_FIXED, POSSIBLY_FIXED,
  NEW, POSSIBLY_NEW, or PERSISTENT with explicit certainty_reason explanations.
- Computes Health Score delta in percentage points (never relative % change) and
  flags cross-mode / unverified comparisons clearly.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from engine.common.url_utils import normalize_url, strip_tracking_params
from engine.comparison.validators import (
    extract_field_value,
    rule_threshold,
    validate_current_seo_state,
)
from engine.reports.data_loader import ReportDataLoader, classify_indexability
from engine.reports.knowledge_base import get_issue_knowledge

if TYPE_CHECKING:
    from engine.storage.database import DatabaseManager
    from engine.storage.models import PageRecord, PageSeoMetadata

# Issues known to be directly sensitive to JavaScript DOM rendering vs static HTML
RENDERING_DEPENDENT_RULES: frozenset[str] = frozenset({
    "structured_data_missing",
    "thin_content",
    "low_text_ratio",
    "h1_missing",
    "h1_multiple",
    "excessive_scripts",
    "aria_reference_missing_id",
    "form_field_without_label",
    "js_rendering_required",
    "content_duplicate_exact",
})

# Transient timing / network issues requiring repeat evidence before confirming change
TRANSIENT_RULES: frozenset[str] = frozenset({
    "slow_response",
    "timeout",
    "connection_error",
    "network_error",
    "dns_error",
    "ssl_error",
    "http_5xx",
    "server_error",
    "broken_image_timeout",
    "redirect_timeout",
})

# Rules introduced in later parity updates; presence in only one run flags ruleset drift
SF_PARITY_RULES: frozenset[str] = frozenset({
    "title_duplicate_brand_suffix",
    "image_heavy_file",
    "resource_blocked_by_robots",
    "content_duplicate_exact",
})

# Max acceptable difference in JS rendering coverage ratio before flagging partial_rendering
JS_COVERAGE_TOLERANCE = 0.10


class ComparisonError(ValueError):
    """Raised when two audit runs cannot be compared validly."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _norm_key(url: str) -> str:
    raw = strip_tracking_params((url or "").strip())
    norm = normalize_url(raw)
    return (norm or raw).rstrip("/").lower()


def _domain_of(url: str) -> str:
    netloc = (urlsplit((url or "").strip()).netloc or "").lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    return netloc


def _config_value(cfg: Any, key: str, default: Any = None) -> Any:
    if isinstance(cfg, dict):
        return cfg.get(key, default)
    return getattr(cfg, key, default)


def _rendering_info(data: Any) -> dict[str, Any]:
    r_art = next((a for a in data.site_artifacts if a.artifact_type == "rendering_info"), None)
    r_parsed = r_art.parsed if r_art and isinstance(r_art.parsed, dict) else {}
    cfg = data.audit_run.config
    js_enabled = bool(
        r_parsed.get("enabled")
        or _config_value(cfg, "render_js", False)
    )
    rendered = int(r_parsed.get("rendered_pages") or 0)
    fallback = int(r_parsed.get("fallback_pages") or 0)
    skipped = int(r_parsed.get("skipped_cap_pages") or 0)
    total = max(1, int(data.total_pages_crawled or 0))
    if js_enabled:
        label = f"JS ({rendered} rendered, {fallback} fallback)"
        coverage_ratio = round(rendered / total, 4)
        mode = "js"
    else:
        label = "Static HTTP"
        coverage_ratio = 1.0
        mode = "static"

    raw_rv = _config_value(cfg, "ruleset_version", None)
    ruleset_version = str(raw_rv).strip() if raw_rv else None
    return {
        "mode": mode,
        "label": label,
        "rendered_pages": rendered,
        "fallback_pages": fallback,
        "skipped_cap_pages": skipped,
        "coverage_ratio": coverage_ratio,
        "ruleset_version": ruleset_version,
    }


def _evaluate_comparability(
    prev_meta: dict[str, Any],
    curr_meta: dict[str, Any],
    prev_codes: set[str],
    curr_codes: set[str],
) -> tuple[dict[str, Any], set[str]]:
    """Determine mode, rendering coverage, and ruleset comparability between two runs."""
    reasons: list[str] = []
    mode_compatible = True
    ruleset_compatible = True
    status = "comparable"

    # 1. Crawl mode check (Static vs JS)
    if prev_meta["mode"] != curr_meta["mode"]:
        mode_compatible = False
        status = "cross_mode"
        reasons.append(
            f"Crawl modes differ: previous run used {prev_meta['label']}, "
            f"while current run used {curr_meta['label']}."
        )
    elif prev_meta["mode"] == "js" and curr_meta["mode"] == "js":
        # 2. Rendering coverage check (JS vs JS)
        cov_diff = abs(prev_meta["coverage_ratio"] - curr_meta["coverage_ratio"])
        if cov_diff > JS_COVERAGE_TOLERANCE or prev_meta["fallback_pages"] != curr_meta["fallback_pages"]:
            if cov_diff > JS_COVERAGE_TOLERANCE:
                mode_compatible = False
                status = "partial_rendering"
            reasons.append(
                f"JS rendering coverage differs: previous {prev_meta['rendered_pages']} rendered / "
                f"{prev_meta['fallback_pages']} fallback vs current {curr_meta['rendered_pages']} rendered / "
                f"{curr_meta['fallback_pages']} fallback."
            )

    # 3. Ruleset / analyzer version check
    prev_rv = prev_meta.get("ruleset_version")
    curr_rv = curr_meta.get("ruleset_version")
    exclusive_sf_rules = (prev_codes ^ curr_codes) & SF_PARITY_RULES

    if exclusive_sf_rules:
        ruleset_compatible = False
        if status == "comparable":
            status = "mixed_ruleset"
        reasons.append(
            "Analyzer rule coverage differs between runs (rules observed in only one run: "
            + ", ".join(sorted(exclusive_sf_rules))
            + ")."
        )

    if not prev_rv or not curr_rv:
        ruleset_compatible = False
        if status == "comparable":
            status = "unverified_ruleset"
        reasons.append(
            "Historical ruleset version is not recorded for one or both runs; "
            "issue changes cannot be confirmed solely from absence/presence."
        )
    elif prev_rv != curr_rv:
        ruleset_compatible = False
        if status == "comparable":
            status = "mixed_ruleset"
        reasons.append(
            f"Ruleset versions differ: previous '{prev_rv}' vs current '{curr_rv}'."
        )

    is_fully_comparable = mode_compatible and ruleset_compatible
    if not reasons:
        reasons.append("Runs share the same crawl mode, compatible rendering coverage, and matching ruleset version.")

    return (
        {
            "status": status,
            "is_mode_compatible": mode_compatible,
            "is_ruleset_compatible": ruleset_compatible,
            "is_fully_comparable": is_fully_comparable,
            "reasons": reasons,
            "previous_mode": prev_meta["label"],
            "current_mode": curr_meta["label"],
            "previous_rendered_pages": prev_meta["rendered_pages"],
            "previous_fallback_pages": prev_meta["fallback_pages"],
            "current_rendered_pages": curr_meta["rendered_pages"],
            "current_fallback_pages": curr_meta["fallback_pages"],
            "previous_ruleset_version": prev_rv,
            "current_ruleset_version": curr_rv,
        },
        exclusive_sf_rules,
    )


def _classify_issue_change(
    base_change: str,
    code: str,
    comparability: dict[str, Any],
    exclusive_sf_rules: set[str],
) -> tuple[str, bool, str]:
    """Return (classification, is_uncertain, certainty_reason)."""
    if base_change == "persistent":
        return (
            "PERSISTENT",
            False,
            "This issue was detected in both crawls.",
        )

    is_fixed = base_change == "fixed"
    reasons: list[str] = []

    if code in TRANSIENT_RULES:
        reasons.append("Transient timing or network-related check requires repeat verification.")

    if not comparability["is_mode_compatible"]:
        if comparability["status"] == "cross_mode":
            if code in RENDERING_DEPENDENT_RULES:
                reasons.append(
                    "Cross-mode comparison (JS vs Static HTTP): this check depends on rendered DOM content."
                )
            else:
                reasons.append(
                    "Cross-mode comparison (JS vs Static HTTP) prevents confirming resolution or regression."
                )
        else:
            reasons.append(
                "Partial JS rendering coverage difference between runs may explain this change."
            )

    if code in exclusive_sf_rules:
        reasons.append(
            f"Rule '{code}' was only observed in one run, indicating possible analyzer/ruleset update."
        )

    if not comparability["is_ruleset_compatible"] and code not in exclusive_sf_rules:
        if not comparability["previous_ruleset_version"] or not comparability["current_ruleset_version"]:
            reasons.append(
                "Historical ruleset version could not be established reliably for both runs."
            )
        else:
            reasons.append(
                f"Ruleset version mismatch ({comparability['previous_ruleset_version']} vs "
                f"{comparability['current_ruleset_version']})."
            )

    if reasons:
        cls = "POSSIBLY_FIXED" if is_fixed else "POSSIBLY_NEW"
        return (cls, True, " ".join(reasons))

    if is_fixed:
        return (
            "VERIFIED_FIXED",
            False,
            "Comparable crawl mode, rendering coverage, matching ruleset version, and current observable state satisfy the SEO requirement.",
        )
    return (
        "NEW",
        False,
        "Comparable crawl mode, rendering coverage, and matching ruleset version support a genuinely new issue.",
    )


def _first_h1(meta: PageSeoMetadata | None) -> str:
    if meta is None or not meta.headings:
        return ""
    for h in meta.headings:
        if isinstance(h, dict) and h.get("level") == 1:
            return str(h.get("text") or "").strip()
    return ""


def _structured_data_info(meta: PageSeoMetadata | None) -> tuple[int, list[str]]:
    if meta is None or not meta.structured_data:
        return (0, [])
    types: list[str] = []
    for item in meta.structured_data:
        if isinstance(item, dict):
            t = item.get("@type")
            if isinstance(t, list):
                for x in t:
                    sx = str(x).strip()
                    if sx and sx not in types:
                        types.append(sx)
            elif t:
                st = str(t).strip()
                if st and st not in types:
                    types.append(st)
    return (len(meta.structured_data), sorted(types))


def _build_link_counts(data: Any) -> tuple[dict[str, int], dict[int, int]]:
    inlinks: dict[str, int] = defaultdict(int)
    outlinks: dict[int, int] = defaultdict(int)
    for lk in data.links:
        if not lk.is_internal:
            continue
        outlinks[lk.source_page_id] += 1
        target_key = _norm_key(lk.url)
        if target_key:
            inlinks[target_key] += 1
    return inlinks, outlinks


def _snapshot_page(
    page: PageRecord,
    meta: PageSeoMetadata | None,
    inlinks: dict[str, int],
    outlinks: dict[int, int],
) -> dict[str, Any]:
    idx_label, idx_status = classify_indexability(page, meta)
    sd_count, sd_types = _structured_data_info(meta)
    key = _norm_key(page.final_url or page.url)
    robots = ", ".join(sorted({d.strip().lower() for d in (meta.robots_directives if meta else []) if d}))
    return {
        "url": page.url,
        "final_url": page.final_url or page.url,
        "normalized_url": key,
        "status_code": page.status_code,
        "title": (meta.title or "").strip() if meta else "",
        "meta_description": (meta.meta_description or "").strip() if meta else "",
        "h1": _first_h1(meta),
        "h1_count": int(meta.h1_count) if meta else 0,
        "canonical_url": (meta.canonical_url or "").strip() if meta else "",
        "robots_directives": robots,
        "indexability": idx_label,
        "indexability_status": idx_status,
        "word_count": int(meta.word_count) if meta else 0,
        "internal_inlinks": int(inlinks.get(key, 0)),
        "internal_outlinks": int(outlinks.get(page.id or -1, 0)),
        "structured_data_count": sd_count,
        "structured_data_types": sd_types,
    }


def _issue_key(iss: Any, pages_by_id: dict[int, PageRecord]) -> tuple[str, str]:
    code = str(getattr(iss, "code", "") or "").strip()
    details = getattr(iss, "details", {}) or {}
    raw_url = ""
    if getattr(iss, "page_id", None) is not None and iss.page_id in pages_by_id:
        raw_url = pages_by_id[iss.page_id].url
    elif isinstance(details, dict):
        raw_url = str(details.get("url") or details.get("source_url") or details.get("image_url") or "")
    return (code, _norm_key(raw_url))


def _issue_summary(iss: Any, url_display: str) -> dict[str, Any]:
    code = str(getattr(iss, "code", "") or "").strip()
    knowledge = get_issue_knowledge(code)
    return {
        "code": code,
        "name": knowledge.get("name", code),
        "category": str(getattr(iss, "category", "") or ""),
        "severity": str(getattr(iss, "severity", "info") or "info").lower(),
        "url": url_display,
        "message": str(getattr(iss, "message", "") or ""),
    }


def _run_summary(data: Any, render_meta: dict[str, Any]) -> dict[str, Any]:
    run = data.audit_run
    score = data.health_score
    return {
        "id": run.id,
        "domain": data.domain,
        "seed_url": run.seed_url,
        "status": run.status.value if hasattr(run.status, "value") else str(run.status),
        "started_at": run.started_at,
        "completed_at": run.completed_at,
        "crawl_mode": render_meta["label"],
        "rendered_pages": render_meta["rendered_pages"],
        "fallback_pages": render_meta["fallback_pages"],
        "ruleset_version": render_meta["ruleset_version"],
        "pages_crawled": data.total_pages_crawled,
        "health_score": float(score) if score is not None else None,
        "total_issues": len(data.issues),
        "critical_issues": data.critical_issues_count,
        "warning_issues": data.warning_issues_count,
        "info_issues": data.info_issues_count,
    }


def compare_audit_runs(
    db: DatabaseManager,
    previous_run_id: str,
    current_run_id: str,
    *,
    allow_cross_domain: bool = False,
) -> dict[str, Any]:
    """Compare two stored audit runs read-only and return structured diff telemetry."""
    prev_id = (previous_run_id or "").strip()
    curr_id = (current_run_id or "").strip()
    if not prev_id or not curr_id:
        raise ComparisonError("INVALID_PARAMETER", "Both previous_run_id and current_run_id are required.")
    if prev_id == curr_id:
        raise ComparisonError("SAME_AUDIT_RUN", "Cannot compare a crawl run with itself.")

    try:
        prev_data = ReportDataLoader.load(db, prev_id)
    except Exception as exc:
        raise ComparisonError("RUN_NOT_FOUND", f"Previous audit run '{prev_id}' could not be loaded: {exc}") from exc
    try:
        curr_data = ReportDataLoader.load(db, curr_id)
    except Exception as exc:
        raise ComparisonError("RUN_NOT_FOUND", f"Current audit run '{curr_id}' could not be loaded: {exc}") from exc

    prev_domain = _domain_of(prev_data.seed_url) or prev_data.domain.lower()
    curr_domain = _domain_of(curr_data.seed_url) or curr_data.domain.lower()
    if not allow_cross_domain and prev_domain and curr_domain and prev_domain != curr_domain:
        raise ComparisonError(
            "DOMAIN_MISMATCH",
            f"Cannot compare different domains: '{prev_domain}' vs '{curr_domain}'.",
        )

    prev_render = _rendering_info(prev_data)
    curr_render = _rendering_info(curr_data)

    prev_codes = {str(getattr(i, "code", "") or "").strip() for i in prev_data.issues}
    curr_codes = {str(getattr(i, "code", "") or "").strip() for i in curr_data.issues}
    comparability, exclusive_sf_rules = _evaluate_comparability(
        prev_render, curr_render, prev_codes, curr_codes
    )

    prev_in, prev_out = _build_link_counts(prev_data)
    curr_in, curr_out = _build_link_counts(curr_data)

    prev_pages: dict[str, dict[str, Any]] = {}
    for p in prev_data.pages:
        snap = _snapshot_page(p, prev_data.metadata.get(p.id) if p.id is not None else None, prev_in, prev_out)
        prev_pages.setdefault(snap["normalized_url"], snap)

    curr_pages: dict[str, dict[str, Any]] = {}
    for p in curr_data.pages:
        snap = _snapshot_page(p, curr_data.metadata.get(p.id) if p.id is not None else None, curr_in, curr_out)
        curr_pages.setdefault(snap["normalized_url"], snap)

    all_keys = sorted(set(prev_pages.keys()) | set(curr_pages.keys()))
    compared_fields = (
        "status_code",
        "title",
        "meta_description",
        "h1",
        "canonical_url",
        "robots_directives",
        "indexability",
        "indexability_status",
        "word_count",
        "internal_inlinks",
        "internal_outlinks",
        "structured_data_count",
    )

    page_diffs: list[dict[str, Any]] = []
    new_pages = removed_pages = changed_pages = unchanged_pages = 0

    for key in all_keys:
        p_snap = prev_pages.get(key)
        c_snap = curr_pages.get(key)
        if p_snap is None and c_snap is not None:
            new_pages += 1
            page_diffs.append({
                "url": c_snap["url"],
                "normalized_url": key,
                "change_type": "new",
                "changed_fields": [],
                "previous": None,
                "current": c_snap,
                "word_count_delta": c_snap["word_count"],
                "internal_inlinks_delta": c_snap["internal_inlinks"],
                "internal_outlinks_delta": c_snap["internal_outlinks"],
            })
        elif c_snap is None and p_snap is not None:
            removed_pages += 1
            page_diffs.append({
                "url": p_snap["url"],
                "normalized_url": key,
                "change_type": "removed",
                "changed_fields": [],
                "previous": p_snap,
                "current": None,
                "word_count_delta": -p_snap["word_count"],
                "internal_inlinks_delta": -p_snap["internal_inlinks"],
                "internal_outlinks_delta": -p_snap["internal_outlinks"],
            })
        else:
            assert p_snap is not None and c_snap is not None
            changed_fields = [f for f in compared_fields if p_snap.get(f) != c_snap.get(f)]
            c_type = "changed" if changed_fields else "unchanged"
            if changed_fields:
                changed_pages += 1
            else:
                unchanged_pages += 1
            page_diffs.append({
                "url": c_snap["url"],
                "normalized_url": key,
                "change_type": c_type,
                "changed_fields": changed_fields,
                "previous": p_snap,
                "current": c_snap,
                "word_count_delta": c_snap["word_count"] - p_snap["word_count"],
                "internal_inlinks_delta": c_snap["internal_inlinks"] - p_snap["internal_inlinks"],
                "internal_outlinks_delta": c_snap["internal_outlinks"] - p_snap["internal_outlinks"],
            })

    p_rank = {"changed": 0, "new": 1, "removed": 2, "unchanged": 3}
    page_diffs.sort(key=lambda x: (p_rank.get(x["change_type"], 9), -len(x["changed_fields"]), x["url"]))

    # Issue-level comparison keyed by (code, normalized_url)
    prev_issue_map: dict[tuple[str, str], dict[str, Any]] = {}
    for iss in prev_data.issues:
        k = _issue_key(iss, prev_data.pages_by_id)
        url_disp = prev_data.pages_by_id[iss.page_id].url if iss.page_id in prev_data.pages_by_id else k[1]
        prev_issue_map.setdefault(k, _issue_summary(iss, url_disp))

    curr_issue_map: dict[tuple[str, str], dict[str, Any]] = {}
    for iss in curr_data.issues:
        k = _issue_key(iss, curr_data.pages_by_id)
        url_disp = curr_data.pages_by_id[iss.page_id].url if iss.page_id in curr_data.pages_by_id else k[1]
        curr_issue_map.setdefault(k, _issue_summary(iss, url_disp))

    issue_diffs: list[dict[str, Any]] = []
    fixed_issues = new_issues = persistent_issues = 0
    verified_fixed = possibly_fixed = confirmed_new = possibly_new = 0
    reclassified_persistent = 0

    for k in sorted(set(prev_issue_map.keys()) | set(curr_issue_map.keys())):
        code_key, norm_url_key = k
        p_snap = prev_pages.get(norm_url_key)
        c_snap = curr_pages.get(norm_url_key)
        p_iss = prev_issue_map.get(k)
        c_iss = curr_issue_map.get(k)
        thresh = rule_threshold(code_key)

        if p_iss is not None and c_iss is None:
            # Mandatory SEO fix validation against current observable page state
            validation = validate_current_seo_state(p_iss["code"], p_snap, c_snap)
            if validation["validated"] and validation["satisfied"] is False:
                # Current website still violates the SEO requirement — NEVER mark fixed!
                persistent_issues += 1
                reclassified_persistent += 1
                issue_diffs.append({
                    "change_type": "persistent",
                    "classification": "PERSISTENT",
                    "is_uncertain": False,
                    "certainty_reason": validation["reason"],
                    "code": p_iss["code"],
                    "name": p_iss["name"],
                    "category": p_iss["category"],
                    "severity": p_iss["severity"],
                    "url": c_snap["url"] if c_snap else p_iss["url"],
                    "previous_url": p_iss["url"],
                    "current_url": c_snap["url"] if c_snap else "",
                    "previous_value": validation["previous_value"],
                    "current_value": validation["current_value"],
                    "applicable_rule": p_iss["code"],
                    "rule_threshold": thresh,
                    "validation_status": validation["validation_status"],
                    "previous_evidence": p_iss["message"],
                    "current_evidence": validation["reason"],
                    "explanation": "Field changed or issue code disappeared, but current website state still violates the SEO rule.",
                })
                continue

            fixed_issues += 1
            cls, uncertain, reason = _classify_issue_change("fixed", p_iss["code"], comparability, exclusive_sf_rules)
            if cls == "VERIFIED_FIXED":
                if c_snap is None:
                    cls = "POSSIBLY_FIXED"
                    uncertain = True
                    reason = validation["reason"]
                elif validation["validated"] and validation["satisfied"] is True:
                    reason = f"{validation['reason']} {reason}"
            else:
                if validation["validated"] and validation["satisfied"] is True:
                    reason = f"Current snapshot passes threshold ({validation['reason']}), but {reason}"
                elif c_snap is None:
                    reason = validation["reason"]

            if cls == "VERIFIED_FIXED":
                verified_fixed += 1
                expl = "Current website state satisfies the applicable SEO requirement under comparable conditions."
            else:
                possibly_fixed += 1
                expl = "Issue disappeared, but comparability/evidence limits prevent verifying a real fix."
            issue_diffs.append({
                "change_type": "fixed",
                "classification": cls,
                "is_uncertain": uncertain,
                "certainty_reason": reason,
                "code": p_iss["code"],
                "name": p_iss["name"],
                "category": p_iss["category"],
                "severity": p_iss["severity"],
                "url": p_iss["url"],
                "previous_url": p_iss["url"],
                "current_url": c_snap["url"] if c_snap else "",
                "previous_value": validation["previous_value"],
                "current_value": validation["current_value"],
                "applicable_rule": p_iss["code"],
                "rule_threshold": thresh,
                "validation_status": validation["validation_status"],
                "previous_evidence": p_iss["message"],
                "current_evidence": validation["current_value"] if validation["validated"] else ("Verified fixed" if not uncertain else "Not detected (uncertain)"),
                "explanation": expl,
            })
        elif p_iss is None and c_iss is not None:
            new_issues += 1
            cls, uncertain, reason = _classify_issue_change("new", c_iss["code"], comparability, exclusive_sf_rules)
            prev_val = extract_field_value(c_iss["code"], p_snap)
            curr_val = extract_field_value(c_iss["code"], c_snap)
            if cls == "NEW":
                confirmed_new += 1
                expl = "This issue was newly detected under comparable conditions."
            else:
                possibly_new += 1
                expl = "This issue appeared in the current crawl, but comparability/evidence differences may explain it."
            issue_diffs.append({
                "change_type": "new",
                "classification": cls,
                "is_uncertain": uncertain,
                "certainty_reason": reason,
                "code": c_iss["code"],
                "name": c_iss["name"],
                "category": c_iss["category"],
                "severity": c_iss["severity"],
                "url": c_iss["url"],
                "previous_url": p_snap["url"] if p_snap else "",
                "current_url": c_iss["url"],
                "previous_value": prev_val,
                "current_value": curr_val,
                "applicable_rule": c_iss["code"],
                "rule_threshold": thresh,
                "validation_status": "violated",
                "previous_evidence": "Not detected",
                "current_evidence": c_iss["message"],
                "explanation": expl,
            })
        else:
            assert p_iss is not None and c_iss is not None
            persistent_issues += 1
            prev_val = extract_field_value(c_iss["code"], p_snap)
            curr_val = extract_field_value(c_iss["code"], c_snap)
            cls, uncertain, reason = _classify_issue_change("persistent", c_iss["code"], comparability, exclusive_sf_rules)
            issue_diffs.append({
                "change_type": "persistent",
                "classification": cls,
                "is_uncertain": uncertain,
                "certainty_reason": reason,
                "code": c_iss["code"],
                "name": c_iss["name"],
                "category": c_iss["category"],
                "severity": c_iss["severity"],
                "url": c_iss["url"],
                "previous_url": p_iss["url"],
                "current_url": c_iss["url"],
                "previous_value": prev_val,
                "current_value": curr_val,
                "applicable_rule": c_iss["code"],
                "rule_threshold": thresh,
                "validation_status": "violated",
                "previous_evidence": p_iss["message"],
                "current_evidence": c_iss["message"],
                "explanation": "This issue remains present across both crawls (even if the field value changed).",
            })

    sev_rank = {"critical": 0, "warning": 1, "info": 2}
    i_rank = {"NEW": 0, "VERIFIED_FIXED": 1, "POSSIBLY_NEW": 2, "POSSIBLY_FIXED": 3, "PERSISTENT": 4}
    issue_diffs.sort(key=lambda x: (i_rank.get(x["classification"], 9), sev_rank.get(x["severity"], 9), x["code"], x["url"]))

    prev_sum = _run_summary(prev_data, prev_render)
    curr_sum = _run_summary(curr_data, curr_render)
    ps = prev_sum["health_score"]
    cs = curr_sum["health_score"]
    if ps is not None and cs is not None:
        delta = round(cs - ps, 1)
        direction = "improved" if delta > 0 else ("regressed" if delta < 0 else "unchanged")
    else:
        delta = None
        direction = "unavailable"

    score_warning: str | None = None
    if not comparability["is_mode_compatible"]:
        score_warning = (
            "Health Score difference is NOT directly comparable because crawl modes or "
            "JavaScript rendering coverage differ between runs."
        )
    elif not comparability["is_ruleset_compatible"]:
        score_warning = (
            "Health Score difference should be treated cautiously because ruleset version "
            "or rule coverage differs (or is unverified) between runs."
        )

    return {
        "domain": curr_data.domain,
        "comparability": comparability,
        "previous_run": prev_sum,
        "current_run": curr_sum,
        "health_score": {
            "previous": ps,
            "current": cs,
            "delta_points": delta,
            "direction": direction,
            "display_direction": direction if comparability["is_fully_comparable"] else "not_comparable",
            "mode_compatible": comparability["is_mode_compatible"],
            "is_comparable": comparability["is_fully_comparable"],
            "warning": score_warning,
        },
        "summary": {
            "new_pages": new_pages,
            "removed_pages": removed_pages,
            "changed_pages": changed_pages,
            "unchanged_pages": unchanged_pages,
            "fixed_issues": fixed_issues,
            "new_issues": new_issues,
            "persistent_issues": persistent_issues,
            "confirmed_fixed_issues": verified_fixed,
            "verified_fixed_issues": verified_fixed,
            "reclassified_persistent_issues": reclassified_persistent,
            "possibly_fixed_issues": possibly_fixed,
            "confirmed_new_issues": confirmed_new,
            "possibly_new_issues": possibly_new,
            "uncertain_issues": possibly_fixed + possibly_new,
            "total_compared_pages": len(page_diffs),
            "total_compared_issues": len(issue_diffs),
        },
        "pages": page_diffs,
        "issues": issue_diffs,
    }
