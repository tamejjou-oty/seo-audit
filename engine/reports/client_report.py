"""Client Report Generator.

Produces a polished, executive-ready PDF report designed for business owners,
clients, and marketing managers with clear non-technical explanations, visual
KPIs, categorized findings, and prioritized strategic recommendations.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from xml.sax.saxutils import escape

from reportlab.platypus import KeepTogether, PageBreak, Paragraph, Spacer, Table, TableStyle

from engine.reports.components import (
    create_badge,
    create_callout_box,
    create_header_banner,
    create_kpi_summary_grid,
    create_severity_bar_drawing,
)
from engine.reports.knowledge_base import (
    CATEGORY_CLIENT_INFO,
    get_issue_knowledge,
)
from engine.reports.styles import (
    COLOR_BG_CARD,
    COLOR_BORDER,
    COLOR_CRITICAL,
    COLOR_INFO,
    COLOR_PRIMARY,
    COLOR_PRIMARY_LIGHT,
    COLOR_SUCCESS,
    COLOR_SUCCESS_BG,
    COLOR_WARNING,
    COLOR_WHITE,
    ReportStyles,
)

if TYPE_CHECKING:
    from engine.reports.data_loader import AuditReportData


class ClientReportGenerator:
    """Generates the Executive Client Report flowables."""

    def __init__(self, data: AuditReportData) -> None:
        self.data = data
        self.styles = ReportStyles.get_instance()

    def build_flowables(self) -> list[object]:
        """Assemble all flowables for the Client Report."""
        flowables: list[object] = []

        # 1. Header Banner
        flowables.extend(
            create_header_banner(
                report_title="WEBSITE SEO AUDIT REPORT",
                domain=self.data.domain,
                audit_date=self.data.audit_date,
                project_name=self.data.project.name if self.data.project else "Default Project",
            )
        )
        flowables.append(Spacer(1, 14))

        # 2. Executive Overview Section
        flowables.append(Paragraph("<b>Executive Overview & Site Health</b>", self.styles.h2))
        flowables.append(
            Paragraph(
                "This report provides a high-level strategic evaluation of your website's search "
                "engine optimization health, identifying key barriers to search visibility and "
                "actionable opportunities for growth.",
                self.styles.body,
            )
        )
        flowables.append(Spacer(1, 10))

        # KPI Metric Grid
        flowables.append(create_kpi_summary_grid(self.data))
        flowables.append(Spacer(1, 4))
        if self.data.total_pages_crawled == 0:
            score_expl = (
                "<i>* Health Score: N/A — No pages crawled. Health Score is only calculated "
                "when at least one page has been evaluated.</i>"
            )
        else:
            score_expl = (
                "<i>* The Health Score is an internal diagnostic benchmark reflecting technical "
                "compliance across crawled pages based on issue density and severity; it is not "
                "an official Google ranking score or search engine algorithm metric.</i>"
            )
        flowables.append(Paragraph(score_expl, self.styles.body_muted))
        flowables.append(Spacer(1, 10))

        # Executive Summary Callout
        flowables.append(self._build_executive_summary_callout())
        flowables.append(Spacer(1, 12))

        # Severity Distribution Section
        flowables.append(self._build_severity_distribution_section())
        flowables.append(Spacer(1, 16))

        # 3. Main Findings by Category
        flowables.append(Paragraph("<b>Detailed Findings by SEO Focus Area</b>", self.styles.h2))
        flowables.append(
            Paragraph(
                "Each focus area represents a fundamental pillar of modern technical SEO. "
                "Issues are summarized below with their direct business impact.",
                self.styles.body,
            )
        )
        flowables.append(Spacer(1, 10))

        flowables.extend(self._build_categorized_findings())
        flowables.append(Spacer(1, 14))

        # 4. Strategic Recommendations Section (Page break if needed)
        flowables.append(PageBreak())
        flowables.extend(
            create_header_banner(
                report_title="STRATEGIC ROADMAP & RECOMMENDATIONS",
                domain=self.data.domain,
                audit_date=self.data.audit_date,
                project_name=self.data.project.name if self.data.project else "Default Project",
            )
        )
        flowables.append(Spacer(1, 14))
        flowables.append(Paragraph("<b>Prioritized Strategic Action Plan</b>", self.styles.h2))
        flowables.append(
            Paragraph(
                "To maximize your return on investment, we recommend addressing audit findings "
                "in order of priority, starting with immediate visibility blockers.",
                self.styles.body,
            )
        )
        flowables.append(Spacer(1, 10))

        flowables.extend(self._build_strategic_recommendations())

        return flowables

    def _build_executive_summary_callout(self) -> object:
        """Construct the high-level business executive summary paragraph."""
        d = self.data
        if d.total_pages_crawled == 0:
            summary_text = (
                f"The audit of {d.domain} did not crawl any pages. Health Score is "
                "unavailable (N/A — No pages crawled). Please verify the seed URL configuration "
                "and ensure the website server is accessible for crawling."
            )
            title = "Executive Summary: No Pages Crawled (N/A)"
            color = COLOR_PRIMARY_LIGHT
            bg = COLOR_BG_CARD
        elif d.total_issues_count == 0:
            summary_text = (
                f"The audit of {d.domain} completed with outstanding results. All "
                f"{d.total_pages_crawled} crawled pages adhere to search engine best practices "
                "with zero critical or warning issues detected. Your website demonstrates solid "
                "technical foundations."
            )
            title = "Executive Summary: Outstanding Website Health"
            color = COLOR_SUCCESS
            bg = COLOR_SUCCESS_BG
        elif d.critical_issues_count == 0:
            summary_text = (
                f"The audit of {d.domain} analyzed {d.total_pages_crawled} pages and identified "
                f"{d.total_issues_count} optimization opportunities across "
                f"{d.pages_with_issues_count} pages. Zero critical blockers were found. "
                "Implementing the recommended quality enhancements will significantly strengthen "
                "your organic search performance."
            )
            title = "Executive Summary: Solid Foundation with Optimization Opportunities"
            color = COLOR_PRIMARY_LIGHT
            bg = COLOR_BG_CARD
        else:
            summary_text = (
                f"The audit of {d.domain} evaluated {d.total_pages_crawled} pages and detected "
                f"{d.critical_issues_count} critical issues and {d.warning_issues_count} warnings "
                f"affecting {d.pages_with_issues_count} pages. Immediate attention is suggested "
                "to resolve high-priority indexability barriers affecting search visibility."
            )
            title = "Executive Summary: Critical Visibility Barriers Identified"
            color = COLOR_PRIMARY
            bg = COLOR_BG_CARD

        return create_callout_box(summary_text, title=title, color=color, bg_color=bg)

    def _build_severity_distribution_section(self) -> object:
        """Build the visual severity bar drawing and explanatory legend."""
        elements: list[object] = []
        elements.append(Paragraph("<b>Issue Severity Breakdown</b>", self.styles.h3))
        elements.append(
            create_severity_bar_drawing(
                critical=self.data.critical_issues_count,
                warning=self.data.warning_issues_count,
                info=self.data.info_issues_count,
                total_pages=self.data.total_pages_crawled,
            )
        )

        if self.data.total_pages_crawled == 0:
            legend_text = "<font color='#64748b'><b>Status:</b> N/A — No pages crawled</font>"
        else:
            legend_text = (
                f"<font color='#dc2626'><b>Critical:</b></font> "
                f"{self.data.critical_issues_count} issues  |  "
                f"<font color='#d97706'><b>Warnings:</b></font> "
                f"{self.data.warning_issues_count} issues  |  "
                f"<font color='#2563eb'><b>Informational:</b></font> "
                f"{self.data.info_issues_count} notices"
            )
        elements.append(Spacer(1, 4))
        elements.append(Paragraph(legend_text, self.styles.body_muted))

        return KeepTogether(elements)

    def _build_categorized_findings(self) -> list[object]:
        """Build finding tables for each standard SEO category."""
        flowables: list[object] = []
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
            cat_info = CATEGORY_CLIENT_INFO.get(cat, {"title": cat.title(), "description": ""})
            issues_in_cat = self.data.issues_by_category.get(cat, [])

            section_elements: list[object] = []
            section_elements.append(Paragraph(f"<b>{cat_info['title']}</b>", self.styles.h2))
            section_elements.append(Paragraph(cat_info["description"], self.styles.body_muted))
            section_elements.append(Spacer(1, 4))

            if not issues_in_cat:
                section_elements.append(
                    create_callout_box(
                        "No issues detected in this category. All evaluated pages satisfy "
                        "quality criteria.",
                        title="Optimal Performance",
                        color=COLOR_SUCCESS,
                        bg_color=COLOR_SUCCESS_BG,
                    )
                )
                section_elements.append(Spacer(1, 8))
                flowables.append(KeepTogether(section_elements))
                continue

            # Group issues in this category by code to summarize affected pages
            grouped: dict[str, list[object]] = {}
            for iss in issues_in_cat:
                grouped.setdefault(iss.code, []).append(iss)

            # Sort by severity priority: critical first, then warning, then info
            def _sev_rank(code: str) -> int:
                first_iss = grouped[code][0]
                sev = getattr(first_iss, "severity", "").lower()
                return 0 if sev == "critical" else (1 if sev == "warning" else 2)

            sorted_codes = sorted(grouped.keys(), key=_sev_rank)

            table_rows: list[list[object]] = [
                [
                    Paragraph("<b>Issue Name</b>", self.styles.table_header),
                    Paragraph("<b>Severity</b>", self.styles.table_header),
                    Paragraph("<b>Pages Affected</b>", self.styles.table_header),
                    Paragraph("<b>Business Relevance</b>", self.styles.table_header),
                ]
            ]

            for code in sorted_codes:
                iss_list = grouped[code]
                first_iss = iss_list[0]
                knowledge = get_issue_knowledge(code)

                unique_pages = {
                    getattr(i, "page_id", None)
                    for i in iss_list
                    if getattr(i, "page_id", None) is not None
                }
                page_count_str = str(len(unique_pages)) if unique_pages else "Site-wide"

                sev_val = getattr(first_iss, "severity", "warning")
                badge = create_badge(sev_val)

                name_p = Paragraph(
                    f"<b>{escape(knowledge['name'])}</b>", self.styles.table_cell_bold
                )
                count_p = Paragraph(f"<b>{page_count_str}</b>", self.styles.table_cell)
                impact_p = Paragraph(escape(knowledge["impact"]), self.styles.table_cell)

                table_rows.append([name_p, badge, count_p, impact_p])

            # Widths: 130 + 65 + 65 + 280 = 540 pt
            t = Table(table_rows, colWidths=[130.0, 65.0, 65.0, 280.0])
            t.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARY),
                        ("TEXTCOLOR", (0, 0), (-1, 0), COLOR_WHITE),
                        ("ALIGN", (1, 0), (2, -1), "CENTER"),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("GRID", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
                        ("TOPPADDING", (0, 0), (-1, -1), 4),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [COLOR_WHITE, COLOR_BG_CARD]),
                    ]
                )
            )

            section_elements.append(t)
            section_elements.append(Spacer(1, 10))
            flowables.append(KeepTogether(section_elements))

        return flowables

    def _build_strategic_recommendations(self) -> list[object]:
        """Construct business-oriented prioritized strategic recommendations."""
        flowables: list[object] = []
        d = self.data

        # Priority 1: Critical Fixes
        crit_issues = d.issues_by_severity.get("critical", [])
        if crit_issues:
            crit_codes = {iss.code for iss in crit_issues}
            recs_text: list[str] = []
            if "title_missing" in crit_codes or "title_empty" in crit_codes:
                recs_text.append(
                    "• Ensure all web pages have unique, descriptive headlines so search engines "
                    "can accurately display and index your business services."
                )
            if "broken_internal_link" in crit_codes or "http_error_status" in crit_codes:
                recs_text.append(
                    "• Repair broken hyperlinks and error pages to prevent prospective customers "
                    "from hitting dead ends and leaving your website."
                )
            if "canonical_multiple" in crit_codes or "canonical_invalid" in crit_codes:
                recs_text.append(
                    "• Clarify preferred page addresses so search engines direct traffic to your "
                    "intended primary pages rather than duplicate copies."
                )

            body_p = (
                "\n".join(recs_text)
                if recs_text
                else "• Address high-priority indexing and availability issues."
            )
            flowables.append(
                create_callout_box(
                    body_p,
                    title="Priority 1: Immediate Critical Improvements (High Impact)",
                    color=COLOR_CRITICAL,
                )
            )
            flowables.append(Spacer(1, 8))

        # Priority 2: Quality & Engagement Enhancements
        warn_issues = d.issues_by_severity.get("warning", [])
        if warn_issues:
            warn_codes = {iss.code for iss in warn_issues}
            recs_text = []
            if (
                "meta_description_missing" in warn_codes
                or "meta_description_duplicate" in warn_codes
            ):
                recs_text.append(
                    "• Craft persuasive, customized summaries for each page to encourage more "
                    "search users to click through to your website."
                )
            if "h1_missing" in warn_codes or "h1_multiple" in warn_codes:
                recs_text.append(
                    "• Establish a clear heading hierarchy with one prominent main title per "
                    "page to improve readability for visitors and search crawlers."
                )
            if "image_missing_alt" in warn_codes:
                recs_text.append(
                    "• Add concise image descriptions across your catalog to enhance "
                    "accessibility and unlock additional visibility in visual image searches."
                )

            body_p = (
                "\n".join(recs_text)
                if recs_text
                else "• Refine page presentation and heading structures."
            )
            flowables.append(
                create_callout_box(
                    body_p,
                    title="Priority 2: Organic Search Engagement & Click-Through Optimization",
                    color=COLOR_WARNING,
                )
            )
            flowables.append(Spacer(1, 8))

        # Priority 3: Ongoing Best Practices
        flowables.append(
            create_callout_box(
                "• Establish recurring monthly technical audits to identify new broken links.\n"
                "• Keep page content updated and align titles with evolving customer search.\n"
                "• Maintain streamlined site navigation as new products and articles are added.",
                title="Priority 3: Sustained Maintenance & Performance Growth",
                color=COLOR_INFO,
            )
        )

        return flowables
