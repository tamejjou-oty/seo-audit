"""Reusable Homepage Snapshot, Search Preview, Resource/DNS/SSL Diagnostics,
and Keyword Usage Matrix flowables for Client and Developer PDF reports.

100% data-grounded, zero fabricated metrics, supports EN / FR / AR (RTL).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import KeepTogether, Paragraph, Spacer, Table, TableStyle

from engine.reports.bidi import shape_bidi_text
from engine.reports.data_loader import classify_indexability
from engine.reports.styles import (
    COLOR_ACCENT,
    COLOR_BG_CARD,
    COLOR_BORDER,
    COLOR_PRIMARY,
    COLOR_PRIMARY_LIGHT,
    COLOR_SUCCESS,
    COLOR_TEXT_MUTED,
    COLOR_WARNING,
    COLOR_WHITE,
    ReportStyles,
)

if TYPE_CHECKING:
    from engine.reports.data_loader import AuditReportData

_LABELS: dict[str, dict[str, str]] = {
    "snap_title": {
        "en": "Audited Landing Page Snapshot",
        "fr": "Aperçu de la page d'entrée auditée",
        "ar": "لقطة الصفحة الرئيسية التي تم فحصها",
    },
    "preview_title": {
        "en": "Simulated Search Result Preview (Not Guaranteed)",
        "fr": "Aperçu simulé dans Google (non garanti)",
        "ar": "معاينة تقريبية للنتيجة في Google (غير مضمونة)",
    },
    "social_title": {
        "en": "Social Metadata (Open Graph & Twitter Cards)",
        "fr": "Métadonnées sociales (Open Graph & Twitter Cards)",
        "ar": "وسوم المشاركة الاجتماعية (Open Graph و Twitter Cards)",
    },
    "diag_title": {
        "en": "Server, DNS, SSL & Page Delivery Diagnostics",
        "fr": "Diagnostics Serveur, DNS, SSL & Livraison de page",
        "ar": "فحوصات الخادم و DNS و SSL وأداء تحميل الصفحة",
    },
    "kw_usage_title": {
        "en": "Keyword Usage Matrix (Seed Page Elements)",
        "fr": "Matrice d'utilisation des mots-clés (page auditée)",
        "ar": "مصفوفة استخدام الكلمات المفتاحية (الصفحة المفحوصة)",
    },
    "present": {"en": "Present", "fr": "Présent", "ar": "موجود"},
    "missing": {"en": "Missing", "fr": "Absent", "ar": "غائب"},
    "th_check": {"en": "Check", "fr": "Vérification", "ar": "الفحص"},
    "th_status": {"en": "Status", "fr": "Statut", "ar": "الحالة"},
    "th_evidence": {"en": "Observed Evidence", "fr": "Preuve observée", "ar": "الدليل المرصود"},
    "th_kw": {"en": "Keyword", "fr": "Mot-clé", "ar": "الكلمة"},
    "th_freq": {"en": "Freq", "fr": "Fréq.", "ar": "التكرار"},
    "th_pages": {"en": "Pages", "fr": "Pages", "ar": "الصفحات"},
}


def _lbl(key: str, lang: str) -> str:
    row = _LABELS.get(key, {})
    val = row.get(lang) or row.get("en") or key
    return shape_bidi_text(val) if lang == "ar" else val


def _tbl_style() -> TableStyle:
    return TableStyle(
        [
            ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARY_LIGHT),
            ("TEXTCOLOR", (0, 0), (-1, 0), COLOR_WHITE),
            ("GRID", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [COLOR_WHITE, COLOR_BG_CARD]),
        ]
    )


def _find_seed_page(data: AuditReportData) -> tuple[Any | None, Any | None]:
    if not data.pages:
        return (None, None)
    seed_norm = (data.seed_url or "").strip().rstrip("/").lower()
    page = next(
        (
            p
            for p in data.pages
            if p.url.strip().rstrip("/").lower() == seed_norm
            or (p.final_url or "").strip().rstrip("/").lower() == seed_norm
        ),
        data.pages[0],
    )
    meta = data.metadata.get(page.id) if page.id is not None else None
    return (page, meta)


def _truncate_word_boundary(text: str, max_chars: int) -> str:
    """Truncate text cleanly at a word boundary with an ellipsis."""
    cleaned = " ".join((text or "").split())
    if len(cleaned) <= max_chars:
        return cleaned
    cut = cleaned[: max_chars - 3].rsplit(" ", 1)[0].rstrip(" ,;:-")
    if not cut:
        cut = cleaned[: max_chars - 3].rstrip()
    return cut + "..."


def build_homepage_snapshot_block(
    data: AuditReportData,
    lang: str = "en",
    *,
    include_full_social: bool = True,
) -> list[object]:
    """Render Audited Landing Page Snapshot + Google-style simulated preview + Social tags."""
    page, meta = _find_seed_page(data)
    if page is None:
        return []

    styles = ReportStyles.get_instance()
    is_rtl = lang == "ar"
    h2 = ParagraphStyle("SnapH2", parent=styles.h2, alignment=TA_RIGHT if is_rtl else 0)
    muted = ParagraphStyle("SnapMuted", parent=styles.body_muted, alignment=TA_RIGHT if is_rtl else 0)

    out: list[object] = [
        Paragraph(f"<b>{escape(_lbl('snap_title', lang))}</b>", h2),
        Spacer(1, 2),
    ]

    title_txt = (getattr(meta, "title", None) or "").strip() if meta else ""
    desc_txt = (getattr(meta, "meta_description", None) or "").strip() if meta else ""
    canon_txt = (getattr(meta, "canonical_url", None) or "").strip() if meta else ""
    idx_label, idx_reason = classify_indexability(page, meta)
    h1_list = [h.get("text", "") for h in (getattr(meta, "headings", None) or []) if h.get("level") == 1]
    h2_list = [h.get("text", "") for h in (getattr(meta, "headings", None) or []) if h.get("level") == 2]

    info_rows = [
        [Paragraph("<b>Field</b>", styles.table_header), Paragraph("<b>Observed Value</b>", styles.table_header)],
        [Paragraph("<b>Audited URL</b>", styles.table_cell_bold), Paragraph(escape(page.final_url or page.url), styles.table_cell_url)],
        [Paragraph("<b>HTTP / Indexability</b>", styles.table_cell_bold), Paragraph(escape(f"HTTP {page.status_code} · {idx_label}" + (f" ({idx_reason})" if idx_reason else "")), styles.table_cell)],
        [Paragraph("<b>Title</b>", styles.table_cell_bold), Paragraph(escape(shape_bidi_text(title_txt or "Missing")) + f" <i>({len(title_txt)} chars)</i>", styles.table_cell)],
        [Paragraph("<b>Meta Description</b>", styles.table_cell_bold), Paragraph(escape(shape_bidi_text(desc_txt or "Missing")) + f" <i>({len(desc_txt)} chars)</i>", styles.table_cell)],
        [Paragraph("<b>Canonical URL</b>", styles.table_cell_bold), Paragraph(escape(canon_txt or "Not declared"), styles.table_cell_url if canon_txt else styles.table_cell)],
        [Paragraph("<b>Lang / Charset / Viewport</b>", styles.table_cell_bold), Paragraph(escape(f"{getattr(meta, 'lang', None) or '—'} · {getattr(meta, 'charset', None) or '—'} · {'Yes' if getattr(meta, 'viewport', None) else 'No'}"), styles.table_cell)],
        [Paragraph("<b>H1 / H2 Summary</b>", styles.table_cell_bold), Paragraph(escape(shape_bidi_text(f"H1 ({len(h1_list)}): " + (h1_list[0] if h1_list else "None") + f"  |  H2 ({len(h2_list)})")), styles.table_cell)],
    ]
    t_info = Table(info_rows, colWidths=[135.0, 405.0], repeatRows=1)
    t_info.setStyle(_tbl_style())
    out.append(t_info)
    out.append(Spacer(1, 5))

    # Simulated Google Search Result Preview (desktop + mobile approximate truncation)
    sim_title = _truncate_word_boundary(title_txt or page.url, 60)
    sim_desc = _truncate_word_boundary(desc_txt or "No meta description declared.", 155)
    preview_html = (
        f"<font color='#16a34a' size='7.5'>{escape(page.final_url or page.url)}</font><br/>"
        f"<font color='#1a0dab' size='10.5'><b>{escape(shape_bidi_text(sim_title))}</b></font><br/>"
        f"<font color='#475569' size='8'>{escape(shape_bidi_text(sim_desc))}</font>"
    )
    prev_p = Paragraph(preview_html, ParagraphStyle("SerpPrev", parent=styles.body, alignment=TA_RIGHT if is_rtl else 0))
    prev_tbl = Table([[prev_p]], colWidths=[540.0])
    prev_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), COLOR_WHITE),
                ("BOX", (0, 0), (-1, -1), 0.75, COLOR_BORDER),
                ("LINEBEFORE", (0, 0), (0, -1), 3.0, COLOR_ACCENT),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    out.append(KeepTogether([Paragraph(f"<b>{escape(_lbl('preview_title', lang))}</b>", muted), Spacer(1, 2), prev_tbl]))

    if include_full_social and meta is not None:
        og = getattr(meta, "open_graph", None) or {}
        tw = getattr(meta, "twitter_card", None) or {}
        if isinstance(og, dict) or isinstance(tw, dict):
            out.append(Spacer(1, 5))
            out.append(Paragraph(f"<b>{escape(_lbl('social_title', lang))}</b>", h2))
            s_rows = [[Paragraph("<b>Tag</b>", styles.table_header), Paragraph("<b>Status</b>", styles.table_header), Paragraph("<b>Observed Value</b>", styles.table_header)]]
            for k in ("og:title", "og:description", "og:url", "og:image", "og:type", "og:site_name", "og:locale"):
                v = str(og.get(k) or "").strip() if isinstance(og, dict) else ""
                s_rows.append([Paragraph(f"<b>{escape(k)}</b>", styles.table_cell_code), Paragraph(escape(_lbl("present" if v else "missing", lang)), styles.table_cell), Paragraph(escape(shape_bidi_text(v if v else "—")), styles.table_cell_url if k in ("og:url", "og:image") and v else styles.table_cell)])
            for k in ("twitter:card", "twitter:title", "twitter:description", "twitter:image"):
                v = str(tw.get(k) or "").strip() if isinstance(tw, dict) else ""
                s_rows.append([Paragraph(f"<b>{escape(k)}</b>", styles.table_cell_code), Paragraph(escape(_lbl("present" if v else "missing", lang)), styles.table_cell), Paragraph(escape(shape_bidi_text(v if v else "—")), styles.table_cell_url if k == "twitter:image" and v else styles.table_cell)])
            t_soc = Table(s_rows, colWidths=[115.0, 65.0, 360.0], repeatRows=1)
            t_soc.setStyle(_tbl_style())
            out.append(t_soc)

    return out


def build_diagnostics_block(data: AuditReportData, lang: str = "en") -> list[object]:
    """Render Server, DNS (SPF), SSL, Custom 404, CDN, Security Headers & Resource table."""
    diag = data.site_diagnostics or {}
    if not diag:
        return []

    styles = ReportStyles.get_instance()
    is_rtl = lang == "ar"
    h2 = ParagraphStyle("DiagH2", parent=styles.h2, alignment=TA_RIGHT if is_rtl else 0)

    out: list[object] = [
        Paragraph(f"<b>{escape(_lbl('diag_title', lang))}</b>", h2),
        Spacer(1, 2),
    ]

    sec = diag.get("security_headers") or {}
    cdn = diag.get("cdn") or {}
    spf = diag.get("spf") or {}
    ssl_info = diag.get("ssl") or {}
    c404 = diag.get("custom_404") or {}
    res = diag.get("resources") or {}

    rows = [
        [
            Paragraph(f"<b>{escape(_lbl('th_check', lang))}</b>", styles.table_header),
            Paragraph(f"<b>{escape(_lbl('th_status', lang))}</b>", styles.table_header),
            Paragraph(f"<b>{escape(_lbl('th_evidence', lang))}</b>", styles.table_header),
        ],
        [
            Paragraph("<b>Custom 404 Page</b>", styles.table_cell_bold),
            Paragraph(escape(str(c404.get("status") or "unavailable")), styles.table_cell),
            Paragraph(escape(f"Initial: HTTP {c404.get('initial_status', '—')} → Final: HTTP {c404.get('final_status', '—')} | Hops: {len(c404.get('redirect_chain') or [])}"), styles.table_cell),
        ],
        [
            Paragraph("<b>SPF DNS Record (TXT)</b>", styles.table_cell_bold),
            Paragraph(escape(str(spf.get("status") or "unavailable")), styles.table_cell),
            Paragraph(escape(str(spf.get("message") or "—")[:140]), styles.table_cell),
        ],
        [
            Paragraph("<b>SSL / TLS Certificate</b>", styles.table_cell_bold),
            Paragraph(escape(str(ssl_info.get("status") or "unavailable")), styles.table_cell),
            Paragraph(escape(f"Issuer: {ssl_info.get('issuer') or '—'} | Days left: {ssl_info.get('days_remaining', '—')} | TLS: {ssl_info.get('tls_version') or '—'}"), styles.table_cell),
        ],
        [
            Paragraph("<b>HSTS &amp; Security Headers</b>", styles.table_cell_bold),
            Paragraph(escape("HSTS ON" if sec.get("hsts_present") else "HSTS missing"), styles.table_cell),
            Paragraph(escape(f"Present: {len(sec.get('present') or {})} | Missing: {len(sec.get('missing') or [])} | Encoding: {sec.get('content_encoding') or 'identity'}"), styles.table_cell),
        ],
        [
            Paragraph("<b>CDN Detection</b>", styles.table_cell_bold),
            Paragraph(escape(str(cdn.get("status") or "inconclusive")), styles.table_cell),
            Paragraph(escape(", ".join(cdn.get("providers") or []) or (cdn.get("evidence") or ["—"])[0]), styles.table_cell),
        ],
        [
            Paragraph("<b>HTML Size / DOM Elements</b>", styles.table_cell_bold),
            Paragraph(escape("observed"), styles.table_cell),
            Paragraph(escape(f"{res.get('html_kb', '—')} KB · {res.get('dom_element_count', '—')} DOM nodes · Deprecated tags: {sum((res.get('deprecated_tags') or {}).values())}"), styles.table_cell),
        ],
        [
            Paragraph("<b>Analytics / Plaintext Emails</b>", styles.table_cell_bold),
            Paragraph(escape("observed"), styles.table_cell),
            Paragraph(escape(f"Analytics: {', '.join(res.get('analytics_detected') or ['None'])} | Emails exposed (masked): {(res.get('plaintext_emails') or {}).get('count', 0)}"), styles.table_cell),
        ],
        [
            Paragraph("<b>Browser Lab / Field CrUX</b>", styles.table_cell_bold),
            Paragraph("unavailable", styles.table_cell),
            Paragraph("FCP/LCP/CLS/Render-blocking require optional Lighthouse browser run; CrUX is N/A without external API.", styles.table_cell),
        ],
    ]

    t = Table(rows, colWidths=[145.0, 95.0, 300.0], repeatRows=1)
    t.setStyle(_tbl_style())
    out.pop()  # remove spacer before heading
    heading_el = out.pop()
    out.append(KeepTogether([heading_el, Spacer(1, 2), t]))

    # Resource requests breakdown table
    by_type = res.get("requests_by_type") or {}
    if isinstance(by_type, dict) and by_type:
        out.append(Spacer(1, 4))
        total_r = max(1, int(res.get("total_requests_discovered") or sum(by_type.values()) or 1))
        r_rows = [
            [
                Paragraph("<b>Resource Type</b>", styles.table_header),
                Paragraph("<b>Discovered Refs</b>", styles.table_header),
                Paragraph("<b>Share (%)</b>", styles.table_header),
            ]
        ]
        for rtype in ("html", "javascript", "css", "images", "fonts", "other"):
            cnt = int(by_type.get(rtype, 0))
            r_rows.append([Paragraph(rtype.upper(), styles.table_cell_bold), Paragraph(str(cnt), styles.table_cell), Paragraph(f"{(cnt / total_r) * 100:.1f}%", styles.table_cell)])
        t_res = Table(r_rows, colWidths=[220.0, 160.0, 160.0], repeatRows=1)
        t_res.setStyle(_tbl_style())
        out.append(t_res)

    return out


def build_keyword_usage_matrix(data: AuditReportData, lang: str = "en") -> list[object]:
    """Build Keyword Usage Matrix checking real extracted keywords against Title/Meta/H1/H2."""
    kws = data.keywords or []
    _, meta = _find_seed_page(data)
    if not kws or meta is None:
        return []

    styles = ReportStyles.get_instance()
    is_rtl = lang == "ar"
    h2 = ParagraphStyle("KwMatH2", parent=styles.h2, alignment=TA_RIGHT if is_rtl else 0)

    title_low = (getattr(meta, "title", None) or "").lower()
    desc_low = (getattr(meta, "meta_description", None) or "").lower()
    headings = getattr(meta, "headings", None) or []
    h1_low = " ".join(str(h.get("text") or "").lower() for h in headings if h.get("level") == 1)
    h2_low = " ".join(str(h.get("text") or "").lower() for h in headings if h.get("level") == 2)

    yes = _lbl("present", lang)
    no = _lbl("missing", lang)

    rows = [
        [
            Paragraph(f"<b>{escape(_lbl('th_kw', lang))}</b>", styles.table_header),
            Paragraph(f"<b>{escape(_lbl('th_freq', lang))}</b>", styles.table_header),
            Paragraph("<b>Title</b>", styles.table_header),
            Paragraph("<b>Meta</b>", styles.table_header),
            Paragraph("<b>H1</b>", styles.table_header),
            Paragraph("<b>H2</b>", styles.table_header),
            Paragraph(f"<b>{escape(_lbl('th_pages', lang))}</b>", styles.table_header),
        ]
    ]
    for kw in kws[:12]:
        term = str(kw.get("term") or "").strip()
        if not term:
            continue
        t_low = term.lower()
        rows.append(
            [
                Paragraph(escape(shape_bidi_text(term)), styles.table_cell_bold),
                Paragraph(str(kw.get("frequency", 0)), styles.table_cell),
                Paragraph(escape(yes if t_low in title_low else no), styles.table_cell),
                Paragraph(escape(yes if t_low in desc_low else no), styles.table_cell),
                Paragraph(escape(yes if t_low in h1_low else no), styles.table_cell),
                Paragraph(escape(yes if t_low in h2_low else no), styles.table_cell),
                Paragraph(str(kw.get("page_count", 0)), styles.table_cell),
            ]
        )
    if len(rows) <= 1:
        return []
    t = Table(rows, colWidths=[165.0, 50.0, 65.0, 65.0, 65.0, 65.0, 65.0], repeatRows=1)
    t.setStyle(_tbl_style())
    return [
        Paragraph(f"<b>{escape(_lbl('kw_usage_title', lang))}</b>", h2),
        Spacer(1, 2),
        t,
    ]
