"""Typography and color styling system for PDF reports.

Provides ReportLab ParagraphStyles, brand color definitions, and table
style presets optimized for readability, multi-page flow, and clear visual hierarchy.
"""

from __future__ import annotations

from reportlab.lib.colors import HexColor
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet

from engine.reports.bidi import ensure_unicode_fonts

# =============================================================================
# Color Palette
# =============================================================================

# Brand Primaries
COLOR_PRIMARY = HexColor("#0f172a")         # Dark Navy (Slate 900)
COLOR_PRIMARY_LIGHT = HexColor("#1e293b")   # Slate 800
COLOR_ACCENT = HexColor("#2563eb")          # Brand Blue (Blue 600)
COLOR_ACCENT_LIGHT = HexColor("#3b82f6")    # Sky Blue (Blue 500)

# Severity Status Colors
COLOR_CRITICAL = HexColor("#dc2626")        # Red 600
COLOR_CRITICAL_BG = HexColor("#fef2f2")     # Red 50
COLOR_CRITICAL_BORDER = HexColor("#fecaca") # Red 200

COLOR_WARNING = HexColor("#d97706")         # Amber 600
COLOR_WARNING_BG = HexColor("#fffbeb")      # Amber 50
COLOR_WARNING_BORDER = HexColor("#fde68a")  # Amber 200

COLOR_INFO = HexColor("#2563eb")            # Blue 600
COLOR_INFO_BG = HexColor("#eff6ff")         # Blue 50
COLOR_INFO_BORDER = HexColor("#bfdbfe")     # Blue 200

COLOR_SUCCESS = HexColor("#16a34a")         # Green 600
COLOR_SUCCESS_BG = HexColor("#f0fdf4")      # Green 50
COLOR_SUCCESS_BORDER = HexColor("#bbf7d0")  # Green 200

# Neutral & Text Colors
COLOR_BG_CARD = HexColor("#f8fafc")         # Slate 50
COLOR_BORDER = HexColor("#e2e8f0")          # Slate 200
COLOR_BORDER_LIGHT = HexColor("#f1f5f9")    # Slate 100
COLOR_TEXT = HexColor("#1e293b")            # Slate 800
COLOR_TEXT_MUTED = HexColor("#64748b")      # Slate 500
COLOR_WHITE = HexColor("#ffffff")


# =============================================================================
# Stylesheet Builder
# =============================================================================


class ReportStyles:
    """Factory generating pre-configured ParagraphStyles for report generation."""

    _instance: ReportStyles | None = None

    def __init__(self) -> None:
        self._base = getSampleStyleSheet()
        font_reg, font_bold = ensure_unicode_fonts()
        self.font_regular = font_reg
        self.font_bold = font_bold

        # Document Headers
        self.doc_title = ParagraphStyle(
            "DocTitle",
            parent=self._base["Normal"],
            fontName=font_bold,
            fontSize=22,
            leading=26,
            textColor=COLOR_PRIMARY,
            spaceAfter=4,
        )

        self.doc_subtitle = ParagraphStyle(
            "DocSubtitle",
            parent=self._base["Normal"],
            fontName=font_reg,
            fontSize=11,
            leading=15,
            textColor=COLOR_TEXT_MUTED,
            spaceAfter=14,
        )

        self.h1 = ParagraphStyle(
            "ReportH1",
            parent=self._base["Normal"],
            fontName=font_bold,
            fontSize=14,
            leading=18,
            textColor=COLOR_PRIMARY,
            spaceBefore=12,
            spaceAfter=6,
            keepWithNext=True,
        )

        self.h2 = ParagraphStyle(
            "ReportH2",
            parent=self._base["Normal"],
            fontName=font_bold,
            fontSize=11,
            leading=15,
            textColor=COLOR_PRIMARY,
            spaceBefore=8,
            spaceAfter=4,
            keepWithNext=True,
        )

        self.h3 = ParagraphStyle(
            "ReportH3",
            parent=self._base["Normal"],
            fontName=font_bold,
            fontSize=9.5,
            leading=13,
            textColor=COLOR_PRIMARY_LIGHT,
            spaceBefore=6,
            spaceAfter=3,
            keepWithNext=True,
        )

        # Body Text
        self.body = ParagraphStyle(
            "ReportBody",
            parent=self._base["Normal"],
            fontName=font_reg,
            fontSize=8.5,
            leading=12,
            textColor=COLOR_TEXT,
            spaceAfter=4,
        )

        self.body_bold = ParagraphStyle(
            "ReportBodyBold",
            parent=self.body,
            fontName=font_bold,
        )

        self.body_muted = ParagraphStyle(
            "ReportBodyMuted",
            parent=self.body,
            fontName=font_reg,
            fontSize=8,
            leading=11,
            textColor=COLOR_TEXT_MUTED,
        )

        # Table Typography
        self.table_header = ParagraphStyle(
            "TableHeader",
            parent=self._base["Normal"],
            fontName=font_bold,
            fontSize=8,
            leading=10,
            textColor=COLOR_WHITE,
            alignment=0,
        )

        self.table_cell = ParagraphStyle(
            "TableCell",
            parent=self._base["Normal"],
            fontName=font_reg,
            fontSize=7.5,
            leading=10,
            textColor=COLOR_TEXT,
            wordWrap="CJK",
        )

        self.table_cell_bold = ParagraphStyle(
            "TableCellBold",
            parent=self.table_cell,
            fontName=font_bold,
        )

        self.table_cell_url = ParagraphStyle(
            "TableCellUrl",
            parent=self.table_cell,
            fontName=font_reg,
            fontSize=7,
            leading=9,
            textColor=COLOR_ACCENT,
            wordWrap="LTR",
            splitLongWords=1,
            allowOrphans=1,
            allowWidows=1,
        )

        self.table_cell_code = ParagraphStyle(
            "TableCellCode",
            parent=self.table_cell,
            fontName=font_reg,
            fontSize=7,
            leading=9,
            textColor=COLOR_PRIMARY_LIGHT,
            wordWrap="CJK",
        )

        # KPI & Badge Styles
        self.kpi_value = ParagraphStyle(
            "KpiValue",
            parent=self._base["Normal"],
            fontName=font_bold,
            fontSize=18,
            leading=22,
            textColor=COLOR_PRIMARY,
            alignment=1,
        )

        self.kpi_label = ParagraphStyle(
            "KpiLabel",
            parent=self._base["Normal"],
            fontName=font_bold,
            fontSize=7.5,
            leading=9,
            textColor=COLOR_TEXT_MUTED,
            alignment=1,
        )

        self.badge_critical = ParagraphStyle(
            "BadgeCritical",
            parent=self._base["Normal"],
            fontName=font_bold,
            fontSize=7,
            leading=8.5,
            textColor=COLOR_CRITICAL,
            alignment=1,
        )

        self.badge_warning = ParagraphStyle(
            "BadgeWarning",
            parent=self._base["Normal"],
            fontName=font_bold,
            fontSize=7,
            leading=8.5,
            textColor=COLOR_WARNING,
            alignment=1,
        )

        self.badge_info = ParagraphStyle(
            "BadgeInfo",
            parent=self._base["Normal"],
            fontName=font_bold,
            fontSize=7,
            leading=8.5,
            textColor=COLOR_INFO,
            alignment=1,
        )

        self.badge_success = ParagraphStyle(
            "BadgeSuccess",
            parent=self._base["Normal"],
            fontName=font_bold,
            fontSize=7,
            leading=8.5,
            textColor=COLOR_SUCCESS,
            alignment=1,
        )

    @classmethod
    def get_instance(cls) -> ReportStyles:
        """Return singleton ReportStyles instance."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance
