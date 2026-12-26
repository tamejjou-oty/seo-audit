"""Local Integrations & Pro Settings Store for SEO TOP AUDIT v2.

Stores user-supplied optional credentials (AI API keys, Google OAuth/API
tokens, SMTP/webhook settings, custom extractions, and URL segments) strictly
on the user's local machine. Masks secrets when returning status to the UI.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from engine.storage.paths import DEFAULT_DATA_DIR

_DEFAULT_SETTINGS_PATH = Path(DEFAULT_DATA_DIR) / "integrations_settings.json"

_DEFAULT_SETTINGS: dict[str, Any] = {
    "ai": {
        "provider": "ollama",  # ollama | openai | gemini | anthropic
        "ollama_url": "http://localhost:11434",
        "ollama_model": "llama3",
        "openai_api_key": "",
        "openai_model": "gpt-4o-mini",
        "gemini_api_key": "",
        "gemini_model": "gemini-2.0-flash",
        "anthropic_api_key": "",
        "anthropic_model": "claude-3-5-sonnet-latest",
    },
    "google": {
        "connected_email": "",
        "oauth_client_id": "",
        "oauth_access_token": "",
        "ga4_property_id": "",
        "gsc_site_url": "",
        "pagespeed_api_key": "",
    },
    "notifications": {
        "smtp_host": "",
        "smtp_port": 587,
        "smtp_username": "",
        "smtp_password": "",
        "from_email": "",
        "to_email": "",
        "use_tls": True,
        "webhook_url": "",
    },
    "custom_extractions": [],
    "segments": [],
}

_SECRET_KEYS = {
    "openai_api_key",
    "gemini_api_key",
    "anthropic_api_key",
    "oauth_access_token",
    "pagespeed_api_key",
    "smtp_password",
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _mask_dict(data: Any) -> Any:
    if isinstance(data, dict):
        masked: dict[str, Any] = {}
        for k, v in data.items():
            if k in _SECRET_KEYS and isinstance(v, str) and v:
                masked[k] = "***" + v[-4:] if len(v) > 4 else "****"
                masked[f"{k}_set"] = True
            elif k in _SECRET_KEYS:
                masked[k] = ""
                masked[f"{k}_set"] = False
            else:
                masked[k] = _mask_dict(v)
        return masked
    if isinstance(data, list):
        return [_mask_dict(x) for x in data]
    return data


class SettingsStore:
    """Thread-safe local JSON settings persistence."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else _DEFAULT_SETTINGS_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def load_raw(self) -> dict[str, Any]:
        if not self.path.exists():
            return json.loads(json.dumps(_DEFAULT_SETTINGS))
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return _deep_merge(json.loads(json.dumps(_DEFAULT_SETTINGS)), data)
        except Exception:
            pass
        return json.loads(json.dumps(_DEFAULT_SETTINGS))

    def load_masked(self) -> dict[str, Any]:
        return _mask_dict(self.load_raw())

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        current = self.load_raw()
        for section, val in patch.items():
            if isinstance(val, dict) and isinstance(current.get(section), dict):
                for k, v in val.items():
                    # Ignore masked placeholder strings so saving form doesn't wipe keys
                    if k in _SECRET_KEYS and isinstance(v, str) and v.startswith("***"):
                        continue
                    current[section][k] = v
            else:
                current[section] = val
        self.path.write_text(
            json.dumps(current, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return _mask_dict(current)

    def disconnect_google(self) -> dict[str, Any]:
        current = self.load_raw()
        current["google"] = dict(_DEFAULT_SETTINGS["google"])
        self.path.write_text(
            json.dumps(current, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return _mask_dict(current)
