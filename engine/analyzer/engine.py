"""Central SEO Analysis Engine runner.

Loads stored crawl datasets into an AuditAnalysisContext, executes registered
or selected technical SEO rules, deduplicates findings, and persists structured
IssueRecord instances via IssueRepository.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Sequence

from engine.analyzer.models import AuditAnalysisContext, Finding
from engine.analyzer.registry import RuleRegistry, create_default_registry
from engine.storage.repositories import (
    AuditRunRepository,
    IssueRepository,
    LinkRepository,
    PageRepository,
    PageSeoMetadataRepository,
    SiteArtifactRepository,
    SubresourceRepository,
)

if TYPE_CHECKING:
    from engine.analyzer.base import BaseRule
    from engine.storage.database import DatabaseManager
    from engine.storage.models import IssueRecord

logger = logging.getLogger(__name__)


class AnalysisEngine:
    """Central runner for evaluating technical SEO rules against stored crawl data.

    Decouples rule evaluation logic from SQL queries and database writes.
    """

    def __init__(
        self,
        db: DatabaseManager,
        registry: RuleRegistry | None = None,
    ) -> None:
        self.db = db
        self.registry = registry if registry is not None else create_default_registry()
        # Rule codes that raised during the most recent run_analysis() call.
        self.last_rule_errors: dict[str, str] = {}

    def load_context(self, audit_run_id: str) -> AuditAnalysisContext:
        """Load and index all stored pages, metadata, and links for an audit run.

        Raises:
            ValueError: If audit_run_id does not exist.
        """
        audit_repo = AuditRunRepository(self.db)
        audit_run = audit_repo.get_audit_run_by_id(audit_run_id)
        if audit_run is None:
            raise ValueError(f"Audit run '{audit_run_id}' not found")

        page_repo = PageRepository(self.db)
        meta_repo = PageSeoMetadataRepository(self.db)
        link_repo = LinkRepository(self.db)
        subresource_repo = SubresourceRepository(self.db)

        pages = page_repo.list_pages(audit_run_id)
        metadata_list = meta_repo.list_metadata_for_audit(audit_run_id)
        metadata_map = {m.page_id: m for m in metadata_list}
        links = link_repo.get_links_for_audit(audit_run_id)
        subresources = subresource_repo.get_subresources_for_audit(audit_run_id)
        site_artifacts = []
        try:
            site_artifacts = SiteArtifactRepository(self.db).list_artifacts(audit_run_id)
        except Exception as exc:
            logger.debug("site_artifacts table unavailable or empty: %s", exc)

        return AuditAnalysisContext(
            audit_run_id=audit_run_id,
            pages=pages,
            metadata_by_page_id=metadata_map,
            links=links,
            subresources=subresources,
            site_artifacts=site_artifacts,
        )

    def run_analysis(
        self,
        audit_run_id: str,
        rule_codes: Sequence[str] | None = None,
        *,
        persist: bool = True,
    ) -> list[IssueRecord]:
        """Execute SEO analysis rules against stored crawl data.

        Args:
            audit_run_id: The audit run ID to analyze.
            rule_codes: Optional subset of rule codes to run (None = all enabled rules).
            persist: Whether to insert generated findings into the issues table.

        Returns:
            List of generated IssueRecord instances.
        """
        context = self.load_context(audit_run_id)
        rules: list[BaseRule] = self.registry.select_rules(rule_codes)

        logger.info(
            "Running %d SEO analysis rule(s) for audit run '%s'",
            len(rules),
            audit_run_id,
        )

        raw_findings: list[Finding] = []
        succeeded_codes: list[str] = []
        failed_rules: dict[str, str] = {}
        for rule in rules:
            try:
                results = rule.analyze(context)
                raw_findings.extend(results)
                succeeded_codes.append(rule.code)
            except Exception as exc:
                failed_rules[rule.code] = str(exc)
                logger.error(
                    "Rule '%s' raised an unexpected exception during audit %s: %s",
                    rule.code,
                    audit_run_id,
                    exc,
                    exc_info=True,
                )
        self.last_rule_errors = failed_rules

        # Deduplicate findings to prevent repeated reports for same page and rule
        deduped_findings: list[Finding] = []
        seen_keys: set[tuple[object, ...]] = set()

        for f in raw_findings:
            dedup_key = (
                f.page_id,
                f.code,
                f.details.get("target_url") or f.affected_url or "",
                f.message if f.page_id is None else "",
            )
            if dedup_key not in seen_keys:
                seen_keys.add(dedup_key)
                deduped_findings.append(f)

        issues = [f.to_issue_record(audit_run_id) for f in deduped_findings]

        if persist:
            issue_repo = IssueRepository(self.db)
            # Replace results for every rule that ran successfully, even when it
            # produced zero findings, so stale issues disappear on re-analysis.
            # Rules that raised keep their previously persisted findings intact.
            persisted = issue_repo.replace_issues(
                audit_run_id,
                issues,
                replace_codes=list(dict.fromkeys(succeeded_codes)),
                allow_replace_completed=True,
            )
            logger.info("Persisted %d issues for audit run '%s'", len(persisted), audit_run_id)
            return persisted

        return issues
