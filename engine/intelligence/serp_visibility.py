"""Phase 08 (SERP Intelligence), Phase 09 (Organic Visibility & Traffic Estimation),
Phase 10 (Competitor Intelligence), and Phase 11 (Keyword Gap & Opportunities).

Every metric strictly separates observed/imported data from local estimates and
marks unavailable external data explicitly as 'unavailable'.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from engine.intelligence.keywords import list_keywords
from engine.storage.repositories import AuditRunRepository, PageRepository

if TYPE_CHECKING:
    from engine.storage.database import DatabaseManager

# Transparent benchmark CTR curve used ONLY when both ranking position AND
# search volume are supplied from imported/verified sources.
_CTR_BENCHMARK: dict[int, float] = {
    1: 0.28, 2: 0.15, 3: 0.10, 4: 0.07, 5: 0.05,
    6: 0.04, 7: 0.03, 8: 0.025, 9: 0.02, 10: 0.018,
}


def _norm_domain(value: str) -> str:
    raw = (value or "").strip().lower()
    if "://" in raw:
        raw = urlsplit(raw).netloc.lower()
    raw = raw.split("/")[0].split(":")[0]
    return raw[4:] if raw.startswith("www.") else raw


def import_serp_snapshots(
    db: DatabaseManager,
    project_id: str,
    snapshots: list[dict[str, Any]],
    *,
    audit_run_id: str | None = None,
    source: str = "imported_serp",
) -> dict[str, Any]:
    """Persist externally observed/imported SERP snapshots (Phase 08)."""
    default_country = None
    default_language = None
    if audit_run_id:
        run = AuditRunRepository(db).get_audit_run_by_id(audit_run_id)
        if run is not None:
            cfg = run.config
            default_country = cfg.get("target_country") if isinstance(cfg, dict) else getattr(cfg, "target_country", None)
            default_language = cfg.get("target_language") if isinstance(cfg, dict) else getattr(cfg, "target_language", None)

    now_iso = datetime.now(timezone.utc).isoformat()
    inserted = 0
    with db.transaction() as conn:
        for snap in snapshots:
            kw = str(snap.get("keyword") or "").strip().lower()
            url = str(snap.get("url") or "").strip()
            pos = snap.get("position")
            if not kw or not url or pos is None:
                continue
            dom = _norm_domain(str(snap.get("domain") or url))
            conn.execute(
                """
                INSERT INTO serp_snapshots (
                    audit_run_id, project_id, keyword, country, language,
                    position, url, domain, title, description,
                    serp_features_json, source, observed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_run_id,
                    project_id,
                    kw,
                    snap.get("country") or default_country,
                    snap.get("language") or default_language,
                    int(pos),
                    url,
                    dom,
                    str(snap.get("title") or ""),
                    str(snap.get("description") or ""),
                    json.dumps(snap.get("serp_features") or [], ensure_ascii=False),
                    str(snap.get("source") or source),
                    str(snap.get("observed_at") or now_iso),
                ),
            )
            inserted += 1
    return {"project_id": project_id, "inserted_snapshots": inserted, "source": source}


def analyze_serp(
    db: DatabaseManager,
    project_id: str,
    target_domain: str,
    *,
    keyword: str | None = None,
) -> dict[str, Any]:
    """Analyze stored SERP snapshots, features, rankings, and competing domains."""
    target_norm = _norm_domain(target_domain)
    clauses = ["project_id = ?"]
    params: list[Any] = [project_id]
    if keyword and keyword.strip():
        clauses.append("keyword = ?")
        params.append(keyword.strip().lower())

    with db.get_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT keyword, country, language, position, url, domain,
                   title, description, serp_features_json, source, observed_at
            FROM serp_snapshots
            WHERE {" AND ".join(clauses)}
            ORDER BY keyword ASC, observed_at DESC, position ASC
            """,
            params,
        ).fetchall()

    if not rows:
        return {
            "project_id": project_id,
            "target_domain": target_norm,
            "availability_status": "unavailable",
            "note": (
                "No SERP snapshots stored yet. Configure an external SERP provider "
                "or import lawful SERP snapshot JSON/CSV data to enable ranking analysis."
            ),
            "tracked_keywords": 0,
            "target_rankings": [],
            "competing_domains": [],
            "serp_features": {},
            "items": [],
        }

    # Latest observation per (keyword, url)
    latest_by_kw: dict[str, list[dict[str, Any]]] = {}
    feature_counts: Counter[str] = Counter()
    domain_counts: Counter[str] = Counter()
    target_rankings: list[dict[str, Any]] = []
    for r in rows:
        feats = json.loads(r[8] or "[]")
        item = {
            "keyword": r[0], "country": r[1], "language": r[2], "position": r[3],
            "url": r[4], "domain": r[5], "title": r[6], "description": r[7],
            "serp_features": feats, "source": r[9], "observed_at": r[10],
        }
        latest_by_kw.setdefault(r[0], []).append(item)
        for f in feats:
            feature_counts[str(f)] += 1
        if r[5] != target_norm:
            domain_counts[r[5]] += 1
        else:
            target_rankings.append(item)

    return {
        "project_id": project_id,
        "target_domain": target_norm,
        "availability_status": "observed_or_imported",
        "tracked_keywords": len(latest_by_kw),
        "target_rankings_count": len(target_rankings),
        "target_rankings": target_rankings,
        "competing_domains": [
            {"domain": d, "appearances": c} for d, c in domain_counts.most_common(15)
        ],
        "serp_features": dict(feature_counts),
        "items": [it for grp in latest_by_kw.values() for it in grp][:200],
    }


def compute_organic_visibility(
    db: DatabaseManager,
    audit_run_id: str,
    target_domain: str,
) -> dict[str, Any]:
    """Phase 09: Estimate organic visibility & traffic ONLY from real ranking + volume inputs."""
    run = AuditRunRepository(db).get_audit_run_by_id(audit_run_id)
    if run is None:
        raise ValueError(f"Audit run '{audit_run_id}' not found.")

    kw_data = list_keywords(db, audit_run_id, limit=5000, offset=0)
    serp_data = analyze_serp(db, run.project_id, target_domain)

    volume_by_kw: dict[str, int] = {}
    intent_dist: Counter[str] = Counter()
    for it in kw_data["items"]:
        intent_dist[it["intent"]] += 1
        vol = it["metrics"].get("search_volume")
        if vol is not None:
            volume_by_kw[it["normalized_term"]] = int(vol)

    target_ranks = serp_data.get("target_rankings", [])
    dist = {"top_3": 0, "top_4_10": 0, "top_11_20": 0, "below_20": 0}
    estimated_monthly_traffic = 0.0
    matched_with_volume = 0
    page_vis: Counter[str] = Counter()

    for rk in target_ranks:
        pos = int(rk["position"])
        if pos <= 3:
            dist["top_3"] += 1
        elif pos <= 10:
            dist["top_4_10"] += 1
        elif pos <= 20:
            dist["top_11_20"] += 1
        else:
            dist["below_20"] += 1

        vol = volume_by_kw.get(rk["keyword"])
        if vol is not None and pos <= 10:
            ctr = _CTR_BENCHMARK.get(pos, 0.01)
            est = vol * ctr
            estimated_monthly_traffic += est
            page_vis[rk["url"]] += est
            matched_with_volume += 1

    has_traffic_estimate = matched_with_volume > 0
    return {
        "audit_run_id": audit_run_id,
        "target_domain": _norm_domain(target_domain),
        "tracked_keywords": kw_data["total"],
        "keywords_with_volume": len(volume_by_kw),
        "keywords_with_rankings": len(target_ranks),
        "ranking_distribution": dist,
        "intent_distribution": dict(intent_dist),
        "estimated_monthly_traffic": round(estimated_monthly_traffic, 1) if has_traffic_estimate else None,
        "traffic_availability_status": "local_estimate" if has_traffic_estimate else "unavailable",
        "top_pages_by_estimated_traffic": [
            {"url": u, "estimated_traffic": round(v, 1)} for u, v in page_vis.most_common(15)
        ],
        "assumptions": (
            "Estimated monthly traffic uses a transparent benchmark CTR curve "
            "(pos 1=28%, pos 2=15%, pos 3=10%, ..., pos 10=1.8%) applied ONLY to "
            "keywords with both observed/imported ranking position AND search volume. "
            "Never represents actual Google Analytics traffic."
        ),
    }


def add_competitor(
    db: DatabaseManager,
    project_id: str,
    domain: str,
    *,
    audit_run_id: str | None = None,
    source: str = "manual",
) -> dict[str, Any]:
    """Register a competitor domain for a project (Phase 10)."""
    norm = _norm_domain(domain)
    if not norm:
        raise ValueError("Competitor domain cannot be empty.")
    now_iso = datetime.now(timezone.utc).isoformat()
    with db.transaction() as conn:
        conn.execute(
            """
            INSERT INTO competitors (project_id, domain, audit_run_id, source, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(project_id, domain) DO UPDATE SET
                audit_run_id=COALESCE(excluded.audit_run_id, competitors.audit_run_id)
            """,
            (project_id, norm, audit_run_id, source, now_iso),
        )
    return {"project_id": project_id, "domain": norm, "audit_run_id": audit_run_id, "source": source}


def list_competitors(db: DatabaseManager, project_id: str) -> list[dict[str, Any]]:
    """List registered competitor domains for a project."""
    with db.get_connection() as conn:
        rows = conn.execute(
            "SELECT id, domain, audit_run_id, source, created_at FROM competitors WHERE project_id = ? ORDER BY domain ASC",
            (project_id,),
        ).fetchall()
    return [
        {"id": r[0], "domain": r[1], "audit_run_id": r[2], "source": r[3], "created_at": r[4]}
        for r in rows
    ]


def analyze_competitors(
    db: DatabaseManager,
    project_id: str,
    target_audit_run_id: str,
) -> dict[str, Any]:
    """Phase 10: Compare target audit with registered competitors (where crawl/SERP data exists)."""
    competitors = list_competitors(db, project_id)
    target_kw = {it["normalized_term"] for it in list_keywords(db, target_audit_run_id, limit=5000)["items"]}
    target_pages = len(PageRepository(db).list_pages(target_audit_run_id))

    comparisons: list[dict[str, Any]] = []
    for comp in competitors:
        comp_run_id = comp.get("audit_run_id")
        if comp_run_id:
            comp_kw = {it["normalized_term"] for it in list_keywords(db, comp_run_id, limit=5000)["items"]}
            comp_pages = len(PageRepository(db).list_pages(comp_run_id))
            overlap = sorted(target_kw & comp_kw)
            missing = sorted(comp_kw - target_kw)
            comparisons.append({
                "domain": comp["domain"],
                "data_status": "crawled_comparison",
                "pages_crawled": comp_pages,
                "target_pages_crawled": target_pages,
                "shared_keywords_count": len(overlap),
                "missing_keywords_count": len(missing),
                "shared_keywords_sample": overlap[:20],
                "missing_keywords_sample": missing[:20],
            })
        else:
            comparisons.append({
                "domain": comp["domain"],
                "data_status": "registered_only",
                "note": "Run a crawl for this competitor domain or import SERP data for overlap analysis.",
                "shared_keywords_count": 0,
                "missing_keywords_count": 0,
            })

    return {
        "project_id": project_id,
        "target_audit_run_id": target_audit_run_id,
        "competitors_count": len(competitors),
        "comparisons": comparisons,
    }


def analyze_keyword_gap(
    db: DatabaseManager,
    project_id: str,
    target_audit_run_id: str,
) -> dict[str, Any]:
    """Phase 11: Identify missing, weak, cannibalized, and competitor-gap keyword opportunities."""
    target_items = list_keywords(db, target_audit_run_id, limit=5000)["items"]
    target_by_term = {it["normalized_term"]: it for it in target_items}
    comp_analysis = analyze_competitors(db, project_id, target_audit_run_id)

    opportunities: list[dict[str, Any]] = []

    # 1. Competitor gap (missing on target)
    for comp in comp_analysis["comparisons"]:
        for term in comp.get("missing_keywords_sample", []):
            opportunities.append({
                "keyword": term,
                "type": "competitor_gap_missing",
                "priority": "high",
                "evidence": f"Present on competitor '{comp['domain']}', missing on target site.",
                "recommended_action": "Create a dedicated landing page or expand an existing topical page.",
                "affected_urls": [],
            })

    # 2. Cannibalized target keywords
    for it in target_items:
        if it["is_cannibalized"]:
            opportunities.append({
                "keyword": it["term"],
                "type": "cannibalization",
                "priority": "high",
                "evidence": f"Multiple pages ({it['page_count']}) compete for '{it['term']}'.",
                "recommended_action": "Consolidate intent into one primary URL, update titles/H1s, and link internally.",
                "affected_urls": it["page_urls"][:10],
            })
        elif it["origin"] == "opportunity_suggested" and it["page_count"] == 0:
            opportunities.append({
                "keyword": it["term"],
                "type": "missing_seed_coverage",
                "priority": "medium",
                "evidence": "User-supplied seed keyword was not found in any crawled HTML page.",
                "recommended_action": "Add targeted content and internal links covering this topic.",
                "affected_urls": [],
            })
        elif it["page_count"] == 1 and "title" not in it["source_fields"] and "h1" not in it["source_fields"]:
            opportunities.append({
                "keyword": it["term"],
                "type": "weak_coverage",
                "priority": "low",
                "evidence": f"Mentioned on 1 page but absent from both title and H1 tags (score {it['relevance_score']}).",
                "recommended_action": "Evaluate adding this phrase naturally to the target page's title, H1, or subheadings.",
                "affected_urls": it["page_urls"][:5],
            })

    return {
        "project_id": project_id,
        "target_audit_run_id": target_audit_run_id,
        "total_opportunities": len(opportunities),
        "by_type": dict(Counter(o["type"] for o in opportunities)),
        "opportunities": opportunities[:200],
    }
