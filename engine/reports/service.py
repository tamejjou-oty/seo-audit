"""Central Report Generation Service.

Orchestrates data preparation, document layout generation, PDF rendering,
and collision-safe file output for Client and Developer SEO reports.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate

from engine.reports.canvas import ReportNumberedCanvas
from engine.reports.client_report import ClientReportGenerator
from engine.reports.data_loader import AuditReportData, ReportDataLoader
from engine.reports.developer_report import DeveloperReportGenerator
from engine.reports.i18n import normalize_report_language, tr
from engine.reports.models import ReportGenerationError, ReportResult, ReportType
from engine.storage.paths import DEFAULT_REPORTS_DIR

if TYPE_CHECKING:
    from engine.storage.database import DatabaseManager

logger = logging.getLogger(__name__)

__all__ = ["DEFAULT_REPORTS_DIR"]


def _sanitize_filename(name: str) -> str:
    """Strip or replace characters not suitable for filesystem filenames."""
    clean = re.sub(r"[^\w\-.]", "_", name)
    return re.sub(r"_+", "_", clean).strip("_")


def _resolve_collision_safe_path(target_path: Path) -> Path:
    """If target_path already exists, find a collision-safe path by appending a counter."""
    if not target_path.exists():
        return target_path

    directory = target_path.parent
    stem = target_path.stem
    suffix = target_path.suffix

    counter = 1
    while True:
        candidate = directory / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


class ReportService:
    """Service generating executive and developer PDF audit reports."""

    def __init__(self, default_dir: Path | str | None = None) -> None:
        self.default_dir = Path(default_dir) if default_dir else DEFAULT_REPORTS_DIR

    def generate_report(
        self,
        db: DatabaseManager,
        audit_run_id: str,
        report_type: ReportType | str,
        output_path: str | Path | None = None,
        language: str = "en",
    ) -> ReportResult:
        """Generate a PDF report for the given audit run.

        Args:
            db: DatabaseManager instance.
            audit_run_id: Unique audit run identifier.
            report_type: ReportType.CLIENT or ReportType.DEVELOPER.
            output_path: Optional explicit output file path.
            language: Report UI language ('en', 'fr', or 'ar').

        Returns:
            ReportResult containing PDF path and summary metrics.

        Raises:
            ValueError: If audit_run_id does not exist or report_type is invalid.
            ReportGenerationError: If PDF rendering or file I/O fails.
        """
        r_type = (
            report_type
            if isinstance(report_type, ReportType)
            else ReportType(str(report_type).lower())
        )
        lang = normalize_report_language(language)

        data = ReportDataLoader.load(db, audit_run_id)
        final_path = self._determine_output_path(data, r_type, output_path, language=lang)

        # Ensure parent directory exists
        try:
            final_path.parent.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            raise ReportGenerationError(
                f"Failed to create report directory '{final_path.parent}': {exc}"
            ) from exc

        # Construct flowables
        if r_type == ReportType.CLIENT:
            generator = ClientReportGenerator(data, language=lang)
            type_label = tr("label_client_report", lang)
            doc_title = f"{tr('client_doc_title', lang, shape=False)} — {data.domain}"
        else:
            generator = DeveloperReportGenerator(data, language=lang)
            type_label = tr("label_dev_report", lang)
            doc_title = f"{tr('dev_doc_title', lang, shape=False)} — {data.domain}"

        flowables = generator.build_flowables()

        # Canvasmaker closure to pass domain and report type into canvas pass
        captured_canvas: list[ReportNumberedCanvas] = []

        def make_canvas(*args: Any, **kwargs: Any) -> ReportNumberedCanvas:
            canv = ReportNumberedCanvas(*args, **kwargs)
            canv.domain = data.domain
            canv.report_type_label = type_label
            captured_canvas.append(canv)
            return canv

        # Configure SimpleDocTemplate with standard Letter geometry
        # 36 pt (0.5 in) margins leave 540 pt width (612 - 72)
        doc = SimpleDocTemplate(
            str(final_path),
            pagesize=letter,
            leftMargin=36.0,
            rightMargin=36.0,
            topMargin=36.0,
            bottomMargin=36.0,
            title=doc_title,
            author="SEO TOP AUDIT",
            subject="Website SEO Technical Audit",
            creator="SEO TOP AUDIT Engine",
        )

        try:
            doc.build(flowables, canvasmaker=make_canvas)
        except Exception as exc:
            logger.error("Failed to render PDF for audit %s: %s", audit_run_id, exc, exc_info=True)
            raise ReportGenerationError(f"PDF rendering failed: {exc}") from exc

        # Verify output file
        if not final_path.exists():
            raise ReportGenerationError(f"PDF output file was not created at '{final_path}'")

        file_size = final_path.stat().st_size
        page_count = captured_canvas[0].total_page_count if captured_canvas else 1
        now_iso = datetime.now(timezone.utc).isoformat()

        logger.info(
            "Generated %s PDF (%d pages, %d bytes) at %s",
            r_type.value,
            page_count,
            file_size,
            final_path,
        )

        return ReportResult(
            pdf_path=str(final_path.resolve()),
            report_type=r_type.value,
            audit_run_id=audit_run_id,
            project_name=data.project.name if data.project else "Default Project",
            domain=data.domain,
            total_pages=data.total_pages_crawled,
            total_issues=data.total_issues_count,
            critical_issues=data.critical_issues_count,
            warning_issues=data.warning_issues_count,
            info_issues=data.info_issues_count,
            generated_at=now_iso,
            file_size_bytes=file_size,
            page_count=page_count,
        )

    def _determine_output_path(
        self,
        data: AuditReportData,
        report_type: ReportType,
        output_path: str | Path | None,
        language: str = "en",
    ) -> Path:
        """Resolve final output path with collision safety if default path is used."""
        if output_path:
            return Path(output_path)

        clean_dom = _sanitize_filename(data.domain)
        date_str = datetime.now(timezone.utc).strftime("%Y%m%d")
        short_id = data.audit_run.id[:8]
        lang_suffix = f"_{language}" if language and language != "en" else ""
        filename = f"seo_{report_type.value}_{clean_dom}_{date_str}_{short_id}{lang_suffix}.pdf"

        base_path = self.default_dir / filename
        return _resolve_collision_safe_path(base_path)


# =============================================================================
# Standalone Convenience Functions
# =============================================================================


def generate_client_report(
    db: DatabaseManager,
    audit_run_id: str,
    output_path: str | Path | None = None,
    reports_dir: str | Path | None = None,
    language: str = "en",
) -> ReportResult:
    """Generate a client-facing executive SEO audit PDF report."""
    service = ReportService(default_dir=reports_dir)
    return service.generate_report(
        db=db,
        audit_run_id=audit_run_id,
        report_type=ReportType.CLIENT,
        output_path=output_path,
        language=language,
    )


def generate_developer_report(
    db: DatabaseManager,
    audit_run_id: str,
    output_path: str | Path | None = None,
    reports_dir: str | Path | None = None,
    language: str = "en",
) -> ReportResult:
    """Generate a technical developer-facing SEO audit PDF report."""
    service = ReportService(default_dir=reports_dir)
    return service.generate_report(
        db=db,
        audit_run_id=audit_run_id,
        report_type=ReportType.DEVELOPER,
        output_path=output_path,
        language=language,
    )
