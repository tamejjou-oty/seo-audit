"""Server, DNS, SSL, HTTP, CDN, and Seed-Page Resource Diagnostics.

Stdlib-first, zero new paid dependencies, SSRF-safe, and strictly evidence-based.
Every check distinguishes:
- ``observed`` / ``calculated`` measurements
- ``unavailable`` / ``not_applicable``
- ``failed_to_measure`` (never converted into a false negative finding).

All outputs are persisted into the existing ``site_artifacts`` SQLite table
under ``artifact_type = "site_diagnostics"`` — zero database migrations required.
"""

from __future__ import annotations

import logging
import re
import socket
import ssl
import subprocess
import sys
import uuid
from collections import Counter
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any, Final
from urllib.parse import urljoin, urlsplit

logger = logging.getLogger(__name__)

_DOMAIN_RE: Final[re.Pattern[str]] = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$",
    re.IGNORECASE,
)

_EMAIL_RE: Final[re.Pattern[str]] = re.compile(
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
)

_DEPRECATED_TAGS: Final[frozenset[str]] = frozenset(
    {
        "acronym",
        "applet",
        "basefont",
        "big",
        "blink",
        "center",
        "dir",
        "font",
        "frame",
        "frameset",
        "isindex",
        "marquee",
        "menuitem",
        "nobr",
        "noembed",
        "noframes",
        "plaintext",
        "strike",
        "tt",
        "u",
        "xmp",
    }
)

_CDN_HEADER_SIGNATURES: Final[tuple[tuple[str, str, str], ...]] = (
    ("cf-ray", "", "Cloudflare"),
    ("cf-cache-status", "", "Cloudflare"),
    ("x-vercel-id", "", "Vercel Edge"),
    ("x-nf-request-id", "", "Netlify Edge"),
    ("x-amz-cf-id", "", "Amazon CloudFront"),
    ("x-amz-cf-pop", "", "Amazon CloudFront"),
    ("x-fastly-request-id", "", "Fastly"),
    ("x-served-by", "cache-", "Fastly"),
    ("x-akamai-transformed", "", "Akamai"),
    ("server", "cloudflare", "Cloudflare"),
    ("server", "bunnycdn", "BunnyCDN"),
    ("server", "sucuri", "Sucuri"),
    ("x-sucuri-id", "", "Sucuri"),
    ("x-azure-ref", "", "Azure Front Door"),
)

_KNOWN_SECURITY_HEADERS: Final[tuple[str, ...]] = (
    "strict-transport-security",
    "content-security-policy",
    "x-content-type-options",
    "referrer-policy",
    "permissions-policy",
    "x-frame-options",
)


class _DomAndAssetParser(HTMLParser):
    """Lightweight single-pass HTML parser counting DOM nodes, deprecated tags, and asset refs."""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.element_count = 0
        self.deprecated_counts: Counter[str] = Counter()
        self.scripts: list[str] = []
        self.stylesheets: list[str] = []
        self.images: list[str] = []
        self.fonts: list[str] = []
        self.other_resources: list[str] = []
        self.inline_script_text: list[str] = []
        self._in_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        self.element_count += 1
        if t in _DEPRECATED_TAGS:
            self.deprecated_counts[t] += 1
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if t == "script":
            src = attr_map.get("src", "").strip()
            if src:
                self.scripts.append(urljoin(self.base_url, src))
            else:
                self._in_script = True
        elif t == "link":
            rel = attr_map.get("rel", "").lower()
            href = attr_map.get("href", "").strip()
            as_attr = attr_map.get("as", "").lower()
            if not href:
                return
            full = urljoin(self.base_url, href)
            if "stylesheet" in rel:
                self.stylesheets.append(full)
            elif "preload" in rel and as_attr == "font":
                self.fonts.append(full)
            elif any(x in rel for x in ("icon", "manifest")):
                self.other_resources.append(full)
        elif t == "img":
            src = attr_map.get("src", "").strip()
            if src and not src.startswith("data:"):
                self.images.append(urljoin(self.base_url, src))

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script":
            self._in_script = False

    def handle_data(self, data: str) -> None:
        if self._in_script and len(self.inline_script_text) < 25:
            self.inline_script_text.append(data[:4000])


def _normalize_headers(headers: dict[str, Any] | None) -> dict[str, str]:
    if not isinstance(headers, dict):
        return {}
    return {str(k).lower(): str(v) for k, v in headers.items() if v is not None}


def detect_analytics_tags(html_text: str) -> list[str]:
    """Detect common analytics / tag-manager snippets in HTML."""
    low = html_text.lower()
    detected: list[str] = []
    if "googletagmanager.com/gtm.js" in low or "gtm-" in low:
        detected.append("Google Tag Manager")
    if "googletagmanager.com/gtag/js" in low or "google-analytics.com/" in low or "gtag(" in low:
        detected.append("Google Analytics")
    if "connect.facebook.net/" in low and "fbq(" in low:
        detected.append("Meta Pixel")
    if "plausible.io/js/" in low:
        detected.append("Plausible Analytics")
    if "matomo.js" in low or "piwik.js" in low:
        detected.append("Matomo")
    return detected


def detect_plaintext_emails_masked(html_text: str) -> dict[str, Any]:
    """Count plaintext email-like strings in HTML without exposing full addresses."""
    # Strip <script> and <style> blocks first so code tokens aren't over-counted.
    cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html_text, flags=re.IGNORECASE | re.DOTALL)
    visible = re.sub(r"<[^>]+>", " ", cleaned)
    matches = _EMAIL_RE.findall(visible)
    # Filter obvious image/file false positives like foo@2x.png
    real = [
        m for m in matches
        if not m.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif"))
    ]
    unique_count = len({m.lower() for m in real})
    return {
        "count": unique_count,
        "status": "found" if unique_count > 0 else "none_detected",
        "classification": "observed",
        "note": (
            "Full email addresses are intentionally masked to protect privacy."
            if unique_count > 0
            else "No plaintext email addresses detected in initial HTML."
        ),
    }


def classify_minification(content: str) -> str:
    """Conservative heuristic returning verified_minified / likely_minified / not_minified / unknown."""
    if not content or len(content) < 200:
        return "unknown"
    lines = content.splitlines()
    if len(lines) <= 3 and len(content) >= 200:
        return "likely_minified"
    avg_line = len(content) / max(1, len(lines))
    if avg_line >= 180.0:
        return "likely_minified"
    if avg_line < 90.0 and len(lines) >= 15:
        return "not_minified"
    return "unknown"


def check_security_headers(headers: dict[str, Any] | None) -> dict[str, Any]:
    """Inspect observed HTTP security and compression headers from seed page response."""
    h = _normalize_headers(headers)
    present: dict[str, str] = {}
    missing: list[str] = []
    for key in _KNOWN_SECURITY_HEADERS:
        if h.get(key):
            present[key] = h[key]
        else:
            missing.append(key)

    encoding = h.get("content-encoding", "").strip().lower() or "identity"
    return {
        "present": present,
        "missing": missing,
        "hsts_present": "strict-transport-security" in present,
        "hsts_value": present.get("strict-transport-security"),
        "content_encoding": encoding,
        "cache_control": h.get("cache-control"),
        "expires": h.get("expires"),
        "etag": h.get("etag"),
        "last_modified": h.get("last-modified"),
        "server": h.get("server"),
        "classification": "observed",
    }


def detect_cdn(headers: dict[str, Any] | None, asset_domains: list[str] | None = None, site_domain: str = "") -> dict[str, Any]:
    """Detect CDN usage from response headers and asset hostnames with confidence level."""
    h = _normalize_headers(headers)
    evidence: list[str] = []
    providers: set[str] = set()

    for hdr_key, hdr_sub, provider in _CDN_HEADER_SIGNATURES:
        val = h.get(hdr_key, "")
        if not val:
            continue
        if not hdr_sub or hdr_sub in val.lower():
            providers.add(provider)
            evidence.append(f"{hdr_key}: {val[:80]}")

    third_party_cdn_hosts = [
        d for d in (asset_domains or [])
        if any(tok in d.lower() for tok in ("cdn", "cloudflare", "cloudfront", "fastly", "akamai", "gstatic", "jsdelivr", "unpkg"))
        and d.lower() != site_domain.lower()
    ]

    if providers:
        return {
            "status": "confirmed",
            "providers": sorted(providers),
            "evidence": evidence[:10],
            "third_party_cdn_hosts": sorted(set(third_party_cdn_hosts))[:10],
            "classification": "observed",
        }
    if third_party_cdn_hosts:
        return {
            "status": "likely",
            "providers": [],
            "evidence": [f"Third-party CDN-like asset host: {d}" for d in sorted(set(third_party_cdn_hosts))[:5]],
            "third_party_cdn_hosts": sorted(set(third_party_cdn_hosts))[:10],
            "classification": "observed",
        }
    if h:
        return {
            "status": "not_detected",
            "providers": [],
            "evidence": ["No known CDN headers observed on seed response (absence of header does not prove no CDN is used)."],
            "third_party_cdn_hosts": [],
            "classification": "observed",
        }
    return {
        "status": "inconclusive",
        "providers": [],
        "evidence": ["No response headers available to evaluate CDN usage."],
        "third_party_cdn_hosts": [],
        "classification": "unavailable",
    }


def check_spf_record(domain: str, timeout_seconds: float = 5.0) -> dict[str, Any]:
    """Query DNS TXT records for SPF policy using nslookup (zero extra dependencies)."""
    clean_domain = domain.strip().lower().removeprefix("www.")
    if not clean_domain or not _DOMAIN_RE.match(clean_domain):
        return {
            "domain": clean_domain,
            "status": "not_applicable",
            "records": [],
            "classification": "not_applicable",
            "message": "Invalid or local domain for SPF DNS lookup.",
        }

    # Try dnspython first if available in environment.
    try:
        import dns.resolver  # type: ignore[import-not-found]

        resolver = dns.resolver.Resolver()
        resolver.lifetime = timeout_seconds
        answers = resolver.resolve(clean_domain, "TXT")
        txt_values = [
            "".join(part.decode("utf-8", errors="replace") for part in r.strings)
            for r in answers
        ]
        return _classify_spf_records(clean_domain, txt_values)
    except Exception as dns_exc:
        exc_name = type(dns_exc).__name__
        if exc_name == "NXDOMAIN":
            return {"domain": clean_domain, "status": "nxdomain", "records": [], "classification": "failed_to_measure", "message": "DNS NXDOMAIN returned."}
        if exc_name == "LifetimeTimeout":
            return {"domain": clean_domain, "status": "dns_timeout", "records": [], "classification": "failed_to_measure", "message": "DNS lookup timed out."}
        # Fall through to nslookup if dnspython is not installed.

    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": max(2.0, float(timeout_seconds)),
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x0800_0000)

    try:
        proc = subprocess.run(["nslookup", "-type=TXT", clean_domain], **kwargs)
    except subprocess.TimeoutExpired:
        return {"domain": clean_domain, "status": "dns_timeout", "records": [], "classification": "failed_to_measure", "message": "DNS TXT lookup timed out."}
    except Exception as exc:
        return {"domain": clean_domain, "status": "failed_to_measure", "records": [], "classification": "failed_to_measure", "message": f"DNS lookup unavailable: {exc}"}

    output = f"{proc.stdout}\n{proc.stderr}"
    low = output.lower()
    if "non-existent domain" in low or "nxdomain" in low:
        return {"domain": clean_domain, "status": "nxdomain", "records": [], "classification": "failed_to_measure", "message": "Domain not found (NXDOMAIN)."}
    if "timed out" in low or "no response from server" in low:
        return {"domain": clean_domain, "status": "dns_timeout", "records": [], "classification": "failed_to_measure", "message": "DNS server timed out."}

    quoted_lines = re.findall(r'"([^"]*)"', output)
    return _classify_spf_records(clean_domain, quoted_lines)


def _classify_spf_records(domain: str, txt_values: list[str]) -> dict[str, Any]:
    spf_records = [v.strip() for v in txt_values if v.strip().lower().startswith("v=spf1")]
    if len(spf_records) == 0:
        return {
            "domain": domain,
            "status": "missing",
            "records": [],
            "classification": "observed",
            "message": "No v=spf1 DNS TXT record found (email authentication / deliverability observation, not a direct Google ranking penalty).",
        }
    if len(spf_records) > 1:
        return {
            "domain": domain,
            "status": "multiple",
            "records": spf_records,
            "classification": "observed",
            "message": f"Found {len(spf_records)} SPF records; RFC 7208 permits only one.",
        }
    rec = spf_records[0]
    if any(tok in rec.lower() for tok in ("all", "include:", "a", "mx", "ip4:", "ip6:", "redirect=")):
        return {
            "domain": domain,
            "status": "valid",
            "records": [rec],
            "classification": "observed",
            "message": "Valid v=spf1 SPF record detected.",
        }
    return {
        "domain": domain,
        "status": "malformed",
        "records": [rec],
        "classification": "observed",
        "message": "SPF record appears incomplete or malformed.",
    }


def check_ssl_certificate(domain: str, port: int = 443, timeout_seconds: float = 5.0) -> dict[str, Any]:
    """Inspect the live TLS certificate metadata and expiration using Python stdlib."""
    clean_domain = domain.strip().lower()
    if not clean_domain or not _DOMAIN_RE.match(clean_domain):
        return {
            "domain": clean_domain,
            "status": "not_applicable",
            "classification": "not_applicable",
            "message": "Not a public domain suitable for TLS inspection.",
        }

    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((clean_domain, port), timeout=timeout_seconds) as sock:
            with ctx.wrap_socket(sock, server_hostname=clean_domain) as ssock:
                cert = ssock.getpeercert() or {}
                tls_ver = ssock.version() or ""
                cipher_info = ssock.cipher()
    except ssl.SSLCertVerificationError as exc:
        return {
            "domain": clean_domain,
            "status": "verification_failed",
            "classification": "observed",
            "message": f"TLS certificate verification failed: {exc}",
        }
    except (socket.timeout, TimeoutError):
        return {
            "domain": clean_domain,
            "status": "failed_to_measure",
            "classification": "failed_to_measure",
            "message": "TLS inspection timed out.",
        }
    except Exception as exc:
        return {
            "domain": clean_domain,
            "status": "failed_to_measure",
            "classification": "failed_to_measure",
            "message": f"TLS inspection unavailable: {exc}",
        }

    subject = dict(x[0] for x in cert.get("subject", ()))
    issuer = dict(x[0] for x in cert.get("issuer", ()))
    sans = [v for k, v in cert.get("subjectAltName", ()) if k == "DNS"]
    not_before = cert.get("notBefore", "")
    not_after = cert.get("notAfter", "")
    days_remaining: int | None = None
    status = "valid"
    if not_after:
        try:
            exp_dt = datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
            days_remaining = (exp_dt - datetime.now(timezone.utc)).days
            if days_remaining < 0:
                status = "expired"
            elif days_remaining <= 14:
                status = "expiring_soon"
        except Exception:
            pass

    return {
        "domain": clean_domain,
        "status": status,
        "subject_cn": subject.get("commonName", ""),
        "issuer": issuer.get("organizationName") or issuer.get("commonName") or "",
        "issuer_cn": issuer.get("commonName", ""),
        "san_hostnames": sans[:20],
        "not_before": not_before,
        "not_after": not_after,
        "days_remaining": days_remaining,
        "tls_version": tls_ver,
        "cipher": cipher_info[0] if cipher_info else "",
        "hostname_match": True,
        "classification": "observed",
    }


def check_custom_404(seed_url: str, http_client: Any, max_hops: int = 5) -> dict[str, Any]:
    """Probe a random nonexistent path on the target origin to verify 404 behavior."""
    parsed = urlsplit(seed_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {"status": "not_applicable", "classification": "not_applicable"}

    probe_path = f"/{uuid.uuid4()}"
    probe_url = f"{parsed.scheme}://{parsed.netloc}{probe_path}"
    try:
        resp = http_client.get(probe_url)
    except Exception as exc:
        return {
            "requested_url": probe_url,
            "status": "failed_to_measure",
            "classification": "failed_to_measure",
            "message": str(exc),
        }

    hops: list[dict[str, Any]] = []
    for h in getattr(resp, "redirect_history", None) or []:
        if isinstance(h, dict):
            hops.append({"url": h.get("url"), "status_code": h.get("status_code"), "target_url": h.get("target_url")})
        else:
            hops.append({
                "url": getattr(h, "url", None),
                "status_code": getattr(h, "status_code", None),
                "target_url": getattr(h, "target_url", None),
            })

    final_status = getattr(resp, "status_code", None)
    initial_status = hops[0]["status_code"] if hops and hops[0].get("status_code") else final_status
    if final_status == 404 and not hops:
        status = "proper_404"
    elif final_status == 404 and hops:
        status = "redirect_to_404"
    elif final_status == 200:
        status = "soft_404_200"
    elif final_status is None:
        status = "failed_to_measure"
    else:
        status = "other_status"

    return {
        "requested_url": probe_url,
        "initial_status": initial_status,
        "final_url": getattr(resp, "final_url", probe_url),
        "final_status": final_status,
        "redirect_chain": hops[:max_hops],
        "content_type": (getattr(resp, "headers", {}) or {}).get("content-type", ""),
        "status": status,
        "classification": "observed",
    }


def analyze_seed_page_resources(
    page_url: str,
    html_text: str,
    headers: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Analyze seed-page HTML size, DOM count, deprecated tags, emails, analytics, and asset counts."""
    parser = _DomAndAssetParser(page_url)
    try:
        parser.feed(html_text or "")
    except Exception:
        pass

    base_host = urlsplit(page_url).netloc.lower()
    html_bytes = len((html_text or "").encode("utf-8", errors="replace"))

    by_type_counts = {
        "html": 1,
        "javascript": len(set(parser.scripts)),
        "css": len(set(parser.stylesheets)),
        "images": len(set(parser.images)),
        "fonts": len(set(parser.fonts)),
        "other": len(set(parser.other_resources)),
    }
    all_asset_urls = (
        list(set(parser.scripts))
        + list(set(parser.stylesheets))
        + list(set(parser.images))
        + list(set(parser.fonts))
        + list(set(parser.other_resources))
    )
    domain_counts: Counter[str] = Counter()
    domain_counts[base_host] += 1
    for u in all_asset_urls:
        h = urlsplit(u).netloc.lower()
        if h:
            domain_counts[h] += 1

    first_party = domain_counts.get(base_host, 1)
    total_reqs = sum(by_type_counts.values())
    h_norm = _normalize_headers(headers)

    return {
        "html_byte_size": html_bytes,
        "html_kb": round(html_bytes / 1024.0, 2),
        "content_encoding": h_norm.get("content-encoding", "identity") or "identity",
        "dom_element_count": parser.element_count,
        "deprecated_tags": dict(parser.deprecated_counts),
        "plaintext_emails": detect_plaintext_emails_masked(html_text or ""),
        "analytics_detected": detect_analytics_tags(html_text or ""),
        "total_requests_discovered": total_reqs,
        "requests_by_type": by_type_counts,
        "requests_by_domain": dict(domain_counts.most_common(15)),
        "first_party_requests": first_party,
        "third_party_requests": max(0, total_reqs - first_party),
        "classification": "observed",
        "measurement_note": "Resource counts reflect asset references discovered in the seed page HTML (static).",
    }


def collect_site_diagnostics(
    *,
    seed_url: str,
    seed_html: str,
    seed_headers: dict[str, Any] | None,
    http_client: Any,
) -> dict[str, Any]:
    """Run all safe, bounded site-level diagnostics and return a JSON-serializable payload."""
    parsed = urlsplit(seed_url)
    host = parsed.netloc.split(":")[0].lower()

    resources = analyze_seed_page_resources(seed_url, seed_html, seed_headers)
    asset_domains = list((resources.get("requests_by_domain") or {}).keys())

    return {
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "seed_url": seed_url,
        "security_headers": check_security_headers(seed_headers),
        "cdn": detect_cdn(seed_headers, asset_domains=asset_domains, site_domain=host),
        "spf": check_spf_record(host),
        "ssl": check_ssl_certificate(host) if parsed.scheme == "https" else {"status": "not_applicable", "classification": "not_applicable"},
        "custom_404": check_custom_404(seed_url, http_client),
        "resources": resources,
        "browser_lab_metrics": {
            "status": "unavailable",
            "classification": "unavailable",
            "note": "Lab FCP/LCP/CLS, render-blocking resources, JS console errors, and rendered aspect ratio require optional local Chrome/Lighthouse diagnostics.",
        },
        "field_crux_metrics": {
            "status": "unavailable",
            "classification": "unavailable",
            "note": "Real-user Core Web Vitals (CrUX) are N/A without an external field data source.",
        },
    }
