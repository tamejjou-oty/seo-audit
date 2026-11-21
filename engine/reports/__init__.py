"""SEO TOP AUDIT - Professional PDF Reporting Package.

Provides high-quality, professional PDF report generation for SEO audit runs:
- Client Report: Executive-focused, KPI summaries, non-technical strategic recommendations.
- Developer Report: Exhaustive technical findings, measured vs expected values,
  actionable code/server repair guidance, and diagnostic appendices.
"""

from engine.reports.client_report import ClientReportGenerator
from engine.reports.data_loader import AuditReportData, ReportDataLoader
from engine.reports.developer_report import DeveloperReportGenerator
from engine.reports.models import ReportGenerationError, ReportResult, ReportType
from engine.reports.service import (
    ReportService,
    generate_client_report,
    generate_developer_report,
)

__all__ = [
    "AuditReportData",
    "ClientReportGenerator",
    "DeveloperReportGenerator",
    "ReportDataLoader",
    "ReportGenerationError",
    "ReportResult",
    "ReportService",
    "ReportType",
    "generate_client_report",
    "generate_developer_report",
]
