"""Two-pass NumberedCanvas for dynamic page numbering and running headers/footers.

Computes exact total page counts ('Page X of Y') and renders consistent running
headers and footers across multi-page documents without clipping content.
"""

from __future__ import annotations

from typing import Any

from reportlab.lib.colors import HexColor
from reportlab.pdfgen import canvas

from engine.reports.bidi import ensure_unicode_fonts

COLOR_HEADER_RULE = HexColor("#e2e8f0")
COLOR_HEADER_TEXT = HexColor("#64748b")
COLOR_FOOTER_TEXT = HexColor("#94a3b8")


class ReportNumberedCanvas(canvas.Canvas):
    """Two-pass canvas drawing running headers and 'Page X of Y' footers."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict[str, Any]] = []
        self.report_type_label: str = "SEO Audit Report"
        self.domain: str = ""
        self.total_page_count: int = 1

    def showPage(self) -> None:
        """Save current page state and advance to next page buffer."""
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        """Second pass: draw running headers/footers and write PDF buffer."""
        num_pages = len(self._saved_page_states)
        self.total_page_count = num_pages

        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_decorations(num_pages)
            super().showPage()

        self.total_page_count = num_pages
        super().save()

    def _draw_decorations(self, total_pages: int) -> None:
        """Render running top header and bottom footer with page numbers."""
        page_num = self._pageNumber
        page_width, page_height = self._pagesize

        margin_left = 36.0
        margin_right = page_width - 36.0

        self.saveState()
        font_reg, _ = ensure_unicode_fonts()

        # Running header (Pages 2+)
        if page_num > 1:
            header_y = page_height - 22.0
            # Opaque white strip prevents any dark banner/box below from clipping header text
            self.setFillColor(HexColor("#ffffff"))
            self.rect(0, header_y - 6.0, page_width, page_height - (header_y - 6.0), stroke=0, fill=1)

            self.setFont(font_reg, 7.5)
            self.setFillColor(COLOR_HEADER_TEXT)

            header_left = f"SEO TOP AUDIT  |  {self.domain}" if self.domain else "SEO TOP AUDIT"
            self.drawString(margin_left, header_y, header_left)
            self.drawRightString(margin_right, header_y, self.report_type_label)

            # Divider line under header
            self.setStrokeColor(COLOR_HEADER_RULE)
            self.setLineWidth(0.5)
            self.line(margin_left, header_y - 4.0, margin_right, header_y - 4.0)

        # Running footer (all pages)
        footer_y = 24.0
        self.setStrokeColor(COLOR_HEADER_RULE)
        self.setLineWidth(0.5)
        self.line(margin_left, footer_y + 8.0, margin_right, footer_y + 8.0)

        self.setFont(font_reg, 7.5)
        self.setFillColor(COLOR_FOOTER_TEXT)
        self.drawString(margin_left, footer_y, "SEO TOP AUDIT  —  Confidential")

        page_str = f"Page {page_num} of {total_pages}"
        self.drawRightString(margin_right, footer_y, page_str)

        self.restoreState()
