"""Indexability SEO analysis rules.

Evaluates title tags, meta descriptions, noindex directives,
and canonical link configurations.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from engine.analyzer.base import BaseRule
from engine.analyzer.models import Finding, IssueCategory, IssueSeverity
from engine.analyzer.rules._helpers import (
    first_redirect_status,
    has_http_or_network_error,
    is_redirecting_page,
)
from engine.common.url_utils import is_valid_url, normalize_url, strip_tracking_params

if TYPE_CHECKING:
    from engine.analyzer.models import AuditAnalysisContext
    from engine.storage.models import PageRecord


class TitleMissingRule(BaseRule):
    """Flags HTML pages that lack a <title> element."""

    code = "title_missing"
    name = "Missing Title Tag"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.CRITICAL
    description = "Page is missing a <title> tag, which is essential for indexing."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or meta.title is None or len(meta.titles) == 0:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Page is missing a <title> tag",
                        page_id=page.id,
                        affected_url=page.url,
                    )
                )
        return findings


class MetaDescriptionMissingRule(BaseRule):
    """Flags HTML pages that lack a meta description tag."""

    code = "meta_description_missing"
    name = "Missing Meta Description"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.WARNING
    description = "Page is missing a meta description used for search snippets."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            is_missing = (
                meta is None
                or meta.meta_description is None
                or not meta.meta_descriptions
                or not meta.meta_description.strip()
            )
            if is_missing:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Page is missing a meta description",
                        page_id=page.id,
                        affected_url=page.url,
                    )
                )
        return findings


class NoindexDirectiveRule(BaseRule):
    """Flags pages containing a 'noindex' robots directive."""

    code = "noindex_directive"
    name = "Noindex Directive Detected"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.INFO
    description = "Page defines a 'noindex' directive instructing crawlers not to index it."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is not None:
                directs = {d.strip().lower() for d in meta.robots_directives}
                if "noindex" in directs:
                    msg = "Page specifies a 'noindex' directive preventing search engine indexing"
                    findings.append(
                        Finding(
                            code=self.code,
                            category=self.category,
                            severity=self.default_severity,
                            message=msg,
                            page_id=page.id,
                            affected_url=page.url,
                            details={
                                "directives": meta.robots_directives,
                                "meta_robots": meta.meta_robots,
                            },
                        )
                    )
        return findings


class XRobotsTagNoindexRule(BaseRule):
    """Flags pages or resources whose HTTP X-Robots-Tag response header specifies noindex or none."""

    code = "x_robots_noindex"
    name = "X-Robots-Tag Noindex Header Detected"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.WARNING
    description = (
        "HTTP X-Robots-Tag response header contains a noindex or none directive, "
        "which can prevent search engines from indexing the resource."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.pages:
            if not page.headers:
                continue

            # Case-insensitive header lookup
            raw_header = None
            for k, v in page.headers.items():
                if k.lower() == "x-robots-tag":
                    raw_header = v
                    break

            if not raw_header:
                continue

            matched_directives: list[str] = []
            matched_uas: list[str] = []

            lines = raw_header if isinstance(raw_header, (list, tuple)) else [str(raw_header)]
            for line in lines:
                for chunk in line.split(","):
                    chunk = chunk.strip()
                    if not chunk:
                        continue
                    if ":" in chunk:
                        ua_part, dir_part = chunk.split(":", 1)
                        ua = ua_part.strip()
                        directive = dir_part.strip().lower()
                    else:
                        ua = None
                        directive = chunk.lower()

                    if directive in ("noindex", "none"):
                        matched_directives.append(chunk)
                        if ua and ua not in matched_uas:
                            matched_uas.append(ua)

            if matched_directives:
                serialized_header = (
                    ", ".join(str(item) for item in raw_header)
                    if isinstance(raw_header, (list, tuple))
                    else str(raw_header)
                )
                details: dict[str, Any] = {
                    "x_robots_tag": serialized_header,
                    "matched_directives": matched_directives,
                    "header_source": "HTTP Response Header",
                    "user_agents": matched_uas,
                }
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="HTTP X-Robots-Tag header contains a noindex directive.",
                        page_id=page.id,
                        affected_url=page.url,
                        details=details,
                    )
                )
        return findings


class CanonicalMissingRule(BaseRule):
    """Flags HTML pages that do not declare a canonical URL tag."""

    code = "canonical_missing"
    name = "Missing Canonical Tag"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.INFO
    description = "Page is missing a rel='canonical' tag to define preferred URL."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or not meta.canonical_urls or meta.canonical_url is None:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Page is missing a canonical URL tag",
                        page_id=page.id,
                        affected_url=page.url,
                    )
                )
        return findings


class CanonicalMultipleRule(BaseRule):
    """Flags HTML pages with more than one canonical link tag."""

    code = "canonical_multiple"
    name = "Multiple Canonical Tags"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.CRITICAL
    description = "Page specifies multiple canonical tags, causing search engines to ignore them."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is not None and len(meta.canonical_urls) > 1:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Page specifies {len(meta.canonical_urls)} conflicting canonicals",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "canonical_urls": meta.canonical_urls,
                            "count": len(meta.canonical_urls),
                        },
                    )
                )
        return findings


class CanonicalInvalidRule(BaseRule):
    """Flags canonical URLs that are malformed or use invalid schemes."""

    code = "canonical_invalid"
    name = "Invalid Canonical URL"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.CRITICAL
    description = "Canonical tag contains an invalid URL scheme, bad syntax, or cannot be resolved."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is not None and meta.canonical_url is not None:
                c_url = meta.canonical_url.strip()
                is_http = c_url.startswith("http://") or c_url.startswith("https://")
                if not is_valid_url(c_url) or not is_http:
                    findings.append(
                        Finding(
                            code=self.code,
                            category=self.category,
                            severity=self.default_severity,
                            message=f"Canonical URL is malformed or invalid: '{c_url}'",
                            page_id=page.id,
                            affected_url=page.url,
                            details={"canonical_url": c_url},
                        )
                    )
        return findings


class CanonicalConflictingRule(BaseRule):
    """Flags canonical tags pointing to error pages or redirecting URLs."""

    code = "canonical_conflicting"
    name = "Conflicting Canonical Target"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.WARNING
    description = "Canonical URL points to a target page that returns an error code or redirect."

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is not None and meta.canonical_url is not None:
                c_url = meta.canonical_url.strip()
                target_page = (
                    context.pages_by_url.get(c_url) or context.pages_by_final_url.get(c_url)
                )
                if target_page is not None:
                    if has_http_or_network_error(target_page):
                        status = target_page.status_code
                        msg = (
                            f"Canonical points to an error page (HTTP {status})"
                            if status is not None
                            else "Canonical points to an error page"
                        )
                        findings.append(
                            Finding(
                                code=self.code,
                                category=self.category,
                                severity=self.default_severity,
                                message=msg,
                                page_id=page.id,
                                affected_url=page.url,
                                details={
                                    "canonical_url": c_url,
                                    "target_status": status,
                                    "target_error": target_page.error,
                                },
                            )
                        )
                    elif is_redirecting_page(target_page):
                        redirect_status = first_redirect_status(target_page)
                        msg = (
                            f"Canonical points to a redirect (HTTP {redirect_status})"
                            if redirect_status is not None
                            else "Canonical points to a redirect"
                        )
                        findings.append(
                            Finding(
                                code=self.code,
                                category=self.category,
                                severity=self.default_severity,
                                message=msg,
                                page_id=page.id,
                                affected_url=page.url,
                                details={
                                    "canonical_url": c_url,
                                    "target_status": redirect_status,
                                    "final_url": target_page.final_url,
                                },
                            )
                        )
        return findings


class UrlTooLongRule(BaseRule):
    """Flags crawled URLs exceeding recommended length bounds (> 115 characters)."""

    code = "url_too_long"
    name = "URL Too Long"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.WARNING
    description = (
        "URL exceeds 115 characters in length. Excessively long URLs are harder to share, "
        "can be truncated in SERPs, and may cause crawling friction."
    )

    def __init__(self, max_length: int = 115) -> None:
        self.max_length = max_length

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.pages:
            url_len = len(page.url)
            if url_len > self.max_length:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"URL is too long ({url_len} characters; recommended max is {self.max_length})",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "url_length": url_len,
                            "max_length": self.max_length,
                        },
                    )
                )
        return findings


class UrlContainsUppercaseRule(BaseRule):
    """Flags URLs that contain uppercase characters in their path or query string."""

    code = "url_uppercase"
    name = "Uppercase Characters in URL"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.INFO
    description = (
        "URL path or query string contains uppercase letters. On case-sensitive Unix/Linux servers, "
        "mixed-case URLs can create duplicate content issues unless properly 301-redirected."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        from urllib.parse import urlparse

        for page in context.pages:
            parsed = urlparse(page.url)
            path_only = parsed.path or ""
            if any(c.isupper() for c in path_only):
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="URL path contains uppercase characters",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "path_query": path_only,
                            "path": path_only,
                        },
                    )
                )
        return findings


class UrlContainsUnderscoresRule(BaseRule):
    """Flags URLs that use underscores instead of hyphens in their path."""

    code = "url_underscores"
    name = "Underscores in URL"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.INFO
    description = (
        "URL path contains underscores ('_'). Search engines recommend using hyphens ('-') "
        "as word separators in URL paths."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        from urllib.parse import urlparse

        for page in context.pages:
            parsed = urlparse(page.url)
            path = parsed.path or ""
            if "_" in path:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="URL path contains underscores ('_') instead of hyphens ('-')",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "path": path,
                        },
                    )
                )
        return findings


class CanonicalRelativeRule(BaseRule):
    """Flags canonical URL tags that specify a relative URL instead of an absolute URL."""

    code = "canonical_relative"
    name = "Relative Canonical URL"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.WARNING
    description = (
        "Canonical link tag uses a relative URL path (e.g. href='/about') instead of a fully qualified "
        "absolute URL with scheme and host (e.g. href='https://example.com/about')."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or not meta.raw_canonical_urls:
                continue

            relative_canonicals = [
                u for u in meta.raw_canonical_urls
                if not (u.startswith("http://") or u.startswith("https://") or u.startswith("//"))
            ]
            if relative_canonicals:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Canonical tag uses a relative URL instead of an absolute URL",
                        page_id=page.id,
                        affected_url=page.url,
                        details={"relative_canonical_urls": relative_canonicals},
                    )
                )
        return findings


class CanonicalPointsToRedirectRule(BaseRule):
    """Flags canonical URLs pointing to target URLs that redirect (3xx)."""

    code = "canonical_points_to_redirect"
    name = "Canonical Points to Redirect"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.WARNING
    description = (
        "Canonical tag points to a target URL that responds with an HTTP 3xx redirect. "
        "Canonical tags should always point directly to the final 200 OK indexable destination."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or not meta.canonical_url:
                continue

            c_url = meta.canonical_url.strip()
            target_page = context.pages_by_url.get(c_url) or context.pages_by_final_url.get(c_url)
            if target_page is None:
                continue

            # A redirect whose final destination errors is reported by
            # CanonicalPointsToErrorRule, not duplicated here.
            if has_http_or_network_error(target_page):
                continue

            redirect_status = first_redirect_status(target_page)
            if not target_page.is_redirect and redirect_status is None:
                continue

            msg = (
                f"Canonical URL points to a redirect (HTTP {redirect_status})"
                if redirect_status is not None
                else "Canonical URL points to a redirect"
            )
            findings.append(
                Finding(
                    code=self.code,
                    category=self.category,
                    severity=self.default_severity,
                    message=msg,
                    page_id=page.id,
                    affected_url=page.url,
                    details={
                        "canonical_url": c_url,
                        "target_status": redirect_status,
                        "redirect_status": redirect_status,
                        "final_status": target_page.status_code,
                        "final_url": target_page.final_url,
                    },
                )
            )
        return findings


class CanonicalPointsToErrorRule(BaseRule):
    """Flags canonical URLs pointing to target URLs returning HTTP 4xx or 5xx errors."""

    code = "canonical_points_to_error"
    name = "Canonical Points to Error"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.CRITICAL
    description = (
        "Canonical tag points to a target URL that returns an HTTP client error (4xx) or server error (5xx)."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or not meta.canonical_url:
                continue

            c_url = meta.canonical_url.strip()
            target_page = context.pages_by_url.get(c_url) or context.pages_by_final_url.get(c_url)
            if target_page is not None:
                if has_http_or_network_error(target_page):
                    redirect_status = (
                        first_redirect_status(target_page)
                        if is_redirecting_page(target_page)
                        else None
                    )
                    details: dict[str, Any] = {
                        "canonical_url": c_url,
                        "target_status": target_page.status_code,
                        "target_error": target_page.error,
                    }
                    if redirect_status is not None:
                        details["redirect_status"] = redirect_status
                        details["final_url"] = target_page.final_url
                    findings.append(
                        Finding(
                            code=self.code,
                            category=self.category,
                            severity=self.default_severity,
                            message=f"Canonical URL points to an error page (HTTP {target_page.status_code})",
                            page_id=page.id,
                            affected_url=page.url,
                            details=details,
                        )
                    )
        return findings


class CanonicalPointsToHomepageRule(BaseRule):
    """Flags deep pages whose canonical tag erroneously points to the homepage root."""

    code = "canonical_points_to_homepage"
    name = "Canonical Points to Homepage"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.WARNING
    description = (
        "A deep or interior page specifies a canonical tag pointing to the website root/homepage. "
        "This is usually a CMS misconfiguration that prevents search engines from indexing the interior page."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        from urllib.parse import urlparse

        for page in context.html_pages:
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None or not meta.canonical_url:
                continue

            page_parsed = urlparse(page.url)
            page_path = (page_parsed.path or "").strip()
            # If the page itself is the homepage, self-canonical to homepage is expected
            if page_path in ("", "/"):
                continue

            canon_parsed = urlparse(meta.canonical_url)
            canon_path = (canon_parsed.path or "").strip()
            if canon_path in ("", "/"):
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message=f"Interior page specifies canonical pointing to homepage: '{meta.canonical_url}'",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "page_path": page_path,
                            "canonical_url": meta.canonical_url,
                        },
                    )
                )
        return findings


class Soft404Rule(BaseRule):
    """Flags pages returning HTTP 200 OK but whose content indicates a missing or deleted page."""

    code = "soft_404"
    name = "Soft 404 Detected"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.CRITICAL
    description = (
        "Page returns an HTTP 200 OK status code, but page title, heading, or content contains "
        "'404', 'Page Not Found', or 'Not Found'. These should return a true 404 Not Found HTTP status."
    )

    INDICATORS = (
        "404 not found",
        "page not found",
        "page introuvable",
        "seite nicht gefunden",
        "pagina non trovata",
        "error 404",
        "not found",
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        for page in context.html_pages:
            if page.status_code != 200 or page.is_redirect:
                continue
            meta = context.metadata_by_page_id.get(page.id) if page.id is not None else None
            if meta is None:
                continue

            title_lower = (meta.title or "").lower()
            h1s_lower = " ".join(meta.headings[i]["text"] for i in range(len(meta.headings)) if meta.headings[i].get("level") == 1).lower()

            matched = False
            for ind in self.INDICATORS:
                if ind in title_lower or ind in h1s_lower:
                    matched = True
                    break

            # Also check very thin body (< 30 words) containing 404
            if not matched and meta.word_count < 30:
                body_lower = meta.text_content.lower()
                if "404" in body_lower and "not found" in body_lower:
                    matched = True

            if matched:
                findings.append(
                    Finding(
                        code=self.code,
                        category=self.category,
                        severity=self.default_severity,
                        message="Page returns HTTP 200 OK but displays a 'Page Not Found' (Soft 404) message",
                        page_id=page.id,
                        affected_url=page.url,
                        details={
                            "title": meta.title,
                            "word_count": meta.word_count,
                        },
                    )
                )
        return findings


class TrailingSlashInconsistentRule(BaseRule):
    """Flags internal URLs differing only by trailing slash without canonical disambiguation."""

    code = "trailing_slash_inconsistent"
    name = "Inconsistent Trailing Slash"
    category = IssueCategory.INDEXABILITY
    default_severity = IssueSeverity.WARNING
    description = (
        "Internal URLs were crawled or linked with inconsistent trailing slashes (e.g. /path and /path/), "
        "which can cause duplicate content unless resolved by a 301 redirect or self-canonical."
    )

    def analyze(self, context: AuditAnalysisContext) -> list[Finding]:
        findings: list[Finding] = []
        # Group crawled URLs by scheme/host/path-without-trailing-slash/query so
        # distinct query pages are never treated as trailing-slash variants.
        pages_by_key: dict[tuple[str, str, str, str], list[tuple[PageRecord, bool]]] = {}
        for page in context.pages:
            if not page.is_html or not page.success:
                continue
            # A trailing-slash redirect pair is an intentional canonical choice.
            if is_redirecting_page(page):
                continue

            normalized = normalize_url(strip_tracking_params(page.url))
            if not normalized:
                continue
            parsed = urlsplit(normalized)
            path = parsed.path or ""
            if path in ("", "/"):
                continue
            key = (parsed.scheme, parsed.netloc, path.rstrip("/"), parsed.query)
            pages_by_key.setdefault(key, []).append((page, path.endswith("/")))

        for (scheme, netloc, norm_path, query), variants in pages_by_key.items():
            if len(variants) <= 1:
                continue
            has_slash = any(has_trailing for _, has_trailing in variants)
            no_slash = any(not has_trailing for _, has_trailing in variants)
            if has_slash and no_slash:
                urls = [page.url for page, _ in variants]
                for page, _ in variants:
                    findings.append(
                        Finding(
                            code=self.code,
                            category=self.category,
                            severity=self.default_severity,
                            message=f"URL has duplicate trailing slash variant: {', '.join(urls)}",
                            page_id=page.id,
                            affected_url=page.url,
                            details={
                                "conflicting_urls": urls,
                                "normalized_path": norm_path,
                                "query": query,
                            },
                        )
                    )
        return findings
