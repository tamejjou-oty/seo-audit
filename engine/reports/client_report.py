"""Client Report Generator.

Produces a polished, plain-language executive PDF report designed for business
owners, clients, and marketing managers with zero technical SEO jargon.
Every claim, priority, and positive highlight is strictly derived from actual
stored audit data.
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
    get_client_issue_knowledge,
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


STANDARD_CATEGORY_ORDER = (
    "indexability",
    "content",
    "links",
    "http",
    "performance",
    "images",
    "security",
    "social",
    "structured_data",
    "international",
    "cms_ecommerce",
    "accessibility",
    "ai_search",
)


class ClientReportGenerator:
    """Generates the non-technical Executive Client Report flowables."""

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
        render_info = self._parse_crawl_mode_summary()
        cfg = getattr(self.data.audit_run, "config", None)
        t_country = cfg.get("target_country") if isinstance(cfg, dict) else getattr(cfg, "target_country", None)
        t_lang = cfg.get("target_language") if isinstance(cfg, dict) else getattr(cfg, "target_language", None)
        target_parts = []
        if t_country:
            target_parts.append(f"Country: {escape(str(t_country).upper())}")
        if t_lang:
            target_parts.append(f"Language: {escape(str(t_lang).lower())}")
        target_suffix = f"  |  <b>Target:</b> {', '.join(target_parts)}" if target_parts else ""
        flowables.append(
            Paragraph(
                f"<b>Crawl Mode:</b> {escape(render_info)}{target_suffix}  |  "
                f"<b>Audit Run:</b> <code>{escape(str(self.data.audit_run.id)[:8])}</code>",
                self.styles.body_muted,
            )
        )
        flowables.append(Spacer(1, 10))

        # 2. Executive Overview & Site Health
        flowables.append(Paragraph("<b>Executive Overview</b>", self.styles.h2))
        flowables.append(
            Paragraph(
                "This report summarizes what was reviewed on your website in plain language, "
                "highlights the most important problems affecting visitors or search visibility, "
                "and outlines a clear order for improvements.",
                self.styles.body,
            )
        )
        flowables.append(Spacer(1, 8))

        # KPI Metric Grid
        flowables.append(create_kpi_summary_grid(self.data))
        flowables.append(Spacer(1, 4))
        if self.data.total_pages_crawled == 0:
            score_expl = (
                "<i>* Health Score: N/A — No pages crawled. A score is calculated only when "
                "at least one page can be analyzed.</i>"
            )
        else:
            score_expl = (
                "<i>* The Health Score is an internal diagnostic benchmark based on confirmed "
                "critical and warning findings relative to pages reviewed. Informational "
                "notices do not lower the score. It is not an official Google ranking score "
                "or guarantee.</i>"
            )
            if (
                self.data.template_adjusted_score is not None
                and self.data.health_score is not None
                and abs(float(self.data.template_adjusted_score) - float(self.data.health_score)) >= 5.0
                and self.data.warning_issues_count > 0
            ):
                score_expl += (
                    f"<br/><i>* Template-Adjusted Diagnostic Score: "
                    f"<b>{self.data.template_adjusted_score}%</b> — when repeated findings from "
                    f"shared page templates ({self.data.unique_warning_rules_count} distinct warning "
                    f"pattern(s) across {self.data.warning_issues_count} warning(s)) are de-duplicated "
                    f"for executive context.</i>"
                )
        flowables.append(Paragraph(score_expl, self.styles.body_muted))
        flowables.append(Spacer(1, 8))

        # Executive Summary Callout (grounded strictly in actual audit findings)
        flowables.append(self._build_executive_summary_callout())
        flowables.append(Spacer(1, 10))

        # Severity Distribution Section
        flowables.append(self._build_severity_distribution_section())
        flowables.append(Spacer(1, 10))

        # Executive Area Scorecard (at-a-glance status across all audited areas)
        flowables.append(self._build_area_scorecard_table())
        flowables.append(Spacer(1, 8))
        if self.data.module_scores:
            flowables.append(self._build_benchmark_module_summary())
            flowables.append(Spacer(1, 12))
        else:
            flowables.append(Spacer(1, 4))

        # 3. What Is Working Well (strictly verified clean areas)
        flowables.append(self._build_whats_working_well_section())
        flowables.append(Spacer(1, 10))

        # 4. Report Scope & Limitations
        flowables.append(self._build_scope_and_limitations_section())
        flowables.append(Spacer(1, 14))

        # 5. Main Findings by Plain-Language Area
        flowables.append(Paragraph("<b>What We Found by Area</b>", self.styles.h2))
        flowables.append(
            Paragraph(
                "Each section below explains what was found, why it matters to your business "
                "or visitors, and the recommended next step. Full technical evidence is kept "
                "separately in the Developer Report.",
                self.styles.body,
            )
        )
        flowables.append(Spacer(1, 8))

        flowables.extend(self._build_categorized_findings())

        # 6. Prioritized Action Plan (strictly derived from actual findings)
        flowables.append(PageBreak())
        flowables.extend(
            create_header_banner(
                report_title="RECOMMENDED ACTION PLAN",
                domain=self.data.domain,
                audit_date=self.data.audit_date,
                project_name=self.data.project.name if self.data.project else "Default Project",
            )
        )
        flowables.append(Spacer(1, 10))
        flowables.append(Paragraph("<b>Prioritized Next Steps</b>", self.styles.h2))
        flowables.append(
            Paragraph(
                "Actions below are grouped by urgency and based strictly on the actual findings "
                "from this audit. Addressing Priority 1 items first resolves the most important "
                "barriers for visitors and search engines.",
                self.styles.body,
            )
        )
        flowables.append(Spacer(1, 10))

        flowables.extend(self._build_strategic_recommendations())
        flowables.append(Spacer(1, 12))
        flowables.append(self._build_roadmap_table())
        flowables.append(Spacer(1, 12))
        flowables.append(
            create_callout_box(
                "This automated audit reviews publicly accessible HTML pages, links, metadata, "
                "images, structured data, and site files (robots.txt, sitemaps, and optional llms.txt). "
                "It does not measure real-user Core Web Vitals (field data), Google Search Console "
                "indexation reports, external backlink authority, paid ads, or business content "
                "quality. Re-run this audit after your developer completes Priority 1 and Priority 2 "
                "items to verify measurable progress.",
                title="Checks Outside This Automated Audit",
                color=COLOR_PRIMARY_LIGHT,
                bg_color=COLOR_BG_CARD,
            )
        )

        return flowables

    def _build_area_scorecard_table(self) -> object:
        """Build an at-a-glance scorecard summarizing status across every audited SEO area."""
        rows = [
            [
                Paragraph("<b>Website Area</b>", self.styles.table_header),
                Paragraph("<b>Status</b>", self.styles.table_header),
                Paragraph("<b>Critical</b>", self.styles.table_header),
                Paragraph("<b>Warnings</b>", self.styles.table_header),
                Paragraph("<b>Notes</b>", self.styles.table_header),
            ]
        ]
        for cat in STANDARD_CATEGORY_ORDER:
            cat_info = CATEGORY_CLIENT_INFO.get(
                cat, {"title": cat.replace("_", " ").title(), "description": ""}
            )
            items = self.data.issues_by_category.get(cat, [])
            crit = sum(1 for i in items if getattr(i, "severity", "") == "critical")
            warn = sum(1 for i in items if getattr(i, "severity", "") == "warning")
            info = sum(1 for i in items if getattr(i, "severity", "") == "info")

            if crit > 0:
                status_badge = create_badge("critical")
            elif warn > 0:
                status_badge = create_badge("warning")
            elif info > 0:
                status_badge = create_badge("info")
            else:
                status_badge = create_badge("passed")

            rows.append(
                [
                    Paragraph(f"<b>{escape(cat_info['title'])}</b>", self.styles.table_cell),
                    status_badge,
                    Paragraph(str(crit), self.styles.table_cell),
                    Paragraph(str(warn), self.styles.table_cell),
                    Paragraph(str(info), self.styles.table_cell),
                ]
            )

        tbl = Table(rows, colWidths=[260.0, 90.0, 63.0, 64.0, 63.0], repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARY),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [COLOR_WHITE, COLOR_BG_CARD]),
                    ("BOX", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
                    ("INNERGRID", (0, 0), (-1, -1), 0.25, COLOR_BORDER),
                    ("ALIGN", (1, 0), (-1, -1), "CENTER"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        return KeepTogether(
            [
                Paragraph("<b>Area-by-Area Summary Scorecard</b>", self.styles.h3),
                Spacer(1, 3),
                tbl,
            ]
        )

    def _parse_crawl_mode_summary(self) -> str:
        """Return a plain-language crawl mode label matching actual run telemetry."""
        render_art = next(
            (a for a in self.data.site_artifacts if a.artifact_type == "rendering_info"),
            None,
        )
        raw = render_art.parsed if render_art and isinstance(render_art.parsed, dict) else {}
        cfg = getattr(self.data.audit_run, "config", None) or {}
        enabled = bool(raw.get("enabled") or (isinstance(cfg, dict) and cfg.get("render_js")))
        if not enabled:
            return "Standard Static HTTP (JavaScript rendering disabled)"
        rendered = raw.get("rendered_pages", 0)
        fallback = raw.get("fallback_pages", 0)
        backend = raw.get("backend") or "local headless browser"
        return (
            f"JavaScript-Rendered ({backend}; "
            f"{rendered} rendered, {fallback} static fallback)"
        )

    def _build_benchmark_module_summary(self) -> object:
        """Render Check-Based Grade, Passed Checks, and Module Health Scores."""
        d = self.data
        header_p = Paragraph(
            f"<b>Overall Health Score &amp; Checks Summary</b> — "
            f"Overall Health Score: <b>{d.benchmark_score}% (Grade {escape(d.benchmark_grade)})</b>  |  "
            f"Checks Passed: <b>{d.passed_checks_count} / {d.total_checks_count}</b>  |  "
            f"Unique Rules: <b>{d.unique_critical_rules_count}</b> critical, "
            f"<b>{d.unique_warning_rules_count}</b> warning",
            self.styles.body,
        )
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
        from engine.reports.data_loader import score_to_grade

        items = sorted(d.module_scores.items())
        for i in range(0, len(items), 2):
            left_name, left_score = items[i]
            left_grade = score_to_grade(left_score)
            if i + 1 < len(items):
                right_name, right_score = items[i + 1]
                right_grade = score_to_grade(right_score)
            else:
                right_name, right_score, right_grade = "", None, ""
            rows.append(
                [
                    Paragraph(escape(left_name), self.styles.table_cell),
                    Paragraph(f"<b>{left_score:.0f}%</b>", self.styles.table_cell),
                    Paragraph(f"<b>{left_grade}</b>", self.styles.table_cell),
                    Paragraph(escape(right_name), self.styles.table_cell),
                    Paragraph(f"<b>{right_score:.0f}%</b>" if right_score is not None else "", self.styles.table_cell),
                    Paragraph(f"<b>{right_grade}</b>" if right_grade else "", self.styles.table_cell),
                ]
            )
        tbl = Table(rows, colWidths=[185.0, 45.0, 40.0, 185.0, 45.0, 40.0], repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARY_LIGHT),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [COLOR_WHITE, COLOR_BG_CARD]),
                    ("BOX", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
                    ("INNERGRID", (0, 0), (-1, -1), 0.25, COLOR_BORDER),
                    ("ALIGN", (1, 0), (2, -1), "CENTER"),
                    ("ALIGN", (4, 0), (5, -1), "CENTER"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        return KeepTogether([header_p, Spacer(1, 3), tbl])

    def _build_roadmap_table(self) -> object:
        """Build a concise effort-vs-impact roadmap grounded in actual findings."""
        rows = [
            [
                Paragraph("<b>Priority</b>", self.styles.table_header),
                Paragraph("<b>Focus Item</b>", self.styles.table_header),
                Paragraph("<b>Count</b>", self.styles.table_header),
                Paragraph("<b>Est. Effort</b>", self.styles.table_header),
                Paragraph("<b>Expected Impact</b>", self.styles.table_header),
            ]
        ]
        entries: list[tuple[str, str, int, str, str]] = []
        for sev, prio_label, effort, impact in (
            ("critical", "P1 — Immediate", "Low–Medium", "High (unblocks indexing & visitors)"),
            ("warning", "P2 — Short Term", "Low–Medium", "Medium (improves clarity & SEO)"),
            ("info", "P3 — Optional", "Optional", "Low / Future-proofing"),
        ):
            items = self.data.issues_by_severity.get(sev, [])
            counts: dict[str, int] = {}
            for iss in items:
                counts[iss.code] = counts.get(iss.code, 0) + 1
            for code in sorted(counts.keys(), key=lambda c: (-counts[c], c))[:4]:
                info = get_client_issue_knowledge(code)
                entries.append((prio_label, info["name"], counts[code], effort, impact))

        if not entries:
            return Paragraph(
                "<i>No action items are required based on the reviewed pages.</i>",
                self.styles.body_muted,
            )

        for prio, name, cnt, eff, imp in entries:
            rows.append(
                [
                    Paragraph(f"<b>{escape(prio)}</b>", self.styles.table_cell),
                    Paragraph(escape(name), self.styles.table_cell),
                    Paragraph(str(cnt), self.styles.table_cell),
                    Paragraph(escape(eff), self.styles.table_cell),
                    Paragraph(escape(imp), self.styles.table_cell),
                ]
            )

        tbl = Table(rows, colWidths=[85.0, 185.0, 48.0, 72.0, 150.0], repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARY),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [COLOR_WHITE, COLOR_BG_CARD]),
                    ("BOX", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
                    ("INNERGRID", (0, 0), (-1, -1), 0.25, COLOR_BORDER),
                    ("ALIGN", (2, 0), (3, -1), "CENTER"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        return KeepTogether(
            [
                Paragraph("<b>Implementation Roadmap (Top Findings)</b>", self.styles.h3),
                Spacer(1, 3),
                tbl,
            ]
        )

    def _top_issue_names(self, severity: str, limit: int = 3) -> list[str]:
        """Return plain-language names of the most widespread findings for a severity."""
        items = self.data.issues_by_severity.get(severity, [])
        if not items:
            return []
        counts: dict[str, int] = {}
        for iss in items:
            counts[iss.code] = counts.get(iss.code, 0) + 1
        top_codes = sorted(counts.keys(), key=lambda c: (-counts[c], c))[:limit]
        return [
            f"{get_client_issue_knowledge(c)['name']} ({counts[c]})"
            for c in top_codes
        ]

    def _build_executive_summary_callout(self) -> object:
        """Construct a plain-language executive summary grounded in actual findings."""
        d = self.data
        if d.total_pages_crawled == 0:
            summary_text = (
                f"The audit of {d.domain} did not reach any pages, so no website findings "
                "could be evaluated. Check that the website address is correct and accessible "
                "before running the audit again."
            )
            title = "Executive Summary: No Pages Reviewed"
            color = COLOR_PRIMARY_LIGHT
            bg = COLOR_BG_CARD
        elif d.critical_issues_count == 0 and d.warning_issues_count == 0:
            summary_text = (
                f"We reviewed {d.total_pages_crawled} page(s) on {d.domain} and found no "
                "critical problems and no warnings."
            )
            if d.info_issues_count > 0:
                summary_text += (
                    f" {d.info_issues_count} optional observation(s) were noted for review; "
                    "these do not indicate broken pages."
                )
            title = "Executive Summary: No Critical Problems or Warnings Found"
            color = COLOR_SUCCESS
            bg = COLOR_SUCCESS_BG
        elif d.critical_issues_count == 0:
            top_warns = self._top_issue_names("warning")
            warn_detail = (
                f" The main improvements to review are: {', '.join(top_warns)}."
                if top_warns
                else ""
            )
            summary_text = (
                f"We reviewed {d.total_pages_crawled} page(s) on {d.domain} and found no "
                f"critical problems. {d.warning_issues_count} warning(s) affecting search "
                f"presentation or visitor experience were identified across "
                f"{d.pages_with_issues_count} page(s).{warn_detail} Start with the Priority 2 "
                "items in the Action Plan."
            )
            title = "Executive Summary: No Critical Blockers — Improvements Identified"
            color = COLOR_PRIMARY_LIGHT
            bg = COLOR_BG_CARD
        else:
            top_crits = self._top_issue_names("critical")
            top_warns = self._top_issue_names("warning", limit=2)
            parts = [
                f"We reviewed {d.total_pages_crawled} page(s) on {d.domain} and found "
                f"{d.critical_issues_count} critical finding(s) and "
                f"{d.warning_issues_count} warning(s) across "
                f"{d.pages_with_issues_count} unique page(s)."
            ]
            if top_crits:
                parts.append(f"Most urgent items: {', '.join(top_crits)}.")
            if top_warns:
                parts.append(f"Key presentation opportunities: {', '.join(top_warns)}.")
            parts.append(
                "Immediate next step: review Priority 1 in the Action Plan and resolve the "
                "confirmed critical problems first."
            )
            summary_text = " ".join(parts)
            title = "Executive Summary: Priority Problems Require Attention"
            color = COLOR_CRITICAL
            bg = COLOR_BG_CARD

        return create_callout_box(summary_text, title=title, color=color, bg_color=bg)

    def _build_severity_distribution_section(self) -> object:
        """Build the visual severity bar drawing and plain-language legend."""
        elements: list[object] = []
        elements.append(Paragraph("<b>Findings Summary (Note: One page can have multiple findings)</b>", self.styles.h3))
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
                f"<font color='#dc2626'><b>Critical (urgent):</b></font> "
                f"{self.data.critical_issues_count} findings  |  "
                f"<font color='#d97706'><b>Warnings (worth improving):</b></font> "
                f"{self.data.warning_issues_count} findings  |  "
                f"<font color='#2563eb'><b>Informational (optional / observations):</b></font> "
                f"{self.data.info_issues_count} notices"
            )
        elements.append(Spacer(1, 4))
        elements.append(Paragraph(legend_text, self.styles.body_muted))

        return KeepTogether(elements)

    def _build_whats_working_well_section(self) -> object:
        """Highlight strictly verified clean checks based on actual audit results."""
        d = self.data
        positives: list[str] = []

        if d.total_pages_crawled == 0:
            return create_callout_box(
                "No pages were successfully reviewed, so positive results could not be verified.",
                title="What Is Working Well",
                color=COLOR_PRIMARY_LIGHT,
                bg_color=COLOR_BG_CARD,
            )

        if d.successful_pages_count > 0:
            positives.append(
                f"• {d.successful_pages_count} of {d.total_pages_crawled} discovered page(s) "
                "loaded successfully without forwarding or errors."
            )
        if d.error_pages_count == 0:
            positives.append("• No server or loading errors were detected on reached pages.")
        if not d.issues_by_code.get("broken_internal_link"):
            positives.append("• No broken internal links were found between reviewed pages.")
        if not d.issues_by_code.get("title_missing") and not d.issues_by_code.get("title_empty"):
            positives.append("• All reviewed pages included a non-empty search title.")

        # List any audited categories with zero findings
        clean_areas = [
            CATEGORY_CLIENT_INFO.get(cat, {"title": cat.title()})["title"]
            for cat in ("indexability", "content", "links", "http", "images", "international")
            if cat in d.issues_by_category and len(d.issues_by_category[cat]) == 0
        ]
        if clean_areas:
            positives.append(f"• Clean areas with zero findings: {', '.join(clean_areas)}.")

        if not positives:
            positives.append(
                "• The website responded to the automated review and produced actionable results."
            )

        return create_callout_box(
            "\n".join(positives),
            title="What Is Working Well (Verified Results)",
            color=COLOR_SUCCESS,
            bg_color=COLOR_SUCCESS_BG,
        )

    def _build_scope_and_limitations_section(self) -> object:
        """Clearly report crawl scope, blocked pages, and diagnostic limitations."""
        d = self.data
        stats = d.audit_run.stats
        discovered = getattr(stats, "urls_discovered", d.total_pages_crawled)
        lines = [
            f"• Pages discovered: {discovered}  |  Pages reviewed: {d.total_pages_crawled}",
            f"• Successfully analyzed: {d.successful_pages_count}  |  "
            f"Redirected (forwarded): {d.redirect_pages_count}  |  "
            f"Loading / server errors: {d.error_pages_count}  |  "
            f"Blocked by site permissions (robots.txt): {d.blocked_pages_count}",
        ]
        if d.blocked_pages_count > 0:
            lines.append(
                "• Pages blocked by site permissions were intentionally skipped and were not "
                "fully analyzed."
            )
        if d.error_pages_count > 0:
            lines.append(
                "• Pages that failed to load could not be checked for content quality."
            )
        lines.append(
            "• This report is a diagnostic review of observable website conditions at the "
            "time of the audit. It does not guarantee search engine rankings, traffic, or sales."
        )
        return create_callout_box(
            "\n".join(lines),
            title="Report Scope & Limitations",
            color=COLOR_PRIMARY_LIGHT,
            bg_color=COLOR_BG_CARD,
        )

    def _sample_urls_for_issues(self, iss_list: list[object], limit: int = 3) -> list[str]:
        """Collect a few representative affected URLs without overwhelming the reader."""
        samples: list[str] = []
        seen: set[str] = set()
        for iss in iss_list:
            url = getattr(iss, "details", {}).get("url") or ""
            if not url and getattr(iss, "page_id", None) is not None:
                page = self.data.pages_by_id.get(iss.page_id)
                if page:
                    url = page.url
            if url and url not in seen:
                seen.add(url)
                samples.append(url)
            if len(samples) >= limit:
                break
        return samples

    def _build_categorized_findings(self) -> list[object]:
        """Build plain-language finding cards/tables grouped by focus area."""
        flowables: list[object] = []
        extra_categories = [
            c for c in self.data.issues_by_category if c not in STANDARD_CATEGORY_ORDER
        ]
        categories = [
            c for c in STANDARD_CATEGORY_ORDER if c in self.data.issues_by_category
        ] + sorted(extra_categories)

        if not categories:
            flowables.append(
                create_callout_box(
                    "No issues were detected during this review.",
                    title="All Checked Areas Clear",
                    color=COLOR_SUCCESS,
                    bg_color=COLOR_SUCCESS_BG,
                )
            )
            return flowables

        for cat in categories:
            cat_info = CATEGORY_CLIENT_INFO.get(
                cat,
                {
                    "title": cat.replace("_", " ").title(),
                    "description": "Observations discovered in this area of the website.",
                },
            )
            issues_in_cat = self.data.issues_by_category.get(cat, [])
            if not issues_in_cat:
                continue

            grouped: dict[str, list[object]] = {}
            for iss in issues_in_cat:
                grouped.setdefault(iss.code, []).append(iss)

            def _sort_key(code: str) -> tuple[int, int, str]:
                first_iss = grouped[code][0]
                sev = getattr(first_iss, "severity", "").lower()
                rank = 0 if sev == "critical" else (1 if sev == "warning" else 2)
                return (rank, -len(grouped[code]), code)

            sorted_codes = sorted(grouped.keys(), key=_sort_key)

            section_elements: list[object] = [
                Paragraph(f"<b>{escape(cat_info['title'])}</b>", self.styles.h2),
                Paragraph(escape(cat_info["description"]), self.styles.body_muted),
                Spacer(1, 5),
            ]

            for code in sorted_codes:
                iss_list = grouped[code]
                first_iss = iss_list[0]
                info = get_client_issue_knowledge(code, getattr(first_iss, "message", ""))
                unique_pages = {
                    getattr(i, "page_id", None)
                    for i in iss_list
                    if getattr(i, "page_id", None) is not None
                }
                affected_label = (
                    f"{len(unique_pages)} page(s)"
                    if unique_pages
                    else f"{len(iss_list)} finding(s)"
                )
                sev_val = getattr(first_iss, "severity", "info")
                badge = create_badge(sev_val)
                samples = self._sample_urls_for_issues(iss_list, limit=3)

                is_info_or_optional = (sev_val or "").strip().lower() == "info" or info.get("kind") == "optional"
                verify_text = (
                    "No fix required if intentional. If you choose to make a change, "
                    "re-run the audit to confirm."
                    if is_info_or_optional
                    else "After updating the affected page(s), re-run the audit "
                    "and confirm this finding count drops to 0."
                )
                details_html = (
                    f"<b>What we found:</b> {escape(info['what'])}<br/>"
                    f"<b>Why it matters:</b> {escape(info['why'])}<br/>"
                    f"<b>Recommended next step:</b> {escape(info['action'])}<br/>"
                    f"<b>How to verify:</b> {verify_text}"
                )
                if samples:
                    escaped_samples = ", ".join(escape(u) for u in samples)
                    extra = (
                        f" (+{len(unique_pages) - len(samples)} more in Developer Report)"
                        if len(unique_pages) > len(samples)
                        else ""
                    )
                    details_html += f"<br/><b>Example page(s):</b> {escaped_samples}{extra}"

                card_rows = [
                    [
                        Paragraph(f"<b>{escape(info['name'])}</b>", self.styles.table_cell_bold),
                        badge,
                        Paragraph(f"<b>{affected_label}</b>", self.styles.table_cell),
                    ],
                    [
                        Paragraph(details_html, self.styles.table_cell),
                        "",
                        "",
                    ],
                ]
                card = Table(card_rows, colWidths=[370.0, 80.0, 90.0])  # Sum = 540 pt
                card.setStyle(
                    TableStyle(
                        [
                            ("SPAN", (0, 1), (-1, 1)),
                            ("BACKGROUND", (0, 0), (-1, 0), COLOR_BG_CARD),
                            ("BACKGROUND", (0, 1), (-1, 1), COLOR_WHITE),
                            ("BOX", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
                            ("LINEBELOW", (0, 0), (-1, 0), 0.5, COLOR_BORDER),
                            ("ALIGN", (1, 0), (2, 0), "CENTER"),
                            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                            ("TOPPADDING", (0, 0), (-1, -1), 5),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                            ("LEFTPADDING", (0, 0), (-1, -1), 8),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                        ]
                    )
                )
                section_elements.append(KeepTogether([card, Spacer(1, 6)]))

            section_elements.append(Spacer(1, 6))
            flowables.extend(section_elements)

        return flowables

    def _priority_actions_for_severity(self, severity: str, max_items: int = 8) -> list[str]:
        """Build deduplicated, sorted plain-language actions from actual findings."""
        items = self.data.issues_by_severity.get(severity, [])
        if not items:
            return []
        counts: dict[str, int] = {}
        for iss in items:
            counts[iss.code] = counts.get(iss.code, 0) + 1
        sorted_codes = sorted(counts.keys(), key=lambda c: (-counts[c], c))[:max_items]
        lines: list[str] = []
        for code in sorted_codes:
            info = get_client_issue_knowledge(code)
            lines.append(
                f"• {info['name']} ({counts[code]} finding(s)): {info['action']}"
            )
        return lines

    def _build_strategic_recommendations(self) -> list[object]:
        """Construct a strictly data-grounded 3-tier client action plan."""
        flowables: list[object] = []

        # Priority 1: Critical
        p1_lines = self._priority_actions_for_severity("critical")
        p1_body = (
            "\n".join(p1_lines)
            if p1_lines
            else "No actions are currently required in this priority group."
        )
        flowables.append(
            create_callout_box(
                p1_body,
                title="Priority 1 — Fix Important Problems First",
                color=COLOR_CRITICAL if p1_lines else COLOR_SUCCESS,
                bg_color=COLOR_BG_CARD if p1_lines else COLOR_SUCCESS_BG,
            )
        )
        flowables.append(Spacer(1, 10))

        # Priority 2: Warning
        p2_lines = self._priority_actions_for_severity("warning")
        p2_body = (
            "\n".join(p2_lines)
            if p2_lines
            else "No actions are currently required in this priority group."
        )
        flowables.append(
            create_callout_box(
                p2_body,
                title="Priority 2 — Improve Search Presentation and Visitor Experience",
                color=COLOR_WARNING if p2_lines else COLOR_SUCCESS,
                bg_color=COLOR_BG_CARD if p2_lines else COLOR_SUCCESS_BG,
            )
        )
        flowables.append(Spacer(1, 10))

        # Priority 3: Informational (optional improvements only from actual audit)
        p3_lines = self._priority_actions_for_severity("info")
        p3_body = (
            "\n".join(p3_lines)
            if p3_lines
            else "No optional improvements were flagged in this audit."
        )
        flowables.append(
            create_callout_box(
                p3_body,
                title="Priority 3 — Optional Improvements and Ongoing Maintenance",
                color=COLOR_INFO,
                bg_color=COLOR_BG_CARD,
            )
        )

        return flowables
