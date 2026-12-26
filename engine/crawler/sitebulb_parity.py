"""Sitebulb-Parity Public Diagnostics: Security Depth, Tech Stack, Cookies & Performance.

Zero external dependencies — operates strictly on publicly observable HTTP
headers and HTML DOM evidence. Clearly separates SEO-impacting observations
from informational security/privacy notes (never claims legal compliance or
penetration testing).
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

_EXTERNAL_SCRIPT_RE = re.compile(r"<script\b([^>]*)>", re.IGNORECASE)
_STYLESHEET_LINK_RE = re.compile(r"<link\b([^>]*)>", re.IGNORECASE)
_IMG_TAG_RE = re.compile(r"<img\b([^>]*)>", re.IGNORECASE)
_ATTR_RE = re.compile(r"([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*[\"']([^\"']*)[\"']")
_TAG_OPEN_RE = re.compile(r"<[a-zA-Z][a-zA-Z0-9]*\b")

_TECH_SIGNATURES: list[tuple[str, str, str, list[str], str]] = [
    # (name, category, source, substrings, confidence)
    ("Next.js", "Frontend Framework", "html", ["__next", "/_next/static/"], "high"),
    ("React", "JS Library", "html", ["data-reactroot", "__react"], "medium"),
    ("Vue.js / Nuxt", "Frontend Framework", "html", ["__nuxt", "/_nuxt/", "data-v-"], "high"),
    ("Angular", "Frontend Framework", "html", ["ng-version=", "_nghost-"], "high"),
    ("WordPress", "CMS", "html", ["/wp-content/", "/wp-includes/"], "high"),
    ("Shopify", "E-Commerce", "html", ["cdn.shopify.com", "shopify-section"], "high"),
    ("Tailwind CSS", "CSS Framework", "html", ["tailwind"], "low"),
    ("Bootstrap", "CSS Framework", "html", ["bootstrap.min.css", "bootstrap.bundle"], "high"),
    ("Google Tag Manager", "Tag Manager", "html", ["googletagmanager.com/gtm.js"], "high"),
    ("Google Analytics (GA4)", "Analytics", "html", ["googletagmanager.com/gtag/js", "gtag("], "high"),
    ("Cloudflare", "CDN", "header:server", ["cloudflare"], "high"),
    ("Vercel", "Hosting", "header:x-vercel-id", [""], "high"),
    ("Nginx", "Web Server", "header:server", ["nginx"], "high"),
    ("Apache", "Web Server", "header:server", ["apache"], "high"),
    ("JSON-LD Schema", "Structured Data", "html", ["application/ld+json"], "high"),
]

_CONSENT_HINTS = (
    "cookie-consent", "cookiebot", "onetrust", "didomi", "axeptio",
    "tarteaucitron", "accept cookies", "accepter les cookies", "موافقة على ملفات",
)


def _parse_attrs(attr_str: str) -> dict[str, str]:
    return {k.lower(): v for k, v in _ATTR_RE.findall(attr_str or "")}


def _lower_headers(headers: dict[str, Any] | None) -> dict[str, str]:
    if not isinstance(headers, dict):
        return {}
    out: dict[str, str] = {}
    for k, v in headers.items():
        lk = str(k).strip().lower()
        out[lk] = " ".join(str(x) for x in v) if isinstance(v, (list, tuple)) else str(v)
    return out


def analyze_security_depth(url: str, html: str, headers: dict[str, Any] | None) -> dict[str, Any]:
    """Check SRI on external CDN scripts/styles, server header leaks, and key security headers."""
    hdrs = _lower_headers(headers)
    host = (urlparse(url or "").netloc or "").lower()
    findings: list[dict[str, str]] = []

    # Server information exposure
    for h_name in ("server", "x-powered-by"):
        val = hdrs.get(h_name, "").strip()
        if val and re.search(r"\d+\.\d+", val):
            findings.append({
                "code": "leaks_server_version",
                "severity": "info",
                "evidence": f"{h_name}: {val}",
                "message": f"Response header '{h_name}' exposes software version information.",
            })
        elif val and h_name == "x-powered-by":
            findings.append({
                "code": "leaks_server_info",
                "severity": "info",
                "evidence": f"{h_name}: {val}",
                "message": f"Response header '{h_name}' discloses backend technology.",
            })

    # Security headers presence
    required_headers = [
        ("strict-transport-security", "missing_hsts"),
        ("x-content-type-options", "missing_x_content_type_options"),
        ("referrer-policy", "missing_referrer_policy"),
        ("content-security-policy", "missing_csp"),
    ]
    for h_key, code in required_headers:
        if h_key not in hdrs:
            findings.append({
                "code": code,
                "severity": "info",
                "evidence": f"{h_key} header absent",
                "message": f"Recommended HTTP security header '{h_key}' is missing.",
            })

    # SRI checks on external scripts and stylesheets
    scripts_missing_sri: list[str] = []
    for m in _EXTERNAL_SCRIPT_RE.finditer(html or ""):
        attrs = _parse_attrs(m.group(1))
        src = attrs.get("src", "").strip()
        if src.startswith(("http://", "https://")) and host and urlparse(src).netloc.lower() != host:
            if not attrs.get("integrity"):
                scripts_missing_sri.append(src)

    styles_missing_sri: list[str] = []
    for m in _STYLESHEET_LINK_RE.finditer(html or ""):
        attrs = _parse_attrs(m.group(1))
        rel = attrs.get("rel", "").lower()
        href = attrs.get("href", "").strip()
        if "stylesheet" in rel and href.startswith(("http://", "https://")) and host and urlparse(href).netloc.lower() != host:
            if not attrs.get("integrity"):
                styles_missing_sri.append(href)

    if scripts_missing_sri:
        findings.append({
            "code": "external_scripts_missing_sri",
            "severity": "info",
            "evidence": f"{len(scripts_missing_sri)} script(s)",
            "message": f"{len(scripts_missing_sri)} external script(s) lack Subresource Integrity (integrity attribute).",
        })
    if styles_missing_sri:
        findings.append({
            "code": "external_styles_missing_sri",
            "severity": "info",
            "evidence": f"{len(styles_missing_sri)} stylesheet(s)",
            "message": f"{len(styles_missing_sri)} external stylesheet(s) lack Subresource Integrity (integrity attribute).",
        })

    return {
        "url": url,
        "findings_count": len(findings),
        "scripts_missing_sri": scripts_missing_sri[:25],
        "styles_missing_sri": styles_missing_sri[:25],
        "findings": findings,
    }


def detect_tech_stack(html: str, headers: dict[str, Any] | None) -> list[dict[str, str]]:
    """Detect publicly observable technologies with explicit confidence levels."""
    low_html = (html or "").lower()
    hdrs = _lower_headers(headers)
    detected: list[dict[str, str]] = []

    for name, category, source, needles, conf in _TECH_SIGNATURES:
        if source == "html":
            matched = next((n for n in needles if n.lower() in low_html), None)
            if matched:
                detected.append({"name": name, "category": category, "evidence": f"HTML contains '{matched}'", "confidence": conf})
        elif source.startswith("header:"):
            h_name = source.split(":", 1)[1]
            if h_name in hdrs:
                val = hdrs[h_name]
                if not needles[0] or any(n.lower() in val.lower() for n in needles):
                    detected.append({"name": name, "category": category, "evidence": f"Header {h_name}: {val[:60]}", "confidence": conf})
    return detected


def analyze_cookies_and_consent(html: str, headers: dict[str, Any] | None) -> dict[str, Any]:
    """Non-invasive inspection of Set-Cookie attributes and consent banner presence."""
    hdrs = _lower_headers(headers)
    raw_set_cookie = ""
    if isinstance(headers, dict):
        vals = [
            v if isinstance(v, str) else "; ".join(str(x) for x in v)
            for k, v in headers.items()
            if str(k).strip().lower() == "set-cookie"
        ]
        raw_set_cookie = "\n".join(vals)

    cookies: list[dict[str, Any]] = []
    for line in [x.strip() for x in raw_set_cookie.splitlines() if x.strip()]:
        parts = [p.strip() for p in line.split(";") if p.strip()]
        if not parts or "=" not in parts[0]:
            continue
        name = parts[0].split("=", 1)[0].strip()
        flags = {p.lower() for p in parts[1:]}
        samesite = next((p.split("=", 1)[1] for p in parts[1:] if p.lower().startswith("samesite=")), None)
        domain = next((p.split("=", 1)[1] for p in parts[1:] if p.lower().startswith("domain=")), None)
        expires = next((p.split("=", 1)[1] for p in parts[1:] if p.lower().startswith("expires=")), None)
        cookies.append({
            "name": name,
            "secure": "secure" in flags,
            "http_only": "httponly" in flags,
            "same_site": samesite,
            "domain": domain,
            "expires": expires,
        })

    low_html = (html or "").lower()
    banner_hints = [h for h in _CONSENT_HINTS if h in low_html]
    return {
        "note": "Technical observation only — not legal compliance certification.",
        "cookie_count": len(cookies),
        "cookies": cookies,
        "consent_banner_detected": len(banner_hints) > 0,
        "consent_hints": banner_hints[:5],
        "has_cache_control": "cache-control" in hdrs,
    }


def analyze_performance_diagnostics(html: str, headers: dict[str, Any] | None) -> dict[str, Any]:
    """Publicly observable DOM & resource performance diagnostics (no fabricated CWV)."""
    hdrs = _lower_headers(headers)
    dom_nodes = len(_TAG_OPEN_RE.findall(html or ""))

    images_total = 0
    images_non_modern = 0
    images_missing_lazy = 0
    for m in _IMG_TAG_RE.finditer(html or ""):
        images_total += 1
        attrs = _parse_attrs(m.group(1))
        src = attrs.get("src", "").lower().split("?", 1)[0]
        if src.endswith((".jpg", ".jpeg", ".png", ".gif", ".bmp")):
            images_non_modern += 1
        if images_total > 2 and attrs.get("loading", "").lower() != "lazy":
            images_missing_lazy += 1

    render_blocking_scripts = 0
    for m in _EXTERNAL_SCRIPT_RE.finditer(html or ""):
        attrs = _parse_attrs(m.group(1))
        if attrs.get("src") and "defer" not in m.group(1).lower() and "async" not in m.group(1).lower() and attrs.get("type", "").lower() != "module":
            render_blocking_scripts += 1

    cache_ctrl = hdrs.get("cache-control", "")
    encoding = hdrs.get("content-encoding", "")
    return {
        "source": "public_http_and_html_only",
        "cwv_field_metrics": "unavailable",
        "dom_node_count": dom_nodes,
        "dom_excessive": dom_nodes > 1500,
        "images_total": images_total,
        "images_non_modern_format": images_non_modern,
        "images_lazy_load_candidates": images_missing_lazy,
        "render_blocking_scripts": render_blocking_scripts,
        "has_cache_control": bool(cache_ctrl),
        "cache_control": cache_ctrl or None,
        "content_encoding": encoding or None,
        "compressed": any(x in encoding.lower() for x in ("gzip", "br", "deflate")),
    }
