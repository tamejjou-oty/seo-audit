"""Complete SEO Intelligence Sections for Client & Developer PDF Reports.

Covers ALL platform modules consistently from the same SQLite audit run:
- Keyword Performance & Ranking Opportunities (keywords + keyword_metrics + serp_snapshots)
- Organic Competitor Comparison (exact measured positions + title/description evidence)
- External Backlink Intelligence (strictly separate from internal links)
- SEO Strategy & Module Coverage Summary (honest status for every module)

Zero fabricated metrics. Supports EN / FR / AR (RTL).
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Any
from xml.sax.saxutils import escape

from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import KeepTogether, Paragraph, Spacer, Table, TableStyle

from engine.reports.bidi import shape_bidi_text
from engine.reports.components import create_callout_box
from engine.reports.styles import (
    COLOR_BG_CARD,
    COLOR_BORDER,
    COLOR_INFO,
    COLOR_PRIMARY,
    COLOR_PRIMARY_LIGHT,
    COLOR_SUCCESS,
    COLOR_WARNING,
    COLOR_WHITE,
    ReportStyles,
)

if TYPE_CHECKING:
    from engine.reports.data_loader import AuditReportData


def _tbl_style(header_bg: Any = COLOR_PRIMARY_LIGHT) -> TableStyle:
    return TableStyle(
        [
            ("BACKGROUND", (0, 0), (-1, 0), header_bg),
            ("TEXTCOLOR", (0, 0), (-1, 0), COLOR_WHITE),
            ("GRID", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [COLOR_WHITE, COLOR_BG_CARD]),
        ]
    )


def _norm_host(domain: str) -> str:
    return (domain or "").strip().lower().removeprefix("www.").split(":")[0]


def _rank_tier(pos: int | None, lang: str, *, has_serp: bool = True) -> str:
    if not has_serp:
        raw = {
            "en": "No SERP data",
            "fr": "Sans SERP",
            "ar": "لا توجد SERP",
        }.get(lang, "No SERP data")
    elif pos is None or pos <= 0:
        raw = {"en": "Not ranked", "fr": "Non classé", "ar": "غير ظاهر في العينة"}.get(lang, "Not ranked")
    elif pos <= 3:
        raw = {"en": "Strong (Top 3)", "fr": "Fort (Top 3)", "ar": "ممتاز (أول 3)"}.get(lang, "Strong (Top 3)")
    elif pos <= 10:
        raw = {"en": "Moderate (Page 1)", "fr": "Moyen (Page 1)", "ar": "جيد (الصفحة 1)"}.get(lang, "Moderate (Page 1)")
    elif pos <= 30:
        raw = {"en": "Opportunity (p.2–3)", "fr": "Opportunité (p.2–3)", "ar": "فرصة تحسين (ص 2–3)"}.get(lang, "Opportunity (p.2–3)")
    else:
        raw = {"en": "Weak (p.4+)", "fr": "Faible (p.4+)", "ar": "ضعيف (ص 4+)"}.get(lang, "Weak (p.4+)")
    return shape_bidi_text(raw) if lang == "ar" else raw


def _external_competitors(data: AuditReportData) -> list[dict[str, Any]]:
    """Return only true external competitor domains (excluding the audited domain itself)."""
    target_host = _norm_host(data.domain)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for c in data.competitors or []:
        raw = str(c.get("domain") or "").strip()
        h = _norm_host(raw)
        if not h or h == target_host or h in seen:
            continue
        seen.add(h)
        out.append(c)
    return out


def _fmt_num(val: Any, suffix: str = "") -> str:
    if val is None or val == "":
        return "N/A"
    try:
        f = float(val)
        if f.is_integer():
            return f"{int(f):,}{suffix}"
        return f"{f:,.2f}{suffix}"
    except Exception:
        return str(val)


def _t(en: str, fr: str, ar: str, lang: str) -> str:
    txt = fr if lang == "fr" else (ar if lang == "ar" else en)
    return shape_bidi_text(txt) if lang == "ar" else txt


def _t_raw(en: str, fr: str, ar: str, lang: str) -> str:
    return fr if lang == "fr" else (ar if lang == "ar" else en)


def _index_serp_by_keyword(data: AuditReportData) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """Return (target_best_by_kw, competitor_rows_by_kw) using normalized keyword keys."""
    target_host = _norm_host(data.domain)
    target_best: dict[str, dict[str, Any]] = {}
    comp_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for s in data.serp_snapshots or []:
        kw_raw = str(s.get("keyword") or "").strip()
        if not kw_raw:
            continue
        kw_key = kw_raw.lower()
        row_host = _norm_host(str(s.get("domain") or ""))
        pos = int(s.get("position") or 0)
        if row_host and target_host and row_host == target_host:
            prev = target_best.get(kw_key)
            if prev is None or (pos > 0 and (int(prev.get("position") or 0) <= 0 or pos < int(prev.get("position") or 0))):
                target_best[kw_key] = s
        else:
            comp_rows[kw_key].append(s)

    for k in comp_rows:
        comp_rows[k].sort(key=lambda r: int(r.get("position") or 9999))
    return target_best, dict(comp_rows)


def build_keyword_performance_section(
    data: AuditReportData,
    lang: str = "en",
    *,
    developer_mode: bool = False,
) -> list[object]:
    """Render Keyword Performance, Ranking Positions & Imported Metrics (never fabricated)."""
    styles = ReportStyles.get_instance()
    is_rtl = lang == "ar"
    h2 = ParagraphStyle("KwPerfH2", parent=styles.h2, alignment=TA_RIGHT if is_rtl else 0, keepWithNext=True)
    muted = ParagraphStyle("KwPerfMuted", parent=styles.body_muted, alignment=TA_RIGHT if is_rtl else 0, keepWithNext=True)

    target_best, comp_rows = _index_serp_by_keyword(data)
    has_serp = bool(data.serp_snapshots)
    has_kw = bool(data.keywords)
    has_metrics = any(k.get("search_volume") is not None or k.get("keyword_difficulty") is not None or k.get("cpc") is not None for k in (data.keywords or []))

    title_raw = (
        _t_raw(
            "Keyword Performance, Rankings & Technical Optimization Plan",
            "Performance des mots-clés, positions & plan d'optimisation technique",
            "أداء الكلمات المفتاحية والترتيب وخطة التحسين التقنية",
            lang,
        )
        if developer_mode
        else _t_raw(
            "Keyword Performance & Ranking Opportunities",
            "Performance des mots-clés & opportunités de positionnement",
            "أداء الكلمات المفتاحية وفرص الترتيب",
            lang,
        )
    )

    if not has_kw and not has_serp:
        return [
            create_callout_box(
                _t_raw(
                    "No extracted keywords or ranking snapshots exist for this audit yet. Run Discover Keywords or import keyword metrics / SERP snapshots (CSV/JSON) in Intelligence to populate real positions, volume, CPC, and difficulty here.",
                    "Aucun mot-clé extrait ni relevé de position n'existe encore pour cet audit. Lancez la découverte de mots-clés ou importez des fichiers CSV/JSON dans Intelligence.",
                    "لا توجد كلمات مفتاحية مستخرجة أو بيانات ترتيب لهذا التدقيق بعد. شغّل Discover Keywords أو استورد ملفات CSV/JSON من قسم Intelligence لعرض الترتيب وحجم البحث والصعوبة الحقيقية.",
                    lang,
                ),
                title=title_raw,
                color=COLOR_INFO,
                bg_color=COLOR_BG_CARD,
                rtl=is_rtl,
            )
        ]

    # Collect unified keyword list (preferring keywords that have SERP rows or imported metrics)
    unified: dict[str, dict[str, Any]] = {}
    for kw in data.keywords or []:
        term = str(kw.get("term") or "").strip()
        if not term:
            continue
        unified[term.lower()] = dict(kw)
    for kw_key, sr in target_best.items():
        unified.setdefault(kw_key, {"term": str(sr.get("keyword") or kw_key), "intent": "—", "page_count": 0, "frequency": 0, "page_urls": []})
    for kw_key, rows in comp_rows.items():
        if rows:
            unified.setdefault(kw_key, {"term": str(rows[0].get("keyword") or kw_key), "intent": "—", "page_count": 0, "frequency": 0, "page_urls": []})

    ordered_keys = sorted(
        unified.keys(),
        key=lambda k: (
            0 if k in target_best or k in comp_rows else 1,
            0 if unified[k].get("search_volume") is not None else 1,
            -float(unified[k].get("relevance_score") or 0.0),
        ),
    )

    out: list[object] = [
        Paragraph(f"<b>{escape(shape_bidi_text(title_raw) if is_rtl else title_raw)}</b>", h2),
        Paragraph(
            escape(
                _t(
                    f"Data status: Keywords={'available' if has_kw else 'unavailable'} · Search Volume/CPC/KD={'imported' if has_metrics else 'unavailable (N/A)'} · SERP Rankings={'available' if has_serp else 'unavailable (import CSV/JSON)'}. Zero fabricated metrics.",
                    f"Statut des données : Mots-clés={'disponibles' if has_kw else 'indisponibles'} · Volume/CPC/KD={'importés' if has_metrics else 'indisponibles (N/A)'} · Positions SERP={'disponibles' if has_serp else 'indisponibles (import CSV/JSON)'}. Aucune donnée inventée.",
                    f"حالة البيانات: الكلمات={'متوفرة' if has_kw else 'غير متوفرة'} · حجم البحث/CPC/KD={'مستوردة' if has_metrics else 'غير متوفرة (N/A)'} · الترتيب SERP={'متوفر' if has_serp else 'غير متوفر (استورد CSV/JSON)'}. بدون أي أرقام مختلقة.",
                    lang,
                )
            ),
            muted,
        ),
        Spacer(1, 3),
    ]

    if developer_mode:
        rows = [
            [
                Paragraph("<b>Keyword</b>", styles.table_header),
                Paragraph("<b>Pos</b>", styles.table_header),
                Paragraph("<b>Vol / KD / CPC</b>", styles.table_header),
                Paragraph("<b>Intent / Source</b>", styles.table_header),
                Paragraph("<b>Ranking / Target URL</b>", styles.table_header),
                Paragraph("<b>Optimization Action</b>", styles.table_header),
            ]
        ]
        for k in ordered_keys[:20]:
            info = unified[k]
            sr = target_best.get(k)
            pos = int(sr.get("position") or 0) if sr else None
            pos_str = f"#{pos} (p.{((pos - 1) // 10) + 1})" if pos and pos > 0 else "N/R"
            vol = _fmt_num(info.get("search_volume"))
            kd = _fmt_num(info.get("keyword_difficulty"))
            cpc = _fmt_num(info.get("cpc"), "")
            src = str(info.get("metrics_source") or (sr.get("source") if sr else "") or info.get("origin") or "extracted")
            target_url = str((sr.get("url") if sr else "") or ((info.get("page_urls") or [""])[0]))
            if pos and pos <= 3:
                action = "Defend top-3: keep content fresh, maintain internal links & schema."
            elif pos and pos <= 10:
                action = "Push to top-3: strengthen title/H1 alignment, expand depth & FAQs."
            elif pos and pos <= 30:
                action = "High-value rewrite: align Title/Meta/H1 with intent, add missing subtopics & internal links."
            else:
                action = "Create or optimize a dedicated landing page targeting this keyword and link to it internally."

            rows.append(
                [
                    Paragraph(escape(shape_bidi_text(str(info.get("term") or k))), styles.table_cell_bold),
                    Paragraph(escape(pos_str), styles.table_cell),
                    Paragraph(escape(f"{vol} / {kd} / {cpc}"), styles.table_cell),
                    Paragraph(escape(f"{info.get('intent') or '—'} | {src}"), styles.table_cell),
                    Paragraph(escape(target_url[:65] if target_url else "—"), styles.table_cell_url if target_url else styles.table_cell),
                    Paragraph(escape(action), styles.table_cell),
                ]
            )
        t = Table(rows, colWidths=[108.0, 44.0, 72.0, 82.0, 118.0, 116.0], repeatRows=1)
        t.setStyle(_tbl_style(COLOR_PRIMARY_LIGHT))
        out.append(t)
    else:
        rows = [
            [
                Paragraph(f"<b>{escape(_t('Keyword', 'Mot-clé', 'الكلمة المفتاحية', lang))}</b>", styles.table_header),
                Paragraph(f"<b>{escape(_t('Position', 'Position', 'الترتيب', lang))}</b>", styles.table_header),
                Paragraph(f"<b>{escape(_t('Assessment', 'Évaluation', 'التقييم', lang))}</b>", styles.table_header),
                Paragraph(f"<b>{escape(_t('Vol / KD', 'Vol. / KD', 'الحجم / الصعوبة', lang))}</b>", styles.table_header),
                Paragraph(f"<b>{escape(_t('Business Recommendation', 'Recommandation business', 'التوصية التجارية', lang))}</b>", styles.table_header),
            ]
        ]
        for k in ordered_keys[:14]:
            info = unified[k]
            sr = target_best.get(k)
            pos = int(sr.get("position") or 0) if sr else None
            pos_str = f"#{pos} (p.{((pos - 1) // 10) + 1})" if pos and pos > 0 else "—"
            tier = _rank_tier(pos, lang, has_serp=has_serp)
            vol_kd = f"{_fmt_num(info.get('search_volume'))} / {_fmt_num(info.get('keyword_difficulty'))}"
            if pos and pos <= 3:
                rec = _t("Strong visibility — maintain quality & monitor.", "Bonne visibilité — maintenir et surveiller.", "ظهور ممتاز — حافظ على الجودة وتابع المنافسين.", lang)
            elif pos and pos <= 10:
                rec = _t("Page 1 — sharpen snippet to gain more clicks.", "Page 1 — optimiser le titre/description pour plus de clics.", "في الصفحة الأولى — حسّن العنوان والوصف لزيادة النقرات.", lang)
            elif pos and pos <= 30:
                rec = _t("Realistic opportunity — optimize page to reach Page 1.", "Opportunité réaliste — optimiser la page pour viser la page 1.", "فرصة قريبة — حسّن الصفحة للوصول إلى الصفحة الأولى.", lang)
            else:
                rec = _t("Visibility gap — strengthen or create a dedicated page.", "Manque de visibilité — créer ou enrichir une page dédiée.", "فجوة ظهور — أنشئ أو طوّر صفحة مخصصة لهذه الكلمة.", lang)
            rows.append(
                [
                    Paragraph(escape(shape_bidi_text(str(info.get("term") or k))), styles.table_cell_bold),
                    Paragraph(escape(pos_str), styles.table_cell),
                    Paragraph(escape(tier), styles.table_cell),
                    Paragraph(escape(vol_kd), styles.table_cell),
                    Paragraph(escape(rec), styles.table_cell),
                ]
            )
        t = Table(rows, colWidths=[118.0, 56.0, 92.0, 74.0, 200.0], repeatRows=1)
        t.setStyle(_tbl_style(COLOR_PRIMARY))
        out.append(t)

    return out


def build_competitor_comparison_section(
    data: AuditReportData,
    lang: str = "en",
    *,
    developer_mode: bool = False,
) -> list[object]:
    """Compare audited domain vs organic competitors with concrete observable evidence."""
    styles = ReportStyles.get_instance()
    is_rtl = lang == "ar"
    h2 = ParagraphStyle("CompH2", parent=styles.h2, alignment=TA_RIGHT if is_rtl else 0)
    muted = ParagraphStyle("CompMuted", parent=styles.body_muted, alignment=TA_RIGHT if is_rtl else 0)

    target_best, comp_rows = _index_serp_by_keyword(data)
    ext_comps = _external_competitors(data)
    title_raw = _t_raw(
        "Competitor Comparison & Ranking Gap Analysis" if developer_mode else "Competitor Comparison (Organic Search)",
        "Comparaison concurrentielle & écarts de classement" if developer_mode else "Comparaison avec les concurrents",
        "مقارنة المنافسين وتحليل فجوة الترتيب" if developer_mode else "مقارنة مع المنافسين في البحث",
        lang,
    )

    if not comp_rows and not ext_comps:
        return [
            create_callout_box(
                _t_raw(
                    "No verified external competitor SERP data is available for this audit yet. (Note: the audited domain itself is excluded from competitor counts.) Import competitor domains or SERP snapshots (CSV/JSON) in Intelligence → Competitors / SERP to see head-to-head ranking comparisons without fabricated data.",
                    "Aucune donnée SERP concurrentielle externe vérifiée n'est encore disponible (le domaine audité lui-même est exclu). Importez des snapshots SERP ou domaines concurrents (CSV/JSON) dans Intelligence.",
                    "لا توجد بعد بيانات منافسين خارجيين موثّقة في نتائج البحث لهذا التدقيق (تم استبعاد نطاق الموقع نفسه تلقائياً). استورد بيانات SERP أو المنافسين (CSV/JSON) من قسم Intelligence لعرض مقارنة حقيقية بدون أي بيانات مختلقة.",
                    lang,
                ),
                title=title_raw,
                color=COLOR_INFO,
                bg_color=COLOR_BG_CARD,
                rtl=is_rtl,
            )
        ]

    out: list[object] = [
        Paragraph(f"<b>{escape(shape_bidi_text(title_raw) if is_rtl else title_raw)}</b>", h2),
        Spacer(1, 2),
    ]

    if not comp_rows and ext_comps:
        doms = ", ".join(str(c.get("domain") or "") for c in ext_comps[:10] if c.get("domain"))
        out.append(
            create_callout_box(
                _t_raw(
                    f"Tracked competitor domain(s): {doms}. Import SERP snapshots (CSV/JSON) to compare exact keyword positions and ranking pages side by side.",
                    f"Domaine(s) concurrent(s) suivi(s) : {doms}. Importez des snapshots SERP (CSV/JSON) pour comparer les positions exactes mot-clé par mot-clé.",
                    f"نطاقات المنافسين المسجلة: {doms}. استورد بيانات SERP (CSV/JSON) لمقارنة المراتب والصفحات وجهاً لوجه.",
                    lang,
                ),
                color=COLOR_INFO,
                bg_color=COLOR_BG_CARD,
                rtl=is_rtl,
            )
        )
        return out

    if developer_mode:
        rows = [
            [
                Paragraph("<b>Keyword</b>", styles.table_header),
                Paragraph("<b>Your Pos</b>", styles.table_header),
                Paragraph("<b>Competitor</b>", styles.table_header),
                Paragraph("<b>Competitor Title / URL</b>", styles.table_header),
                Paragraph("<b>Observed Evidence &amp; Action</b>", styles.table_header),
            ]
        ]
        for kw_key, c_list in sorted(comp_rows.items()):
            our_sr = target_best.get(kw_key)
            our_pos = int(our_sr.get("position") or 0) if our_sr else 0
            our_title = str((our_sr.get("title") or "") if our_sr else "")
            for comp in c_list[:2]:
                c_pos = int(comp.get("position") or 0)
                if our_pos > 0 and c_pos >= our_pos:
                    continue
                c_dom = str(comp.get("domain") or "")
                c_url = str(comp.get("url") or "")
                c_title = str(comp.get("title") or "")
                ev = (
                    f"Outranks your site ({f'#{our_pos}' if our_pos else 'not ranked'} vs #{c_pos}). "
                    + (f"Compare title alignment ('{c_title[:45]}' vs '{our_title[:40]}'). " if c_title else "")
                    + "Hypothesis to verify: review intent alignment, headings, depth, and internal links."
                )
                rows.append(
                    [
                        Paragraph(escape(shape_bidi_text(str(comp.get("keyword") or kw_key))), styles.table_cell_bold),
                        Paragraph(escape(f"#{our_pos}" if our_pos else "N/R"), styles.table_cell),
                        Paragraph(escape(f"#{c_pos} {c_dom}"), styles.table_cell_bold),
                        Paragraph(escape(shape_bidi_text(f"{c_title[:65]}\n{c_url[:65]}")), styles.table_cell_url),
                        Paragraph(escape(shape_bidi_text(ev)), styles.table_cell),
                    ]
                )
        if len(rows) > 1:
            t = Table(rows, colWidths=[88.0, 44.0, 96.0, 146.0, 166.0], repeatRows=1)
            t.setStyle(_tbl_style(COLOR_PRIMARY_LIGHT))
            out.append(t)
    else:
        rows = [
            [
                Paragraph(f"<b>{escape(_t('Keyword', 'Mot-clé', 'الكلمة', lang))}</b>", styles.table_header),
                Paragraph(f"<b>{escape(_t('Your Site', 'Votre site', 'موقعك', lang))}</b>", styles.table_header),
                Paragraph(f"<b>{escape(_t('Top Competitor', 'Concurrent', 'المنافس الأعلى', lang))}</b>", styles.table_header),
                Paragraph(f"<b>{escape(_t('What This Means & Opportunity', 'Analyse & opportunité', 'المعنى والفرصة', lang))}</b>", styles.table_header),
            ]
        ]
        for kw_key, c_list in sorted(comp_rows.items()):
            our_sr = target_best.get(kw_key)
            our_pos = int(our_sr.get("position") or 0) if our_sr else 0
            best_c = c_list[0]
            c_pos = int(best_c.get("position") or 0)
            c_dom = str(best_c.get("domain") or "")
            msg = _t(
                f"{c_dom} ranks at #{c_pos} while your site is " + (f"at #{our_pos}." if our_pos else "not in top results.") + " Align page title, headings & content more closely with this search intent to compete.",
                f"{c_dom} est classé #{c_pos} alors que votre site est " + (f"#{our_pos}." if our_pos else "absent du top mesuré.") + " Mieux aligner le titre, les H1/H2 et le contenu aide à concurrencer cette page.",
                f"المنافس {c_dom} يحتل المركز #{c_pos} بينما موقعك " + (f"في #{our_pos}." if our_pos else "غير ظاهر ضمن النتائج المقاسة.") + " تحسين العنوان والمحتوى بما يطابق نية البحث يرفع فرص المنافسة.",
                lang,
            )
            rows.append(
                [
                    Paragraph(escape(shape_bidi_text(str(best_c.get("keyword") or kw_key))), styles.table_cell_bold),
                    Paragraph(escape(f"#{our_pos}" if our_pos else "—"), styles.table_cell),
                    Paragraph(escape(f"#{c_pos} {c_dom}"), styles.table_cell_bold),
                    Paragraph(escape(msg), styles.table_cell),
                ]
            )
        t = Table(rows, colWidths=[110.0, 56.0, 120.0, 254.0], repeatRows=1)
        t.setStyle(_tbl_style(COLOR_PRIMARY))
        out.append(t)

    return out


def build_backlinks_section(
    data: AuditReportData,
    lang: str = "en",
    *,
    developer_mode: bool = False,
) -> list[object]:
    """Render External Backlinks (strictly separate from internal crawl links)."""
    styles = ReportStyles.get_instance()
    is_rtl = lang == "ar"
    title_raw = _t_raw(
        "External Backlink Profile",
        "Profil de liens externes (Backlinks)",
        "ملف الروابط الخلفية (Backlinks)",
        lang,
    )
    bls = data.backlinks or []
    if not bls:
        return [
            create_callout_box(
                _t_raw(
                    "No external backlink dataset has been imported for this project yet. A local crawl only discovers internal links; import backlink exports (CSV/JSON) in Intelligence → Backlinks to analyze referring domains and anchors here.",
                    "Aucun fichier de backlinks externes n'a encore été importé. Un crawl local ne détecte que les liens internes ; importez un CSV/JSON dans Intelligence → Backlinks.",
                    "لم يتم استيراد بيانات روابط خلفية خارجية بعد. الزحف المحلي يكتشف الروابط الداخلية فقط؛ استورد ملف CSV/JSON من قسم Intelligence ← Backlinks لتحليل النطاقات المشيرة.",
                    lang,
                ),
                title=title_raw,
                color=COLOR_INFO,
                bg_color=COLOR_BG_CARD,
                rtl=is_rtl,
            )
        ]

    h2 = ParagraphStyle("BlH2", parent=styles.h2, alignment=TA_RIGHT if is_rtl else 0)
    ref_doms = len({str(b.get("source_domain") or "").lower() for b in bls if b.get("source_domain")})
    dofollow = sum(1 for b in bls if not b.get("is_nofollow") and not b.get("is_lost"))
    out: list[object] = [
        Paragraph(f"<b>{escape(shape_bidi_text(title_raw) if is_rtl else title_raw)}</b>", h2),
        Paragraph(
            escape(f"Total imported backlinks: {len(bls)} | Referring domains: {ref_doms} | Active dofollow: {dofollow}"),
            styles.body_muted,
        ),
        Spacer(1, 2),
    ]
    rows = [
        [
            Paragraph("<b>Referring Domain</b>", styles.table_header),
            Paragraph("<b>Target URL</b>", styles.table_header),
            Paragraph("<b>Anchor</b>", styles.table_header),
            Paragraph("<b>Type</b>", styles.table_header),
            Paragraph("<b>Source</b>", styles.table_header),
        ]
    ]
    for b in bls[: (20 if developer_mode else 8)]:
        rel_lbl = "nofollow" if b.get("is_nofollow") else "dofollow"
        if b.get("is_lost"):
            rel_lbl += " (lost)"
        rows.append(
            [
                Paragraph(escape(str(b.get("source_domain") or "—")), styles.table_cell_bold),
                Paragraph(escape(str(b.get("target_url") or "")[:60]), styles.table_cell_url),
                Paragraph(escape(shape_bidi_text(str(b.get("anchor_text") or "—")[:40])), styles.table_cell),
                Paragraph(escape(rel_lbl), styles.table_cell),
                Paragraph(escape(str(b.get("source") or "imported")), styles.table_cell),
            ]
        )
    t = Table(rows, colWidths=[118.0, 178.0, 108.0, 68.0, 68.0], repeatRows=1)
    t.setStyle(_tbl_style(COLOR_PRIMARY_LIGHT if developer_mode else COLOR_PRIMARY))
    out.append(t)
    return out


def build_module_coverage_matrix(data: AuditReportData, lang: str = "en") -> list[object]:
    """Show transparent coverage status for every major SEO TOP AUDIT module."""
    styles = ReportStyles.get_instance()
    is_rtl = lang == "ar"
    h2 = ParagraphStyle("ModCovH2", parent=styles.h2, alignment=TA_RIGHT if is_rtl else 0)
    diag = data.site_diagnostics or {}
    ext_comps = _external_competitors(data)
    has_ext_comp = bool(ext_comps or data.serp_snapshots)
    has_metrics = any(k.get("search_volume") is not None for k in (data.keywords or []))

    def _st(en: str, fr: str, ar: str) -> str:
        return _t(en, fr, ar, lang)

    modules = [
        (
            _t("Website Crawl & Technical SEO", "Crawl & SEO technique", "زحف الموقع والـ SEO التقني", lang),
            _st("Measured", "Mesuré", "تم القياس"),
            _t(f"{data.total_pages_crawled} pages, {data.total_issues_count} findings", f"{data.total_pages_crawled} pages, {data.total_issues_count} constats", f"{data.total_pages_crawled} صفحة، {data.total_issues_count} ملاحظة", lang),
        ),
        (
            _t("Indexability, Canonical & Sitemap", "Indexabilité, Canonical & Sitemap", "الفهرسة وCanonical وخريطة الموقع", lang),
            _st("Measured", "Mesuré", "تم القياس"),
            _t(f"{sum(1 for i in data.issues if i.category == 'indexability')} observations", f"{sum(1 for i in data.issues if i.category == 'indexability')} observations", f"{sum(1 for i in data.issues if i.category == 'indexability')} ملاحظة", lang),
        ),
        (
            _t("International SEO & Hreflang", "SEO international & Hreflang", "SEO الدولي وHreflang", lang),
            _st("Measured", "Mesuré", "تم القياس"),
            _t(f"{sum(1 for i in data.issues if i.category == 'international')} observations", f"{sum(1 for i in data.issues if i.category == 'international')} observations", f"{sum(1 for i in data.issues if i.category == 'international')} ملاحظة", lang),
        ),
        (
            _t("Accessibility & Structural ARIA", "Accessibilité & ARIA", "سهولة الوصول وARIA", lang),
            _st("Measured", "Mesuré", "تم القياس"),
            _t(f"{sum(1 for i in data.issues if i.category == 'accessibility')} observations", f"{sum(1 for i in data.issues if i.category == 'accessibility')} observations", f"{sum(1 for i in data.issues if i.category == 'accessibility')} ملاحظة", lang),
        ),
        (
            _t("Images, Performance & Delivery", "Images, performance & livraison", "الصور والأداء وسرعة التسليم", lang),
            _st("Measured", "Mesuré", "تم القياس"),
            _t(f"{len(data.issues_by_category.get('images', []))} image findings", f"{len(data.issues_by_category.get('images', []))} constats images", f"{len(data.issues_by_category.get('images', []))} ملاحظة صور", lang),
        ),
        (
            _t("Social Metadata & Structured Data", "Métadonnées sociales & données structurées", "بيانات المشاركة والنتائج الغنية", lang),
            _st("Measured", "Mesuré", "تم القياس"),
            _t("Extracted from HTML (social & rich results)", "Extrait du HTML (social & résultats enrichis)", "مستخرجة من HTML (المشاركة والنتائج الغنية)", lang),
        ),
        (
            _t("DNS / SPF / SSL / Custom 404 / CDN", "DNS / SPF / SSL / 404 / CDN", "فحص DNS / SPF / SSL / 404 / CDN", lang),
            _st("Measured", "Mesuré", "تم القياس") if diag else _st("Not run on this audit", "Non exécuté", "لم يُشغَّل في هذا التدقيق"),
            _t("Stored in rendering_info.site_diagnostics", "Stocké dans rendering_info.site_diagnostics", "محفوظ داخل rendering_info.site_diagnostics", lang) if diag else _t("Re-run crawl to collect", "Relancer le crawl pour collecter", "أعد تشغيل الزحف لجمعها", lang),
        ),
        (
            _t("Keyword Research & Clustering", "Recherche & regroupement de mots-clés", "اكتشاف الكلمات المفتاحية وتجميعها", lang),
            _st("Available", "Disponible", "متوفر") if data.keywords else _st("Unavailable", "Indisponible", "غير متوفر"),
            _t(f"{len(data.keywords)} extracted keyword(s)", f"{len(data.keywords)} mot(s)-clé(s) extrait(s)", f"{len(data.keywords)} كلمة مستخرجة", lang) if data.keywords else _t("Run Discover Keywords", "Lancer Discover Keywords", "شغّل Discover Keywords", lang),
        ),
        (
            _t("Keyword Metrics (Vol / CPC / KD)", "Métriques mots-clés (Vol / CPC / KD)", "مقاييس الكلمات (الحجم / CPC / KD)", lang),
            _st("Imported", "Importé", "مستورد") if has_metrics else _st("Unavailable", "Indisponible", "غير متوفر"),
            _t("Imported CSV/JSON", "Import CSV/JSON", "بيانات CSV/JSON مستوردة", lang) if has_metrics else _t("Import CSV/JSON in Intelligence", "Importer CSV/JSON dans Intelligence", "استورد CSV/JSON في Intelligence", lang),
        ),
        (
            _t("SERP Rankings & Search Visibility", "Positions SERP & visibilité", "ترتيب البحث SERP والظهور", lang),
            _st("Imported", "Importé", "مستورد") if data.serp_snapshots else _st("Unavailable", "Indisponible", "غير متوفر"),
            _t(f"{len(data.serp_snapshots)} snapshot row(s)", f"{len(data.serp_snapshots)} ligne(s) SERP", f"{len(data.serp_snapshots)} سجل ترتيب", lang) if data.serp_snapshots else _t("Import SERP CSV/JSON", "Importer SERP CSV/JSON", "استورد SERP بصيغة CSV/JSON", lang),
        ),
        (
            _t("Competitor Analysis & Gap", "Analyse concurrentielle & écarts", "تحليل المنافسين والفجوات", lang),
            _st("Available", "Disponible", "متوفر") if has_ext_comp else _st("Unavailable", "Indisponible", "غير متوفر"),
            _t(f"{len(ext_comps)} external competitor(s)", f"{len(ext_comps)} concurrent(s) externe(s)", f"{len(ext_comps)} منافس خارجي", lang) if ext_comps else _t("Import external competitor/SERP data", "Importer des concurrents externes / SERP", "استورد منافسين خارجيين / SERP", lang),
        ),
        (
            _t("External Backlink Analysis", "Analyse des backlinks externes", "تحليل الروابط الخلفية الخارجية", lang),
            _st("Imported", "Importé", "مستورد") if data.backlinks else _st("Unavailable", "Indisponible", "غير متوفر"),
            _t(f"{len(data.backlinks)} backlink(s)", f"{len(data.backlinks)} backlink(s)", f"{len(data.backlinks)} رابط خلفي", lang) if data.backlinks else _t("Import backlink CSV/JSON", "Importer backlinks CSV/JSON", "استورد الروابط الخلفية CSV/JSON", lang),
        ),
        (
            _t("Browser Lab CWV (FCP/LCP/CLS)", "Lab CWV navigateur (FCP/LCP/CLS)", "مؤشرات الأداء المخبرية (CWV)", lang),
            _st("Unavailable", "Indisponible", "غير متوفر"),
            _t("Optional local Lighthouse runner required", "Lighthouse local optionnel requis", "يتطلب تشغيل Lighthouse محلياً", lang),
        ),
        (
            _t("Field Core Web Vitals (CrUX)", "Core Web Vitals terrain (CrUX)", "مؤشرات المستخدمين الفعلية (CrUX)", lang),
            _st("Unavailable", "Indisponible", "غير متوفر"),
            _t("External field API not connected", "API externe non connectée", "واجهة البيانات الخارجية غير متصلة", lang),
        ),
    ]
    rows = [
        [
            Paragraph(f"<b>{escape(_t('Application Module', 'Module de la plateforme', 'وحدة المنصة', lang))}</b>", styles.table_header),
            Paragraph(f"<b>{escape(_t('Data Status', 'Statut', 'حالة البيانات', lang))}</b>", styles.table_header),
            Paragraph(f"<b>{escape(_t('Evidence / How to Obtain', 'Preuve / Comment obtenir', 'الدليل / طريقة التوفير', lang))}</b>", styles.table_header),
        ]
    ]
    for name, status, detail in modules:
        rows.append([Paragraph(f"<b>{escape(name)}</b>", styles.table_cell_bold), Paragraph(escape(status), styles.table_cell), Paragraph(escape(detail), styles.table_cell)])
    t = Table(rows, colWidths=[190.0, 110.0, 240.0], repeatRows=1)
    t.setStyle(_tbl_style(COLOR_PRIMARY))
    return [KeepTogether([Paragraph(f"<b>{escape(_t('Platform Module Coverage & Data Provenance', 'Couverture des modules & provenance des données', 'تغطية وحدات المنصة ومصدر البيانات', lang))}</b>", h2), Spacer(1, 2), t])]
