"""Tests for Technical SEO Analyzer engine, rule registry, and built-in rules.

Verifies:
- Each implemented rule (Indexability, Content, Images, Links/HTTP).
- Missing, empty, duplicate, and thresholded metadata.
- Canonical and robots directive validations.
- Heading and image accessibility checks.
- Broken internal links, redirects, and redirect chain detection.
- Severity and category schema validation.
- Duplicate issue prevention per page and rule.
- Rule registry discovery and selective rule execution.
- End-to-end persistence of generated issues through IssueRepository.
- Safe handling of empty crawls and non-HTML pages.
- Complete isolation between multiple audit runs.
"""

from __future__ import annotations

from typing import Any

import pytest

from engine.analyzer.base import BaseRule
from engine.analyzer.engine import AnalysisEngine
from engine.analyzer.models import (
    AuditAnalysisContext,
    Finding,
    IssueCategory,
    IssueSeverity,
)
from engine.analyzer.registry import RuleRegistry, create_default_registry
from engine.analyzer.rules.content import (
    CharsetMissingRule,
    DuplicateH1Rule,
    H1MissingRule,
    H1MultipleRule,
    H2MissingRule,
    HeadingHierarchyRule,
    LanguageMissingRule,
    MetaDescriptionDuplicateRule,
    MetaDescriptionLengthRule,
    OversizedHtmlRule,
    ThinContentRule,
    TitleDuplicateRule,
    TitleEmptyRule,
    TitleLengthRule,
    TitleSameAsH1Rule,
    ViewportMissingRule,
)
from engine.analyzer.rules.http import SlowResponseRule
from engine.analyzer.rules.images import (
    ImageEmptyAltRule,
    ImageMissingAltRule,
    ImageMissingDimensionsRule,
    InsecureImageRule,
)
from engine.analyzer.rules.indexability import (
    CanonicalConflictingRule,
    CanonicalInvalidRule,
    CanonicalMissingRule,
    CanonicalMultipleRule,
    MetaDescriptionMissingRule,
    NoindexDirectiveRule,
    TitleMissingRule,
    UrlContainsUnderscoresRule,
    UrlContainsUppercaseRule,
    UrlTooLongRule,
    XRobotsTagNoindexRule,
)
from engine.analyzer.rules.links_http import (
    BrokenInternalLinkRule,
    EmptyAnchorTextRule,
    HttpErrorStatusRule,
    InsecureInternalLinkRule,
    InternalLinkRedirectRule,
    NofollowInternalLinkRule,
    OrphanPageRule,
    RedirectChainRule,
    TemporaryRedirectRule,
)
from engine.analyzer.rules.security import (
    MixedContentRule,
    SecurityHeadersRule,
)
from engine.analyzer.rules.social import (
    OpenGraphMissingRule,
    TwitterCardMissingRule,
)
from engine.crawler.crawler import CrawlConfig
from engine.crawler.html_parser import parse_html
from engine.storage.database import DatabaseManager
from engine.storage.models import (
    AuditStatus,
    LinkRecord,
    PageRecord,
    PageSeoMetadata,
    SubresourceRecord,
)
from engine.storage.repositories import (
    AuditRunRepository,
    IssueRepository,
    LinkRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
)


@pytest.fixture
def db() -> DatabaseManager:
    """Fixture providing an initialized shared in-memory database."""
    manager = DatabaseManager(":memory:")
    manager.initialize_database()
    yield manager
    manager.close()


@pytest.fixture
def project_id(db: DatabaseManager) -> str:
    """Fixture creating a test project."""
    repo = ProjectRepository(db)
    proj = repo.create_project(name="Test SEO Project", domain="example.com")
    return proj.id


@pytest.fixture
def audit_run_id(db: DatabaseManager, project_id: str) -> str:
    """Fixture creating a test audit run."""
    repo = AuditRunRepository(db)
    run = repo.create_audit_run(
        project_id=project_id,
        seed_url="https://example.com/",
        config=CrawlConfig(seed_url="https://example.com/"),
    )
    repo.update_status(run.id, AuditStatus.COMPLETED)
    return run.id


def _make_page(
    page_id: int,
    url: str,
    *,
    audit_run_id: str = "a1",
    status_code: int = 200,
    is_html: bool = True,
    success: bool = True,
    is_redirect: bool = False,
    redirect_count: int = 0,
    redirect_history: list[dict[str, Any]] | None = None,
    error: str | None = None,
    error_type: str | None = None,
    final_url: str | None = None,
    content_length: int = 0,
    headers: dict[str, Any] | None = None,
    response_time_ms: float = 0.0,
) -> PageRecord:
    return PageRecord(
        id=page_id,
        audit_run_id=audit_run_id,
        url=url,
        final_url=final_url or url,
        status_code=status_code,
        is_html=is_html,
        success=success,
        is_redirect=is_redirect,
        redirect_count=redirect_count,
        redirect_history=redirect_history or [],
        error=error,
        error_type=error_type,
        content_length=content_length,
        headers=headers or {},
        response_time_ms=response_time_ms,
    )


# =============================================================================
# 1. Rule Registry & Selective Execution Tests
# =============================================================================


def test_rule_registry_registration_and_lookup() -> None:
    """Verifies rule registration, retrieval by code, and listing."""
    registry = RuleRegistry()
    rule = TitleMissingRule()

    assert len(registry) == 0
    registry.register(rule)
    assert len(registry) == 1
    assert "title_missing" in registry
    assert registry.get_rule("title_missing") is rule
    assert registry.get_rule("non_existent") is None

    assert registry.unregister("title_missing") is True
    assert len(registry) == 0
    assert registry.unregister("title_missing") is False


def test_rule_registry_filter_by_category() -> None:
    """Verifies filtering rules by category."""
    registry = create_default_registry()
    indexability_rules = registry.get_rules_by_category(IssueCategory.INDEXABILITY)
    content_rules = registry.get_rules_by_category(IssueCategory.CONTENT)
    images_rules = registry.get_rules_by_category(IssueCategory.IMAGES)
    links_rules = registry.get_rules_by_category(IssueCategory.LINKS)
    http_rules = registry.get_rules_by_category(IssueCategory.HTTP)
    security_rules = registry.get_rules_by_category(IssueCategory.SECURITY)
    social_rules = registry.get_rules_by_category(IssueCategory.SOCIAL)
    structured_data_rules = registry.get_rules_by_category(IssueCategory.STRUCTURED_DATA)
    international_rules = registry.get_rules_by_category(IssueCategory.INTERNATIONAL)
    cms_ecommerce_rules = registry.get_rules_by_category(IssueCategory.CMS_ECOMMERCE)
    performance_rules = registry.get_rules_by_category(IssueCategory.PERFORMANCE)
    ai_search_rules = registry.get_rules_by_category(IssueCategory.AI_SEARCH)
    accessibility_rules = registry.get_rules_by_category(IssueCategory.ACCESSIBILITY)

    assert len(indexability_rules) == 21
    assert len(content_rules) == 19
    assert len(images_rules) == 8
    assert len(links_rules) == 8
    assert len(http_rules) == 4
    assert len(security_rules) == 2
    assert len(social_rules) == 3
    assert len(structured_data_rules) == 4
    assert len(international_rules) == 5
    assert len(cms_ecommerce_rules) == 5
    assert len(performance_rules) == 4
    assert len(ai_search_rules) == 4
    assert len(accessibility_rules) == 3
    assert len(registry) == 90


def test_selective_rule_execution() -> None:
    """Verifies executing only a specific subset of rules."""
    registry = create_default_registry()
    selected = registry.select_rules(["title_missing", "h1_missing"])
    assert len(selected) == 2
    assert {r.code for r in selected} == {"title_missing", "h1_missing"}


def test_disabled_rules_are_skipped() -> None:
    """Verifies that disabled rules are skipped when selecting all rules."""
    registry = RuleRegistry()
    r1 = TitleMissingRule()
    r2 = H1MissingRule()
    r2.enabled = False

    registry.register(r1)
    registry.register(r2)

    enabled_rules = registry.select_rules(None)
    assert len(enabled_rules) == 1
    assert enabled_rules[0].code == "title_missing"


# =============================================================================
# 2. Finding Model Validation & Severity Constraints
# =============================================================================


def test_finding_to_issue_record_severity_validation() -> None:
    """Verifies that finding severity must match critical, warning, or info."""
    f_valid = Finding(
        code="test_code",
        category=IssueCategory.INDEXABILITY,
        severity=IssueSeverity.CRITICAL,
        message="Valid finding",
    )
    rec = f_valid.to_issue_record("audit-1")
    assert rec.severity == "critical"
    assert rec.category == "indexability"

    f_invalid = Finding(
        code="test_code",
        category="content",
        severity="fatal",  # Invalid severity
        message="Invalid severity finding",
    )
    with pytest.raises(ValueError, match="Invalid severity 'fatal'"):
        f_invalid.to_issue_record("audit-1")


def test_finding_empty_fields_validation() -> None:
    """Verifies that code, category, and message cannot be empty."""
    with pytest.raises(ValueError, match="code cannot be empty"):
        Finding(code="", category="content", severity="warning", message="m").to_issue_record("a")

    with pytest.raises(ValueError, match="category cannot be empty"):
        Finding(code="c", category="", severity="warning", message="m").to_issue_record("a")

    with pytest.raises(ValueError, match="message cannot be empty"):
        Finding(code="c", category="content", severity="warning", message="").to_issue_record("a")


def test_duplicate_issue_prevention_on_same_page(db: DatabaseManager, audit_run_id: str) -> None:
    """Verifies that duplicate findings for the same page and rule are deduplicated."""
    p_repo = PageRepository(db)
    m_repo = PageSeoMetadataRepository(db)

    p = p_repo.insert_page(
        PageRecord(
            audit_run_id=audit_run_id,
            url="https://example.com/no-title",
            final_url="https://example.com/no-title",
            status_code=200,
            is_html=True,
            success=True,
        )
    )
    assert p.id is not None
    m_repo.insert_metadata(
        PageSeoMetadata(
            page_id=p.id,
            audit_run_id=audit_run_id,
            title=None,
            titles=[],
        )
    )

    # Custom rule that intentionally yields duplicates
    class DuplicateYieldingRule(BaseRule):
        code = "dup_test"
        name = "Duplicate Test"
        category = "content"
        default_severity = "warning"

        def analyze(self, ctx: AuditAnalysisContext) -> list[Finding]:
            return [
                Finding(
                    code="dup_test",
                    category="content",
                    severity="warning",
                    message="Msg",
                    page_id=p.id,
                ),
                Finding(
                    code="dup_test",
                    category="content",
                    severity="warning",
                    message="Msg",
                    page_id=p.id,
                ),
            ]

    registry = RuleRegistry([DuplicateYieldingRule()])
    engine = AnalysisEngine(db, registry)
    issues = engine.run_analysis(audit_run_id, persist=True)

    # Exactly 1 issue should be created, duplicate discarded
    assert len(issues) == 1
    assert issues[0].code == "dup_test"

    persisted = IssueRepository(db).list_issues_for_audit(audit_run_id)
    assert len(persisted) == 1


# =============================================================================
# 3. Indexability Rules Tests
# =============================================================================


def test_title_missing_rule() -> None:
    """Verifies detection of missing title tag on HTML pages."""
    p1 = _make_page(1, "https://example.com/1")
    p2 = _make_page(2, "https://example.com/2")
    m1 = PageSeoMetadata(page_id=1, audit_run_id="a1", title=None, titles=[])
    m2 = PageSeoMetadata(page_id=2, audit_run_id="a1", title="Valid Title", titles=["Valid Title"])

    ctx = AuditAnalysisContext(
        audit_run_id="a1", pages=[p1, p2], metadata_by_page_id={1: m1, 2: m2}
    )
    findings = TitleMissingRule().analyze(ctx)

    assert len(findings) == 1
    assert findings[0].code == "title_missing"
    assert findings[0].page_id == 1
    assert findings[0].severity == IssueSeverity.CRITICAL


def test_meta_description_missing_rule() -> None:
    """Verifies detection of missing meta description."""
    p = _make_page(1, "https://example.com/")
    m = PageSeoMetadata(page_id=1, audit_run_id="a1", meta_description=None, meta_descriptions=[])

    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[p], metadata_by_page_id={1: m})
    findings = MetaDescriptionMissingRule().analyze(ctx)

    assert len(findings) == 1
    assert findings[0].code == "meta_description_missing"
    assert findings[0].severity == IssueSeverity.WARNING


def test_noindex_directive_rule() -> None:
    """Verifies detection of noindex robots directive."""
    p = _make_page(1, "https://example.com/")
    m = PageSeoMetadata(page_id=1, audit_run_id="a1", robots_directives=["noindex", "nofollow"])

    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[p], metadata_by_page_id={1: m})
    findings = NoindexDirectiveRule().analyze(ctx)

    assert len(findings) == 1
    assert findings[0].code == "noindex_directive"
    assert "noindex" in findings[0].details["directives"]


def test_x_robots_noindex_rule_directives_detection() -> None:
    """Verifies directive token parsing for XRobotsTagNoindexRule across variations."""
    rule = XRobotsTagNoindexRule()

    # 1. Standard noindex
    p1 = _make_page(1, "https://example.com/p1", headers={"x-robots-tag": "noindex"})
    f1 = rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p1]))
    assert len(f1) == 1
    assert f1[0].code == "x_robots_noindex"
    assert f1[0].severity == IssueSeverity.WARNING
    assert f1[0].category == IssueCategory.INDEXABILITY
    assert f1[0].details["matched_directives"] == ["noindex"]
    assert f1[0].details["user_agents"] == []

    # 2. Combined noarchive, noindex, nofollow
    p2 = _make_page(2, "https://example.com/p2", headers={"X-Robots-Tag": "noarchive, noindex, nofollow"})
    f2 = rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p2]))
    assert len(f2) == 1
    assert f2[0].details["matched_directives"] == ["noindex"]

    # 3. none directive (equivalent to noindex + nofollow)
    p3 = _make_page(3, "https://example.com/p3", headers={"x-robots-tag": "none"})
    f3 = rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p3]))
    assert len(f3) == 1
    assert f3[0].details["matched_directives"] == ["none"]

    # 4. Case-insensitive NoIndex
    p4 = _make_page(4, "https://example.com/p4", headers={"X-ROBOTS-TAG": "NoIndex"})
    f4 = rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p4]))
    assert len(f4) == 1
    assert f4[0].details["matched_directives"] == ["NoIndex"]

    # 5. googlebot: noindex
    p5 = _make_page(5, "https://example.com/p5", headers={"x-robots-tag": "googlebot: noindex"})
    f5 = rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p5]))
    assert len(f5) == 1
    assert f5[0].details["matched_directives"] == ["googlebot: noindex"]
    assert f5[0].details["user_agents"] == ["googlebot"]

    # 6. bingbot: noindex
    p6 = _make_page(6, "https://example.com/p6", headers={"x-robots-tag": "bingbot: noindex"})
    f6 = rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p6]))
    assert len(f6) == 1
    assert f6[0].details["user_agents"] == ["bingbot"]

    # 7. User-agent-prefixed none (googlebot: none)
    p7 = _make_page(7, "https://example.com/p7", headers={"x-robots-tag": "googlebot: none"})
    f7 = rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p7]))
    assert len(f7) == 1
    assert f7[0].details["matched_directives"] == ["googlebot: none"]
    assert f7[0].details["user_agents"] == ["googlebot"]

    # 17. Multiple header values in list (if client preserves multiple headers)
    p17 = _make_page(
        17,
        "https://example.com/p17",
        headers={"x-robots-tag": ["noarchive", "googlebot: noindex"]},
    )
    f17 = rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p17]))
    assert len(f17) == 1
    assert f17[0].details["matched_directives"] == ["googlebot: noindex"]
    assert f17[0].details["user_agents"] == ["googlebot"]


def test_x_robots_noindex_rule_non_matching_cases() -> None:
    """Verifies that non-noindex headers and substrings do not trigger findings."""
    rule = XRobotsTagNoindexRule()

    # 8. nofollow alone
    p8 = _make_page(8, "https://example.com/p8", headers={"x-robots-tag": "nofollow"})
    assert rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p8])) == []

    # 9. noarchive alone
    p9 = _make_page(9, "https://example.com/p9", headers={"x-robots-tag": "noarchive"})
    assert rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p9])) == []

    # 10. all alone
    p10 = _make_page(10, "https://example.com/p10", headers={"x-robots-tag": "all"})
    assert rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p10])) == []

    # 11. Missing header
    p11 = _make_page(11, "https://example.com/p11", headers={})
    assert rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p11])) == []

    # 12. Empty header
    p12 = _make_page(12, "https://example.com/p12", headers={"x-robots-tag": ""})
    assert rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p12])) == []

    # 13. Substring trap: text containing "noindex" as part of a larger token
    p13_a = _make_page(13, "https://example.com/a", headers={"x-robots-tag": "noindex_custom"})
    p13_b = _make_page(14, "https://example.com/b", headers={"x-robots-tag": "x-noindex"})
    p13_c = _make_page(15, "https://example.com/c", headers={"x-robots-tag": "noindex-directive"})
    ctx13 = AuditAnalysisContext(audit_run_id="a1", pages=[p13_a, p13_b, p13_c])
    assert rule.analyze(ctx13) == []


def test_x_robots_noindex_rule_non_html_and_details() -> None:
    """Verifies non-HTML resource detection and detailed Finding payload."""
    rule = XRobotsTagNoindexRule()

    # 14. Non-HTML resource (e.g. PDF) with X-Robots-Tag: noindex
    pdf_page = _make_page(
        99,
        "https://example.com/whitepaper.pdf",
        is_html=False,
        headers={"x-robots-tag": "noindex"},
    )
    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[pdf_page])
    findings = rule.analyze(ctx)

    assert len(findings) == 1
    f = findings[0]
    assert f.code == "x_robots_noindex"
    assert f.category == IssueCategory.INDEXABILITY
    assert f.severity == IssueSeverity.WARNING
    assert f.page_id == 99
    assert f.affected_url == "https://example.com/whitepaper.pdf"
    assert f.message == "HTTP X-Robots-Tag header contains a noindex directive."

    # 19. Structured details contain accurate source and matched directives
    assert f.details["x_robots_tag"] == "noindex"
    assert f.details["matched_directives"] == ["noindex"]
    assert f.details["header_source"] == "HTTP Response Header"
    assert f.details["user_agents"] == []


def test_x_robots_noindex_and_meta_robots_separation_and_coexistence(
    db: DatabaseManager, audit_run_id: str
) -> None:
    """Verifies that meta robots and X-Robots-Tag rules remain independent and co-exist."""
    # 15. Meta robots noindex without HTTP header does not trigger XRobotsTagNoindexRule
    p_meta = _make_page(1, "https://example.com/meta-only", headers={})
    m_meta = PageSeoMetadata(page_id=1, audit_run_id="a1", robots_directives=["noindex"])

    ctx_meta = AuditAnalysisContext(
        audit_run_id="a1", pages=[p_meta], metadata_by_page_id={1: m_meta}
    )
    assert XRobotsTagNoindexRule().analyze(ctx_meta) == []
    assert len(NoindexDirectiveRule().analyze(ctx_meta)) == 1

    # 16. Both HTTP header and meta robots noindex produce distinct findings without duplication
    p_repo = PageRepository(db)
    m_repo = PageSeoMetadataRepository(db)
    i_repo = IssueRepository(db)

    both_page = p_repo.insert_page(
        PageRecord(
            audit_run_id=audit_run_id,
            url="https://example.com/both-noindex",
            final_url="https://example.com/both-noindex",
            status_code=200,
            is_html=True,
            success=True,
            headers={"x-robots-tag": "noindex"},
        )
    )
    assert both_page.id is not None
    m_repo.insert_metadata(
        PageSeoMetadata(
            page_id=both_page.id,
            audit_run_id=audit_run_id,
            robots_directives=["noindex"],
        )
    )

    # 18 & 20. Run analysis, verify registration and database persistence
    registry = create_default_registry()
    matching_x = [r for r in registry.list_rules() if r.code == "x_robots_noindex"]
    assert len(matching_x) == 1
    assert isinstance(matching_x[0], XRobotsTagNoindexRule)

    engine = AnalysisEngine(db, registry)
    issues = engine.run_analysis(audit_run_id, persist=True)

    # Both findings must be generated and persisted independently
    codes = {iss.code for iss in issues if iss.page_id == both_page.id}
    assert "noindex_directive" in codes
    assert "x_robots_noindex" in codes

    persisted = i_repo.list_issues_for_audit(audit_run_id)
    persisted_codes = {iss.code for iss in persisted if iss.page_id == both_page.id}
    assert "noindex_directive" in persisted_codes
    assert "x_robots_noindex" in persisted_codes


def test_canonical_missing_rule() -> None:
    """Verifies detection of missing canonical tag."""
    p = _make_page(1, "https://example.com/")
    m = PageSeoMetadata(page_id=1, audit_run_id="a1", canonical_url=None, canonical_urls=[])

    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[p], metadata_by_page_id={1: m})
    findings = CanonicalMissingRule().analyze(ctx)

    assert len(findings) == 1
    assert findings[0].code == "canonical_missing"


def test_canonical_multiple_rule() -> None:
    """Verifies detection of multiple conflicting canonical tags."""
    p = _make_page(1, "https://example.com/")
    m = PageSeoMetadata(
        page_id=1,
        audit_run_id="a1",
        canonical_url="https://example.com/p1",
        canonical_urls=["https://example.com/p1", "https://example.com/p2"],
    )

    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[p], metadata_by_page_id={1: m})
    findings = CanonicalMultipleRule().analyze(ctx)

    assert len(findings) == 1
    assert findings[0].code == "canonical_multiple"
    assert findings[0].severity == IssueSeverity.CRITICAL
    assert findings[0].details["count"] == 2


def test_canonical_invalid_rule() -> None:
    """Verifies detection of invalid or malformed canonical URLs."""
    p = _make_page(1, "https://example.com/")
    m = PageSeoMetadata(
        page_id=1,
        audit_run_id="a1",
        canonical_url="javascript:void(0)",
        canonical_urls=["javascript:void(0)"],
    )

    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[p], metadata_by_page_id={1: m})
    findings = CanonicalInvalidRule().analyze(ctx)

    assert len(findings) == 1
    assert findings[0].code == "canonical_invalid"
    assert findings[0].severity == IssueSeverity.CRITICAL


def test_canonical_conflicting_rule() -> None:
    """Verifies detection of canonical pointing to error or redirecting page."""
    p_orig = _make_page(1, "https://example.com/page")
    p_err = _make_page(2, "https://example.com/dead", status_code=404, success=False)

    m = PageSeoMetadata(
        page_id=1,
        audit_run_id="a1",
        canonical_url="https://example.com/dead",
        canonical_urls=["https://example.com/dead"],
    )

    ctx = AuditAnalysisContext(
        audit_run_id="a1", pages=[p_orig, p_err], metadata_by_page_id={1: m}
    )
    findings = CanonicalConflictingRule().analyze(ctx)

    assert len(findings) == 1
    assert findings[0].code == "canonical_conflicting"
    assert findings[0].details["target_status"] == 404


def test_default_registry_reports_canonical_error_once_without_conflicting() -> None:
    """Verifies the default registry emits only canonical_points_to_error."""
    registry = create_default_registry()
    assert registry.get_rule("canonical_conflicting") is None

    p_orig = _make_page(1, "https://example.com/page")
    p_err = _make_page(2, "https://example.com/dead", status_code=404, success=False)
    meta = PageSeoMetadata(
        page_id=1,
        audit_run_id="a1",
        canonical_url="https://example.com/dead",
        canonical_urls=["https://example.com/dead"],
    )
    ctx = AuditAnalysisContext(
        audit_run_id="a1", pages=[p_orig, p_err], metadata_by_page_id={1: meta}
    )

    canonical_findings = [
        finding
        for rule in registry.list_rules()
        if rule.category == IssueCategory.INDEXABILITY
        for finding in rule.analyze(ctx)
        if finding.code.startswith("canonical")
    ]

    assert [f.code for f in canonical_findings] == ["canonical_points_to_error"]


def test_canonical_redirect_and_error_rules_are_mutually_exclusive() -> None:
    """Verifies a redirect ending in an error is reported only once, as an error."""
    registry = create_default_registry()
    p_orig = _make_page(1, "https://example.com/page")
    p_target = _make_page(
        2,
        "https://example.com/redirecting",
        status_code=404,
        success=False,
        is_redirect=True,
        redirect_count=1,
        redirect_history=[
            {
                "url": "https://example.com/redirecting",
                "status_code": 301,
                "target_url": "https://example.com/missing",
            }
        ],
        final_url="https://example.com/missing",
        error="HTTP 404: Not Found",
    )
    meta = PageSeoMetadata(
        page_id=1,
        audit_run_id="a1",
        canonical_url="https://example.com/redirecting",
        canonical_urls=["https://example.com/redirecting"],
    )
    ctx = AuditAnalysisContext(
        audit_run_id="a1", pages=[p_orig, p_target], metadata_by_page_id={1: meta}
    )

    canonical_findings = [
        finding
        for rule in registry.list_rules()
        if rule.category == IssueCategory.INDEXABILITY
        for finding in rule.analyze(ctx)
        if finding.code.startswith("canonical")
    ]

    assert [f.code for f in canonical_findings] == ["canonical_points_to_error"]


# =============================================================================
# 4. Content & Heading Rules Tests
# =============================================================================


def test_h1_missing_rule() -> None:
    """Verifies detection of missing <h1> heading."""
    p = _make_page(1, "https://example.com/")
    m = PageSeoMetadata(page_id=1, audit_run_id="a1", h1_count=0)

    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[p], metadata_by_page_id={1: m})
    findings = H1MissingRule().analyze(ctx)

    assert len(findings) == 1
    assert findings[0].code == "h1_missing"


def test_h1_multiple_rule() -> None:
    """Verifies detection of multiple <h1> headings."""
    p = _make_page(1, "https://example.com/")
    m = PageSeoMetadata(
        page_id=1,
        audit_run_id="a1",
        h1_count=2,
        headings=[{"level": 1, "text": "H1 One"}, {"level": 1, "text": "H1 Two"}],
    )

    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[p], metadata_by_page_id={1: m})
    findings = H1MultipleRule().analyze(ctx)

    assert len(findings) == 1
    assert findings[0].code == "h1_multiple"
    assert findings[0].details["h1_count"] == 2


def test_title_empty_rule() -> None:
    """Verifies detection of present but empty title tag."""
    p = _make_page(1, "https://example.com/")
    m = PageSeoMetadata(page_id=1, audit_run_id="a1", title="   ", titles=["   "])

    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[p], metadata_by_page_id={1: m})
    findings = TitleEmptyRule().analyze(ctx)

    assert len(findings) == 1
    assert findings[0].code == "title_empty"
    assert findings[0].severity == IssueSeverity.CRITICAL


def test_title_duplicate_rule() -> None:
    """Verifies detection of duplicate title tags across multiple pages."""
    p1 = _make_page(1, "https://example.com/p1")
    p2 = _make_page(2, "https://example.com/p2")
    m1 = PageSeoMetadata(
        page_id=1, audit_run_id="a1", title="Shared Title", titles=["Shared Title"]
    )
    m2 = PageSeoMetadata(
        page_id=2, audit_run_id="a1", title="shared title", titles=["shared title"]
    )

    ctx = AuditAnalysisContext(
        audit_run_id="a1", pages=[p1, p2], metadata_by_page_id={1: m1, 2: m2}
    )
    findings = TitleDuplicateRule().analyze(ctx)

    assert len(findings) == 2
    assert all(f.code == "title_duplicate" for f in findings)
    assert {f.page_id for f in findings} == {1, 2}


def test_title_duplicate_collapses_canonical_query_and_redirect_variants() -> None:
    """Duplicate titles collapse variants sharing a canonical identity."""
    pages = [
        _make_page(1, "https://example.com/shop/"),
        _make_page(2, "https://example.com/shop/?utm_source=chatgpt.com", final_url="https://example.com/shop/"),
        _make_page(
            3,
            "https://example.com/old-shop",
            final_url="https://example.com/shop/",
            is_redirect=True,
            redirect_count=1,
            redirect_history=[
                {
                    "url": "https://example.com/old-shop",
                    "status_code": 301,
                    "target_url": "https://example.com/shop/",
                }
            ],
        ),
        _make_page(4, "https://example.com/products"),
        _make_page(5, "https://example.com/products?utm_medium=cpc"),
    ]
    metadata = {
        1: PageSeoMetadata(
            page_id=1,
            audit_run_id="a1",
            title="Same Title",
            canonical_url="https://example.com/shop/",
        ),
        2: PageSeoMetadata(
            page_id=2,
            audit_run_id="a1",
            title="Same Title",
            canonical_url="https://example.com/shop/",
        ),
        3: PageSeoMetadata(page_id=3, audit_run_id="a1", title="Same Title"),
        4: PageSeoMetadata(
            page_id=4,
            audit_run_id="a1",
            title="Same Title",
            canonical_url="https://example.com/products",
        ),
        5: PageSeoMetadata(
            page_id=5,
            audit_run_id="a1",
            title="Same Title",
            canonical_url="https://example.com/products",
        ),
    }
    ctx = AuditAnalysisContext(
        audit_run_id="a1", pages=pages, metadata_by_page_id=metadata
    )

    findings = TitleDuplicateRule().analyze(ctx)

    assert len(findings) == 2
    assert {f.page_id for f in findings} == {1, 4}
    by_identity = {f.details["canonical_identity"]: f for f in findings}
    shop_finding = by_identity["https://example.com/shop/"]
    assert shop_finding.page_id == 1
    assert shop_finding.affected_url == "https://example.com/shop/"
    assert shop_finding.details["duplicate_count"] == 2
    assert shop_finding.details["duplicate_urls"] == ["https://example.com/products"]
    assert shop_finding.details["variant_urls"] == [
        "https://example.com/shop/",
        "https://example.com/shop/?utm_source=chatgpt.com",
        "https://example.com/old-shop",
    ]
    assert shop_finding.details["collapsed_variant_urls"] == [
        "https://example.com/shop/?utm_source=chatgpt.com",
        "https://example.com/old-shop",
    ]
    assert "shared with 1 other page(s)" in shop_finding.message


def test_duplicate_title_meta_description_and_h1_ignore_same_identity_variants() -> None:
    """Query and redirect variants of one canonical page are not duplicates."""
    pages = [
        _make_page(1, "https://example.com/shop/"),
        _make_page(2, "https://example.com/shop/?utm_source=chatgpt.com"),
        _make_page(
            3,
            "https://example.com/shop",
            final_url="https://example.com/shop/",
            is_redirect=True,
            redirect_count=1,
            redirect_history=[
                {
                    "url": "https://example.com/shop",
                    "status_code": 301,
                    "target_url": "https://example.com/shop/",
                }
            ],
        ),
    ]
    metadata = {
        1: PageSeoMetadata(
            page_id=1,
            audit_run_id="a1",
            title="Shop",
            meta_description="Shop description",
            h1_count=1,
            headings=[{"level": 1, "text": "Shop heading"}],
            canonical_url="https://example.com/shop/",
        ),
        2: PageSeoMetadata(
            page_id=2,
            audit_run_id="a1",
            title="Shop",
            meta_description="Shop description",
            h1_count=1,
            headings=[{"level": 1, "text": "Shop heading"}],
            canonical_url="https://example.com/shop/",
        ),
        3: PageSeoMetadata(
            page_id=3,
            audit_run_id="a1",
            title="Shop",
            meta_description="Shop description",
            h1_count=1,
            headings=[{"level": 1, "text": "Shop heading"}],
        ),
    }
    ctx = AuditAnalysisContext(
        audit_run_id="a1", pages=pages, metadata_by_page_id=metadata
    )

    assert TitleDuplicateRule().analyze(ctx) == []
    assert MetaDescriptionDuplicateRule().analyze(ctx) == []
    assert DuplicateH1Rule().analyze(ctx) == []


def test_duplicate_meta_description_and_h1_collapse_variants_per_identity() -> None:
    """Meta description and H1 duplicates report once per distinct identity."""
    pages = [
        _make_page(1, "https://example.com/a?s=1"),
        _make_page(2, "https://example.com/a?s=2"),
        _make_page(3, "https://example.com/b?s=1"),
        _make_page(4, "https://example.com/b?s=2"),
    ]
    metadata = {
        1: PageSeoMetadata(
            page_id=1,
            audit_run_id="a1",
            meta_description="Shared description",
            h1_count=1,
            headings=[{"level": 1, "text": "Shared heading"}],
            canonical_url="https://example.com/a",
        ),
        2: PageSeoMetadata(
            page_id=2,
            audit_run_id="a1",
            meta_description="Shared description",
            h1_count=1,
            headings=[{"level": 1, "text": "Shared heading"}],
            canonical_url="https://example.com/a",
        ),
        3: PageSeoMetadata(
            page_id=3,
            audit_run_id="a1",
            meta_description="Shared description",
            h1_count=1,
            headings=[{"level": 1, "text": "Shared heading"}],
            canonical_url="https://example.com/b",
        ),
        4: PageSeoMetadata(
            page_id=4,
            audit_run_id="a1",
            meta_description="Shared description",
            h1_count=1,
            headings=[{"level": 1, "text": "Shared heading"}],
            canonical_url="https://example.com/b",
        ),
    }
    ctx = AuditAnalysisContext(
        audit_run_id="a1", pages=pages, metadata_by_page_id=metadata
    )

    meta_findings = MetaDescriptionDuplicateRule().analyze(ctx)
    h1_findings = DuplicateH1Rule().analyze(ctx)

    assert {f.page_id for f in meta_findings} == {1, 3}
    assert {f.page_id for f in h1_findings} == {1, 3}
    assert all(f.details["duplicate_count"] == 2 for f in meta_findings)
    assert all(f.details["duplicate_count"] == 2 for f in h1_findings)
    finding_a = next(f for f in meta_findings if f.page_id == 1)
    assert finding_a.details["collapsed_variant_urls"] == [
        "https://example.com/a?s=2"
    ]
    finding_b = next(f for f in h1_findings if f.page_id == 3)
    assert finding_b.details["collapsed_variant_urls"] == [
        "https://example.com/b?s=2"
    ]


def test_meta_description_duplicate_rule() -> None:
    """Verifies detection of duplicate meta descriptions across multiple pages."""
    p1 = _make_page(1, "https://example.com/p1")
    p2 = _make_page(2, "https://example.com/p2")
    m1 = PageSeoMetadata(
        page_id=1, audit_run_id="a1", meta_description="A identical meta description"
    )
    m2 = PageSeoMetadata(
        page_id=2, audit_run_id="a1", meta_description="A identical meta description"
    )

    ctx = AuditAnalysisContext(
        audit_run_id="a1", pages=[p1, p2], metadata_by_page_id={1: m1, 2: m2}
    )
    findings = MetaDescriptionDuplicateRule().analyze(ctx)

    assert len(findings) == 2
    assert all(f.code == "meta_description_duplicate" for f in findings)


def test_title_length_rule_thresholds() -> None:
    """Verifies title too short and too long threshold detection."""
    p_short = _make_page(1, "https://example.com/short")
    p_long = _make_page(2, "https://example.com/long")
    p_ok = _make_page(3, "https://example.com/ok")

    m_short = PageSeoMetadata(page_id=1, audit_run_id="a1", title="Short")  # 5 chars (< 30)
    m_long = PageSeoMetadata(page_id=2, audit_run_id="a1", title="A" * 70)  # 70 chars (> 60)
    m_ok = PageSeoMetadata(page_id=3, audit_run_id="a1", title="A" * 45)    # 45 chars (optimal)

    ctx = AuditAnalysisContext(
        audit_run_id="a1",
        pages=[p_short, p_long, p_ok],
        metadata_by_page_id={1: m_short, 2: m_long, 3: m_ok},
    )
    findings = TitleLengthRule(min_length=30, max_length=60).analyze(ctx)

    assert len(findings) == 2
    codes = {f.code for f in findings}
    assert "title_too_short" in codes
    assert "title_too_long" in codes


def test_meta_description_length_rule_thresholds() -> None:
    """Verifies meta description too short and too long threshold detection."""
    p_short = _make_page(1, "https://example.com/short")
    p_long = _make_page(2, "https://example.com/long")

    m_short = PageSeoMetadata(
        page_id=1, audit_run_id="a1", meta_description="Short desc"
    )  # 10 chars (< 70)
    m_long = PageSeoMetadata(
        page_id=2, audit_run_id="a1", meta_description="B" * 200
    )  # 200 chars (> 160)

    ctx = AuditAnalysisContext(
        audit_run_id="a1",
        pages=[p_short, p_long],
        metadata_by_page_id={1: m_short, 2: m_long},
    )
    findings = MetaDescriptionLengthRule(min_length=70, max_length=160).analyze(ctx)

    assert len(findings) == 2
    codes = {f.code for f in findings}
    assert "meta_description_too_short" in codes
    assert "meta_description_too_long" in codes


def test_language_missing_rule() -> None:
    """Verifies detection of missing 'lang' attribute on <html> element."""
    p = _make_page(1, "https://example.com/")
    m = PageSeoMetadata(page_id=1, audit_run_id="a1", lang=None)

    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[p], metadata_by_page_id={1: m})
    findings = LanguageMissingRule().analyze(ctx)

    assert len(findings) == 1
    assert findings[0].code == "language_missing"


def test_oversized_html_rule_thresholds_and_eligibility() -> None:
    """Verifies threshold evaluation and eligibility conditions for OversizedHtmlRule."""
    rule = OversizedHtmlRule(max_size_bytes=1_000_000)

    # 1. Successful HTML page with 1,500,000 bytes produces 1 finding
    p1 = _make_page(1, "https://example.com/oversized", content_length=1_500_000)
    ctx1 = AuditAnalysisContext(audit_run_id="a1", pages=[p1])
    f1 = rule.analyze(ctx1)
    assert len(f1) == 1
    assert f1[0].code == "oversized_html"
    assert f1[0].severity == IssueSeverity.WARNING
    assert f1[0].category == IssueCategory.CONTENT

    # 2. Successful HTML page with 85,000 bytes produces no finding
    p2 = _make_page(2, "https://example.com/normal", content_length=85_000)
    ctx2 = AuditAnalysisContext(audit_run_id="a1", pages=[p2])
    assert rule.analyze(ctx2) == []

    # 3. Exactly 1,000,000 bytes (threshold boundary) produces no finding
    p3 = _make_page(3, "https://example.com/exact", content_length=1_000_000)
    ctx3 = AuditAnalysisContext(audit_run_id="a1", pages=[p3])
    assert rule.analyze(ctx3) == []

    # 4. 1,000,001 bytes (boundary + 1) produces one finding
    p4 = _make_page(4, "https://example.com/boundary-plus-one", content_length=1_000_001)
    ctx4 = AuditAnalysisContext(audit_run_id="a1", pages=[p4])
    f4 = rule.analyze(ctx4)
    assert len(f4) == 1
    assert f4[0].code == "oversized_html"

    # 5. A 5 MB PDF (non-HTML) produces no finding
    p5 = _make_page(
        5,
        "https://example.com/doc.pdf",
        is_html=False,
        content_length=5_000_000,
    )
    ctx5 = AuditAnalysisContext(audit_run_id="a1", pages=[p5])
    assert rule.analyze(ctx5) == []

    # 6. A failed HTML crawl produces no finding
    p6 = _make_page(
        6,
        "https://example.com/failed",
        is_html=True,
        success=False,
        content_length=2_000_000,
        error="Connection timeout",
    )
    ctx6 = AuditAnalysisContext(audit_run_id="a1", pages=[p6])
    assert rule.analyze(ctx6) == []

    # 7. An HTML page with HTTP 500 error produces no finding
    p7 = _make_page(
        7,
        "https://example.com/server-error",
        is_html=True,
        success=True,
        status_code=500,
        content_length=2_000_000,
    )
    ctx7 = AuditAnalysisContext(audit_run_id="a1", pages=[p7])
    assert rule.analyze(ctx7) == []

    # 8. An HTML page with zero content length produces no finding
    p8 = _make_page(8, "https://example.com/empty", content_length=0)
    ctx8 = AuditAnalysisContext(audit_run_id="a1", pages=[p8])
    assert rule.analyze(ctx8) == []


def test_oversized_html_rule_details_and_structure() -> None:
    """Verifies structured details and message in OversizedHtmlRule finding."""
    rule = OversizedHtmlRule(max_size_bytes=1_000_000)
    page = _make_page(
        42,
        "https://example.com/heavy-page",
        content_length=1_500_000,
    )
    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[page])
    findings = rule.analyze(ctx)

    assert len(findings) == 1
    f = findings[0]
    assert f.code == "oversized_html"
    assert f.category == IssueCategory.CONTENT
    assert f.severity == IssueSeverity.WARNING
    assert f.page_id == 42
    assert f.affected_url == "https://example.com/heavy-page"
    assert f.message == "HTML document exceeds the recommended size threshold."

    # Validate structured details and rounding
    assert f.details["content_length_bytes"] == 1_500_000
    assert f.details["content_length_kb"] == round(1_500_000 / 1024.0, 1)
    assert f.details["content_length_kb"] == 1464.8
    assert f.details["max_size_bytes"] == 1_000_000
    assert f.details["max_size_kb"] == round(1_000_000 / 1024.0, 1)
    assert f.details["max_size_kb"] == 976.6


def test_oversized_html_rule_multiple_pages() -> None:
    """Verifies that multiple oversized pages produce independent findings."""
    rule = OversizedHtmlRule(max_size_bytes=1_000_000)
    p1 = _make_page(101, "https://example.com/page-1", content_length=1_200_000)
    p2 = _make_page(102, "https://example.com/page-2", content_length=800_000)
    p3 = _make_page(103, "https://example.com/page-3", content_length=2_500_000)

    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[p1, p2, p3])
    findings = rule.analyze(ctx)

    assert len(findings) == 2
    assert [f.page_id for f in findings] == [101, 103]
    assert [f.affected_url for f in findings] == [
        "https://example.com/page-1",
        "https://example.com/page-3",
    ]


def test_oversized_html_rule_registration_and_persistence(
    db: DatabaseManager, audit_run_id: str
) -> None:
    """Verifies single registration in registry, persistence to DB, and deduplication."""
    registry = create_default_registry()

    # Verify registered exactly once
    matching_rules = [r for r in registry.list_rules() if r.code == "oversized_html"]
    assert len(matching_rules) == 1
    assert isinstance(matching_rules[0], OversizedHtmlRule)

    p_repo = PageRepository(db)
    i_repo = IssueRepository(db)

    # Insert page with oversized content length
    page = p_repo.insert_page(
        PageRecord(
            audit_run_id=audit_run_id,
            url="https://example.com/big-page",
            final_url="https://example.com/big-page",
            status_code=200,
            is_html=True,
            success=True,
            content_length=1_800_000,
        )
    )
    assert page.id is not None

    # Run analysis selectively for oversized_html
    engine = AnalysisEngine(db, registry)
    issues = engine.run_analysis(audit_run_id, rule_codes=["oversized_html"], persist=True)

    assert len(issues) == 1
    assert issues[0].code == "oversized_html"
    assert issues[0].page_id == page.id
    assert issues[0].severity == "warning"
    assert issues[0].category == "content"
    assert issues[0].details["content_length_bytes"] == 1_800_000

    # Verify persisted in database
    persisted = i_repo.list_issues_for_audit(audit_run_id)
    assert len(persisted) == 1
    assert persisted[0].code == "oversized_html"

    # Re-running analysis does not produce duplicate persisted records
    issues_second = engine.run_analysis(
        audit_run_id, rule_codes=["oversized_html"], persist=False
    )
    assert len(issues_second) == 1


# =============================================================================
# 5. Image Accessibility & SEO Rules Tests
# =============================================================================


def test_image_missing_alt_rule() -> None:
    """Verifies detection of images completely missing the alt attribute."""
    p = _make_page(1, "https://example.com/")
    m = PageSeoMetadata(
        page_id=1,
        audit_run_id="a1",
        images=[
            {"src": "https://example.com/img1.png", "alt": None},
            {"src": "https://example.com/img2.png", "alt": "Valid Alt"},
        ],
    )

    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[p], metadata_by_page_id={1: m})
    findings = ImageMissingAltRule().analyze(ctx)

    assert len(findings) == 1
    assert findings[0].code == "image_missing_alt"
    assert findings[0].severity == IssueSeverity.WARNING
    assert findings[0].details["missing_alt_count"] == 1


def test_image_empty_alt_rule() -> None:
    """Verifies separate reporting of images with empty alt attributes (alt="")."""
    p = _make_page(1, "https://example.com/")
    m = PageSeoMetadata(
        page_id=1,
        audit_run_id="a1",
        images=[
            {"src": "https://example.com/decorative.png", "alt": ""},
            {"src": "https://example.com/logo.png", "alt": "Logo"},
        ],
    )

    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[p], metadata_by_page_id={1: m})
    findings = ImageEmptyAltRule().analyze(ctx)

    assert len(findings) == 1
    assert findings[0].code == "image_empty_alt"
    assert findings[0].severity == IssueSeverity.INFO
    assert findings[0].details["empty_alt_count"] == 1


def test_insecure_image_rule_positives_and_exclusions() -> None:
    """Verifies InsecureImageRule positive detections and exclusion conditions."""
    rule = InsecureImageRule()

    # 1. HTTPS page with HTTP image supplied by src (POSITIVE)
    p_https = _make_page(1, "https://example.com/page")
    m_https = PageSeoMetadata(
        page_id=1,
        audit_run_id="a1",
        images=[
            {
                "src": "http://example.com/insecure-internal.png",
                "raw_src": "http://example.com/insecure-internal.png",
                "source_attribute": "src",
                "alt": "Internal HTTP",
            },
            # 2. External HTTP image on HTTPS page (POSITIVE)
            {
                "src": "http://cdn.external.org/tracker.jpg",
                "raw_src": "http://cdn.external.org/tracker.jpg",
                "source_attribute": "src",
                "alt": "External HTTP",
            },
            # 3. Third insecure image on the same page (POSITIVE)
            {
                "src": "http://example.com/banner.gif",
                "raw_src": "http://example.com/banner.gif",
                "source_attribute": "src",
                "alt": "Banner",
            },
            # 5. HTTPS image on HTTPS page (EXCLUSION)
            {
                "src": "https://example.com/secure.png",
                "raw_src": "https://example.com/secure.png",
                "source_attribute": "src",
                "alt": "Secure",
            },
            # 6. Relative image resolved against HTTPS (EXCLUSION)
            {
                "src": "https://example.com/relative.png",
                "raw_src": "/relative.png",
                "source_attribute": "src",
                "alt": "Relative",
            },
            # 7. Protocol-relative image resolved against HTTPS (EXCLUSION)
            {
                "src": "https://cdn.example.com/proto.png",
                "raw_src": "//cdn.example.com/proto.png",
                "source_attribute": "src",
                "alt": "Protocol-relative",
            },
            # 8. data: image URL (EXCLUSION)
            {
                "src": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
                "raw_src": "data:image/png;base64,...",
                "source_attribute": "src",
                "alt": "Pixel",
            },
            # 9. blob: image URL (EXCLUSION)
            {
                "src": "blob:https://example.com/uuid-1234",
                "raw_src": "blob:https://example.com/uuid-1234",
                "source_attribute": "src",
                "alt": "Blob",
            },
            # 10. HTTP URL supplied only by data-src (EXCLUSION)
            {
                "src": "http://example.com/lazy-http.png",
                "raw_src": "http://example.com/lazy-http.png",
                "source_attribute": "data-src",
                "alt": "Lazy HTTP",
            },
        ],
    )

    # 4. HTTP page with HTTP image (EXCLUSION)
    p_http = _make_page(2, "http://example.com/insecure-page")
    m_http = PageSeoMetadata(
        page_id=2,
        audit_run_id="a1",
        images=[
            {
                "src": "http://example.com/on-http-page.png",
                "raw_src": "http://example.com/on-http-page.png",
                "source_attribute": "src",
                "alt": "HTTP on HTTP page",
            }
        ],
    )

    # 11. Ordinary HTTP anchor link on HTTPS page (EXCLUSION)
    link_anchor = LinkRecord(
        audit_run_id="a1",
        source_page_id=1,
        target_page_id=None,
        url="http://example.com/ordinary-link",
        raw_href="http://example.com/ordinary-link",
        anchor_text="Anchor",
        is_internal=True,
    )

    ctx = AuditAnalysisContext(
        audit_run_id="a1",
        pages=[p_https, p_http],
        metadata_by_page_id={1: m_https, 2: m_http},
        links=[link_anchor],
    )

    findings = rule.analyze(ctx)

    # Only 3 findings (the 3 positive insecure images on HTTPS page 1)
    assert len(findings) == 3
    found_urls = {f.details["image_url"] for f in findings}
    assert found_urls == {
        "http://example.com/insecure-internal.png",
        "http://cdn.external.org/tracker.jpg",
        "http://example.com/banner.gif",
    }

    # Verify structured fields
    f0 = next(
        f for f in findings if f.details["image_url"] == "http://example.com/insecure-internal.png"
    )
    assert f0.code == "insecure_image"
    assert f0.category == IssueCategory.IMAGES
    assert f0.severity == IssueSeverity.WARNING
    assert f0.page_id == 1
    assert f0.affected_url == "https://example.com/page"
    assert "Insecure image referenced over HTTP on HTTPS page" in f0.message
    assert f0.details["image_url"] == "http://example.com/insecure-internal.png"
    assert f0.details["raw_src"] == "http://example.com/insecure-internal.png"
    assert f0.details["source_attribute"] == "src"
    assert f0.details["source_url"] == "https://example.com/page"


def test_insecure_image_rule_deduplication_and_multi_page() -> None:
    """Verifies deduplication per page and independent reporting across pages."""
    rule = InsecureImageRule()

    # 12. Duplicate references to the same insecure image on page 1
    p1 = _make_page(1, "https://example.com/p1")
    m1 = PageSeoMetadata(
        page_id=1,
        audit_run_id="a1",
        images=[
            {
                "src": "http://example.com/dup.png",
                "raw_src": "http://example.com/dup.png",
                "source_attribute": "src",
            },
            {
                "src": "http://example.com/dup.png",
                "raw_src": "http://example.com/dup.png",
                "source_attribute": "src",
            },
            {
                "src": "http://example.com/dup.png",
                "raw_src": "http://example.com/dup.png",
                "source_attribute": "src",
            },
        ],
    )

    # 13. Same image URL on page 2
    p2 = _make_page(2, "https://example.com/p2")
    m2 = PageSeoMetadata(
        page_id=2,
        audit_run_id="a1",
        images=[
            {
                "src": "http://example.com/dup.png",
                "raw_src": "http://example.com/dup.png",
                "source_attribute": "src",
            }
        ],
    )

    ctx = AuditAnalysisContext(
        audit_run_id="a1",
        pages=[p1, p2],
        metadata_by_page_id={1: m1, 2: m2},
    )

    findings = rule.analyze(ctx)

    # Exactly 2 findings: 1 on page 1, 1 on page 2
    assert len(findings) == 2
    keys = {(f.page_id, f.details["image_url"]) for f in findings}
    assert keys == {
        (1, "http://example.com/dup.png"),
        (2, "http://example.com/dup.png"),
    }


def test_insecure_image_rule_backward_compatibility() -> None:
    """Verifies that older image dictionaries without source_attribute do not trigger findings."""
    rule = InsecureImageRule()
    p = _make_page(1, "https://example.com/page")

    # 14. Older image dictionaries without source_attribute
    m = PageSeoMetadata(
        page_id=1,
        audit_run_id="a1",
        images=[
            {
                "src": "http://example.com/old-insecure.png",
                "raw_src": "http://example.com/old-insecure.png",
                # Note: 'source_attribute' key is intentionally omitted
                "alt": "Legacy Image",
            }
        ],
    )

    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[p], metadata_by_page_id={1: m})
    findings = rule.analyze(ctx)

    # Must NOT flag because source_attribute is not confirmed as 'src'
    assert len(findings) == 0


def test_insecure_image_rule_pipeline_persistence_and_registration(
    db: DatabaseManager, audit_run_id: str
) -> None:
    """Verifies end-to-end extraction, persistence via SQLite, and rule registration in default registry."""
    # 16. Rule registration in default registry
    registry = create_default_registry()
    matching = [r for r in registry.list_rules() if r.code == "insecure_image"]
    assert len(matching) == 1
    assert isinstance(matching[0], InsecureImageRule)

    # 15. End-to-end pipeline: parse HTML -> extract metadata -> write to DB -> load context -> run analysis
    html = """
    <!DOCTYPE html>
    <html>
      <head><title>Test Page</title></head>
      <body>
        <h1>Title</h1>
        <img src="http://example.com/pipeline-insecure.jpg" alt="Insecure Image">
        <img data-src="http://example.com/lazy-insecure.jpg" alt="Lazy Image">
      </body>
    </html>
    """
    parsed = parse_html(html, base_url="https://example.com/test")

    p_repo = PageRepository(db)
    m_repo = PageSeoMetadataRepository(db)
    i_repo = IssueRepository(db)

    p = p_repo.insert_page(
        PageRecord(
            audit_run_id=audit_run_id,
            url="https://example.com/test",
            final_url="https://example.com/test",
            status_code=200,
            is_html=True,
            success=True,
        )
    )
    assert p.id is not None

    meta = PageSeoMetadata.from_parsed_html(
        page_id=p.id,
        audit_run_id=audit_run_id,
        html_data=parsed,
    )
    m_repo.insert_metadata(meta)

    # Verify source_attribute survived in persisted SQLite JSON
    persisted_meta = m_repo.get_metadata_by_page_id(p.id)
    assert persisted_meta is not None
    assert len(persisted_meta.images) == 2
    assert persisted_meta.images[0]["source_attribute"] == "src"
    assert persisted_meta.images[1]["source_attribute"] == "data-src"

    # Run AnalysisEngine selectively for insecure_image
    engine = AnalysisEngine(db, registry)
    issues = engine.run_analysis(audit_run_id, rule_codes=["insecure_image"], persist=True)

    assert len(issues) == 1
    assert issues[0].code == "insecure_image"
    assert issues[0].category == "images"
    assert issues[0].severity == "warning"
    assert issues[0].page_id == p.id
    assert issues[0].details["image_url"] == "http://example.com/pipeline-insecure.jpg"
    assert issues[0].details["source_attribute"] == "src"
    assert issues[0].details["url"] == "https://example.com/test"

    # Verify persisted in issues table
    persisted_issues = i_repo.list_issues_for_audit(audit_run_id)
    assert len(persisted_issues) == 1
    assert persisted_issues[0].code == "insecure_image"


# =============================================================================
# 6. Links & HTTP Response Rules Tests
# =============================================================================


def test_broken_internal_link_rule() -> None:
    """Verifies detection of internal links pointing to dead 4xx/5xx pages."""
    p_src = _make_page(1, "https://example.com/source")
    p_dead = _make_page(2, "https://example.com/404", status_code=404, success=False, error="404")

    link = LinkRecord(
        audit_run_id="a1",
        source_page_id=1,
        target_page_id=2,
        url="https://example.com/404",
        raw_href="/404",
        anchor_text="Dead Page",
        is_internal=True,
    )

    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[p_src, p_dead], links=[link])
    findings = BrokenInternalLinkRule().analyze(ctx)

    assert len(findings) == 1
    assert findings[0].code == "broken_internal_link"
    assert findings[0].severity == IssueSeverity.CRITICAL
    assert findings[0].page_id == 1
    assert findings[0].details["target_status"] == 404


def test_internal_link_redirect_rule() -> None:
    """Verifies detection of internal links pointing to 3xx redirect pages."""
    p_src = _make_page(1, "https://example.com/home")
    p_redir = _make_page(
        2,
        "https://example.com/old",
        final_url="https://example.com/new",
        status_code=301,
        is_redirect=True,
    )

    link = LinkRecord(
        audit_run_id="a1",
        source_page_id=1,
        target_page_id=2,
        url="https://example.com/old",
        raw_href="/old",
        anchor_text="Old Path",
        is_internal=True,
    )

    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[p_src, p_redir], links=[link])
    findings = InternalLinkRedirectRule().analyze(ctx)

    assert len(findings) == 1
    assert findings[0].code == "internal_link_to_redirect"
    assert findings[0].severity == IssueSeverity.WARNING
    assert findings[0].details["redirect_status"] == 301
    assert findings[0].details["final_url"] == "https://example.com/new"
    assert "(HTTP 301)" in findings[0].message


def test_internal_link_redirect_message_uses_redirect_history_status() -> None:
    """Final-200 redirect targets must report the original 3xx status, not 200."""
    p_src = _make_page(1, "https://example.com/home")
    p_redir = _make_page(
        2,
        "https://example.com/old",
        final_url="https://example.com/new",
        status_code=200,
        is_redirect=True,
        redirect_count=1,
        redirect_history=[
            {
                "url": "https://example.com/old",
                "status_code": 302,
                "target_url": "https://example.com/new",
            }
        ],
    )
    link = LinkRecord(
        audit_run_id="a1",
        source_page_id=1,
        target_page_id=2,
        url="https://example.com/old",
        raw_href="/old",
        anchor_text="Old Path",
        is_internal=True,
    )
    ctx = AuditAnalysisContext(
        audit_run_id="a1", pages=[p_src, p_redir], links=[link]
    )

    findings = InternalLinkRedirectRule().analyze(ctx)

    assert len(findings) == 1
    assert "HTTP 302" in findings[0].message
    assert "HTTP 200" not in findings[0].message
    assert findings[0].details["redirect_status"] == 302
    assert findings[0].details["final_status"] == 200


def test_insecure_internal_link_rule_detection_and_exclusions() -> None:
    """Verifies InsecureInternalLinkRule triggers for HTTPS source -> HTTP internal target,
    and excludes HTTP source, HTTPS target, external targets, and relative targets."""
    # 1. HTTPS source -> HTTP internal target (TRIGGERS)
    p_https_src = _make_page(1, "https://example.com/services")
    p_http_tgt = _make_page(2, "http://example.com/contact")
    link_insecure = LinkRecord(
        audit_run_id="a1",
        source_page_id=1,
        target_page_id=2,
        url="http://example.com/contact",
        raw_href="http://example.com/contact",
        anchor_text="Contact Us",
        is_internal=True,
    )

    # 2. HTTP source -> HTTP internal target (EXCLUDED)
    p_http_src = _make_page(3, "http://example.com/insecure-source")
    link_http_to_http = LinkRecord(
        audit_run_id="a1",
        source_page_id=3,
        target_page_id=2,
        url="http://example.com/contact",
        raw_href="http://example.com/contact",
        anchor_text="Contact",
        is_internal=True,
    )

    # 3. HTTPS source -> HTTPS internal target (EXCLUDED)
    p_https_tgt = _make_page(4, "https://example.com/about")
    link_https_to_https = LinkRecord(
        audit_run_id="a1",
        source_page_id=1,
        target_page_id=4,
        url="https://example.com/about",
        raw_href="/about",
        anchor_text="About Us",
        is_internal=True,
    )

    # 4. HTTPS source -> HTTP external target (EXCLUDED)
    link_external_http = LinkRecord(
        audit_run_id="a1",
        source_page_id=1,
        target_page_id=None,
        url="http://external.example.org/partners",
        raw_href="http://external.example.org/partners",
        anchor_text="Partners",
        is_internal=False,
    )

    # 5. Relative link resolved to HTTPS (EXCLUDED)
    link_relative_https = LinkRecord(
        audit_run_id="a1",
        source_page_id=1,
        target_page_id=4,
        url="https://example.com/pricing",
        raw_href="/pricing",
        anchor_text="Pricing",
        is_internal=True,
    )

    # 6. Protocol-relative link resolved to HTTPS (EXCLUDED)
    link_proto_relative = LinkRecord(
        audit_run_id="a1",
        source_page_id=1,
        target_page_id=4,
        url="https://example.com/team",
        raw_href="//example.com/team",
        anchor_text="Team",
        is_internal=True,
    )

    ctx = AuditAnalysisContext(
        audit_run_id="a1",
        pages=[p_https_src, p_http_tgt, p_http_src, p_https_tgt],
        links=[
            link_insecure,
            link_http_to_http,
            link_https_to_https,
            link_external_http,
            link_relative_https,
            link_proto_relative,
        ],
    )

    findings = InsecureInternalLinkRule().analyze(ctx)

    assert len(findings) == 1
    f = findings[0]
    assert f.code == "insecure_internal_link"
    assert f.category == IssueCategory.LINKS
    assert f.severity == IssueSeverity.WARNING
    assert f.page_id == 1
    assert f.affected_url == "https://example.com/services"
    assert "Insecure internal link to 'http://example.com/contact' on HTTPS page" in f.message
    assert f.details["target_url"] == "http://example.com/contact"
    assert f.details["raw_href"] == "http://example.com/contact"
    assert f.details["anchor_text"] == "Contact Us"
    assert f.details["source_url"] == "https://example.com/services"
    assert f.details["target_status"] == 200


def test_insecure_internal_link_rule_uncrawled_and_redirect_targets() -> None:
    """Verifies detection for uncrawled targets and targets redirecting to HTTPS."""
    # Source page
    p_src = _make_page(1, "https://example.com/page")

    # 7. Uncrawled internal HTTP target (target_page_id is None)
    link_uncrawled = LinkRecord(
        audit_run_id="a1",
        source_page_id=1,
        target_page_id=None,
        url="http://example.com/uncrawled",
        raw_href="http://example.com/uncrawled",
        anchor_text="Uncrawled Link",
        is_internal=True,
    )

    # 8. Target redirects from HTTP to HTTPS (target_page exists with final_url=https://...)
    p_redirect = _make_page(
        2,
        "http://example.com/redirected",
        final_url="https://example.com/redirected",
        status_code=301,
        is_redirect=True,
    )
    link_redirect = LinkRecord(
        audit_run_id="a1",
        source_page_id=1,
        target_page_id=2,
        url="http://example.com/redirected",
        raw_href="http://example.com/redirected",
        anchor_text="Redirect Link",
        is_internal=True,
    )

    ctx = AuditAnalysisContext(
        audit_run_id="a1",
        pages=[p_src, p_redirect],
        links=[link_uncrawled, link_redirect],
    )

    findings = InsecureInternalLinkRule().analyze(ctx)

    assert len(findings) == 2
    by_url = {f.details["target_url"]: f for f in findings}

    f_uncrawled = by_url["http://example.com/uncrawled"]
    assert f_uncrawled.page_id == 1
    assert "target_status" not in f_uncrawled.details

    f_redir = by_url["http://example.com/redirected"]
    assert f_redir.page_id == 1
    assert f_redir.details["target_status"] == 301
    assert f_redir.details["target_final_url"] == "https://example.com/redirected"


def test_insecure_internal_link_rule_deduplication_and_missing_source() -> None:
    """Verifies duplicate handling, multiple targets, cross-page occurrences, and missing source."""
    p_src1 = _make_page(1, "https://example.com/page1")
    p_src2 = _make_page(2, "https://example.com/page2")

    # 9. Duplicate anchors to the same target on one source page
    link_dup1 = LinkRecord(
        audit_run_id="a1",
        source_page_id=1,
        target_page_id=None,
        url="http://example.com/contact",
        raw_href="http://example.com/contact",
        anchor_text="Contact Nav",
        is_internal=True,
    )
    link_dup2 = LinkRecord(
        audit_run_id="a1",
        source_page_id=1,
        target_page_id=None,
        url="http://example.com/contact",
        raw_href="http://example.com/contact",
        anchor_text="Contact Footer",
        is_internal=True,
    )

    # 10. Different insecure target on the same source page (page 1)
    link_diff_target = LinkRecord(
        audit_run_id="a1",
        source_page_id=1,
        target_page_id=None,
        url="http://example.com/blog",
        raw_href="http://example.com/blog",
        anchor_text="Blog",
        is_internal=True,
    )

    # 11. Same insecure target on a different source page (page 2)
    link_page2 = LinkRecord(
        audit_run_id="a1",
        source_page_id=2,
        target_page_id=None,
        url="http://example.com/contact",
        raw_href="http://example.com/contact",
        anchor_text="Contact from Page 2",
        is_internal=True,
    )

    # 12. Missing source page (source_page_id 999 not in pages)
    link_orphan = LinkRecord(
        audit_run_id="a1",
        source_page_id=999,
        target_page_id=None,
        url="http://example.com/orphan",
        raw_href="http://example.com/orphan",
        anchor_text="Orphan Link",
        is_internal=True,
    )

    ctx = AuditAnalysisContext(
        audit_run_id="a1",
        pages=[p_src1, p_src2],
        links=[link_dup1, link_dup2, link_diff_target, link_page2, link_orphan],
    )

    findings = InsecureInternalLinkRule().analyze(ctx)

    assert len(findings) == 3

    keys = {(f.page_id, f.details["target_url"]) for f in findings}
    assert keys == {
        (1, "http://example.com/contact"),
        (1, "http://example.com/blog"),
        (2, "http://example.com/contact"),
    }


def test_insecure_internal_link_rule_registration_and_engine(
    db: DatabaseManager, audit_run_id: str
) -> None:
    """Verifies rule registration in ALL_RULES, default registry, and end-to-end analysis execution."""
    registry = create_default_registry()

    # 13. Verify registered exactly once
    matching_rules = [r for r in registry.list_rules() if r.code == "insecure_internal_link"]
    assert len(matching_rules) == 1
    assert isinstance(matching_rules[0], InsecureInternalLinkRule)

    # Database execution via engine
    p_repo = PageRepository(db)
    l_repo = LinkRepository(db)
    i_repo = IssueRepository(db)

    p_src = p_repo.insert_page(
        PageRecord(
            audit_run_id=audit_run_id,
            url="https://example.com/home",
            final_url="https://example.com/home",
            status_code=200,
            is_html=True,
            success=True,
        )
    )
    assert p_src.id is not None

    l_repo.insert_link(
        LinkRecord(
            audit_run_id=audit_run_id,
            source_page_id=p_src.id,
            url="http://example.com/insecure-target",
            raw_href="http://example.com/insecure-target",
            anchor_text="Insecure Target",
            is_internal=True,
        )
    )

    engine = AnalysisEngine(db, registry)
    issues = engine.run_analysis(audit_run_id, rule_codes=["insecure_internal_link"], persist=True)

    assert len(issues) == 1
    assert issues[0].code == "insecure_internal_link"
    assert issues[0].severity == "warning"
    assert issues[0].category == "links"
    assert issues[0].page_id == p_src.id
    assert issues[0].details["url"] == "https://example.com/home"
    assert issues[0].details["source_url"] == "https://example.com/home"

    persisted = i_repo.list_issues_for_audit(audit_run_id)
    assert len(persisted) == 1
    assert persisted[0].code == "insecure_internal_link"


def test_redirect_chain_rule() -> None:
    """Verifies detection of multi-hop redirect chains."""
    chain = [
        {"url": "https://example.com/c", "status_code": 301, "target_url": "https://example.com/s2"},
        {"url": "https://example.com/s2", "status_code": 302, "target_url": "https://example.com/f"},
    ]
    p = _make_page(
        1,
        "https://example.com/c",
        final_url="https://example.com/f",
        is_redirect=True,
        redirect_count=2,
        redirect_history=chain,
    )

    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[p])
    findings = RedirectChainRule().analyze(ctx)

    assert len(findings) == 1
    assert findings[0].code == "redirect_chain"
    assert findings[0].severity == IssueSeverity.WARNING
    assert findings[0].details["hops_count"] == 2


def test_http_error_status_rule() -> None:
    """Verifies detection of pages with HTTP error status codes."""
    p500 = _make_page(
        1,
        "https://example.com/err500",
        status_code=500,
        is_html=False,
        success=False,
        error="500 Internal Error",
    )
    p200 = _make_page(2, "https://example.com/ok")

    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[p500, p200])
    findings = HttpErrorStatusRule().analyze(ctx)

    assert len(findings) == 1
    assert findings[0].code == "http_error_status"
    assert findings[0].severity == IssueSeverity.CRITICAL
    assert findings[0].details["status_code"] == 500
    assert findings[0].message == "Page returned HTTP 500: Internal Error"


def test_robots_blocked_pages_are_not_http_or_broken_link_errors() -> None:
    """Robots-blocked targets were never fetched and must not be critical errors."""
    source = _make_page(1, "https://example.com/source")
    blocked = _make_page(
        2,
        "https://example.com/blocked",
        status_code=None,
        success=False,
        error="Blocked by robots.txt",
        error_type="RobotsDisallowed",
    )
    link = LinkRecord(
        audit_run_id="a1",
        source_page_id=1,
        target_page_id=2,
        url="https://example.com/blocked",
        raw_href="/blocked",
        anchor_text="Blocked Page",
        is_internal=True,
    )
    context = AuditAnalysisContext(
        audit_run_id="a1",
        pages=[source, blocked],
        links=[link],
    )

    assert HttpErrorStatusRule().analyze(context) == []
    assert BrokenInternalLinkRule().analyze(context) == []


def test_http_error_message_does_not_duplicate_status_prefix() -> None:
    page_404 = _make_page(
        1,
        "https://example.com/missing",
        status_code=404,
        is_html=False,
        success=False,
        error="HTTP 404: Not Found",
    )
    context = AuditAnalysisContext(audit_run_id="a1", pages=[page_404])

    findings = HttpErrorStatusRule().analyze(context)

    assert len(findings) == 1
    assert findings[0].message == "Page returned HTTP 404: Not Found"


def test_slow_response_rule_thresholds_and_eligibility() -> None:
    """Verifies threshold evaluation and eligibility conditions for SlowResponseRule."""
    rule = SlowResponseRule(threshold_ms=2000.0)

    # 1. HTML page with 2500 ms -> finding
    p1 = _make_page(1, "https://example.com/slow", response_time_ms=2500.0)
    ctx1 = AuditAnalysisContext(audit_run_id="a1", pages=[p1])
    f1 = rule.analyze(ctx1)
    assert len(f1) == 1
    assert f1[0].code == "slow_response"
    assert f1[0].severity == IssueSeverity.WARNING
    assert f1[0].category == IssueCategory.HTTP

    # 2. HTML page with 2000 ms (exact threshold) -> no finding
    p2 = _make_page(2, "https://example.com/exact", response_time_ms=2000.0)
    assert rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p2])) == []

    # 3. HTML page with 1999 ms -> no finding
    p3 = _make_page(3, "https://example.com/fast", response_time_ms=1999.0)
    assert rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p3])) == []

    # 4. HTML page with 0 ms -> no finding
    p4 = _make_page(4, "https://example.com/zero", response_time_ms=0.0)
    assert rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p4])) == []

    # 5. HTML page with missing/null timing -> no finding
    p5 = _make_page(5, "https://example.com/none")
    p5.response_time_ms = None  # type: ignore[assignment]
    assert rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p5])) == []

    # 6. HTML page with negative timing -> no finding
    p6 = _make_page(6, "https://example.com/neg", response_time_ms=-150.0)
    assert rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p6])) == []

    # 7. Non-HTML PDF with 3000 ms -> no finding
    p7 = _make_page(7, "https://example.com/file.pdf", is_html=False, response_time_ms=3000.0)
    assert rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p7])) == []

    # 8. Failed page with 3000 ms -> no finding
    p8 = _make_page(
        8,
        "https://example.com/failed",
        success=False,
        error="Timeout",
        response_time_ms=3000.0,
    )
    assert rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p8])) == []

    # 9. HTTP 500 page with 3000 ms -> no finding
    p9 = _make_page(9, "https://example.com/err500", status_code=500, response_time_ms=3000.0)
    assert rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p9])) == []

    # 10. HTTP 301 / redirect page -> no finding
    p10 = _make_page(10, "https://example.com/redir", status_code=301, is_redirect=True, response_time_ms=3000.0)
    assert rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p10])) == []


def test_slow_response_rule_custom_threshold_and_boundary() -> None:
    """Verifies configurable threshold and exact boundary behavior."""
    custom_rule = SlowResponseRule(threshold_ms=1500.0)
    assert custom_rule.threshold_ms == 1500.0

    # 12 & 13. Exact boundary for custom threshold
    p_exact = _make_page(1, "https://example.com/exact1500", response_time_ms=1500.0)
    assert custom_rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p_exact])) == []

    p_over = _make_page(2, "https://example.com/over1500", response_time_ms=1500.1)
    f_over = custom_rule.analyze(AuditAnalysisContext(audit_run_id="a1", pages=[p_over]))
    assert len(f_over) == 1
    assert f_over[0].details["threshold_ms"] == 1500.0
    assert f_over[0].details["response_time_ms"] == 1500.1


def test_slow_response_rule_multiple_pages_and_details() -> None:
    """Verifies multi-page evaluation, structured details, and message conventions."""
    rule = SlowResponseRule(threshold_ms=2000.0)

    p1 = _make_page(101, "https://example.com/p1", response_time_ms=2800.5)
    p2 = _make_page(102, "https://example.com/p2", response_time_ms=850.0)
    p3 = _make_page(103, "https://example.com/p3", response_time_ms=3200.0)

    ctx = AuditAnalysisContext(audit_run_id="a1", pages=[p1, p2, p3])
    findings = rule.analyze(ctx)

    # 11. Only eligible slow pages flagged
    assert len(findings) == 2
    assert [f.page_id for f in findings] == [101, 103]

    # 14 & 15. Correct category, severity, code, message, and structured details
    f = findings[0]
    assert f.code == "slow_response"
    assert f.category == IssueCategory.HTTP
    assert f.severity == IssueSeverity.WARNING
    assert f.page_id == 101
    assert f.affected_url == "https://example.com/p1"
    assert f.message == "HTML response latency exceeds the recommended threshold."

    assert f.details["response_time_ms"] == 2800.5
    assert f.details["threshold_ms"] == 2000.0
    assert f.details["measurement"] == "response_latency"
    assert "Measurement reflects time to receive HTTP response headers" in f.details["note"]
    assert "excludes response body download" in f.details["note"]


def test_slow_response_rule_registration_and_persistence(
    db: DatabaseManager, audit_run_id: str
) -> None:
    """Verifies single registration in registry, persistence to DB, and deduplication."""
    registry = create_default_registry()

    # 16. Verify registered exactly once
    matching_rules = [r for r in registry.list_rules() if r.code == "slow_response"]
    assert len(matching_rules) == 1
    assert isinstance(matching_rules[0], SlowResponseRule)

    p_repo = PageRepository(db)
    i_repo = IssueRepository(db)

    # Insert page with slow response latency
    page = p_repo.insert_page(
        PageRecord(
            audit_run_id=audit_run_id,
            url="https://example.com/laggy",
            final_url="https://example.com/laggy",
            status_code=200,
            is_html=True,
            success=True,
            response_time_ms=2900.0,
        )
    )
    assert page.id is not None

    # 17. Run analysis selectively for slow_response and persist
    engine = AnalysisEngine(db, registry)
    issues = engine.run_analysis(audit_run_id, rule_codes=["slow_response"], persist=True)

    assert len(issues) == 1
    assert issues[0].code == "slow_response"
    assert issues[0].page_id == page.id
    assert issues[0].severity == "warning"
    assert issues[0].category == "http"
    assert issues[0].details["response_time_ms"] == 2900.0
    assert issues[0].details["measurement"] == "response_latency"

    # Verify persisted in database
    persisted = i_repo.list_issues_for_audit(audit_run_id)
    assert len(persisted) == 1
    assert persisted[0].code == "slow_response"

    # 18. Deduplication on repeat analysis
    issues_second = engine.run_analysis(
        audit_run_id, rule_codes=["slow_response"], persist=False
    )
    assert len(issues_second) == 1


# =============================================================================
# 7. End-to-End Engine, Isolation, and Empty Crawl Tests
# =============================================================================


def test_analysis_engine_end_to_end_persistence(db: DatabaseManager, audit_run_id: str) -> None:
    """Verifies end-to-end audit analysis execution and persistence into issues table."""
    p_repo = PageRepository(db)
    m_repo = PageSeoMetadataRepository(db)
    l_repo = LinkRepository(db)
    i_repo = IssueRepository(db)

    # 1. Page with missing title, missing H1, image missing alt
    p1 = p_repo.insert_page(
        PageRecord(
            audit_run_id=audit_run_id,
            url="https://example.com/p1",
            final_url="https://example.com/p1",
            status_code=200,
            is_html=True,
            success=True,
        )
    )
    assert p1.id is not None
    m_repo.insert_metadata(
        PageSeoMetadata(
            page_id=p1.id,
            audit_run_id=audit_run_id,
            title=None,
            titles=[],
            meta_description="Valid description for page one",
            meta_descriptions=["Valid description for page one"],
            canonical_url="https://example.com/p1",
            canonical_urls=["https://example.com/p1"],
            h1_count=0,
            images=[{"src": "https://example.com/img.png", "alt": None}],
        )
    )

    # 2. Dead page (404)
    p2 = p_repo.insert_page(
        PageRecord(
            audit_run_id=audit_run_id,
            url="https://example.com/dead",
            final_url="https://example.com/dead",
            status_code=404,
            is_html=False,
            success=False,
            error="404 Not Found",
        )
    )
    assert p2.id is not None

    # 3. Link from p1 to p2 (broken link)
    l_repo.insert_link(
        LinkRecord(
            audit_run_id=audit_run_id,
            source_page_id=p1.id,
            target_page_id=p2.id,
            url="https://example.com/dead",
            raw_href="/dead",
            anchor_text="Dead Link",
            is_internal=True,
        )
    )

    # Run complete analysis
    engine = AnalysisEngine(db)
    issues = engine.run_analysis(audit_run_id, persist=True)

    assert len(issues) > 0
    codes = {iss.code for iss in issues}

    assert "title_missing" in codes
    assert "h1_missing" in codes
    assert "image_missing_alt" in codes
    assert "broken_internal_link" in codes
    assert "http_error_status" in codes

    # Verify persisted in database
    persisted = i_repo.list_issues_for_audit(audit_run_id)
    assert len(persisted) == len(issues)
    for iss in persisted:
        assert iss.id is not None
        assert iss.audit_run_id == audit_run_id
        assert iss.severity in ("critical", "warning", "info")


def test_analysis_engine_empty_crawl_produces_no_issues(
    db: DatabaseManager, audit_run_id: str
) -> None:
    """Verifies that analyzing an empty crawl with 0 pages completes cleanly without error."""
    engine = AnalysisEngine(db)
    issues = engine.run_analysis(audit_run_id, persist=True)
    assert issues == []

    i_repo = IssueRepository(db)
    assert i_repo.count_issues(audit_run_id) == 0


def test_analysis_engine_non_html_pages_ignored_by_html_rules(
    db: DatabaseManager, audit_run_id: str
) -> None:
    """Verifies that non-HTML files (e.g. PDF) do not trigger missing title, H1, etc."""
    p_repo = PageRepository(db)
    p_repo.insert_page(
        PageRecord(
            audit_run_id=audit_run_id,
            url="https://example.com/manual.pdf",
            final_url="https://example.com/manual.pdf",
            status_code=200,
            content_type="application/pdf",
            is_html=False,
            success=True,
        )
    )

    engine = AnalysisEngine(db)
    issues = engine.run_analysis(audit_run_id, persist=True)
    # PDF should have 0 HTML issues
    assert issues == []


def test_multiple_audit_runs_remain_isolated(
    db: DatabaseManager, project_id: str
) -> None:
    """Verifies that analysis of run A does not leak or contaminate run B."""
    a_repo = AuditRunRepository(db)
    p_repo = PageRepository(db)
    m_repo = PageSeoMetadataRepository(db)
    i_repo = IssueRepository(db)

    config = CrawlConfig("https://example.com/")
    run1 = a_repo.create_audit_run(project_id, "https://example.com/", config)
    run2 = a_repo.create_audit_run(project_id, "https://example.com/", config)

    # Run 1 has missing title
    p1 = p_repo.insert_page(
        PageRecord(
            audit_run_id=run1.id,
            url="https://example.com/r1",
            final_url="https://example.com/r1",
            status_code=200,
            is_html=True,
            success=True,
        )
    )
    assert p1.id is not None
    m_repo.insert_metadata(
        PageSeoMetadata(page_id=p1.id, audit_run_id=run1.id, title=None, titles=[])
    )

    # Run 2 has perfect title & meta
    p2 = p_repo.insert_page(
        PageRecord(
            audit_run_id=run2.id,
            url="https://example.com/r2",
            final_url="https://example.com/r2",
            status_code=200,
            is_html=True,
            success=True,
        )
    )
    assert p2.id is not None
    m_repo.insert_metadata(
        PageSeoMetadata(
            page_id=p2.id,
            audit_run_id=run2.id,
            title="A Great Title That Meets All The Criteria",
            titles=["A Great Title That Meets All The Criteria"],
            meta_description="A good description that exceeds the minimum threshold.",
            meta_descriptions=["A good description that exceeds the minimum threshold."],
            canonical_url="https://example.com/r2",
            canonical_urls=["https://example.com/r2"],
            h1_count=1,
            lang="en",
        )
    )

    engine = AnalysisEngine(db)
    issues1 = engine.run_analysis(run1.id, persist=True)
    issues2 = engine.run_analysis(run2.id, persist=True)

    # Run 1 has issues (missing title)
    assert any(i.code == "title_missing" for i in issues1)
    # Run 2 has 0 issues for title/h1
    assert not any(i.code == "title_missing" for i in issues2)

    # Repository isolation check
    assert i_repo.count_issues(run1.id) == len(issues1)
    assert i_repo.count_issues(run2.id) == len(issues2)
    assert all(i.audit_run_id == run1.id for i in i_repo.list_issues_for_audit(run1.id))
    assert all(i.audit_run_id == run2.id for i in i_repo.list_issues_for_audit(run2.id))


def test_heading_hierarchy_rule() -> None:
    rule = HeadingHierarchyRule()
    valid_page = PageRecord(audit_run_id="run1", url="https://example.com/valid", final_url="https://example.com/valid", status_code=200, id=1, is_html=True, success=True)
    valid_meta = PageSeoMetadata(page_id=1, audit_run_id="run1", headings=[{"level": 1, "text": "Main"}, {"level": 2, "text": "Sub"}, {"level": 3, "text": "Detail"}], h1_count=1)

    skipped_page = PageRecord(audit_run_id="run1", url="https://example.com/skipped", final_url="https://example.com/skipped", status_code=200, id=2, is_html=True, success=True)
    skipped_meta = PageSeoMetadata(page_id=2, audit_run_id="run1", headings=[{"level": 1, "text": "Main"}, {"level": 3, "text": "Skipped"}], h1_count=1)

    before_page = PageRecord(audit_run_id="run1", url="https://example.com/before", final_url="https://example.com/before", status_code=200, id=3, is_html=True, success=True)
    before_meta = PageSeoMetadata(page_id=3, audit_run_id="run1", headings=[{"level": 2, "text": "Sub First"}, {"level": 1, "text": "Main Later"}], h1_count=1)

    context = AuditAnalysisContext(
        audit_run_id="run1",
        pages=[valid_page, skipped_page, before_page],
        metadata_by_page_id={1: valid_meta, 2: skipped_meta, 3: before_meta},
    )
    findings = rule.analyze(context)
    assert len(findings) == 2
    assert {f.page_id for f in findings} == {2, 3}
    assert all(f.code == "heading_hierarchy_skipped" for f in findings)
    assert all(f.severity == IssueSeverity.INFO for f in findings)


def test_thin_content_rule() -> None:
    rule = ThinContentRule(min_word_count=200)
    p1 = PageRecord(audit_run_id="run1", url="https://example.com/good", final_url="https://example.com/good", status_code=200, id=1, is_html=True, success=True)
    m1 = PageSeoMetadata(page_id=1, audit_run_id="run1", word_count=350)

    p2 = PageRecord(audit_run_id="run1", url="https://example.com/thin", final_url="https://example.com/thin", status_code=200, id=2, is_html=True, success=True)
    m2 = PageSeoMetadata(page_id=2, audit_run_id="run1", word_count=50)

    p3 = PageRecord(audit_run_id="run1", url="https://example.com/noindex", final_url="https://example.com/noindex", status_code=200, id=3, is_html=True, success=True)
    m3 = PageSeoMetadata(page_id=3, audit_run_id="run1", word_count=30, robots_directives=["noindex"])

    context = AuditAnalysisContext(
        audit_run_id="run1",
        pages=[p1, p2, p3],
        metadata_by_page_id={1: m1, 2: m2, 3: m3},
    )
    findings = rule.analyze(context)
    assert len(findings) == 1
    assert findings[0].page_id == 2
    assert findings[0].code == "thin_content"
    assert findings[0].severity == IssueSeverity.WARNING
    assert findings[0].details["word_count"] == 50


def test_charset_missing_rule() -> None:
    rule = CharsetMissingRule()
    p1 = PageRecord(audit_run_id="run1", url="https://example.com/p1", final_url="https://example.com/p1", status_code=200, id=1, is_html=True, success=True)
    m1 = PageSeoMetadata(page_id=1, audit_run_id="run1", charset="utf-8")

    p2 = PageRecord(audit_run_id="run1", url="https://example.com/p2", final_url="https://example.com/p2", status_code=200, id=2, is_html=True, success=True, headers={"content-type": "text/html; charset=iso-8859-1"})
    m2 = PageSeoMetadata(page_id=2, audit_run_id="run1", charset=None)

    p3 = PageRecord(audit_run_id="run1", url="https://example.com/p3", final_url="https://example.com/p3", status_code=200, id=3, is_html=True, success=True, headers={"content-type": "text/html"})
    m3 = PageSeoMetadata(page_id=3, audit_run_id="run1", charset=None)

    context = AuditAnalysisContext(
        audit_run_id="run1",
        pages=[p1, p2, p3],
        metadata_by_page_id={1: m1, 2: m2, 3: m3},
    )
    findings = rule.analyze(context)
    assert len(findings) == 1
    assert findings[0].page_id == 3
    assert findings[0].code == "charset_missing"


def test_viewport_missing_rule() -> None:
    rule = ViewportMissingRule()
    p1 = PageRecord(audit_run_id="run1", url="https://example.com/p1", final_url="https://example.com/p1", status_code=200, id=1, is_html=True, success=True)
    m1 = PageSeoMetadata(page_id=1, audit_run_id="run1", viewport="width=device-width, initial-scale=1")

    p2 = PageRecord(audit_run_id="run1", url="https://example.com/p2", final_url="https://example.com/p2", status_code=200, id=2, is_html=True, success=True)
    m2 = PageSeoMetadata(page_id=2, audit_run_id="run1", viewport=None)

    context = AuditAnalysisContext(
        audit_run_id="run1",
        pages=[p1, p2],
        metadata_by_page_id={1: m1, 2: m2},
    )
    findings = rule.analyze(context)
    assert len(findings) == 1
    assert findings[0].page_id == 2
    assert findings[0].code == "viewport_missing"


def test_nofollow_internal_link_rule() -> None:
    rule = NofollowInternalLinkRule()
    p1 = PageRecord(audit_run_id="run1", url="https://example.com/", final_url="https://example.com/", status_code=200, id=1, is_html=True, success=True)

    lk1 = LinkRecord(audit_run_id="run1", source_page_id=1, url="https://example.com/normal", raw_href="/normal", is_internal=True, is_nofollow=False, is_sponsored=False)
    lk2 = LinkRecord(audit_run_id="run1", source_page_id=1, url="https://example.com/nofollow", raw_href="/nofollow", is_internal=True, is_nofollow=True, is_sponsored=False, rel="nofollow")
    lk3 = LinkRecord(audit_run_id="run1", source_page_id=1, url="https://example.com/sponsored", raw_href="/sponsored", is_internal=True, is_nofollow=False, is_sponsored=True, rel="sponsored")

    context = AuditAnalysisContext(
        audit_run_id="run1",
        pages=[p1],
        links=[lk1, lk2, lk3],
    )
    findings = rule.analyze(context)
    assert len(findings) == 2
    assert {f.details["target_url"] for f in findings} == {
        "https://example.com/nofollow",
        "https://example.com/sponsored",
    }


def test_orphan_page_rule() -> None:
    rule = OrphanPageRule()
    p_seed = PageRecord(audit_run_id="run1", url="https://example.com/", final_url="https://example.com/", status_code=200, id=1, is_html=True, success=True, depth=0)
    p_linked = PageRecord(audit_run_id="run1", url="https://example.com/about", final_url="https://example.com/about", status_code=200, id=2, is_html=True, success=True, depth=1)
    p_orphan = PageRecord(audit_run_id="run1", url="https://example.com/orphan", final_url="https://example.com/orphan", status_code=200, id=3, is_html=True, success=True, depth=1)

    lk = LinkRecord(audit_run_id="run1", source_page_id=1, target_page_id=2, url="https://example.com/about", raw_href="/about", is_internal=True, is_nofollow=False, is_sponsored=False)

    context = AuditAnalysisContext(
        audit_run_id="run1",
        pages=[p_seed, p_linked, p_orphan],
        links=[lk],
    )
    findings = rule.analyze(context)
    assert len(findings) == 1
    assert findings[0].page_id == 3
    assert findings[0].affected_url == "https://example.com/orphan"
    assert findings[0].code == "orphan_page"


def test_mixed_content_rule() -> None:
    rule = MixedContentRule()
    p_https = PageRecord(audit_run_id="run1", url="https://example.com/secure", final_url="https://example.com/secure", status_code=200, id=1, is_html=True, success=True)

    sub_active = SubresourceRecord(audit_run_id="run1", page_id=1, url="http://example.com/script.js", raw_url="/script.js", tag="script", attribute="src", resource_type="script", content_class="active")
    sub_passive = SubresourceRecord(audit_run_id="run1", page_id=1, url="http://example.com/image.png", raw_url="/image.png", tag="img", attribute="src", resource_type="image", content_class="passive")
    sub_secure = SubresourceRecord(audit_run_id="run1", page_id=1, url="https://example.com/secure.css", raw_url="/secure.css", tag="link", attribute="href", resource_type="stylesheet", content_class="active")

    context = AuditAnalysisContext(
        audit_run_id="run1",
        pages=[p_https],
        subresources=[sub_active, sub_passive, sub_secure],
    )
    findings = rule.analyze(context)
    assert len(findings) == 2
    active_findings = [f for f in findings if f.code == "mixed_content_active"]
    passive_findings = [f for f in findings if f.code == "mixed_content_passive"]
    assert len(active_findings) == 1
    assert active_findings[0].severity == IssueSeverity.CRITICAL
    assert len(passive_findings) == 1
    assert passive_findings[0].severity == IssueSeverity.WARNING


def test_security_headers_rule() -> None:
    rule = SecurityHeadersRule()
    p1 = PageRecord(
        audit_run_id="run1",
        url="https://example.com/secure1",
        final_url="https://example.com/secure1",
        status_code=200,
        id=1,
        is_html=True,
        success=True,
        headers={
            "strict-transport-security": "max-age=31536000",
            "x-content-type-options": "nosniff",
            "x-frame-options": "DENY",
        },
    )
    p2 = PageRecord(
        audit_run_id="run1",
        url="https://example.com/insecure-headers",
        final_url="https://example.com/insecure-headers",
        status_code=200,
        id=2,
        is_html=True,
        success=True,
        headers={"content-type": "text/html"},
    )

    context = AuditAnalysisContext(
        audit_run_id="run1",
        pages=[p1, p2],
    )
    findings = rule.analyze(context)
    assert len(findings) == 1
    assert findings[0].page_id == 2
    assert findings[0].code == "security_headers_missing"
    assert "strict-transport-security" in findings[0].details["missing_headers"]


def test_open_graph_missing_rule() -> None:
    rule = OpenGraphMissingRule()
    p1 = PageRecord(audit_run_id="run1", url="https://example.com/p1", final_url="https://example.com/p1", status_code=200, id=1, is_html=True, success=True)
    m1 = PageSeoMetadata(page_id=1, audit_run_id="run1", open_graph={"og:title": "My Page", "og:description": "Desc", "og:image": "https://example.com/img.jpg"})

    p2 = PageRecord(audit_run_id="run1", url="https://example.com/p2", final_url="https://example.com/p2", status_code=200, id=2, is_html=True, success=True)
    m2 = PageSeoMetadata(page_id=2, audit_run_id="run1", open_graph={"og:title": "My Page", "og:description": "Desc"})

    context = AuditAnalysisContext(
        audit_run_id="run1",
        pages=[p1, p2],
        metadata_by_page_id={1: m1, 2: m2},
    )
    findings = rule.analyze(context)
    assert len(findings) == 1
    assert findings[0].page_id == 2
    assert findings[0].code == "open_graph_missing"
    assert findings[0].details["missing_og_tags"] == ["og:image"]


def test_twitter_card_missing_rule() -> None:
    rule = TwitterCardMissingRule()
    p1 = PageRecord(audit_run_id="run1", url="https://example.com/p1", final_url="https://example.com/p1", status_code=200, id=1, is_html=True, success=True)
    m1 = PageSeoMetadata(page_id=1, audit_run_id="run1", twitter_card={"card": "summary_large_image"})

    p2 = PageRecord(audit_run_id="run1", url="https://example.com/p2", final_url="https://example.com/p2", status_code=200, id=2, is_html=True, success=True)
    m2 = PageSeoMetadata(page_id=2, audit_run_id="run1", twitter_card={})

    context = AuditAnalysisContext(
        audit_run_id="run1",
        pages=[p1, p2],
        metadata_by_page_id={1: m1, 2: m2},
    )
    findings = rule.analyze(context)
    assert len(findings) == 1
    assert findings[0].page_id == 2
    assert findings[0].code == "twitter_card_missing"


def test_title_same_as_h1_rule() -> None:
    rule = TitleSameAsH1Rule()
    p1 = _make_page(1, "https://example.com/p1")
    m1 = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        title="Welcome to Our Website",
        h1_count=1,
        headings=[{"level": 1, "text": "Welcome to Our Website"}],
    )

    p2 = _make_page(2, "https://example.com/p2")
    m2 = PageSeoMetadata(
        page_id=2,
        audit_run_id="run1",
        title="About Us | Company Name",
        h1_count=1,
        headings=[{"level": 1, "text": "About Us"}],
    )

    context = AuditAnalysisContext(
        audit_run_id="run1",
        pages=[p1, p2],
        metadata_by_page_id={1: m1, 2: m2},
    )
    findings = rule.analyze(context)
    assert len(findings) == 1
    assert findings[0].page_id == 1
    assert findings[0].code == "title_same_as_h1"
    assert findings[0].details["title"] == "Welcome to Our Website"


def test_duplicate_h1_rule() -> None:
    rule = DuplicateH1Rule()
    p1 = _make_page(1, "https://example.com/services/seo")
    m1 = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        h1_count=1,
        headings=[{"level": 1, "text": "Professional Services"}],
    )
    p2 = _make_page(2, "https://example.com/services/audit")
    m2 = PageSeoMetadata(
        page_id=2,
        audit_run_id="run1",
        h1_count=1,
        headings=[{"level": 1, "text": "Professional Services"}],
    )
    p3 = _make_page(3, "https://example.com/contact")
    m3 = PageSeoMetadata(
        page_id=3,
        audit_run_id="run1",
        h1_count=1,
        headings=[{"level": 1, "text": "Contact Us"}],
    )

    context = AuditAnalysisContext(
        audit_run_id="run1",
        pages=[p1, p2, p3],
        metadata_by_page_id={1: m1, 2: m2, 3: m3},
    )
    findings = rule.analyze(context)
    assert len(findings) == 2
    assert {f.page_id for f in findings} == {1, 2}
    assert all(f.code == "h1_duplicate" for f in findings)


def test_h2_missing_rule() -> None:
    rule = H2MissingRule(min_word_count=300)
    p1 = _make_page(1, "https://example.com/long-article")
    m1 = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        word_count=450,
        h2_count=0,
        robots_directives=[],
    )
    p2 = _make_page(2, "https://example.com/short-post")
    m2 = PageSeoMetadata(
        page_id=2,
        audit_run_id="run1",
        word_count=150,
        h2_count=0,
        robots_directives=[],
    )
    p3 = _make_page(3, "https://example.com/structured-article")
    m3 = PageSeoMetadata(
        page_id=3,
        audit_run_id="run1",
        word_count=600,
        h2_count=3,
        robots_directives=[],
    )

    context = AuditAnalysisContext(
        audit_run_id="run1",
        pages=[p1, p2, p3],
        metadata_by_page_id={1: m1, 2: m2, 3: m3},
    )
    findings = rule.analyze(context)
    assert len(findings) == 1
    assert findings[0].page_id == 1
    assert findings[0].code == "h2_missing"


def test_url_too_long_rule() -> None:
    rule = UrlTooLongRule(max_length=115)
    long_url = "https://example.com/category/" + ("a" * 100)  # len > 115
    short_url = "https://example.com/category/short"

    p1 = _make_page(1, long_url)
    p2 = _make_page(2, short_url)

    context = AuditAnalysisContext(audit_run_id="run1", pages=[p1, p2])
    findings = rule.analyze(context)
    assert len(findings) == 1
    assert findings[0].page_id == 1
    assert findings[0].code == "url_too_long"


def test_url_contains_uppercase_rule() -> None:
    rule = UrlContainsUppercaseRule()
    p1 = _make_page(1, "https://example.com/Products/Item1")
    p2 = _make_page(2, "https://example.com/products/item1")

    context = AuditAnalysisContext(audit_run_id="run1", pages=[p1, p2])
    findings = rule.analyze(context)
    assert len(findings) == 1
    assert findings[0].page_id == 1
    assert findings[0].code == "url_uppercase"


def test_url_contains_underscores_rule() -> None:
    rule = UrlContainsUnderscoresRule()
    p1 = _make_page(1, "https://example.com/blog/my_great_post")
    p2 = _make_page(2, "https://example.com/blog/my-great-post")

    context = AuditAnalysisContext(audit_run_id="run1", pages=[p1, p2])
    findings = rule.analyze(context)
    assert len(findings) == 1
    assert findings[0].page_id == 1
    assert findings[0].code == "url_underscores"


def test_image_missing_dimensions_rule() -> None:
    rule = ImageMissingDimensionsRule()
    p1 = _make_page(1, "https://example.com/p1")
    m1 = PageSeoMetadata(
        page_id=1,
        audit_run_id="run1",
        images=[
            {"src": "https://example.com/banner.jpg", "width": None, "height": "200"},
            {"src": "https://example.com/icon.png", "width": "50", "height": "50"},
        ],
    )
    p2 = _make_page(2, "https://example.com/p2")
    m2 = PageSeoMetadata(
        page_id=2,
        audit_run_id="run1",
        images=[
            {"src": "https://example.com/hero.jpg", "width": "1200", "height": "600"},
        ],
    )

    context = AuditAnalysisContext(
        audit_run_id="run1",
        pages=[p1, p2],
        metadata_by_page_id={1: m1, 2: m2},
    )
    findings = rule.analyze(context)
    assert len(findings) == 1
    assert findings[0].page_id == 1
    assert findings[0].code == "image_missing_dimensions"
    assert findings[0].details["missing_dimensions_count"] == 1


def test_empty_anchor_text_rule() -> None:
    rule = EmptyAnchorTextRule()
    p1 = _make_page(1, "https://example.com/page1")
    p2 = _make_page(2, "https://example.com/page2")

    l1 = LinkRecord(
        audit_run_id="run1",
        source_page_id=1,
        target_page_id=2,
        url="https://example.com/page2",
        raw_href="/page2",
        anchor_text="",  # Empty anchor
        is_internal=True,
    )
    l2 = LinkRecord(
        audit_run_id="run1",
        source_page_id=1,
        target_page_id=2,
        url="https://example.com/page2",
        raw_href="/page2",
        anchor_text="Read More",  # Valid anchor
        is_internal=True,
    )

    context = AuditAnalysisContext(
        audit_run_id="run1",
        pages=[p1, p2],
        links=[l1, l2],
    )
    findings = rule.analyze(context)
    assert len(findings) == 1
    assert findings[0].page_id == 1
    assert findings[0].code == "empty_anchor_text"


def test_temporary_redirect_rule() -> None:
    rule = TemporaryRedirectRule()
    p1 = _make_page(
        1,
        "https://example.com/temp",
        status_code=302,
        is_redirect=True,
        final_url="https://example.com/dest",
    )
    p2 = _make_page(
        2,
        "https://example.com/perm",
        status_code=301,
        is_redirect=True,
        final_url="https://example.com/dest",
    )

    context = AuditAnalysisContext(audit_run_id="run1", pages=[p1, p2])
    findings = rule.analyze(context)
    assert len(findings) == 1
    assert findings[0].page_id == 1
    assert findings[0].code == "temporary_redirect"
    assert findings[0].details["status_code"] == 302
