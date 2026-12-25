"""Phase 12 (Backlink Intelligence), Phase 13 (SEO Strategy Engine),
Phase 14 (Page & Content Optimization), and optional local Ollama AI adapter.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from engine.intelligence.keywords import list_keywords
from engine.intelligence.serp_visibility import analyze_keyword_gap
from engine.reports.data_loader import ReportDataLoader
from engine.storage.repositories import (
    LinkRepository,
    PageRepository,
    PageSeoMetadataRepository,
)

if TYPE_CHECKING:
    from engine.storage.database import DatabaseManager


def _domain_of(url: str) -> str:
    net = urlsplit((url or "").strip()).netloc.lower()
    return net[4:] if net.startswith("www.") else net


# ---------------------------------------------------------------------------
# Phase 12 — Backlink Intelligence (external datasets ONLY)
# ---------------------------------------------------------------------------

def import_backlinks(
    db: DatabaseManager,
    project_id: str,
    records: list[dict[str, Any]],
    *,
    source: str = "imported_dataset",
) -> dict[str, Any]:
    """Import external backlink dataset (never confused with internal crawl links)."""
    now_iso = datetime.now(timezone.utc).isoformat()
    imported = 0
    with db.transaction() as conn:
        for rec in records:
            src = str(rec.get("source_url") or "").strip()
            tgt = str(rec.get("target_url") or "").strip()
            if not src or not tgt:
                continue
            src_dom = _domain_of(src) or str(rec.get("source_domain") or "").lower()
            conn.execute(
                """
                INSERT INTO backlinks (
                    project_id, source_url, source_domain, target_url, anchor_text,
                    is_nofollow, link_status, link_type, source, first_seen, last_seen, is_lost
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id, source_url, target_url) DO UPDATE SET
                    anchor_text=excluded.anchor_text,
                    is_nofollow=excluded.is_nofollow,
                    link_status=excluded.link_status,
                    last_seen=excluded.last_seen,
                    is_lost=excluded.is_lost
                """,
                (
                    project_id,
                    src,
                    src_dom,
                    tgt,
                    str(rec.get("anchor_text") or ""),
                    1 if rec.get("is_nofollow") else 0,
                    str(rec.get("link_status") or "unknown"),
                    str(rec.get("link_type") or "text"),
                    str(rec.get("source") or source),
                    str(rec.get("first_seen") or now_iso),
                    str(rec.get("last_seen") or now_iso),
                    1 if rec.get("is_lost") else 0,
                ),
            )
            imported += 1
    return {"project_id": project_id, "imported_backlinks": imported, "source": source}


def analyze_backlinks(db: DatabaseManager, project_id: str) -> dict[str, Any]:
    """Summarize stored external backlink datasets with honest completeness warnings."""
    with db.get_connection() as conn:
        rows = conn.execute(
            """
            SELECT source_url, source_domain, target_url, anchor_text,
                   is_nofollow, link_status, link_type, source, first_seen, last_seen, is_lost
            FROM backlinks
            WHERE project_id = ?
            ORDER BY last_seen DESC
            """,
            (project_id,),
        ).fetchall()

    if not rows:
        return {
            "project_id": project_id,
            "availability_status": "unavailable",
            "note": (
                "No external backlink dataset imported. A local website crawl cannot "
                "discover a domain's complete external backlink profile, and internal "
                "links are never counted as backlinks."
            ),
            "total_backlinks": 0,
            "active_backlinks": 0,
            "lost_backlinks": 0,
            "referring_domains_count": 0,
            "follow_count": 0,
            "nofollow_count": 0,
            "top_referring_domains": [],
            "top_anchors": [],
            "suspicious_patterns": [],
        }

    ref_domains: Counter[str] = Counter()
    anchors: Counter[str] = Counter()
    follow = nofollow = lost = active = 0
    for r in rows:
        if r[10]:
            lost += 1
        else:
            active += 1
        if r[4]:
            nofollow += 1
        else:
            follow += 1
        if r[1]:
            ref_domains[r[1]] += 1
        if r[3] and r[3].strip():
            anchors[r[3].strip().lower()] += 1

    suspicious: list[str] = []
    if active >= 10 and anchors:
        top_anchor, top_cnt = anchors.most_common(1)[0]
        if (top_cnt / active) > 0.6:
            suspicious.append(
                f"High exact-anchor concentration: '{top_anchor}' accounts for {top_cnt}/{active} active backlinks."
            )
    if ref_domains and active >= 10:
        top_dom, dom_cnt = ref_domains.most_common(1)[0]
        if (dom_cnt / active) > 0.5:
            suspicious.append(
                f"Single-domain concentration: '{top_dom}' supplies {dom_cnt}/{active} active backlinks."
            )

    return {
        "project_id": project_id,
        "availability_status": "imported_dataset",
        "completeness_warning": "Derived strictly from imported/provider dataset — not guaranteed exhaustive.",
        "total_backlinks": len(rows),
        "active_backlinks": active,
        "lost_backlinks": lost,
        "referring_domains_count": len(ref_domains),
        "follow_count": follow,
        "nofollow_count": nofollow,
        "top_referring_domains": [{"domain": d, "links": c} for d, c in ref_domains.most_common(15)],
        "top_anchors": [{"anchor": a, "count": c} for a, c in anchors.most_common(15)],
        "suspicious_patterns": suspicious,
    }


# ---------------------------------------------------------------------------
# Phase 13 — SEO Strategy Engine (traceable to real findings)
# ---------------------------------------------------------------------------

def build_seo_strategy(db: DatabaseManager, audit_run_id: str) -> dict[str, Any]:
    """Generate prioritized, evidence-traceable short/medium/long-term SEO action plans."""
    data = ReportDataLoader.load(db, audit_run_id)
    gap = analyze_keyword_gap(db, data.audit_run.project_id, audit_run_id)

    actions: list[dict[str, Any]] = []

    # Technical SEO actions grouped by rule code
    for code, issues in sorted(
        data.issues_by_code.items(),
        key=lambda kv: (
            0 if any(i.severity == "critical" for i in kv[1]) else 1 if any(i.severity == "warning" for i in kv[1]) else 2,
            -len(kv[1]),
        ),
    ):
        if not issues:
            continue
        sev = "critical" if any(i.severity == "critical" for i in issues) else "warning" if any(i.severity == "warning" for i in issues) else "info"
        if sev == "info" and len(actions) >= 12:
            continue
        horizon = "short_term" if sev == "critical" else "medium_term" if sev == "warning" else "long_term"
        urls = sorted({
            str(i.details.get("url"))
            for i in issues
            if isinstance(i.details, dict) and i.details.get("url")
        })[:15]
        actions.append({
            "horizon": horizon,
            "priority": "P0" if sev == "critical" else "P1" if sev == "warning" else "P2",
            "category": issues[0].category,
            "finding": f"{code} ({len(issues)} occurrence(s))",
            "evidence": issues[0].message,
            "affected_urls": urls,
            "severity_or_opportunity": sev,
            "expected_impact": "High" if sev == "critical" else "Medium" if sev == "warning" else "Low",
            "difficulty": "Medium",
            "instructions": f"Review and resolve all {len(issues)} occurrence(s) of '{code}', starting with highest-depth/traffic templates.",
            "verification": "Re-run the SEO audit and confirm this finding transitions to CONFIRMED_FIXED in Crawl Comparison.",
        })

    # Keyword & Content opportunities from Phase 11
    for opp in gap["opportunities"][:15]:
        horizon = "medium_term" if opp["priority"] == "high" else "long_term"
        actions.append({
            "horizon": horizon,
            "priority": "P1" if opp["priority"] == "high" else "P2",
            "category": "content_keywords",
            "finding": f"{opp['type']}: {opp['keyword']}",
            "evidence": opp["evidence"],
            "affected_urls": opp["affected_urls"],
            "severity_or_opportunity": opp["priority"],
            "expected_impact": "High" if opp["priority"] == "high" else "Medium",
            "difficulty": "Medium",
            "instructions": opp["recommended_action"],
            "verification": "Re-run crawl and keyword discovery to verify coverage and resolution of cannibalization.",
        })

    return {
        "audit_run_id": audit_run_id,
        "domain": data.domain,
        "health_score": data.health_score,
        "total_actions": len(actions),
        "short_term_count": sum(1 for a in actions if a["horizon"] == "short_term"),
        "medium_term_count": sum(1 for a in actions if a["horizon"] == "medium_term"),
        "long_term_count": sum(1 for a in actions if a["horizon"] == "long_term"),
        "actions": actions,
    }


# ---------------------------------------------------------------------------
# Phase 14 — Page & Content Optimization (with optional local Ollama AI)
# ---------------------------------------------------------------------------

def _count_syllables(word: str) -> int:
    w = re.sub(r"[^a-z]", "", word.lower())
    if len(w) <= 3:
        return 1
    groups = re.findall(r"[aeiouy]+", w)
    cnt = len(groups)
    if w.endswith("e") and cnt > 1:
        cnt -= 1
    return max(1, cnt)


def _compute_readability(text: str) -> dict[str, Any]:
    """Use optional textstat if installed, else stdlib Flesch Reading Ease estimate."""
    clean = (text or "").strip()
    if not clean:
        return {"flesch_reading_ease": None, "method": "unavailable"}
    try:
        import textstat  # type: ignore[import-not-found]
        return {
            "flesch_reading_ease": round(float(textstat.flesch_reading_ease(clean)), 1),
            "method": "textstat",
        }
    except Exception:
        words = re.findall(r"[A-Za-zÀ-ÿ]+", clean)
        sentences = max(1, len(re.findall(r"[.!?]+", clean)))
        if not words:
            return {"flesch_reading_ease": None, "method": "unavailable"}
        syllables = sum(_count_syllables(w) for w in words)
        fre = 206.835 - 1.015 * (len(words) / sentences) - 84.6 * (syllables / len(words))
        return {"flesch_reading_ease": round(max(0.0, min(100.0, fre)), 1), "method": "stdlib_flesch_estimate"}


def optimize_page_content(
    db: DatabaseManager,
    audit_run_id: str,
    page_id: int,
    *,
    target_keyword: str | None = None,
) -> dict[str, Any]:
    """Return URL-specific page & content optimization report without modifying crawled data."""
    pages = {p.id: p for p in PageRepository(db).list_pages(audit_run_id) if p.id is not None}
    page = pages.get(page_id)
    if page is None:
        raise ValueError(f"Page {page_id} not found in audit run '{audit_run_id}'.")

    meta = PageSeoMetadataRepository(db).get_metadata_by_page_id(page_id)
    links = LinkRepository(db).get_links_for_audit(audit_run_id)
    incoming = [lk for lk in links if lk.is_internal and (lk.target_page_id == page_id or lk.url == page.url)]
    outgoing = [lk for lk in links if lk.is_internal and lk.source_page_id == page_id]

    title = (meta.title or "") if meta else ""
    desc = (meta.meta_description or "") if meta else ""
    h1s = [h.get("text", "") for h in (meta.headings or []) if isinstance(h, dict) and h.get("level") == 1] if meta else []
    body = (meta.text_content or meta.text_sample or "") if meta else ""
    word_count = int(meta.word_count) if meta else 0

    recs: list[str] = []
    if not title:
        recs.append("Add a descriptive <title> tag (30–60 characters) targeting the page's primary topic.")
    elif len(title) < 30 or len(title) > 65:
        recs.append(f"Adjust <title> length (currently {len(title)} chars; aim for 30–60 chars to reduce SERP truncation).")
    if not desc:
        recs.append("Add a compelling meta description (120–160 characters) summarizing the page value.")
    elif len(desc) < 70 or len(desc) > 165:
        recs.append(f"Refine meta description length (currently {len(desc)} chars; aim for 120–160 chars).")
    if len(h1s) == 0:
        recs.append("Add a single clear H1 heading matching the primary user intent.")
    elif len(h1s) > 1:
        recs.append(f"Consolidate {len(h1s)} H1 headings into one primary H1 and use H2/H3 for subsections.")
    if word_count < 300:
        recs.append(f"Content is thin ({word_count} words); expand with helpful, original details answering user questions.")
    if meta and meta.images_missing_alt_count > 0:
        recs.append(f"Add descriptive alt text to {meta.images_missing_alt_count} image(s) missing alt attributes.")
    if len(incoming) == 0:
        recs.append("Page has 0 internal incoming links (potential orphan); link to it from relevant navigation or hubs.")

    kw_check: dict[str, Any] | None = None
    if target_keyword and target_keyword.strip():
        tk = target_keyword.strip().lower()
        kw_check = {
            "target_keyword": tk,
            "in_title": tk in title.lower(),
            "in_meta_description": tk in desc.lower(),
            "in_h1": any(tk in h.lower() for h in h1s),
            "in_url": tk.replace(" ", "-") in page.url.lower() or tk in page.url.lower(),
            "in_body": tk in body.lower(),
        }
        for label, present in [("title", kw_check["in_title"]), ("H1", kw_check["in_h1"]), ("meta description", kw_check["in_meta_description"])]:
            if not present:
                recs.append(f"Consider naturally including target keyword '{target_keyword.strip()}' in the {label}.")

    readability = _compute_readability(body[:5000])
    return {
        "audit_run_id": audit_run_id,
        "page_id": page_id,
        "url": page.url,
        "existing_content": {
            "title": title,
            "title_length": len(title),
            "meta_description": desc,
            "meta_description_length": len(desc),
            "h1_headings": h1s,
            "word_count": word_count,
            "incoming_internal_links": len(incoming),
            "outgoing_internal_links": len(outgoing),
            "canonical_url": meta.canonical_url if meta else None,
            "structured_data_count": len(meta.structured_data) if meta and meta.structured_data else 0,
            "images_count": meta.images_count if meta else 0,
            "images_missing_alt_count": meta.images_missing_alt_count if meta else 0,
            "readability": readability,
        },
        "target_keyword_coverage": kw_check,
        "recommendations": recs,
        "note": "Original crawled content is never modified. Suggestions are generated locally.",
    }


def check_ollama_status(base_url: str = "http://localhost:11434", timeout: float = 2.0) -> dict[str, Any]:
    """Check whether an optional local Ollama instance is reachable."""
    try:
        req = urllib.request.Request(f"{base_url.rstrip('/')}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        models = [m.get("name", "") for m in payload.get("models", []) if isinstance(m, dict)]
        return {"available": True, "base_url": base_url, "models": models}
    except Exception as exc:
        return {"available": False, "base_url": base_url, "models": [], "error": str(exc)}


def suggest_with_ollama(
    prompt: str,
    *,
    model: str = "llama3.2",
    base_url: str = "http://localhost:11434",
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Optional local AI suggestion via Ollama REST API (never mandatory)."""
    status = check_ollama_status(base_url=base_url)
    if not status["available"]:
        return {"available": False, "suggestion": None, "error": "Local Ollama service is not running."}
    payload = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return {
            "available": True,
            "model": model,
            "suggestion": data.get("message", {}).get("content", ""),
            "note": "Generated locally by Ollama. Review carefully before publishing.",
        }
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        return {"available": False, "suggestion": None, "error": str(exc)}
