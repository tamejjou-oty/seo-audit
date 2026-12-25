"""Observable SEO fix validators for crawl-to-crawl comparison.

Evaluates the actual current page snapshot against applicable SEO rules and
thresholds so a changed field or vanished issue code is never blindly marked
as fixed when the resulting state still violates SEO requirements.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

TITLE_MIN_LEN = 30
TITLE_MAX_LEN = 60
META_DESC_MIN_LEN = 70
META_DESC_MAX_LEN = 160
H1_MAX_LEN = 70
THIN_CONTENT_MIN_WORDS = 200
URL_MAX_LEN = 115


def _norm_canonical(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    return raw.split("#", 1)[0].rstrip("/").lower()


def _is_valid_http_url(url: str) -> bool:
    try:
        parts = urlsplit((url or "").strip())
        return parts.scheme in ("http", "https") and bool(parts.netloc)
    except Exception:
        return False


def rule_threshold(code: str) -> str:
    """Return a concise human-readable threshold for an SEO rule code."""
    c = (code or "").strip().lower()
    if c in ("title_length", "title_too_long", "title_too_short", "title_missing"):
        return f"Non-empty title, {TITLE_MIN_LEN}–{TITLE_MAX_LEN} characters"
    if c in ("meta_description_length", "meta_description_too_long", "meta_description_too_short", "meta_description_missing"):
        return f"Non-empty meta description, {META_DESC_MIN_LEN}–{META_DESC_MAX_LEN} characters"
    if c in ("h1_missing", "h1_multiple", "h1_too_long"):
        return f"Exactly 1 non-empty H1, max {H1_MAX_LEN} characters"
    if c in ("canonical_missing", "canonical_invalid", "canonical_mismatch", "canonical_non_self"):
        return "Valid HTTP(S) canonical URL matching the target page URL"
    if c == "thin_content":
        return f"At least {THIN_CONTENT_MIN_WORDS} words of extracted content"
    if c == "url_too_long":
        return f"URL length <= {URL_MAX_LEN} characters"
    if c == "structured_data_missing":
        return "At least 1 valid structured data (JSON-LD/schema) block"
    if c in ("noindex", "meta_robots_noindex", "blocked_by_noindex"):
        return "Page indexable without noindex directive"
    if c in ("redirect", "http_redirect", "redirect_chain"):
        return "Direct HTTP 200 response without unnecessary redirect"
    if c in ("http_4xx", "http_5xx", "broken_page", "client_error", "server_error"):
        return "HTTP 200 OK response"
    return "Observable current state satisfies applicable SEO rule"


def extract_field_value(code: str, snap: dict[str, Any] | None) -> str:
    """Extract the observable value from a page snapshot relevant to rule code."""
    if snap is None:
        return "(page absent)"
    c = (code or "").strip().lower()
    if c.startswith("title_"):
        t = snap.get("title") or ""
        return f"{t!r} ({len(t)} chars)" if t else "(empty)"
    if c.startswith("meta_description_"):
        d = snap.get("meta_description") or ""
        return f"{d!r} ({len(d)} chars)" if d else "(empty)"
    if c.startswith("h1_"):
        h = snap.get("h1") or ""
        cnt = int(snap.get("h1_count") or 0)
        return f"{h!r} (count={cnt}, {len(h)} chars)" if h else f"(empty, count={cnt})"
    if c.startswith("canonical_"):
        can = snap.get("canonical_url") or ""
        return can if can else "(missing)"
    if c == "thin_content":
        return f"{snap.get('word_count', 0)} words"
    if c == "url_too_long":
        u = snap.get("url") or ""
        return f"{len(u)} chars"
    if c == "structured_data_missing":
        types = snap.get("structured_data_types") or []
        cnt = int(snap.get("structured_data_count") or 0)
        return f"{cnt} block(s)" + (f" ({', '.join(types)})" if types else "")
    if "noindex" in c or c == "indexability":
        return f"{snap.get('indexability', '')} (robots={snap.get('robots_directives') or 'none'})"
    if "redirect" in c or c.startswith("http_"):
        return f"HTTP {snap.get('status_code')}"
    return f"HTTP {snap.get('status_code')}, words={snap.get('word_count', 0)}"


def validate_current_seo_state(
    code: str,
    prev_snap: dict[str, Any] | None,
    curr_snap: dict[str, Any] | None,
) -> dict[str, Any]:
    """Validate whether the current page snapshot actually satisfies the SEO rule."""
    c = (code or "").strip().lower()
    thresh = rule_threshold(code)
    prev_val = extract_field_value(code, prev_snap)
    curr_val = extract_field_value(code, curr_snap)

    if curr_snap is None:
        return {
            "validated": False,
            "satisfied": None,
            "rule_code": code,
            "threshold": thresh,
            "previous_value": prev_val,
            "current_value": curr_val,
            "validation_status": "unverified",
            "reason": "Current page is absent from crawl; SEO fix cannot be verified.",
        }

    # Title rules
    if c in ("title_length", "title_too_long", "title_too_short", "title_missing"):
        title = (curr_snap.get("title") or "").strip()
        t_len = len(title)
        if t_len == 0:
            return _result(True, False, code, thresh, prev_val, curr_val, "Current title is still missing/empty.")
        if c == "title_too_long" and t_len > TITLE_MAX_LEN:
            return _result(True, False, code, thresh, prev_val, curr_val, f"Current title is still too long ({t_len} chars > {TITLE_MAX_LEN}).")
        if c == "title_too_short" and t_len < TITLE_MIN_LEN:
            return _result(True, False, code, thresh, prev_val, curr_val, f"Current title is still too short ({t_len} chars < {TITLE_MIN_LEN}).")
        if c == "title_length" and (t_len < TITLE_MIN_LEN or t_len > TITLE_MAX_LEN):
            return _result(True, False, code, thresh, prev_val, curr_val, f"Current title length ({t_len} chars) is outside {TITLE_MIN_LEN}–{TITLE_MAX_LEN}.")
        return _result(True, True, code, thresh, prev_val, curr_val, f"Current title ({t_len} chars) satisfies the {TITLE_MIN_LEN}–{TITLE_MAX_LEN} char requirement.")

    # Meta description rules
    if c in ("meta_description_length", "meta_description_too_long", "meta_description_too_short", "meta_description_missing"):
        desc = (curr_snap.get("meta_description") or "").strip()
        d_len = len(desc)
        if d_len == 0:
            return _result(True, False, code, thresh, prev_val, curr_val, "Current meta description is still missing/empty.")
        if c == "meta_description_too_long" and d_len > META_DESC_MAX_LEN:
            return _result(True, False, code, thresh, prev_val, curr_val, f"Current meta description is still too long ({d_len} chars > {META_DESC_MAX_LEN}).")
        if c == "meta_description_too_short" and d_len < META_DESC_MIN_LEN:
            return _result(True, False, code, thresh, prev_val, curr_val, f"Current meta description is still too short ({d_len} chars < {META_DESC_MIN_LEN}).")
        if c == "meta_description_length" and (d_len < META_DESC_MIN_LEN or d_len > META_DESC_MAX_LEN):
            return _result(True, False, code, thresh, prev_val, curr_val, f"Current meta description length ({d_len} chars) is outside {META_DESC_MIN_LEN}–{META_DESC_MAX_LEN}.")
        return _result(True, True, code, thresh, prev_val, curr_val, f"Current meta description ({d_len} chars) satisfies the {META_DESC_MIN_LEN}–{META_DESC_MAX_LEN} char requirement.")

    # H1 rules
    if c in ("h1_missing", "h1_multiple", "h1_too_long"):
        h1 = (curr_snap.get("h1") or "").strip()
        cnt = int(curr_snap.get("h1_count") or 0)
        if cnt == 0 or not h1:
            return _result(True, False, code, thresh, prev_val, curr_val, "Current page still lacks a non-empty H1.")
        if cnt > 1:
            return _result(True, False, code, thresh, prev_val, curr_val, f"Current page still has multiple H1 headings (count={cnt}).")
        if len(h1) > H1_MAX_LEN:
            return _result(True, False, code, thresh, prev_val, curr_val, f"Current H1 is still too long ({len(h1)} chars > {H1_MAX_LEN}).")
        return _result(True, True, code, thresh, prev_val, curr_val, f"Current page has exactly 1 valid H1 ({len(h1)} chars).")

    # Canonical rules
    if c in ("canonical_missing", "canonical_invalid", "canonical_mismatch", "canonical_non_self"):
        can = (curr_snap.get("canonical_url") or "").strip()
        target = _norm_canonical(curr_snap.get("final_url") or curr_snap.get("url") or "")
        if not can:
            return _result(True, False, code, thresh, prev_val, curr_val, "Canonical URL is still missing.")
        if not _is_valid_http_url(can):
            return _result(True, False, code, thresh, prev_val, curr_val, f"Canonical URL '{can}' is not a valid absolute HTTP(S) URL.")
        if _norm_canonical(can) != target:
            return _result(
                True,
                False,
                code,
                thresh,
                prev_val,
                curr_val,
                f"Canonical target '{can}' does not match page URL '{curr_snap.get('final_url') or curr_snap.get('url')}'.",
            )
        return _result(True, True, code, thresh, prev_val, curr_val, f"Current canonical '{can}' is valid and self-referencing.")

    # Thin content
    if c == "thin_content":
        wc = int(curr_snap.get("word_count") or 0)
        if wc < THIN_CONTENT_MIN_WORDS:
            return _result(True, False, code, thresh, prev_val, curr_val, f"Current word count ({wc}) is still below {THIN_CONTENT_MIN_WORDS} words.")
        return _result(True, True, code, thresh, prev_val, curr_val, f"Current word count ({wc}) meets the >= {THIN_CONTENT_MIN_WORDS} word threshold.")

    # URL length
    if c == "url_too_long":
        u_len = len(curr_snap.get("url") or "")
        if u_len > URL_MAX_LEN:
            return _result(True, False, code, thresh, prev_val, curr_val, f"URL length ({u_len}) still exceeds {URL_MAX_LEN} chars.")
        return _result(True, True, code, thresh, prev_val, curr_val, f"URL length ({u_len}) satisfies <= {URL_MAX_LEN} chars.")

    # Structured data
    if c == "structured_data_missing":
        cnt = int(curr_snap.get("structured_data_count") or 0)
        if cnt <= 0:
            return _result(True, False, code, thresh, prev_val, curr_val, "Current page still has 0 structured data blocks.")
        return _result(True, True, code, thresh, prev_val, curr_val, f"Current page contains {cnt} structured data block(s).")

    # Indexability / noindex
    if c in ("noindex", "meta_robots_noindex", "blocked_by_noindex"):
        robots = (curr_snap.get("robots_directives") or "").lower()
        idx = (curr_snap.get("indexability_status") or "").lower()
        if "noindex" in robots or idx != "indexable":
            return _result(True, False, code, thresh, prev_val, curr_val, f"Current page is still non-indexable ({curr_snap.get('indexability')}, robots={robots or 'none'}).")
        return _result(True, True, code, thresh, prev_val, curr_val, "Current page is indexable without noindex directive.")

    # Redirect / HTTP errors
    if c in ("http_4xx", "http_5xx", "broken_page", "client_error", "server_error", "redirect", "http_redirect", "redirect_chain"):
        sc = curr_snap.get("status_code")
        if sc != 200:
            return _result(True, False, code, thresh, prev_val, curr_val, f"Current page still returns HTTP {sc} instead of 200 OK.")
        return _result(True, True, code, thresh, prev_val, curr_val, "Current page returns HTTP 200 OK.")

    return {
        "validated": False,
        "satisfied": None,
        "rule_code": code,
        "threshold": thresh,
        "previous_value": prev_val,
        "current_value": curr_val,
        "validation_status": "unverified",
        "reason": "No direct threshold validator implemented for this rule; relying on crawl/ruleset comparability.",
    }


def _result(
    validated: bool,
    satisfied: bool,
    code: str,
    thresh: str,
    prev_val: str,
    curr_val: str,
    reason: str,
) -> dict[str, Any]:
    return {
        "validated": validated,
        "satisfied": satisfied,
        "rule_code": code,
        "threshold": thresh,
        "previous_value": prev_val,
        "current_value": curr_val,
        "validation_status": "satisfied" if satisfied else "violated",
        "reason": reason,
    }
