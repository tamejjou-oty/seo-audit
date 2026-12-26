"""Optional Google API Connectors (GA4, Search Console, PageSpeed Insights).

Strictly opt-in & honest:
- Users can connect their own Google account (OAuth access token + property/site
  URL) or provide a PageSpeed API key, OR use the desktop app completely offline
  without connecting any Google account.
- Never fabricates Core Web Vitals, clicks, impressions, or Analytics traffic.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any


def get_google_connection_status(google_settings: dict[str, Any]) -> dict[str, Any]:
    """Return human-readable connection status for GA4, GSC, and PageSpeed Insights."""
    has_token = bool(str(google_settings.get("oauth_access_token") or "").strip())
    email = str(google_settings.get("connected_email") or "").strip()
    ga4_id = str(google_settings.get("ga4_property_id") or "").strip()
    gsc_site = str(google_settings.get("gsc_site_url") or "").strip()
    psi_key = bool(str(google_settings.get("pagespeed_api_key") or "").strip())
    return {
        "connected": has_token,
        "connected_email": email or None,
        "ga4": {
            "ready": has_token and bool(ga4_id),
            "property_id": ga4_id or None,
            "status": "connected" if (has_token and ga4_id) else "not_connected",
        },
        "gsc": {
            "ready": has_token and bool(gsc_site),
            "site_url": gsc_site or None,
            "status": "connected" if (has_token and gsc_site) else "not_connected",
        },
        "pagespeed": {
            "ready": True,  # PSI works with optional key (rate-limited free tier) or supplied key
            "api_key_configured": psi_key,
            "status": "api_key_configured" if psi_key else "free_tier_ready",
        },
    }


def fetch_pagespeed_insights(
    url: str,
    *,
    strategy: str = "mobile",
    api_key: str | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Fetch real Lighthouse & CrUX metrics from Google PageSpeed Insights v5 API."""
    target = (url or "").strip()
    if not target.startswith(("http://", "https://")):
        return {"ok": False, "error": "URL must start with http:// or https://"}
    params: dict[str, str] = {"url": target, "strategy": strategy if strategy in ("mobile", "desktop") else "mobile"}
    if api_key and api_key.strip():
        params["key"] = api_key.strip()
    api_url = f"https://www.googleapis.com/pagespeedonline/v5/runPagespeed?{urllib.parse.urlencode(params)}"
    try:
        with urllib.request.urlopen(api_url, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        lighthouse = data.get("lighthouseResult", {})
        categories = lighthouse.get("categories", {})
        audits = lighthouse.get("audits", {})
        loading = data.get("loadingExperience", {}).get("metrics", {})
        return {
            "ok": True,
            "url": target,
            "strategy": params["strategy"],
            "performance_score": round((categories.get("performance", {}).get("score") or 0) * 100),
            "seo_score": round((categories.get("seo", {}).get("score") or 0) * 100),
            "accessibility_score": round((categories.get("accessibility", {}).get("score") or 0) * 100),
            "best_practices_score": round((categories.get("best-practices", {}).get("score") or 0) * 100),
            "lab_metrics": {
                "lcp": audits.get("largest-contentful-paint", {}).get("displayValue"),
                "cls": audits.get("cumulative-layout-shift", {}).get("displayValue"),
                "fcp": audits.get("first-contentful-paint", {}).get("displayValue"),
                "tbt": audits.get("total-blocking-time", {}).get("displayValue"),
                "speed_index": audits.get("speed-index", {}).get("displayValue"),
            },
            "field_metrics": {
                "lcp_ms": loading.get("LARGEST_CONTENTFUL_PAINT_MS", {}).get("percentile"),
                "inp_ms": loading.get("INTERACTION_TO_NEXT_PAINT", {}).get("percentile"),
                "cls": loading.get("CUMULATIVE_LAYOUT_SHIFT_SCORE", {}).get("percentile"),
            },
        }
    except Exception as exc:
        return {"ok": False, "url": target, "error": str(exc)}


def fetch_search_console_performance(
    google_settings: dict[str, Any],
    *,
    start_date: str,
    end_date: str,
    row_limit: int = 100,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Query Google Search Console Search Analytics API using the user's OAuth token."""
    token = str(google_settings.get("oauth_access_token") or "").strip()
    site_url = str(google_settings.get("gsc_site_url") or "").strip()
    if not token or not site_url:
        return {
            "ok": False,
            "connected": False,
            "error": "Connect your Google account (OAuth access token) and set GSC Site URL in Integrations.",
        }
    encoded_site = urllib.parse.quote(site_url, safe="")
    endpoint = f"https://www.googleapis.com/webmasters/v3/sites/{encoded_site}/searchAnalytics/query"
    body = json.dumps({
        "startDate": start_date,
        "endDate": end_date,
        "dimensions": ["page"],
        "rowLimit": min(25_000, max(1, int(row_limit))),
    }).encode("utf-8")
    req = urllib.request.Request(endpoint, data=body, method="POST")
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        rows = [
            {
                "page": (r.get("keys") or [""])[0],
                "clicks": r.get("clicks", 0),
                "impressions": r.get("impressions", 0),
                "ctr": round(float(r.get("ctr", 0.0)) * 100.0, 2),
                "position": round(float(r.get("position", 0.0)), 1),
            }
            for r in data.get("rows", [])
        ]
        return {"ok": True, "connected": True, "site_url": site_url, "rows": rows}
    except Exception as exc:
        return {"ok": False, "connected": True, "error": str(exc)}


def fetch_ga4_page_metrics(
    google_settings: dict[str, Any],
    *,
    start_date: str = "30daysAgo",
    end_date: str = "today",
    limit: int = 100,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Query Google Analytics 4 Data API using the user's OAuth token."""
    token = str(google_settings.get("oauth_access_token") or "").strip()
    prop_id = str(google_settings.get("ga4_property_id") or "").strip()
    if not token or not prop_id:
        return {
            "ok": False,
            "connected": False,
            "error": "Connect your Google account (OAuth access token) and set GA4 Property ID in Integrations.",
        }
    clean_prop = prop_id.replace("properties/", "")
    endpoint = f"https://analyticsdata.googleapis.com/v1beta/properties/{clean_prop}:runReport"
    body = json.dumps({
        "dateRanges": [{"startDate": start_date, "endDate": end_date}],
        "dimensions": [{"name": "pagePath"}],
        "metrics": [
            {"name": "sessions"},
            {"name": "screenPageViews"},
            {"name": "bounceRate"},
        ],
        "limit": min(10_000, max(1, int(limit))),
    }).encode("utf-8")
    req = urllib.request.Request(endpoint, data=body, method="POST")
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        rows = []
        for r in data.get("rows", []):
            dims = r.get("dimensionValues", [])
            mets = r.get("metricValues", [])
            rows.append({
                "page_path": dims[0].get("value", "") if dims else "",
                "sessions": int(float(mets[0].get("value", 0))) if len(mets) > 0 else 0,
                "page_views": int(float(mets[1].get("value", 0))) if len(mets) > 1 else 0,
                "bounce_rate": round(float(mets[2].get("value", 0)) * 100.0, 1) if len(mets) > 2 else 0.0,
            })
        return {"ok": True, "connected": True, "property_id": clean_prop, "rows": rows}
    except Exception as exc:
        return {"ok": False, "connected": True, "error": str(exc)}
