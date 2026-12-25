"""Export crawl comparison results to JSON, CSV, or PDF."""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from engine.storage.paths import DEFAULT_EXPORTS_DIR


def _default_output_path(comparison: dict[str, Any], fmt: str) -> Path:
    out_dir = Path(DEFAULT_EXPORTS_DIR) / "comparisons"
    out_dir.mkdir(parents=True, exist_ok=True)
    domain = str(comparison.get("domain") or "site").replace(".", "_")
    prev_short = str(comparison["previous_run"]["id"])[:8]
    curr_short = str(comparison["current_run"]["id"])[:8]
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return out_dir / f"seo_compare_{domain}_{prev_short}_vs_{curr_short}_{ts}.{fmt}"


def export_comparison(
    comparison: dict[str, Any],
    fmt: str,
    output_path: str | Path | None = None,
) -> Path:
    """Write a crawl comparison dictionary to JSON, CSV, or PDF and return the output Path."""
    norm_fmt = (fmt or "").strip().lower()
    if norm_fmt not in ("json", "csv", "pdf"):
        raise ValueError(f"Unsupported comparison export format '{fmt}'. Expected json, csv, or pdf.")

    dest = Path(output_path) if output_path else _default_output_path(comparison, norm_fmt)
    dest.parent.mkdir(parents=True, exist_ok=True)

    if norm_fmt == "json":
        dest.write_text(json.dumps(comparison, indent=2, ensure_ascii=False), encoding="utf-8")
        return dest

    if norm_fmt == "csv":
        with dest.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow([
                "record_type",
                "change_type",
                "classification",
                "is_uncertain",
                "validation_status",
                "url",
                "previous_url",
                "current_url",
                "code_or_fields",
                "rule_threshold",
                "severity",
                "previous_value",
                "current_value",
                "explanation",
                "certainty_reason",
            ])
            cmp_info = comparison.get("comparability") or {}
            writer.writerow([
                "meta",
                cmp_info.get("status", "unknown"),
                "COMPARABLE" if cmp_info.get("is_fully_comparable") else "NOT_FULLY_COMPARABLE",
                "false" if cmp_info.get("is_fully_comparable") else "true",
                "meta",
                comparison.get("domain", ""),
                "",
                "",
                "",
                "",
                "",
                cmp_info.get("previous_mode", ""),
                cmp_info.get("current_mode", ""),
                " | ".join(cmp_info.get("reasons") or []),
                "Page CHANGED does not automatically mean an SEO issue was FIXED.",
            ])
            for p in comparison.get("pages", []):
                prev = p.get("previous") or {}
                curr = p.get("current") or {}
                writer.writerow([
                    "page",
                    p.get("change_type", ""),
                    p.get("change_type", "").upper(),
                    "false",
                    "page_diff",
                    p.get("url", ""),
                    prev.get("url", ""),
                    curr.get("url", ""),
                    ", ".join(p.get("changed_fields") or []),
                    "",
                    "",
                    f"status={prev.get('status_code', '')} words={prev.get('word_count', '')} title={prev.get('title', '')}",
                    f"status={curr.get('status_code', '')} words={curr.get('word_count', '')} title={curr.get('title', '')}",
                    f"word_delta={p.get('word_count_delta', 0)}",
                    "CHANGED reflects extraction/field differences and does not mean an SEO issue was resolved.",
                ])
            for iss in comparison.get("issues", []):
                writer.writerow([
                    "issue",
                    iss.get("change_type", ""),
                    iss.get("classification", iss.get("change_type", "").upper()),
                    "true" if iss.get("is_uncertain") else "false",
                    iss.get("validation_status", "unverified"),
                    iss.get("url", ""),
                    iss.get("previous_url", ""),
                    iss.get("current_url", ""),
                    iss.get("code", ""),
                    iss.get("rule_threshold", ""),
                    iss.get("severity", ""),
                    iss.get("previous_value", iss.get("previous_evidence", "")),
                    iss.get("current_value", iss.get("current_evidence", "")),
                    iss.get("explanation", ""),
                    iss.get("certainty_reason", ""),
                ])
        return dest

    # PDF export
    styles = getSampleStyleSheet()
    h_title = ParagraphStyle("CmpTitle", parent=styles["Title"], textColor=colors.HexColor("#0f172a"), fontSize=18, spaceAfter=6)
    h2 = ParagraphStyle("CmpH2", parent=styles["Heading2"], textColor=colors.HexColor("#1e3a8a"), fontSize=12, spaceBefore=12, spaceAfter=4)
    warn_style = ParagraphStyle(
        "CmpWarn",
        parent=styles["Normal"],
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#92400e"),
        backColor=colors.HexColor("#fef3c7"),
        borderColor=colors.HexColor("#f59e0b"),
        borderWidth=0.75,
        borderPadding=6,
        spaceBefore=6,
        spaceAfter=6,
    )
    cell = ParagraphStyle("CmpCell", parent=styles["Normal"], fontSize=7.2, leading=9.2)
    hdr = ParagraphStyle("CmpHdr", parent=styles["Normal"], fontSize=7.5, leading=9.5, textColor=colors.white)

    prev_r = comparison["previous_run"]
    curr_r = comparison["current_run"]
    hs = comparison["health_score"]
    sm = comparison["summary"]
    cmp_info = comparison.get("comparability") or {}
    delta_pts = hs.get("delta_points")
    delta_str = f"{delta_pts:+.1f} pts" if delta_pts is not None else "N/A"
    dir_label = (
        str(hs.get("direction", ""))
        if hs.get("is_comparable", True)
        else "NOT DIRECTLY COMPARABLE"
    )

    story: list[Any] = [
        Paragraph(f"SEO TOP AUDIT — Crawl Comparison Report ({escape(str(comparison.get('domain', '')))})", h_title),
        Paragraph(
            f"<b>Previous Crawl:</b> {escape(prev_r['id'][:8])} ({escape(str(prev_r['started_at'])[:19])}, {escape(prev_r['crawl_mode'])}, {prev_r['pages_crawled']} pages)<br/>"
            f"<b>Current Crawl:</b> {escape(curr_r['id'][:8])} ({escape(str(curr_r['started_at'])[:19])}, {escape(curr_r['crawl_mode'])}, {curr_r['pages_crawled']} pages)<br/>"
            f"<b>Comparability Status:</b> {escape(str(cmp_info.get('status', 'unknown')).upper())}<br/>"
            f"<b>Health Score:</b> {hs.get('previous')} → {hs.get('current')} (<b>{delta_str}</b>, {escape(dir_label)})",
            styles["Normal"],
        ),
    ]

    if not cmp_info.get("is_fully_comparable", True):
        reasons_html = "<br/>• ".join(escape(r) for r in (cmp_info.get("reasons") or []))
        story.append(Paragraph(
            f"<b>Comparability Warning:</b> Do not treat cross-mode or unverified-ruleset differences "
            f"as confirmed SEO improvements or regressions.<br/>• {reasons_html}",
            warn_style,
        ))
    else:
        story.append(Spacer(1, 8))

    story.append(Paragraph("Summary Metrics", h2))
    summary_table = Table(
        [
            [Paragraph("<b>Page Metric</b>", hdr), Paragraph("<b>Count</b>", hdr), Paragraph("<b>Issue Metric</b>", hdr), Paragraph("<b>Count</b>", hdr)],
            ["New Pages", sm["new_pages"], "Verified Fixed Issues", sm.get("verified_fixed_issues", sm.get("confirmed_fixed_issues", 0))],
            ["Removed Pages", sm["removed_pages"], "Possibly Fixed Issues (Uncertain)", sm.get("possibly_fixed_issues", 0)],
            ["Changed Pages (incl. extraction diffs)", sm["changed_pages"], "Confirmed New Issues", sm.get("confirmed_new_issues", 0)],
            ["Unchanged Pages", sm["unchanged_pages"], "Possibly New Issues (Uncertain)", sm.get("possibly_new_issues", 0)],
            ["Total Compared Pages", sm["total_compared_pages"], "Persistent Issues", sm["persistent_issues"]],
        ],
        colWidths=[195, 75, 195, 75],
    )
    summary_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("FONTSIZE", (0, 1), (-1, -1), 8.5),
    ]))
    story.append(summary_table)

    # Verified / Confirmed Issue Changes
    confirmed_issues = [i for i in comparison.get("issues", []) if i.get("classification") in ("NEW", "VERIFIED_FIXED")]
    story.append(Paragraph(f"Verified Issue Changes ({len(confirmed_issues)} total; showing up to 40)", h2))
    if not confirmed_issues:
        story.append(Paragraph("No confirmed new or fixed issues (see Uncertain Changes below if comparability is limited).", styles["Normal"]))
    else:
        i_rows = [[Paragraph("<b>Classification</b>", hdr), Paragraph("<b>Severity</b>", hdr), Paragraph("<b>Rule</b>", hdr), Paragraph("<b>URL</b>", hdr)]]
        for iss in confirmed_issues[:40]:
            i_rows.append([
                Paragraph(escape(iss.get("classification", "")), cell),
                Paragraph(escape(iss["severity"].upper()), cell),
                Paragraph(escape(iss["code"]), cell),
                Paragraph(escape(iss["url"]), cell),
            ])
        it = Table(i_rows, colWidths=[82, 54, 144, 260], repeatRows=1)
        it.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ]))
        story.append(it)

    # Uncertain Issue Changes
    uncertain_issues = [i for i in comparison.get("issues", []) if i.get("classification") in ("POSSIBLY_NEW", "POSSIBLY_FIXED")]
    story.append(Paragraph(f"Uncertain Issue Changes — Possibly Fixed / Possibly New ({len(uncertain_issues)} total; showing up to 40)", h2))
    if not uncertain_issues:
        story.append(Paragraph("No uncertain issue changes detected.", styles["Normal"]))
    else:
        u_rows = [[Paragraph("<b>Classification</b>", hdr), Paragraph("<b>Rule</b>", hdr), Paragraph("<b>URL</b>", hdr), Paragraph("<b>Reason for Uncertainty</b>", hdr)]]
        for iss in uncertain_issues[:40]:
            u_rows.append([
                Paragraph(escape(iss.get("classification", "")), cell),
                Paragraph(escape(iss["code"]), cell),
                Paragraph(escape(iss["url"]), cell),
                Paragraph(escape(iss.get("certainty_reason", "")), cell),
            ])
        ut = Table(u_rows, colWidths=[78, 118, 150, 194], repeatRows=1)
        ut.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#92400e")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#fffbeb")]),
        ]))
        story.append(ut)

    # Changed pages
    changed_p = [p for p in comparison.get("pages", []) if p.get("change_type") != "unchanged"]
    story.append(Paragraph(f"Page-Level Changes ({len(changed_p)} total; showing up to 40)", h2))
    story.append(Paragraph(
        "<i>Note: Page CHANGED reflects any extracted field difference (e.g., JS-injected cookie banner text or schema) and does not automatically mean an SEO issue was FIXED.</i>",
        cell,
    ))
    story.append(Spacer(1, 4))
    if not changed_p:
        story.append(Paragraph("All matched pages are unchanged.", styles["Normal"]))
    else:
        p_rows = [[Paragraph("<b>Change</b>", hdr), Paragraph("<b>URL</b>", hdr), Paragraph("<b>Changed Fields</b>", hdr), Paragraph("<b>Word Δ</b>", hdr)]]
        for p in changed_p[:40]:
            p_rows.append([
                Paragraph(escape(p["change_type"].upper()), cell),
                Paragraph(escape(p["url"]), cell),
                Paragraph(escape(", ".join(p.get("changed_fields") or []) or "—"), cell),
                Paragraph(f"{p.get('word_count_delta', 0):+d}", cell),
            ])
        pt = Table(p_rows, colWidths=[58, 250, 172, 60], repeatRows=1)
        pt.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ]))
        story.append(pt)

    doc = SimpleDocTemplate(str(dest), pagesize=letter, leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36)
    doc.build(story)
    return dest
