"""Data preparation layer for the PDF reporting system.

Aggregates stored crawl statistics, on-page SEO signals, hyperlink topology,
and detected diagnostic issues for an audit run into an AuditReportData container.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from engine.analyzer.models import IssueCategory
from engine.storage.repositories import (
    AuditRunRepository,
    IssueRepository,
    LinkRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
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
    )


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
    pages_with_issues_count: int = 0
    total_issues_count: int = 0
    critical_issues_count: int = 0
    warning_issues_count: int = 0
    info_issues_count: int = 0
    health_score: float | int | None = None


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
        success_pages = sum(1 for p in pages if p.success)
        error_pages = sum(
            1 for p in pages
            if not p.success or (p.status_code is not None and p.status_code >= 400)
        )
        redirect_pages = sum(
            1 for p in pages
            if p.is_redirect or (p.status_code is not None and 300 <= p.status_code < 400)
        )

        crit_count = len(by_sev.get("critical", []))
        warn_count = len(by_sev.get("warning", []))
        info_count = len(by_sev.get("info", []))
        total_issues = len(issues)

        # Health score calculation (0 - 100, or None if total_pages == 0)
        if total_pages == 0:
            health_score: float | int | None = None
        else:
            # Formula: clamp(100 - (((crit * 5.0) + (warn * 1.5)) / max(1, pages)) * 10.0, 0, 100)
            penalty = (crit_count * 5.0) + (warn_count * 1.5)
            deduction = (penalty / max(1, total_pages)) * 10.0
            raw_score = 100.0 - deduction
            clamped = max(0.0, min(100.0, raw_score))
            rounded = round(clamped, 1)
            health_score = int(rounded) if rounded.is_integer() else rounded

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
            pages_by_id=pages_by_id,
            pages_by_url=pages_by_url,
            issues_by_category=dict(by_cat),
            issues_by_severity=dict(by_sev),
            issues_by_code=dict(by_code),
            total_pages_crawled=total_pages,
            successful_pages_count=success_pages,
            error_pages_count=error_pages,
            redirect_pages_count=redirect_pages,
            pages_with_issues_count=len(pages_with_issues),
            total_issues_count=total_issues,
            critical_issues_count=crit_count,
            warning_issues_count=warn_count,
            info_issues_count=info_count,
            health_score=health_score,
        )
