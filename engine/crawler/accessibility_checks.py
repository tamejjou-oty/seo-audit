"""Fast, zero-dependency static HTML accessibility checker.

Detects real WCAG 4.1.2 / 2.4.4 structural defects directly from crawled HTML:
- form_field_without_label: <input>/<select>/<textarea> lacking any accessible label
- aria_reference_missing_id: aria-labelledby/aria-describedby/aria-controls referencing missing id
- link_without_accessible_name: <a href> with no text, aria-label, title, or img alt
"""

from __future__ import annotations

from html.parser import HTMLParser
from typing import Any

_SKIP_INPUT_TYPES = frozenset({"hidden", "submit", "reset", "button", "image"})
_ARIA_IDREF_ATTRS = ("aria-labelledby", "aria-describedby", "aria-controls")


class _A11yScanner(HTMLParser):
    """Lightweight single-pass HTML scanner for structural accessibility defects."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.all_ids: set[str] = set()
        self.label_for_ids: set[str] = set()
        self.aria_refs: list[tuple[str, str]] = []  # (attr_name, referenced_id)
        self.form_controls: list[dict[str, Any]] = []
        self._label_depth = 0

        # Active <a> tracking
        self._in_anchor = False
        self._anchor_href = ""
        self._anchor_has_name = False
        self._anchor_text_parts: list[str] = []
        self.unnamed_links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        el_id = attr_map.get("id", "").strip()
        if el_id:
            self.all_ids.add(el_id)

        for ref_attr in _ARIA_IDREF_ATTRS:
            raw_val = attr_map.get(ref_attr, "").strip()
            if raw_val:
                for ref_id in raw_val.split():
                    if ref_id:
                        self.aria_refs.append((ref_attr, ref_id))

        if t == "label":
            self._label_depth += 1
            for_val = attr_map.get("for", "").strip()
            if for_val:
                self.label_for_ids.add(for_val)

        if t in ("input", "select", "textarea"):
            if t == "input" and attr_map.get("type", "text").strip().lower() in _SKIP_INPUT_TYPES:
                return
            has_inline_label = bool(
                attr_map.get("aria-label", "").strip()
                or attr_map.get("aria-labelledby", "").strip()
                or attr_map.get("title", "").strip()
                or self._label_depth > 0
            )
            self.form_controls.append(
                {
                    "tag": t,
                    "type": attr_map.get("type", t).strip().lower(),
                    "id": el_id,
                    "name": attr_map.get("name", "").strip(),
                    "has_inline_label": has_inline_label,
                }
            )

        if t == "a" and attr_map.get("href") is not None:
            href = attr_map.get("href", "").strip()
            if href and not href.startswith(("#", "javascript:")):
                self._in_anchor = True
                self._anchor_href = href
                self._anchor_text_parts = []
                self._anchor_has_name = bool(
                    attr_map.get("aria-label", "").strip()
                    or attr_map.get("aria-labelledby", "").strip()
                    or attr_map.get("title", "").strip()
                )

        if self._in_anchor and t == "img":
            if attr_map.get("alt", "").strip():
                self._anchor_has_name = True

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "label" and self._label_depth > 0:
            self._label_depth -= 1
        elif t == "a" and self._in_anchor:
            txt = "".join(self._anchor_text_parts).strip()
            if not self._anchor_has_name and not txt:
                self.unnamed_links.append(self._anchor_href)
            self._in_anchor = False
            self._anchor_href = ""
            self._anchor_has_name = False
            self._anchor_text_parts = []

    def handle_data(self, data: str) -> None:
        if self._in_anchor and data:
            self._anchor_text_parts.append(data)


def scan_html_accessibility(html_text: str) -> dict[str, Any]:
    """Scan an HTML document and return structured accessibility defect counts/details."""
    if not html_text:
        return {}
    scanner = _A11yScanner()
    try:
        scanner.feed(html_text)
        scanner.close()
    except Exception:
        pass

    unlabeled_fields: list[dict[str, str]] = []
    for ctrl in scanner.form_controls:
        if ctrl["has_inline_label"]:
            continue
        cid = ctrl["id"]
        if cid and cid in scanner.label_for_ids:
            continue
        unlabeled_fields.append(
            {
                "tag": ctrl["tag"],
                "type": ctrl["type"],
                "id": cid,
                "name": ctrl["name"],
            }
        )

    missing_aria_refs: list[dict[str, str]] = []
    seen_refs: set[tuple[str, str]] = set()
    for attr_name, ref_id in scanner.aria_refs:
        if ref_id not in scanner.all_ids and (attr_name, ref_id) not in seen_refs:
            seen_refs.add((attr_name, ref_id))
            missing_aria_refs.append({"attribute": attr_name, "missing_id": ref_id})

    result: dict[str, Any] = {}
    if unlabeled_fields:
        result["unlabeled_form_fields"] = unlabeled_fields[:10]
        result["unlabeled_form_fields_count"] = len(unlabeled_fields)
    if missing_aria_refs:
        result["missing_aria_refs"] = missing_aria_refs[:10]
        result["missing_aria_refs_count"] = len(missing_aria_refs)
    if scanner.unnamed_links:
        result["unnamed_links"] = scanner.unnamed_links[:10]
        result["unnamed_links_count"] = len(scanner.unnamed_links)
    return result
