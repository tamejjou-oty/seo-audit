"""Looker Studio / Data Studio flattened CSV & JSON exporter."""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from engine.storage.paths import DEFAULT_EXPORTS_DIR
from engine.storage.repositories import (
    AuditRunRepository,
    IssueRepository,
    PageRepository,
    PageSeoMetadataRepository,
)

if TYPE_CHECKING:
    from engine.storage.database import DatabaseManager


def export_looker_dataset(
    db: DatabaseManager,
    audit_run_id: str,
    *,
    fmt: str = "csv",
    output_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Export a flattened, Looker Studio-ready crawl report (CSV or JSON)."""
    run_repo = AuditRunRepository(db)
    run = run_repo.get_audit_run_by_id(audit_run_id, include_discovered_urls=False)
    if run is None:
        raise ValueError(f"Audit run '{audit_run_id}' not found.")

    page_repo = PageRepository(db)
    meta_repo = PageSeoMetadataRepository(db)
    issue_repo = IssueRepository(db)

    pages = page_repo.list_pages(audit_run_id, limit=200_000, offset=0)
    meta_by_page = {m.page_id: m for m in meta_repo.list_metadata_for_audit(audit_run_id)}
    issues = issue_repo.list_issues_for_audit(audit_run_id, limit=200_000, offset=0)

    crit_by_page: dict[str, int] = {}
    warn_by_page: dict[str, int] = {}
    info_by_page: dict[str, int] = {}
    for iss in issues:
        pid = getattr(iss, "page_id", None)
        if not pid:
            continue
        sev = str(getattr(iss, "severity", "")).lower()
        if "critical" in sev:
            crit_by_page[pid] = crit_by_page.get(pid, 0) + 1
        elif "warning" in sev:
            warn_by_page[pid] = warn_by_page.get(pid, 0) + 1
        else:
            info_by_page[pid] = info_by_page.get(pid, 0) + 1

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    domain = urlparse(run.seed_url).netloc or "site"
    fieldnames = [
        "crawl_date",
        "audit_run_id",
        "domain",
        "url",
        "status_code",
        "content_type",
        "depth",
        "response_time_ms",
        "title",
        "title_length",
        "meta_description_length",
        "h1_text",
        "word_count",
        "indexable",
        "canonical_url",
        "critical_issues",
        "warning_issues",
        "info_issues",
        "total_issues",
    ]

    rows: list[dict[str, Any]] = []
    for p in pages:
        meta = meta_by_page.get(p.id)
        title = (getattr(meta, "title", "") or "") if meta else ""
        mdesc = (getattr(meta, "meta_description", "") or "") if meta else ""
        headings = (getattr(meta, "headings", None) or []) if meta else []
        h1 = next((str(h.get("text") or "") for h in headings if isinstance(h, dict) and str(h.get("level", "")).lower() in ("h1", "1")), "")
        hdrs = getattr(p, "headers", {}) or {}
        xrobots = str(hdrs.get("x-robots-tag") or hdrs.get("X-Robots-Tag") or "")
        raw_robots = getattr(meta, "meta_robots", "") or "" if meta else ""
        robots_str = (
            " ".join(str(x) for x in raw_robots)
            if isinstance(raw_robots, (list, tuple, set))
            else str(raw_robots)
        )
        robots = (robots_str + " " + xrobots).lower()
        is_idx = (p.status_code == 200) and ("noindex" not in robots)
        c_cnt = crit_by_page.get(p.id, 0)
        w_cnt = warn_by_page.get(p.id, 0)
        i_cnt = info_by_page.get(p.id, 0)
        rows.append({
            "crawl_date": today,
            "audit_run_id": audit_run_id,
            "domain": domain,
            "url": p.final_url or p.url,
            "status_code": p.status_code or 0,
            "content_type": p.content_type or "",
            "depth": getattr(p, "depth", 0),
            "response_time_ms": round(float(getattr(p, "response_time_ms", 0.0) or 0.0), 1),
            "title": title,
            "title_length": len(title),
            "meta_description_length": len(mdesc),
            "h1_text": h1,
            "word_count": int(getattr(meta, "word_count", 0) or 0) if meta else 0,
            "indexable": "Yes" if is_idx else "No",
            "canonical_url": (getattr(meta, "canonical_url", "") or "") if meta else "",
            "critical_issues": c_cnt,
            "warning_issues": w_cnt,
            "info_issues": i_cnt,
            "total_issues": c_cnt + w_cnt + i_cnt,
        })

    out_dir = Path(output_dir) if output_dir else Path(DEFAULT_EXPORTS_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = domain.replace(":", "_")
    ext = "json" if fmt.lower() == "json" else "csv"
    out_path = out_dir / f"looker_studio_{slug}_{audit_run_id[:8]}.{ext}"

    if ext == "json":
        out_path.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        with out_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

    return {
        "audit_run_id": audit_run_id,
        "format": ext,
        "file_path": str(out_path),
        "row_count": len(rows),
    }
