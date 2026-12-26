"""Internal Link Location Classifier (Sitebulb-parity).

Classifies every <a> link in an HTML document by its semantic DOM region:
- header
- nav
- main (main content)
- aside (sidebar)
- footer
- unknown

Uses zero external dependencies (pure stdlib HTMLParser) and tracks nested
regions with priority: nav > header/footer/aside > main > unknown.
"""

from __future__ import annotations

from collections import Counter
from html.parser import HTMLParser
from typing import Any

_SEMANTIC_REGIONS = {
    "header": "header",
    "nav": "nav",
    "main": "main",
    "article": "main",
    "aside": "aside",
    "footer": "footer",
}

_VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
})


def _infer_region_from_attrs(attrs: dict[str, str]) -> str | None:
    role = (attrs.get("role") or "").lower()
    if role == "navigation":
        return "nav"
    if role == "banner":
        return "header"
    if role == "main":
        return "main"
    if role == "complementary":
        return "aside"
    if role == "contentinfo":
        return "footer"

    hint = f"{attrs.get('id', '')} {attrs.get('class', '')}".lower()
    if any(k in hint for k in ("navbar", "main-nav", "site-nav", "nav-menu", "breadcrumb")):
        return "nav"
    if any(k in hint for k in ("site-footer", "page-footer", "footer")):
        return "footer"
    if any(k in hint for k in ("site-header", "page-header", "topbar")):
        return "header"
    if any(k in hint for k in ("sidebar", "aside")):
        return "aside"
    if any(k in hint for k in ("main-content", "page-content", "entry-content")):
        return "main"
    return None


class _LinkLocationParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._stack: list[tuple[str, str | None]] = []
        self._active_link: dict[str, Any] | None = None
        self.links: list[dict[str, Any]] = []

    def _current_region(self) -> tuple[str, str]:
        # Prefer innermost semantic landmark; track certainty
        found = [r for _tag, r in self._stack if r]
        if not found:
            return "unknown", "low"
        # Highest-specificity innermost wins (nav inside header -> nav)
        region = found[-1]
        return region, "high" if any(t in _SEMANTIC_REGIONS for t, r in self._stack if r == region) else "medium"

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        ad = {k.lower(): (v or "") for k, v in attrs}
        region = _SEMANTIC_REGIONS.get(t) or _infer_region_from_attrs(ad)
        if t not in _VOID_TAGS:
            self._stack.append((t, region))

        if t == "a" and ad.get("href"):
            reg, conf = self._current_region()
            self._active_link = {
                "href": ad["href"].strip(),
                "location": reg,
                "confidence": conf,
                "text_parts": [],
                "rel": ad.get("rel", ""),
            }

    def handle_data(self, data: str) -> None:
        if self._active_link is not None:
            self._active_link["text_parts"].append(data)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "a" and self._active_link is not None:
            anchor = " ".join("".join(self._active_link.pop("text_parts")).split())
            self._active_link["anchor_text"] = anchor
            self.links.append(self._active_link)
            self._active_link = None

        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == t:
                del self._stack[i:]
                break


def classify_links_in_html(html: str) -> dict[str, Any]:
    """Classify all <a href> links in HTML by DOM location."""
    parser = _LinkLocationParser()
    try:
        parser.feed(html or "")
    except Exception:
        pass
    counts = Counter(lnk["location"] for lnk in parser.links)
    return {
        "total_links": len(parser.links),
        "by_location": {
            "header": counts.get("header", 0),
            "nav": counts.get("nav", 0),
            "main": counts.get("main", 0),
            "aside": counts.get("aside", 0),
            "footer": counts.get("footer", 0),
            "unknown": counts.get("unknown", 0),
        },
        "links": parser.links,
    }
