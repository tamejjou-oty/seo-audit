"""Unified Multi-Provider AI Adapter (Ollama, OpenAI, Gemini, Anthropic).

Works 100% optionally:
- Uses user-supplied API keys or local Ollama server.
- Never fabricates AI output; returns clear error/status when unconfigured.
- Zero mandatory third-party packages (uses stdlib ``urllib.request``).
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any

from engine.intelligence.backlinks_strategy_content import check_ollama_status


def list_provider_statuses(ai_settings: dict[str, Any]) -> dict[str, Any]:
    """Return connection/configuration status for every supported AI provider."""
    ollama_url = str(ai_settings.get("ollama_url") or "http://localhost:11434")
    ollama_status = check_ollama_status(base_url=ollama_url, timeout=1.0)
    return {
        "active_provider": str(ai_settings.get("provider") or "ollama"),
        "providers": {
            "ollama": {
                "name": "Ollama (Local)",
                "configured": True,
                "available": bool(ollama_status.get("available")),
                "model": str(ai_settings.get("ollama_model") or "llama3"),
                "endpoint": ollama_url,
            },
            "openai": {
                "name": "OpenAI",
                "configured": bool(ai_settings.get("openai_api_key")),
                "available": bool(ai_settings.get("openai_api_key")),
                "model": str(ai_settings.get("openai_model") or "gpt-4o-mini"),
            },
            "gemini": {
                "name": "Google Gemini",
                "configured": bool(ai_settings.get("gemini_api_key")),
                "available": bool(ai_settings.get("gemini_api_key")),
                "model": str(ai_settings.get("gemini_model") or "gemini-2.0-flash"),
            },
            "anthropic": {
                "name": "Anthropic Claude",
                "configured": bool(ai_settings.get("anthropic_api_key")),
                "available": bool(ai_settings.get("anthropic_api_key")),
                "model": str(ai_settings.get("anthropic_model") or "claude-3-5-sonnet-latest"),
            },
        },
    }


def _http_post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float = 30.0) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    for k, v in headers.items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def generate_ai_response(
    prompt: str,
    ai_settings: dict[str, Any],
    *,
    provider: str | None = None,
    system_prompt: str = "You are a senior technical SEO consultant. Be concise and actionable.",
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Execute a prompt against the chosen AI provider (Ollama/OpenAI/Gemini/Anthropic)."""
    chosen = (provider or ai_settings.get("provider") or "ollama").strip().lower()
    if not prompt.strip():
        return {"ok": False, "provider": chosen, "error": "Prompt cannot be empty."}

    try:
        if chosen == "ollama":
            base = str(ai_settings.get("ollama_url") or "http://localhost:11434").rstrip("/")
            model = str(ai_settings.get("ollama_model") or "llama3")
            res = _http_post_json(
                f"{base}/api/generate",
                {"model": model, "prompt": f"{system_prompt}\n\n{prompt}", "stream": False},
                {},
                timeout=timeout,
            )
            return {"ok": True, "provider": "ollama", "model": model, "text": str(res.get("response") or "").strip()}

        if chosen == "openai":
            key = str(ai_settings.get("openai_api_key") or "").strip()
            if not key:
                return {"ok": False, "provider": "openai", "error": "OpenAI API key is not configured."}
            model = str(ai_settings.get("openai_model") or "gpt-4o-mini")
            res = _http_post_json(
                "https://api.openai.com/v1/chat/completions",
                {
                    "model": model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": prompt},
                    ],
                },
                {"Authorization": f"Bearer {key}"},
                timeout=timeout,
            )
            text = res["choices"][0]["message"]["content"]
            return {"ok": True, "provider": "openai", "model": model, "text": str(text).strip()}

        if chosen == "gemini":
            key = str(ai_settings.get("gemini_api_key") or "").strip()
            if not key:
                return {"ok": False, "provider": "gemini", "error": "Gemini API key is not configured."}
            model = str(ai_settings.get("gemini_model") or "gemini-2.0-flash")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
            res = _http_post_json(
                url,
                {"contents": [{"parts": [{"text": f"{system_prompt}\n\n{prompt}"}]}]},
                {},
                timeout=timeout,
            )
            text = res["candidates"][0]["content"]["parts"][0]["text"]
            return {"ok": True, "provider": "gemini", "model": model, "text": str(text).strip()}

        if chosen == "anthropic":
            key = str(ai_settings.get("anthropic_api_key") or "").strip()
            if not key:
                return {"ok": False, "provider": "anthropic", "error": "Anthropic API key is not configured."}
            model = str(ai_settings.get("anthropic_model") or "claude-3-5-sonnet-latest")
            res = _http_post_json(
                "https://api.anthropic.com/v1/messages",
                {
                    "model": model,
                    "max_tokens": 1024,
                    "system": system_prompt,
                    "messages": [{"role": "user", "content": prompt}],
                },
                {"x-api-key": key, "anthropic-version": "2023-06-01"},
                timeout=timeout,
            )
            text = res["content"][0]["text"]
            return {"ok": True, "provider": "anthropic", "model": model, "text": str(text).strip()}

        return {"ok": False, "provider": chosen, "error": f"Unsupported AI provider: '{chosen}'."}
    except Exception as exc:
        return {"ok": False, "provider": chosen, "error": str(exc)}
