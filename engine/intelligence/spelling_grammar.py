"""Spelling & Grammar Checks for SEO TOP AUDIT v2.

Provides:
1. Fast zero-dependency local checks (repeated words, double spaces, common
   EN/FR typos, missing space after punctuation).
2. Optional LanguageTool API integration (local server or custom endpoint) for
   full multilingual grammar checking (EN, FR, AR, etc.).
"""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from typing import TYPE_CHECKING, Any

from engine.storage.repositories import PageRepository, PageSeoMetadataRepository

if TYPE_CHECKING:
    from engine.storage.database import DatabaseManager

_REPEATED_WORD_RE = re.compile(r"\b([a-zA-ZÀ-ÿ]{2,})\s+\1\b", re.IGNORECASE)
_DOUBLE_SPACE_RE = re.compile(r"(?<!\s) {2,}(?!\s)")
_MISSING_SPACE_PUNCT_RE = re.compile(r"([a-zà-ÿ]{2,})([.!?])([A-ZÀ-Ÿ][a-zà-ÿ]+)")

_COMMON_TYPOS: dict[str, str] = {
    "teh": "the",
    "recieve": "receive",
    "seperate": "separate",
    "occured": "occurred",
    "definately": "definitely",
    "acommodate": "accommodate",
    "enviroment": "environment",
    "goverment": "government",
    "langauge": "language",
    "untill": "until",
    "wich": "which",
    "adress": "address",
    "accross": "across",
    "begining": "beginning",
    "calender": "calendar",
    "commitee": "committee",
    "existance": "existence",
    "independant": "independent",
    "managment": "management",
    "neccessary": "necessary",
    "offical": "official",
    "persistant": "persistent",
    "recomend": "recommend",
    "relevent": "relevant",
    "succesful": "successful",
    "tommorow": "tomorrow",
    "acceuil": "accueil",
    "envrionnement": "environnement",
    "dévellopement": "développement",
    "malheuresement": "malheureusement",
    "parceque": "parce que",
    "beacoup": "beaucoup",
    "toujour": "toujours",
}


def check_text_local(text: str) -> list[dict[str, str]]:
    """Run lightweight local spelling & grammar heuristics on a text snippet."""
    issues: list[dict[str, str]] = []
    if not text:
        return issues

    for m in _REPEATED_WORD_RE.finditer(text):
        issues.append({
            "type": "repeated_word",
            "message": f"Repeated word detected: '{m.group(0)}'",
            "match": m.group(0),
            "suggestion": m.group(1),
        })

    for m in _DOUBLE_SPACE_RE.finditer(text):
        snippet = text[max(0, m.start() - 12) : min(len(text), m.end() + 12)].strip()
        issues.append({
            "type": "spacing",
            "message": "Multiple consecutive spaces found.",
            "match": snippet,
            "suggestion": "Use a single space.",
        })
        if len(issues) >= 25:
            break

    for m in _MISSING_SPACE_PUNCT_RE.finditer(text):
        issues.append({
            "type": "punctuation",
            "message": f"Missing space after '{m.group(2)}': '{m.group(0)}'",
            "match": m.group(0),
            "suggestion": f"{m.group(1)}{m.group(2)} {m.group(3)}",
        })

    words = re.findall(r"\b[a-zA-ZÀ-ÿ]+\b", text)
    seen_typos: set[str] = set()
    for w in words:
        lw = w.lower()
        if lw in _COMMON_TYPOS and lw not in seen_typos:
            seen_typos.add(lw)
            issues.append({
                "type": "spelling",
                "message": f"Possible typo: '{w}'",
                "match": w,
                "suggestion": _COMMON_TYPOS[lw],
            })
    return issues


def check_text_languagetool(
    text: str,
    *,
    endpoint: str = "http://localhost:8081/v2/check",
    language: str = "auto",
    timeout: float = 5.0,
) -> list[dict[str, str]]:
    """Query an optional LanguageTool server for full multilingual grammar checks."""
    if not text.strip():
        return []
    payload = urllib.parse.urlencode({"text": text[:10_000], "language": language}).encode("utf-8")
    req = urllib.request.Request(endpoint, data=payload, method="POST")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    out: list[dict[str, str]] = []
    for m in data.get("matches", [])[:50]:
        reps = [r.get("value", "") for r in m.get("replacements", [])[:3] if r.get("value")]
        out.append({
            "type": str(m.get("rule", {}).get("issueType") or "grammar"),
            "message": str(m.get("message") or "Grammar/spelling observation"),
            "match": str(m.get("context", {}).get("text") or ""),
            "suggestion": ", ".join(reps),
        })
    return out


def audit_spelling_for_run(
    db: DatabaseManager,
    audit_run_id: str,
    *,
    languagetool_endpoint: str | None = None,
    language: str = "auto",
    max_pages: int = 200,
) -> dict[str, Any]:
    """Run spelling & grammar checks across crawled pages in an audit run."""
    page_repo = PageRepository(db)
    meta_repo = PageSeoMetadataRepository(db)

    pages = page_repo.list_pages(audit_run_id, limit=max_pages, offset=0)
    meta_by_page = {m.page_id: m for m in meta_repo.list_metadata_for_audit(audit_run_id)}

    languagetool_used = False
    languagetool_error: str | None = None
    findings: list[dict[str, Any]] = []
    total_issues = 0

    for p in pages:
        if (p.status_code or 0) != 200:
            continue
        meta = meta_by_page.get(p.id)
        if meta is None:
            continue
        snippet = " . ".join(
            x
            for x in [
                getattr(meta, "title", "") or "",
                getattr(meta, "meta_description", "") or "",
                getattr(meta, "text_content", "") or "",
                getattr(meta, "text_sample", "") or "",
            ]
            if x
        ).strip()
        if not snippet:
            continue

        page_issues = check_text_local(snippet)
        if languagetool_endpoint and languagetool_error is None:
            try:
                lt_issues = check_text_languagetool(
                    snippet, endpoint=languagetool_endpoint, language=language
                )
                languagetool_used = True
                page_issues.extend(lt_issues)
            except Exception as exc:
                languagetool_error = f"LanguageTool unavailable ({exc}); used built-in local checker."

        if page_issues:
            total_issues += len(page_issues)
            findings.append({
                "url": p.final_url or p.url,
                "title": getattr(meta, "title", "") or "",
                "issue_count": len(page_issues),
                "issues": page_issues[:30],
            })

    return {
        "audit_run_id": audit_run_id,
        "engine": "local+languagetool" if languagetool_used else "local_builtin",
        "languagetool_error": languagetool_error,
        "pages_checked": len(pages),
        "pages_with_issues": len(findings),
        "total_issues": total_issues,
        "findings": findings,
    }
