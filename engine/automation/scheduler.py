"""Local Crawl Scheduler for SEO TOP AUDIT v2.

Persists recurring crawl schedules in a local JSON configuration file next to
the application's data directory. Evaluates due jobs and tracks last run status.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from engine.storage.paths import DEFAULT_DATA_DIR

_DEFAULT_SCHEDULE_FILE = Path(DEFAULT_DATA_DIR) / "scheduled_crawls.json"

_INTERVAL_HOURS: dict[str, int] = {
    "hourly": 1,
    "daily": 24,
    "weekly": 24 * 7,
    "monthly": 24 * 30,
}


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _compute_next_run(frequency: str, from_dt: datetime | None = None) -> str:
    base = from_dt or _now_utc()
    hours = _INTERVAL_HOURS.get(frequency.lower(), 24 * 7)
    return (base + timedelta(hours=hours)).isoformat()


class CrawlScheduler:
    """Manages persistent recurring SEO audit schedules."""

    def __init__(self, store_path: Path | str | None = None) -> None:
        self.store_path = Path(store_path) if store_path else _DEFAULT_SCHEDULE_FILE
        self.store_path.parent.mkdir(parents=True, exist_ok=True)

    def _load(self) -> list[dict[str, Any]]:
        if not self.store_path.exists():
            return []
        try:
            raw = json.loads(self.store_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, list) else []
        except Exception:
            return []

    def _save(self, items: list[dict[str, Any]]) -> None:
        self.store_path.write_text(
            json.dumps(items, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def list_schedules(self) -> list[dict[str, Any]]:
        return self._load()

    def add_schedule(
        self,
        *,
        url: str,
        frequency: str = "weekly",
        name: str | None = None,
        max_pages: int = 5000,
        render_js: bool = False,
        notify_email: str | None = None,
        webhook_url: str | None = None,
        enabled: bool = True,
    ) -> dict[str, Any]:
        freq = frequency.lower().strip()
        if freq not in _INTERVAL_HOURS:
            raise ValueError(f"Unsupported frequency '{frequency}'. Use hourly, daily, weekly, or monthly.")
        item = {
            "id": str(uuid.uuid4()),
            "name": (name or url).strip(),
            "url": url.strip(),
            "frequency": freq,
            "max_pages": int(max_pages),
            "render_js": bool(render_js),
            "notify_email": (notify_email or "").strip() or None,
            "webhook_url": (webhook_url or "").strip() or None,
            "enabled": bool(enabled),
            "created_at": _now_utc().isoformat(),
            "last_run_at": None,
            "last_status": "never",
            "next_run_at": _compute_next_run(freq),
        }
        items = self._load()
        items.append(item)
        self._save(items)
        return item

    def remove_schedule(self, schedule_id: str) -> bool:
        items = self._load()
        new_items = [i for i in items if i.get("id") != schedule_id]
        if len(new_items) == len(items):
            return False
        self._save(new_items)
        return True

    def toggle_schedule(self, schedule_id: str, enabled: bool) -> dict[str, Any] | None:
        items = self._load()
        for item in items:
            if item.get("id") == schedule_id:
                item["enabled"] = bool(enabled)
                self._save(items)
                return item
        return None

    def get_due_schedules(self, *, now: datetime | None = None) -> list[dict[str, Any]]:
        ref = now or _now_utc()
        due: list[dict[str, Any]] = []
        for item in self._load():
            if not item.get("enabled", True):
                continue
            nxt = item.get("next_run_at")
            if not nxt:
                due.append(item)
                continue
            try:
                nxt_dt = datetime.fromisoformat(nxt)
                if nxt_dt.tzinfo is None:
                    nxt_dt = nxt_dt.replace(tzinfo=timezone.utc)
                if nxt_dt <= ref:
                    due.append(item)
            except ValueError:
                due.append(item)
        return due

    def mark_executed(self, schedule_id: str, status: str = "completed") -> dict[str, Any] | None:
        items = self._load()
        now = _now_utc()
        for item in items:
            if item.get("id") == schedule_id:
                item["last_run_at"] = now.isoformat()
                item["last_status"] = status
                item["next_run_at"] = _compute_next_run(str(item.get("frequency") or "weekly"), now)
                self._save(items)
                return item
        return None
