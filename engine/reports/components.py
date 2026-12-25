"""Reusable visual components and flowables for PDF report generation.

Provides KPI metric cards, severity distribution drawings, badge pills,
formatted URL cells, and callout boxes designed for ReportLab flowable layouts.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib.colors import HexColor
from reportlab.platypus import HRFlowable, Image, Paragraph, Spacer, Table, TableStyle

from engine.reports.bidi import shape_bidi_text
from engine.reports.i18n import tr
from engine.reports.styles import (
    COLOR_BG_CARD,
    COLOR_BORDER,
    COLOR_CRITICAL,
    COLOR_CRITICAL_BG,
    COLOR_CRITICAL_BORDER,
    COLOR_INFO,
    COLOR_INFO_BG,
    COLOR_INFO_BORDER,
    COLOR_PRIMARY,
    COLOR_PRIMARY_LIGHT,
    COLOR_SUCCESS,
    COLOR_SUCCESS_BG,
    COLOR_SUCCESS_BORDER,
    COLOR_WARNING,
    COLOR_WARNING_BG,
    COLOR_WARNING_BORDER,
    COLOR_WHITE,
    ReportStyles,
)

if TYPE_CHECKING:
    from engine.reports.data_loader import AuditReportData


import sys


def _resolve_brand_icon_path() -> Path:
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidate = Path(meipass) / "app" / "src" / "assets" / "seo-top-audit-icon.png"
            if candidate.exists():
                return candidate
        exe_candidate = Path(sys.executable).resolve().parent / "assets" / "seo-top-audit-icon.png"
        if exe_candidate.exists():
            return exe_candidate
    return Path(__file__).resolve().parents[2] / "app" / "src" / "assets" / "seo-top-audit-icon.png"


_BRAND_ICON_PATH = _resolve_brand_icon_path()


def create_header_banner(
    report_title: str,
    domain: str,
    audit_date: str,
    project_name: str | None = None,
    language: str = "en",
) -> list[object]:
    """Generate the branded top banner for the first page with official icon."""
    styles = ReportStyles.get_instance()
    flowables: list[object] = []

    proj_lbl = escape(tr("project", language))
    dom_lbl = escape(tr("target_domain", language))
    date_lbl = escape(tr("audit_date", language))
    proj_info = f"  |  {proj_lbl} {escape(shape_bidi_text(project_name))}" if project_name else ""
    text_block = [
        Paragraph(
            "<font color='#2563eb'><b>SEO TOP AUDIT</b></font>  |  CRAWL · ANALYZE · OPTIMIZE",
            styles.body_muted,
        ),
        Paragraph(escape(shape_bidi_text(report_title)), styles.doc_title),
        Paragraph(
            f"<b>{dom_lbl}</b> <font color='#2563eb'><b>{escape(domain)}</b></font>  |  "
            f"<b>{date_lbl}</b> {escape(audit_date)}{proj_info}",
            styles.body_muted,
        ),
    ]

    if _BRAND_ICON_PATH.is_file():
        try:
            logo_img = Image(str(_BRAND_ICON_PATH), width=42, height=42)
            banner_tbl = Table([[logo_img, text_block]], colWidths=[52.0, 488.0])
            banner_tbl.setStyle(
                TableStyle(
                    [
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                        ("LEFTPADDING", (0, 0), (0, 0), 0),
                        ("RIGHTPADDING", (0, 0), (0, 0), 8),
                        ("LEFTPADDING", (1, 0), (1, 0), 2),
                        ("TOPPADDING", (0, 0), (-1, -1), 0),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                    ]
                )
            )
            flowables.append(banner_tbl)
        except Exception:
            flowables.extend(text_block)
    else:
        flowables.extend(text_block)

    flowables.append(Spacer(1, 8))
    flowables.append(HRFlowable(width="100%", thickness=1.5, color=COLOR_PRIMARY, spaceAfter=12))

    return flowables


def create_kpi_summary_grid(data: AuditReportData, language: str = "en") -> Table:
    """Construct a horizontal KPI summary card grid displaying key metrics."""
    styles = ReportStyles.get_instance()

    # Health score display and color
    if data.health_score is None:
        health_display = "N/A"
        health_color = "#64748b"  # Neutral slate
    elif data.health_score >= 80:
        health_display = f"{data.health_score}%"
        health_color = "#16a34a"  # Green
    elif data.health_score >= 60:
        health_display = f"{data.health_score}%"
        health_color = "#d97706"  # Amber
    else:
        health_display = f"{data.health_score}%"
        health_color = "#dc2626"  # Red

    col_data = [
        [
            Paragraph(f"<b>{data.total_pages_crawled}</b>", styles.kpi_value),
            Paragraph(f"<b>{data.pages_with_issues_count}</b>", styles.kpi_value),
            Paragraph(
                f"<font color='#dc2626'><b>{data.critical_issues_count}</b></font>",
                styles.kpi_value,
            ),
            Paragraph(
                f"<font color='#d97706'><b>{data.warning_issues_count}</b></font>",
                styles.kpi_value,
            ),
            Paragraph(
                f"<font color='{health_color}'><b>{health_display}</b></font>",
                styles.kpi_value,
            ),
        ],
        [
            Paragraph(escape(tr("kpi_total_pages", language)), styles.kpi_label),
            Paragraph(escape(tr("kpi_pages_findings", language)), styles.kpi_label),
            Paragraph(escape(tr("kpi_critical", language)), styles.kpi_label),
            Paragraph(escape(tr("kpi_warnings", language)), styles.kpi_label),
            Paragraph(escape(tr("kpi_health_score", language)), styles.kpi_label),
        ],
    ]

    col_widths = [108.0, 108.0, 108.0, 108.0, 108.0]  # Sum = 540 pt
    table = Table(col_data, colWidths=col_widths)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), COLOR_BG_CARD),
                ("BOX", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    return table


def create_severity_bar_drawing(
    critical: int,
    warning: int,
    info: int,
    width: float = 540.0,
    height: float = 16.0,
    total_pages: int = 1,
) -> Drawing:
    """Generate a horizontal stacked proportion bar for issue severities."""
    d = Drawing(width, height + 16.0)
    total = critical + warning + info

    if total_pages == 0:
        # Neutral slate bar for empty audit with no crawled pages
        d.add(
            Rect(
                0,
                8,
                width,
                height,
                fillColor=HexColor("#94a3b8"),
                strokeColor=None,
                rx=3,
                ry=3,
            )
        )
        d.add(
            String(
                width / 2.0,
                12,
                "N/A — No pages crawled",
                fontName="Helvetica-Bold",
                fontSize=8,
                textAnchor="middle",
                fillColor=COLOR_WHITE,
            )
        )
        return d

    if total == 0:
        # 100% green bar for 0 issues on crawled pages
        d.add(Rect(0, 8, width, height, fillColor=COLOR_SUCCESS, strokeColor=None, rx=3, ry=3))
        d.add(
            String(
                width / 2.0,
                12,
                "100% Clean — No Detected Issues",
                fontName="Helvetica-Bold",
                fontSize=8,
                textAnchor="middle",
                fillColor=COLOR_WHITE,
            )
        )
        return d

    crit_pct = critical / total
    warn_pct = warning / total
    info_pct = info / total

    x = 0.0
    crit_w = width * crit_pct
    warn_w = width * warn_pct
    info_w = width * info_pct

    # Critical segment
    if crit_w > 0:
        d.add(Rect(x, 8, crit_w, height, fillColor=COLOR_CRITICAL, strokeColor=None))
        x += crit_w

    # Warning segment
    if warn_w > 0:
        d.add(Rect(x, 8, warn_w, height, fillColor=COLOR_WARNING, strokeColor=None))
        x += warn_w

    # Info segment
    if info_w > 0:
        d.add(Rect(x, 8, info_w, height, fillColor=COLOR_INFO, strokeColor=None))

    # Outer border
    d.add(
        Rect(
            0,
            8,
            width,
            height,
            fillColor=None,
            strokeColor=COLOR_BORDER,
            strokeWidth=0.5,
            rx=3,
            ry=3,
        )
    )

    return d


def create_badge(severity: str, language: str = "en") -> Table:
    """Render a colored status badge pill flowable."""
    styles = ReportStyles.get_instance()
    sev = severity.lower().strip()

    if sev == "critical":
        bg = COLOR_CRITICAL_BG
        border = COLOR_CRITICAL_BORDER
        p = Paragraph(escape(tr("badge_critical", language)), styles.badge_critical)
    elif sev == "warning":
        bg = COLOR_WARNING_BG
        border = COLOR_WARNING_BORDER
        p = Paragraph(escape(tr("badge_warning", language)), styles.badge_warning)
    elif sev == "info":
        bg = COLOR_INFO_BG
        border = COLOR_INFO_BORDER
        p = Paragraph(escape(tr("badge_info", language)), styles.badge_info)
    else:
        bg = COLOR_SUCCESS_BG
        border = COLOR_SUCCESS_BORDER
        p = Paragraph(escape(tr("badge_passed", language)), styles.badge_success)

    badge_table = Table([[p]], colWidths=[58.0])
    badge_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), bg),
                ("BOX", (0, 0), (-1, -1), 0.5, border),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("LEFTPADDING", (0, 0), (-1, -1), 2),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    return badge_table


def format_url_paragraph(url: str, is_bold: bool = False) -> Paragraph:
    """Format a URL into a safe wrapping Paragraph that avoids cell overflow."""
    styles = ReportStyles.get_instance()
    escaped = escape(shape_bidi_text(url))
    style = styles.table_cell_bold if is_bold else styles.table_cell_url
    return Paragraph(escaped, style)


def create_callout_box(
    text: str,
    title: str | None = None,
    color: HexColor = COLOR_PRIMARY_LIGHT,
    bg_color: HexColor = COLOR_BG_CARD,
    rtl: bool = False,
) -> Table:
    """Render an indented callout box with a colored left (or right for RTL) accent border."""
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.styles import ParagraphStyle

    styles = ReportStyles.get_instance()
    title_style = (
        ParagraphStyle("CalloutTitleRTL", parent=styles.body_bold, alignment=TA_RIGHT)
        if rtl
        else styles.body_bold
    )
    body_style = (
        ParagraphStyle("CalloutBodyRTL", parent=styles.body, alignment=TA_RIGHT)
        if rtl
        else styles.body
    )
    paragraphs: list[object] = []
    if title:
        paragraphs.append(Paragraph(f"<b>{escape(shape_bidi_text(title))}</b>", title_style))
    paragraphs.append(Paragraph(escape(shape_bidi_text(text)), body_style))

    border_cmd = ("LINEAFTER", (-1, 0), (-1, -1), 3.0, color) if rtl else ("LINEBEFORE", (0, 0), (0, -1), 3.0, color)
    callout_table = Table([[paragraphs]], colWidths=[540.0])
    callout_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), bg_color),
                border_cmd,
                ("BOX", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    return callout_table
