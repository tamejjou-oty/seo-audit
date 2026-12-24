"""Typed domain models for SEO TOP AUDIT storage layer.

Provides models for:
- AuditStatus (lifecycle enum)
- Project (project and domain configuration)
- AuditRun (audit execution session and outcomes)
- PageRecord (crawled page and response attributes)
- PageSeoMetadata (on-page SEO signals, text, headings, images)
- LinkRecord (hyperlink relationships and anchors)
- IssueRecord (SEO violations and diagnostics)
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, Any, Mapping

from engine.common.url_utils import is_valid_url
from engine.crawler.crawler import CrawlConfig, CrawlStats

if TYPE_CHECKING:
    from engine.crawler.crawler import CrawledPage
    from engine.crawler.html_parser import LinkInfo, ParsedHtml, SubresourceInfo


def _now_utc() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class AuditStatus(str, Enum):
    """Lifecycle status of an audit run, matching database constraints."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    MAX_PAGES_REACHED = "max_pages_reached"
    CANCELLED = "cancelled"
    FAILED = "failed"
    INTERRUPTED = "interrupted"

    @classmethod
    def from_str(cls, value: str) -> AuditStatus:
        """Parse status string safely or raise ValueError."""
        try:
            return cls(value.strip().lower())
        except (ValueError, AttributeError) as exc:
            valid = [s.value for s in cls]
            raise ValueError(f"Invalid audit status '{value}'. Must be one of: {valid}") from exc


@dataclass(slots=True)
class Project:
    """Represents an audit project profile targeting a domain."""

    id: str
    name: str
    domain: str
    created_at: str
    updated_at: str
    settings: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert project model to a JSON-serializable dictionary."""
        return {
            "id": self.id,
            "name": self.name,
            "domain": self.domain,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "settings": self.settings,
        }

    @classmethod
    def from_row(cls, row: Mapping[str, Any] | Any) -> Project:
        """Construct Project model from a SQLite row or dictionary."""
        data = dict(row)
        settings_raw = data.get("settings_json", "{}")
        if isinstance(settings_raw, str):
            try:
                settings = json.loads(settings_raw) if settings_raw else {}
            except (json.JSONDecodeError, TypeError):
                settings = {}
        elif isinstance(settings_raw, dict):
            settings = settings_raw
        else:
            settings = {}

        return cls(
            id=str(data["id"]),
            name=str(data["name"]),
            domain=str(data["domain"]),
            created_at=str(data["created_at"]),
            updated_at=str(data["updated_at"]),
            settings=settings,
        )


@dataclass(slots=True)
class AuditRun:
    """Represents a discrete crawl audit session and its outcome."""

    id: str
    project_id: str
    seed_url: str
    status: AuditStatus
    started_at: str
    completed_at: str | None
    config: CrawlConfig | dict[str, Any]
    stats: CrawlStats | dict[str, Any] = field(default_factory=CrawlStats)
    errors: list[str] = field(default_factory=list)
    discovered_urls: list[str] = field(default_factory=list)
    discovered_urls_count: int | None = None
    discovered_urls_complete: bool | None = None
    discovered_urls_sampled: bool | None = None

    def __post_init__(self) -> None:
        """Ensure public completeness contract defaults to persisted SQLite completeness."""
        if self.discovered_urls_complete is None:
            self.discovered_urls_complete = self.is_stored_discovered_urls_complete

    @property
    def total_discovered_urls(self) -> int:
        """Return the authoritative count of discovered URLs without forcing full list deserialization."""
        stats_count = 0
        if isinstance(self.stats, CrawlStats) and self.stats.urls_discovered is not None:
            stats_count = max(0, self.stats.urls_discovered)
        elif isinstance(self.stats, dict) and "urls_discovered" in self.stats:
            try:
                stats_count = max(0, int(self.stats["urls_discovered"]))
            except (ValueError, TypeError):
                stats_count = 0

        if self.discovered_urls_count is not None:
            persisted_count = max(0, self.discovered_urls_count)
        elif self.discovered_urls:
            persisted_count = len(self.discovered_urls)
        else:
            persisted_count = 0

        # If modern sampling metadata explicitly marks this record as sampled,
        # stats_count is the authoritative un-sampled total.
        if self.discovered_urls_sampled is True and stats_count > 0:
            return stats_count

        # For legacy records or unsampled collections, resolve conflicting evidence:
        # a record cannot have discovered fewer URLs than are physically present in its collection.
        return max(stats_count, persisted_count)

    @property
    def is_stored_discovered_urls_complete(self) -> bool:
        """Indicate whether the persisted SQLite record stores the complete discovered URL collection."""
        total = self.total_discovered_urls
        if total == 0:
            return True

        if self.discovered_urls_sampled is True:
            return False

        persisted_count = (
            self.discovered_urls_count
            if self.discovered_urls_count is not None
            else len(self.discovered_urls)
        )
        return persisted_count >= total

    @property
    def is_in_memory_discovered_urls_complete(self) -> bool:
        """Indicate whether the in-memory discovered_urls list currently holds the complete collection."""
        if not self.discovered_urls:
            return self.total_discovered_urls == 0
        return len(self.discovered_urls) >= self.total_discovered_urls

    @property
    def is_discovered_urls_complete(self) -> bool:
        """Backward-compatible alias for in-memory collection completeness."""
        return self.is_in_memory_discovered_urls_complete

    def to_dict(self) -> dict[str, Any]:
        """Convert audit run model to a JSON-serializable dictionary."""
        config_data = asdict(self.config) if isinstance(self.config, CrawlConfig) else self.config
        stats_data = asdict(self.stats) if isinstance(self.stats, CrawlStats) else self.stats

        return {
            "id": self.id,
            "project_id": self.project_id,
            "seed_url": self.seed_url,
            "status": self.status.value,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "config": config_data,
            "stats": stats_data,
            "errors": self.errors,
            "discovered_urls": self.discovered_urls,
            "discovered_urls_count": self.total_discovered_urls,
            "discovered_urls_complete": self.discovered_urls_complete,
        }

    @classmethod
    def from_row(
        cls,
        row: Mapping[str, Any] | Any,
        *,
        include_discovered_urls: bool = True,
    ) -> AuditRun:
        """Construct AuditRun model from a SQLite row or dictionary."""
        data = dict(row)
        status_raw = str(data["status"])
        status = AuditStatus.from_str(status_raw)

        # Deserialize config_json
        config_raw = data.get("config_json", "{}")
        if isinstance(config_raw, str):
            try:
                config_dict = json.loads(config_raw) if config_raw else {}
            except (json.JSONDecodeError, TypeError):
                config_dict = {}
        else:
            config_dict = config_raw if isinstance(config_raw, dict) else {}

        try:
            config: CrawlConfig | dict[str, Any] = CrawlConfig(**config_dict)
        except Exception:
            config = config_dict

        # Deserialize stats_json
        stats_raw = data.get("stats_json", "{}")
        if isinstance(stats_raw, str):
            try:
                stats_dict = json.loads(stats_raw) if stats_raw else {}
            except (json.JSONDecodeError, TypeError):
                stats_dict = {}
        else:
            stats_dict = stats_raw if isinstance(stats_raw, dict) else {}

        discovered_urls_sampled = stats_dict.get("discovered_urls_sampled")
        if discovered_urls_sampled is not None:
            discovered_urls_sampled = bool(discovered_urls_sampled)

        known_stats_fields = {
            "pages_crawled",
            "pages_success",
            "pages_failed",
            "pages_skipped",
            "urls_discovered",
            "internal_links_found",
            "external_links_found",
            "start_time",
            "end_time",
            "duration_seconds",
        }
        filtered_stats = {k: v for k, v in stats_dict.items() if k in known_stats_fields}
        try:
            stats: CrawlStats | dict[str, Any] = CrawlStats(**filtered_stats)
        except Exception:
            stats = stats_dict

        # Deserialize errors_json
        errors_raw = data.get("errors_json", "[]")
        if isinstance(errors_raw, str):
            try:
                errors = json.loads(errors_raw) if errors_raw else []
            except (json.JSONDecodeError, TypeError):
                errors = []
        else:
            errors = list(errors_raw) if isinstance(errors_raw, list) else []

        # Parse discovered_urls_count if present in row
        discovered_urls_count = None
        if "discovered_urls_count" in data and data["discovered_urls_count"] is not None:
            try:
                discovered_urls_count = int(data["discovered_urls_count"])
            except (ValueError, TypeError):
                discovered_urls_count = None

        # Parse discovered_urls_complete if explicitly provided
        discovered_urls_complete = None
        if "discovered_urls_complete" in data and data["discovered_urls_complete"] is not None:
            discovered_urls_complete = bool(data["discovered_urls_complete"])

        # Deserialize discovered_urls_json only if requested
        if not include_discovered_urls:
            discovered_urls = []
        else:
            disc_raw = data.get("discovered_urls_json", "[]")
            if isinstance(disc_raw, str):
                try:
                    discovered_urls = json.loads(disc_raw) if disc_raw else []
                except (json.JSONDecodeError, TypeError):
                    discovered_urls = []
            else:
                discovered_urls = list(disc_raw) if isinstance(disc_raw, list) else []

        if discovered_urls_count is None:
            if discovered_urls:
                discovered_urls_count = len(discovered_urls)
            elif isinstance(data.get("discovered_urls_json"), list):
                discovered_urls_count = len(data["discovered_urls_json"])

        return cls(
            id=str(data["id"]),
            project_id=str(data["project_id"]),
            seed_url=str(data["seed_url"]),
            status=status,
            started_at=str(data["started_at"]),
            completed_at=str(data["completed_at"]) if data.get("completed_at") else None,
            config=config,
            stats=stats,
            errors=errors,
            discovered_urls=discovered_urls,
            discovered_urls_count=discovered_urls_count,
            discovered_urls_complete=discovered_urls_complete,
            discovered_urls_sampled=discovered_urls_sampled,
        )


@dataclass(slots=True)
class PageRecord:
    """Represents a visited page stored in the pages table."""

    audit_run_id: str
    url: str
    final_url: str
    status_code: int | None
    id: int | None = None
    depth: int = 0
    content_type: str = ""
    response_time_ms: float = 0.0
    content_length: int = 0
    success: bool = True
    is_html: bool = True
    is_redirect: bool = False
    redirect_count: int = 0
    error: str | None = None
    error_type: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    redirect_history: list[dict[str, Any]] = field(default_factory=list)
    discovered_links: list[str] = field(default_factory=list)
    crawled_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Convert page record to a dictionary."""
        return {
            "id": self.id,
            "audit_run_id": self.audit_run_id,
            "url": self.url,
            "final_url": self.final_url,
            "status_code": self.status_code,
            "depth": self.depth,
            "content_type": self.content_type,
            "response_time_ms": self.response_time_ms,
            "content_length": self.content_length,
            "success": self.success,
            "is_html": self.is_html,
            "is_redirect": self.is_redirect,
            "redirect_count": self.redirect_count,
            "error": self.error,
            "error_type": self.error_type,
            "headers": self.headers,
            "redirect_history": self.redirect_history,
            "discovered_links": self.discovered_links,
            "crawled_at": self.crawled_at,
        }

    @classmethod
    def from_row(cls, row: Mapping[str, Any] | Any) -> PageRecord:
        """Construct PageRecord from a database row or dictionary."""
        data = dict(row)

        headers_raw = data.get("headers_json", "{}")
        try:
            headers = json.loads(headers_raw) if isinstance(headers_raw, str) else dict(headers_raw)
        except Exception:
            headers = {}

        redirs_raw = data.get("redirect_history_json", "[]")
        try:
            redirects = (
                json.loads(redirs_raw) if isinstance(redirs_raw, str) else list(redirs_raw)
            )
        except Exception:
            redirects = []

        disc_raw = data.get("discovered_links_json", "[]")
        try:
            disc_links = json.loads(disc_raw) if isinstance(disc_raw, str) else list(disc_raw)
        except Exception:
            disc_links = []

        return cls(
            id=int(data["id"]) if data.get("id") is not None else None,
            audit_run_id=str(data["audit_run_id"]),
            url=str(data["url"]),
            final_url=str(data["final_url"]),
            status_code=int(data["status_code"]) if data.get("status_code") is not None else None,
            depth=int(data.get("depth", 0)),
            content_type=str(data.get("content_type", "")),
            response_time_ms=float(data.get("response_time_ms", 0.0)),
            content_length=int(data.get("content_length", 0)),
            success=bool(data.get("success", 1)),
            is_html=bool(data.get("is_html", 1)),
            is_redirect=bool(data.get("is_redirect", 0)),
            redirect_count=int(data.get("redirect_count", 0)),
            error=str(data["error"]) if data.get("error") else None,
            error_type=str(data["error_type"]) if data.get("error_type") else None,
            headers=headers,
            redirect_history=redirects,
            discovered_links=disc_links,
            crawled_at=str(data.get("crawled_at", "")),
        )

    @classmethod
    def from_crawled_page(
        cls,
        audit_run_id: str,
        page: CrawledPage,
        *,
        crawled_at: str | None = None,
    ) -> PageRecord:
        """Construct PageRecord from a crawler CrawledPage instance."""
        ct_lower = page.content_type.lower() if page.content_type else ""
        is_html = page.html_data is not None or (
            bool(ct_lower) and ("html" in ct_lower or "xhtml" in ct_lower)
        )
        is_redir = bool(page.redirect_history) or (
            page.status_code is not None and 300 <= page.status_code < 400
        )
        redirs = [asdict(r) for r in page.redirect_history]

        return cls(
            audit_run_id=audit_run_id,
            url=page.url,
            final_url=page.final_url,
            status_code=page.status_code,
            depth=page.depth,
            content_type=page.content_type or "",
            response_time_ms=page.response_time_ms,
            content_length=page.content_length,
            success=page.success,
            is_html=is_html,
            is_redirect=is_redir,
            redirect_count=len(page.redirect_history),
            error=page.error,
            error_type=page.error_type,
            headers=dict(page.headers),
            redirect_history=redirs,
            discovered_links=list(page.discovered_links),
            crawled_at=crawled_at or _now_utc(),
        )


@dataclass(slots=True)
class PageSeoMetadata:
    """Represents extracted on-page SEO signals in page_seo_metadata."""

    page_id: int
    audit_run_id: str
    title: str | None = None
    titles: list[str] = field(default_factory=list)
    meta_description: str | None = None
    meta_descriptions: list[str] = field(default_factory=list)
    canonical_url: str | None = None
    canonical_urls: list[str] = field(default_factory=list)
    headings: list[dict[str, Any]] = field(default_factory=list)
    h1_count: int = 0
    h2_count: int = 0
    h3_count: int = 0
    meta_robots: list[str] = field(default_factory=list)
    robots_directives: list[str] = field(default_factory=list)
    images: list[dict[str, Any]] = field(default_factory=list)
    images_count: int = 0
    images_missing_alt_count: int = 0
    images_empty_alt_count: int = 0
    hreflangs: list[dict[str, Any]] = field(default_factory=list)
    open_graph: dict[str, str] = field(default_factory=dict)
    twitter_card: dict[str, str] = field(default_factory=dict)
    lang: str | None = None
    charset: str | None = None
    viewport: str | None = None
    base_href: str | None = None
    text_content: str = ""
    word_count: int = 0
    text_sample: str = ""
    structured_data: list[dict[str, Any]] = field(default_factory=list)
    structured_data_raw: list[str] = field(default_factory=list)
    structured_data_errors: list[str] = field(default_factory=list)
    microdata_types: list[str] = field(default_factory=list)
    favicon_url: str | None = None
    manifest_url: str | None = None
    raw_canonical_urls: list[str] = field(default_factory=list)
    html_byte_size: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Convert SEO metadata record to a dictionary."""
        return {
            "page_id": self.page_id,
            "audit_run_id": self.audit_run_id,
            "title": self.title,
            "titles": self.titles,
            "meta_description": self.meta_description,
            "meta_descriptions": self.meta_descriptions,
            "canonical_url": self.canonical_url,
            "canonical_urls": self.canonical_urls,
            "headings": self.headings,
            "h1_count": self.h1_count,
            "h2_count": self.h2_count,
            "h3_count": self.h3_count,
            "meta_robots": self.meta_robots,
            "robots_directives": self.robots_directives,
            "images": self.images,
            "images_count": self.images_count,
            "images_missing_alt_count": self.images_missing_alt_count,
            "images_empty_alt_count": self.images_empty_alt_count,
            "hreflangs": self.hreflangs,
            "open_graph": self.open_graph,
            "twitter_card": self.twitter_card,
            "lang": self.lang,
            "charset": self.charset,
            "viewport": self.viewport,
            "base_href": self.base_href,
            "text_content": self.text_content,
            "word_count": self.word_count,
            "text_sample": self.text_sample,
            "structured_data": self.structured_data,
            "structured_data_raw": self.structured_data_raw,
            "structured_data_errors": self.structured_data_errors,
            "microdata_types": self.microdata_types,
            "favicon_url": self.favicon_url,
            "manifest_url": self.manifest_url,
            "raw_canonical_urls": self.raw_canonical_urls,
            "html_byte_size": self.html_byte_size,
        }

    @classmethod
    def from_row(cls, row: Mapping[str, Any] | Any) -> PageSeoMetadata:
        """Construct PageSeoMetadata from a database row or dictionary."""
        data = dict(row)

        def _parse_json(key: str, default: Any) -> Any:
            raw = data.get(key, default)
            if isinstance(raw, str):
                try:
                    return json.loads(raw) if raw else default
                except Exception:
                    return default
            return raw

        og_dict = _parse_json("open_graph_json", {})
        structured_data: list[dict[str, Any]] = []
        structured_data_raw: list[str] = []
        structured_data_errors: list[str] = []
        microdata_types: list[str] = []
        favicon_url: str | None = None
        manifest_url: str | None = None
        raw_canonical_urls: list[str] = []
        html_byte_size: int = 0
        cleaned_og: dict[str, str] = {}

        if isinstance(og_dict, dict):
            for k, v in og_dict.items():
                if k == "__structured_data__":
                    try:
                        structured_data = json.loads(v) if isinstance(v, str) else list(v)
                    except Exception:
                        structured_data = []
                elif k == "__structured_data_raw__":
                    try:
                        structured_data_raw = json.loads(v) if isinstance(v, str) else list(v)
                    except Exception:
                        structured_data_raw = []
                elif k == "__structured_data_errors__":
                    try:
                        structured_data_errors = json.loads(v) if isinstance(v, str) else list(v)
                    except Exception:
                        structured_data_errors = []
                elif k == "__microdata_types__":
                    try:
                        microdata_types = json.loads(v) if isinstance(v, str) else list(v)
                    except Exception:
                        microdata_types = []
                elif k == "__favicon_url__":
                    favicon_url = str(v) if v else None
                elif k == "__manifest_url__":
                    manifest_url = str(v) if v else None
                elif k == "__raw_canonical_urls__":
                    try:
                        raw_canonical_urls = json.loads(v) if isinstance(v, str) else list(v)
                    except Exception:
                        raw_canonical_urls = []
                elif k == "__html_byte_size__":
                    try:
                        html_byte_size = int(v)
                    except Exception:
                        html_byte_size = 0
                else:
                    cleaned_og[str(k)] = str(v)

        return cls(
            page_id=int(data["page_id"]),
            audit_run_id=str(data["audit_run_id"]),
            title=str(data["title"]) if data.get("title") else None,
            titles=_parse_json("titles_json", []),
            meta_description=(
                str(data["meta_description"]) if data.get("meta_description") else None
            ),
            meta_descriptions=_parse_json("meta_descriptions_json", []),
            canonical_url=str(data["canonical_url"]) if data.get("canonical_url") else None,
            canonical_urls=_parse_json("canonical_urls_json", []),
            headings=_parse_json("headings_json", []),
            h1_count=int(data.get("h1_count", 0)),
            h2_count=int(data.get("h2_count", 0)),
            h3_count=int(data.get("h3_count", 0)),
            meta_robots=_parse_json("meta_robots_json", []),
            robots_directives=_parse_json("robots_directives_json", []),
            images=_parse_json("images_json", []),
            images_count=int(data.get("images_count", 0)),
            images_missing_alt_count=int(data.get("images_missing_alt_count", 0)),
            images_empty_alt_count=int(data.get("images_empty_alt_count", 0)),
            hreflangs=_parse_json("hreflangs_json", []),
            open_graph=cleaned_og,
            twitter_card=_parse_json("twitter_card_json", {}),
            lang=str(data["lang"]) if data.get("lang") else None,
            charset=str(data["charset"]) if data.get("charset") else None,
            viewport=str(data["viewport"]) if data.get("viewport") else None,
            base_href=str(data["base_href"]) if data.get("base_href") else None,
            text_content=str(data.get("text_content", "")),
            word_count=int(data.get("word_count", 0)),
            text_sample=str(data.get("text_sample", "")),
            structured_data=structured_data,
            structured_data_raw=structured_data_raw,
            structured_data_errors=structured_data_errors,
            microdata_types=microdata_types,
            favicon_url=favicon_url,
            manifest_url=manifest_url,
            raw_canonical_urls=raw_canonical_urls,
            html_byte_size=html_byte_size,
        )

    @classmethod
    def from_parsed_html(
        cls,
        page_id: int,
        audit_run_id: str,
        html_data: ParsedHtml,
    ) -> PageSeoMetadata:
        """Construct PageSeoMetadata directly from a ParsedHtml extraction result."""
        headings_list = [{"level": h.level, "text": h.text} for h in html_data.headings]
        images_list = [asdict(img) for img in html_data.images]
        hreflangs_list = [{"lang": h.lang, "href": h.href} for h in html_data.hreflangs]

        missing_alt = sum(1 for img in html_data.images if img.is_missing_alt)
        empty_alt = sum(1 for img in html_data.images if img.is_empty_alt)

        text = html_data.text_content
        words = len(text.split()) if text else 0
        sample = text[:250] if text else ""

        return cls(
            page_id=page_id,
            audit_run_id=audit_run_id,
            title=html_data.title,
            titles=list(html_data.titles),
            meta_description=html_data.meta_description,
            meta_descriptions=list(html_data.meta_descriptions),
            canonical_url=html_data.canonical_url,
            canonical_urls=list(html_data.canonical_urls),
            headings=headings_list,
            h1_count=len(html_data.h1s),
            h2_count=len(html_data.h2s),
            h3_count=len(html_data.h3s),
            meta_robots=list(html_data.meta_robots),
            robots_directives=sorted(list(html_data.robots_directives)),
            images=images_list,
            images_count=len(html_data.images),
            images_missing_alt_count=missing_alt,
            images_empty_alt_count=empty_alt,
            hreflangs=hreflangs_list,
            open_graph=dict(html_data.open_graph),
            twitter_card=dict(html_data.twitter_card),
            lang=html_data.lang,
            charset=html_data.charset,
            viewport=html_data.viewport,
            base_href=html_data.base_href,
            text_content=text,
            word_count=words,
            text_sample=sample,
            structured_data=list(html_data.structured_data),
            structured_data_raw=list(html_data.structured_data_raw),
            structured_data_errors=list(html_data.structured_data_errors),
            microdata_types=list(html_data.microdata_types),
            favicon_url=html_data.favicon_url,
            manifest_url=html_data.manifest_url,
            raw_canonical_urls=list(html_data.raw_canonical_urls),
            html_byte_size=html_data.html_byte_size,
        )


@dataclass(slots=True)
class LinkRecord:
    """Represents a hyperlink record stored in the links table."""

    audit_run_id: str
    source_page_id: int
    url: str
    raw_href: str
    id: int | None = None
    target_page_id: int | None = None
    anchor_text: str = ""
    rel: str | None = None
    target_attr: str | None = None
    is_internal: bool = True
    is_nofollow: bool = False
    is_sponsored: bool = False
    is_ugc: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Convert link record to a dictionary."""
        return {
            "id": self.id,
            "audit_run_id": self.audit_run_id,
            "source_page_id": self.source_page_id,
            "target_page_id": self.target_page_id,
            "url": self.url,
            "raw_href": self.raw_href,
            "anchor_text": self.anchor_text,
            "rel": self.rel,
            "target_attr": self.target_attr,
            "is_internal": self.is_internal,
            "is_nofollow": self.is_nofollow,
            "is_sponsored": self.is_sponsored,
            "is_ugc": self.is_ugc,
        }

    @classmethod
    def from_row(cls, row: Mapping[str, Any] | Any) -> LinkRecord:
        """Construct LinkRecord from a database row or dictionary."""
        data = dict(row)
        return cls(
            id=int(data["id"]) if data.get("id") is not None else None,
            audit_run_id=str(data["audit_run_id"]),
            source_page_id=int(data["source_page_id"]),
            target_page_id=int(data["target_page_id"]) if data.get("target_page_id") else None,
            url=str(data["url"]),
            raw_href=str(data["raw_href"]),
            anchor_text=str(data.get("anchor_text", "")),
            rel=str(data["rel"]) if data.get("rel") else None,
            target_attr=str(data["target_attr"]) if data.get("target_attr") else None,
            is_internal=bool(data.get("is_internal", 1)),
            is_nofollow=bool(data.get("is_nofollow", 0)),
            is_sponsored=bool(data.get("is_sponsored", 0)),
            is_ugc=bool(data.get("is_ugc", 0)),
        )

    @classmethod
    def from_link_info(
        cls,
        audit_run_id: str,
        source_page_id: int,
        link: LinkInfo,
        *,
        target_page_id: int | None = None,
    ) -> LinkRecord:
        """Construct LinkRecord from a LinkInfo parser extraction object."""
        return cls(
            audit_run_id=audit_run_id,
            source_page_id=source_page_id,
            target_page_id=target_page_id,
            url=link.url,
            raw_href=link.raw_href,
            anchor_text=link.text,
            rel=link.rel,
            target_attr=link.target,
            is_internal=link.is_internal,
            is_nofollow=link.is_nofollow,
            is_sponsored=link.is_sponsored,
            is_ugc=link.is_ugc,
        )


@dataclass(slots=True)
class IssueRecord:
    """Represents an issue or diagnostic finding in the issues table."""

    audit_run_id: str
    code: str
    category: str
    severity: str
    message: str
    id: int | None = None
    page_id: int | None = None
    details: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Convert issue record to a dictionary."""
        return {
            "id": self.id,
            "audit_run_id": self.audit_run_id,
            "page_id": self.page_id,
            "code": self.code,
            "category": self.category,
            "severity": self.severity,
            "message": self.message,
            "details": self.details,
            "created_at": self.created_at,
        }

    @classmethod
    def from_row(cls, row: Mapping[str, Any] | Any) -> IssueRecord:
        """Construct IssueRecord from a database row or dictionary."""
        data = dict(row)
        details_raw = data.get("details_json", "{}")
        try:
            details = (
                json.loads(details_raw) if isinstance(details_raw, str) else dict(details_raw)
            )
        except Exception:
            details = {}

        return cls(
            id=int(data["id"]) if data.get("id") is not None else None,
            audit_run_id=str(data["audit_run_id"]),
            page_id=int(data["page_id"]) if data.get("page_id") is not None else None,
            code=str(data["code"]),
            category=str(data["category"]),
            severity=str(data["severity"]),
            message=str(data["message"]),
            details=details,
            created_at=str(data.get("created_at", "")),
        )


def is_eligible_subresource_url(url: str) -> bool:
    """Check if a subresource URL is an eligible, network-addressable HTTP(S) URL.

    Excludes data:, blob:, javascript:, relative fallbacks, and invalid schemes.
    """
    if not isinstance(url, str) or not url.strip():
        return False
    return is_valid_url(url.strip())


@dataclass(slots=True)
class SubresourceRecord:
    """Represents an embedded subresource stored in the subresources table."""

    audit_run_id: str
    page_id: int
    url: str
    raw_url: str
    tag: str
    attribute: str
    resource_type: str
    content_class: str
    id: int | None = None
    descriptor: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert subresource record to a dictionary."""
        return {
            "id": self.id,
            "audit_run_id": self.audit_run_id,
            "page_id": self.page_id,
            "url": self.url,
            "raw_url": self.raw_url,
            "tag": self.tag,
            "attribute": self.attribute,
            "resource_type": self.resource_type,
            "content_class": self.content_class,
            "descriptor": self.descriptor,
        }

    @classmethod
    def from_row(cls, row: Mapping[str, Any] | Any) -> SubresourceRecord:
        """Construct SubresourceRecord from a database row or dictionary."""
        data = dict(row)
        return cls(
            id=int(data["id"]) if data.get("id") is not None else None,
            audit_run_id=str(data["audit_run_id"]),
            page_id=int(data["page_id"]),
            url=str(data["url"]),
            raw_url=str(data["raw_url"]),
            tag=str(data["tag"]),
            attribute=str(data["attribute"]),
            resource_type=str(data["resource_type"]),
            content_class=str(data["content_class"]),
            descriptor=str(data["descriptor"]) if data.get("descriptor") is not None else None,
        )

    @classmethod
    def from_subresource_info(
        cls,
        audit_run_id: str,
        page_id: int,
        subresource: SubresourceInfo,
    ) -> SubresourceRecord:
        """Construct SubresourceRecord from a parser SubresourceInfo instance."""
        return cls(
            audit_run_id=audit_run_id,
            page_id=page_id,
            url=subresource.url,
            raw_url=subresource.raw_url,
            tag=subresource.tag,
            attribute=subresource.attribute,
            resource_type=subresource.resource_type,
            content_class=subresource.content_class,
            descriptor=subresource.descriptor,
        )


class CrawlQueueStatus(str, Enum):
    """Lifecycle status of a URL in the persistent crawl queue."""

    DISCOVERED = "discovered"
    QUEUED = "queued"
    CRAWLING = "crawling"
    CRAWLED = "crawled"
    EXCLUDED = "excluded"
    FAILED = "failed"
    DUPLICATE = "duplicate"


@dataclass(slots=True)
class CrawlQueueRecord:
    """Represents a discrete URL entry in the persistent crawl_queue table."""

    audit_run_id: str
    url: str
    depth: int = 0
    status: str = CrawlQueueStatus.DISCOVERED.value
    discovered_at: str = ""
    crawled_at: str | None = None
    http_status: int | None = None
    error_message: str | None = None
    retry_count: int = 0
    id: int | None = None

    def __post_init__(self) -> None:
        if not self.discovered_at:
            self.discovered_at = datetime.now(timezone.utc).isoformat()

    def to_dict(self) -> dict[str, Any]:
        """Convert queue entry to a serializable dictionary."""
        return {
            "id": self.id,
            "audit_run_id": self.audit_run_id,
            "url": self.url,
            "depth": self.depth,
            "status": self.status,
            "discovered_at": self.discovered_at,
            "crawled_at": self.crawled_at,
            "http_status": self.http_status,
            "error_message": self.error_message,
            "retry_count": self.retry_count,
        }

    @classmethod
    def from_row(cls, row: sqlite3.Row | dict[str, Any]) -> CrawlQueueRecord:
        """Construct record from a database row."""
        data = dict(row) if isinstance(row, sqlite3.Row) else row
        return cls(
            id=int(data["id"]) if data.get("id") is not None else None,
            audit_run_id=str(data["audit_run_id"]),
            url=str(data["url"]),
            depth=int(data["depth"]),
            status=str(data["status"]),
            discovered_at=str(data["discovered_at"]),
            crawled_at=str(data["crawled_at"]) if data.get("crawled_at") is not None else None,
            http_status=int(data["http_status"]) if data.get("http_status") is not None else None,
            error_message=str(data["error_message"]) if data.get("error_message") is not None else None,
            retry_count=int(data.get("retry_count", 0)),
        )


@dataclass(slots=True)
class SiteArtifactRecord:
    """Represents a site-level artifact fetched during an audit (robots.txt, llms.txt, sitemap)."""

    audit_run_id: str
    artifact_type: str
    url: str
    status_code: int | None = None
    content_type: str = ""
    content: str = ""
    parsed: dict[str, Any] = field(default_factory=dict)
    fetched_at: str = ""
    id: int | None = None

    def __post_init__(self) -> None:
        if not self.fetched_at:
            self.fetched_at = datetime.now(timezone.utc).isoformat()
        if self.parsed is None:
            self.parsed = {}

    def to_dict(self) -> dict[str, Any]:
        """Convert artifact record to a serializable dictionary."""
        return {
            "id": self.id,
            "audit_run_id": self.audit_run_id,
            "artifact_type": self.artifact_type,
            "url": self.url,
            "status_code": self.status_code,
            "content_type": self.content_type,
            "content": self.content,
            "parsed": self.parsed,
            "fetched_at": self.fetched_at,
        }

    @classmethod
    def from_row(cls, row: sqlite3.Row | dict[str, Any]) -> SiteArtifactRecord:
        """Construct SiteArtifactRecord from a database row."""
        data = dict(row) if isinstance(row, sqlite3.Row) else row
        parsed_raw = data.get("parsed_json")
        parsed_dict: dict[str, Any] = {}
        if isinstance(parsed_raw, str) and parsed_raw.strip():
            try:
                loaded = json.loads(parsed_raw)
                if isinstance(loaded, dict):
                    parsed_dict = loaded
            except json.JSONDecodeError:
                parsed_dict = {}
        return cls(
            id=int(data["id"]) if data.get("id") is not None else None,
            audit_run_id=str(data["audit_run_id"]),
            artifact_type=str(data["artifact_type"]),
            url=str(data["url"]),
            status_code=int(data["status_code"]) if data.get("status_code") is not None else None,
            content_type=str(data.get("content_type") or ""),
            content=str(data.get("content") or ""),
            parsed=parsed_dict,
            fetched_at=str(data["fetched_at"]),
        )

