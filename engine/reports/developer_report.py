"""Developer Report Generator.

Produces an exhaustive technical PDF report containing crawl execution matrix,
diagnostic issue inventory, in-depth technical findings with code/server repair
guidance, measured vs expected values, and diagnostic appendices.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from xml.sax.saxutils import escape

from reportlab.platypus import KeepTogether, PageBreak, Paragraph, Spacer, Table, TableStyle

from engine.analyzer.rules._helpers import has_http_or_network_error
from engine.reports.bidi import shape_bidi_text
from engine.reports.i18n import normalize_report_language, tr
from engine.reports.i18n_kb import get_dev_steps
from engine.reports.intelligence_sections import (
    build_backlinks_section,
    build_competitor_comparison_section,
    build_keyword_performance_section,
    build_module_coverage_matrix,
)
from engine.reports.snapshot_sections import (
    build_diagnostics_block,
    build_homepage_snapshot_block,
    build_keyword_usage_matrix,
)
from engine.reports.components import (
    create_badge,
    create_header_banner,
    create_kpi_summary_grid,
    format_url_paragraph,
)
from engine.reports.data_loader import classify_indexability, classify_page_status
from engine.reports.knowledge_base import (
    extract_evidence,
    get_issue_knowledge,
)
from engine.reports.styles import (
    COLOR_BG_CARD,
    COLOR_BORDER,
    COLOR_PRIMARY,
    COLOR_PRIMARY_LIGHT,
    COLOR_WHITE,
    ReportStyles,
)

if TYPE_CHECKING:
    from engine.reports.data_loader import AuditReportData


class DeveloperReportGenerator:
    """Generates the Technical Developer Audit Report flowables."""

    def __init__(self, data: AuditReportData, language: str = "en") -> None:
        self.data = data
        self.language = normalize_report_language(language)
        self.styles = ReportStyles.get_instance()

    def build_flowables(self) -> list[object]:
        """Assemble all flowables for the Technical Developer Report."""
        flowables: list[object] = []

        # 1. Header Banner & Audit Identification Card
        flowables.extend(
            create_header_banner(
                report_title=tr("dev_doc_title", self.language, shape=False),
                domain=self.data.domain,
                audit_date=self.data.audit_date,
                project_name=self.data.project.name if self.data.project else "Default Project",
                language=self.language,
            )
        )
        flowables.append(self._build_audit_identification_table())
        flowables.append(Spacer(1, 5))
        flowables.append(self._build_table_of_contents())
        flowables.append(Spacer(1, 6))

        # 2. Executive Metrics & Crawl Execution Matrix
        flowables.append(Paragraph(f"<b>{escape(tr('dev_sec_1', self.language))}</b>", self.styles.h1))
        flowables.append(create_kpi_summary_grid(self.data, language=self.language))
        flowables.append(Spacer(1, 5))

        flowables.append(self._build_crawl_matrix_table())
        flowables.append(Spacer(1, 5))
        flowables.append(self._build_health_score_methodology())
        flowables.append(Spacer(1, 6))

        # Category Scorecard (compact 2-column grid so all modules stay on Page 1)
        if self.data.module_scores:
            flowables.append(self._build_category_scorecard_table())
            flowables.append(Spacer(1, 6))

        # 3. Diagnostic Issue Inventory (with P0-P3 Priority & Canonical URL Groups)
        flowables.append(Paragraph(f"<b>{escape(tr('dev_sec_2', self.language))}</b>", self.styles.h1))
        flowables.append(self._build_issue_inventory_table())
        flowables.append(Spacer(1, 10))

        # Prioritized Developer Action Plan
        flowables.append(self._build_developer_action_plan_table())
        snap_dev = build_homepage_snapshot_block(self.data, self.language, include_full_social=True)
        if snap_dev:
            flowables.append(Spacer(1, 8))
            flowables.extend(snap_dev)
        diag_dev = build_diagnostics_block(self.data, self.language)
        if diag_dev:
            flowables.append(Spacer(1, 8))
            flowables.extend(diag_dev)
        flowables.append(Spacer(1, 8))

        # 4. Detailed Technical Findings with Repair Guidance
        flowables.append(PageBreak())
        flowables.append(
            Paragraph(f"<b>{escape(tr('dev_sec_3', self.language))}</b>", self.styles.h1)
        )
        flowables.append(
            Paragraph(
                "Each issue discovered during the audit is detailed below with measured evidence, "
                "expected values, practical search engine crawler impact, and actionable "
                "code/server repair guidance.",
                self.styles.body,
            )
        )
        flowables.append(Spacer(1, 8))

        flowables.extend(self._build_detailed_findings())
        flowables.append(Spacer(1, 8))

        # 5. Technical Appendices
        flowables.append(PageBreak())
        flowables.append(Paragraph(f"<b>{escape(tr('dev_sec_4', self.language))}</b>", self.styles.h1))
        flowables.extend(self._build_technical_appendices())
        kw_dev = self._build_keyword_intelligence_section()
        if kw_dev:
            flowables.append(Spacer(1, 8))
            flowables.extend(kw_dev)
        kw_mat_dev = build_keyword_usage_matrix(self.data, self.language)
        if kw_mat_dev:
            flowables.append(Spacer(1, 8))
            flowables.extend(kw_mat_dev)
        flowables.append(Spacer(1, 8))
        flowables.extend(build_keyword_performance_section(self.data, self.language, developer_mode=True))
        flowables.append(Spacer(1, 8))
        flowables.extend(build_competitor_comparison_section(self.data, self.language, developer_mode=True))
        flowables.append(Spacer(1, 8))
        flowables.extend(build_backlinks_section(self.data, self.language, developer_mode=True))
        flowables.append(Spacer(1, 8))
        flowables.extend(build_module_coverage_matrix(self.data, self.language))
        flowables.append(Spacer(1, 8))

        # 6. Validation, Manual Verification & Audit Limitations
        render_art = next(
            (a for a in self.data.site_artifacts if a.artifact_type == "rendering_info"),
            None,
        )
        render_stats = render_art.parsed if render_art and isinstance(render_art.parsed, dict) else {}
        cfg_map = getattr(self.data.audit_run, "config", None) or {}
        js_enabled = bool(
            render_stats.get("enabled")
            or (isinstance(cfg_map, dict) and cfg_map.get("render_js"))
        )
        if js_enabled:
            rendered_n = render_stats.get("rendered_pages", 0)
            fallback_n = render_stats.get("fallback_pages", 0)
            backend_name = render_stats.get("backend") or "local headless browser"
            manual_verif_text = (
                f"<b>Manual Verification Required:</b> This audit used JavaScript rendering "
                f"({escape(str(backend_name))}: {rendered_n} page(s) rendered, {fallback_n} static fallback(s)). "
                "Manually review any static fallback pages, robots-blocked URLs (if intentionally excluded), "
                "and business appropriateness of optional recommendations (structured data, web manifest, "
                "and security headers).<br/>"
            )
        else:
            manual_verif_text = (
                "<b>Manual Verification Required:</b> This crawler evaluated raw HTTP responses "
                "and static HTML without executing client-side JavaScript. Manually review "
                "JS-rendered content, robots-blocked URLs (if intentionally excluded), and "
                "business appropriateness of optional recommendations (structured data, web "
                "manifest, and security headers).<br/>"
            )
        flowables.append(
            Paragraph(f"<b>{escape(tr('dev_sec_5', self.language))}</b>", self.styles.h1)
        )
        flowables.append(
            Paragraph(
                "<b>Validation & Retesting:</b> After applying fixes, re-run an audit against "
                "the same seed URL and compare the Developer Report status matrix, issue codes, "
                "and Health Score against this baseline. Verify fixed 3xx/4xx/5xx responses "
                "directly with HTTP headers (e.g., <code>curl -IL</code>) and confirm canonical "
                "targets return direct 200 OK responses without intermediate hops.<br/>"
                + manual_verif_text
                + "<b>Audit Limitations:</b> Findings reflect observable conditions at crawl time. "
                "Core Web Vitals (LCP, INP, CLS) and real-user metrics are not measured by this "
                "local crawler.",
                self.styles.body,
            )
        )

        return flowables

    def _build_health_score_methodology(self) -> Paragraph:
        """Document the exact deterministic Health Score formula used in reports and UI."""
        d = self.data
        if d.total_pages_crawled == 0:
            return Paragraph(
                "<b>Health Score Methodology:</b> N/A (0 pages crawled).",
                self.styles.body_muted,
            )
        return Paragraph(
            "<b>Health Score Methodology:</b> "
            "Linear, de-duplicated coverage formula: "
            "<code>clamp(100 - sum(weight * (unique_canonical_pages / max(1, total_pages))), 0, 100)</code> "
            "where <b>critical = 24.0</b>, <b>warning = 8.0</b>, and <b>info / notice / ai_search = 0.0</b>. "
            f"Current inputs: <b>{d.critical_issues_count}</b> critical ({d.unique_critical_rules_count} rule(s)), "
            f"<b>{d.warning_issues_count}</b> warning ({d.unique_warning_rules_count} rule(s)), "
            f"<b>{d.info_issues_count}</b> info (weight 0.0 — informational notices do not "
            f"reduce the score), across <b>{d.total_pages_crawled}</b> crawled page(s). "
            "Primary Health Score matches the Dashboard, Client PDF, and XLSX workbook exactly.",
            self.styles.body_muted,
        )

    def _build_crawl_matrix_table(self) -> Table:
        """Construct table detailing crawl execution parameters and response counts."""
        d = self.data
        run = d.audit_run
        stats = run.stats

        matrix_rows = [
            [
                Paragraph("<b>Parameter</b>", self.styles.table_header),
                Paragraph("<b>Recorded Value</b>", self.styles.table_header),
                Paragraph("<b>Parameter</b>", self.styles.table_header),
                Paragraph("<b>Recorded Value</b>", self.styles.table_header),
            ],
            [
                Paragraph("<b>Target Seed URL:</b>", self.styles.table_cell_bold),
                format_url_paragraph(run.seed_url),
                Paragraph("<b>Audit Run ID:</b>", self.styles.table_cell_bold),
                Paragraph(escape(run.id), self.styles.table_cell_code),
            ],
            [
                Paragraph("<b>Audit Status:</b>", self.styles.table_cell_bold),
                Paragraph(escape(run.status.value.upper()), self.styles.table_cell_bold),
                Paragraph("<b>Execution Time:</b>", self.styles.table_cell_bold),
                Paragraph(f"{getattr(stats, 'duration_seconds', 0.0)}s", self.styles.table_cell),
            ],
            [
                Paragraph("<b>Total Discovered URLs:</b>", self.styles.table_cell_bold),
                Paragraph(
                    str(getattr(stats, "urls_discovered", len(d.pages))),
                    self.styles.table_cell,
                ),
                Paragraph("<b>Total Pages Crawled:</b>", self.styles.table_cell_bold),
                Paragraph(str(d.total_pages_crawled), self.styles.table_cell),
            ],
            [
                Paragraph(
                    "<b>Successful Pages (2xx, no redirect):</b>",
                    self.styles.table_cell_bold,
                ),
                Paragraph(str(d.successful_pages_count), self.styles.table_cell),
                Paragraph("<b>Redirected Pages:</b>", self.styles.table_cell_bold),
                Paragraph(str(d.redirect_pages_count), self.styles.table_cell),
            ],
            [
                Paragraph("<b>HTTP / Network Errors:</b>", self.styles.table_cell_bold),
                Paragraph(str(d.error_pages_count), self.styles.table_cell),
                Paragraph("<b>Robots.txt Blocked:</b>", self.styles.table_cell_bold),
                Paragraph(str(d.blocked_pages_count), self.styles.table_cell),
            ],
            [
                Paragraph("<b>Discovered Hyperlinks:</b>", self.styles.table_cell_bold),
                Paragraph(str(len(d.links)), self.styles.table_cell),
                Paragraph("<b>Indexable / Non-Indexable:</b>", self.styles.table_cell_bold),
                Paragraph(
                    f"{sum(1 for p in d.pages if classify_indexability(p, d.metadata.get(p.id) if p.id is not None else None)[0] == 'Indexable')} / "
                    f"{sum(1 for p in d.pages if classify_indexability(p, d.metadata.get(p.id) if p.id is not None else None)[0] != 'Indexable')}",
                    self.styles.table_cell,
                ),
            ],
        ]

        t = Table(matrix_rows, colWidths=[120.0, 150.0, 120.0, 150.0])  # Sum = 540 pt
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARY),
                    ("TEXTCOLOR", (0, 0), (-1, 0), COLOR_WHITE),
                    ("GRID", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [COLOR_WHITE, COLOR_BG_CARD]),
                ]
            )
        )
        return t

    def _canonical_key_for_issue(self, iss: object) -> str:
        """Resolve canonical URL group key for deduplicating parameterized aliases."""
        page_id = getattr(iss, "page_id", None)
        if page_id is not None:
            meta = self.data.metadata.get(page_id)
            if meta is not None:
                canon = (getattr(meta, "canonical_url", None) or "").strip()
                if canon:
                    return canon
            page_rec = self.data.pages_by_id.get(page_id)
            if page_rec is not None:
                return page_rec.url
        details = getattr(iss, "details", {}) or {}
        if isinstance(details, dict):
            u = details.get("url") or details.get("source_url")
            if u:
                return str(u)
        return str(id(iss))

    def _build_issue_inventory_table(self) -> Table:
        """Construct high-level inventory of all distinct detected issues."""
        rows: list[list[object]] = [
            [
                Paragraph("<b>Issue Code</b>", self.styles.table_header),
                Paragraph("<b>Diagnostic Issue Name</b>", self.styles.table_header),
                Paragraph("<b>Category</b>", self.styles.table_header),
                Paragraph("<b>Severity</b>", self.styles.table_header),
                Paragraph("<b>Status</b>", self.styles.table_header),
                Paragraph("<b>Raw / Unique</b>", self.styles.table_header),
            ]
        ]

        if not self.data.issues_by_code:
            rows.append(
                [
                    Paragraph("<i>None</i>", self.styles.table_cell),
                    Paragraph(
                        "<b>Zero diagnostic issues detected</b>", self.styles.table_cell_bold
                    ),
                    Paragraph("-", self.styles.table_cell),
                    Paragraph("CLEAN", self.styles.table_cell_bold),
                    Paragraph("—", self.styles.table_cell),
                    Paragraph("0 / 0", self.styles.table_cell),
                ]
            )
        else:

            def _sort_key(code: str) -> tuple[int, str]:
                iss_list = self.data.issues_by_code[code]
                sev = getattr(iss_list[0], "severity", "").lower()
                rank = 0 if sev == "critical" else (1 if sev == "warning" else 2)
                return (rank, code)

            sorted_codes = sorted(self.data.issues_by_code.keys(), key=_sort_key)

            for code in sorted_codes:
                iss_list = self.data.issues_by_code[code]
                first_iss = iss_list[0]
                knowledge = get_issue_knowledge(code)
                sev_lower = getattr(first_iss, "severity", "warning").lower()
                badge = create_badge(sev_lower, language=self.language)
                uniq_count = len({self._canonical_key_for_issue(x) for x in iss_list})
                if sev_lower == "critical":
                    status_lbl = "Confirmed"
                elif sev_lower == "warning":
                    status_lbl = "Review"
                else:
                    status_lbl = "Optional / Info"
                count_lbl = (
                    f"{len(iss_list)} / {uniq_count}"
                    if uniq_count != len(iss_list)
                    else str(len(iss_list))
                )

                rows.append(
                    [
                        Paragraph(escape(code), self.styles.table_cell_code),
                        Paragraph(escape(knowledge["name"]), self.styles.table_cell_bold),
                        Paragraph(
                            escape(getattr(first_iss, "category", "")),
                            self.styles.table_cell,
                        ),
                        badge,
                        Paragraph(status_lbl, self.styles.table_cell),
                        Paragraph(count_lbl, self.styles.table_cell),
                    ]
                )

        t = Table(rows, colWidths=[140.0, 142.0, 72.0, 62.0, 66.0, 58.0], repeatRows=1)  # Sum = 540 pt
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARY),
                    ("TEXTCOLOR", (0, 0), (-1, 0), COLOR_WHITE),
                    ("ALIGN", (3, 0), (5, -1), "CENTER"),
                    ("GRID", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [COLOR_WHITE, COLOR_BG_CARD]),
                ]
            )
        )
        return t

    def _build_detailed_findings(self) -> list[object]:
        """Construct detailed technical subsections for each detected issue code."""
        flowables: list[object] = []

        if not self.data.issues_by_code:
            flowables.append(
                Paragraph(
                    "<b>No diagnostic issues identified during this audit run.</b>",
                    self.styles.body,
                )
            )
            return flowables

        # Sort findings globally by Severity (CRITICAL -> WARNING -> INFO),
        # then Action Plan Priority (P0 -> P1 -> P2 -> P3 -> INFO),
        # then affected occurrence count desc, then rule code asc.
        sev_rank = {"critical": 0, "warning": 1, "info": 2}
        prio_rank = {"P0": 0, "P1": 1, "P2": 2, "P3": 3, "INFO": 4}

        def _finding_sort_key(item: tuple[str, list[object]]) -> tuple[int, int, int, str]:
            code, iss_list = item
            sev = str(getattr(iss_list[0], "severity", "info") or "info").lower().strip()
            prio = self._classify_priority(code, sev)
            unique_pages = {getattr(x, "page_id", None) for x in iss_list if getattr(x, "page_id", None) is not None}
            cnt = len(unique_pages) or len(iss_list)
            return (sev_rank.get(sev, 2), prio_rank.get(prio, 4), -cnt, code)

        sorted_findings = sorted(self.data.issues_by_code.items(), key=_finding_sort_key)

        for code, iss_list in sorted_findings:
            first_iss = iss_list[0]
            knowledge = get_issue_knowledge(code)
            sev = getattr(first_iss, "severity", "warning")

            section: list[object] = []

            # Heading with Code and Severity
            heading_text = f"<b>{escape(knowledge['name'])}</b>  [<code>{escape(code)}</code>]"
            section.append(Paragraph(heading_text, self.styles.h2))
            section.append(create_badge(sev, language=self.language))
            section.append(Spacer(1, 4))

            # Technical Impact & Repair Guidance
            impact_p = Paragraph(
                f"<b>Technical Impact:</b> {escape(knowledge['impact'])}", self.styles.body
            )
            guidance_p = Paragraph(
                f"<b>Repair Guidance:</b> {escape(knowledge['guidance'])}", self.styles.body
            )
            section.append(impact_p)
            section.append(guidance_p)
            steps = get_dev_steps(code)
            if steps:
                steps_html = f"<b>{escape(tr('dev_steps_heading', self.language))}</b><br/>" + "<br/>".join(
                    escape(s) for s in steps
                )
                section.append(Paragraph(steps_html, self.styles.body_muted))
            section.append(Spacer(1, 4))

            # Table of affected URLs with evidence
            evidence_rows: list[list[object]] = [
                [
                    Paragraph(f"<b>{escape(tr('th_url', self.language))}</b>", self.styles.table_header),
                    Paragraph(f"<b>{escape(tr('th_measured', self.language))}</b>", self.styles.table_header),
                    Paragraph(f"<b>{escape(tr('th_expected', self.language))}</b>", self.styles.table_header),
                    Paragraph(f"<b>{escape(tr('th_context', self.language))}</b>", self.styles.table_header),
                ]
            ]

            # Aggregate repetitive site-wide INFO findings to keep the PDF readable
            # while keeping total counts, sample URLs, and full export traceability.
            if sev.lower() == "info" and len(iss_list) >= 10:
                unique_urls: list[str] = []
                seen_urls: set[str] = set()
                for iss in iss_list:
                    u = getattr(iss, "details", {}).get("url") or ""
                    if not u and getattr(iss, "page_id", None) is not None:
                        p_rec = self.data.pages_by_id.get(iss.page_id)
                        if p_rec:
                            u = p_rec.url
                    if u and u not in seen_urls:
                        seen_urls.add(u)
                        unique_urls.append(u)
                sample_urls = ", ".join(unique_urls[:5])
                summary_text = (
                    f"<b>Site-wide informational finding:</b> Affects "
                    f"<b>{len(iss_list)}</b> page(s)"
                    + (f" ({len(unique_urls)} unique URL(s))" if unique_urls else "")
                    + ". Full URL list is preserved in the audit database and "
                    "CSV/TSV/JSON/HTML/XLSX exports."
                )
                if sample_urls:
                    summary_text += f"<br/><b>Sample affected URLs:</b> {escape(sample_urls)}"
                section.append(Paragraph(summary_text, self.styles.body_muted))
                section.append(Spacer(1, 10))
                flowables.append(KeepTogether(section))
                continue

            # Show up to 25 affected instances per issue to keep PDF bounded
            for iss in iss_list[:25]:
                url_str = getattr(iss, "details", {}).get("url") or "-"
                if url_str == "-" and getattr(iss, "page_id", None) is not None:
                    p_rec = self.data.pages_by_id.get(iss.page_id)
                    if p_rec:
                        url_str = p_rec.url

                measured, expected, context = extract_evidence(getattr(iss, "details", {}))
                if expected == "-" and "expected" in knowledge:
                    expected = knowledge["expected"]
                if measured == "-":
                    if code == "h1_missing":
                        measured = "0 H1 tags"
                    elif code == "sitemap_missing_indexable_page":
                        measured = "Not in sitemap"
                    else:
                        measured = "Not available"

                is_url_measured = measured.startswith(("http://", "https://"))
                is_url_expected = expected.startswith(("http://", "https://"))
                evidence_rows.append(
                    [
                        format_url_paragraph(url_str),
                        format_url_paragraph(measured) if is_url_measured else Paragraph(escape(shape_bidi_text(measured)), self.styles.table_cell),
                        format_url_paragraph(expected) if is_url_expected else Paragraph(escape(shape_bidi_text(expected)), self.styles.table_cell),
                        Paragraph(
                            escape(shape_bidi_text(context or getattr(iss, "message", "-"))),
                            self.styles.table_cell,
                        ),
                    ]
                )

            if len(iss_list) > 25:
                uniq_n = len({self._canonical_key_for_issue(x) for x in iss_list})
                extra_msg = (
                    f"<i>... +{len(iss_list) - 25} additional URL occurrence(s) "
                    f"({uniq_n} unique canonical URL(s) total). Full list preserved in "
                    f"the audit database and CSV/XLSX/JSON/HTML exports.</i>"
                )
                evidence_rows.append(
                    [
                        Paragraph(extra_msg, self.styles.table_cell_bold),
                        Paragraph("-", self.styles.table_cell),
                        Paragraph("-", self.styles.table_cell),
                        Paragraph("-", self.styles.table_cell),
                    ]
                )

            ev_table = Table(
                evidence_rows, colWidths=[150.0, 92.0, 108.0, 190.0], repeatRows=1
            )  # Sum = 540 pt
            ev_table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARY_LIGHT),
                        ("TEXTCOLOR", (0, 0), (-1, 0), COLOR_WHITE),
                        ("GRID", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("TOPPADDING", (0, 0), (-1, -1), 3),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [COLOR_WHITE, COLOR_BG_CARD]),
                    ]
                )
            )

            # Keep heading/badge/guidance together with short tables so headings
            # are never orphaned at the bottom of a page, while allowing long tables
            # to split cleanly across pages.
            if len(evidence_rows) <= 16:
                flowables.append(KeepTogether(section + [ev_table, Spacer(1, 10)]))
            else:
                flowables.append(KeepTogether(section))
                flowables.append(ev_table)
                flowables.append(Spacer(1, 10))

        return flowables

    def _build_technical_appendices(self) -> list[object]:
        """Construct data-grounded appendices covering server responses, redirects, and links."""
        flowables: list[object] = []
        d = self.data

        # Appendix A: Non-200 HTTP Responses & Robots-Blocked URLs
        flowables.append(
            Paragraph("<b>Appendix A: HTTP Response Status Matrix</b>", self.styles.h2)
        )
        matrix_pages = [
            p
            for p in d.pages
            if classify_page_status(p) in ("error", "blocked")
        ]

        if not matrix_pages:
            flowables.append(
                Paragraph(
                    "No HTTP 4xx/5xx, network errors, or robots.txt blocked URLs recorded.",
                    self.styles.body_muted,
                )
            )
        else:
            app_a_rows = [
                [
                    Paragraph("<b>Status</b>", self.styles.table_header),
                    Paragraph("<b>URL</b>", self.styles.table_header),
                    Paragraph("<b>Response Time</b>", self.styles.table_header),
                    Paragraph("<b>Recorded Error / Message</b>", self.styles.table_header),
                ]
            ]
            for p in matrix_pages[:30]:
                bucket = classify_page_status(p)
                if bucket == "blocked":
                    status_label = "ROBOTS BLOCKED"
                    detail_msg = p.error or "Skipped: disallowed by robots.txt"
                elif p.status_code:
                    status_label = f"HTTP {p.status_code}"
                    detail_msg = p.error or "Failed"
                else:
                    status_label = "ERR"
                    detail_msg = p.error or "Failed"
                app_a_rows.append(
                    [
                        Paragraph(status_label, self.styles.table_cell_bold),
                        format_url_paragraph(p.url),
                        Paragraph(f"{p.response_time_ms:.1f} ms", self.styles.table_cell),
                        Paragraph(escape(detail_msg), self.styles.table_cell),
                    ]
                )
            t_a = Table(app_a_rows, colWidths=[85.0, 210.0, 70.0, 175.0])
            t_a.setStyle(self._default_table_style())
            flowables.append(t_a)

        flowables.append(Spacer(1, 10))

        # Appendix B: Redirects & Canonical / Indexability Audit
        flowables.append(
            Paragraph("<b>Appendix B: Redirect, Canonical &amp; Indexability Audit</b>", self.styles.h2)
        )
        non_indexable_rows = [
            [
                Paragraph("<b>URL</b>", self.styles.table_header),
                Paragraph("<b>Indexability</b>", self.styles.table_header),
                Paragraph("<b>Status</b>", self.styles.table_header),
                Paragraph("<b>Canonical Target</b>", self.styles.table_header),
            ]
        ]
        non_idx_pages = []
        for p in d.pages:
            meta = d.metadata.get(p.id) if p.id is not None else None
            idx_lbl, idx_status = classify_indexability(p, meta)
            if idx_lbl != "Indexable":
                canon_t = (getattr(meta, "canonical_url", None) or "—") if meta else "—"
                non_idx_pages.append((p.url, idx_lbl, idx_status, canon_t))
        if non_idx_pages:
            for u, idx_lbl, idx_status, canon_t in non_idx_pages[:40]:
                non_indexable_rows.append(
                    [
                        format_url_paragraph(u),
                        Paragraph(escape(idx_lbl), self.styles.table_cell_bold),
                        Paragraph(escape(idx_status or "—"), self.styles.table_cell),
                        format_url_paragraph(canon_t) if canon_t != "—" else Paragraph("—", self.styles.table_cell),
                    ]
                )
            t_idx = Table(non_indexable_rows, colWidths=[195.0, 75.0, 95.0, 175.0], repeatRows=1)
            t_idx.setStyle(self._default_table_style())
            flowables.append(
                Paragraph(
                    f"<b>Non-Indexable URLs ({len(non_idx_pages)} total; "
                    f"{len(d.pages) - len(non_idx_pages)} Indexable):</b>",
                    self.styles.body_muted,
                )
            )
            flowables.append(t_idx)
            flowables.append(Spacer(1, 6))
        else:
            flowables.append(
                Paragraph(
                    f"All {len(d.pages)} crawled URL(s) are Indexable.",
                    self.styles.body_muted,
                )
            )
        redir_pages = [p for p in d.pages if p.is_redirect or p.redirect_count > 0]
        if not redir_pages:
            flowables.append(
                Paragraph(
                    "No 3xx redirects or redirect chains discovered.", self.styles.body_muted
                )
            )
        else:
            app_b_rows = [
                [
                    Paragraph("<b>Source URL</b>", self.styles.table_header),
                    Paragraph("<b>Hops</b>", self.styles.table_header),
                    Paragraph("<b>Final Destination URL</b>", self.styles.table_header),
                ]
            ]
            for p in redir_pages[:30]:
                app_b_rows.append(
                    [
                        format_url_paragraph(p.url),
                        Paragraph(
                            str(len(p.redirect_history) or p.redirect_count or 1),
                            self.styles.table_cell,
                        ),
                        format_url_paragraph(p.final_url),
                    ]
                )
            t_b = Table(app_b_rows, colWidths=[240.0, 50.0, 250.0])
            t_b.setStyle(self._default_table_style())
            flowables.append(t_b)

        flowables.append(Spacer(1, 10))

        # Appendix C: Broken Internal Links Audit
        flowables.append(
            Paragraph("<b>Appendix C: Internal Hyperlink Integrity</b>", self.styles.h2)
        )
        def _is_broken_target(link: object) -> bool:
            target_id = getattr(link, "target_page_id", None)
            if target_id is not None and target_id in d.pages_by_id:
                return has_http_or_network_error(d.pages_by_id[target_id])
            target_url = getattr(link, "url", None)
            if target_url in d.pages_by_url:
                return has_http_or_network_error(d.pages_by_url[target_url])
            return False

        broken_links = [
            lk for lk in d.links if lk.is_internal and _is_broken_target(lk)
        ]

        if not broken_links:
            flowables.append(
                Paragraph(
                    "No broken internal links detected across audited pages.",
                    self.styles.body_muted,
                )
            )
        else:
            app_c_rows = [
                [
                    Paragraph("<b>Source URL</b>", self.styles.table_header),
                    Paragraph("<b>Target URL</b>", self.styles.table_header),
                    Paragraph("<b>Anchor Text</b>", self.styles.table_header),
                ]
            ]
            for lk in broken_links[:30]:
                src_page = d.pages_by_id.get(lk.source_page_id)
                src_url = src_page.url if src_page else f"Page ID {lk.source_page_id}"
                app_c_rows.append(
                    [
                        format_url_paragraph(src_url),
                        format_url_paragraph(lk.url),
                        Paragraph(escape(lk.anchor_text or "(none)"), self.styles.table_cell),
                    ]
                )
            t_c = Table(app_c_rows, colWidths=[200.0, 220.0, 120.0])
            t_c.setStyle(self._default_table_style())
            flowables.append(t_c)

        flowables.append(Spacer(1, 10))
        flowables.extend(self._build_extended_appendices())

        return flowables

    @staticmethod
    def _classify_priority(code: str, severity: str) -> str:
        sev = (severity or "").lower().strip()
        if code in (
            "missing_favicon",
            "missing_manifest",
            "security_headers_missing",
            "missing_cache_control",
            "excessive_scripts",
            "excessive_stylesheets",
            "canonical_missing",
            "noindex_directive",
            "low_text_ratio",
            "title_too_long",
            "title_too_short",
            "meta_description_too_long",
            "meta_description_too_short",
            "h1_duplicate",
            "internal_link_nofollow",
            "llms_txt_missing",
            "llms_txt_format_note",
            "ai_crawlers_blocked_robots",
            "js_rendering_dependent",
            "cms_detected",
        ):
            return "INFO" if sev == "info" else "P3"
        if sev == "critical":
            return "P0"
        if sev == "warning":
            if code in (
                "broken_internal_link",
                "canonical_points_to_error",
                "canonical_points_to_redirect",
                "sitemap_contains_noindex",
                "sitemap_contains_non_200",
                "hreflang_target_non_indexable",
                "hreflang_non_reciprocal",
                "aria_reference_missing_id",
                "link_without_accessible_name",
                "mixed_content_active",
            ):
                return "P1"
            return "P2"
        return "INFO"

    @staticmethod
    def _owner_role(category: str, code: str) -> str:
        if category in ("content", "social") or code in (
            "title_duplicate",
            "meta_description_duplicate",
            "thin_content",
            "h1_missing",
        ):
            return "Content / SEO"
        if category in ("indexability", "international", "structured_data"):
            return "Developer / SEO"
        return "Developer"

    def _build_audit_identification_table(self) -> Table:
        ar = self.data.audit_run
        cfg = ar.config
        if isinstance(cfg, dict):
            max_pages_val = cfg.get("max_pages", "—")
            max_depth_val = cfg.get("max_depth", "—")
            t_country = cfg.get("target_country")
            t_lang = cfg.get("target_language")
        else:
            max_pages_val = getattr(cfg, "max_pages", "—") if cfg is not None else "—"
            max_depth_val = getattr(cfg, "max_depth", "—") if cfg is not None else "—"
            t_country = getattr(cfg, "target_country", None) if cfg is not None else None
            t_lang = getattr(cfg, "target_language", None) if cfg is not None else None
        target_label = (
            f"{str(t_country).upper() if t_country else 'Not set'} / {str(t_lang).lower() if t_lang else 'Not set'}"
            if (t_country or t_lang)
            else "Not configured"
        )
        render_art = next((a for a in self.data.site_artifacts if a.artifact_type == "rendering_info"), None)
        js_mode = (
            f"JS Rendering ON ({render_art.parsed.get('backend', 'local')})"
            if render_art and render_art.parsed.get("enabled")
            else "Static HTTP (JS rendering off)"
        )
        rows = [
            [
                Paragraph("<b>Audit Run ID</b>", self.styles.table_cell_bold),
                Paragraph(escape(str(ar.id)), self.styles.table_cell_code),
                Paragraph("<b>Status</b>", self.styles.table_cell_bold),
                Paragraph(escape(str(ar.status.value if hasattr(ar.status, "value") else ar.status)), self.styles.table_cell),
            ],
            [
                Paragraph("<b>Seed URL</b>", self.styles.table_cell_bold),
                format_url_paragraph(str(self.data.seed_url)),
                Paragraph("<b>Crawl Mode</b>", self.styles.table_cell_bold),
                Paragraph(escape(js_mode), self.styles.table_cell),
            ],
            [
                Paragraph("<b>Started / Completed</b>", self.styles.table_cell_bold),
                Paragraph(
                    escape(f"{str(ar.started_at)[:19]} / {str(ar.completed_at or '—')[:19]}"),
                    self.styles.table_cell,
                ),
                Paragraph("<b>Max Pages / Depth</b>", self.styles.table_cell_bold),
                Paragraph(
                    escape(f"{max_pages_val} / {max_depth_val}"),
                    self.styles.table_cell,
                ),
            ],
            [
                Paragraph("<b>Target Country / Lang</b>", self.styles.table_cell_bold),
                Paragraph(escape(target_label), self.styles.table_cell),
                Paragraph("<b>Scoring Method</b>", self.styles.table_cell_bold),
                Paragraph(escape("Template-Adjusted (Linear, De-duplicated)"), self.styles.table_cell),
            ],
        ]
        t = Table(rows, colWidths=[92.0, 196.0, 88.0, 164.0])
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, -1), COLOR_BG_CARD),
                    ("BACKGROUND", (2, 0), (2, -1), COLOR_BG_CARD),
                    ("GRID", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ]
            )
        )
        return t

    def _build_table_of_contents(self) -> Paragraph:
        return Paragraph(
            f"<b>{escape(tr('dev_toc_contents', self.language))}</b>  "
            "1. Audit Metrics &amp; Crawl Matrix  ·  "
            "2. Diagnostic Issue Inventory &amp; Developer Action Plan  ·  "
            "3. Detailed Technical Findings &amp; Repair Guidance  ·  "
            "4. Technical Appendices (A–H)  ·  "
            "5. Validation, Manual Verification &amp; Limitations",
            self.styles.body_muted,
        )

    def _is_js_rendering_enabled(self) -> bool:
        render_art = next(
            (a for a in self.data.site_artifacts if a.artifact_type == "rendering_info"),
            None,
        )
        render_stats = render_art.parsed if render_art and isinstance(render_art.parsed, dict) else {}
        cfg_map = getattr(self.data.audit_run, "config", None) or {}
        return bool(
            render_stats.get("enabled")
            or (isinstance(cfg_map, dict) and cfg_map.get("render_js"))
        )

    def _build_category_scorecard_table(self) -> Table:
        from engine.reports.data_loader import score_to_grade

        js_on = self._is_js_rendering_enabled()
        cwv_note = (
            "Not measured (Lighthouse/CrUX not run; DOM collected via local headless browser)"
            if js_on
            else "Not measured (Lighthouse/CrUX not run; static HTTP HTML only)"
        )
        entries: list[tuple[str, str, str]] = []
        for mod_name, sc in sorted(self.data.module_scores.items()):
            entries.append((mod_name, f"{sc:.1f}%", score_to_grade(sc)))
        entries.append(("Core Web Vitals (CrUX / Lighthouse)", "N/A", "—"))
        entries.append(("Computed WCAG Color Contrast", "N/A", "—"))

        rows = [
            [
                Paragraph("<b>Module</b>", self.styles.table_header),
                Paragraph("<b>Score</b>", self.styles.table_header),
                Paragraph("<b>Grade</b>", self.styles.table_header),
                Paragraph("<b>Module</b>", self.styles.table_header),
                Paragraph("<b>Score</b>", self.styles.table_header),
                Paragraph("<b>Grade</b>", self.styles.table_header),
            ]
        ]
        for i in range(0, len(entries), 2):
            l_name, l_sc, l_gr = entries[i]
            if i + 1 < len(entries):
                r_name, r_sc, r_gr = entries[i + 1]
            else:
                r_name, r_sc, r_gr = "", "", ""
            rows.append(
                [
                    Paragraph(f"<b>{escape(l_name)}</b>", self.styles.table_cell),
                    Paragraph(escape(l_sc), self.styles.table_cell),
                    Paragraph(f"<b>{escape(l_gr)}</b>", self.styles.table_cell),
                    Paragraph(f"<b>{escape(r_name)}</b>" if r_name else "", self.styles.table_cell),
                    Paragraph(escape(r_sc), self.styles.table_cell),
                    Paragraph(f"<b>{escape(r_gr)}</b>" if r_gr else "", self.styles.table_cell),
                ]
            )
        rows.append(
            [
                Paragraph(
                    f"<i><b>Measurement notes:</b> AI Search / GEO is optional informational only (no penalty). "
                    f"Core Web Vitals: {escape(cwv_note)}. Color contrast requires computed layout paint styles.</i>",
                    self.styles.body_muted,
                ),
                "",
                "",
                "",
                "",
                "",
            ]
        )
        t = Table(rows, colWidths=[185.0, 45.0, 40.0, 185.0, 45.0, 40.0], repeatRows=1)
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARY_LIGHT),
                    ("TEXTCOLOR", (0, 0), (-1, 0), COLOR_WHITE),
                    ("GRID", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
                    ("ALIGN", (1, 0), (2, -2), "CENTER"),
                    ("ALIGN", (4, 0), (5, -2), "CENTER"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -2), [COLOR_WHITE, COLOR_BG_CARD]),
                    ("SPAN", (0, -1), (-1, -1)),
                    ("BACKGROUND", (0, -1), (-1, -1), COLOR_BG_CARD),
                ]
            )
        )
        return t

    def _build_developer_action_plan_table(self) -> object:
        rows = [
            [
                Paragraph("<b>Priority</b>", self.styles.table_header),
                Paragraph("<b>Rule ID</b>", self.styles.table_header),
                Paragraph("<b>Owner</b>", self.styles.table_header),
                Paragraph("<b>Pages</b>", self.styles.table_header),
                Paragraph("<b>Verification Method</b>", self.styles.table_header),
            ]
        ]
        entries: list[tuple[int, str, str, str, int, str, str]] = []
        prio_order = {"P0": 0, "P1": 1, "P2": 2, "P3": 3, "INFO": 4}
        for code, iss_list in self.data.issues_by_code.items():
            first = iss_list[0]
            prio = self._classify_priority(code, getattr(first, "severity", "info"))
            if prio == "INFO":
                continue
            unique_pages = {i.page_id for i in iss_list if i.page_id is not None}
            raw_cnt = len(unique_pages) or len(iss_list)
            uniq_canon = len({self._canonical_key_for_issue(x) for x in iss_list})
            cnt_label = f"{raw_cnt} ({uniq_canon} uniq)" if uniq_canon != raw_cnt else str(raw_cnt)
            owner = self._owner_role(getattr(first, "category", ""), code)
            verify = "Re-run audit and verify 0 occurrences" if prio in ("P0", "P1") else "Confirm on next scheduled audit"
            entries.append((prio_order.get(prio, 4), prio, code, owner, raw_cnt, cnt_label, verify))
        entries.sort(key=lambda x: (x[0], -x[4], x[2]))
        if not entries:
            return Paragraph("<i>No P0–P3 developer actions required from this audit.</i>", self.styles.body_muted)
        for _, prio, code, owner, _cnt, cnt_label, verify in entries[:25]:
            rows.append(
                [
                    Paragraph(f"<b>{prio}</b>", self.styles.table_cell),
                    Paragraph(escape(code), self.styles.table_cell_code),
                    Paragraph(escape(owner), self.styles.table_cell),
                    Paragraph(escape(cnt_label), self.styles.table_cell),
                    Paragraph(escape(verify), self.styles.table_cell),
                ]
            )
        t = Table(rows, colWidths=[45.0, 150.0, 85.0, 75.0, 185.0], repeatRows=1)
        t.setStyle(self._default_table_style())
        return KeepTogether(
            [
                Paragraph("<b>Developer Action Plan (P0–P3 Prioritized)</b>", self.styles.h2),
                Spacer(1, 3),
                t,
            ]
        )

    def _build_extended_appendices(self) -> list[object]:
        """Appendices F, G, K, L, and M grounded strictly in stored crawl artifacts."""
        out: list[object] = []
        render_art = next((a for a in self.data.site_artifacts if a.artifact_type == "rendering_info"), None)
        render_parsed = render_art.parsed if render_art and isinstance(render_art.parsed, dict) else {}

        # Appendix D: Broken Image Verification & Heavy Assets (> 100 KB)
        out.append(Paragraph("<b>Appendix D: Broken Image Verification &amp; Heavy Assets</b>", self.styles.h2))
        broken_imgs = render_parsed.get("broken_images") or []
        if not broken_imgs:
            out.append(Paragraph("No verified broken image URLs (HTTP 4xx/5xx) detected in probed images.", self.styles.body_muted))
        else:
            rows = [[Paragraph("<b>HTTP</b>", self.styles.table_header), Paragraph("<b>Image URL</b>", self.styles.table_header), Paragraph("<b>Source Page</b>", self.styles.table_header)]]
            for item in broken_imgs[:50]:
                rows.append([
                    Paragraph(str(item.get("status_code", "ERR")), self.styles.table_cell_bold),
                    format_url_paragraph(str(item.get("image_url", ""))),
                    format_url_paragraph(str(item.get("source_url", ""))),
                ])
            tf = Table(rows, colWidths=[55.0, 250.0, 235.0], repeatRows=1)
            tf.setStyle(self._default_table_style())
            out.append(tf)
        image_meta = render_parsed.get("image_metadata") or []
        heavy_imgs = sorted(
            [m for m in image_meta if isinstance(m, dict) and int(m.get("size_bytes") or 0) > 102_400],
            key=lambda x: int(x.get("size_bytes") or 0),
            reverse=True,
        )
        if heavy_imgs:
            heavy_page_issues = len(self.data.issues_by_code.get("image_heavy_file", []))
            out.append(Spacer(1, 6))
            out.append(
                Paragraph(
                    f"<b>Unique Heavy Image Assets (&gt; 100 KB): {len(heavy_imgs)} probed asset(s)</b> "
                    f"<i>(Section 3 flags {heavy_page_issues} affected page(s), worst image per page)</i>:",
                    self.styles.body_muted,
                )
            )
            h_rows = [[
                Paragraph("<b>Size (KB)</b>", self.styles.table_header),
                Paragraph("<b>Dims</b>", self.styles.table_header),
                Paragraph("<b>Type</b>", self.styles.table_header),
                Paragraph("<b>Image URL</b>", self.styles.table_header),
            ]]
            for m in heavy_imgs[:30]:
                sz_kb = round(int(m.get("size_bytes") or 0) / 1024.0, 1)
                h_rows.append([
                    Paragraph(f"<b>{sz_kb}</b>", self.styles.table_cell),
                    Paragraph(escape(str(m.get("dimensions") or "—")), self.styles.table_cell),
                    Paragraph(escape(str(m.get("content_type") or "—")), self.styles.table_cell),
                    format_url_paragraph(str(m.get("image_url", ""))),
                ])
            th = Table(h_rows, colWidths=[55.0, 65.0, 80.0, 340.0], repeatRows=1)
            th.setStyle(self._default_table_style())
            out.append(th)
        out.append(Spacer(1, 8))

        # Appendix E: Robots.txt, Sitemap, Blocked Subresources & llms.txt Summary
        out.append(Paragraph("<b>Appendix E: Robots.txt, Sitemap &amp; Optional llms.txt</b>", self.styles.h2))
        site_arts = [a for a in self.data.site_artifacts if a.artifact_type in ("robots_txt", "sitemap", "llms_txt")]
        if not site_arts:
            out.append(Paragraph("No site-level artifacts recorded for this audit.", self.styles.body_muted))
        else:
            rows = [[Paragraph("<b>Artifact</b>", self.styles.table_header), Paragraph("<b>URL</b>", self.styles.table_header), Paragraph("<b>Status</b>", self.styles.table_header), Paragraph("<b>Summary</b>", self.styles.table_header)]]
            for a in site_arts:
                p = a.parsed or {}
                if a.artifact_type == "sitemap":
                    summ = f"{len(p.get('sitemaps_found', []))} file(s), {p.get('discovered_url_count', 0)} URL(s)"
                elif a.artifact_type == "llms_txt":
                    summ = "Present" if p.get("exists") else "Not found (optional)"
                else:
                    summ = f"Exists={p.get('exists')}, sitemaps={len(p.get('sitemaps', []))}"
                rows.append([
                    Paragraph(escape(a.artifact_type), self.styles.table_cell_bold),
                    format_url_paragraph(a.url),
                    Paragraph(str(a.status_code or "—"), self.styles.table_cell),
                    Paragraph(escape(summ), self.styles.table_cell),
                ])
            tg = Table(rows, colWidths=[80.0, 230.0, 50.0, 180.0], repeatRows=1)
            tg.setStyle(self._default_table_style())
            out.append(tg)
        blocked_res = render_parsed.get("blocked_resources") or []
        if blocked_res:
            out.append(Spacer(1, 6))
            out.append(Paragraph(f"<b>Subresources Blocked by robots.txt ({len(blocked_res)} total):</b>", self.styles.body_muted))
            b_rows = [[
                Paragraph("<b>Matched Rule</b>", self.styles.table_header),
                Paragraph("<b>Resource URL</b>", self.styles.table_header),
                Paragraph("<b>Source Page</b>", self.styles.table_header),
            ]]
            for item in blocked_res[:30]:
                b_rows.append([
                    Paragraph(escape(str(item.get("matched_robots_line") or "Disallowed")), self.styles.table_cell_code),
                    format_url_paragraph(str(item.get("resource_url", ""))),
                    format_url_paragraph(str(item.get("source_url", ""))),
                ])
            tb = Table(b_rows, colWidths=[100.0, 230.0, 210.0], repeatRows=1)
            tb.setStyle(self._default_table_style())
            out.append(tb)
        out.append(Spacer(1, 8))

        # Appendix F: Accessibility Measurements
        out.append(Paragraph("<b>Appendix F: Structural Accessibility Findings</b>", self.styles.h2))
        a11y_issues = self.data.issues_by_category.get("accessibility", [])
        if not a11y_issues:
            out.append(Paragraph("No structural HTML accessibility defects detected (static scan does not claim full WCAG compliance).", self.styles.body_muted))
        else:
            rows = [[Paragraph("<b>Rule</b>", self.styles.table_header), Paragraph("<b>Page URL</b>", self.styles.table_header), Paragraph("<b>Finding</b>", self.styles.table_header)]]
            for iss in a11y_issues[:40]:
                url = str((iss.details or {}).get("url") or (self.data.pages_by_id[iss.page_id].url if iss.page_id in self.data.pages_by_id else "—"))
                rows.append([
                    Paragraph(escape(iss.code), self.styles.table_cell_code),
                    format_url_paragraph(url),
                    Paragraph(escape(shape_bidi_text(iss.message)), self.styles.table_cell),
                ])
            tk = Table(rows, colWidths=[135.0, 225.0, 180.0], repeatRows=1)
            tk.setStyle(self._default_table_style())
            out.append(tk)
        out.append(Spacer(1, 8))

        # Appendix G: JavaScript Rendering Telemetry
        out.append(Paragraph("<b>Appendix G: JavaScript Rendering Coverage</b>", self.styles.h2))
        if not render_parsed.get("enabled"):
            out.append(Paragraph("JavaScript rendering was disabled for this audit (standard static HTTP crawl).", self.styles.body_muted))
        else:
            out.append(
                Paragraph(
                    f"Backend: <b>{escape(str(render_parsed.get('backend', '—')))}</b> · "
                    f"Rendered pages: <b>{render_parsed.get('rendered_pages', 0)}</b> · "
                    f"Static fallbacks: <b>{render_parsed.get('fallback_pages', 0)}</b> · "
                    f"Skipped (cap {render_parsed.get('max_js_renders', '—')}): <b>{render_parsed.get('skipped_cap_pages', 0)}</b>.",
                    self.styles.body,
                )
            )
        out.append(Spacer(1, 8))

        # Appendix H: Measurement Limitations
        out.append(Paragraph("<b>Appendix H: Measurement Limitations &amp; Unverified Checks</b>", self.styles.h2))
        out.append(
            Paragraph(
                "Not measured by this local audit engine (requires external or full-paint tools): "
                "real-user Core Web Vitals (CrUX / Field LCP, INP, CLS), Lighthouse lab throttling "
                "traces (unused JS/CSS byte savings), computed-style WCAG color contrast (4.5:1), "
                "and external backlink authority.",
                self.styles.body_muted,
            )
        )
        # Appendices I, J, K: Complete URL Inventory, XML Sitemap Eligibility, Pro Suite v2
        from engine.reports.v2_sections import build_v2_developer_appendices

        out.extend(build_v2_developer_appendices(self.data, self.styles, self._default_table_style()))
        return out

    def _build_keyword_intelligence_section(self) -> list[object]:
        """Build a technical Keyword Intelligence table grounded strictly in extracted SQLite rows."""
        kws = self.data.keywords or []
        if not kws:
            return []
        rows = [
            [
                Paragraph(f"<b>{escape(tr('kw_th_term', self.language))}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(tr('kw_th_cluster', self.language))}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(tr('kw_th_intent', self.language))}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(tr('kw_th_pages', self.language))}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(tr('kw_th_freq', self.language))}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(tr('kw_th_score', self.language))}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(tr('kw_th_cannib', self.language))}</b>", self.styles.table_header),
            ]
        ]
        for kw in kws[:25]:
            cannib_lbl = tr("yes_label", self.language) if kw.get("is_cannibalized") else tr("no_label", self.language)
            rows.append(
                [
                    Paragraph(escape(shape_bidi_text(str(kw.get("term") or ""))), self.styles.table_cell_bold),
                    Paragraph(escape(shape_bidi_text(str(kw.get("cluster") or "—"))), self.styles.table_cell),
                    Paragraph(escape(str(kw.get("intent") or "—")), self.styles.table_cell),
                    Paragraph(str(kw.get("page_count", 0)), self.styles.table_cell),
                    Paragraph(str(kw.get("frequency", 0)), self.styles.table_cell),
                    Paragraph(f"{float(kw.get('relevance_score', 0.0)):.1f}", self.styles.table_cell),
                    Paragraph(escape(cannib_lbl), self.styles.table_cell),
                ]
            )
        t = Table(rows, colWidths=[145.0, 95.0, 80.0, 48.0, 48.0, 62.0, 62.0], repeatRows=1)
        t.setStyle(self._default_table_style())
        return [
            Paragraph(f"<b>{escape(tr('kw_dev_title', self.language))}</b>", self.styles.h2),
            Paragraph(escape(tr("kw_origin_note", self.language)), self.styles.body_muted),
            Spacer(1, 3),
            t,
        ]

    def _default_table_style(self) -> TableStyle:
        return TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARY_LIGHT),
                ("TEXTCOLOR", (0, 0), (-1, 0), COLOR_WHITE),
                ("GRID", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [COLOR_WHITE, COLOR_BG_CARD]),
            ]
        )
