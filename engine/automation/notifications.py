"""Email (SMTP) & Webhook Notification dispatcher for SEO TOP AUDIT v2."""

from __future__ import annotations

import json
import smtplib
import ssl
import urllib.request
from email.message import EmailMessage
from typing import Any


def send_webhook_notification(
    webhook_url: str,
    payload: dict[str, Any],
    *,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Send a JSON webhook POST notification (Slack/Discord/Zapier/custom)."""
    url = (webhook_url or "").strip()
    if not url.startswith(("http://", "https://")):
        return {"ok": False, "error": "Invalid webhook URL."}
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "SEO-Top-Audit-Desktop/2.0")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return {"ok": 200 <= resp.status < 300, "status_code": resp.status}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def send_email_notification(
    *,
    smtp_host: str,
    smtp_port: int = 587,
    username: str = "",
    password: str = "",
    from_email: str,
    to_email: str,
    subject: str,
    body_text: str,
    use_tls: bool = True,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Send an audit summary email via SMTP."""
    if not smtp_host or not from_email or not to_email:
        return {"ok": False, "error": "SMTP host, from_email, and to_email are required."}
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_email
    msg["To"] = to_email
    msg.set_content(body_text)
    try:
        if int(smtp_port) == 465:
            ctx = ssl.create_default_context()
            with smtplib.SMTP_SSL(smtp_host, int(smtp_port), timeout=timeout, context=ctx) as server:
                if username:
                    server.login(username, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(smtp_host, int(smtp_port), timeout=timeout) as server:
                if use_tls:
                    server.starttls(context=ssl.create_default_context())
                if username:
                    server.login(username, password)
                server.send_message(msg)
        return {"ok": True, "to": to_email}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def build_audit_summary_text(summary: dict[str, Any]) -> str:
    """Format a human-readable notification summary for email/webhooks."""
    return (
        f"SEO TOP AUDIT v2 — Audit Completed\n"
        f"Target URL: {summary.get('target_url', 'N/A')}\n"
        f"Audit ID: {summary.get('audit_run_id', 'N/A')}\n"
        f"Health Score: {summary.get('health_score', 'N/A')}%\n"
        f"Pages Crawled: {summary.get('pages_crawled', 0)}\n"
        f"Critical Issues: {summary.get('critical_issues', 0)}\n"
        f"Warning Issues: {summary.get('warning_issues', 0)}\n"
    )
