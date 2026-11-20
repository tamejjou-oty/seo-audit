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
    H1MissingRule,
    H1MultipleRule,
    LanguageMissingRule,
    MetaDescriptionDuplicateRule,
    MetaDescriptionLengthRule,
    TitleDuplicateRule,
    TitleEmptyRule,
    TitleLengthRule,
)
from engine.analyzer.rules.images import (
    ImageEmptyAltRule,
    ImageMissingAltRule,
)
from engine.analyzer.rules.indexability import (
    CanonicalConflictingRule,
    CanonicalInvalidRule,
    CanonicalMissingRule,
    CanonicalMultipleRule,
    MetaDescriptionMissingRule,
    NoindexDirectiveRule,
    TitleMissingRule,
)
from engine.analyzer.rules.links_http import (
    BrokenInternalLinkRule,
    HttpErrorStatusRule,
    InternalLinkRedirectRule,
    RedirectChainRule,
)
from engine.crawler.crawler import CrawlConfig
from engine.storage.database import DatabaseManager
from engine.storage.models import (
    AuditStatus,
    LinkRecord,
    PageRecord,
    PageSeoMetadata,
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
    final_url: str | None = None,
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

    assert len(indexability_rules) == 7
    assert len(content_rules) == 8
    assert len(images_rules) == 2
    assert len(links_rules) == 2
    assert len(http_rules) == 2
    assert len(registry) == 21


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
