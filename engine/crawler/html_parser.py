"""HTML Parser foundation module for technical SEO auditing.

Extracts all core on-page SEO signals using Python's standard library html.parser:
- Page title and multiple title detection
- Meta description and multiple description detection
- H1-H6 heading hierarchy and structure
- Canonical URL and multiple canonical detection
- Meta robots directives (noindex, nofollow, etc.)
- Images, alt attributes, and missing alt detection
- Internal and external link classification with anchor text
- HTML language and character encoding
- Open Graph and Twitter Card metadata
- Resilient to malformed, incomplete, or unclosed HTML markup
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Final

from engine.common.url_utils import is_internal_url, resolve_url

# Tags whose inner content must be discarded from visible text and link anchors
IGNORED_TAGS: Final[frozenset[str]] = frozenset({
    "script",
    "style",
    "noscript",
    "template",
    "svg",
})

# Block-level elements that implicitly close unclosed headings and phrasing content
BLOCK_TAGS: Final[frozenset[str]] = frozenset({
    "address",
    "article",
    "aside",
    "blockquote",
    "div",
    "footer",
    "form",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "header",
    "hr",
    "main",
    "nav",
    "ol",
    "p",
    "pre",
    "section",
    "table",
    "ul",
})


@dataclass(frozen=True, slots=True)
class Heading:
    """Represents a heading tag (H1-H6) in the HTML document."""

    level: int
    text: str


@dataclass(frozen=True, slots=True)
class ImageInfo:
    """Represents an image element and its SEO metadata."""

    src: str
    raw_src: str
    alt: str | None
    title: str | None = None
    loading: str | None = None
    width: str | None = None
    height: str | None = None
    source_attribute: str | None = None

    @property
    def is_missing_alt(self) -> bool:
        """True if the alt attribute was completely omitted."""
        return self.alt is None

    @property
    def is_empty_alt(self) -> bool:
        """True if alt attribute exists but contains no text (e.g. alt="")."""
        return self.alt is not None and not self.alt.strip()


@dataclass(frozen=True, slots=True)
class LinkInfo:
    """Represents an anchor hyperlink and its relationship attributes."""

    url: str
    raw_href: str
    text: str
    rel: str | None = None
    target: str | None = None
    is_internal: bool = True
    is_nofollow: bool = False
    is_sponsored: bool = False
    is_ugc: bool = False


@dataclass(frozen=True, slots=True)
class HreflangInfo:
    """Represents an alternate language link (hreflang)."""

    lang: str
    href: str


@dataclass(frozen=True, slots=True)
class SubresourceInfo:
    """Represents an embedded subresource reference extracted from HTML."""

    url: str
    raw_url: str
    tag: str
    attribute: str
    resource_type: str
    content_class: str
    descriptor: str | None = None

    @property
    def is_active(self) -> bool:
        """True if the subresource belongs to the active mixed content classification."""
        return self.content_class == "active"


def parse_srcset(srcset_str: str) -> list[tuple[str, str | None]]:
    """Parse an HTML srcset attribute into a list of (url, descriptor) tuples.

    Handles whitespace variations, width/density descriptors (e.g. '1x', '2x', '640w'),
    and Data URLs containing commas in their payload.
    """
    candidates: list[tuple[str, str | None]] = []
    if not srcset_str or not srcset_str.strip():
        return candidates

    pos = 0
    n = len(srcset_str)

    while pos < n:
        # Skip leading whitespace and commas
        while pos < n and (srcset_str[pos].isspace() or srcset_str[pos] == ","):
            pos += 1
        if pos >= n:
            break

        # Collect characters until whitespace as candidate URL
        url_start = pos
        while pos < n and not srcset_str[pos].isspace():
            pos += 1
        raw_token = srcset_str[url_start:pos]

        # If token ends with comma, there is no descriptor
        if raw_token.endswith(","):
            url = raw_token.rstrip(",")
            if url:
                candidates.append((url, None))
            continue

        url = raw_token

        # Collect descriptor tokens until comma or end
        while pos < n and srcset_str[pos].isspace():
            pos += 1

        descriptor: str | None = None
        if pos < n and srcset_str[pos] != ",":
            desc_start = pos
            while pos < n and srcset_str[pos] != ",":
                pos += 1
            desc_val = srcset_str[desc_start:pos].strip()
            if desc_val:
                descriptor = desc_val

        # Skip comma
        if pos < n and srcset_str[pos] == ",":
            pos += 1

        if url:
            candidates.append((url, descriptor))

    return candidates


@dataclass(slots=True)
class ParsedHtml:
    """Comprehensive structured extraction result from an HTML document."""

    url: str
    titles: list[str] = field(default_factory=list)
    meta_descriptions: list[str] = field(default_factory=list)
    canonical_urls: list[str] = field(default_factory=list)
    headings: list[Heading] = field(default_factory=list)
    meta_robots: list[str] = field(default_factory=list)
    robots_directives: set[str] = field(default_factory=set)
    images: list[ImageInfo] = field(default_factory=list)
    links: list[LinkInfo] = field(default_factory=list)
    lang: str | None = None
    charset: str | None = None
    viewport: str | None = None
    base_href: str | None = None
    hreflangs: list[HreflangInfo] = field(default_factory=list)
    open_graph: dict[str, str] = field(default_factory=dict)
    twitter_card: dict[str, str] = field(default_factory=dict)
    text_content: str = ""
    subresources: list[SubresourceInfo] = field(default_factory=list)
    structured_data: list[dict[str, Any]] = field(default_factory=list)
    structured_data_raw: list[str] = field(default_factory=list)
    structured_data_errors: list[str] = field(default_factory=list)
    microdata_types: list[str] = field(default_factory=list)
    favicon_url: str | None = None
    manifest_url: str | None = None
    raw_canonical_urls: list[str] = field(default_factory=list)
    html_byte_size: int = 0

    @property
    def title(self) -> str | None:
        """Primary (first) page title."""
        return self.titles[0] if self.titles else None

    @property
    def meta_description(self) -> str | None:
        """Primary (first) meta description."""
        return self.meta_descriptions[0] if self.meta_descriptions else None

    @property
    def canonical_url(self) -> str | None:
        """Primary (first) canonical URL."""
        return self.canonical_urls[0] if self.canonical_urls else None

    @property
    def h1s(self) -> list[str]:
        """All H1 heading texts."""
        return [h.text for h in self.headings if h.level == 1]

    @property
    def h2s(self) -> list[str]:
        """All H2 heading texts."""
        return [h.text for h in self.headings if h.level == 2]

    @property
    def h3s(self) -> list[str]:
        """All H3 heading texts."""
        return [h.text for h in self.headings if h.level == 3]

    @property
    def internal_links(self) -> list[LinkInfo]:
        """All internal links pointing within the website's domain."""
        return [link for link in self.links if link.is_internal]

    @property
    def external_links(self) -> list[LinkInfo]:
        """All external links pointing outside the website's domain."""
        return [link for link in self.links if not link.is_internal]

    @property
    def is_noindex(self) -> bool:
        """True if robots directives specify noindex or none."""
        return bool({"noindex", "none"} & self.robots_directives)

    @property
    def is_nofollow(self) -> bool:
        """True if robots directives specify nofollow or none."""
        return bool({"nofollow", "none"} & self.robots_directives)

    @property
    def missing_alt_images(self) -> list[ImageInfo]:
        """Images missing the alt attribute entirely."""
        return [img for img in self.images if img.is_missing_alt]

    @property
    def active_subresources(self) -> list[SubresourceInfo]:
        """All extracted subresources classified as active mixed content."""
        return [res for res in self.subresources if res.is_active]

    @property
    def passive_subresources(self) -> list[SubresourceInfo]:
        """All extracted subresources classified as passive mixed content."""
        return [res for res in self.subresources if not res.is_active]

    @property
    def word_count(self) -> int:
        """Word count of the visible text content."""
        return len(self.text_content.split())


class SeoHtmlParser(HTMLParser):
    """Event-driven streaming HTML parser extracting SEO metadata."""

    def __init__(self, base_url: str = "", *, allow_subdomains: bool = False):
        super().__init__(convert_charrefs=True)
        self.document_url = base_url
        self.effective_base_url = base_url
        self.allow_subdomains = allow_subdomains

        # State tracking
        self._ignored_depth = 0
        self._media_context_stack: list[str] = []
        self._in_title = False
        self._title_parts: list[str] = []
        self._current_heading: tuple[int, list[str]] | None = None
        self._current_link: dict[str, Any] | None = None
        self._body_text_parts: list[str] = []

        # Collected data
        self.titles: list[str] = []
        self.meta_descriptions: list[str] = []
        self.canonical_urls: list[str] = []
        self.headings: list[Heading] = []
        self.meta_robots: list[str] = []
        self.robots_directives: set[str] = set()
        self.images: list[ImageInfo] = []
        self.links: list[LinkInfo] = []
        self.lang: str | None = None
        self.charset: str | None = None
        self.viewport: str | None = None
        self.base_href: str | None = None
        self.hreflangs: list[HreflangInfo] = []
        self.open_graph: dict[str, str] = {}
        self.twitter_card: dict[str, str] = {}
        self.subresources: list[SubresourceInfo] = []
        self._in_json_ld: bool = False
        self._json_ld_buffer: list[str] = []
        self.structured_data: list[dict[str, Any]] = []
        self.structured_data_raw: list[str] = []
        self.structured_data_errors: list[str] = []
        self.microdata_types: list[str] = []
        self.favicon_url: str | None = None
        self.manifest_url: str | None = None
        self.raw_canonical_urls: list[str] = []
        self.html_byte_size: int = 0

    def _flush_json_ld(self) -> None:
        raw_text = "".join(self._json_ld_buffer).strip()
        self._in_json_ld = False
        self._json_ld_buffer = []
        if not raw_text:
            return
        self.structured_data_raw.append(raw_text)
        try:
            parsed = json.loads(raw_text)
            if isinstance(parsed, dict):
                self.structured_data.append(parsed)
            elif isinstance(parsed, list):
                for item in parsed:
                    if isinstance(item, dict):
                        self.structured_data.append(item)
                    else:
                        self.structured_data.append({"@value": item})
        except Exception as exc:
            self.structured_data_errors.append(f"JSON-LD syntax error: {exc}")

    def _add_subresource(
        self,
        raw_url: str,
        tag: str,
        attribute: str,
        resource_type: str,
        content_class: str,
        descriptor: str | None = None,
    ) -> None:
        raw_cleaned = raw_url.strip()
        if not raw_cleaned:
            return
        resolved = resolve_url(self.effective_base_url, raw_cleaned) or raw_cleaned
        self.subresources.append(
            SubresourceInfo(
                url=resolved,
                raw_url=raw_cleaned,
                tag=tag,
                attribute=attribute,
                resource_type=resource_type,
                content_class=content_class,
                descriptor=descriptor,
            )
        )

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()

        # Handle <script> tags: subresource src, or JSON-LD body
        if tag_lower == "script":
            if self._ignored_depth == 0:
                for k, v in attrs:
                    if k.lower() == "src" and v:
                        raw_src = v.strip()
                        if raw_src:
                            self._add_subresource(
                                raw_url=raw_src,
                                tag="script",
                                attribute="src",
                                resource_type="script",
                                content_class="active",
                            )
                        break
            attrs_dict_init = {
                k.lower(): (v.strip() if v is not None else "") for k, v in attrs
            }
            type_val = attrs_dict_init.get("type", "").lower()
            if "application/ld+json" in type_val:
                self._in_json_ld = True
                self._json_ld_buffer = []
            self._ignored_depth += 1
            return

        # Handle ignored container elements
        if tag_lower in IGNORED_TAGS:
            self._ignored_depth += 1
            return

        if self._ignored_depth > 0:
            return

        # Implicitly close unclosed headings when any block element starts
        if tag_lower in BLOCK_TAGS and self._current_heading is not None:
            self._flush_current_heading()

        attrs_dict: dict[str, str] = {
            k.lower(): (v.strip() if v is not None else "") for k, v in attrs
        }

        # Microdata extraction (itemscope / itemtype)
        if "itemscope" in attrs_dict or "itemtype" in attrs_dict:
            itemtype = attrs_dict.get("itemtype", "").strip()
            if itemtype and itemtype not in self.microdata_types:
                self.microdata_types.append(itemtype)

        # Track media containers: <picture>, <video>, <audio>
        if tag_lower in ("picture", "video", "audio"):
            self._media_context_stack.append(tag_lower)

        # <html lang="...">
        if tag_lower == "html" and not self.lang:
            lang = attrs_dict.get("lang") or attrs_dict.get("xml:lang")
            if lang:
                self.lang = lang.lower()
            return

        # <base href="...">
        if tag_lower == "base" and not self.base_href:
            href = attrs_dict.get("href")
            if href:
                resolved_base = resolve_url(self.document_url, href) or href
                self.base_href = resolved_base
                self.effective_base_url = self.base_href
            return

        # <title>
        if tag_lower == "title":
            self._in_title = True
            self._title_parts = []
            return

        # <meta>
        if tag_lower == "meta":
            self._handle_meta_tag(attrs_dict)
            return

        # <link>
        if tag_lower == "link":
            self._handle_link_tag(attrs_dict)
            return

        # <h1> - <h6>
        if tag_lower in ("h1", "h2", "h3", "h4", "h5", "h6"):
            level = int(tag_lower[1])
            if self._current_heading is not None:
                self._flush_current_heading()
            self._current_heading = (level, [])
            return

        # <a>
        if tag_lower == "a":
            if self._current_link is not None:
                self._flush_current_link()

            has_href = "href" in attrs_dict
            raw_href = attrs_dict.get("href", "")
            self._current_link = {
                "has_href": has_href,
                "href": raw_href,
                "rel": attrs_dict.get("rel"),
                "target": attrs_dict.get("target"),
                "text_parts": [],
                "img_alts": [],
            }
            return

        # <img>
        if tag_lower == "img":
            self._handle_image_tag(attrs_dict, raw_attrs=attrs)
            return

        # <iframe>
        if tag_lower == "iframe":
            src_val = attrs_dict.get("src")
            if src_val:
                self._add_subresource(
                    raw_url=src_val,
                    tag="iframe",
                    attribute="src",
                    resource_type="iframe",
                    content_class="active",
                )
            return

        # <object>
        if tag_lower == "object":
            data_val = attrs_dict.get("data")
            if data_val:
                self._add_subresource(
                    raw_url=data_val,
                    tag="object",
                    attribute="data",
                    resource_type="object",
                    content_class="active",
                )
            return

        # <embed>
        if tag_lower == "embed":
            src_val = attrs_dict.get("src")
            if src_val:
                self._add_subresource(
                    raw_url=src_val,
                    tag="embed",
                    attribute="src",
                    resource_type="embed",
                    content_class="active",
                )
            return

        # <video>
        if tag_lower == "video":
            src_val = attrs_dict.get("src")
            if src_val:
                self._add_subresource(
                    raw_url=src_val,
                    tag="video",
                    attribute="src",
                    resource_type="video",
                    content_class="passive",
                )
            poster_val = attrs_dict.get("poster")
            if poster_val:
                self._add_subresource(
                    raw_url=poster_val,
                    tag="video",
                    attribute="poster",
                    resource_type="image",
                    content_class="passive",
                )
            return

        # <audio>
        if tag_lower == "audio":
            src_val = attrs_dict.get("src")
            if src_val:
                self._add_subresource(
                    raw_url=src_val,
                    tag="audio",
                    attribute="src",
                    resource_type="audio",
                    content_class="passive",
                )
            return

        # <source>
        if tag_lower == "source":
            media_ctx = self._media_context_stack[-1] if self._media_context_stack else None
            if media_ctx == "video":
                res_type = "video"
            elif media_ctx == "audio":
                res_type = "audio"
            else:
                res_type = "image"

            src_val = attrs_dict.get("src")
            if src_val:
                self._add_subresource(
                    raw_url=src_val,
                    tag="source",
                    attribute="src",
                    resource_type=res_type,
                    content_class="passive",
                )
            srcset_val = attrs_dict.get("srcset")
            if srcset_val:
                candidates = parse_srcset(srcset_val)
                for cand_url, desc in candidates:
                    self._add_subresource(
                        raw_url=cand_url,
                        tag="source",
                        attribute="srcset",
                        resource_type=res_type,
                        content_class="passive",
                        descriptor=desc,
                    )
            return

    def handle_endtag(self, tag: str) -> None:
        tag_lower = tag.lower()

        if tag_lower == "script" and self._in_json_ld:
            self._flush_json_ld()

        if tag_lower in IGNORED_TAGS:
            self._ignored_depth = max(0, self._ignored_depth - 1)
            return

        if self._ignored_depth > 0:
            return

        # Pop media containers when closed
        if tag_lower in ("picture", "video", "audio"):
            while tag_lower in self._media_context_stack:
                popped = self._media_context_stack.pop()
                if popped == tag_lower:
                    break
            return

        if tag_lower == "title" and self._in_title:
            self._in_title = False
            text = " ".join("".join(self._title_parts).split())
            if text:
                self.titles.append(text)
            self._title_parts = []
            return

        if tag_lower in ("h1", "h2", "h3", "h4", "h5", "h6"):
            if self._current_heading is not None and self._current_heading[0] == int(tag_lower[1]):
                self._flush_current_heading()
            return

        if tag_lower == "a" and self._current_link is not None:
            self._flush_current_link()
            return

    def handle_data(self, data: str) -> None:
        if self._in_json_ld:
            self._json_ld_buffer.append(data)

        if self._ignored_depth > 0:
            return

        if self._in_title:
            self._title_parts.append(data)

        if self._current_heading is not None:
            self._current_heading[1].append(data)

        if self._current_link is not None:
            self._current_link["text_parts"].append(data)

        self._body_text_parts.append(data)

    def _handle_meta_tag(self, attrs: dict[str, str]) -> None:
        name = attrs.get("name", "").lower()
        prop = attrs.get("property", "").lower()
        content = attrs.get("content", "").strip()
        http_equiv = attrs.get("http-equiv", "").lower()
        charset = attrs.get("charset", "").lower().strip()

        # Charset detection
        if charset and not self.charset:
            self.charset = charset
        elif http_equiv == "content-type" and content and not self.charset:
            if "charset=" in content.lower():
                parts = content.lower().split("charset=")
                if len(parts) > 1:
                    extracted = parts[1].split(";")[0].strip().strip("\"'")
                    if extracted:
                        self.charset = extracted

        # Meta description
        if name == "description" and content:
            self.meta_descriptions.append(content)

        # Meta robots
        if name in ("robots", "googlebot", "bingbot") and content:
            self.meta_robots.append(content)
            for token in content.split(","):
                directive = token.strip().lower()
                if directive:
                    self.robots_directives.add(directive)

        # Viewport
        if name == "viewport" and content and not self.viewport:
            self.viewport = content

        # Open Graph
        if prop.startswith("og:") and content:
            self.open_graph[prop] = content

        # Twitter Card
        if (name.startswith("twitter:") or prop.startswith("twitter:")) and content:
            key = name if name.startswith("twitter:") else prop
            self.twitter_card[key] = content

    def _handle_link_tag(self, attrs: dict[str, str]) -> None:
        rel = attrs.get("rel", "").lower()
        href = attrs.get("href", "").strip()
        hreflang = attrs.get("hreflang", "").lower().strip()

        if not href:
            return

        rel_tokens = rel.split()

        # Canonical URL
        if "canonical" in rel_tokens:
            self.raw_canonical_urls.append(href)
            resolved = resolve_url(self.effective_base_url, href) or href
            self.canonical_urls.append(resolved)

        # Alternate language (hreflang)
        if "alternate" in rel_tokens and hreflang:
            resolved_href = resolve_url(self.effective_base_url, href) or href
            self.hreflangs.append(HreflangInfo(lang=hreflang, href=resolved_href))

        # Stylesheet subresource
        if "stylesheet" in rel_tokens:
            self._add_subresource(
                raw_url=href,
                tag="link",
                attribute="href",
                resource_type="stylesheet",
                content_class="active",
            )

        # Favicon / Icons
        if any(tok in ("icon", "shortcut") for tok in rel_tokens) or "apple-touch-icon" in rel_tokens:
            resolved_icon = resolve_url(self.effective_base_url, href) or href
            if not self.favicon_url:
                self.favicon_url = resolved_icon
            self._add_subresource(
                raw_url=href,
                tag="link",
                attribute="href",
                resource_type="icon",
                content_class="passive",
            )

        # Web App Manifest
        if "manifest" in rel_tokens:
            resolved_manifest = resolve_url(self.effective_base_url, href) or href
            if not self.manifest_url:
                self.manifest_url = resolved_manifest
            self._add_subresource(
                raw_url=href,
                tag="link",
                attribute="href",
                resource_type="manifest",
                content_class="passive",
            )

    def _handle_image_tag(
        self,
        attrs: dict[str, str],
        raw_attrs: list[tuple[str, str | None]],
    ) -> None:
        src_val = attrs.get("src")
        data_src_val = attrs.get("data-src")

        if src_val:
            raw_src = src_val
            source_attribute = "src"
        elif data_src_val:
            raw_src = data_src_val
            source_attribute = "data-src"
        else:
            raw_src = ""
            source_attribute = None

        resolved_src = (
            resolve_url(self.effective_base_url, raw_src) or raw_src if raw_src else ""
        )

        # Distinguish between omitted alt (None) and empty alt (alt="")
        raw_names = {k.lower() for k, _ in raw_attrs}
        if "alt" in raw_names:
            alt_val = attrs.get("alt", "")
        else:
            alt_val = None

        img_info = ImageInfo(
            src=resolved_src,
            raw_src=raw_src,
            alt=alt_val,
            title=attrs.get("title"),
            loading=attrs.get("loading"),
            width=attrs.get("width"),
            height=attrs.get("height"),
            source_attribute=source_attribute,
        )
        self.images.append(img_info)

        # Subresource tracking for actual src
        if src_val:
            self._add_subresource(
                raw_url=src_val,
                tag="img",
                attribute="src",
                resource_type="image",
                content_class="passive",
            )

        # Subresource tracking for srcset candidates
        srcset_val = attrs.get("srcset")
        if srcset_val:
            candidates = parse_srcset(srcset_val)
            for cand_url, desc in candidates:
                self._add_subresource(
                    raw_url=cand_url,
                    tag="img",
                    attribute="srcset",
                    resource_type="image",
                    content_class="passive",
                    descriptor=desc,
                )

        if self._current_link is not None and alt_val:
            self._current_link["img_alts"].append(alt_val.strip())

    def _flush_current_heading(self) -> None:
        if self._current_heading is None:
            return
        level, parts = self._current_heading
        text = " ".join("".join(parts).split())
        self.headings.append(Heading(level=level, text=text))
        self._current_heading = None

    def _flush_current_link(self) -> None:
        if self._current_link is None:
            return
        link_data = self._current_link
        self._current_link = None

        if not link_data["has_href"]:
            return

        raw_href = link_data["href"]
        text = " ".join("".join(link_data["text_parts"]).split())
        # Use image alt as fallback anchor text if link has an image but no text
        if not text and link_data["img_alts"]:
            text = " ".join(link_data["img_alts"])

        resolved = resolve_url(self.effective_base_url, raw_href)
        if resolved:
            is_internal = is_internal_url(
                resolved, self.effective_base_url, allow_subdomains=self.allow_subdomains
            )
            final_url = resolved
        else:
            is_internal = False
            final_url = raw_href

        rel = link_data["rel"]
        rel_lower = (rel or "").lower()

        self.links.append(
            LinkInfo(
                url=final_url,
                raw_href=raw_href,
                text=text,
                rel=rel,
                target=link_data["target"],
                is_internal=is_internal,
                is_nofollow="nofollow" in rel_lower,
                is_sponsored="sponsored" in rel_lower,
                is_ugc="ugc" in rel_lower,
            )
        )

    def close(self) -> None:
        if self._in_json_ld:
            self._flush_json_ld()
        self._flush_current_heading()
        self._flush_current_link()
        if self._in_title and self._title_parts:
            text = " ".join("".join(self._title_parts).split())
            if text:
                self.titles.append(text)
            self._title_parts = []
        super().close()

    def build_result(self) -> ParsedHtml:
        """Construct a final ParsedHtml instance from the parsed state."""
        full_text = " ".join("".join(self._body_text_parts).split())
        return ParsedHtml(
            url=self.document_url,
            titles=self.titles,
            meta_descriptions=self.meta_descriptions,
            canonical_urls=self.canonical_urls,
            headings=self.headings,
            meta_robots=self.meta_robots,
            robots_directives=self.robots_directives,
            images=self.images,
            links=self.links,
            lang=self.lang,
            charset=self.charset,
            viewport=self.viewport,
            base_href=self.base_href,
            hreflangs=self.hreflangs,
            open_graph=self.open_graph,
            twitter_card=self.twitter_card,
            text_content=full_text,
            subresources=self.subresources,
            structured_data=self.structured_data,
            structured_data_raw=self.structured_data_raw,
            structured_data_errors=self.structured_data_errors,
            microdata_types=self.microdata_types,
            favicon_url=self.favicon_url,
            manifest_url=self.manifest_url,
            raw_canonical_urls=self.raw_canonical_urls,
            html_byte_size=self.html_byte_size,
        )


def parse_html(
    html: str | bytes,
    base_url: str = "",
    *,
    allow_subdomains: bool = False,
    encoding: str = "utf-8",
) -> ParsedHtml:
    """Parse HTML content and extract comprehensive SEO audit elements.

    Args:
        html: Raw HTML content as a string or bytes.
        base_url: The reference URL of the page for relative resolution.
        allow_subdomains: Whether subdomains of base_url are treated as internal links.
        encoding: Fallback encoding if bytes are supplied (default: 'utf-8').

    Returns:
        A structured ParsedHtml instance with all extracted SEO signals.
    """
    if isinstance(html, (bytes, bytearray)):
        byte_size = len(html)
        try:
            content = html.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            content = html.decode("utf-8", errors="replace")
    elif isinstance(html, str):
        content = html
        byte_size = len(html.encode("utf-8", errors="replace"))
    else:
        content = ""
        byte_size = 0

    parser = SeoHtmlParser(base_url=base_url, allow_subdomains=allow_subdomains)
    parser.html_byte_size = byte_size
    try:
        parser.feed(content)
    except Exception:
        pass
    finally:
        try:
            parser.close()
        except Exception:
            pass

    return parser.build_result()


__all__ = [
    "Heading",
    "HreflangInfo",
    "ImageInfo",
    "LinkInfo",
    "ParsedHtml",
    "SeoHtmlParser",
    "SubresourceInfo",
    "parse_html",
    "parse_srcset",
]
