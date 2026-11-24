"""Tests for the URL processing and normalization foundation module."""

from __future__ import annotations

import pytest

from engine.common.url_utils import (
    URLComponents,
    clean_query_parameters,
    get_hostname,
    get_url_depth,
    is_http_url,
    is_internal_url,
    is_same_domain,
    is_valid_url,
    normalize_url,
    parse_url,
    resolve_url,
    sanitize_seed_url,
    strip_fragment,
)


class TestURLValidation:
    """Tests for is_valid_url and is_http_url."""

    @pytest.mark.parametrize(
        "url",
        [
            "http://example.com",
            "https://example.com",
            "https://example.com/",
            "https://example.com/path",
            "https://example.com/path/to/resource.html",
            "https://example.com:8080/path",
            "http://example.com:80/path",
            "https://example.com:443/path",
            "https://sub.domain.example.com/path?query=1&b=2#section",
            "http://127.0.0.1",
            "http://127.0.0.1:8000/api",
            "http://[::1]:8080/test",
            "https://[2001:db8::1]/index.html",
            "http://localhost",
            "http://localhost:3000",
            "https://münchen.de/info",
            "https://xn--mnchen-3ya.de/info",
        ],
    )
    def test_valid_urls(self, url: str):
        assert is_valid_url(url) is True
        assert is_http_url(url) is True

    @pytest.mark.parametrize(
        "url",
        [
            "",
            "   ",
            "not-a-url",
            "/relative/path",
            "//protocol-relative.com",
            "ftp://example.com",
            "file:///C:/test.txt",
            "javascript:void(0)",
            "mailto:user@example.com",
            "tel:+1234567890",
            "data:text/html,<h1>Hello</h1>",
            "https://",
            "http://",
            "http:///path",
            "https://example.com:0",
            "https://example.com:65536",
            "https://example.com:notaport",
            "https://-invalid-.com",
            "https://..",
            "https://.example.com",
            "https://example..com",
            "https://[invalid-ipv6]",
            "https://example.com/with space",
            "https://example.com\n/path",
            "https://example.com\x00/path",
            None,  # type: ignore[arg-type]
            12345,  # type: ignore[arg-type]
        ],
    )
    def test_invalid_urls(self, url: str):
        assert is_valid_url(url) is False

    def test_is_http_url_scheme_only(self):
        assert is_http_url("http://anything") is True
        assert is_http_url("https://anything") is True
        assert is_http_url("ftp://example.com") is False
        assert is_http_url("javascript:alert(1)") is False
        assert is_http_url("") is False


class TestURLNormalization:
    """Tests for normalize_url."""

    def test_scheme_and_host_lowercasing(self):
        assert normalize_url("HTTP://EXAMPLE.COM/Page") == "http://example.com/Page"
        assert normalize_url("HTTPS://Sub.Example.COM/Path") == "https://sub.example.com/Path"

    def test_default_port_removal(self):
        assert normalize_url("http://example.com:80/path") == "http://example.com/path"
        assert normalize_url("https://example.com:443/path") == "https://example.com/path"

    def test_non_default_port_preservation(self):
        assert normalize_url("http://example.com:8080/path") == "http://example.com:8080/path"
        assert normalize_url("https://example.com:8443/path") == "https://example.com:8443/path"
        assert normalize_url("http://example.com:443/path") == "http://example.com:443/path"
        assert normalize_url("https://example.com:80/path") == "https://example.com:80/path"

    def test_empty_path_normalization(self):
        assert normalize_url("http://example.com") == "http://example.com/"
        assert normalize_url("https://example.com?q=1") == "https://example.com/?q=1"

    def test_path_dot_segments_and_slashes(self):
        assert normalize_url("https://example.com/a/b/../c") == "https://example.com/a/c"
        assert normalize_url("https://example.com/a/./b") == "https://example.com/a/b"
        assert normalize_url("https://example.com/a/b/../../c") == "https://example.com/c"
        assert normalize_url("https://example.com/../../../") == "https://example.com/"
        assert normalize_url("https://example.com/foo//bar///baz") == "https://example.com/foo/bar/baz"

    def test_trailing_slash_handling(self):
        # By default, preserve trailing slashes
        assert normalize_url("https://example.com/blog/") == "https://example.com/blog/"
        assert normalize_url("https://example.com/blog") == "https://example.com/blog"
        # When strip_trailing_slash=True
        assert (
            normalize_url("https://example.com/blog/", strip_trailing_slash=True)
            == "https://example.com/blog"
        )
        assert (
            normalize_url("https://example.com/", strip_trailing_slash=True)
            == "https://example.com/"
        )

    def test_percent_encoding_normalization(self):
        # Unreserved characters (%7E -> ~, %41%42%43 -> ABC)
        assert (
            normalize_url("https://example.com/%7Euser/%41%42%43")
            == "https://example.com/~user/ABC"
        )
        # Reserved characters are preserved with uppercase hex
        assert (
            normalize_url("https://example.com/path%20with%20spaces")
            == "https://example.com/path%20with%20spaces"
        )
        assert normalize_url("https://example.com/path%2fsub") == "https://example.com/path%2Fsub"

    def test_raw_spaces_encoded(self):
        assert (
            normalize_url("https://example.com/path with spaces")
            == "https://example.com/path%20with%20spaces"
        )

    def test_query_sorting(self):
        assert (
            normalize_url("https://example.com/search?c=3&a=1&b=2")
            == "https://example.com/search?a=1&b=2&c=3"
        )
        # Duplicate keys sorted deterministically
        assert (
            normalize_url("https://example.com/items?tag=seo&tag=audit&tag=crawler")
            == "https://example.com/items?tag=audit&tag=crawler&tag=seo"
        )

    def test_fragment_handling(self):
        # Fragment stripped by default
        assert normalize_url("https://example.com/page#section-1") == "https://example.com/page"
        # Fragment preserved if requested
        assert (
            normalize_url("https://example.com/page#section-1", remove_fragment=False)
            == "https://example.com/page#section-1"
        )

    def test_trailing_dot_hostname(self):
        assert normalize_url("https://example.com./path") == "https://example.com/path"

    def test_ipv6_normalization(self):
        assert normalize_url("https://[2001:db8::1]:443/test") == "https://[2001:db8::1]/test"
        assert normalize_url("https://[2001:db8::1]:8080/test") == "https://[2001:db8::1]:8080/test"

    def test_invalid_url_returns_none(self):
        assert normalize_url("ftp://example.com") is None
        assert normalize_url("javascript:alert(1)") is None
        assert normalize_url("not a url") is None
        assert normalize_url("https://") is None
        assert normalize_url(None) is None  # type: ignore[arg-type]


class TestURLResolution:
    """Tests for resolve_url against a base URL."""

    @pytest.fixture
    def base(self) -> str:
        return "https://example.com/blog/posts/index.html"

    def test_standard_relative_path(self, base: str):
        assert resolve_url(base, "article-1.html") == "https://example.com/blog/posts/article-1.html"

    def test_root_relative_path(self, base: str):
        assert resolve_url(base, "/about") == "https://example.com/about"
        assert resolve_url(base, "/contact/") == "https://example.com/contact/"

    def test_dot_relative_paths(self, base: str):
        assert resolve_url(base, "../authors") == "https://example.com/blog/authors"
        assert resolve_url(base, "../../about") == "https://example.com/about"

    def test_query_relative_url(self, base: str):
        assert (
            resolve_url(base, "?page=2&sort=date")
            == "https://example.com/blog/posts/index.html?page=2&sort=date"
        )

    def test_fragment_relative_url(self, base: str):
        # Strips fragment by default
        assert resolve_url(base, "#comments") == "https://example.com/blog/posts/index.html"
        # Preserves fragment when requested
        assert (
            resolve_url(base, "#comments", remove_fragment=False)
            == "https://example.com/blog/posts/index.html#comments"
        )

    def test_protocol_relative_url(self, base: str):
        assert (
            resolve_url(base, "//cdn.example.com/assets/app.js")
            == "https://cdn.example.com/assets/app.js"
        )

    def test_absolute_url(self, base: str):
        assert resolve_url(base, "https://other.com/page") == "https://other.com/page"
        assert resolve_url(base, "http://other.com/page") == "http://other.com/page"

    def test_empty_relative_url(self, base: str):
        assert resolve_url(base, "") == "https://example.com/blog/posts/index.html"

    def test_non_http_schemes_rejected(self, base: str):
        assert resolve_url(base, "javascript:void(0)") is None
        assert resolve_url(base, "mailto:contact@example.com") is None
        assert resolve_url(base, "tel:+1234567890") is None
        assert resolve_url(base, "data:text/plain;base64,SGVsbG8=") is None
        assert resolve_url(base, "ftp://files.example.com/dl") is None

    def test_invalid_base_or_target(self):
        assert resolve_url("not-a-valid-base", "/about") is None
        assert resolve_url("", "/about") is None
        assert resolve_url("https://example.com", None) is None  # type: ignore[arg-type]


class TestInternalURLClassification:
    """Tests for is_internal_url and is_same_domain."""

    def test_internal_urls(self):
        base = "https://example.com/home"
        assert is_internal_url("/about", base) is True
        assert is_internal_url("https://example.com/services", base) is True
        assert is_internal_url("http://example.com/services", base) is True
        assert is_internal_url("../contact", base) is True
        assert is_internal_url("?tab=1", base) is True

    def test_external_urls(self):
        base = "https://example.com"
        assert is_internal_url("https://google.com", base) is False
        assert is_internal_url("https://other-domain.org/path", base) is False
        assert is_internal_url("mailto:info@example.com", base) is False
        assert is_internal_url("javascript:void(0)", base) is False

    def test_subdomains(self):
        base = "https://example.com"
        # Disallowed by default
        assert is_internal_url("https://blog.example.com", base) is False
        assert is_internal_url("https://api.example.com", base) is False
        # Allowed when allow_subdomains=True
        assert is_internal_url("https://blog.example.com", base, allow_subdomains=True) is True
        assert (
            is_internal_url("https://shop.example.com/cart", base, allow_subdomains=True)
            is True
        )
        # Reverse subdomain check
        assert (
            is_internal_url(
                "https://example.com", "https://blog.example.com", allow_subdomains=True
            )
            is True
        )
        # Completely different domain is still False
        assert (
            is_internal_url("https://notexample.com", base, allow_subdomains=True)
            is False
        )

    def test_is_same_domain(self):
        assert is_same_domain("https://example.com/1", "http://example.com/2") is True
        assert is_same_domain("https://EXAMPLE.COM", "https://example.com:8080") is True
        assert is_same_domain("https://blog.example.com", "https://example.com") is False
        assert is_same_domain("invalid", "https://example.com") is False


class TestQueryAndFragmentHelpers:
    """Tests for clean_query_parameters and strip_fragment."""

    def test_clean_query_parameters(self):
        url = "https://example.com/page?utm_source=google&id=123&utm_medium=cpc&sort=asc"
        cleaned = clean_query_parameters(url, {"utm_source", "utm_medium"})
        assert cleaned == "https://example.com/page?id=123&sort=asc"

    def test_clean_all_query_parameters(self):
        url = "https://example.com/page?fbclid=xyz123"
        cleaned = clean_query_parameters(url, ["fbclid"])
        assert cleaned == "https://example.com/page"

    def test_clean_query_parameters_case_insensitivity(self):
        url = "https://example.com/page?UTM_SOURCE=ad&id=456"
        cleaned = clean_query_parameters(url, ["utm_source"], case_sensitive=False)
        assert cleaned == "https://example.com/page?id=456"

    def test_clean_query_parameters_invalid_url(self):
        assert clean_query_parameters("not-valid", ["utm_source"]) is None

    def test_strip_fragment(self):
        assert strip_fragment("https://example.com/page#heading") == "https://example.com/page"
        assert strip_fragment("https://example.com/page?q=1#top#sub") == "https://example.com/page?q=1"
        assert strip_fragment("https://example.com/page") == "https://example.com/page"
        assert strip_fragment("") == ""


class TestURLInspection:
    """Tests for get_hostname, get_url_depth, and parse_url."""

    def test_get_hostname(self):
        assert get_hostname("https://EXAMPLE.COM:8080/path") == "example.com"
        assert get_hostname("http://127.0.0.1:8000") == "127.0.0.1"
        assert get_hostname("invalid") is None

    def test_get_url_depth(self):
        assert get_url_depth("https://example.com") == 0
        assert get_url_depth("https://example.com/") == 0
        assert get_url_depth("https://example.com/about") == 1
        assert get_url_depth("https://example.com/about/") == 1
        assert get_url_depth("https://example.com/blog/seo/audit") == 3
        assert get_url_depth("https://example.com/blog/seo/audit.html") == 3
        assert get_url_depth("invalid") == 0

    def test_parse_url_success(self):
        components = parse_url("https://Example.COM:8443/products/item?color=blue#specs")
        assert isinstance(components, URLComponents)
        assert components.scheme == "https"
        assert components.host == "example.com"
        assert components.port == 8443
        assert components.path == "/products/item"
        assert components.query == "color=blue"
        assert components.fragment == "specs"
        assert components.raw_url == "https://Example.COM:8443/products/item?color=blue#specs"

    def test_parse_url_invalid(self):
        assert parse_url("ftp://example.com") is None
        assert parse_url("not a url") is None


class TestSanitizeSeedUrl:
    """Tests for sanitize_seed_url cleaning decorative symbols, quotes, and scheme handling."""

    def test_strips_decorative_arrows_and_spaces(self):
        assert sanitize_seed_url("https://↗ www.example-shop.com") == "https://www.example-shop.com"
        assert sanitize_seed_url("↗ www.example-shop.com") == "https://www.example-shop.com"
        assert sanitize_seed_url("→ example.com") == "https://example.com"
        assert sanitize_seed_url("🔗 https://example.com/about") == "https://example.com/about"

    def test_prepends_https_to_bare_domains(self):
        assert sanitize_seed_url("example.com") == "https://example.com"
        assert sanitize_seed_url("sub.domain.org/path") == "https://sub.domain.org/path"
        assert sanitize_seed_url("localhost:8080") == "https://localhost:8080"
        assert sanitize_seed_url("127.0.0.1:3000/api") == "https://127.0.0.1:3000/api"

    def test_preserves_explicit_http_scheme(self):
        assert sanitize_seed_url("http://example.com") == "http://example.com"
        assert sanitize_seed_url("http://localhost:8080/") == "http://localhost:8080/"

    def test_strips_wrapping_quotes_and_brackets(self):
        assert sanitize_seed_url("'https://example.com'") == "https://example.com"
        assert sanitize_seed_url('"https://example.com"') == "https://example.com"
        assert sanitize_seed_url("<https://example.com>") == "https://example.com"
        assert sanitize_seed_url("[https://example.com]") == "https://example.com"

    def test_preserves_unsupported_schemes_for_rejection(self):
        assert sanitize_seed_url("ftp://example.com/file") == "ftp://example.com/file"
        assert sanitize_seed_url("mailto:user@example.com") == "mailto:user@example.com"

    def test_invalid_and_empty_inputs(self):
        assert sanitize_seed_url("") == ""
        assert sanitize_seed_url("   ") == ""
        assert sanitize_seed_url("invalid-not-a-url") == "invalid-not-a-url"

