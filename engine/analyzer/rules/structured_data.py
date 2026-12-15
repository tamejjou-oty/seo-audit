"""Structured Data (Schema.org / JSON-LD / Microdata) SEO analysis rules.

Evaluates JSON-LD syntax, schema presence on key pages, required Schema.org
properties (Product, Organization, Article, BreadcrumbList), and conflicting duplicate entities.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from engine.analyzer.base import BaseRule
from engine.analyzer.models import Finding, IssueCategory, IssueSeverity

if TYPE_CHECKING:
    from engine.analyzer.models import AuditAnalysisContext


def _extract_all_entities(data: Any) -> list[dict[str, Any]]:
    """Flatten structured data objects, handling @graph, top-level lists, and nested items."""
    entities: list[dict[str, Any]] = []
    if isinstance(data, dict):
        if "@graph" in data and isinstance(data["@graph"], list):
            for sub in data["@graph"]:
                entities.extend(_extract_all_entities(sub))
        else:
            entities.append(data)
    elif isinstance(data, list):
        for item in data:
            entities.extend(_extract_all_entities(item))
    return entities


class JsonLdSyntaxErrorRule(BaseRule):
    """Flags pages containing malformed or unparseable JSON-LD syntax."""

    code = "json_ld_syntax_error"
    name = "JSON-LD Syntax Error"
    category = IssueCategory.STRUCTURED_DATA
    default_severity = IssueSeverity.CRITICAL
    description = (
        "Page contains a <script type='application/ld+json'> block with invalid JSON syntax. "
        "Search engines cannot parse or index structured data containing syntax errors."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is not None and meta.structured_data_errors:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page has {len(meta.structured_data_errors)} JSON-LD syntax error(s)",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "errors": meta.structured_data_errors,
                            "error_count": len(meta.structured_data_errors),
                        },
                    )
                )
        return findings


class StructuredDataMissingRule(BaseRule):
    """Flags indexable key pages (homepage / top-level) lacking structured data."""

    code = "structured_data_missing"
    name = "Missing Structured Data"
    category = IssueCategory.STRUCTURED_DATA
    default_severity = IssueSeverity.INFO
    description = (
        "Key landing page lacks structured data markup (JSON-LD or Microdata). "
        "Implementing Schema.org markup enhances rich snippets in search results."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            if page.depth > 1 or not page.success or page.is_redirect or page.status_code != 200:
                continue
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None:
                continue

            # Skip intentionally non-indexable pages
            if "noindex" in {d.strip().lower() for d in meta.robots_directives}:
                continue
            x_robots = page.headers.get("x-robots-tag", "").lower()
            if "noindex" in x_robots or "none" in x_robots:
                continue

            has_sd = bool(meta.structured_data or meta.microdata_types)
            if not has_sd:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Key page has no Schema.org structured data (JSON-LD or Microdata)",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"depth": page.depth},
                    )
                )
        return findings


class SchemaMissingRequiredRule(BaseRule):
    """Flags common Schema.org entities that lack essential required properties."""

    code = "schema_missing_required"
    name = "Schema Missing Required Properties"
    category = IssueCategory.STRUCTURED_DATA
    default_severity = IssueSeverity.WARNING
    description = (
        "Structured data entity is missing recommended or required Schema.org properties "
        "(e.g. Product missing name or offers, Organization missing name, Article missing headline)."
    )

    REQUIRED_BY_TYPE = {
        "Product": ("name", ("offers", "price")),
        "Organization": ("name",),
        "LocalBusiness": ("name",),
        "Article": ("headline", "datepublished"),
        "BlogPosting": ("headline", "datepublished"),
        "NewsArticle": ("headline", "datepublished"),
        "BreadcrumbList": ("itemlistelement",),
    }

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or not meta.structured_data:
                continue

            all_entities = _extract_all_entities(meta.structured_data)
            page_missing: list[dict[str, Any]] = []

            for entity in all_entities:
                raw_type = entity.get("@type")
                if not raw_type:
                    continue
                type_names = raw_type if isinstance(raw_type, list) else [raw_type]
                lower_keys = {k.lower(): k for k in entity.keys()}

                for t_name in type_names:
                    clean_type = str(t_name).split("/")[-1].strip()
                    if clean_type in self.REQUIRED_BY_TYPE:
                        requirements = self.REQUIRED_BY_TYPE[clean_type]
                        missing_props: list[str] = []
                        for req in requirements:
                            if isinstance(req, tuple):
                                # At least one of the alternatives must exist
                                if not any(alt.lower() in lower_keys for alt in req):
                                    missing_props.append(f"{'/'.join(req)}")
                            else:
                                if req.lower() not in lower_keys:
                                    missing_props.append(req)

                        if missing_props:
                            page_missing.append({
                                "entity_type": clean_type,
                                "missing_properties": missing_props,
                            })

            if page_missing:
                descriptions = [
                    f"{m['entity_type']} missing {', '.join(m['missing_properties'])}"
                    for m in page_missing
                ]
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Structured data entity has missing properties: {'; '.join(descriptions)}",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"issues": page_missing},
                    )
                )
        return findings


class SchemaDuplicateEntitiesRule(BaseRule):
    """Flags conflicting duplicate top-level entities of the same type on a single page."""

    code = "schema_duplicate_entities"
    name = "Duplicate Schema Entities"
    category = IssueCategory.STRUCTURED_DATA
    default_severity = IssueSeverity.WARNING
    description = (
        "Page specifies multiple conflicting top-level entities of the same type "
        "(e.g., multiple Organization objects with conflicting names)."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or not meta.structured_data:
                continue

            all_entities = _extract_all_entities(meta.structured_data)
            org_names: set[str] = set()

            for entity in all_entities:
                raw_type = entity.get("@type")
                if not raw_type:
                    continue
                type_names = raw_type if isinstance(raw_type, list) else [raw_type]
                for t_name in type_names:
                    clean_type = str(t_name).split("/")[-1].strip()
                    if clean_type == "Organization":
                        name_val = entity.get("name")
                        if name_val and isinstance(name_val, str):
                            org_names.add(name_val.strip().lower())

            if len(org_names) > 1:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page declares {len(org_names)} conflicting Organization schemas with different names",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"conflicting_organizations": sorted(list(org_names))},
                    )
                )
        return findings
