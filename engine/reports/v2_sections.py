"""Developer PDF v2 Appendices (I, J, K, L).

Provides complete, evidence-based technical coverage for:
- Appendix I: Complete URL Inventory (every crawled URL — zero silent truncation)
- Appendix J: Dedicated XML Sitemap Eligibility & URL-by-URL Decisions
- Appendix K: Pro Suite v2 Analysis (Near Duplicates with pairs, Semantic
  Clustering with member URLs, URL Segmentation with health scores, Spelling &
  Grammar with sample findings)
- Appendix L: Finding Classification & Approval Governance (separates confirmed
  problems from unapproved suggestions, optional improvements & strategy)
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse
from xml.sax.saxutils import escape

from reportlab.platypus import Paragraph, Spacer, Table

from engine.export.sitemap_generator import (
    _extract_x_robots_tag,
    _first_non_empty_str,
    _flatten_lower,
    _has_noindex_directive,
    _normalize_compare_url,
)
from engine.intelligence.near_duplicate import find_near_duplicate_pairs
from engine.intelligence.semantic_clustering import cluster_pages_semantically
from engine.intelligence.spelling_grammar import check_text_local
from engine.reports.bidi import shape_bidi_text
from engine.reports.components import format_url_paragraph


def _safe_short(text: Any, limit: int = 52) -> str:
    s = _first_non_empty_str(text)
    if not s:
        return "—"
    return s if len(s) <= limit else s[: limit - 1] + "…"


def _evaluate_sitemap_eligibility(page: Any, meta: Any, seen: set[str]) -> tuple[bool, str]:
    """Mirror sitemap_generator.py rules exactly for transparent URL-by-URL audit."""
    url = _first_non_empty_str(getattr(page, "final_url", None)) or _first_non_empty_str(
        getattr(page, "url", None)
    )
    if not url or not url.lower().startswith(("http://", "https://")):
        return False, "invalid_url"
    if (getattr(page, "status_code", None) or 0) != 200:
        return False, f"non_200 ({getattr(page, 'status_code', 'err')})"
    ctype = _flatten_lower(getattr(page, "content_type", None))
    if ctype and "html" not in ctype and "xhtml" not in ctype:
        return False, f"non_html ({ctype[:24]})"
    if _has_noindex_directive(meta, page):
        return False, "noindex_directive"
    if meta is not None:
        canon = _first_non_empty_str(getattr(meta, "canonical_url", None))
        if canon:
            norm_canon = _normalize_compare_url(canon)
            norm_url = _normalize_compare_url(url)
            if norm_canon and norm_canon != norm_url:
                return False, "non_canonical"
    if url in seen:
        return False, "duplicate_url"
    seen.add(url)
    return True, "included"


def build_v2_developer_appendices(data: Any, styles: Any, table_style: Any) -> list[object]:
    """Build Appendices I, J, K, and L strictly from real collected audit data."""
    out: list[object] = []
    pages = list(getattr(data, "pages", []) or [])
    raw_meta = getattr(data, "metadata", None) or {}
    if isinstance(raw_meta, dict):
        meta_by_page = raw_meta
    elif isinstance(raw_meta, list):
        meta_by_page = {m.page_id: m for m in raw_meta if getattr(m, "page_id", None) is not None}
    else:
        meta_by_page = {}
    issues = list(getattr(data, "issues", []) or [])

    issue_counts_by_page: dict[int, int] = {}
    crit_pages_by_seg: dict[str, set[int]] = {}
    warn_pages_by_seg: dict[str, set[int]] = {}
    crit_by_page: dict[int, int] = {}
    warn_by_page: dict[int, int] = {}
    for iss in issues:
        pid = getattr(iss, "page_id", None)
        if pid is not None:
            issue_counts_by_page[pid] = issue_counts_by_page.get(pid, 0) + 1
            sev = str(getattr(iss, "severity", "")).lower()
            if "critical" in sev:
                crit_by_page[pid] = crit_by_page.get(pid, 0) + 1
            elif "warning" in sev:
                warn_by_page[pid] = warn_by_page.get(pid, 0) + 1

    # ------------------------------------------------------------------
    # Appendix I: Complete URL Inventory (no silent truncation)
    # ------------------------------------------------------------------
    out.append(Spacer(1, 10))
    out.append(Paragraph("<b>Appendix I: Complete URL Inventory</b>", styles.h2))
    out.append(
        Paragraph(
            f"All <b>{len(pages)}</b> crawled URL(s) recorded for this audit run. "
            "No rows are silently omitted. Missing or unmeasured metadata is marked <code>—</code>.",
            styles.body_muted,
        )
    )
    if pages:
        inv_rows: list[list[object]] = [[
            Paragraph("<b>URL</b>", styles.table_header),
            Paragraph("<b>HTTP</b>", styles.table_header),
            Paragraph("<b>Idx</b>", styles.table_header),
            Paragraph("<b>D</b>", styles.table_header),
            Paragraph("<b>ms</b>", styles.table_header),
            Paragraph("<b>WC</b>", styles.table_header),
            Paragraph("<b>Title (Len)</b>", styles.table_header),
            Paragraph("<b>MD</b>", styles.table_header),
            Paragraph("<b>H1</b>", styles.table_header),
            Paragraph("<b>Iss</b>", styles.table_header),
        ]]
        for p in pages:
            url = _first_non_empty_str(getattr(p, "final_url", None)) or _first_non_empty_str(getattr(p, "url", None)) or "—"
            meta = meta_by_page.get(p.id)
            noindex = _has_noindex_directive(meta, p)
            idx_lbl = "Yes" if (getattr(p, "status_code", 0) == 200 and not noindex) else "No"
            title_raw = _first_non_empty_str(getattr(meta, "title", None)) if meta else ""
            title_cell = f"{_safe_short(title_raw, 28)} ({len(title_raw)})" if title_raw else "— (0)"
            mdesc_raw = _first_non_empty_str(getattr(meta, "meta_description", None)) if meta else ""
            h1_cnt = int(getattr(meta, "h1_count", 0) or 0) if meta else 0
            wc = int(getattr(meta, "word_count", 0) or 0) if meta else 0
            rt_ms = round(float(getattr(p, "response_time_ms", 0.0) or 0.0))
            inv_rows.append([
                format_url_paragraph(url),
                Paragraph(escape(str(getattr(p, "status_code", "—"))), styles.table_cell),
                Paragraph(escape(idx_lbl), styles.table_cell),
                Paragraph(escape(str(getattr(p, "depth", 0))), styles.table_cell),
                Paragraph(escape(str(rt_ms)), styles.table_cell),
                Paragraph(escape(str(wc)), styles.table_cell),
                Paragraph(escape(shape_bidi_text(title_cell)), styles.table_cell),
                Paragraph(escape(str(len(mdesc_raw))), styles.table_cell),
                Paragraph(escape(str(h1_cnt)), styles.table_cell),
                Paragraph(escape(str(issue_counts_by_page.get(p.id, 0))), styles.table_cell),
            ])
        ti = Table(
            inv_rows,
            colWidths=[156.0, 38.0, 30.0, 20.0, 30.0, 30.0, 150.0, 26.0, 30.0, 30.0],
            repeatRows=1,
        )
        ti.setStyle(table_style)
        out.append(ti)

    # ------------------------------------------------------------------
    # Appendix J: XML Sitemap Eligibility & URL-by-URL Decisions
    # ------------------------------------------------------------------
    out.append(Spacer(1, 10))
    out.append(Paragraph("<b>Appendix J: XML Sitemap Eligibility &amp; Validation</b>", styles.h2))
    seen_sm: set[str] = set()
    sm_rows_data: list[tuple[str, str, str, str]] = []
    included_count = 0
    reason_counts: dict[str, int] = {}

    for p in pages:
        url = _first_non_empty_str(getattr(p, "final_url", None)) or _first_non_empty_str(getattr(p, "url", None)) or "—"
        meta = meta_by_page.get(p.id)
        ok, reason = _evaluate_sitemap_eligibility(p, meta, seen_sm)
        if ok:
            included_count += 1
        else:
            reason_counts[reason] = reason_counts.get(reason, 0) + 1
        robots_raw = _flatten_lower(getattr(meta, "meta_robots", None)) if meta else ""
        xrobots_raw = _extract_x_robots_tag(getattr(p, "headers", None))
        rob_disp = " / ".join(x for x in (robots_raw, xrobots_raw) if x) or "—"
        sm_rows_data.append((url, "INCLUDED" if ok else "EXCLUDED", reason, _safe_short(rob_disp, 26)))

    excluded_count = len(sm_rows_data) - included_count
    reason_summary = ", ".join(f"{k}: {v}" for k, v in sorted(reason_counts.items())) or "None"
    out.append(
        Paragraph(
            f"Generated sitemap eligibility (matching <code>generate_xml_sitemap</code> rules: 200 OK, HTML, indexable, canonical): "
            f"<b>{included_count}</b> included · <b>{excluded_count}</b> excluded ({escape(reason_summary)}). "
            f"URL sets exceeding 50,000 URLs automatically split into a valid <code>sitemapindex</code>.",
            styles.body,
        )
    )
    if sm_rows_data:
        sm_table_rows: list[list[object]] = [[
            Paragraph("<b>URL</b>", styles.table_header),
            Paragraph("<b>Sitemap</b>", styles.table_header),
            Paragraph("<b>Decision Reason</b>", styles.table_header),
            Paragraph("<b>Robots / X-Robots</b>", styles.table_header),
        ]]
        for url, status, reason, rob in sm_rows_data:
            sm_table_rows.append([
                format_url_paragraph(url),
                Paragraph(escape(status), styles.table_cell_bold if status == "INCLUDED" else styles.table_cell),
                Paragraph(escape(reason), styles.table_cell),
                Paragraph(escape(rob), styles.table_cell),
            ])
        tsm = Table(sm_table_rows, colWidths=[260.0, 62.0, 108.0, 110.0], repeatRows=1)
        tsm.setStyle(table_style)
        out.append(tsm)

    # ------------------------------------------------------------------
    # Appendix K: Pro Suite v2 Analysis (SimHash, Clustering, Segments, Spelling)
    # ------------------------------------------------------------------
    out.append(Spacer(1, 10))
    out.append(Paragraph("<b>Appendix K: Pro Suite v2 Advanced Analysis</b>", styles.h2))

    text_records: list[dict[str, str]] = []
    seg_counts: dict[str, list[Any]] = {}
    spelling_samples: list[tuple[str, int, str]] = []
    spelling_pages = 0
    spelling_total = 0

    for p in pages:
        url = _first_non_empty_str(getattr(p, "final_url", None)) or _first_non_empty_str(getattr(p, "url", None))
        path = (urlparse(url).path or "/").strip("/")
        seg_key = "/" + path.split("/")[0] + "/" if path else "/"
        seg_counts.setdefault(seg_key, []).append(p)
        if crit_by_page.get(p.id, 0) > 0:
            crit_pages_by_seg.setdefault(seg_key, set()).add(p.id)
        if warn_by_page.get(p.id, 0) > 0:
            warn_pages_by_seg.setdefault(seg_key, set()).add(p.id)

        if (getattr(p, "status_code", 0) or 0) != 200:
            continue
        meta = meta_by_page.get(p.id)
        if meta is not None:
            combined = " ".join(
                x for x in [
                    _first_non_empty_str(getattr(meta, "title", None)),
                    _first_non_empty_str(getattr(meta, "meta_description", None)),
                    _first_non_empty_str(getattr(meta, "text_content", None)),
                    _first_non_empty_str(getattr(meta, "text_sample", None)),
                ]
                if x
            )
            text_records.append({"url": url, "title": _first_non_empty_str(getattr(meta, "title", None)), "text": combined})
            sp = check_text_local(combined)
            if sp:
                spelling_pages += 1
                spelling_total += len(sp)
                spelling_samples.append((url, len(sp), sp[0].get("message", "")))

    nd = find_near_duplicate_pairs(text_records, min_similarity=85.0)
    sem = cluster_pages_semantically(text_records, min_similarity=0.35)

    out.append(
        Paragraph(
            f"<b>Near-Duplicate Content (SimHash 64-bit, ≥85%):</b> {nd['pages_analyzed']} pages analyzed · "
            f"<b>{nd['pair_count']}</b> pair(s) in <b>{nd['cluster_count']}</b> cluster(s).<br/>"
            f"<b>Semantic Content Clustering (TF-IDF Cosine ≥0.35):</b> {sem['pages_analyzed']} pages analyzed · "
            f"<b>{sem['cluster_count']}</b> topic cluster(s).<br/>"
            f"<b>Spelling &amp; Grammar (local built-in checker):</b> <b>{spelling_pages}</b> page(s) with "
            f"<b>{spelling_total}</b> observation(s). <i>Full multilingual grammar requires optional LanguageTool API.</i>",
            styles.body,
        )
    )

    if seg_counts:
        seg_rows: list[list[object]] = [[
            Paragraph("<b>URL Segment</b>", styles.table_header),
            Paragraph("<b>Pages</b>", styles.table_header),
            Paragraph("<b>Share</b>", styles.table_header),
            Paragraph("<b>200 OK</b>", styles.table_header),
            Paragraph("<b>Issues</b>", styles.table_header),
            Paragraph("<b>Health</b>", styles.table_header),
        ]]
        for seg_name, seg_pages in sorted(seg_counts.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            ok200 = sum(1 for sp in seg_pages if (getattr(sp, "status_code", 0) or 0) == 200)
            iss_n = sum(issue_counts_by_page.get(sp.id, 0) for sp in seg_pages)
            share = round((len(seg_pages) / max(1, len(pages))) * 100.0, 1)
            denom = max(1, len(seg_pages))
            pen = 24.0 * (len(crit_pages_by_seg.get(seg_name, set())) / denom) + 8.0 * (len(warn_pages_by_seg.get(seg_name, set())) / denom)
            hs = round(max(0.0, min(100.0, 100.0 - pen)), 1)
            seg_rows.append([
                Paragraph(escape(seg_name), styles.table_cell_code),
                Paragraph(str(len(seg_pages)), styles.table_cell),
                Paragraph(f"{share}%", styles.table_cell),
                Paragraph(str(ok200), styles.table_cell),
                Paragraph(str(iss_n), styles.table_cell),
                Paragraph(f"{hs}%", styles.table_cell),
            ])
        tseg = Table(seg_rows, colWidths=[170.0, 60.0, 65.0, 65.0, 90.0, 90.0], repeatRows=1)
        tseg.setStyle(table_style)
        out.append(Spacer(1, 6))
        out.append(tseg)

    if nd["pairs"]:
        nd_rows: list[list[object]] = [[
            Paragraph("<b>Near-Dup URL A</b>", styles.table_header),
            Paragraph("<b>Near-Dup URL B</b>", styles.table_header),
            Paragraph("<b>Sim</b>", styles.table_header),
        ]]
        for pair in nd["pairs"][:20]:
            nd_rows.append([
                format_url_paragraph(pair["url_a"]),
                format_url_paragraph(pair["url_b"]),
                Paragraph(f"{pair['similarity_percent']}%", styles.table_cell),
            ])
        tnd = Table(nd_rows, colWidths=[245.0, 245.0, 50.0], repeatRows=1)
        tnd.setStyle(table_style)
        out.append(Spacer(1, 6))
        out.append(tnd)

    if sem["clusters"]:
        cl_rows: list[list[object]] = [[
            Paragraph("<b>Cluster</b>", styles.table_header),
            Paragraph("<b>Topic Label</b>", styles.table_header),
            Paragraph("<b>Pages</b>", styles.table_header),
            Paragraph("<b>Member URLs (Sample)</b>", styles.table_header),
        ]]
        for c in sem["clusters"][:12]:
            members = ", ".join(u for u in c["urls"][:3])
            cl_rows.append([
                Paragraph(f"#{c['cluster_id']}", styles.table_cell),
                Paragraph(escape(shape_bidi_text(c["topic_label"])), styles.table_cell),
                Paragraph(str(c["size"]), styles.table_cell),
                format_url_paragraph(members or "—"),
            ])
        tcl = Table(cl_rows, colWidths=[48.0, 175.0, 42.0, 275.0], repeatRows=1)
        tcl.setStyle(table_style)
        out.append(Spacer(1, 6))
        out.append(tcl)

    if spelling_samples:
        sp_rows: list[list[object]] = [[
            Paragraph("<b>Page URL</b>", styles.table_header),
            Paragraph("<b>Obs</b>", styles.table_header),
            Paragraph("<b>Sample Observation</b>", styles.table_header),
        ]]
        for u, cnt, msg in spelling_samples[:15]:
            sp_rows.append([
                format_url_paragraph(u),
                Paragraph(str(cnt), styles.table_cell),
                Paragraph(escape(shape_bidi_text(_safe_short(msg, 64))), styles.table_cell),
            ])
        tsp = Table(sp_rows, colWidths=[230.0, 40.0, 270.0], repeatRows=1)
        tsp.setStyle(table_style)
        out.append(Spacer(1, 6))
        out.append(tsp)

    # ------------------------------------------------------------------
    # Appendix L: Recommendation Classification & Approval Governance
    # ------------------------------------------------------------------
    out.append(Spacer(1, 10))
    out.append(Paragraph("<b>Appendix L: Finding Classification &amp; Approval Status</b>", styles.h2))
    out.append(
        Paragraph(
            "This report explicitly separates <b>confirmed automated findings</b> from "
            "<b>unapproved recommendations</b>. No suggested fix or strategic improvement "
            "is presented as an approved decision or completed website change.",
            styles.body,
        )
    )
    gov_rows: list[list[object]] = [
        [
            Paragraph("<b>Category</b>", styles.table_header),
            Paragraph("<b>Source / Basis</b>", styles.table_header),
            Paragraph("<b>Approval Status</b>", styles.table_header),
        ],
        [
            Paragraph("Confirmed Problems (94 diagnostic rules)", styles.table_cell),
            Paragraph("Measured directly from crawl database &amp; HTTP/HTML evidence", styles.table_cell),
            Paragraph("Detected fact (fix not yet applied)", styles.table_cell),
        ],
        [
            Paragraph("Suggested Fixes (P0–P3 Remediation Plan)", styles.table_cell),
            Paragraph("Technical guidance derived from detected issues", styles.table_cell),
            Paragraph("Not approved / approval not recorded", styles.table_cell),
        ],
        [
            Paragraph("Optional Improvements (AI Search / llms.txt, Headers)", styles.table_cell),
            Paragraph("Best-practice observations (0 score penalty)", styles.table_cell),
            Paragraph("Not approved / approval not recorded", styles.table_cell),
        ],
        [
            Paragraph("External / Unconnected Data (GA4, GSC, Backlinks, CrUX)", styles.table_cell),
            Paragraph("Not imported or connected for this run", styles.table_cell),
            Paragraph("Unavailable / requires user connection", styles.table_cell),
        ],
    ]
    tgov = Table(gov_rows, colWidths=[190.0, 200.0, 150.0], repeatRows=1)
    tgov.setStyle(table_style)
    out.append(tgov)

    # ------------------------------------------------------------------
    # Appendix M: Sitebulb-Parity Diagnostics (Persisted from Crawl Pipeline)
    # ------------------------------------------------------------------
    site_arts = list(getattr(data, "site_artifacts", []) or [])
    rend_art = next((a for a in site_arts if getattr(a, "artifact_type", "") == "rendering_info"), None)
    rend_parsed = getattr(rend_art, "parsed", None) if rend_art is not None else None
    sd = rend_parsed.get("site_diagnostics") if isinstance(rend_parsed, dict) and isinstance(rend_parsed.get("site_diagnostics"), dict) else {}
    parity = sd.get("sitebulb_parity") if isinstance(sd.get("sitebulb_parity"), dict) else None
    if parity:
        out.append(Spacer(1, 10))
        out.append(Paragraph("<b>Appendix M: Sitebulb-Parity Diagnostics (Live Crawl Artifact)</b>", styles.h2))
        ll = parity.get("link_locations") or {}
        perf = parity.get("performance") or {}
        ck = parity.get("cookies") or {}
        sec = parity.get("security_depth") or {}
        tech = parity.get("tech_stack") or []
        out.append(
            Paragraph(
                f"<b>Link Locations (seed):</b> nav={ll.get('nav',0)}, main={ll.get('main',0)}, "
                f"header={ll.get('header',0)}, aside={ll.get('aside',0)}, footer={ll.get('footer',0)}, unknown={ll.get('unknown',0)}.<br/>"
                f"<b>Performance (public DOM/headers):</b> DOM nodes={perf.get('dom_node_count',0)}, "
                f"render-blocking scripts={perf.get('render_blocking_scripts',0)}, "
                f"non-modern images={perf.get('images_non_modern_format',0)}, compressed={perf.get('compressed',False)}, "
                f"CrUX field CWV={perf.get('cwv_field_metrics','unavailable')}.<br/>"
                f"<b>Cookies &amp; Consent:</b> {ck.get('cookie_count',0)} Set-Cookie header(s), "
                f"banner detected={ck.get('consent_banner_detected',False)} <i>(technical observation only)</i>.<br/>"
                f"<b>Security Depth:</b> {sec.get('findings_count',0)} observation(s) "
                f"(external scripts missing SRI={len(sec.get('scripts_missing_sri',[]))}, "
                f"styles missing SRI={len(sec.get('styles_missing_sri',[]))}).",
                styles.body,
            )
        )
        if tech:
            t_rows: list[list[object]] = [[
                Paragraph("<b>Technology</b>", styles.table_header),
                Paragraph("<b>Category</b>", styles.table_header),
                Paragraph("<b>Confidence</b>", styles.table_header),
                Paragraph("<b>Evidence</b>", styles.table_header),
            ]]
            for item in tech[:20]:
                t_rows.append([
                    Paragraph(escape(str(item.get("name", ""))), styles.table_cell),
                    Paragraph(escape(str(item.get("category", ""))), styles.table_cell),
                    Paragraph(escape(str(item.get("confidence", ""))), styles.table_cell),
                    Paragraph(escape(str(item.get("evidence", ""))), styles.table_cell),
                ])
            tt = Table(t_rows, colWidths=[120.0, 120.0, 70.0, 230.0], repeatRows=1)
            tt.setStyle(table_style)
            out.append(Spacer(1, 6))
            out.append(tt)

    # ------------------------------------------------------------------
    # Appendix N: Complete Issue-to-URL Register (Zero Truncation)
    # ------------------------------------------------------------------
    issues_by_code = getattr(data, "issues_by_code", None) or {}
    pages_by_id = getattr(data, "pages_by_id", None) or {}
    if issues_by_code:
        from engine.reports.priority_policy import get_canonical_priority, get_heuristic_note

        out.append(Spacer(1, 10))
        out.append(Paragraph("<b>Appendix N: Complete Issue-to-URL Register (Zero Truncation)</b>", styles.h2))
        out.append(
            Paragraph(
                "Every confirmed finding code and <b>all</b> unique affected URLs are listed below. "
                "No URLs are hidden behind '+N additional URLs' or external exports. "
                "Heuristic thresholds (title/meta length, thin content) and accessibility observations "
                "are explicitly distinguished from indexing blockers.",
                styles.body_muted,
            )
        )
        def _chunk_urls_for_cells(urls: list[str], max_urls: int = 10, max_chars: int = 750) -> list[list[str]]:
            """Split URL lists into page-safe chunks so no ReportLab cell exceeds frame height."""
            if not urls:
                return [[]]
            chunks: list[list[str]] = []
            current: list[str] = []
            current_len = 0
            for u in urls:
                # Truncate any single pathological >600-char URL only if needed for ReportLab safety
                safe_u = u if len(u) <= 600 else (u[:597] + "...")
                add_len = len(safe_u) + (2 if current else 0)
                if current and (len(current) >= max_urls or (current_len + add_len) > max_chars):
                    chunks.append(current)
                    current = [safe_u]
                    current_len = len(safe_u)
                else:
                    current.append(safe_u)
                    current_len += add_len
            if current:
                chunks.append(current)
            return chunks

        reg_header = [
            Paragraph("<b>Code &amp; Priority</b>", styles.table_header),
            Paragraph("<b>Raw / Uniq</b>", styles.table_header),
            Paragraph("<b>Complete Affected URLs &amp; Heuristic Notes</b>", styles.table_header),
        ]
        # Build chunked tables (max 50 rows per Table) to avoid single-table
        # memory/layout explosions on large e-commerce audits (e.g. 7,000+ pages).
        reg_rows: list[list[object]] = [reg_header]
        max_rows_per_table = 50
        for code, iss_list in sorted(issues_by_code.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            if not iss_list:
                continue
            sev = str(getattr(iss_list[0], "severity", "info"))
            pspec = get_canonical_priority(code, sev)
            uniq_urls: list[str] = []
            seen_u: set[str] = set()
            for iss in iss_list:
                det_u = ""
                if isinstance(getattr(iss, "details", None), dict):
                    det_u = _first_non_empty_str(iss.details.get("url"))
                p_obj = pages_by_id.get(getattr(iss, "page_id", None))
                p_u = _first_non_empty_str(getattr(p_obj, "final_url", None)) or _first_non_empty_str(getattr(p_obj, "url", None)) if p_obj else ""
                final_u = det_u or p_u or "(site-level)"
                if final_u not in seen_u:
                    seen_u.add(final_u)
                    uniq_urls.append(final_u)
            note = get_heuristic_note(code)
            note_html = f"<br/><i>Note: {escape(note)}</i>" if note else ""
            chunks = _chunk_urls_for_cells(uniq_urls)
            total_chunks = len(chunks)
            for idx, chunk in enumerate(chunks, start=1):
                urls_html = ", ".join(escape(u) for u in chunk)
                if idx == 1:
                    code_html = f"<b>{escape(code)}</b><br/>{pspec.dev_priority} · {escape(sev.upper())}"
                    cnt_html = f"{len(iss_list)} / {len(uniq_urls)}"
                    body_html = f"{urls_html}{note_html}"
                else:
                    code_html = f"<b>{escape(code)}</b><br/><i>part {idx}/{total_chunks}</i>"
                    cnt_html = f"cont."
                    body_html = urls_html
                reg_rows.append([
                    Paragraph(code_html, styles.table_cell),
                    Paragraph(cnt_html, styles.table_cell),
                    Paragraph(body_html, styles.table_cell),
                ])
                if len(reg_rows) - 1 >= max_rows_per_table:
                    treg = Table(reg_rows, colWidths=[125.0, 55.0, 360.0], repeatRows=1)
                    treg.setStyle(table_style)
                    out.append(treg)
                    reg_rows = [reg_header]
        if len(reg_rows) > 1:
            treg = Table(reg_rows, colWidths=[125.0, 55.0, 360.0], repeatRows=1)
            treg.setStyle(table_style)
            out.append(treg)

    return out
