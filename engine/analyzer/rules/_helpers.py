"""Internal helpers shared by analyzer rules.

Contains small, stateless predicates for interpreting persisted page crawl
results consistently across rules (robots blocking, HTTP/network failures,
redirect status history, and canonical identity grouping).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from engine.common.url_utils import normalize_url, strip_tracking_params

if TYPE_CHECKING:
    from engine.storage.models import PageRecord, PageSeoMetadata


ROBOTS_BLOCKED_ERROR_TYPE = "RobotsDisallowed"


def is_robots_blocked(page: PageRecord) -> bool:
    """Return True when a URL was never fetched because robots.txt disallowed it."""
    return (getattr(page, "error_type", None) or "") == ROBOTS_BLOCKED_ERROR_TYPE


def has_http_or_network_error(page: PageRecord) -> bool:
    """Return True for genuine HTTP error responses or network/execution failures.

    Robots-blocked and cancelled crawl outcomes are not page response errors.
    """
    if is_robots_blocked(page):
        return False
    if (getattr(page, "error_type", None) or "") == "Cancelled":
        return False
    if page.status_code is not None and page.status_code >= 400:
        return True
    return not page.success


def is_redirecting_page(page: PageRecord) -> bool:
    """Return True when a page itself went through or ended in an HTTP redirect."""
    if page.is_redirect or page.redirect_history:
        return True
    return page.status_code is not None and 300 <= page.status_code < 400


def first_redirect_status(page: PageRecord) -> int | None:
    """Return the first HTTP 3xx status recorded for a redirecting page, if any."""
    for hop in page.redirect_history or []:
        raw_status: Any
        if isinstance(hop, dict):
            raw_status = hop.get("status_code")
        else:
            raw_status = getattr(hop, "status_code", None)
        try:
            status_code = int(raw_status) if raw_status is not None else None
        except (TypeError, ValueError):
            status_code = None
        if status_code is not None and 300 <= status_code < 400:
            return status_code

    if page.status_code is not None and 300 <= page.status_code < 400:
        return page.status_code
    return None


def canonical_identity_url(page: PageRecord, meta: PageSeoMetadata | None) -> str:
    """Resolve the canonical identity URL used to collapse crawled variants.

    Prefer a valid absolute canonical declaration; otherwise use the resolved
    final URL (or crawled URL). Query tracking parameters and fragments are
    removed, and URL components are normalized.
    """
    if meta is not None and meta.canonical_url and meta.canonical_url.strip():
        raw_canonical = strip_tracking_params(meta.canonical_url.strip())
        normalized_canonical = normalize_url(raw_canonical)
        if normalized_canonical:
            return normalized_canonical

    fallback = page.final_url or page.url
    normalized_fallback = normalize_url(strip_tracking_params(fallback))
    if normalized_fallback:
        return normalized_fallback
    return fallback.strip().lower()
