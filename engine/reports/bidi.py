"""Unicode font registration and Arabic/RTL shaping helpers for ReportLab PDFs.

Uses system Unicode TrueType fonts (Arial / Tahoma / Segoe UI on Windows) so
Arabic, French accented characters, English, and technical symbols render
without tofu/black-square glyphs. Pure-ASCII/Latin strings bypass shaping
entirely so URLs and code identifiers are never reversed or altered.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Final

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

logger = logging.getLogger(__name__)

# Unicode blocks covering Arabic, Arabic Supplement, Extended-A, and Presentation Forms.
_ARABIC_RE: Final[re.Pattern[str]] = re.compile(
    r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]"
)

# URL token pattern so Latin URLs remain intact in LTR order inside mixed RTL text.
_URL_RE: Final[re.Pattern[str]] = re.compile(r"https?://[^\s'\"<>]+")

_REGISTERED_REGULAR: str | None = None
_REGISTERED_BOLD: str | None = None
_FONT_INIT_DONE: bool = False

# Candidate font pairs: (regular_name, regular_paths, bold_paths)
_FONT_CANDIDATES: Final[tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...]] = (
    (
        "SeoAuditSans",
        (
            r"C:\Windows\Fonts\arial.ttf",
            r"C:\Windows\Fonts\tahoma.ttf",
            r"C:\Windows\Fonts\segoeui.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        ),
        (
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\tahomabd.ttf",
            r"C:\Windows\Fonts\segoeuib.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
        ),
    ),
)

# Check optional shaping libraries once at import time.
try:
    import arabic_reshaper as _arabic_reshaper  # type: ignore[import-untyped]
except Exception:
    _arabic_reshaper = None

try:
    from bidi.algorithm import get_display as _bidi_get_display  # type: ignore[import-untyped]
except Exception:
    _bidi_get_display = None


def ensure_unicode_fonts() -> tuple[str, str]:
    """Register Unicode TTF fonts (regular, bold) supporting Arabic + Latin.

    Returns the ReportLab font names ``(regular_font_name, bold_font_name)``.
    Falls back gracefully to ``('Helvetica', 'Helvetica-Bold')`` if no TTF is found.
    """
    global _FONT_INIT_DONE, _REGISTERED_REGULAR, _REGISTERED_BOLD
    if _FONT_INIT_DONE and _REGISTERED_REGULAR and _REGISTERED_BOLD:
        return (_REGISTERED_REGULAR, _REGISTERED_BOLD)

    _FONT_INIT_DONE = True
    for base_name, reg_paths, bold_paths in _FONT_CANDIDATES:
        reg_file = next((Path(p) for p in reg_paths if Path(p).is_file()), None)
        if reg_file is None:
            continue
        bold_file = next((Path(p) for p in bold_paths if Path(p).is_file()), reg_file)
        bold_name = f"{base_name}-Bold"
        try:
            if base_name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(base_name, str(reg_file)))
            if bold_name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(bold_name, str(bold_file)))
            pdfmetrics.registerFontFamily(
                base_name,
                normal=base_name,
                bold=bold_name,
                italic=base_name,
                boldItalic=bold_name,
            )
            _REGISTERED_REGULAR = base_name
            _REGISTERED_BOLD = bold_name
            logger.debug("Registered Unicode PDF fonts: %s (%s)", base_name, reg_file)
            return (base_name, bold_name)
        except Exception as exc:
            logger.warning("Failed to register Unicode font %s: %s", reg_file, exc)

    _REGISTERED_REGULAR = "Helvetica"
    _REGISTERED_BOLD = "Helvetica-Bold"
    return (_REGISTERED_REGULAR, _REGISTERED_BOLD)


def has_arabic(text: str | None) -> bool:
    """Return True if ``text`` contains any Arabic script codepoint."""
    if not text:
        return False
    return bool(_ARABIC_RE.search(text))


def _reshape_and_bidi_segment(segment: str) -> str:
    """Shape connected Arabic glyphs and reorder for visual LTR PDF rendering."""
    if not segment or not has_arabic(segment):
        return segment
    out = segment
    if _arabic_reshaper is not None:
        try:
            out = _arabic_reshaper.reshape(out)
        except Exception:
            pass
    if _bidi_get_display is not None:
        try:
            out = _bidi_get_display(out)
        except Exception:
            pass
    return out


def shape_bidi_text(text: str | None) -> str:
    """Prepare plain text containing Arabic/RTL segments for ReportLab rendering.

    - Strings without Arabic characters are returned unchanged (fast path).
    - Embedded ``http://`` / ``https://`` URLs are preserved verbatim in LTR order
      while surrounding Arabic segments are reshaped and bidi-reordered.
    - Multiline text is processed line by line so line breaks are preserved.
    """
    if not text or not has_arabic(text):
        return text or ""

    lines_out: list[str] = []
    for line in str(text).splitlines():
        if not has_arabic(line):
            lines_out.append(line)
            continue

        if _URL_RE.search(line):
            # Split around URLs so URL paths/queries are never reversed by BiDi.
            parts: list[str] = []
            last = 0
            for m in _URL_RE.finditer(line):
                before = line[last : m.start()]
                if before:
                    parts.append(_reshape_and_bidi_segment(before))
                parts.append(m.group(0))
                last = m.end()
            after = line[last:]
            if after:
                parts.append(_reshape_and_bidi_segment(after))
            lines_out.append("".join(parts))
        else:
            lines_out.append(_reshape_and_bidi_segment(line))

    return "\n".join(lines_out)


def bidi_available() -> dict[str, bool]:
    """Report runtime availability of Arabic shaping dependencies and font."""
    reg_font, _ = ensure_unicode_fonts()
    return {
        "unicode_font_registered": reg_font != "Helvetica",
        "font_name": bool(reg_font),
        "arabic_reshaper": _arabic_reshaper is not None,
        "python_bidi": _bidi_get_display is not None,
    }
