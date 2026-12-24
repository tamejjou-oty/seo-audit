"""Streaming Data Export Service for SEO TOP AUDIT.

Exports complete datasets (Crawled Pages, Discovered Links, SEO Issues) to CSV,
TSV, JSON, XLSX, and HTML formats with strict audit isolation.
"""

from __future__ import annotations

import csv
import html
import json
import logging
import re
import xml.sax.saxutils
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from engine.export.models import DatasetType, ExportError, ExportFormat, ExportResult
from engine.storage.paths import DEFAULT_EXPORTS_DIR

if TYPE_CHECKING:
    from engine.storage.database import DatabaseManager

logger = logging.getLogger(__name__)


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


def _col_letter(col_idx: int) -> str:
    """Convert 1-based column index to Excel column letters (1 -> A, 27 -> AA)."""
    result: list[str] = []
    while col_idx > 0:
        col_idx, remainder = divmod(col_idx - 1, 26)
        result.append(chr(65 + remainder))
    return "".join(reversed(result))


class ExportService:
    """Service orchestrating streaming database exports to CSV and TSV files."""

    def __init__(self, default_dir: Path | str | None = None) -> None:
        self.default_dir = Path(default_dir) if default_dir else DEFAULT_EXPORTS_DIR

    def export_dataset(
        self,
        db: DatabaseManager,
        audit_run_id: str,
        dataset_type: DatasetType | str,
        file_format: ExportFormat | str = ExportFormat.CSV,
        output_path: str | Path | None = None,
        filters: dict[str, Any] | None = None,
    ) -> ExportResult:
        """Export all matching records of a dataset for an audit run to disk.

        Args:
            db: Initialized DatabaseManager instance.
            audit_run_id: Unique audit identifier.
            dataset_type: 'pages', 'links', or 'issues'.
            file_format: 'csv' or 'tsv'.
            output_path: Optional explicit output file path or destination directory.
            filters: Optional dictionary of active search and filter constraints.

        Returns:
            ExportResult with output path, row count, and file statistics.

        Raises:
            ValueError: If audit_run_id is missing/not found, or parameters are invalid.
            ExportError: If file writing or database streaming fails.
        """
        clean_audit_id = audit_run_id.strip() if audit_run_id else ""
        if not clean_audit_id:
            raise ValueError("audit_run_id cannot be empty")

        # Parse and validate dataset_type
        try:
            d_type = (
                dataset_type
                if isinstance(dataset_type, DatasetType)
                else DatasetType(str(dataset_type).lower().strip())
            )
        except ValueError as exc:
            raise ValueError(
                f"Unsupported dataset_type '{dataset_type}'. Must be one of: "
                f"{', '.join(d.value for d in DatasetType)}"
            ) from exc

        # Parse and validate file_format
        try:
            fmt = (
                file_format
                if isinstance(file_format, ExportFormat)
                else ExportFormat(str(file_format).lower().strip())
            )
        except ValueError as exc:
            raise ValueError(
                f"Unsupported file_format '{file_format}'. Must be one of: "
                f"{', '.join(f.value for f in ExportFormat)}"
            ) from exc

        # Verify audit run exists and get domain for default naming
        domain = self._get_audit_domain(db, clean_audit_id)

        # Resolve destination path
        final_path = self._resolve_output_path(
            domain=domain,
            audit_run_id=clean_audit_id,
            dataset_type=d_type,
            file_format=fmt,
            output_path=output_path,
        )

        try:
            final_path.parent.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            raise ExportError(
                f"Failed to create export directory '{final_path.parent}': {exc}"
            ) from exc

        active_filters = filters or {}

        try:
            row_count = self._stream_to_file(
                db=db,
                audit_run_id=clean_audit_id,
                dataset_type=d_type,
                target_path=final_path,
                file_format=fmt,
                filters=active_filters,
                domain=domain,
            )
            file_size = final_path.stat().st_size
            now_iso = datetime.now(timezone.utc).isoformat()

            logger.info(
                "Exported %d %s records to %s (%d bytes)",
                row_count,
                d_type.value,
                final_path,
                file_size,
            )

            return ExportResult(
                file_path=final_path,
                dataset_type=d_type,
                file_format=fmt,
                row_count=row_count,
                file_size_bytes=file_size,
                generated_at=now_iso,
            )
        except Exception as exc:
            logger.exception("Export failed for audit %s: %s", clean_audit_id, exc)
            if not isinstance(exc, (ValueError, ExportError)):
                raise ExportError(f"Export failed during file generation: {exc}") from exc
            raise

    # -------------------------------------------------------------------------
    # Internal Streaming Writers
    # -------------------------------------------------------------------------

    def _stream_to_file(
        self,
        db: DatabaseManager,
        audit_run_id: str,
        dataset_type: DatasetType,
        target_path: Path,
        file_format: ExportFormat,
        filters: dict[str, Any],
        domain: str = "",
    ) -> int:
        """Route dataset query to corresponding format-specific streaming writer."""
        if dataset_type == DatasetType.PAGES:
            headers, sql, params, formatter = self._build_pages_query(audit_run_id, filters)
        elif dataset_type == DatasetType.LINKS:
            headers, sql, params, formatter = self._build_links_query(audit_run_id, filters)
        elif dataset_type == DatasetType.ISSUES:
            headers, sql, params, formatter = self._build_issues_query(audit_run_id, filters)
        elif dataset_type == DatasetType.WORKBOOK:
            if file_format != ExportFormat.XLSX:
                raise ValueError("Dataset 'workbook' supports only 'xlsx' export format.")
            return self._stream_xlsx_workbook(db, audit_run_id, target_path, domain)
        else:
            raise ValueError(f"Unknown dataset type: {dataset_type}")

        if file_format in (ExportFormat.CSV, ExportFormat.TSV):
            delimiter = "\t" if file_format == ExportFormat.TSV else ","
            return self._stream_delimited(db, target_path, headers, sql, params, formatter, delimiter)
        elif file_format == ExportFormat.JSON:
            return self._stream_json(db, target_path, headers, sql, params, formatter)
        elif file_format == ExportFormat.HTML:
            return self._stream_html(
                db, target_path, headers, sql, params, formatter, dataset_type, domain, audit_run_id
            )
        elif file_format == ExportFormat.XLSX:
            return self._stream_xlsx(db, target_path, headers, sql, params, formatter)
        else:
            raise ValueError(f"Unsupported file format: {file_format}")

    def _stream_delimited(
        self,
        db: DatabaseManager,
        target_path: Path,
        headers: list[str],
        sql: str,
        params: tuple[Any, ...],
        formatter: Any,
        delimiter: str,
    ) -> int:
        """Stream query results as CSV or TSV directly to disk with UTF-8 BOM."""
        row_count = 0
        with open(target_path, "w", encoding="utf-8-sig", newline="") as out_file:
            writer = csv.writer(
                out_file,
                delimiter=delimiter,
                quoting=csv.QUOTE_MINIMAL,
                lineterminator="\r\n",
            )
            writer.writerow(headers)

            with db.get_connection() as conn:
                cursor = conn.execute(sql, params)
                for raw_row in cursor:
                    formatted_row = formatter(raw_row)
                    writer.writerow(formatted_row)
                    row_count += 1

        return row_count

    def _stream_json(
        self,
        db: DatabaseManager,
        target_path: Path,
        headers: list[str],
        sql: str,
        params: tuple[Any, ...],
        formatter: Any,
    ) -> int:
        """Stream query results as a formatted JSON array of row objects directly to disk."""
        row_count = 0
        with open(target_path, "w", encoding="utf-8", newline="\n") as out_file:
            out_file.write("[\n")
            first = True
            with db.get_connection() as conn:
                cursor = conn.execute(sql, params)
                for raw_row in cursor:
                    formatted_row = formatter(raw_row)
                    row_dict = dict(zip(headers, formatted_row))
                    if not first:
                        out_file.write(",\n")
                    first = False
                    out_file.write("  " + json.dumps(row_dict, ensure_ascii=False))
                    row_count += 1
            out_file.write("\n]\n")
        return row_count

    def _stream_html(
        self,
        db: DatabaseManager,
        target_path: Path,
        headers: list[str],
        sql: str,
        params: tuple[Any, ...],
        formatter: Any,
        dataset_type: DatasetType,
        domain: str,
        audit_run_id: str,
    ) -> int:
        """Stream query results into a self-contained responsive HTML report table with live search."""
        row_count = 0
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        clean_domain = html.escape(domain)
        title_text = f"SEO TOP AUDIT — {dataset_type.value.title()} Export ({clean_domain})"

        with open(target_path, "w", encoding="utf-8", newline="\n") as out_file:
            out_file.write(f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title_text}</title>
<style>
  :root {{
    --bg: #090d16;
    --card: #111827;
    --text: #f3f4f6;
    --muted: #9ca3af;
    --border: #1f2937;
    --primary: #38bdf8;
    --row-alt: #0d1321;
    --row-hover: #1e293b;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background-color: var(--bg);
    color: var(--text);
    margin: 0;
    padding: 24px;
  }}
  .header {{
    margin-bottom: 20px;
    padding-bottom: 16px;
    border-bottom: 1px solid var(--border);
  }}
  h1 {{ margin: 0 0 10px 0; font-size: 22px; color: var(--primary); }}
  .meta-bar {{ display: flex; flex-wrap: wrap; gap: 20px; font-size: 13px; color: var(--muted); }}
  .meta-bar strong {{ color: var(--text); }}
  .controls {{
    margin-bottom: 16px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 16px;
  }}
  .search-box {{
    background: var(--card);
    border: 1px solid var(--border);
    color: var(--text);
    padding: 8px 14px;
    border-radius: 6px;
    font-size: 14px;
    width: 320px;
  }}
  .search-box:focus {{ outline: none; border-color: var(--primary); }}
  .count-badge {{ font-size: 13px; color: var(--muted); }}
  .table-wrap {{
    overflow-x: auto;
    border: 1px solid var(--border);
    border-radius: 8px;
    max-height: 78vh;
    background: var(--card);
  }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; text-align: left; }}
  th {{
    background: #060911;
    color: var(--primary);
    padding: 10px 14px;
    position: sticky;
    top: 0;
    border-bottom: 2px solid var(--border);
    white-space: nowrap;
    z-index: 1;
  }}
  td {{
    padding: 8px 14px;
    border-bottom: 1px solid var(--border);
    max-width: 360px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }}
  tr:nth-child(even) {{ background-color: var(--row-alt); }}
  tr:hover {{ background-color: var(--row-hover); }}
</style>
</head>
<body>
<div class="header">
  <h1>{title_text}</h1>
  <div class="meta-bar">
    <div>Domain: <strong>{clean_domain}</strong></div>
    <div>Dataset: <strong>{dataset_type.value.upper()}</strong></div>
    <div>Audit ID: <strong>{audit_run_id}</strong></div>
    <div>Generated: <strong>{now_str}</strong></div>
  </div>
</div>
<div class="controls">
  <input type="text" id="filterInput" class="search-box" placeholder="Filter rows in table..." onkeyup="filterTable()">
  <div class="count-badge">Displaying <span id="visibleCount">...</span> rows</div>
</div>
<div class="table-wrap">
<table id="dataTable">
<thead>
<tr>
""")
            for h in headers:
                out_file.write(f"<th>{html.escape(str(h))}</th>\n")
            out_file.write("</tr>\n</thead>\n<tbody>\n")

            with db.get_connection() as conn:
                cursor = conn.execute(sql, params)
                for raw_row in cursor:
                    formatted_row = formatter(raw_row)
                    out_file.write("<tr>")
                    for cell in formatted_row:
                        val_str = str(cell) if cell is not None else ""
                        out_file.write(f"<td>{html.escape(val_str)}</td>")
                    out_file.write("</tr>\n")
                    row_count += 1

            out_file.write(f"""</tbody>
</table>
</div>
<script>
document.getElementById("visibleCount").innerText = "{row_count}";
function filterTable() {{
  const query = document.getElementById("filterInput").value.toLowerCase();
  const rows = document.querySelectorAll("#dataTable tbody tr");
  let visible = 0;
  for (let i = 0; i < rows.length; i++) {{
    const row = rows[i];
    const match = row.innerText.toLowerCase().includes(query);
    row.style.display = match ? "" : "none";
    if (match) visible++;
  }}
  document.getElementById("visibleCount").innerText = visible;
}}
</script>
</body>
</html>
""")
        return row_count

    def _stream_xlsx(
        self,
        db: DatabaseManager,
        target_path: Path,
        headers: list[str],
        sql: str,
        params: tuple[Any, ...],
        formatter: Any,
    ) -> int:
        """Stream query results into a pure Python OpenXML Excel spreadsheet (.xlsx)."""
        row_count = 0
        content_types_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
            '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
            '  <Default Extension="xml" ContentType="application/xml"/>\n'
            '  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>\n'
            '  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>\n'
            '</Types>'
        )

        root_rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
            '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>\n'
            '</Relationships>'
        )

        workbook_rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
            '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>\n'
            '</Relationships>'
        )

        workbook_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">\n'
            '  <sheets>\n'
            '    <sheet name="Sheet1" sheetId="1" r:id="rId1"/>\n'
            '  </sheets>\n'
            '</workbook>'
        )

        with zipfile.ZipFile(target_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types_xml)
            zf.writestr("_rels/.rels", root_rels_xml)
            zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels_xml)
            zf.writestr("xl/workbook.xml", workbook_xml)

            with zf.open("xl/worksheets/sheet1.xml", "w") as sheet_file:
                sheet_file.write(
                    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                    b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">\n'
                    b'<sheetData>\n'
                )

                # Row 1: Headers
                header_parts = [b'<row r="1">']
                for col_idx, h in enumerate(headers, 1):
                    ref = f"{_col_letter(col_idx)}1"
                    escaped_h = xml.sax.saxutils.escape(str(h))
                    header_parts.append(
                        f'<c r="{ref}" t="inlineStr"><is><t>{escaped_h}</t></is></c>'.encode("utf-8")
                    )
                header_parts.append(b"</row>\n")
                sheet_file.write(b"".join(header_parts))

                # Data rows
                with db.get_connection() as conn:
                    cursor = conn.execute(sql, params)
                    for raw_row in cursor:
                        row_count += 1
                        r_idx = row_count + 1
                        row_parts = [f'<row r="{r_idx}">'.encode("utf-8")]
                        formatted_row = formatter(raw_row)
                        for col_idx, cell in enumerate(formatted_row, 1):
                            if cell is None:
                                continue
                            ref = f"{_col_letter(col_idx)}{r_idx}"
                            if isinstance(cell, bool):
                                row_parts.append(
                                    f'<c r="{ref}" t="b"><v>{1 if cell else 0}</v></c>'.encode("utf-8")
                                )
                            elif isinstance(cell, (int, float)):
                                row_parts.append(
                                    f'<c r="{ref}"><v>{cell}</v></c>'.encode("utf-8")
                                )
                            else:
                                escaped_val = xml.sax.saxutils.escape(str(cell))
                                row_parts.append(
                                    f'<c r="{ref}" t="inlineStr"><is><t>{escaped_val}</t></is></c>'.encode("utf-8")
                                )
                        row_parts.append(b"</row>\n")
                        sheet_file.write(b"".join(row_parts))

                sheet_file.write(b"</sheetData>\n</worksheet>")

        return row_count

    @staticmethod
    def _xlsx_safe_text(val: Any) -> str:
        """Strip illegal XML 1.0 control characters and escape XML entities."""
        text = str(val)
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
        return xml.sax.saxutils.escape(cleaned[:32_000])

    @classmethod
    def _write_xlsx_sheet(
        cls,
        zf: zipfile.ZipFile,
        entry_path: str,
        headers: list[str],
        rows_iter: Any,
        formatter: Any = None,
    ) -> int:
        """Write a styled, auto-filtered, frozen-header OpenXML worksheet."""
        last_col = _col_letter(max(1, len(headers)))
        count = 0
        with zf.open(entry_path, "w") as sheet_file:
            sheet_file.write(
                b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">\n'
                b'<sheetViews><sheetView workbookViewId="0">'
                b'<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
                b'</sheetView></sheetViews>\n'
                b'<sheetData>\n'
            )
            header_parts = [b'<row r="1">']
            for col_idx, h in enumerate(headers, 1):
                ref = f"{_col_letter(col_idx)}1"
                header_parts.append(
                    f'<c r="{ref}" s="1" t="inlineStr"><is><t>{cls._xlsx_safe_text(h)}</t></is></c>'.encode("utf-8")
                )
            header_parts.append(b"</row>\n")
            sheet_file.write(b"".join(header_parts))

            for raw_row in rows_iter:
                count += 1
                r_idx = count + 1
                row_vals = formatter(raw_row) if formatter is not None else raw_row
                row_parts = [f'<row r="{r_idx}">'.encode("utf-8")]
                for col_idx, cell in enumerate(row_vals, 1):
                    if cell is None:
                        continue
                    ref = f"{_col_letter(col_idx)}{r_idx}"
                    if isinstance(cell, bool):
                        row_parts.append(
                            f'<c r="{ref}" t="b"><v>{1 if cell else 0}</v></c>'.encode("utf-8")
                        )
                    elif isinstance(cell, (int, float)):
                        row_parts.append(
                            f'<c r="{ref}"><v>{cell}</v></c>'.encode("utf-8")
                        )
                    else:
                        row_parts.append(
                            f'<c r="{ref}" t="inlineStr"><is><t>{cls._xlsx_safe_text(cell)}</t></is></c>'.encode("utf-8")
                        )
                row_parts.append(b"</row>\n")
                sheet_file.write(b"".join(row_parts))

            last_row = max(1, count + 1)
            sheet_file.write(
                f'</sheetData>\n<autoFilter ref="A1:{last_col}{last_row}"/>\n</worksheet>'.encode("utf-8")
            )
        return count

    def _stream_xlsx_workbook(
        self,
        db: DatabaseManager,
        audit_run_id: str,
        target_path: Path,
        domain: str = "",
    ) -> int:
        """Export a complete multi-sheet styled Excel Audit Workbook (.xlsx)."""
        from engine.reports.data_loader import ReportDataLoader

        report_data = ReportDataLoader.load(db, audit_run_id)
        sheet_names = [
            "Summary",
            "Category_Scorecard",
            "Issues",
            "Pages",
            "Links",
            "Site_Artifacts",
        ]

        overrides = "\n".join(
            f'  <Override PartName="/xl/worksheets/sheet{i}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(sheet_names) + 1)
        )
        content_types_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
            '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
            '  <Default Extension="xml" ContentType="application/xml"/>\n'
            '  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>\n'
            '  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>\n'
            f"{overrides}\n"
            '</Types>'
        )
        root_rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
            '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>\n'
            '</Relationships>'
        )
        wb_rels = "\n".join(
            f'  <Relationship Id="rId{i}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, len(sheet_names) + 1)
        )
        style_rid = len(sheet_names) + 1
        workbook_rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
            f"{wb_rels}\n"
            f'  <Relationship Id="rId{style_rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>\n'
            '</Relationships>'
        )
        sheets_xml = "\n".join(
            f'    <sheet name="{name}" sheetId="{i}" r:id="rId{i}"/>'
            for i, name in enumerate(sheet_names, 1)
        )
        workbook_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">\n'
            f'  <sheets>\n{sheets_xml}\n  </sheets>\n'
            '</workbook>'
        )
        styles_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">\n'
            '  <fonts count="2">'
            '<font><sz val="11"/><name val="Calibri"/></font>'
            '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>'
            '</fonts>\n'
            '  <fills count="3">'
            '<fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill>'
            '<fill><patternFill patternType="solid"><fgColor rgb="FF0F172A"/><bgColor indexed="64"/></patternFill></fill>'
            '</fills>\n'
            '  <borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>\n'
            '  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>\n'
            '  <cellXfs count="2">'
            '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
            '</cellXfs>\n'
            '</styleSheet>'
        )

        summary_rows = [
            ["Domain", domain or report_data.domain],
            ["Seed URL", report_data.seed_url],
            ["Audit Run ID", audit_run_id],
            ["Audit Date", report_data.audit_date],
            ["Health Score (0-100)", report_data.health_score if report_data.health_score is not None else "N/A"],
            ["Total Pages Crawled", report_data.total_pages_crawled],
            ["Successful Pages", report_data.successful_pages_count],
            ["Redirect Pages", report_data.redirect_pages_count],
            ["Error Pages", report_data.error_pages_count],
            ["Robots Blocked Pages", report_data.blocked_pages_count],
            ["Pages With Issues", report_data.pages_with_issues_count],
            ["Total Issues", report_data.total_issues_count],
            ["Critical Issues", report_data.critical_issues_count],
            ["Warning Issues", report_data.warning_issues_count],
            ["Info / Advisory Notes", report_data.info_issues_count],
            ["Total Links", len(report_data.links)],
        ]

        scorecard_rows = []
        for cat, items in sorted(report_data.issues_by_category.items()):
            crit = sum(1 for i in items if i.severity == "critical")
            warn = sum(1 for i in items if i.severity == "warning")
            info = sum(1 for i in items if i.severity == "info")
            scorecard_rows.append([cat, len(items), crit, warn, info])

        pages_headers, pages_sql, pages_params, pages_fmt = self._build_pages_query(audit_run_id, {})
        links_headers, links_sql, links_params, links_fmt = self._build_links_query(audit_run_id, {})
        issues_headers, issues_sql, issues_params, issues_fmt = self._build_issues_query(audit_run_id, {})

        artifact_rows = [
            [
                a.artifact_type,
                a.url,
                a.status_code if a.status_code is not None else "",
                a.content_type,
                json.dumps(a.parsed, ensure_ascii=False),
                a.fetched_at,
            ]
            for a in report_data.site_artifacts
        ]

        total_rows = 0
        with zipfile.ZipFile(target_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types_xml)
            zf.writestr("_rels/.rels", root_rels_xml)
            zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels_xml)
            zf.writestr("xl/workbook.xml", workbook_xml)
            zf.writestr("xl/styles.xml", styles_xml)

            total_rows += self._write_xlsx_sheet(zf, "xl/worksheets/sheet1.xml", ["Metric", "Value"], summary_rows)
            total_rows += self._write_xlsx_sheet(
                zf,
                "xl/worksheets/sheet2.xml",
                ["Category", "Total Findings", "Critical", "Warning", "Info"],
                scorecard_rows,
            )
            with db.get_connection() as conn:
                total_rows += self._write_xlsx_sheet(
                    zf,
                    "xl/worksheets/sheet3.xml",
                    issues_headers,
                    conn.execute(issues_sql, issues_params),
                    issues_fmt,
                )
                total_rows += self._write_xlsx_sheet(
                    zf,
                    "xl/worksheets/sheet4.xml",
                    pages_headers,
                    conn.execute(pages_sql, pages_params),
                    pages_fmt,
                )
                total_rows += self._write_xlsx_sheet(
                    zf,
                    "xl/worksheets/sheet5.xml",
                    links_headers,
                    conn.execute(links_sql, links_params),
                    links_fmt,
                )
            total_rows += self._write_xlsx_sheet(
                zf,
                "xl/worksheets/sheet6.xml",
                ["Artifact Type", "URL", "Status Code", "Content Type", "Parsed Summary JSON", "Fetched At"],
                artifact_rows,
            )

        return total_rows

    # -------------------------------------------------------------------------
    # Dataset Query Builders
    # -------------------------------------------------------------------------

    def _build_pages_query(
        self, audit_run_id: str, filters: dict[str, Any]
    ) -> tuple[list[str], str, tuple[Any, ...], Any]:
        headers = [
            "ID",
            "URL",
            "Final URL",
            "Status Code",
            "Depth",
            "Content Type",
            "Response Time (ms)",
            "Size (Bytes)",
            "Success",
            "Is HTML",
            "Is Redirect",
            "Redirect Count",
            "Title",
            "Meta Description",
            "Canonical URL",
            "H1 Count",
            "H2 Count",
            "Word Count",
            "Images Count",
            "Images Missing Alt",
            "Error",
            "Crawled At",
            "Error Type",
            "Crawl Status",
        ]

        conditions = ["p.audit_run_id = ?"]
        params: list[Any] = [audit_run_id]

        status_code = filters.get("status_code")
        if status_code is not None:
            if isinstance(status_code, int):
                conditions.append("p.status_code = ?")
                params.append(status_code)
            elif isinstance(status_code, str) and status_code.strip().isdigit():
                conditions.append("p.status_code = ?")
                params.append(int(status_code.strip()))

        search = filters.get("search")
        if search and isinstance(search, str) and search.strip():
            clean_search = search.strip()
            pattern = f"%{clean_search}%"
            conditions.append("(p.url LIKE ? OR p.final_url LIKE ?)")
            params.extend([pattern, pattern])

        where_clause = " AND ".join(conditions)

        sql = f"""
            SELECT
                p.id,
                p.url,
                p.final_url,
                p.status_code,
                p.depth,
                p.content_type,
                p.response_time_ms,
                p.content_length,
                p.success,
                p.is_html,
                p.is_redirect,
                p.redirect_count,
                COALESCE(m.title, ''),
                COALESCE(m.meta_description, ''),
                COALESCE(m.canonical_url, ''),
                COALESCE(m.h1_count, 0),
                COALESCE(m.h2_count, 0),
                COALESCE(m.word_count, 0),
                COALESCE(m.images_count, 0),
                COALESCE(m.images_missing_alt_count, 0),
                COALESCE(p.error, ''),
                p.crawled_at,
                COALESCE(p.error_type, ''),
                CASE
                    WHEN COALESCE(p.error_type, '') = 'RobotsDisallowed' THEN 'blocked'
                    WHEN (p.status_code IS NOT NULL AND p.status_code >= 400)
                         OR (p.success = 0 AND COALESCE(p.error_type, '') != 'Cancelled') THEN 'error'
                    WHEN p.is_redirect = 1
                         OR (p.status_code IS NOT NULL AND p.status_code >= 300 AND p.status_code < 400) THEN 'redirect'
                    WHEN p.success = 1 THEN 'success'
                    ELSE 'error'
                END AS crawl_status
            FROM pages p
            LEFT JOIN page_seo_metadata m
                ON m.audit_run_id = p.audit_run_id AND m.page_id = p.id
            WHERE {where_clause}
            ORDER BY p.id ASC;
        """

        def formatter(r: tuple[Any, ...]) -> list[Any]:
            return [
                r[0],  # ID
                r[1] or "",  # URL
                r[2] or "",  # Final URL
                r[3] if r[3] is not None else "",  # Status Code
                r[4],  # Depth
                r[5] or "",  # Content Type
                f"{r[6]:.2f}" if isinstance(r[6], (int, float)) else "0.00",  # Response Time
                r[7] if r[7] is not None else 0,  # Content Length
                "true" if bool(r[8]) else "false",  # Success
                "true" if bool(r[9]) else "false",  # Is HTML
                "true" if bool(r[10]) else "false",  # Is Redirect
                r[11],  # Redirect Count
                r[12] or "",  # Title
                r[13] or "",  # Meta Description
                r[14] or "",  # Canonical URL
                r[15],  # H1 Count
                r[16],  # H2 Count
                r[17],  # Word Count
                r[18],  # Images Count
                r[19],  # Images Missing Alt
                r[20] or "",  # Error
                r[21] or "",  # Crawled At
                r[22] or "",  # Error Type
                r[23] or "",  # Crawl Status
            ]

        return headers, sql, tuple(params), formatter

    def _build_links_query(
        self, audit_run_id: str, filters: dict[str, Any]
    ) -> tuple[list[str], str, tuple[Any, ...], Any]:
        headers = [
            "ID",
            "Source Page ID",
            "Source URL",
            "Target Page ID",
            "Target URL",
            "Raw Href",
            "Anchor Text",
            "Rel",
            "Target Attribute",
            "Is Internal",
            "Is Nofollow",
            "Is Sponsored",
            "Is UGC",
            "Target Status Code",
            "Target Final URL",
        ]

        conditions = ["l.audit_run_id = ?"]
        params: list[Any] = [audit_run_id]

        source_page_id = filters.get("source_page_id")
        if source_page_id is not None and isinstance(source_page_id, int):
            conditions.append("l.source_page_id = ?")
            params.append(source_page_id)

        target_page_id = filters.get("target_page_id")
        if target_page_id is not None and isinstance(target_page_id, int):
            conditions.append("l.target_page_id = ?")
            params.append(target_page_id)

        for bool_field in ("is_internal", "is_nofollow", "is_sponsored", "is_ugc"):
            val = filters.get(bool_field)
            if val is not None and isinstance(val, bool):
                conditions.append(f"l.{bool_field} = ?")
                params.append(1 if val else 0)

        search = filters.get("search")
        if search and isinstance(search, str) and search.strip():
            clean_search = search.strip()
            pattern = f"%{clean_search}%"
            conditions.append(
                "(l.url LIKE ? OR l.anchor_text LIKE ? OR l.raw_href LIKE ? OR sp.url LIKE ?)"
            )
            params.extend([pattern, pattern, pattern, pattern])

        where_clause = " AND ".join(conditions)

        sql = f"""
            SELECT
                l.id,
                l.source_page_id,
                COALESCE(sp.url, '') AS source_url,
                l.target_page_id,
                l.url AS target_url,
                l.raw_href,
                COALESCE(l.anchor_text, '') AS anchor_text,
                COALESCE(l.rel, '') AS rel,
                COALESCE(l.target_attr, '') AS target_attr,
                l.is_internal,
                l.is_nofollow,
                l.is_sponsored,
                l.is_ugc,
                tp.status_code AS target_status_code,
                COALESCE(tp.final_url, '') AS target_final_url
            FROM links l
            LEFT JOIN pages sp
                ON sp.id = l.source_page_id AND sp.audit_run_id = l.audit_run_id
            LEFT JOIN pages tp
                ON tp.id = l.target_page_id AND tp.audit_run_id = l.audit_run_id
            WHERE {where_clause}
            ORDER BY l.id ASC;
        """

        def formatter(r: tuple[Any, ...]) -> list[Any]:
            return [
                r[0],  # ID
                r[1],  # Source Page ID
                r[2] or "",  # Source URL
                r[3] if r[3] is not None else "",  # Target Page ID
                r[4] or "",  # Target URL
                r[5] or "",  # Raw Href
                r[6] or "",  # Anchor Text
                r[7] or "",  # Rel
                r[8] or "",  # Target Attribute
                "true" if bool(r[9]) else "false",  # Is Internal
                "true" if bool(r[10]) else "false",  # Is Nofollow
                "true" if bool(r[11]) else "false",  # Is Sponsored
                "true" if bool(r[12]) else "false",  # Is UGC
                r[13] if r[13] is not None else "",  # Target Status Code
                r[14] or "",  # Target Final URL
            ]

        return headers, sql, tuple(params), formatter

    def _build_issues_query(
        self, audit_run_id: str, filters: dict[str, Any]
    ) -> tuple[list[str], str, tuple[Any, ...], Any]:
        headers = [
            "ID",
            "Page ID",
            "Page URL",
            "Code",
            "Category",
            "Severity",
            "Message",
            "Details",
            "Created At",
        ]

        conditions = ["i.audit_run_id = ?"]
        params: list[Any] = [audit_run_id]

        category = filters.get("category")
        if category and isinstance(category, str) and category.strip():
            clean_cat = category.strip().lower()
            if clean_cat != "all":
                conditions.append("LOWER(i.category) = ?")
                params.append(clean_cat)

        severity = filters.get("severity")
        if severity and isinstance(severity, str) and severity.strip():
            clean_sev = severity.strip().lower()
            if clean_sev != "all":
                conditions.append("LOWER(i.severity) = ?")
                params.append(clean_sev)

        page_id = filters.get("page_id")
        if page_id is not None and isinstance(page_id, int):
            conditions.append("i.page_id = ?")
            params.append(page_id)

        where_clause = " AND ".join(conditions)

        sql = f"""
            SELECT
                i.id,
                i.page_id,
                COALESCE(p.url, '') AS page_url,
                i.code,
                i.category,
                i.severity,
                i.message,
                COALESCE(i.details_json, '{{}}') AS details_json,
                i.created_at
            FROM issues i
            LEFT JOIN pages p
                ON p.id = i.page_id AND p.audit_run_id = i.audit_run_id
            WHERE {where_clause}
            ORDER BY i.id ASC;
        """

        def formatter(r: tuple[Any, ...]) -> list[Any]:
            return [
                r[0],  # ID
                r[1] if r[1] is not None else "",  # Page ID
                r[2] or "",  # Page URL
                r[3] or "",  # Code
                r[4] or "",  # Category
                r[5] or "",  # Severity
                r[6] or "",  # Message
                r[7] or "{}",  # Details
                r[8] or "",  # Created At
            ]

        return headers, sql, tuple(params), formatter

    # -------------------------------------------------------------------------
    # Helper Methods
    # -------------------------------------------------------------------------

    def _get_audit_domain(self, db: DatabaseManager, audit_run_id: str) -> str:
        """Lookup project domain for the audit run or fallback to seed URL domain."""
        with db.get_connection() as conn:
            row = conn.execute(
                """
                SELECT p.domain, a.seed_url
                FROM audit_runs a
                LEFT JOIN projects p ON p.id = a.project_id
                WHERE a.id = ?;
                """,
                (audit_run_id,),
            ).fetchone()

            if row is None:
                raise ValueError(f"Audit run '{audit_run_id}' not found.")

            domain = row[0]
            if not domain:
                # Derive from seed_url
                from urllib.parse import urlparse

                seed_url = row[1] or ""
                domain = urlparse(seed_url).hostname or "site"

            return str(domain)

    def _resolve_output_path(
        self,
        domain: str,
        audit_run_id: str,
        dataset_type: DatasetType,
        file_format: ExportFormat,
        output_path: str | Path | None,
    ) -> Path:
        """Determine final output path with collision safety if default path is used."""
        ext = f".{file_format.value}"

        if output_path:
            p = Path(output_path)
            # If path points to an existing directory or ends with a separator, treat as directory
            if p.is_dir() or str(output_path).endswith(("/", "\\")):
                clean_dom = _sanitize_filename(domain)
                timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
                short_id = audit_run_id[:8]
                filename = f"seo_{dataset_type.value}_{clean_dom}_{timestamp}_{short_id}{ext}"
                return _resolve_collision_safe_path(p / filename)

            # If user specified a file path without extension, append it
            if not p.suffix:
                p = p.with_suffix(ext)
            return p

        clean_dom = _sanitize_filename(domain)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        short_id = audit_run_id[:8]
        filename = f"seo_{dataset_type.value}_{clean_dom}_{timestamp}_{short_id}{ext}"

        base_path = self.default_dir / filename
        return _resolve_collision_safe_path(base_path)


# =============================================================================
# Standalone Convenience Function
# =============================================================================


def export_dataset(
    db: DatabaseManager,
    audit_run_id: str,
    dataset_type: DatasetType | str,
    file_format: ExportFormat | str = ExportFormat.CSV,
    output_path: str | Path | None = None,
    filters: dict[str, Any] | None = None,
    default_dir: str | Path | None = None,
) -> ExportResult:
    """Convenience function for streaming dataset exports."""
    service = ExportService(default_dir=default_dir)
    return service.export_dataset(
        db=db,
        audit_run_id=audit_run_id,
        dataset_type=dataset_type,
        file_format=file_format,
        output_path=output_path,
        filters=filters,
    )
