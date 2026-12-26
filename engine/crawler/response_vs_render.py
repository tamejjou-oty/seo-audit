"""Response HTML vs. Rendered DOM comparison helper (Sitebulb-parity).

Zero external dependencies. Compares raw HTTP HTML against Playwright-rendered
DOM to surface SEO-meaningful changes caused by JavaScript execution.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin, urlparse

_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_META_DESC_RE = re.compile(
    r"<meta[^>]+name=[\"']description[\"'][^>]+content=[\"']([^\"']*)[\"']",
    re.IGNORECASE,
)
_CANONICAL_RE = re.compile(
    r"<link[^>]+rel=[\"']canonical[\"'][^>]+href=[\"']([^\"']*)[\"']",
    re.IGNORECASE,
)
_H1_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.IGNORECASE | re.DOTALL)
_HREF_RE = re.compile(r"<a[^>]+href=[\"']([^\"'#]+)[\"']", re.IGNORECASE)
_JSONLD_RE = re.compile(r"<script[^>]+type=[\"']application/ld\+json[\"']", re.IGNORECASE)
_TAG_STRIP_RE = re.compile(r"<[^>]+>")


def _extract_snapshot(html: str, base_url: str) -> dict[str, Any]:
    text = html or ""
    title_m = _TITLE_RE.search(text)
    desc_m = _META_DESC_RE.search(text)
    canon_m = _CANONICAL_RE.search(text)
    h1s = [" ".join(_TAG_STRIP_RE.sub(" ", h).split()) for h in _H1_RE.findall(text)]
    h1s = [h for h in h1s if h]
    host = urlparse(base_url).netloc.lower()
    internal_links: set[str] = set()
    external_links: set[str] = set()
    for href in _HREF_RE.findall(text):
        full = urljoin(base_url, href.strip())
        if not full.startswith(("http://", "https://")):
            continue
        if urlparse(full).netloc.lower() == host:
            internal_links.add(full.split("#", 1)[0])
        else:
            external_links.add(full.split("#", 1)[0])
    plain = _TAG_STRIP_RE.sub(" ", re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.IGNORECASE | re.DOTALL))
    words = len(plain.split())
    return {
        "title": " ".join(_TAG_STRIP_RE.sub(" ", title_m.group(1)).split()) if title_m else "",
        "meta_description": desc_m.group(1).strip() if desc_m else "",
        "canonical": canon_m.group(1).strip() if canon_m else "",
        "h1_count": len(h1s),
        "h1_first": h1s[0] if h1s else "",
        "word_count": words,
        "internal_links": internal_links,
        "external_links": external_links,
        "jsonld_count": len(_JSONLD_RE.findall(text)),
    }


def compare_response_vs_rendered(raw_html: str, rendered_html: str, url: str) -> dict[str, Any]:
    """Compare raw HTTP response HTML against JS-rendered DOM for a URL."""
    raw = _extract_snapshot(raw_html, url)
    ren = _extract_snapshot(rendered_html, url)
    added_internal = sorted(ren["internal_links"] - raw["internal_links"])
    removed_internal = sorted(raw["internal_links"] - ren["internal_links"])
    diffs: list[str] = []
    if raw["title"] != ren["title"]:
        diffs.append("title_changed")
    if raw["meta_description"] != ren["meta_description"]:
        diffs.append("meta_description_changed")
    if raw["canonical"] != ren["canonical"]:
        diffs.append("canonical_changed")
    if raw["h1_count"] != ren["h1_count"] or raw["h1_first"] != ren["h1_first"]:
        diffs.append("h1_changed")
    if added_internal:
        diffs.append("internal_links_added_by_js")
    if removed_internal:
        diffs.append("internal_links_removed_by_js")
    if raw["jsonld_count"] != ren["jsonld_count"]:
        diffs.append("structured_data_changed")
    if abs(ren["word_count"] - raw["word_count"]) > 20:
        diffs.append("word_count_changed")

    return {
        "url": url,
        "has_differences": bool(diffs),
        "diff_flags": diffs,
        "raw": {k: (len(v) if isinstance(v, set) else v) for k, v in raw.items()},
        "rendered": {k: (len(v) if isinstance(v, set) else v) for k, v in ren.items()},
        "internal_links_added_count": len(added_internal),
        "internal_links_added_sample": added_internal[:15],
        "internal_links_removed_count": len(removed_internal),
        "word_count_delta": ren["word_count"] - raw["word_count"],
    }
