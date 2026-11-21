"""Data models and result types for the PDF reporting system.

Defines report types, generation result summaries, and reporting exceptions.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ReportType(StrEnum):
    """Supported report generation types."""

    CLIENT = "client"
    DEVELOPER = "developer"


class ReportGenerationError(Exception):
    """Raised when PDF report generation fails."""


@dataclass(slots=True)
class ReportResult:
    """Encapsulates the output and metadata of a generated PDF report."""

    pdf_path: str
    report_type: str
    audit_run_id: str
    project_name: str
    domain: str
    total_pages: int
    total_issues: int
    critical_issues: int
    warning_issues: int
    info_issues: int
    generated_at: str
    file_size_bytes: int
    page_count: int
