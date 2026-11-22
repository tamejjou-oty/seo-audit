"""Comprehensive offline unit tests for the HTML parser foundation module."""

from __future__ import annotations

from engine.crawler.html_parser import (
    Heading,
    HreflangInfo,
    ImageInfo,
    ParsedHtml,
    SubresourceInfo,
    parse_html,
    parse_srcset,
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
        assert parsed.images[0].source_attribute == "data-src"

    def test_image_source_attribute_tracking(self):
        """Verifies identification of whether URL was supplied by src or data-src."""
        html = """
        <img src="/img1.png" alt="src image">
        <img data-src="/img2.png" alt="data-src image">
        <img src="/img3.png" data-src="/img3-fallback.png" alt="both image">
        <img alt="no source">
        """
        parsed = parse_html(html, base_url="https://example.com")
        assert len(parsed.images) == 4

        # 1. src attribute supplies the URL
        assert parsed.images[0].source_attribute == "src"
        assert parsed.images[0].src == "https://example.com/img1.png"
        assert parsed.images[0].raw_src == "/img1.png"

        # 2. data-src fallback supplies the URL
        assert parsed.images[1].source_attribute == "data-src"
        assert parsed.images[1].src == "https://example.com/img2.png"
        assert parsed.images[1].raw_src == "/img2.png"

        # 3. Both present: actual src takes precedence
        assert parsed.images[2].source_attribute == "src"
        assert parsed.images[2].src == "https://example.com/img3.png"
        assert parsed.images[2].raw_src == "/img3.png"

        # 4. Neither present
        assert parsed.images[3].source_attribute is None
        assert parsed.images[3].src == ""
        assert parsed.images[3].raw_src == ""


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


class TestSrcsetTokenizer:
    """Tests for the WHATWG-compliant parse_srcset tokenizer."""

    def test_empty_and_whitespace(self):
        assert parse_srcset("") == []
        assert parse_srcset("   ") == []
        assert parse_srcset(",") == []
        assert parse_srcset(",,,") == []

    def test_single_candidate_without_descriptor(self):
        assert parse_srcset("pic.jpg") == [("pic.jpg", None)]
        assert parse_srcset("  pic.jpg  ") == [("pic.jpg", None)]
        assert parse_srcset("pic.jpg,") == [("pic.jpg", None)]

    def test_single_candidate_with_descriptor(self):
        assert parse_srcset("pic.jpg 1x") == [("pic.jpg", "1x")]
        assert parse_srcset("pic.jpg 400w") == [("pic.jpg", "400w")]
        assert parse_srcset("pic.jpg 1.5x") == [("pic.jpg", "1.5x")]

    def test_multiple_candidates_with_density_descriptors(self):
        result = parse_srcset("img-1x.jpg 1x, img-2x.jpg 2x")
        assert result == [("img-1x.jpg", "1x"), ("img-2x.jpg", "2x")]

    def test_multiple_candidates_with_width_descriptors(self):
        result = parse_srcset("pic-320.jpg 320w, pic-480.jpg 480w, pic-800.jpg 800w")
        assert result == [
            ("pic-320.jpg", "320w"),
            ("pic-480.jpg", "480w"),
            ("pic-800.jpg", "800w"),
        ]

    def test_mixed_descriptors_and_no_descriptors(self):
        result = parse_srcset("pic1.jpg, pic2.jpg 2x, pic3.jpg 3x")
        assert result == [
            ("pic1.jpg", None),
            ("pic2.jpg", "2x"),
            ("pic3.jpg", "3x"),
        ]

    def test_whitespace_and_newline_variations(self):
        raw = "\n\tpic1.jpg\t100w ,\n\tpic2.jpg\t200w \n"
        assert parse_srcset(raw) == [("pic1.jpg", "100w"), ("pic2.jpg", "200w")]

    def test_irregular_commas(self):
        assert parse_srcset(", a.jpg 1x, b.jpg 2x, ") == [("a.jpg", "1x"), ("b.jpg", "2x")]
        assert parse_srcset("a.jpg 1x,, b.jpg 2x") == [("a.jpg", "1x"), ("b.jpg", "2x")]

    def test_data_urls_with_descriptors(self):
        data_uri = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        raw = f"{data_uri} 1x, /img/hero.jpg 2x"
        result = parse_srcset(raw)
        assert len(result) == 2
        assert result[0] == (data_uri, "1x")
        assert result[1] == ("/img/hero.jpg", "2x")

    def test_data_urls_without_descriptors(self):
        data_uri = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        raw = f"{data_uri}, /img/hero.jpg"
        result = parse_srcset(raw)
        assert len(result) == 2
        assert result[0] == (data_uri, None)
        assert result[1] == ("/img/hero.jpg", None)


class TestSubresourceExtraction:
    """Tests for extracting embedded subresources into SubresourceInfo."""

    def test_script_subresources(self):
        html = """
        <!DOCTYPE html>
        <html>
        <head>
            <script src="/js/bundle.js"></script>
            <script type="module" src="https://cdn.example.com/app.js"></script>
            <script>console.log("inline script should not be extracted");</script>
        </head>
        <body>
            <script src="http://insecure.example.com/tracker.js" async></script>
        </body>
        </html>
        """
        parsed = parse_html(html, base_url="https://example.com/page")
        scripts = [r for r in parsed.subresources if r.resource_type == "script"]
        assert len(scripts) == 3

        assert scripts[0] == SubresourceInfo(
            url="https://example.com/js/bundle.js",
            raw_url="/js/bundle.js",
            tag="script",
            attribute="src",
            resource_type="script",
            content_class="active",
            descriptor=None,
        )
        assert scripts[0].is_active is True

        assert scripts[1] == SubresourceInfo(
            url="https://cdn.example.com/app.js",
            raw_url="https://cdn.example.com/app.js",
            tag="script",
            attribute="src",
            resource_type="script",
            content_class="active",
            descriptor=None,
        )

        assert scripts[2] == SubresourceInfo(
            url="http://insecure.example.com/tracker.js",
            raw_url="http://insecure.example.com/tracker.js",
            tag="script",
            attribute="src",
            resource_type="script",
            content_class="active",
            descriptor=None,
        )

    def test_stylesheet_subresources(self):
        html = """
        <html>
        <head>
            <link rel="stylesheet" href="/css/main.css">
            <link rel="Stylesheet Alternate" href="https://fonts.example.com/roboto.css">
            <link rel="canonical" href="https://example.com/page">
            <link rel="alternate" hreflang="es" href="https://example.com/es/page">
            <link rel="icon" href="/favicon.ico">
        </head>
        </html>
        """
        parsed = parse_html(html, base_url="https://example.com/page")
        stylesheets = [r for r in parsed.subresources if r.resource_type == "stylesheet"]
        assert len(stylesheets) == 2

        assert stylesheets[0] == SubresourceInfo(
            url="https://example.com/css/main.css",
            raw_url="/css/main.css",
            tag="link",
            attribute="href",
            resource_type="stylesheet",
            content_class="active",
            descriptor=None,
        )
        assert stylesheets[0].is_active is True

        assert stylesheets[1] == SubresourceInfo(
            url="https://fonts.example.com/roboto.css",
            raw_url="https://fonts.example.com/roboto.css",
            tag="link",
            attribute="href",
            resource_type="stylesheet",
            content_class="active",
            descriptor=None,
        )

    def test_iframe_object_and_embed_subresources(self):
        html = """
        <div>
            <iframe src="/embedded-frame.html" title="Frame"></iframe>
            <object data="http://insecure.example.com/widget.swf" type="application/x-shockwave-flash"></object>
            <embed src="/media/plugin.pdf" type="application/pdf">
        </div>
        """
        parsed = parse_html(html, base_url="https://example.com")
        active_res = parsed.active_subresources
        assert len(active_res) == 3

        assert active_res[0] == SubresourceInfo(
            url="https://example.com/embedded-frame.html",
            raw_url="/embedded-frame.html",
            tag="iframe",
            attribute="src",
            resource_type="iframe",
            content_class="active",
        )
        assert active_res[1] == SubresourceInfo(
            url="http://insecure.example.com/widget.swf",
            raw_url="http://insecure.example.com/widget.swf",
            tag="object",
            attribute="data",
            resource_type="object",
            content_class="active",
        )
        assert active_res[2] == SubresourceInfo(
            url="https://example.com/media/plugin.pdf",
            raw_url="/media/plugin.pdf",
            tag="embed",
            attribute="src",
            resource_type="embed",
            content_class="active",
        )

    def test_image_src_and_srcset_subresources(self):
        html = """
        <img src="/img/logo.png" alt="Logo">
        <img src="/img/hero.jpg" srcset="/img/hero-1x.jpg 1x, /img/hero-2x.jpg 2x" alt="Hero">
        <img data-src="/img/lazy.jpg" alt="Lazy without src">
        """
        parsed = parse_html(html, base_url="https://example.com")
        img_subresources = [r for r in parsed.subresources if r.tag == "img"]

        # Logo: 1 (src)
        # Hero: 3 (1 src + 2 srcset candidates)
        # Lazy: 0 (data-src must NOT be extracted into subresources)
        assert len(img_subresources) == 4

        # Verify logo
        assert img_subresources[0] == SubresourceInfo(
            url="https://example.com/img/logo.png",
            raw_url="/img/logo.png",
            tag="img",
            attribute="src",
            resource_type="image",
            content_class="passive",
            descriptor=None,
        )
        assert img_subresources[0].is_active is False

        # Verify hero src
        assert img_subresources[1] == SubresourceInfo(
            url="https://example.com/img/hero.jpg",
            raw_url="/img/hero.jpg",
            tag="img",
            attribute="src",
            resource_type="image",
            content_class="passive",
            descriptor=None,
        )

        # Verify hero srcset candidates
        assert img_subresources[2] == SubresourceInfo(
            url="https://example.com/img/hero-1x.jpg",
            raw_url="/img/hero-1x.jpg",
            tag="img",
            attribute="srcset",
            resource_type="image",
            content_class="passive",
            descriptor="1x",
        )
        assert img_subresources[3] == SubresourceInfo(
            url="https://example.com/img/hero-2x.jpg",
            raw_url="/img/hero-2x.jpg",
            tag="img",
            attribute="srcset",
            resource_type="image",
            content_class="passive",
            descriptor="2x",
        )

        # Verify ImageInfo compatibility
        assert len(parsed.images) == 3
        assert parsed.images[2].source_attribute == "data-src"

    def test_video_and_audio_subresources(self):
        html = """
        <video src="/videos/clip.mp4" poster="/images/poster.jpg">
            <source src="/videos/fallback.webm" type="video/webm">
        </video>
        <audio src="/audio/intro.mp3">
            <source src="/audio/intro.ogg" type="audio/ogg">
        </audio>
        """
        parsed = parse_html(html, base_url="https://example.com")
        assert len(parsed.subresources) == 5

        # video src
        assert parsed.subresources[0] == SubresourceInfo(
            url="https://example.com/videos/clip.mp4",
            raw_url="/videos/clip.mp4",
            tag="video",
            attribute="src",
            resource_type="video",
            content_class="passive",
        )
        # video poster (resource_type="image")
        assert parsed.subresources[1] == SubresourceInfo(
            url="https://example.com/images/poster.jpg",
            raw_url="/images/poster.jpg",
            tag="video",
            attribute="poster",
            resource_type="image",
            content_class="passive",
        )
        # source inside video
        assert parsed.subresources[2] == SubresourceInfo(
            url="https://example.com/videos/fallback.webm",
            raw_url="/videos/fallback.webm",
            tag="source",
            attribute="src",
            resource_type="video",
            content_class="passive",
        )
        # audio src
        assert parsed.subresources[3] == SubresourceInfo(
            url="https://example.com/audio/intro.mp3",
            raw_url="/audio/intro.mp3",
            tag="audio",
            attribute="src",
            resource_type="audio",
            content_class="passive",
        )
        # source inside audio
        assert parsed.subresources[4] == SubresourceInfo(
            url="https://example.com/audio/intro.ogg",
            raw_url="/audio/intro.ogg",
            tag="source",
            attribute="src",
            resource_type="audio",
            content_class="passive",
        )

    def test_picture_context_subresources(self):
        html = """
        <picture>
            <source srcset="/img/banner-wide.webp 1200w, /img/banner-medium.webp 800w" type="image/webp">
            <source srcset="/img/banner-wide.jpg" type="image/jpeg">
            <img src="/img/banner-fallback.jpg" alt="Banner">
        </picture>
        """
        parsed = parse_html(html, base_url="https://example.com")
        assert len(parsed.subresources) == 4

        # source 1, candidate 1
        assert parsed.subresources[0] == SubresourceInfo(
            url="https://example.com/img/banner-wide.webp",
            raw_url="/img/banner-wide.webp",
            tag="source",
            attribute="srcset",
            resource_type="image",
            content_class="passive",
            descriptor="1200w",
        )
        # source 1, candidate 2
        assert parsed.subresources[1] == SubresourceInfo(
            url="https://example.com/img/banner-medium.webp",
            raw_url="/img/banner-medium.webp",
            tag="source",
            attribute="srcset",
            resource_type="image",
            content_class="passive",
            descriptor="800w",
        )
        # source 2, candidate 1
        assert parsed.subresources[2] == SubresourceInfo(
            url="https://example.com/img/banner-wide.jpg",
            raw_url="/img/banner-wide.jpg",
            tag="source",
            attribute="srcset",
            resource_type="image",
            content_class="passive",
            descriptor=None,
        )
        # img fallback
        assert parsed.subresources[3] == SubresourceInfo(
            url="https://example.com/img/banner-fallback.jpg",
            raw_url="/img/banner-fallback.jpg",
            tag="img",
            attribute="src",
            resource_type="image",
            content_class="passive",
            descriptor=None,
        )

    def test_base_href_resolution(self):
        html = """
        <html>
        <head>
            <base href="https://cdn.example.org/assets/">
            <script src="app.js"></script>
            <link rel="stylesheet" href="style.css">
        </head>
        <body>
            <img src="logo.png">
        </body>
        </html>
        """
        parsed = parse_html(html, base_url="https://example.com/page")
        assert parsed.subresources[0].url == "https://cdn.example.org/assets/app.js"
        assert parsed.subresources[0].raw_url == "app.js"
        assert parsed.subresources[1].url == "https://cdn.example.org/assets/style.css"
        assert parsed.subresources[1].raw_url == "style.css"
        assert parsed.subresources[2].url == "https://cdn.example.org/assets/logo.png"
        assert parsed.subresources[2].raw_url == "logo.png"

    def test_protocol_relative_subresources(self):
        html = """
        <script src="//cdn.example.com/lib.js"></script>
        <link rel="stylesheet" href="//cdn.example.com/theme.css">
        """
        parsed = parse_html(html, base_url="https://example.com")
        assert parsed.subresources[0].url == "https://cdn.example.com/lib.js"
        assert parsed.subresources[0].raw_url == "//cdn.example.com/lib.js"
        assert parsed.subresources[1].url == "https://cdn.example.com/theme.css"
        assert parsed.subresources[1].raw_url == "//cdn.example.com/theme.css"

    def test_active_and_passive_properties(self):
        html = """
        <script src="/script.js"></script>
        <link rel="stylesheet" href="/style.css">
        <iframe src="/frame.html"></iframe>
        <img src="/pic.jpg">
        <video src="/vid.mp4"></video>
        <audio src="/sound.mp3"></audio>
        """
        parsed = parse_html(html, base_url="https://example.com")
        assert len(parsed.subresources) == 6
        assert len(parsed.active_subresources) == 3
        assert len(parsed.passive_subresources) == 3
        assert {r.resource_type for r in parsed.active_subresources} == {"script", "stylesheet", "iframe"}
        assert {r.resource_type for r in parsed.passive_subresources} == {"image", "video", "audio"}
