"""Comprehensive offline unit tests for the HTML parser foundation module."""

from __future__ import annotations

from engine.crawler.html_parser import (
    Heading,
    HreflangInfo,
    ImageInfo,
    ParsedHtml,
    parse_html,
)


class TestTitleAndMetaDescription:
    """Tests for extracting page title and meta description."""

    def test_single_title_and_description(self):
        html = """
        <!DOCTYPE html>
        <html>
        <head>
            <title>   Professional SEO Audit - Home Page   </title>
            <meta name="description" content="Discover technical SEO issues on your website.">
        </head>
        <body><p>Content</p></body>
        </html>
        """
        parsed = parse_html(html, base_url="https://example.com")
        assert parsed.title == "Professional SEO Audit - Home Page"
        assert len(parsed.titles) == 1
        assert parsed.meta_description == "Discover technical SEO issues on your website."
        assert len(parsed.meta_descriptions) == 1

    def test_multiple_titles_and_descriptions(self):
        html = """
        <html>
        <head>
            <title>First Title</title>
            <title>Second Duplicate Title</title>
            <meta name="description" content="First description.">
            <meta name="Description" content="Second description.">
        </head>
        </html>
        """
        parsed = parse_html(html)
        assert parsed.title == "First Title"
        assert parsed.titles == ["First Title", "Second Duplicate Title"]
        assert parsed.meta_description == "First description."
        assert parsed.meta_descriptions == ["First description.", "Second description."]

    def test_title_with_html_entities(self):
        html = "<title>SEO &amp; Audit &mdash; Fast &amp; Reliable &#39;Tool&#39;</title>"
        parsed = parse_html(html)
        assert parsed.title == "SEO & Audit — Fast & Reliable 'Tool'"

    def test_missing_title_and_description(self):
        html = "<html><body><h1>Just a heading</h1></body></html>"
        parsed = parse_html(html)
        assert parsed.title is None
        assert parsed.titles == []
        assert parsed.meta_description is None
        assert parsed.meta_descriptions == []


class TestHeadings:
    """Tests for H1-H6 heading hierarchy and extraction."""

    def test_heading_hierarchy(self):
        html = """
        <body>
            <h1>Main Title of the Page</h1>
            <p>Some text</p>
            <h2>Section 1: Crawling</h2>
            <h3>Subsection 1.1: Links</h3>
            <h2>Section 2: Indexation</h2>
            <h4>Deep Subsection</h4>
            <h5>Level 5</h5>
            <h6>Level 6</h6>
        </body>
        """
        parsed = parse_html(html)
        assert len(parsed.headings) == 7
        assert parsed.h1s == ["Main Title of the Page"]
        assert parsed.h2s == ["Section 1: Crawling", "Section 2: Indexation"]
        assert parsed.h3s == ["Subsection 1.1: Links"]

        assert parsed.headings[0] == Heading(level=1, text="Main Title of the Page")
        assert parsed.headings[1] == Heading(level=2, text="Section 1: Crawling")
        assert parsed.headings[5] == Heading(level=5, text="Level 5")
        assert parsed.headings[6] == Heading(level=6, text="Level 6")

    def test_headings_with_nested_elements(self):
        html = """
        <h1>Welcome to <span>Our <em>Awesome</em> Website</span></h1>
        <h2>Section with <a href="/more">Link inside</a></h2>
        """
        parsed = parse_html(html)
        assert parsed.h1s == ["Welcome to Our Awesome Website"]
        assert parsed.h2s == ["Section with Link inside"]

    def test_multiple_h1_headings(self):
        html = """
        <h1>First Main Heading</h1>
        <p>Text</p>
        <h1>Second Main Heading (SEO antipattern)</h1>
        """
        parsed = parse_html(html)
        assert len(parsed.h1s) == 2
        assert parsed.h1s == ["First Main Heading", "Second Main Heading (SEO antipattern)"]

    def test_unclosed_headings_flush_correctly(self):
        html = """
        <h1>First Unclosed Heading
        <h2>Second Heading
        <p>Text</p>
        """
        parsed = parse_html(html)
        assert len(parsed.headings) == 2
        assert parsed.headings[0].level == 1
        assert parsed.headings[0].text == "First Unclosed Heading"
        assert parsed.headings[1].level == 2
        assert parsed.headings[1].text == "Second Heading"


class TestCanonicalUrl:
    """Tests for canonical link extraction."""

    def test_absolute_canonical_url(self):
        html = '<link rel="canonical" href="https://example.com/canonical-page/">'
        parsed = parse_html(html, base_url="https://example.com/page?query=1")
        assert parsed.canonical_url == "https://example.com/canonical-page/"
        assert parsed.canonical_urls == ["https://example.com/canonical-page/"]

    def test_relative_canonical_url_resolved(self):
        html = '<link rel="canonical" href="/resolved-canonical">'
        parsed = parse_html(html, base_url="https://example.com/sub/dir/")
        assert parsed.canonical_url == "https://example.com/resolved-canonical"

    def test_multiple_canonical_urls(self):
        html = """
        <link rel="canonical" href="https://example.com/first">
        <link rel="CANONICAL" href="https://example.com/second">
        """
        parsed = parse_html(html)
        assert parsed.canonical_url == "https://example.com/first"
        assert len(parsed.canonical_urls) == 2
        assert parsed.canonical_urls == ["https://example.com/first", "https://example.com/second"]

    def test_missing_canonical_url(self):
        html = "<html><head><title>Test</title></head></html>"
        parsed = parse_html(html)
        assert parsed.canonical_url is None
        assert parsed.canonical_urls == []


class TestMetaRobotsDirectives:
    """Tests for meta robots extraction and directive flags."""

    def test_standard_noindex_nofollow(self):
        html = '<meta name="robots" content="noindex, nofollow">'
        parsed = parse_html(html)
        assert parsed.is_noindex is True
        assert parsed.is_nofollow is True
        assert parsed.robots_directives == {"noindex", "nofollow"}
        assert parsed.meta_robots == ["noindex, nofollow"]

    def test_index_follow(self):
        html = '<meta name="robots" content="index, follow">'
        parsed = parse_html(html)
        assert parsed.is_noindex is False
        assert parsed.is_nofollow is False
        assert parsed.robots_directives == {"index", "follow"}

    def test_none_directive(self):
        # 'none' implies both noindex and nofollow
        html = '<meta name="robots" content="none">'
        parsed = parse_html(html)
        assert parsed.is_noindex is True
        assert parsed.is_nofollow is True

    def test_multiple_robots_tags(self):
        html = """
        <meta name="robots" content="noarchive, nosnippet">
        <meta name="googlebot" content="noindex">
        """
        parsed = parse_html(html)
        assert parsed.is_noindex is True
        assert parsed.is_nofollow is False
        assert "noarchive" in parsed.robots_directives
        assert "nosnippet" in parsed.robots_directives
        assert "noindex" in parsed.robots_directives
        assert len(parsed.meta_robots) == 2

    def test_missing_robots_defaults(self):
        parsed = parse_html("<html><body><p>Hello</p></body></html>")
        assert parsed.is_noindex is False
        assert parsed.is_nofollow is False
        assert parsed.meta_robots == []
        assert parsed.robots_directives == set()


class TestImagesAndAltAttributes:
    """Tests for image tag extraction and alt attribute analysis."""

    def test_image_with_alt(self):
        html = '<img src="/images/logo.png" alt="Company Logo" width="200" height="50">'
        parsed = parse_html(html, base_url="https://example.com")
        assert len(parsed.images) == 1
        img = parsed.images[0]
        assert isinstance(img, ImageInfo)
        assert img.src == "https://example.com/images/logo.png"
        assert img.raw_src == "/images/logo.png"
        assert img.alt == "Company Logo"
        assert img.is_missing_alt is False
        assert img.is_empty_alt is False
        assert img.width == "200"
        assert img.height == "50"

    def test_image_missing_alt_attribute(self):
        html = '<img src="https://example.com/banner.jpg">'
        parsed = parse_html(html)
        assert len(parsed.images) == 1
        img = parsed.images[0]
        assert img.alt is None
        assert img.is_missing_alt is True
        assert img.is_empty_alt is False
        assert len(parsed.missing_alt_images) == 1

    def test_image_with_empty_alt_attribute(self):
        html = '<img src="/spacer.gif" alt="">'
        parsed = parse_html(html, base_url="https://example.com")
        assert len(parsed.images) == 1
        img = parsed.images[0]
        assert img.alt == ""
        assert img.is_missing_alt is False
        assert img.is_empty_alt is True
        # Empty alt is intentional decorative image, not missing
        assert len(parsed.missing_alt_images) == 0

    def test_lazy_loaded_image_data_src(self):
        html = '<img data-src="/images/lazy.webp" alt="Lazy Image">'
        parsed = parse_html(html, base_url="https://example.com")
        assert len(parsed.images) == 1
        assert parsed.images[0].src == "https://example.com/images/lazy.webp"


class TestLinksAndAnchorText:
    """Tests for link extraction, internal/external classification, and anchor text."""

    def test_internal_and_external_links(self):
        html = """
        <a href="/about">About Us</a>
        <a href="https://example.com/contact/">Contact</a>
        <a href="https://external-partner.com/docs" rel="nofollow" target="_blank">Docs</a>
        <a href="https://sponsored-link.org" rel="sponsored nofollow">Partner</a>
        """
        parsed = parse_html(html, base_url="https://example.com")

        assert len(parsed.links) == 4
        assert len(parsed.internal_links) == 2
        assert len(parsed.external_links) == 2

        # Check internal link
        about_link = parsed.internal_links[0]
        assert about_link.url == "https://example.com/about"
        assert about_link.text == "About Us"
        assert about_link.is_internal is True
        assert about_link.is_nofollow is False

        # Check external nofollow link
        docs_link = parsed.external_links[0]
        assert docs_link.url == "https://external-partner.com/docs"
        assert docs_link.text == "Docs"
        assert docs_link.is_internal is False
        assert docs_link.is_nofollow is True
        assert docs_link.target == "_blank"

        # Check sponsored link
        sponsored_link = parsed.external_links[1]
        assert sponsored_link.is_sponsored is True
        assert sponsored_link.is_nofollow is True

    def test_subdomain_links(self):
        html = """
        <a href="https://blog.example.com/post">Blog</a>
        <a href="/store">Store</a>
        """
        # Without allow_subdomains, blog.example.com is external
        parsed_strict = parse_html(html, base_url="https://example.com", allow_subdomains=False)
        assert len(parsed_strict.internal_links) == 1
        assert len(parsed_strict.external_links) == 1
        assert parsed_strict.external_links[0].url == "https://blog.example.com/post"

        # With allow_subdomains=True, blog.example.com is internal
        parsed_sub = parse_html(html, base_url="https://example.com", allow_subdomains=True)
        assert len(parsed_sub.internal_links) == 2
        assert len(parsed_sub.external_links) == 0

    def test_image_inside_link_fallback_anchor_text(self):
        html = """
        <a href="/home">
            <img src="/logo.svg" alt="Company Brand Home">
        </a>
        """
        parsed = parse_html(html, base_url="https://example.com")
        assert len(parsed.links) == 1
        # Fallback to image alt text as anchor text
        assert parsed.links[0].text == "Company Brand Home"

    def test_non_http_and_anchor_links(self):
        html = """
        <a href="mailto:info@example.com">Email Us</a>
        <a href="tel:+1234567890">Call Us</a>
        <a href="javascript:void(0)">Do Nothing</a>
        <a name="section-bookmark">Anchor Target without href</a>
        """
        parsed = parse_html(html, base_url="https://example.com")
        # <a name="..."> without href is not a hyperlink
        assert len(parsed.links) == 3
        # Non-HTTP links are classified as external
        assert all(not link.is_internal for link in parsed.links)
        assert parsed.links[0].raw_href == "mailto:info@example.com"


class TestHtmlLanguageAndCharset:
    """Tests for language and character set detection."""

    def test_html_lang_attribute(self):
        parsed = parse_html('<html lang="en-US"><body></body></html>')
        assert parsed.lang == "en-us"

    def test_html_xml_lang_attribute(self):
        parsed = parse_html('<html xml:lang="de"><body></body></html>')
        assert parsed.lang == "de"

    def test_meta_charset_tag(self):
        parsed = parse_html('<head><meta charset="utf-8"></head>')
        assert parsed.charset == "utf-8"

    def test_meta_http_equiv_content_type_charset(self):
        html = (
            '<head><meta http-equiv="Content-Type" '
            'content="text/html; charset=ISO-8859-1"></head>'
        )
        parsed = parse_html(html)
        assert parsed.charset == "iso-8859-1"


class TestBaseHrefAndRichMetadata:
    """Tests for <base href>, hreflang, Open Graph, and Twitter Cards."""

    def test_base_href_resolution(self):
        html = """
        <head>
            <base href="https://cdn.example.com/assets/">
        </head>
        <body>
            <a href="subpage.html">Subpage</a>
            <img src="banner.png" alt="Banner">
        </body>
        """
        parsed = parse_html(html, base_url="https://example.com/")
        assert parsed.base_href == "https://cdn.example.com/assets/"
        assert parsed.links[0].url == "https://cdn.example.com/assets/subpage.html"
        assert parsed.images[0].src == "https://cdn.example.com/assets/banner.png"

    def test_hreflang_links(self):
        html = """
        <link rel="alternate" hreflang="es" href="/es/pagina">
        <link rel="alternate" hreflang="de" href="https://example.de/">
        """
        parsed = parse_html(html, base_url="https://example.com")
        assert len(parsed.hreflangs) == 2
        assert parsed.hreflangs[0] == HreflangInfo(
            lang="es", href="https://example.com/es/pagina"
        )
        assert parsed.hreflangs[1] == HreflangInfo(
            lang="de", href="https://example.de/"
        )

    def test_open_graph_and_twitter_cards(self):
        html = """
        <meta property="og:title" content="Social Media Title">
        <meta property="og:description" content="Social Description">
        <meta property="og:image" content="https://example.com/og.jpg">
        <meta name="twitter:card" content="summary_large_image">
        <meta name="twitter:site" content="@seoaudit">
        """
        parsed = parse_html(html)
        assert parsed.open_graph["og:title"] == "Social Media Title"
        assert parsed.open_graph["og:image"] == "https://example.com/og.jpg"
        assert parsed.twitter_card["twitter:card"] == "summary_large_image"
        assert parsed.twitter_card["twitter:site"] == "@seoaudit"

    def test_word_count_and_text_content(self):
        html = """
        <html>
        <head><title>Test</title><style>body { color: red; }</style></head>
        <body>
            <script>console.log("ignore this");</script>
            <h1>Heading Here</h1>
            <p>One two three four five words.</p>
        </body>
        </html>
        """
        parsed = parse_html(html)
        # Should not include script or style content in text
        assert "console.log" not in parsed.text_content
        assert "color: red" not in parsed.text_content
        assert "Heading Here" in parsed.text_content
        assert parsed.word_count >= 7


class TestMalformedAndEdgeCaseHtml:
    """Tests for graceful handling of malformed or unexpected HTML."""

    def test_completely_malformed_html(self):
        html = "<div><a href=/broken><img src=pic.jpg alt=incomplete><h1>No close</p>"
        parsed = parse_html(html, base_url="https://example.com")
        assert isinstance(parsed, ParsedHtml)
        assert len(parsed.links) == 1
        assert parsed.links[0].url == "https://example.com/broken"
        assert len(parsed.images) == 1
        assert parsed.images[0].alt == "incomplete"
        assert len(parsed.headings) == 1

    def test_empty_html_input(self):
        parsed = parse_html("")
        assert parsed.title is None
        assert parsed.headings == []
        assert parsed.links == []
        assert parsed.images == []
        assert parsed.word_count == 0

    def test_bytes_html_input(self):
        html_bytes = (
            b"<html><head><title>Bytes Test</title></head>"
            b"<body><h1>Hello</h1></body></html>"
        )
        parsed = parse_html(html_bytes)
        assert parsed.title == "Bytes Test"
        assert parsed.h1s == ["Hello"]
