"""Data models and enums for the SEO TOP AUDIT data export engine."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class DatasetType(str, Enum):
    """Supported export dataset entities."""

    PAGES = "pages"
    LINKS = "links"
    ISSUES = "issues"
    WORKBOOK = "workbook"


class ExportFormat(str, Enum):
    """Supported file formats for data export."""

    CSV = "csv"
    TSV = "tsv"
    JSON = "json"
    XLSX = "xlsx"
    HTML = "html"


class ExportError(RuntimeError):
    """Raised when an export operation fails."""


@dataclass(frozen=True, slots=True)
class ExportResult:
    """Metadata describing a completed dataset export."""

    file_path: Path
    dataset_type: DatasetType
    file_format: ExportFormat
    row_count: int
    file_size_bytes: int
    generated_at: str
