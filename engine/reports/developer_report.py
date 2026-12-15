"""Developer Report Generator.

Produces an exhaustive technical PDF report containing crawl execution matrix,
diagnostic issue inventory, in-depth technical findings with code/server repair
guidance, measured vs expected values, and diagnostic appendices.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from xml.sax.saxutils import escape

from reportlab.platypus import KeepTogether, PageBreak, Paragraph, Spacer, Table, TableStyle

from engine.reports.components import (
    create_badge,
    create_header_banner,
    create_kpi_summary_grid,
    format_url_paragraph,
)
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

    def __init__(self, data: AuditReportData) -> None:
        self.data = data
        self.styles = ReportStyles.get_instance()

    def build_flowables(self) -> list[object]:
        """Assemble all flowables for the Technical Developer Report."""
        flowables: list[object] = []

        # 1. Header Banner
        flowables.extend(
            create_header_banner(
                report_title="SEO TECHNICAL AUDIT & DEVELOPER REPORT",
                domain=self.data.domain,
                audit_date=self.data.audit_date,
                project_name=self.data.project.name if self.data.project else "Default Project",
            )
        )
        flowables.append(Spacer(1, 14))

        # 2. Executive Metrics & Crawl Execution Matrix
        flowables.append(Paragraph("<b>1. Audit Metrics & Crawl Matrix</b>", self.styles.h1))
        flowables.append(create_kpi_summary_grid(self.data))
        flowables.append(Spacer(1, 10))

        flowables.append(self._build_crawl_matrix_table())
        flowables.append(Spacer(1, 14))

        # 3. Diagnostic Issue Inventory
        flowables.append(Paragraph("<b>2. Diagnostic Issue Inventory</b>", self.styles.h1))
        flowables.append(self._build_issue_inventory_table())
        flowables.append(Spacer(1, 14))

        # 4. Detailed Technical Findings with Repair Guidance
        flowables.append(PageBreak())
        flowables.append(
            Paragraph("<b>3. Detailed Technical Findings & Repair Guidance</b>", self.styles.h1)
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
        flowables.append(Spacer(1, 14))

        # 5. Technical Appendices
        flowables.append(PageBreak())
        flowables.append(Paragraph("<b>4. Technical Appendices</b>", self.styles.h1))
        flowables.extend(self._build_technical_appendices())

        return flowables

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
                Paragraph("<b>HTTP 200 Success:</b>", self.styles.table_cell_bold),
                Paragraph(str(d.successful_pages_count), self.styles.table_cell),
                Paragraph("<b>HTTP 3xx Redirects:</b>", self.styles.table_cell_bold),
                Paragraph(str(d.redirect_pages_count), self.styles.table_cell),
            ],
            [
                Paragraph("<b>HTTP 4xx/5xx Errors:</b>", self.styles.table_cell_bold),
                Paragraph(str(d.error_pages_count), self.styles.table_cell),
                Paragraph("<b>Discovered Hyperlinks:</b>", self.styles.table_cell_bold),
                Paragraph(str(len(d.links)), self.styles.table_cell),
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
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [COLOR_WHITE, COLOR_BG_CARD]),
                ]
            )
        )
        return t

    def _build_issue_inventory_table(self) -> Table:
        """Construct high-level inventory of all distinct detected issues."""
        rows: list[list[object]] = [
            [
                Paragraph("<b>Issue Code</b>", self.styles.table_header),
                Paragraph("<b>Diagnostic Issue Name</b>", self.styles.table_header),
                Paragraph("<b>Category</b>", self.styles.table_header),
                Paragraph("<b>Severity</b>", self.styles.table_header),
                Paragraph("<b>Occurrences</b>", self.styles.table_header),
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
                    Paragraph("0", self.styles.table_cell),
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
                badge = create_badge(getattr(first_iss, "severity", "warning"))

                rows.append(
                    [
                        Paragraph(escape(code), self.styles.table_cell_code),
                        Paragraph(escape(knowledge["name"]), self.styles.table_cell_bold),
                        Paragraph(
                            escape(getattr(first_iss, "category", "")),
                            self.styles.table_cell,
                        ),
                        badge,
                        Paragraph(str(len(iss_list)), self.styles.table_cell),
                    ]
                )

        t = Table(rows, colWidths=[120.0, 180.0, 90.0, 75.0, 75.0])  # Sum = 540 pt
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARY),
                    ("TEXTCOLOR", (0, 0), (-1, 0), COLOR_WHITE),
                    ("ALIGN", (3, 0), (4, -1), "CENTER"),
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

        standard_order = [
            "indexability",
            "content",
            "images",
            "links",
            "http",
            "security",
            "social",
            "structured_data",
            "international",
        ]
        extra_categories = [c for c in self.data.issues_by_category if c not in standard_order]
        categories = [c for c in standard_order if c in self.data.issues_by_category] + sorted(extra_categories)

        for cat in categories:
            cat_issues = self.data.issues_by_category.get(cat, [])
            if not cat_issues:
                continue

            # Group by code within category
            codes_in_cat: dict[str, list[object]] = {}
            for iss in cat_issues:
                codes_in_cat.setdefault(iss.code, []).append(iss)

            for code, iss_list in codes_in_cat.items():
                first_iss = iss_list[0]
                knowledge = get_issue_knowledge(code)
                sev = getattr(first_iss, "severity", "warning")

                section: list[object] = []

                # Heading with Code and Severity
                heading_text = f"<b>{escape(knowledge['name'])}</b>  [<code>{escape(code)}</code>]"
                section.append(Paragraph(heading_text, self.styles.h2))
                section.append(create_badge(sev))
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
                section.append(Spacer(1, 4))

                # Table of affected URLs with evidence
                evidence_rows: list[list[object]] = [
                    [
                        Paragraph("<b>Affected URL</b>", self.styles.table_header),
                        Paragraph("<b>Measured</b>", self.styles.table_header),
                        Paragraph("<b>Expected</b>", self.styles.table_header),
                        Paragraph("<b>Technical Context / Details</b>", self.styles.table_header),
                    ]
                ]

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

                    evidence_rows.append(
                        [
                            format_url_paragraph(url_str),
                            Paragraph(escape(measured), self.styles.table_cell),
                            Paragraph(escape(expected), self.styles.table_cell),
                            Paragraph(
                                escape(context or getattr(iss, "message", "-")),
                                self.styles.table_cell,
                            ),
                        ]
                    )

                if len(iss_list) > 25:
                    trunc_msg = f"<i>... and {len(iss_list) - 25} more pages (truncated)</i>"
                    evidence_rows.append(
                        [
                            Paragraph(trunc_msg, self.styles.table_cell_bold),
                            Paragraph("-", self.styles.table_cell),
                            Paragraph("-", self.styles.table_cell),
                            Paragraph("-", self.styles.table_cell),
                        ]
                    )

                ev_table = Table(
                    evidence_rows, colWidths=[150.0, 80.0, 110.0, 200.0]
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

                section.append(ev_table)
                section.append(Spacer(1, 10))
                flowables.append(KeepTogether(section))

        return flowables

    def _build_technical_appendices(self) -> list[object]:
        """Construct data-grounded appendices covering server responses, redirects, and links."""
        flowables: list[object] = []
        d = self.data

        # Appendix A: Non-200 HTTP Responses
        flowables.append(
            Paragraph("<b>Appendix A: HTTP Response Status Matrix</b>", self.styles.h2)
        )
        err_pages = [
            p
            for p in d.pages
            if not p.success or (p.status_code is not None and p.status_code >= 400)
        ]

        if not err_pages:
            flowables.append(
                Paragraph(
                    "No HTTP 4xx/5xx or network errors recorded.", self.styles.body_muted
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
            for p in err_pages[:30]:
                app_a_rows.append(
                    [
                        Paragraph(
                            f"HTTP {p.status_code}" if p.status_code else "ERR",
                            self.styles.table_cell_bold,
                        ),
                        format_url_paragraph(p.url),
                        Paragraph(f"{p.response_time_ms:.1f} ms", self.styles.table_cell),
                        Paragraph(escape(p.error or "Failed"), self.styles.table_cell),
                    ]
                )
            t_a = Table(app_a_rows, colWidths=[65.0, 225.0, 75.0, 175.0])
            t_a.setStyle(self._default_table_style())
            flowables.append(t_a)

        flowables.append(Spacer(1, 10))

        # Appendix B: Redirects & Canonical Configurations
        flowables.append(
            Paragraph("<b>Appendix B: Redirect & Canonical Audit</b>", self.styles.h2)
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
        broken_links = [
            lk
            for lk in d.links
            if lk.is_internal
            and (
                (
                    lk.target_page_id is not None
                    and lk.target_page_id in d.pages_by_id
                    and not d.pages_by_id[lk.target_page_id].success
                )
                or (lk.url in d.pages_by_url and not d.pages_by_url[lk.url].success)
            )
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

        return flowables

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
