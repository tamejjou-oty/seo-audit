"""Custom Search & Extraction engine (Regex, CSS Selector, and XPath-lite).

Zero mandatory external dependencies — uses pure stdlib HTML/XML parsing and
regex, and automatically upgrades to ``beautifulsoup4`` / ``lxml`` if installed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any


@dataclass(frozen=True, slots=True)
class ExtractionRule:
    """Single user-defined custom search or extraction rule."""

    name: str
    extractor_type: str  # "regex", "css", "xpath", "contains", "not_contains"
    expression: str
    extract_mode: str = "text"  # "text", "html", "attr:<name>", "count", "exists"


class _TagTextCollector(HTMLParser):
    """Lightweight stdlib HTML tag/attribute matcher for simple CSS selectors."""

    def __init__(self, tag: str | None, cls: str | None, elem_id: str | None, attr_name: str | None):
        super().__init__(convert_charrefs=True)
        self.target_tag = tag.lower() if tag else None
        self.target_class = cls
        self.target_id = elem_id
        self.attr_name = attr_name
        self._depth = 0
        self._match_stack: list[int] = []
        self._current_text: list[str] = []
        self.results: list[str] = []

    def _matches(self, tag: str, attrs_dict: dict[str, str]) -> bool:
        if self.target_tag and tag != self.target_tag:
            return False
        if self.target_id and attrs_dict.get("id") != self.target_id:
            return False
        if self.target_class:
            classes = attrs_dict.get("class", "").split()
            if self.target_class not in classes:
                return False
        return True

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._depth += 1
        ad = {k.lower(): (v or "") for k, v in attrs}
        if self._matches(tag.lower(), ad):
            if self.attr_name:
                val = ad.get(self.attr_name, "")
                if val:
                    self.results.append(val)
            else:
                self._match_stack.append(self._depth)
                self._current_text = []

    def handle_data(self, data: str) -> None:
        if self._match_stack:
            self._current_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._match_stack and self._depth == self._match_stack[-1]:
            self._match_stack.pop()
            text = " ".join("".join(self._current_text).split())
            if text:
                self.results.append(text)
            self._current_text = []
        self._depth = max(0, self._depth - 1)


def _extract_css_stdlib(html: str, selector: str, mode: str) -> list[str]:
    sel = selector.strip()
    if not sel:
        return []
    attr_name = mode[5:].strip().lower() if mode.startswith("attr:") else None
    tag_match = re.match(r"^([a-zA-Z0-9]+)", sel)
    id_match = re.search(r"#([a-zA-Z0-9_-]+)", sel)
    cls_match = re.search(r"\.([a-zA-Z0-9_-]+)", sel)
    collector = _TagTextCollector(
        tag=tag_match.group(1) if tag_match else None,
        cls=cls_match.group(1) if cls_match else None,
        elem_id=id_match.group(1) if id_match else None,
        attr_name=attr_name,
    )
    try:
        collector.feed(html or "")
    except Exception:
        return []
    return collector.results


def run_extraction_rule(html: str, rule: ExtractionRule) -> dict[str, Any]:
    """Execute a single extraction rule against an HTML string."""
    ext_type = (rule.extractor_type or "regex").strip().lower()
    expr = rule.expression or ""
    mode = (rule.extract_mode or "text").strip().lower()
    content = html or ""
    matches: list[str] = []
    error: str | None = None

    try:
        if ext_type == "contains":
            found = expr.lower() in content.lower()
            matches = [expr] if found else []
        elif ext_type == "not_contains":
            missing = expr.lower() not in content.lower()
            matches = ["NOT_FOUND"] if missing else []
        elif ext_type == "regex":
            compiled = re.compile(expr, re.IGNORECASE | re.DOTALL)
            raw_matches = compiled.findall(content)
            for m in raw_matches[:100]:
                if isinstance(m, tuple):
                    matches.append(" | ".join(str(x).strip() for x in m if x))
                else:
                    matches.append(str(m).strip())
        elif ext_type == "css":
            try:
                from bs4 import BeautifulSoup  # type: ignore[import-not-found]

                soup = BeautifulSoup(content, "html.parser")
                elements = soup.select(expr)[:100]
                for el in elements:
                    if mode == "html":
                        matches.append(str(el))
                    elif mode.startswith("attr:"):
                        attr = mode[5:].strip()
                        val = el.get(attr)
                        if val is not None:
                            matches.append(" ".join(val) if isinstance(val, list) else str(val))
                    else:
                        txt = el.get_text(" ", strip=True)
                        if txt:
                            matches.append(txt)
            except ImportError:
                matches = _extract_css_stdlib(content, expr, mode)
        elif ext_type == "xpath":
            try:
                from lxml import html as lxml_html  # type: ignore[import-not-found]

                doc = lxml_html.fromstring(content)
                raw = doc.xpath(expr)
                for item in raw[:100]:
                    if hasattr(item, "text_content"):
                        txt = " ".join(str(item.text_content()).split())
                        if txt:
                            matches.append(txt)
                    else:
                        s = str(item).strip()
                        if s:
                            matches.append(s)
            except ImportError:
                # Fallback: convert simple //tag or //tag[@class='x'] to CSS stdlib selector
                simple = expr.strip()
                m = re.match(r"^//([a-zA-Z0-9]+)(?:\[@(id|class)=['\"]([^'\"]+)['\"]\])?(?:/@([a-zA-Z0-9_-]+))?$", simple)
                if m:
                    tag, attr_k, attr_v, target_attr = m.groups()
                    sel = tag
                    if attr_k == "id":
                        sel += f"#{attr_v}"
                    elif attr_k == "class":
                        sel += f".{attr_v}"
                    fb_mode = f"attr:{target_attr}" if target_attr else mode
                    matches = _extract_css_stdlib(content, sel, fb_mode)
                else:
                    error = "Complex XPath requires optional 'lxml' package; simple //tag[@id='x'] supported built-in."
        else:
            error = f"Unsupported extractor_type: '{ext_type}'."
    except Exception as exc:
        error = str(exc)

    if mode == "count":
        value: Any = len(matches)
    elif mode == "exists":
        value = len(matches) > 0
    else:
        value = matches[:50]

    return {
        "name": rule.name,
        "extractor_type": ext_type,
        "expression": expr,
        "extract_mode": mode,
        "match_count": len(matches),
        "values": value,
        "error": error,
    }


def extract_from_pages(
    pages: list[dict[str, str]],
    rules: list[dict[str, Any]],
) -> dict[str, Any]:
    """Run multiple custom extraction rules across a list of {url, html} dicts."""
    parsed_rules = [
        ExtractionRule(
            name=str(r.get("name") or f"Rule {idx + 1}"),
            extractor_type=str(r.get("extractor_type") or "regex"),
            expression=str(r.get("expression") or ""),
            extract_mode=str(r.get("extract_mode") or "text"),
        )
        for idx, r in enumerate(rules)
        if str(r.get("expression") or "").strip()
    ]
    rows: list[dict[str, Any]] = []
    for p in pages:
        url = str(p.get("url") or "")
        html = str(p.get("html") or "")
        rule_results = [run_extraction_rule(html, rule) for rule in parsed_rules]
        rows.append({"url": url, "results": rule_results})
    return {
        "rules_count": len(parsed_rules),
        "pages_scanned": len(rows),
        "rows": rows,
    }
