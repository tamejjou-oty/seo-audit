"""Data preparation layer for the PDF reporting system.

Aggregates stored crawl statistics, on-page SEO signals, hyperlink topology,
and detected diagnostic issues for an audit run into an AuditReportData container.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from engine.analyzer.models import IssueCategory
from engine.analyzer.rules._helpers import (
    has_http_or_network_error,
    is_redirecting_page,
    is_robots_blocked,
)
from engine.storage.repositories import (
    AuditRunRepository,
    IssueRepository,
    LinkRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
    SiteArtifactRepository,
)

if TYPE_CHECKING:
    from engine.storage.database import DatabaseManager
    from engine.storage.models import (
        AuditRun,
        IssueRecord,
        LinkRecord,
        PageRecord,
        PageSeoMetadata,
        Project,
        SiteArtifactRecord,
    )


def classify_page_status(page: PageRecord) -> str:
    """Classify a crawled page into one mutually exclusive report bucket.

    Returns one of: ``'blocked'``, ``'error'``, ``'redirect'``, ``'success'``.
    """
    if is_robots_blocked(page):
        return "blocked"
    if has_http_or_network_error(page):
        return "error"
    if is_redirecting_page(page):
        return "redirect"
    if page.success:
        return "success"
    return "error"


def classify_indexability(
    page: PageRecord,
    meta: PageSeoMetadata | None = None,
) -> tuple[str, str]:
    """Return Screaming Frog-compatible (Indexability, Indexability Status) for a URL."""
    if is_robots_blocked(page):
        return ("Non-Indexable", "Blocked by robots.txt")
    if has_http_or_network_error(page):
        code = getattr(page, "status_code", None)
        return ("Non-Indexable", f"HTTP {code}" if code else "Error")
    if is_redirecting_page(page):
        return ("Non-Indexable", "Redirected")

    reasons: list[str] = []
    if meta is not None:
        canon = (getattr(meta, "canonical_url", None) or "").strip()
        if canon:
            page_cmp = (getattr(page, "final_url", None) or page.url).strip().rstrip("/").lower()
            canon_cmp = canon.rstrip("/").lower()
            if canon_cmp != page_cmp:
                reasons.append("Canonicalised")
        directives = {d.strip().lower() for d in (getattr(meta, "robots_directives", None) or [])}
        if "noindex" in directives or "none" in directives:
            reasons.append("noindex")

    if getattr(page, "headers", None):
        for k, v in page.headers.items():
            if k.lower() == "x-robots-tag":
                v_low = str(v).lower()
                if ("noindex" in v_low or "none" in v_low) and "noindex" not in reasons:
                    reasons.append("noindex")
                break

    if reasons:
        return ("Non-Indexable", ",".join(reasons))
    return ("Indexable", "")


def estimate_pixel_width(text: str) -> int:
    """Estimate Google SERP pixel width for a title or meta description (Arial ~18-20px approx)."""
    if not text:
        return 0
    total = 0.0
    for ch in text:
        if ch in "ilIj.,:;'!|":
            total += 4.5
        elif ch in "fjt()[] ":
            total += 5.5
        elif ch in "MWmw@%#":
            total += 13.5
        elif ch.isupper():
            total += 10.5
        else:
            total += 8.6
    return int(round(total))


def compute_health_score(
    critical_count: int,
    warning_count: int,
    total_pages: int,
) -> float | int | None:
    """Compute the deterministic 0-100 Health Score from critical and warning counts.

    INFO findings are intentionally excluded from the score penalty.
    Formula: clamp(100 - (((crit * 5.0) + (warn * 1.5)) / max(1, pages)) * 10.0, 0, 100)
    """
    if total_pages <= 0:
        return None
    penalty = (critical_count * 5.0) + (warning_count * 1.5)
    deduction = (penalty / max(1, total_pages)) * 10.0
    raw_score = 100.0 - deduction
    clamped = max(0.0, min(100.0, raw_score))
    rounded = round(clamped, 1)
    return int(rounded) if rounded.is_integer() else rounded


_OVERLAP_PENALTY_GROUPS: dict[str, str] = {
    # Prevent double-penalizing the exact same underlying element on a page
    "insecure_image": "mixed_content_passive",
    "product_schema_missing_offers": "schema_missing_required",
}

_NOTICE_LEVEL_RULES: frozenset[str] = frozenset(
    {
        "title_too_long",
        "title_too_short",
        "meta_description_too_long",
        "meta_description_too_short",
        "h1_duplicate",
        "internal_link_nofollow",
        "canonical_missing",
        "noindex_directive",
        "low_text_ratio",
    }
)


def _norm_canonical_key(url: str) -> str:
    return url.strip().rstrip("/").lower()


def compute_template_adjusted_score(
    issues: list[IssueRecord],
    total_pages: int,
    canonical_by_page_id: dict[int, str] | None = None,
) -> float | int | None:
    """Compute a fair, linear, de-duplicated 0-100 diagnostic score.

    Every deduction is directly proportional to the real fraction of crawled
    pages affected (no sqrt amplification of 1-page bugs):
      - critical group: 24.0 pts * (unique_affected_pages / total_pages)
      - warning group:   8.0 pts * (unique_affected_pages / total_pages)
      - info / notice / optional / ai_search: 0.0 pts

    Overlapping secondary rules covering the same underlying element
    (e.g. insecure_image + mixed_content_passive) are grouped so they are
    never penalized twice.
    """
    if total_pages <= 0:
        return None
    if not issues:
        return 100

    group_sev: dict[str, str] = {}
    group_pages: dict[str, set[object]] = defaultdict(set)
    group_hits: dict[str, int] = defaultdict(int)
    canon_map = canonical_by_page_id or {}
    for iss in issues:
        sev = (iss.severity or "").lower().strip()
        code = (iss.code or "").strip()
        cat = (iss.category or "").lower().strip()
        if (
            sev not in ("critical", "warning")
            or not code
            or code in _NOTICE_LEVEL_RULES
            or cat == "ai_search"
        ):
            continue
        grp = _OVERLAP_PENALTY_GROUPS.get(code, code)
        if group_sev.get(grp) != "critical":
            group_sev[grp] = sev
        if iss.page_id is not None:
            # Deduplicate parameterized URL variants sharing the same canonical page
            canon_url = canon_map.get(iss.page_id)
            key: object = _norm_canonical_key(canon_url) if canon_url else iss.page_id
            group_pages[grp].add(key)
        group_hits[grp] += 1

    total_deduction = 0.0
    for grp, sev in group_sev.items():
        affected = len(group_pages[grp]) if group_pages[grp] else min(group_hits[grp], total_pages)
        ratio = min(1.0, max(0.0, affected / max(1, total_pages)))
        weight = 24.0 if sev == "critical" else 8.0
        total_deduction += weight * ratio

    clamped = max(0.0, min(100.0, 100.0 - total_deduction))
    rounded = round(clamped, 1)
    return int(rounded) if rounded.is_integer() else rounded


def score_to_grade(score: float | int | None) -> str:
    """Convert a 0-100 score to an executive letter grade."""
    if score is None:
        return "N/A"
    s = float(score)
    if s >= 90.0:
        return "A"
    if s >= 80.0:
        return "B"
    if s >= 70.0:
        return "C"
    if s >= 60.0:
        return "D"
    return "F"


def compute_benchmark_scorecard(
    issues: list[IssueRecord],
    total_pages: int,
    canonical_by_page_id: dict[int, str] | None = None,
) -> dict[str, object]:
    """Compute a MyToolStudio-style check-based scorecard across all active rules.

    Reports:
    - total_checks, passed_checks, error_checks, warning_checks, notice_checks
    - overall benchmark_score (0-100) and benchmark_grade (A-F)
    - module_scores dict mapping display module names to 0-100 scores
    """
    from engine.analyzer.rules import ALL_RULES

    total_checks = len(ALL_RULES)
    if total_pages <= 0:
        return {
            "total_checks": total_checks,
            "passed_checks": 0,
            "error_checks": 0,
            "warning_checks": 0,
            "notice_checks": 0,
            "benchmark_score": None,
            "benchmark_grade": "N/A",
            "module_scores": {},
        }

    # Map sub-codes emitted by composite rules back to canonical rule category
    cat_by_code = {r.code: r.category.value for r in ALL_RULES}
    cat_by_code.update(
        {
            "title_too_long": "content",
            "title_too_short": "content",
            "meta_description_too_long": "content",
            "meta_description_too_short": "content",
            "mixed_content_active": "security",
            "mixed_content_passive": "security",
        }
    )

    findings_by_code: dict[str, list[IssueRecord]] = defaultdict(list)
    for iss in issues:
        findings_by_code[iss.code].append(iss)

    err_rules: set[str] = set()
    warn_rules: set[str] = set()
    info_rules: set[str] = set()
    for code, items in findings_by_code.items():
        sevs = {(i.severity or "").lower().strip() for i in items}
        if "critical" in sevs:
            err_rules.add(code)
        elif "warning" in sevs:
            warn_rules.add(code)
        elif "info" in sevs:
            info_rules.add(code)

    failed_or_noted_active = {r.code for r in ALL_RULES if r.code in findings_by_code}
    passed_checks = max(0, total_checks - len(failed_or_noted_active))

    # Ratio-based scoring per category: average check health (1.0 pass, minus weighted ratio)
    module_names = {
        "indexability": "Crawl & Indexability",
        "content": "Content, Titles & Headings",
        "links": "Internal Links",
        "http": "HTTP & Response",
        "performance": "Speed & Delivery",
        "images": "Images & Assets",
        "security": "Security & HTTPS",
        "social": "Social Metadata",
        "structured_data": "Structured Data",
        "international": "International & Hreflang",
        "cms_ecommerce": "CMS & E-Commerce",
        "ai_search": "AI Search / GEO",
        "accessibility": "Accessibility",
    }

    rules_by_cat: dict[str, list[str]] = defaultdict(list)
    for r in ALL_RULES:
        rules_by_cat[r.category.value].append(r.code)

    module_scores: dict[str, float] = {}
    for cat_key, cat_rules in rules_by_cat.items():
        if cat_key == "ai_search":
            # Optional AI/GEO checks never penalize
            module_scores[module_names.get(cat_key, cat_key)] = 100.0
            continue
        mod_deduction = 0.0
        seen_grps: set[str] = set()
        for r_code in cat_rules:
            if r_code in _NOTICE_LEVEL_RULES:
                continue
            items = findings_by_code.get(r_code, [])
            if not items:
                continue
            grp = _OVERLAP_PENALTY_GROUPS.get(r_code, r_code)
            if grp in seen_grps:
                continue
            seen_grps.add(grp)
            sevs = {(i.severity or "").lower().strip() for i in items}
            if "critical" in sevs:
                max_pts = 24.0
            elif "warning" in sevs:
                max_pts = 8.0
            else:
                continue
            unique_pages = {i.page_id for i in items if i.page_id is not None}
            affected = len(unique_pages) if unique_pages else 1
            ratio = min(1.0, affected / max(1, total_pages))
            mod_deduction += max_pts * ratio
        module_scores[module_names.get(cat_key, cat_key)] = round(max(0.0, 100.0 - mod_deduction), 1)

    overall_score = compute_template_adjusted_score(issues, total_pages, canonical_by_page_id)
    overall_clean = overall_score if overall_score is not None else 100

    return {
        "total_checks": total_checks,
        "passed_checks": passed_checks,
        "error_checks": len(err_rules),
        "warning_checks": len(warn_rules),
        "notice_checks": len(info_rules),
        "benchmark_score": overall_clean,
        "benchmark_grade": score_to_grade(overall_clean),
        "module_scores": module_scores,
    }


@dataclass
class AuditReportData:
    """Consolidated and pre-indexed dataset used by report generators."""

    audit_run: AuditRun
    project: Project | None
    domain: str
    seed_url: str
    audit_date: str
    pages: list[PageRecord] = field(default_factory=list)
    metadata: dict[int, PageSeoMetadata] = field(default_factory=dict)
    links: list[LinkRecord] = field(default_factory=list)
    issues: list[IssueRecord] = field(default_factory=list)
    site_artifacts: list[SiteArtifactRecord] = field(default_factory=list)

    # Pre-indexed lookups
    pages_by_id: dict[int, PageRecord] = field(default_factory=dict)
    pages_by_url: dict[str, PageRecord] = field(default_factory=dict)
    issues_by_category: dict[str, list[IssueRecord]] = field(default_factory=dict)
    issues_by_severity: dict[str, list[IssueRecord]] = field(default_factory=dict)
    issues_by_code: dict[str, list[IssueRecord]] = field(default_factory=dict)

    # Computed statistics
    total_pages_crawled: int = 0
    successful_pages_count: int = 0
    error_pages_count: int = 0
    redirect_pages_count: int = 0
    blocked_pages_count: int = 0
    pages_with_issues_count: int = 0
    total_issues_count: int = 0
    critical_issues_count: int = 0
    warning_issues_count: int = 0
    info_issues_count: int = 0
    health_score: float | int | None = None
    template_adjusted_score: float | int | None = None
    unique_warning_rules_count: int = 0
    unique_critical_rules_count: int = 0
    passed_checks_count: int = 0
    total_checks_count: int = 0
    benchmark_score: float | int | None = None
    benchmark_grade: str = "N/A"
    module_scores: dict[str, float] = field(default_factory=dict)


class ReportDataLoader:
    """Loads and computes reporting metrics from SQLite storage."""

    @classmethod
    def load(cls, db: DatabaseManager, audit_run_id: str) -> AuditReportData:
        """Fetch all stored audit entities and construct an AuditReportData container.

        Raises:
            ValueError: If audit_run_id does not exist.
        """
        audit_repo = AuditRunRepository(db)
        audit_run = audit_repo.get_audit_run_by_id(audit_run_id)
        if audit_run is None:
            raise ValueError(f"Audit run '{audit_run_id}' not found")

        # Load project metadata if present
        proj_repo = ProjectRepository(db)
        project = None
        if audit_run.project_id:
            project = proj_repo.get_project_by_id(audit_run.project_id)

        # Domain extraction
        domain = project.domain if project and project.domain else ""
        if not domain and audit_run.seed_url:
            parsed = urlparse(audit_run.seed_url)
            domain = parsed.netloc or audit_run.seed_url
        if not domain:
            domain = "unknown-domain"

        # Format audit date
        raw_date = audit_run.completed_at or audit_run.started_at
        try:
            dt = datetime.fromisoformat(raw_date)
            audit_date = dt.strftime("%B %d, %Y")
        except Exception:
            audit_date = datetime.now(timezone.utc).strftime("%B %d, %Y")

        # Load pages, metadata, links, issues
        page_repo = PageRepository(db)
        meta_repo = PageSeoMetadataRepository(db)
        link_repo = LinkRepository(db)
        issue_repo = IssueRepository(db)

        pages = page_repo.list_pages(audit_run_id)
        metadata_list = meta_repo.list_metadata_for_audit(audit_run_id)
        metadata_map = {m.page_id: m for m in metadata_list}
        links = link_repo.get_links_for_audit(audit_run_id)
        issues = issue_repo.list_issues_for_audit(audit_run_id)
        site_artifacts: list[SiteArtifactRecord] = []
        try:
            site_artifacts = SiteArtifactRepository(db).list_artifacts(audit_run_id)
        except Exception:
            site_artifacts = []

        pages_by_id = {p.id: p for p in pages if p.id is not None}
        pages_by_url = {p.url: p for p in pages}

        # Index issues with pre-seeded standard categories and severities
        by_cat: dict[str, list[IssueRecord]] = defaultdict(list)
        by_sev: dict[str, list[IssueRecord]] = defaultdict(list)
        by_code: dict[str, list[IssueRecord]] = defaultdict(list)

        for c in IssueCategory:
            by_cat[c.value] = []
        for s in ("critical", "warning", "info"):
            by_sev[s] = []

        pages_with_issues: set[int] = set()

        for iss in issues:
            cat = iss.category.lower().strip()
            sev = iss.severity.lower().strip()
            code = iss.code.strip()

            by_cat[cat].append(iss)
            by_sev[sev].append(iss)
            by_code[code].append(iss)

            if iss.page_id is not None:
                pages_with_issues.add(iss.page_id)

        total_pages = len(pages)
        success_pages = 0
        error_pages = 0
        redirect_pages = 0
        blocked_pages = 0
        for page in pages:
            bucket = classify_page_status(page)
            if bucket == "blocked":
                blocked_pages += 1
            elif bucket == "error":
                error_pages += 1
            elif bucket == "redirect":
                redirect_pages += 1
            else:
                success_pages += 1

        crit_count = len(by_sev.get("critical", []))
        warn_count = len(by_sev.get("warning", []))
        info_count = len(by_sev.get("info", []))
        total_issues = len(issues)

        # Health score calculation (0 - 100, or None if total_pages == 0)
        canon_by_pid = {
            pid: m.canonical_url
            for pid, m in metadata_map.items()
            if m.canonical_url and str(m.canonical_url).strip()
        }
        health_score = compute_health_score(crit_count, warn_count, total_pages)
        template_adjusted_score = compute_template_adjusted_score(
            issues, total_pages, canon_by_pid
        )
        # Use the fair, linear, de-duplicated score as the primary Health Score
        # shown consistently across UI, Client PDF, Developer PDF, and XLSX.
        primary_health_score = template_adjusted_score if template_adjusted_score is not None else health_score
        unique_crit_rules = len({i.code for i in by_sev.get("critical", [])})
        unique_warn_rules = len({i.code for i in by_sev.get("warning", [])})
        scorecard = compute_benchmark_scorecard(issues, total_pages, canon_by_pid)

        return AuditReportData(
            audit_run=audit_run,
            project=project,
            domain=domain,
            seed_url=audit_run.seed_url,
            audit_date=audit_date,
            pages=pages,
            metadata=metadata_map,
            links=links,
            issues=issues,
            site_artifacts=site_artifacts,
            pages_by_id=pages_by_id,
            pages_by_url=pages_by_url,
            issues_by_category=dict(by_cat),
            issues_by_severity=dict(by_sev),
            issues_by_code=dict(by_code),
            total_pages_crawled=total_pages,
            successful_pages_count=success_pages,
            error_pages_count=error_pages,
            redirect_pages_count=redirect_pages,
            blocked_pages_count=blocked_pages,
            pages_with_issues_count=len(pages_with_issues),
            total_issues_count=total_issues,
            critical_issues_count=crit_count,
            warning_issues_count=warn_count,
            info_issues_count=info_count,
            health_score=primary_health_score,
            template_adjusted_score=template_adjusted_score,
            unique_warning_rules_count=unique_warn_rules,
            unique_critical_rules_count=unique_crit_rules,
            passed_checks_count=int(scorecard["passed_checks"]),  # type: ignore[arg-type]
            total_checks_count=int(scorecard["total_checks"]),  # type: ignore[arg-type]
            benchmark_score=scorecard["benchmark_score"],  # type: ignore[arg-type]
            benchmark_grade=str(scorecard["benchmark_grade"]),
            module_scores=dict(scorecard["module_scores"]),  # type: ignore[arg-type]
        )
