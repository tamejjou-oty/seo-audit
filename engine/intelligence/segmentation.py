"""URL Segmentation Engine for SEO TOP AUDIT v2.

Groups crawled URLs into user-defined or auto-detected segments (e.g. /blog/,
/products/, /ar/, /fr/) and computes per-segment counts, status breakdowns,
issue counts, and deterministic Health Score.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from engine.storage.repositories import IssueRepository, PageRepository

if TYPE_CHECKING:
    from engine.storage.database import DatabaseManager

_CRITICAL_WEIGHT = 24.0
_WARNING_WEIGHT = 8.0


@dataclass(frozen=True, slots=True)
class SegmentRule:
    """Rule matching URLs into a named segment."""

    name: str
    pattern: str
    match_type: str = "contains"  # "contains", "prefix", "regex"
    color: str = "#38bdf8"

    def matches(self, url: str) -> bool:
        target = url or ""
        path = urlparse(target).path or "/"
        mt = (self.match_type or "contains").lower()
        if mt == "prefix":
            return path.startswith(self.pattern) or target.startswith(self.pattern)
        if mt == "regex":
            try:
                return re.search(self.pattern, target, re.IGNORECASE) is not None
            except re.error:
                return False
        return self.pattern.lower() in target.lower()


def auto_detect_segments(urls: list[str], *, max_segments: int = 8) -> list[SegmentRule]:
    """Automatically infer top directory segments from crawled URLs."""
    counts: dict[str, int] = {}
    for u in urls:
        path = (urlparse(u).path or "/").strip("/")
        if not path:
            counts["/"] = counts.get("/", 0) + 1
            continue
        first = "/" + path.split("/")[0] + "/"
        counts[first] = counts.get(first, 0) + 1

    palette = ["#38bdf8", "#a78bfa", "#34d399", "#fbbf24", "#f87171", "#fb923c", "#60a5fa", "#2dd4bf"]
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:max_segments]
    rules: list[SegmentRule] = []
    for idx, (prefix, _cnt) in enumerate(ranked):
        if prefix == "/":
            rules.append(SegmentRule(name="Homepage", pattern=r"^https?://[^/]+/?$", match_type="regex", color=palette[idx % len(palette)]))
        else:
            label = prefix.strip("/").replace("-", " ").title()
            rules.append(SegmentRule(name=label, pattern=prefix, match_type="prefix", color=palette[idx % len(palette)]))
    return rules


def compute_segmentation_report(
    db: DatabaseManager,
    audit_run_id: str,
    *,
    segments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute per-segment SEO metrics and health score for an audit run."""
    page_repo = PageRepository(db)
    issue_repo = IssueRepository(db)

    pages = page_repo.list_pages(audit_run_id, limit=100_000, offset=0)
    issues = issue_repo.list_issues_for_audit(audit_run_id, limit=200_000, offset=0)

    if segments:
        rules = [
            SegmentRule(
                name=str(s.get("name") or "Segment"),
                pattern=str(s.get("pattern") or "/"),
                match_type=str(s.get("match_type") or "contains"),
                color=str(s.get("color") or "#38bdf8"),
            )
            for s in segments
            if str(s.get("pattern") or "").strip()
        ]
    else:
        rules = auto_detect_segments([p.final_url or p.url for p in pages])

    issues_by_page: dict[str, list[Any]] = {}
    for iss in issues:
        pid = getattr(iss, "page_id", None)
        if pid:
            issues_by_page.setdefault(pid, []).append(iss)

    bucket_pages: dict[str, list[Any]] = {r.name: [] for r in rules}
    bucket_pages["Other"] = []

    for p in pages:
        url = p.final_url or p.url
        matched = False
        for r in rules:
            if r.matches(url):
                bucket_pages[r.name].append(p)
                matched = True
                break
        if not matched:
            bucket_pages["Other"].append(p)

    color_map = {r.name: r.color for r in rules}
    color_map["Other"] = "#94a3b8"
    pattern_map = {r.name: r.pattern for r in rules}
    pattern_map["Other"] = "*"

    results: list[dict[str, Any]] = []
    for seg_name, seg_pages in bucket_pages.items():
        if not seg_pages and seg_name == "Other":
            continue
        total = len(seg_pages)
        ok_200 = sum(1 for p in seg_pages if (p.status_code or 0) == 200)
        redirects = sum(1 for p in seg_pages if 300 <= (p.status_code or 0) < 400)
        errors_4xx = sum(1 for p in seg_pages if 400 <= (p.status_code or 0) < 500)
        errors_5xx = sum(1 for p in seg_pages if (p.status_code or 0) >= 500)

        crit_pages: set[str] = set()
        warn_pages: set[str] = set()
        crit_count = 0
        warn_count = 0
        info_count = 0
        for p in seg_pages:
            for iss in issues_by_page.get(p.id, []):
                sev = str(getattr(iss, "severity", "")).lower()
                if "critical" in sev:
                    crit_count += 1
                    crit_pages.add(p.id)
                elif "warning" in sev:
                    warn_count += 1
                    warn_pages.add(p.id)
                else:
                    info_count += 1

        denom = max(1, total)
        penalty = (
            _CRITICAL_WEIGHT * (len(crit_pages) / denom)
            + _WARNING_WEIGHT * (len(warn_pages) / denom)
        )
        health_score = round(max(0.0, min(100.0, 100.0 - penalty)), 1)

        results.append({
            "name": seg_name,
            "pattern": pattern_map.get(seg_name, "*"),
            "color": color_map.get(seg_name, "#94a3b8"),
            "page_count": total,
            "share_percent": round((total / max(1, len(pages))) * 100.0, 1),
            "status_200": ok_200,
            "redirects_3xx": redirects,
            "errors_4xx": errors_4xx,
            "errors_5xx": errors_5xx,
            "critical_issues": crit_count,
            "warning_issues": warn_count,
            "info_issues": info_count,
            "health_score": health_score,
        })

    results.sort(key=lambda r: (-r["page_count"], r["name"]))
    return {
        "audit_run_id": audit_run_id,
        "total_pages": len(pages),
        "segment_count": len(results),
        "auto_detected": not bool(segments),
        "segments": results,
    }
