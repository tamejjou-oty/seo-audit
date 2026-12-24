"""Hyperlink and HTTP response status analysis rules.

Evaluates broken internal links, internal links pointing to redirects,
redirect chains (>1 hop), and pages returning HTTP error codes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from engine.analyzer.base import BaseRule
from engine.analyzer.models import Finding, IssueCategory, IssueSeverity
from engine.analyzer.rules._helpers import (
    first_redirect_status,
    has_http_or_network_error,
)

if TYPE_CHECKING:
    from engine.analyzer.models import AuditAnalysisContext
    from engine.storage.models import PageRecord


def _http_error_message(page: PageRecord) -> str:
    """Compose a single-prefix HTTP/network error message for a page."""
    status_code = page.status_code
    raw_error = (page.error or "").strip()

    if status_code is not None:
        status_prefix = f"HTTP {status_code}"
        error_detail = raw_error
        if error_detail.upper().startswith(status_prefix.upper()):
            error_detail = error_detail[len(status_prefix) :].lstrip(": -").strip()
        else:
            first_token = error_detail.split(":", 1)[0].split(" ", 1)[0]
            if first_token == str(status_code):
                error_detail = error_detail[len(str(status_code)) :].lstrip(": -").strip()
        if error_detail:
            return f"Page returned {status_prefix}: {error_detail}"
        return f"Page returned {status_prefix}"

    base = "Connection failure"
    if not raw_error:
        return f"Page returned {base}"
    if raw_error.lower().startswith(base.lower()):
        remainder = raw_error[len(base) :].lstrip(": -").strip()
        return f"Page returned {base}: {remainder}" if remainder else f"Page returned {base}"
    return f"Page returned {base}: {raw_error}"


class BrokenInternalLinkRule(BaseRule):
    """Flags internal links pointing to pages that return HTTP 4xx/5xx or network errors."""

    code = "broken_internal_link"
    name = "Broken Internal Link"
    category = IssueCategory.LINKS
    default_severity = IssueSeverity.CRITICAL
    description = "An internal link points to a target URL that returned an error or failed."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        seen: set[tuple[int, str]] = set()

        for link in context.internal_links:
            # Resolve target page by target_page_id or URL
            target_page = None
            if link.target_page_id is not None:
                target_page = context.pages_by_id.get(link.target_page_id)
            if target_page is None:
                target_page = (
                    context.pages_by_url.get(link.url)
                    or context.pages_by_final_url.get(link.url)
                )

            if target_page is not None:
                if has_http_or_network_error(target_page):
                    dedup_key = (link.source_page_id, link.url)
                    if dedup_key not in seen:
                        seen.add(dedup_key)
                        source_page = context.pages_by_id.get(link.source_page_id)
                        source_url = source_page.url if source_page else link.url
                        status_str = (
                            f"HTTP {target_page.status_code}"
                            if target_page.status_code
                            else "Connection error"
                        )
                        msg = f"Broken internal link to '{link.url}' ({status_str})"
                        findings.append(
                            Finding(
                                code=self.code,
                                category=self.category,
                                severity=self.default_severity,
                                message=msg,
                                page_id=link.source_page_id,
                                affected_url=source_url,
                                details={
                                    "target_url": link.url,
                                    "target_status": target_page.status_code,
                                    "target_error": target_page.error,
                                    "anchor_text": link.anchor_text,
                                    "raw_href": link.raw_href,
                                },
                            )
                        )
        return findings


class InternalLinkRedirectRule(BaseRule):
    """Flags internal links pointing to pages that return HTTP 3xx redirects."""

    code = "internal_link_to_redirect"
    name = "Internal Link Points to Redirect"
    category = IssueCategory.LINKS
    default_severity = IssueSeverity.WARNING
    description = "Internal link points to a redirected URL instead of its direct final URL."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        seen: set[tuple[int, str]] = set()

        for link in context.internal_links:
            target_page = None
            if link.target_page_id is not None:
                target_page = context.pages_by_id.get(link.target_page_id)
            if target_page is None:
                target_page = context.pages_by_url.get(link.url)

            if target_page is not None:
                is_redir = target_page.is_redirect or (
                    target_page.status_code is not None and 300 <= target_page.status_code < 400
                )
                if is_redir:
                    dedup_key = (link.source_page_id, link.url)
                    if dedup_key not in seen:
                        seen.add(dedup_key)
                        source_page = context.pages_by_id.get(link.source_page_id)
                        source_url = source_page.url if source_page else link.url
                        redirect_status = first_redirect_status(target_page)
                        status_label = (
                            f"HTTP {redirect_status}"
                            if redirect_status is not None
                            else "HTTP 3xx"
                        )
                        msg = (
                            f"Internal link points to redirect "
                            f"({status_label}): '{link.url}'"
                        )
                        findings.append(
                            Finding(
                                code=self.code,
                                category=self.category,
                                severity=self.default_severity,
                                message=msg,
                                page_id=link.source_page_id,
                                affected_url=source_url,
                                details={
                                    "target_url": link.url,
                                    "redirect_status": redirect_status,
                                    "final_status": target_page.status_code,
                                    "final_url": target_page.final_url,
                                    "anchor_text": link.anchor_text,
                                    "raw_href": link.raw_href,
                                },
                            )
                        )
        return findings


class InsecureInternalLinkRule(BaseRule):
    """Flags internal hyperlinks on HTTPS pages that point to unencrypted HTTP targets."""

    code = "insecure_internal_link"
    name = "Insecure Internal Link"
    category = IssueCategory.LINKS
    default_severity = IssueSeverity.WARNING
    description = (
        "Internal link on an HTTPS page points to an unencrypted HTTP URL instead of HTTPS."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        seen: set[tuple[int, str]] = set()

        for link in context.internal_links:
            source_page = context.pages_by_id.get(link.source_page_id)
            if source_page is None:
                continue

            source_effective_url = source_page.final_url or source_page.url
            if not source_effective_url.lower().startswith("https://"):
                continue

            target_url_lower = link.url.lower()
            if not target_url_lower.startswith("http://"):
                continue

            dedup_key = (link.source_page_id, link.url)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)

            target_page = None
            if link.target_page_id is not None:
                target_page = context.pages_by_id.get(link.target_page_id)
            if target_page is None:
                target_page = (
                    context.pages_by_url.get(link.url)
                    or context.pages_by_final_url.get(link.url)
                )

            details: dict[str, Any] = {
                "target_url": link.url,
                "raw_href": link.raw_href,
                "anchor_text": link.anchor_text,
                "source_url": source_page.url,
            }
            if target_page is not None:
                details["target_status"] = target_page.status_code
                if target_page.final_url:
                    details["target_final_url"] = target_page.final_url

            msg = f"Insecure internal link to '{link.url}' on HTTPS page"
            findings.append(
                Finding(
                    code=self.code,
                    category=self.category,
                    severity=self.default_severity,
                    message=msg,
                    page_id=link.source_page_id,
                    affected_url=source_page.url,
                    details=details,
                )
            )

        return findings


class RedirectChainRule(BaseRule):
    """Flags pages that went through more than one redirect hop."""

    code = "redirect_chain"
    name = "Redirect Chain Detected"
    category = IssueCategory.HTTP
    default_severity = IssueSeverity.WARNING
    description = "URL redirects through 2+ hops, causing latency and crawl budget waste."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.pages:
            hops = len(page.redirect_history)
            if hops > 1 or page.redirect_count > 1:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page redirected through {hops} hops to '{page.final_url}'",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "hops_count": hops,
                            "final_url": page.final_url,
                            "redirect_history": page.redirect_history,
                        },
                    )
                )
        return findings


class HttpErrorStatusRule(BaseRule):
    """Flags any crawled page that returned an HTTP 4xx/5xx or network failure."""

    code = "http_error_status"
    name = "HTTP Error Status"
    category = IssueCategory.HTTP
    default_severity = IssueSeverity.CRITICAL
    description = "Page returned client error (4xx), server error (5xx), or connection failure."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.pages:
            if not has_http_or_network_error(page):
                continue
            findings.append(
                Finding(
                    code=self.code,
                    category=self.category,
                    severity=self.default_severity,
                    message=_http_error_message(page),
                    page_id=page.id,
                    affected_url=page.url,
                    details={
                        "status_code": page.status_code,
                        "error": page.error,
                        "error_type": page.error_type,
                    },
                )
            )
        return findings


class NofollowInternalLinkRule(BaseRule):
    """Flags internal hyperlinks that specify nofollow or sponsored attributes."""

    code = "internal_link_nofollow"
    name = "Nofollow Internal Link"
    category = IssueCategory.LINKS
    default_severity = IssueSeverity.WARNING
    description = (
        "Internal hyperlink uses rel='nofollow' or rel='sponsored', which restricts internal "
        "PageRank flow and signals search engines not to associate with the target internal page."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        seen: set[tuple[int, str]] = set()

        for link in context.internal_links:
            rel_str = (link.rel or "").lower()
            is_restricted = (
                link.is_nofollow
                or link.is_sponsored
                or "nofollow" in rel_str
                or "sponsored" in rel_str
            )
            if not is_restricted:
                continue

            dedup_key = (link.source_page_id, link.url)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)

            source_page = context.pages_by_id.get(link.source_page_id)
            source_url = source_page.url if source_page else link.url

            findings.append(
                Finding(
                    code=self.code,
                    category=self.category,
                    severity=self.default_severity,
                    message=f"Internal link to '{link.url}' contains restrictive rel attribute ('{link.rel}')",
                    page_id=link.source_page_id,
                    affected_url=source_url,
                    details={
                        "target_url": link.url,
                        "rel": link.rel,
                        "anchor_text": link.anchor_text,
                        "raw_href": link.raw_href,
                    },
                )
            )
        return findings


class OrphanPageRule(BaseRule):
    """Flags internal crawled HTML pages that have no internal inlinks pointing to them."""

    code = "orphan_page"
    name = "Orphan Page"
    category = IssueCategory.LINKS
    default_severity = IssueSeverity.INFO
    description = (
        "Internal HTML page has 0 internal inlinks pointing to it from other crawled pages, "
        "relying solely on external links, redirects, or sitemaps for discovery."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        if not context.pages:
            return findings

        target_page_ids: set[int] = {
            lk.target_page_id
            for lk in context.internal_links
            if lk.target_page_id is not None
        }
        target_urls: set[str] = {
            lk.url.rstrip("/").lower()
            for lk in context.internal_links
            if lk.url
        }

        for page in context.html_pages:
            if page.depth == 0:
                continue

            if not (page.success and page.status_code == 200 and not page.is_redirect):
                continue

            is_targeted = False
            if page.id is not None and page.id in target_page_ids:
                is_targeted = True
            elif page.url.rstrip("/").lower() in target_urls:
                is_targeted = True
            elif page.final_url and page.final_url.rstrip("/").lower() in target_urls:
                is_targeted = True

            if not is_targeted:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Page is an orphan with 0 internal inlinks discovered during crawl",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "depth": page.depth,
                            "inlinks_count": 0,
                            "status_code": page.status_code,
                        },
                    )
                )
        return findings


class EmptyAnchorTextRule(BaseRule):
    """Flags internal hyperlinks that have no anchor text or fallback image alt text."""

    code = "empty_anchor_text"
    name = "Empty Anchor Text"
    category = IssueCategory.LINKS
    default_severity = IssueSeverity.INFO
    description = (
        "Internal hyperlink contains no descriptive anchor text or image alt text, "
        "preventing search engines and assistive technologies from understanding the target page context."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        seen: set[tuple[int, str]] = set()

        for link in context.internal_links:
            anchor = (link.anchor_text or "").strip()
            if anchor:
                continue

            dedup_key = (link.source_page_id, link.url)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)

            source_page = context.pages_by_id.get(link.source_page_id)
            source_url = source_page.url if source_page else link.url

            findings.append(
                Finding(
                    code=self.code,
                    category=self.category,
                    severity=self.default_severity,
                    message=f"Internal link to '{link.url}' has empty or whitespace-only anchor text",
                    page_id=link.source_page_id,
                    affected_url=source_url,
                    details={
                        "target_url": link.url,
                        "raw_href": link.raw_href,
                        "rel": link.rel,
                    },
                )
            )
        return findings


class TemporaryRedirectRule(BaseRule):
    """Flags internal crawled pages that return HTTP 302 or 307 temporary redirects."""

    code = "temporary_redirect"
    name = "Temporary Redirect (302/307)"
    category = IssueCategory.HTTP
    default_severity = IssueSeverity.INFO
    description = (
        "Page returns a temporary redirect (302 or 307) instead of a permanent 301 redirect. "
        "Search engines do not transfer link equity or update indexed canonical URLs on temporary redirects."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.pages:
            if page.status_code in (302, 307):
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page returns HTTP {page.status_code} temporary redirect to '{page.final_url}'",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "status_code": page.status_code,
                            "final_url": page.final_url,
                            "redirect_count": page.redirect_count,
                        },
                    )
                )
        return findings


class GenericAnchorTextRule(BaseRule):
    """Flags internal links using non-descriptive generic anchor text."""

    code = "generic_anchor_text"
    name = "Generic Anchor Text"
    category = IssueCategory.LINKS
    default_severity = IssueSeverity.INFO
    description = (
        "Internal hyperlink uses non-descriptive anchor text (such as 'click here', 'read more', 'learn more'). "
        "Descriptive anchor text provides topical relevance signals to search engines."
    )

    GENERIC_WORDS = frozenset({
        "click here",
        "read more",
        "learn more",
        "here",
        "link",
        "more",
        "details",
        "this link",
        "view more",
        "see more",
        "continue",
        "en savoir plus",
        "cliquez ici",
        "lire la suite",
    })

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        seen: set[tuple[int, str]] = set()

        for link in context.internal_links:
            anchor = " ".join((link.anchor_text or "").split()).lower()
            if not anchor or anchor not in self.GENERIC_WORDS:
                continue

            dedup_key = (link.source_page_id, link.url)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)

            source_page = context.pages_by_id.get(link.source_page_id)
            source_url = source_page.url if source_page else link.url

            findings.append(
                Finding(
                    code=self.code,
                    category=self.category,
                    severity=self.default_severity,
                    message=f"Internal link to '{link.url}' uses generic anchor text '{link.anchor_text.strip()}'",
                    page_id=link.source_page_id,
                    affected_url=source_url,
                    details={
                        "target_url": link.url,
                        "anchor_text": link.anchor_text.strip(),
                        "raw_href": link.raw_href,
                    },
                )
            )
        return findings


class DeepClickDepthRule(BaseRule):
    """Flags indexable pages that require more than 4 clicks from the homepage to reach."""

    code = "deep_click_depth"
    name = "Deep Click Depth (> 4)"
    category = IssueCategory.LINKS
    default_severity = IssueSeverity.WARNING
    description = (
        "Page has a click depth greater than 4 hops from the crawl seed. "
        "Pages buried deep in website hierarchy receive less crawl budget and page authority."
    )

    def __init__(self, max_depth: int = 4) -> None:
        self.max_depth = max_depth

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            if not (page.success and page.status_code == 200 and not page.is_redirect):
                continue
            if page.depth > self.max_depth:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page is {page.depth} clicks away from homepage (recommended max is {self.max_depth})",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "depth": page.depth,
                            "max_recommended_depth": self.max_depth,
                        },
                    )
                )
        return findings
