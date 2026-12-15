"""URL processing, normalization, and validation utilities for the SEO crawler.

This module provides a robust, production-grade URL processing foundation
using only the Python standard library. It handles common SEO crawling concerns:
- Strict HTTP/HTTPS validation
- Safe relative link resolution against a base URL
- Canonical URL normalization (lowercase host, default ports, path dot-segments, trailing slashes)
- Query parameter sorting, encoding, and fragment stripping
- Domain and internal/external link classification
"""

from __future__ import annotations

import ipaddress
import re
import urllib.parse
from typing import Final, NamedTuple, Sequence

# Allowed protocols for SEO crawling
ALLOWED_SCHEMES: Final[frozenset[str]] = frozenset({"http", "https"})

# Standard default ports for allowed schemes
DEFAULT_PORTS: Final[dict[str, int]] = {"http": 80, "https": 443}

# Characters not permitted in valid crawlable URLs (ASCII control chars and whitespace)
_ILLEGAL_CHARS_PATTERN: Final[re.Pattern[str]] = re.compile(r"[\x00-\x1f\x7f\s]")

# Matches unreserved hex percent-encoded sequences (%XX)
_UNRESERVED_HEX_PATTERN: Final[re.Pattern[str]] = re.compile(r"%([0-9a-fA-F]{2})")

# Valid domain name label pattern (RFC 1035 / RFC 1123)
_DOMAIN_LABEL_PATTERN: Final[re.Pattern[str]] = re.compile(r"^(?!-)[a-zA-Z0-9-]{1,63}(?<!-)$")

# Set of byte values representing RFC 3986 unreserved characters (ALPHA / DIGIT / - / . / _ / ~)
_UNRESERVED_BYTES: Final[frozenset[int]] = frozenset(
    b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.~"
)


class URLComponents(NamedTuple):
    """Structured representation of parsed URL components."""

    scheme: str
    host: str
    port: int | None
    path: str
    query: str
    fragment: str
    raw_url: str


def _is_valid_host(host: str) -> bool:
    """Validate a hostname, which may be a domain name or IP address."""
    if not host or len(host) > 253:
        return False

    # Check for IPv6 (with or without enclosing brackets)
    raw_ipv6 = host[1:-1] if (host.startswith("[") and host.endswith("]")) else host
    try:
        ipaddress.IPv6Address(raw_ipv6)
        return True
    except ValueError:
        pass

    # Check for IPv4 address
    try:
        ipaddress.IPv4Address(host)
        return True
    except ValueError:
        pass

    # Check for domain name with labels
    cleaned_host = host[:-1] if host.endswith(".") else host
    if not cleaned_host:
        return False

    # Convert IDN to punycode for validation if non-ASCII
    try:
        ascii_host = cleaned_host.encode("idna").decode("ascii")
    except (UnicodeError, ValueError):
        return False

    labels = ascii_host.split(".")
    return all(_DOMAIN_LABEL_PATTERN.match(label) is not None for label in labels)


def _decode_unreserved_percent_encoding(text: str) -> str:
    """Decode percent-encoded sequences that represent RFC 3986 unreserved characters.

    Any reserved percent-encoded characters are preserved with uppercase hexadecimal digits.
    """

    def _repl(match: re.Match[str]) -> str:
        hex_val = match.group(1)
        byte_val = int(hex_val, 16)
        if byte_val in _UNRESERVED_BYTES:
            return chr(byte_val)
        return f"%{hex_val.upper()}"

    return _UNRESERVED_HEX_PATTERN.sub(_repl, text)


def _quote_path(path: str) -> str:
    """Quote any characters in path that must be percent-encoded (e.g. spaces).

    Safe characters include unreserved characters, sub-delimiters, and existing '%' escapes.
    """
    return urllib.parse.quote(path, safe="/:@!$&'()*+,;=-_.~%")


def _normalize_path_segments(path: str) -> str:
    """Resolve '.' and '..' dot segments and collapse consecutive slashes."""
    if not path or path == "/":
        return "/"

    # Preserve trailing slash if original path had one or ended with /. or /..
    has_trailing_slash = path.endswith(("/", "/.", "/.."))

    segments = path.split("/")
    resolved: list[str] = []

    for seg in segments:
        if not seg or seg == ".":
            continue
        if seg == "..":
            if resolved:
                resolved.pop()
        else:
            resolved.append(seg)

    normalized = "/" + "/".join(resolved)
    if has_trailing_slash and not normalized.endswith("/"):
        normalized += "/"

    return normalized


def is_valid_url(url: str) -> bool:
    """Check whether a URL is a valid, crawlable HTTP or HTTPS URL.

    Args:
        url: The URL string to validate.

    Returns:
        True if the URL has an HTTP/HTTPS scheme, valid host, and valid port; False otherwise.
    """
    if not isinstance(url, str) or not url.strip():
        return False

    trimmed = url.strip()
    if _ILLEGAL_CHARS_PATTERN.search(trimmed):
        return False

    try:
        parsed = urllib.parse.urlsplit(trimmed)
    except ValueError:
        return False

    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        return False

    host = parsed.hostname
    if not host or not _is_valid_host(host):
        return False

    try:
        if parsed.port is not None and not (1 <= parsed.port <= 65535):
            return False
    except ValueError:
        return False

    return True


def is_http_url(url: str) -> bool:
    """Check if the URL scheme is strictly http or https.

    Unlike is_valid_url, this is a lightweight scheme check and does not
    strictly validate full hostname labels.
    """
    if not isinstance(url, str) or not url.strip():
        return False
    try:
        parsed = urllib.parse.urlsplit(url.strip())
        return parsed.scheme.lower() in ALLOWED_SCHEMES
    except ValueError:
        return False


def get_hostname(url: str) -> str | None:
    """Extract the normalized, lowercased hostname from a URL.

    Args:
        url: The URL to inspect.

    Returns:
        The lowercased hostname without port or scheme, or None if invalid.
    """
    if not isinstance(url, str) or not url.strip():
        return None
    try:
        parsed = urllib.parse.urlsplit(url.strip())
        host = parsed.hostname
        if host and _is_valid_host(host):
            return host.lower()
    except ValueError:
        pass
    return None


def is_same_domain(url_a: str, url_b: str) -> bool:
    """Check whether two URLs have the exact same hostname.

    Args:
        url_a: First URL.
        url_b: Second URL.

    Returns:
        True if both URLs are valid and have identical hostnames, False otherwise.
    """
    host_a = get_hostname(url_a)
    host_b = get_hostname(url_b)
    if not host_a or not host_b:
        return False
    return host_a == host_b


def strip_fragment(url: str) -> str:
    """Remove the fragment identifier (#...) from a URL.

    Args:
        url: The URL string.

    Returns:
        The URL without any fragment identifier.
    """
    if not isinstance(url, str):
        return ""
    base, _, _ = url.partition("#")
    return base


_DECORATIVE_CHARS = " \t\r\n↗→▶►🔗🌐●•›»-*–—"
_OTHER_SCHEME_PATTERN = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.-]*)(://|:)")


def sanitize_seed_url(raw_url: str) -> str:
    """Sanitize and clean a user-supplied seed URL string.

    Strips leading and trailing decorative characters (arrows, bullets, icons, quotes,
    brackets), removes stray whitespace within the host, and ensures a standard http:// or
    https:// scheme is present when a bare domain or host is provided.

    Args:
        raw_url: User-entered or IPC-transmitted URL string.

    Returns:
        Sanitized URL string ready for validation and crawl scheduling.
    """
    if not isinstance(raw_url, str) or not raw_url.strip():
        return ""

    text = raw_url.strip().strip("'\"<>[]()")

    # 1. Check for supported http/https scheme (handles repeated schemes and decorative icons)
    scheme = None
    while True:
        matched = False
        for prefix in ("https://", "http://", "HTTPS://", "HTTP://"):
            if text.startswith(prefix):
                scheme = prefix.lower()
                text = text[len(prefix):].lstrip(_DECORATIVE_CHARS).rstrip(_DECORATIVE_CHARS)
                matched = True
                break
        if not matched:
            break

    if scheme is not None:
        parts = text.split("/", 1)
        host_part = "".join(parts[0].split())
        path_part = f"/{parts[1]}" if len(parts) > 1 else ""
        return f"{scheme}{host_part}{path_part}"

    # 2. Check for unsupported schemes (e.g. ftp://, mailto:) to preserve them for is_valid_url rejection
    m = _OTHER_SCHEME_PATTERN.match(text)
    if m and not (m.group(2) == ":" and text[m.end():m.end() + 1].isdigit()):
        return text

    # 3. No scheme present: strip decorative characters
    text = text.lstrip(_DECORATIVE_CHARS).rstrip(_DECORATIVE_CHARS)
    parts = text.split("/", 1)
    host_part = "".join(parts[0].split())
    path_part = f"/{parts[1]}" if len(parts) > 1 else ""

    # Only prepend https:// if host looks like a domain, IP, or localhost
    bare_host = host_part.split(":")[0].lower()
    if "." in bare_host or bare_host in ("localhost", "127.0.0.1") or bare_host.startswith("["):
        return f"https://{host_part}{path_part}"

    return f"{host_part}{path_part}"


def normalize_url(
    url: str,
    *,
    remove_fragment: bool = True,
    sort_query: bool = True,
    remove_default_port: bool = True,
    normalize_path: bool = True,
    lowercase_host: bool = True,
    strip_trailing_slash: bool = False,
) -> str | None:
    """Normalize a URL to canonical form for consistent deduplication and crawling.

    Transformations performed:
    - Lowercases scheme and host name.
    - Strips default ports (:80 for http, :443 for https).
    - Resolves path dot segments (/a/b/../c -> /a/c) and collapses duplicate slashes.
    - Decodes unreserved percent-encoded characters while uppercasing reserved ones.
    - Encodes unencoded characters like spaces to %20.
    - Sorts query parameters deterministically by key, then value.
    - Removes fragments by default.

    Args:
        url: The URL string to normalize.
        remove_fragment: If True, strips the URL fragment.
        sort_query: If True, sorts query parameters alphabetically.
        remove_default_port: If True, strips :80 from http and :443 from https.
        normalize_path: If True, resolves dot segments and cleans slashes.
        lowercase_host: If True, lowercases the hostname.
        strip_trailing_slash: If True, strips trailing slashes on non-root paths.

    Returns:
        The canonical normalized URL string, or None if the URL is invalid.
    """
    if not isinstance(url, str) or not url.strip():
        return None

    trimmed = url.strip()
    # Reject control characters
    if any(ord(c) < 32 or ord(c) == 127 for c in trimmed):
        return None

    try:
        parsed = urllib.parse.urlsplit(trimmed)
    except ValueError:
        return None

    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        return None

    host = parsed.hostname
    if not host or not _is_valid_host(host):
        return None

    if lowercase_host:
        host = host.lower()

    if host.endswith("."):
        host = host[:-1]

    # Preserve IPv6 brackets if applicable
    is_ipv6 = ":" in host and not host.startswith("[")
    formatted_host = f"[{host}]" if is_ipv6 else host

    try:
        port = parsed.port
    except ValueError:
        return None

    if port is not None:
        if not (1 <= port <= 65535):
            return None
        if remove_default_port and DEFAULT_PORTS.get(scheme) == port:
            netloc = formatted_host
        else:
            netloc = f"{formatted_host}:{port}"
    else:
        netloc = formatted_host

    # Path normalization
    raw_path = parsed.path
    if not raw_path:
        path = "/"
    elif normalize_path:
        path = _decode_unreserved_percent_encoding(raw_path)
        path = _quote_path(path)
        path = _normalize_path_segments(path)
    else:
        path = raw_path

    if strip_trailing_slash and len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")

    # Query string normalization
    query = parsed.query
    if query:
        pairs = urllib.parse.parse_qsl(query, keep_blank_values=True)
        if sort_query:
            pairs.sort(key=lambda kv: (kv[0], kv[1]))
        query = urllib.parse.urlencode(pairs, doseq=True)
    else:
        query = ""

    # Fragment handling
    fragment = "" if remove_fragment else parsed.fragment

    return urllib.parse.urlunsplit((scheme, netloc, path, query, fragment))


def resolve_url(
    base_url: str,
    relative_url: str,
    *,
    normalize: bool = True,
    remove_fragment: bool = True,
) -> str | None:
    """Resolve a relative URL against a base URL and validate the result.

    Non-HTTP schemes (e.g. javascript:, mailto:, tel:) and invalid links return None.

    Args:
        base_url: The absolute base URL.
        relative_url: The link found on the page (can be relative, protocol-relative, or absolute).
        normalize: If True, applies normalize_url to the resolved URL.
        remove_fragment: If True, discards fragment identifiers.

    Returns:
        The resolved URL string, or None if invalid or non-HTTP.
    """
    if not isinstance(base_url, str) or not isinstance(relative_url, str):
        return None

    clean_base = base_url.strip()
    clean_relative = relative_url.strip()

    if not clean_base or not is_http_url(clean_base):
        return None

    # Check if relative_url explicitly specifies a non-HTTP scheme
    try:
        rel_parsed = urllib.parse.urlsplit(clean_relative)
        if rel_parsed.scheme and rel_parsed.scheme.lower() not in ALLOWED_SCHEMES:
            return None
    except ValueError:
        return None

    try:
        joined = urllib.parse.urljoin(clean_base, clean_relative)
    except ValueError:
        return None

    if normalize:
        return normalize_url(joined, remove_fragment=remove_fragment)

    if remove_fragment:
        joined = strip_fragment(joined)

    return joined if is_valid_url(joined) else None


def is_internal_url(
    target_url: str,
    base_url: str,
    *,
    allow_subdomains: bool = False,
) -> bool:
    """Determine whether target_url is internal relative to base_url.

    Relative URLs are automatically resolved against base_url first.

    Args:
        target_url: The candidate target URL (relative or absolute).
        base_url: The reference base URL.
        allow_subdomains: If True, subdomains of base_url are also considered internal.

    Returns:
        True if target_url belongs to the same domain (or subdomain when allowed).
    """
    resolved = resolve_url(base_url, target_url, normalize=False)
    if not resolved:
        return False

    base_host = get_hostname(base_url)
    target_host = get_hostname(resolved)

    if not base_host or not target_host:
        return False

    if target_host == base_host:
        return True

    if allow_subdomains:
        if target_host.endswith(f".{base_host}"):
            return True
        if base_host.endswith(f".{target_host}"):
            return True

    return False


def clean_query_parameters(
    url: str,
    params_to_remove: set[str] | Sequence[str],
    *,
    case_sensitive: bool = False,
) -> str | None:
    """Remove specific query parameters (e.g. tracking parameters like utm_*) from a URL.

    Args:
        url: The URL to clean.
        params_to_remove: Collection of parameter names to strip.
        case_sensitive: Whether parameter name matching is case-sensitive.

    Returns:
        The URL with the specified query parameters removed, or None if the URL is invalid.
    """
    if not is_valid_url(url):
        return None

    parsed = urllib.parse.urlsplit(url.strip())
    if not parsed.query:
        return url

    remove_set = set(params_to_remove) if case_sensitive else {p.lower() for p in params_to_remove}

    pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    kept_pairs = [
        (k, v) for k, v in pairs if (k if case_sensitive else k.lower()) not in remove_set
    ]

    new_query = urllib.parse.urlencode(kept_pairs, doseq=True) if kept_pairs else ""
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, new_query, parsed.fragment)
    )


def get_url_depth(url: str) -> int:
    """Calculate the directory depth of a URL path.

    Examples:
        'https://example.com/' -> 0
        'https://example.com/about' -> 1
        'https://example.com/blog/seo/audit' -> 3
    """
    if not isinstance(url, str) or not is_valid_url(url):
        return 0
    try:
        parsed = urllib.parse.urlsplit(url.strip())
        path = parsed.path.strip("/")
        if not path:
            return 0
        return len(path.split("/"))
    except ValueError:
        return 0


def parse_url(url: str) -> URLComponents | None:
    """Parse a URL into structured URLComponents.

    Returns:
        A URLComponents tuple if the URL is a valid HTTP/HTTPS URL, or None.
    """
    if not is_valid_url(url):
        return None

    parsed = urllib.parse.urlsplit(url.strip())
    host = parsed.hostname or ""
    return URLComponents(
        scheme=parsed.scheme.lower(),
        host=host.lower(),
        port=parsed.port,
        path=parsed.path or "/",
        query=parsed.query,
        fragment=parsed.fragment,
        raw_url=url,
    )


TRACKING_QUERY_PARAMS: Final[frozenset[str]] = frozenset({
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "utm_id",
    "fbclid",
    "gclid",
    "gclsrc",
    "dclid",
    "msclkid",
    "yclid",
    "mc_eid",
    "mc_cid",
    "_ga",
    "_gl",
    "_hsenc",
    "_hsmi",
    "hsctatracking",
    "sessionid",
    "phpsessid",
    "jsessionid",
})


def strip_tracking_params(url: str) -> str:
    """Strip marketing and analytics tracking query parameters from a URL."""
    cleaned = clean_query_parameters(url, TRACKING_QUERY_PARAMS, case_sensitive=False)
    return cleaned if cleaned is not None else url


def is_url_trap(
    url: str,
    *,
    max_repeated_segments: int = 3,
    max_path_depth: int = 12,
) -> bool:
    """Detect if a URL exhibits characteristics of an endless crawling loop or trap.

    Checks:
    1. Path depth exceeding safety limit (e.g. > 12 subdirectories).
    2. Any directory segment repeating >= max_repeated_segments times.
    3. Alternating or consecutive looping segments (e.g. /a/b/a/b/ or /x/x/x/).
    """
    if not isinstance(url, str):
        return True
    try:
        parsed = urllib.parse.urlsplit(url.strip())
        path = parsed.path.strip("/")
        if not path:
            return False

        segments = [s.lower() for s in path.split("/") if s]
        if len(segments) > max_path_depth:
            return True

        # Check frequency of individual segments
        counts: dict[str, int] = {}
        for s in segments:
            counts[s] = counts.get(s, 0) + 1
            if counts[s] >= max_repeated_segments:
                return True

        # Check for consecutive or 2-cycle repetition
        for i in range(len(segments) - 1):
            if segments[i] == segments[i + 1]:
                return True
            if i + 3 < len(segments) and segments[i : i + 2] == segments[i + 2 : i + 4]:
                return True

        return False
    except Exception:
        return True


__all__ = [
    "ALLOWED_SCHEMES",
    "DEFAULT_PORTS",
    "TRACKING_QUERY_PARAMS",
    "URLComponents",
    "clean_query_parameters",
    "get_hostname",
    "get_url_depth",
    "is_http_url",
    "is_internal_url",
    "is_same_domain",
    "is_url_trap",
    "is_valid_url",
    "normalize_url",
    "parse_url",
    "resolve_url",
    "sanitize_seed_url",
    "strip_fragment",
    "strip_tracking_params",
]
