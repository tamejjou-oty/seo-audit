"""Screaming Frog SEO Spider parity rules.

Adds high-signal technical diagnostics grounded strictly in crawl evidence:
- title_duplicate_brand_suffix (WARNING): repeated trailing brand segment in <title>
- image_heavy_file (WARNING): verified image asset exceeding 100 KB (102,400 bytes)
- resource_blocked_by_robots (INFO): image/subresource URL disallowed by robots.txt
- content_duplicate_exact (WARNING): indexable pages sharing identical MD5 body text hash
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from typing import TYPE_CHECKING

from engine.analyzer.base import BaseRule
from engine.analyzer.models import Finding, IssueCategory, IssueSeverity
from engine.analyzer.rules._helpers import is_redirecting_page, is_robots_blocked

if TYPE_CHECKING:
    from engine.analyzer.models import AuditAnalysisContext

_TITLE_SEP_RE = re.compile(r"\s*[|—–]\s*|\s+-\s+")


def _norm_url(url: str) -> str:
    return url.strip().rstrip("/").lower()


def _is_noindex(page, meta) -> bool:  # type: ignore[no-untyped-def]
    directives = {d.strip().lower() for d in (meta.robots_directives if meta else [])}
    x_robots = ""
    if page.headers:
        for k, v in page.headers.items():
            if k.lower() == "x-robots-tag":
                x_robots = str(v).lower()
                break
    return (
        "noindex" in directives
        or "none" in directives
        or "noindex" in x_robots
        or "none" in x_robots
    )


def _is_canonicalised(page, meta) -> bool:  # type: ignore[no-untyped-def]
    canon = (meta.canonical_url or "").strip() if meta else ""
    if not canon:
        return False
    return _norm_url(canon) != _norm_url(page.final_url or page.url)


def _parse_width_from_dims(dims: str) -> int:
    if not dims or "x" not in dims.lower():
        return 0
    parts = dims.lower().split("x", 1)
    try:
        return int(parts[0].strip())
    except (TypeError, ValueError):
        return 0


class TitleDuplicateBrandSuffixRule(BaseRule):
    """Flags <title> tags ending with a duplicated brand suffix segment."""

    code = "title_duplicate_brand_suffix"
    name = "Duplicate Brand Suffix in Title"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.WARNING
    description = (
        "The page <title> repeats the same trailing segment (for example '| ZULLAD | ZULLAD'), "
        "typically caused by a CMS or Next.js title template appending a brand name twice."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            if page.id is None or is_robots_blocked(page) or is_redirecting_page(page):
                continue
            meta = context.metadata_by_page_id.get(page.id)
            if meta is None or not meta.title or not meta.title.strip():
                continue
            title = meta.title.strip()
            parts = [p.strip() for p in _TITLE_SEP_RE.split(title) if p.strip()]
            if len(parts) < 3:
                continue
            last_seg = parts[-1]
            prev_seg = parts[-2]
            if len(last_seg) < 2 or not any(ch.isalnum() for ch in last_seg):
                continue
            is_exact = last_seg.lower() == prev_seg.lower()
            is_contained = False
            if not is_exact:
                # Match whole-word brand token inside the immediately preceding trailing segment
                # (e.g. 'Guide ZULLAD | ZULLAD' or 'ZULLAD Casablanca | ZULLAD').
                pat = re.compile(rf"(?<!\w){re.escape(last_seg)}(?!\w)", re.IGNORECASE)
                is_contained = bool(pat.search(prev_seg))
            if is_exact or is_contained:
                dup_seg = last_seg
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=(
                            f"Title repeats trailing brand segment '{dup_seg}' "
                            f"in '{title}'"
                        ),
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "title": title,
                            "duplicate_segment": dup_seg,
                            "match_mode": "exact" if is_exact else "contained_in_previous_segment",
                            "segments": parts,
                        },
                    )
                )
        return findings


class ImageHeavyFileRule(BaseRule):
    """Flags unique crawled images exceeding the recommended file-size threshold (>100 KB)."""

    code = "image_heavy_file"
    name = "Heavy Image File (> 100 KB)"
    category = IssueCategory.IMAGES
    default_severity = IssueSeverity.WARNING
    description = (
        "One or more verified image files exceed 100 KB, slowing page loads and mobile rendering. "
        "Images with small intrinsic dimensions but large byte sizes are highlighted as bloat."
    )

    def __init__(self, max_bytes: int = 102_400) -> None:
        self.max_bytes = max_bytes

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        render_art = next(
            (a for a in context.site_artifacts if a.artifact_type == "rendering_info"),
            None,
        )
        if render_art is None or not isinstance(render_art.parsed, dict):
            return []
        image_meta = render_art.parsed.get("image_metadata") or []
        if not isinstance(image_meta, list) or not image_meta:
            return []

        findings: list[Finding] = []
        seen_urls: set[str] = set()
        heavy_items = [
            item
            for item in image_meta
            if isinstance(item, dict) and int(item.get("size_bytes") or 0) > self.max_bytes
        ]
        heavy_items.sort(key=lambda x: int(x.get("size_bytes") or 0), reverse=True)

        for item in heavy_items:
            img_url = str(item.get("image_url") or "").strip()
            if not img_url or img_url in seen_urls:
                continue
            seen_urls.add(img_url)
            src_url = str(item.get("source_url") or "").strip()
            size_bytes = int(item.get("size_bytes") or 0)
            size_kb = round(size_bytes / 1024.0, 1)
            dims = str(item.get("dimensions") or "").strip()
            content_type = str(item.get("content_type") or "").strip()
            width = _parse_width_from_dims(dims)
            small_dim_bloat = 0 < width <= 400 and size_bytes > self.max_bytes

            src_page = context.pages_by_url.get(src_url) or context.pages_by_final_url.get(src_url)
            page_id = src_page.id if src_page is not None else None
            msg = f"Image file is {size_kb} KB ({dims or 'unknown dimensions'})"
            if small_dim_bloat:
                msg += " — oversized byte payload for small dimensions"
            findings.append(
                Finding(
                    code=self.code,
                    category=self.category,
                    severity=self.default_severity,
                    message=msg,
                    page_id=page_id,
                    affected_url=src_url or img_url,
                    details={
                        "image_url": img_url,
                        "source_url": src_url,
                        "size_bytes": size_bytes,
                        "size_kb": size_kb,
                        "max_kb": round(self.max_bytes / 1024.0, 1),
                        "content_type": content_type,
                        "dimensions": dims,
                        "small_dimension_bloat": small_dim_bloat,
                    },
                )
            )
        return findings


class BlockedResourceRobotsRule(BaseRule):
    """Reports subresources/images blocked by robots.txt with the exact matched Disallow line."""

    code = "resource_blocked_by_robots"
    name = "Subresource Blocked by robots.txt"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.INFO
    description = (
        "An image or subresource URL referenced by a crawled page is disallowed by robots.txt. "
        "Confirm whether blocking this resource is intentional (e.g. private API endpoint)."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        render_art = next(
            (a for a in context.site_artifacts if a.artifact_type == "rendering_info"),
            None,
        )
        if render_art is None or not isinstance(render_art.parsed, dict):
            return []
        blocked = render_art.parsed.get("blocked_resources") or []
        if not isinstance(blocked, list) or not blocked:
            return []

        findings: list[Finding] = []
        seen: set[str] = set()
        for item in blocked:
            if not isinstance(item, dict):
                continue
            res_url = str(item.get("resource_url") or "").strip()
            if not res_url or res_url in seen:
                continue
            seen.add(res_url)
            src_url = str(item.get("source_url") or "").strip()
            matched_line = str(item.get("matched_robots_line") or "").strip()
            src_page = context.pages_by_url.get(src_url) or context.pages_by_final_url.get(src_url)
            page_id = src_page.id if src_page is not None else None
            msg = f"Resource blocked by robots.txt: {res_url}"
            if matched_line:
                msg += f" ({matched_line})"
            findings.append(
                Finding(
                    code=self.code,
                    category=self.category,
                    severity=self.default_severity,
                    message=msg,
                    page_id=page_id,
                    affected_url=src_url or res_url,
                    details={
                        "resource_url": res_url,
                        "source_url": src_url,
                        "matched_robots_line": matched_line,
                    },
                )
            )
        return findings


class ContentDuplicateExactRule(BaseRule):
    """Flags indexable HTML pages that share an identical normalized body-text MD5 hash."""

    code = "content_duplicate_exact"
    name = "Exact Duplicate Page Content (MD5)"
    category = IssueCategory.CONTENT
    default_severity = IssueSeverity.WARNING
    description = (
        "Two or more indexable pages share the exact same normalized body text (identical MD5 hash), "
        "which can dilute ranking signals and cause search engines to choose the wrong URL."
    )

    def __init__(self, min_words: int = 20) -> None:
        self.min_words = min_words

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        hash_groups: dict[str, list[tuple[int, str, int]]] = defaultdict(list)
        for page in context.html_pages:
            if (
                page.id is None
                or is_robots_blocked(page)
                or is_redirecting_page(page)
                or page.status_code != 200
            ):
                continue
            meta = context.metadata_by_page_id.get(page.id)
            if meta is None or _is_noindex(page, meta) or _is_canonicalised(page, meta):
                continue
            body_text = (meta.text_content or "").strip()
            norm_text = " ".join(body_text.split()).lower()
            words = norm_text.split()
            if len(words) < self.min_words:
                continue
            md5_hex = hashlib.md5(norm_text.encode("utf-8"), usedforsecurity=False).hexdigest()
            hash_groups[md5_hex].append((page.id, page.url, len(words)))

        findings: list[Finding] = []
        for md5_hex, entries in hash_groups.items():
            if len(entries) <= 1:
                continue
            all_urls = [u for _, u, _ in entries]
            for page_id, page_url, word_count in entries:
                others = [u for u in all_urls if u != page_url]
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=(
                            f"Exact duplicate body content (MD5 {md5_hex[:10]}...) "
                            f"shared with {len(others)} other indexable page(s)"
                        ),
                        page_id=page_id,
                        affected_url=page_url,
                        details={
                            "content_hash": md5_hex,
                            "word_count": word_count,
                            "duplicate_count": len(entries),
                            "duplicate_urls": others,
                        },
                    )
                )
        return findings
