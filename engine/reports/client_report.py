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

from engine.reports.bidi import shape_bidi_text
from engine.reports.i18n import normalize_report_language, tr
from engine.reports.i18n_kb import get_localized_area_desc, get_localized_client_issue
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

    def __init__(self, data: AuditReportData, language: str = "en") -> None:
        self.data = data
        self.language = normalize_report_language(language)
        self.is_rtl = self.language == "ar"
        self.styles = ReportStyles.get_instance()
        if self.is_rtl:
            from reportlab.lib.enums import TA_RIGHT
            from reportlab.lib.styles import ParagraphStyle

            self._h1 = ParagraphStyle("ClientH1RTL", parent=self.styles.h1, alignment=TA_RIGHT)
            self._h2 = ParagraphStyle("ClientH2RTL", parent=self.styles.h2, alignment=TA_RIGHT)
            self._body = ParagraphStyle("ClientBodyRTL", parent=self.styles.body, alignment=TA_RIGHT)
            self._body_muted = ParagraphStyle("ClientMutedRTL", parent=self.styles.body_muted, alignment=TA_RIGHT)
            self._card_body = ParagraphStyle("ClientCardRTL", parent=self.styles.table_cell, alignment=TA_RIGHT)
            self._card_title = ParagraphStyle("ClientCardTitleRTL", parent=self.styles.table_cell_bold, alignment=TA_RIGHT)
        else:
            self._h1 = self.styles.h1
            self._h2 = self.styles.h2
            self._body = self.styles.body
            self._body_muted = self.styles.body_muted
            self._card_body = self.styles.table_cell
            self._card_title = self.styles.table_cell_bold

    def build_flowables(self) -> list[object]:
        """Assemble all flowables for the Client Report."""
        flowables: list[object] = []

        # 1. Header Banner
        flowables.extend(
            create_header_banner(
                report_title=tr("client_doc_title", self.language, shape=False),
                domain=self.data.domain,
                audit_date=self.data.audit_date,
                project_name=self.data.project.name if self.data.project else "Default Project",
                language=self.language,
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
        flowables.append(Paragraph(f"<b>{escape(tr('exec_overview', self.language))}</b>", self._h2))
        flowables.append(
            Paragraph(
                escape(tr("exec_overview_intro", self.language)),
                self._body,
            )
        )
        flowables.append(Spacer(1, 8))

        # KPI Metric Grid
        flowables.append(create_kpi_summary_grid(self.data, language=self.language))
        flowables.append(Spacer(1, 4))
        if self.data.total_pages_crawled == 0:
            score_expl = (
                "<i>* Health Score: N/A — No pages crawled. A score is calculated only when "
                "at least one page can be analyzed.</i>"
            )
        else:
            score_expl = f"<i>{escape(tr('score_footnote', self.language))}</i>"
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
        snap_client = build_homepage_snapshot_block(self.data, self.language, include_full_social=False)
        if snap_client:
            flowables.append(Spacer(1, 8))
            flowables.extend(snap_client)
        diag_client = build_diagnostics_block(self.data, self.language)
        if diag_client:
            flowables.append(Spacer(1, 8))
            flowables.extend(diag_client)
        flowables.append(PageBreak())

        # 5. Main Findings by Plain-Language Area (starts cleanly at top of page)
        flowables.append(Paragraph(f"<b>{escape(tr('what_we_found', self.language))}</b>", self._h2))
        flowables.append(
            Paragraph(
                escape(tr("what_we_found_intro", self.language)),
                self._body,
            )
        )
        flowables.append(Spacer(1, 8))

        flowables.extend(self._build_categorized_findings())

        # 6. Prioritized Action Plan (strictly derived from actual findings)
        flowables.append(PageBreak())
        flowables.extend(
            create_header_banner(
                report_title=tr("action_plan_title", self.language, shape=False),
                domain=self.data.domain,
                audit_date=self.data.audit_date,
                project_name=self.data.project.name if self.data.project else "Default Project",
                language=self.language,
            )
        )
        flowables.append(Spacer(1, 2))
        flowables.append(Paragraph(f"<b>{escape(tr('prioritized_next_steps', self.language))}</b>", self.styles.h2))
        flowables.append(
            Paragraph(
                escape(tr("roadmap_intro", self.language)),
                self.styles.body,
            )
        )
        flowables.append(Spacer(1, 2))

        flowables.extend(self._build_strategic_recommendations())
        flowables.append(Spacer(1, 3))
        flowables.append(self._build_roadmap_table())
        kw_section = self._build_keyword_opportunities_section()
        if kw_section:
            flowables.append(Spacer(1, 6))
            flowables.extend(kw_section)
        kw_mat = build_keyword_usage_matrix(self.data, self.language)
        if kw_mat:
            flowables.append(Spacer(1, 6))
            flowables.extend(kw_mat)
        flowables.append(Spacer(1, 5))
        flowables.extend(build_keyword_performance_section(self.data, self.language, developer_mode=False))
        flowables.append(Spacer(1, 6))
        flowables.extend(build_competitor_comparison_section(self.data, self.language, developer_mode=False))
        flowables.append(Spacer(1, 6))
        flowables.extend(build_backlinks_section(self.data, self.language, developer_mode=False))
        flowables.append(Spacer(1, 6))
        flowables.extend(build_module_coverage_matrix(self.data, self.language))
        flowables.append(Spacer(1, 5))
        flowables.append(
            create_callout_box(
                tr("outside_audit_body", self.language, shape=False),
                title=tr("outside_audit_title", self.language, shape=False),
                color=COLOR_PRIMARY_LIGHT,
                bg_color=COLOR_BG_CARD,
                rtl=self.is_rtl,
            )
        )

        return flowables

    def _build_area_scorecard_table(self) -> object:
        """Build an at-a-glance scorecard summarizing status across every audited SEO area."""
        rows = [
            [
                Paragraph(f"<b>{escape(tr('th_area', self.language))}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(tr('th_status', self.language))}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(tr('th_critical', self.language))}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(tr('th_warnings', self.language))}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(tr('th_notes', self.language))}</b>", self.styles.table_header),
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
                status_badge = create_badge("critical", language=self.language)
            elif warn > 0:
                status_badge = create_badge("warning", language=self.language)
            elif info > 0:
                status_badge = create_badge("info", language=self.language)
            else:
                status_badge = create_badge("passed", language=self.language)

            area_title = (
                tr(f"area_{cat}", self.language)
                if self.language in ("fr", "ar")
                else cat_info["title"]
            )
            rows.append(
                [
                    Paragraph(f"<b>{escape(area_title)}</b>", self.styles.table_cell),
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
                    ("TOPPADDING", (0, 0), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        scorecard_title = {
            "en": "Area-by-Area Summary Scorecard",
            "fr": "Tableau de bord par domaine",
            "ar": "ملخص التقييم حسب مجال الموقع",
        }.get(self.language, "Area-by-Area Summary Scorecard")
        return KeepTogether(
            [
                Paragraph(f"<b>{escape(shape_bidi_text(scorecard_title) if self.is_rtl else scorecard_title)}</b>", self._h2),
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
        """Render Check-Based Grade, Passed Checks, and Module Health Scores (EN/FR/AR)."""
        d = self.data
        lang = self.language

        def _loc(en: str, fr: str, ar: str) -> str:
            txt = fr if lang == "fr" else ar if lang == "ar" else en
            return shape_bidi_text(txt) if self.is_rtl else txt

        if lang == "fr":
            summary_html = (
                f"<b>Score global de santé &amp; synthèse des vérifications</b> — "
                f"Score global : <b>{d.benchmark_score}% (Note {escape(d.benchmark_grade)})</b>  |  "
                f"Contrôles automatiques réussis : <b>{d.passed_checks_count} / {d.total_checks_count}</b> "
                f"(règles actives sans anomalie)  |  "
                f"Règles déclenchées : <b>{d.unique_critical_rules_count}</b> critique(s), "
                f"<b>{d.unique_warning_rules_count}</b> alerte(s)"
            )
            mod_lbl, score_lbl, grade_lbl = "Module", "Score", "Note"
        elif lang == "ar":
            summary_html = (
                f"<b>{escape(_loc('', '', 'ملخص مؤشر الصحة والفحوصات'))}</b> — "
                f"<b>{d.benchmark_score}% ({escape(d.benchmark_grade)})</b>  |  "
                f"{escape(_loc('', '', 'الفحوصات الناجحة'))}: <b>{d.passed_checks_count} / {d.total_checks_count}</b>  |  "
                f"{escape(_loc('', '', 'القواعد المتأثرة'))}: <b>{d.unique_critical_rules_count}</b> {escape(_loc('', '', 'حرج'))}, "
                f"<b>{d.unique_warning_rules_count}</b> {escape(_loc('', '', 'تحذير'))}"
            )
            mod_lbl = _loc("Module", "Module", "المجال")
            score_lbl = _loc("Score", "Score", "النسبة")
            grade_lbl = _loc("Grade", "Note", "التقدير")
        else:
            summary_html = (
                f"<b>Overall Health Score &amp; Checks Summary</b> — "
                f"Overall Health Score: <b>{d.benchmark_score}% (Grade {escape(d.benchmark_grade)})</b>  |  "
                f"Automated Checks Clean: <b>{d.passed_checks_count} / {d.total_checks_count}</b> "
                f"(active diagnostic rules evaluated with zero findings)  |  "
                f"Triggered Rules: <b>{d.unique_critical_rules_count}</b> critical, "
                f"<b>{d.unique_warning_rules_count}</b> warning"
            )
            mod_lbl, score_lbl, grade_lbl = "Module", "Score", "Grade"

        header_p = Paragraph(summary_html, self.styles.body)
        rows = [
            [
                Paragraph(f"<b>{escape(mod_lbl)}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(score_lbl)}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(grade_lbl)}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(mod_lbl)}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(score_lbl)}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(grade_lbl)}</b>", self.styles.table_header),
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
                    Paragraph(f"<b>{left_score:.1f}%</b>", self.styles.table_cell),
                    Paragraph(f"<b>{left_grade}</b>", self.styles.table_cell),
                    Paragraph(escape(right_name), self.styles.table_cell),
                    Paragraph(f"<b>{right_score:.1f}%</b>" if right_score is not None else "", self.styles.table_cell),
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
        def _lt(en: str, fr: str, ar: str) -> str:
            val = fr if self.language == "fr" else (ar if self.language == "ar" else en)
            return shape_bidi_text(val) if self.is_rtl else val

        rows = [
            [
                Paragraph(f"<b>{escape(_lt('Priority', 'Priorité', 'الأولوية'))}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(_lt('Focus Item', 'Point prioritaire', 'البند المستهدف'))}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(_lt('Count', 'Nb', 'العدد'))}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(_lt('Est. Effort', 'Effort est.', 'الجهد المتوقع'))}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(_lt('Expected Impact', 'Impact attendu', 'الأثر المتوقع'))}</b>", self.styles.table_header),
            ]
        ]
        entries: list[tuple[str, str, int, str, str]] = []
        for sev, prio_label, effort, impact in (
            (
                "critical",
                _lt("P1 — Immediate", "P1 — Immédiat", "P1 — فوري"),
                _lt("Low–Medium", "Faible–Moyen", "منخفض–متوسط"),
                _lt("High (unblocks indexing & visitors)", "Élevé (débloque l'indexation)", "مرتفع (يرفع الوصول والفهرسة)"),
            ),
            (
                "warning",
                _lt("P2 — Short Term", "P2 — Court terme", "P2 — قريب المدى"),
                _lt("Low–Medium", "Faible–Moyen", "منخفض–متوسط"),
                _lt("Medium (improves clarity & SEO)", "Moyen (clarté & SEO)", "متوسط (يحسّن الوضوح وSEO)"),
            ),
            (
                "info",
                _lt("P3 — Optional", "P3 — Optionnel", "P3 — اختياري"),
                _lt("Optional", "Optionnel", "اختياري"),
                _lt("Low / Future-proofing", "Faible / Prévention", "منخفض / تحسين مستقبلي"),
            ),
        ):
            items = self.data.issues_by_severity.get(sev, [])
            counts: dict[str, int] = {}
            for iss in items:
                counts[iss.code] = counts.get(iss.code, 0) + 1
            for code in sorted(counts.keys(), key=lambda c: (-counts[c], c))[:4]:
                info = get_localized_client_issue(code, self.language, get_client_issue_knowledge(code))
                name_val = shape_bidi_text(info["name"]) if self.is_rtl else info["name"]
                entries.append((prio_label, name_val, counts[code], effort, impact))

        if not entries:
            return Paragraph(
                f"<i>{escape(_lt('No action items are required based on the reviewed pages.', 'Aucune action requise selon les pages analysées.', 'لا توجد إجراءات مطلوبة بناءً على الصفحات المفحوصة.'))}</i>",
                self._body_muted,
            )

        for prio, name, cnt, eff, imp in entries:
            rows.append(
                [
                    Paragraph(f"<b>{escape(prio)}</b>", self._card_body),
                    Paragraph(escape(name), self._card_body),
                    Paragraph(str(cnt), self.styles.table_cell),
                    Paragraph(escape(eff), self._card_body),
                    Paragraph(escape(imp), self._card_body),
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
                    ("TOPPADDING", (0, 0), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        roadmap_title = {
            "en": "Implementation Roadmap (Top Findings)",
            "fr": "Feuille de route de mise en œuvre (principaux constats)",
            "ar": "خارطة طريق التنفيذ (أبرز الملاحظات)",
        }.get(self.language, "Implementation Roadmap (Top Findings)")
        return KeepTogether(
            [
                Paragraph(f"<b>{escape(shape_bidi_text(roadmap_title) if self.is_rtl else roadmap_title)}</b>", self._h2),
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
            summary_text = tr("exec_body_warn", self.language, shape=False).format(
                pages=d.total_pages_crawled,
                domain=d.domain,
                warns=d.warning_issues_count,
                affected=d.pages_with_issues_count,
            )
            title = tr("exec_title_warn", self.language, shape=False)
            color = COLOR_PRIMARY_LIGHT
            bg = COLOR_BG_CARD
        else:
            summary_text = tr("exec_body_crit", self.language, shape=False).format(
                pages=d.total_pages_crawled,
                domain=d.domain,
                crits=d.critical_issues_count,
                warns=d.warning_issues_count,
                affected=d.pages_with_issues_count,
            )
            title = tr("exec_title_crit", self.language, shape=False)
            color = COLOR_CRITICAL
            bg = COLOR_BG_CARD

        return create_callout_box(summary_text, title=title, color=color, bg_color=bg, rtl=self.is_rtl)

    def _build_severity_distribution_section(self) -> object:
        """Build the visual severity bar drawing and plain-language legend."""
        elements: list[object] = []
        sev_title = {
            "en": "Findings Summary (Note: One page can have multiple findings)",
            "fr": "Résumé des constats (une page peut avoir plusieurs constats)",
            "ar": "ملخص الملاحظات (قد تحتوي الصفحة الواحدة على أكثر من ملاحظة)",
        }.get(self.language, "Findings Summary (Note: One page can have multiple findings)")
        elements.append(Paragraph(f"<b>{escape(shape_bidi_text(sev_title) if self.is_rtl else sev_title)}</b>", self._h2))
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
        """Highlight strictly verified clean checks based on actual audit results (EN/FR/AR)."""
        d = self.data
        lang = self.language
        positives: list[str] = []

        def _t(en: str, fr: str, ar: str) -> str:
            return fr if lang == "fr" else ar if lang == "ar" else en

        if d.total_pages_crawled == 0:
            return create_callout_box(
                _t(
                    "No pages were successfully reviewed, so positive results could not be verified.",
                    "Aucune page n'a été analysée avec succès ; les points positifs n'ont pas pu être vérifiés.",
                    "لم يتم فحص أي صفحة بنجاح، لذا تعذر التحقق من الجوانب الإيجابية.",
                ),
                title=tr("what_working_well", self.language, shape=False),
                color=COLOR_PRIMARY_LIGHT,
                bg_color=COLOR_BG_CARD,
            )

        if d.successful_pages_count > 0:
            positives.append(
                _t(
                    f"• {d.successful_pages_count} of {d.total_pages_crawled} discovered page(s) loaded successfully without forwarding or errors.",
                    f"• {d.successful_pages_count} sur {d.total_pages_crawled} page(s) découverte(s) se sont chargées avec succès sans redirection ni erreur.",
                    f"• تم تحميل {d.successful_pages_count} من أصل {d.total_pages_crawled} صفحة بنجاح دون تحويل أو أخطاء.",
                )
            )
        if d.error_pages_count == 0:
            positives.append(
                _t(
                    "• No server or loading errors were detected on reached pages.",
                    "• Aucune erreur serveur ou de chargement n'a été détectée sur les pages atteintes.",
                    "• لم يتم رصد أي أخطاء خادم أو تحميل في الصفحات التي تم الوصول إليها.",
                )
            )
        if not d.issues_by_code.get("broken_internal_link"):
            positives.append(
                _t(
                    "• No broken internal links were found between reviewed pages.",
                    "• Aucun lien interne cassé n'a été détecté entre les pages analysées.",
                    "• لم يتم العثور على روابط داخلية معطلة بين الصفحات المفحوصة.",
                )
            )
        if not d.issues_by_code.get("title_missing") and not d.issues_by_code.get("title_empty"):
            positives.append(
                _t(
                    "• All reviewed pages included a non-empty search title.",
                    "• Toutes les pages analysées disposent d'une balise title non vide.",
                    "• تحتوي جميع الصفحات المفحوصة على عنوان بحث (title) غير فارغ.",
                )
            )

        clean_areas = [
            CATEGORY_CLIENT_INFO.get(cat, {"title": cat.title()})["title"]
            for cat in ("indexability", "content", "links", "http", "images", "international")
            if cat in d.issues_by_category and len(d.issues_by_category[cat]) == 0
        ]
        if clean_areas:
            positives.append(
                _t(
                    f"• Clean areas with zero findings: {', '.join(clean_areas)}.",
                    f"• Domaines sans anomalie détectée : {', '.join(clean_areas)}.",
                    f"• مجالات سليمة دون ملاحظات: {', '.join(clean_areas)}.",
                )
            )

        if not positives:
            positives.append(
                _t(
                    "• The website responded to the automated review and produced actionable results.",
                    "• Le site a répondu à l'audit automatisé et a produit des résultats exploitables.",
                    "• استجاب الموقع للفحص الآلي وأنتج نتائج قابلة للتنفيذ.",
                )
            )

        return create_callout_box(
            "\n".join(positives),
            title=tr("what_working_well", self.language, shape=False),
            color=COLOR_SUCCESS,
            bg_color=COLOR_SUCCESS_BG,
        )

    def _build_scope_and_limitations_section(self) -> object:
        """Clearly report crawl scope, blocked pages, and diagnostic limitations (EN/FR/AR)."""
        d = self.data
        lang = self.language
        stats = d.audit_run.stats
        discovered = getattr(stats, "urls_discovered", d.total_pages_crawled)

        def _t(en: str, fr: str, ar: str) -> str:
            return fr if lang == "fr" else ar if lang == "ar" else en

        lines = [
            _t(
                f"• Pages discovered: {discovered}  |  Pages reviewed: {d.total_pages_crawled}",
                f"• Pages découvertes : {discovered}  |  Pages analysées : {d.total_pages_crawled}",
                f"• الصفحات المكتشفة: {discovered}  |  الصفحات المفحوصة: {d.total_pages_crawled}",
            ),
            _t(
                f"• Successfully analyzed: {d.successful_pages_count}  |  Redirected (forwarded): {d.redirect_pages_count}  |  Loading / server errors: {d.error_pages_count}  |  Blocked by site permissions (robots.txt): {d.blocked_pages_count}",
                f"• Analysées avec succès : {d.successful_pages_count}  |  Redirigées : {d.redirect_pages_count}  |  Erreurs serveur : {d.error_pages_count}  |  Bloquées (robots.txt) : {d.blocked_pages_count}",
                f"• تم تحليلها بنجاح: {d.successful_pages_count}  |  محوّلة: {d.redirect_pages_count}  |  أخطاء خادم: {d.error_pages_count}  |  محجوبة (robots.txt): {d.blocked_pages_count}",
            ),
        ]
        if d.blocked_pages_count > 0:
            lines.append(
                _t(
                    "• Pages blocked by site permissions were intentionally skipped and were not fully analyzed.",
                    "• Les pages bloquées par robots.txt ont été ignorées volontairement.",
                    "• تم تخطي الصفحات المحجوبة بملف robots.txt عمداً.",
                )
            )
        if d.error_pages_count > 0:
            lines.append(
                _t(
                    "• Pages that failed to load could not be checked for content quality.",
                    "• Les pages en erreur n'ont pas pu être analysées pour la qualité du contenu.",
                    "• تعذر فحص جودة المحتوى في الصفحات التي فشل تحميلها.",
                )
            )
        rend_art = next((a for a in d.site_artifacts if getattr(a, "artifact_type", "") == "rendering_info"), None)
        rp = rend_art.parsed if (rend_art is not None and isinstance(rend_art.parsed, dict)) else {}
        if rp.get("enabled"):
            r_ok = int(rp.get("rendered_pages") or 0)
            r_fb = int(rp.get("fallback_pages") or 0)
            r_skip = int(rp.get("skipped_cap_pages") or 0)
            r_cap = rp.get("max_js_renders")
            lines.append(
                _t(
                    f"• JavaScript rendering coverage: {r_ok} of {d.total_pages_crawled} page(s) rendered via Playwright (cap: {r_cap}); {r_skip} skipped due to configured cap; {r_fb} static fallback(s). Not all pages were JavaScript-rendered.",
                    f"• Couverture du rendu JavaScript : {r_ok} sur {d.total_pages_crawled} page(s) rendue(s) via Playwright (limite : {r_cap}) ; {r_skip} ignorée(s) en raison de la limite ; {r_fb} repli(s) statique(s).",
                    f"• تغطية تصيير JavaScript: تم تصيير {r_ok} من أصل {d.total_pages_crawled} صفحة عبر Playwright (الحد الأقصى: {r_cap})؛ تم تخطي {r_skip} صفحة بسبب الحد؛ {r_fb} صفحة بالرجوع الثابت.",
                )
            )
        lines.append(
            _t(
                "• This report is a diagnostic review of observable website conditions at the time of the audit. It does not guarantee search engine rankings, traffic, or sales.",
                "• Ce rapport est une revue diagnostique de l'état observable du site au moment de l'audit. Il ne garantit ni classement, ni trafic, ni ventes.",
                "• يمثل هذا التقرير مراجعة تشخيصية للحالة المرئية للموقع وقت التدقيق ولا يضمن ترتيب البحث أو الزيارات أو المبيعات.",
            )
        )
        return create_callout_box(
            "\n".join(lines),
            title=_t("Report Scope & Limitations", "Périmètre & limites du rapport", "نطاق التقرير والقيود"),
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

            from reportlab.lib.styles import ParagraphStyle

            h2_no_chain = ParagraphStyle("ClientAreaH2", parent=self._h2, keepWithNext=False)
            area_title = (
                tr(f"area_{cat}", self.language)
                if self.language in ("fr", "ar")
                else cat_info["title"]
            )
            area_desc = get_localized_area_desc(cat, self.language, cat_info["description"])
            section_elements: list[object] = [
                Paragraph(f"<b>{escape(area_title)}</b>", h2_no_chain),
                Paragraph(escape(shape_bidi_text(area_desc)), self._body_muted),
                Spacer(1, 5),
            ]

            for code in sorted_codes:
                iss_list = grouped[code]
                first_iss = iss_list[0]
                raw_info = get_client_issue_knowledge(code, getattr(first_iss, "message", ""))
                info = get_localized_client_issue(code, self.language, raw_info)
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
                badge = create_badge(sev_val, language=self.language)
                samples = self._sample_urls_for_issues(iss_list, limit=3)

                is_info_or_optional = (sev_val or "").strip().lower() == "info" or info.get("kind") == "optional"
                verify_text = (
                    tr("verify_optional", self.language)
                    if is_info_or_optional
                    else tr("verify_action", self.language)
                )
                details_html = (
                    f"<b>{escape(tr('card_what', self.language))}</b> {escape(shape_bidi_text(info['what']))}<br/>"
                    f"<b>{escape(tr('card_why', self.language))}</b> {escape(shape_bidi_text(info['why']))}<br/>"
                    f"<b>{escape(tr('card_action', self.language))}</b> {escape(shape_bidi_text(info['action']))}<br/>"
                    f"<b>{escape(tr('card_verify', self.language))}</b> {verify_text}"
                )
                if samples:
                    escaped_samples = ", ".join(escape(shape_bidi_text(u)) for u in samples)
                    extra = (
                        f" (+{len(unique_pages) - len(samples)} more in Developer Report)"
                        if len(unique_pages) > len(samples)
                        else ""
                    )
                    details_html += f"<br/><b>{escape(tr('card_examples', self.language))}</b> {escaped_samples}{extra}"

                card_rows = [
                    [
                        Paragraph(f"<b>{escape(shape_bidi_text(info['name']))}</b>", self._card_title),
                        badge,
                        Paragraph(f"<b>{affected_label}</b>", self.styles.table_cell),
                    ],
                    [
                        Paragraph(details_html, self._card_body),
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
                if len(section_elements) == 3:
                    # Pair the area heading + subtitle with the first card flatly (no nested KeepTogether).
                    flowables.append(KeepTogether(section_elements + [card, Spacer(1, 2)]))
                    section_elements = []
                else:
                    flowables.append(KeepTogether([card, Spacer(1, 2)]))

            flowables.append(Spacer(1, 6))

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
        unit = "constat(s)" if self.language == "fr" else ("ملاحظة" if self.language == "ar" else "finding(s)")
        lines: list[str] = []
        for code in sorted_codes:
            info = get_localized_client_issue(code, self.language, get_client_issue_knowledge(code))
            lines.append(
                f"• {info['name']} ({counts[code]} {unit}): {info['action']}"
            )
        return lines

    def _build_strategic_recommendations(self) -> list[object]:
        """Construct a strictly data-grounded 3-tier client action plan."""
        flowables: list[object] = []

        # Priority 1: Critical
        p1_lines = self._priority_actions_for_severity("critical")
        p1_empty = {
            "en": "No actions are currently required in this priority group.",
            "fr": "Aucune action immédiate requise dans cette priorité.",
            "ar": "لا توجد حالياً إجراءات مطلوبة ضمن هذه الأولوية.",
        }.get(self.language, "No actions are currently required in this priority group.")
        p1_title = {
            "en": "Priority 1 — Fix Important Problems First",
            "fr": "Priorité 1 — Corriger d'abord les problèmes critiques",
            "ar": "الأولوية 1 — معالجة المشاكل المهمة أولاً",
        }.get(self.language, "Priority 1 — Fix Important Problems First")
        p1_body = "\n".join(p1_lines) if p1_lines else p1_empty
        flowables.append(
            create_callout_box(
                p1_body,
                title=p1_title,
                color=COLOR_CRITICAL if p1_lines else COLOR_SUCCESS,
                bg_color=COLOR_BG_CARD if p1_lines else COLOR_SUCCESS_BG,
                rtl=self.is_rtl,
            )
        )
        flowables.append(Spacer(1, 4))

        # Priority 2: Warning
        p2_lines = self._priority_actions_for_severity("warning")
        p2_body = "\n".join(p2_lines) if p2_lines else p1_empty
        flowables.append(
            create_callout_box(
                p2_body,
                title=tr("prio_2_title", self.language, shape=False),
                color=COLOR_WARNING if p2_lines else COLOR_SUCCESS,
                bg_color=COLOR_BG_CARD if p2_lines else COLOR_SUCCESS_BG,
                rtl=self.is_rtl,
            )
        )
        flowables.append(Spacer(1, 4))

        # Priority 3: Informational (optional improvements only from actual audit)
        p3_lines = self._priority_actions_for_severity("info")
        p3_empty = {
            "en": "No optional improvements were flagged in this audit.",
            "fr": "Aucune amélioration optionnelle signalée dans cet audit.",
            "ar": "لم تُسجَّل تحسينات اختيارية في هذا التدقيق.",
        }.get(self.language, "No optional improvements were flagged in this audit.")
        p3_body = "\n".join(p3_lines) if p3_lines else p3_empty
        flowables.append(
            create_callout_box(
                p3_body,
                title=tr("prio_3_title", self.language, shape=False),
                color=COLOR_INFO,
                bg_color=COLOR_BG_CARD,
                rtl=self.is_rtl,
            )
        )

        return flowables

    def _build_keyword_opportunities_section(self) -> list[object]:
        """Build a concise Content & Keyword Opportunities table from real extracted rows."""
        kws = self.data.keywords or []
        if not kws:
            return []
        rows = [
            [
                Paragraph(f"<b>{escape(tr('kw_th_term', self.language))}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(tr('kw_th_intent', self.language))}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(tr('kw_th_pages', self.language))}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(tr('kw_th_freq', self.language))}</b>", self.styles.table_header),
                Paragraph(f"<b>{escape(tr('kw_th_score', self.language))}</b>", self.styles.table_header),
            ]
        ]
        for kw in kws[:12]:
            term = str(kw.get("term") or "")
            intent = str(kw.get("intent") or "—")
            rows.append(
                [
                    Paragraph(escape(shape_bidi_text(term)), self.styles.table_cell_bold),
                    Paragraph(escape(intent), self.styles.table_cell),
                    Paragraph(str(kw.get("page_count", 0)), self.styles.table_cell),
                    Paragraph(str(kw.get("frequency", 0)), self.styles.table_cell),
                    Paragraph(f"{float(kw.get('relevance_score', 0.0)):.1f}", self.styles.table_cell),
                ]
            )
        t = Table(rows, colWidths=[210.0, 105.0, 65.0, 70.0, 90.0], repeatRows=1)
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARY),
                    ("TEXTCOLOR", (0, 0), (-1, 0), COLOR_WHITE),
                    ("GRID", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [COLOR_WHITE, COLOR_BG_CARD]),
                ]
            )
        )
        return [
            Paragraph(f"<b>{escape(tr('kw_client_title', self.language))}</b>", self._h2),
            Paragraph(escape(tr("kw_client_intro", self.language)), self._body_muted),
            Spacer(1, 3),
            t,
        ]

    def _build_rankings_and_competitors_section(self) -> list[object]:
        """Display real SERP rankings & competitors when available, or an honest status notice."""
        snaps = self.data.serp_snapshots or []
        comps = self.data.competitors or []
        title = tr("rank_title", self.language, shape=False)
        if not snaps and not comps:
            return [
                create_callout_box(
                    tr("rank_unavailable", self.language, shape=False),
                    title=title,
                    color=COLOR_INFO,
                    bg_color=COLOR_BG_CARD,
                    rtl=self.is_rtl,
                )
            ]

        out: list[object] = [
            Paragraph(f"<b>{escape(tr('rank_title', self.language))}</b>", self._h2),
            Spacer(1, 2),
        ]
        if snaps:
            rows = [
                [
                    Paragraph(f"<b>{escape(tr('rank_th_query', self.language))}</b>", self.styles.table_header),
                    Paragraph(f"<b>{escape(tr('rank_th_pos', self.language))}</b>", self.styles.table_header),
                    Paragraph(f"<b>{escape(tr('rank_th_domain', self.language))}</b>", self.styles.table_header),
                    Paragraph(f"<b>{escape(tr('rank_th_url', self.language))}</b>", self.styles.table_header),
                ]
            ]
            for s in snaps[:15]:
                pos = int(s.get("position") or 0)
                page_no = ((pos - 1) // 10) + 1 if pos > 0 else 0
                pos_lbl = f"#{pos} (p.{page_no})" if pos > 0 else "—"
                rows.append(
                    [
                        Paragraph(escape(shape_bidi_text(str(s.get("query") or ""))), self.styles.table_cell_bold),
                        Paragraph(escape(pos_lbl), self.styles.table_cell),
                        Paragraph(escape(str(s.get("domain") or "")), self.styles.table_cell),
                        Paragraph(escape(str(s.get("url") or "")), self.styles.table_cell_url),
                    ]
                )
            t = Table(rows, colWidths=[145.0, 80.0, 120.0, 195.0], repeatRows=1)
            t.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARY),
                        ("TEXTCOLOR", (0, 0), (-1, 0), COLOR_WHITE),
                        ("GRID", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                        ("TOPPADDING", (0, 0), (-1, -1), 3),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [COLOR_WHITE, COLOR_BG_CARD]),
                    ]
                )
            )
            out.append(t)
        elif comps:
            comp_domains = ", ".join(str(c.get("domain") or "") for c in comps[:8] if c.get("domain"))
            out.append(
                create_callout_box(
                    f"{tr('rank_unavailable', self.language, shape=False)} | Known competitor domain(s): {comp_domains}",
                    title=title,
                    color=COLOR_INFO,
                    bg_color=COLOR_BG_CARD,
                    rtl=self.is_rtl,
                )
            )
        return out
