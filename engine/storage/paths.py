"""Centralized writable storage path resolution for SEO TOP AUDIT Desktop.

All default writable directories (database, reports, exports, logs, caches)
are anchored to the project root (``D:\\SEO-Audit`` in local installations)
rather than the process current working directory or ``C:\\`` user AppData.

Individual paths may be overridden via environment variables:
- ``SEO_AUDIT_DATA_DIR``
- ``SEO_AUDIT_DB_PATH``
- ``SEO_AUDIT_REPORTS_DIR``
- ``SEO_AUDIT_EXPORTS_DIR``
- ``SEO_AUDIT_LOGS_DIR``
- ``SEO_AUDIT_CACHE_DIR``
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _resolve_project_root() -> Path:
    if getattr(sys, "frozen", False):
        d_root = Path(r"D:\SEO-Audit")
        if os.name == "nt" and d_root.is_dir():
            return d_root
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


PROJECT_ROOT: Path = _resolve_project_root()


def _env_path(var_name: str, default: Path) -> Path:
    raw = os.environ.get(var_name, "").strip()
    return Path(raw).resolve() if raw else default


DEFAULT_DATA_DIR: Path = _env_path("SEO_AUDIT_DATA_DIR", PROJECT_ROOT / "data")
DEFAULT_DB_PATH: Path = _env_path("SEO_AUDIT_DB_PATH", DEFAULT_DATA_DIR / "seo_audit.db")
DEFAULT_REPORTS_DIR: Path = _env_path("SEO_AUDIT_REPORTS_DIR", PROJECT_ROOT / "reports")
DEFAULT_EXPORTS_DIR: Path = _env_path("SEO_AUDIT_EXPORTS_DIR", PROJECT_ROOT / "exports")
DEFAULT_LOGS_DIR: Path = _env_path("SEO_AUDIT_LOGS_DIR", PROJECT_ROOT / "logs")
DEFAULT_CACHE_DIR: Path = _env_path("SEO_AUDIT_CACHE_DIR", PROJECT_ROOT / "qa_outputs" / "cache")


def ensure_writable_dirs() -> dict[str, Path]:
    """Ensure all default writable storage directories exist and return them."""
    dirs = {
        "data": DEFAULT_DATA_DIR,
        "reports": DEFAULT_REPORTS_DIR,
        "exports": DEFAULT_EXPORTS_DIR,
        "logs": DEFAULT_LOGS_DIR,
        "cache": DEFAULT_CACHE_DIR,
    }
    for path in dirs.values():
        path.mkdir(parents=True, exist_ok=True)
    return dirs
