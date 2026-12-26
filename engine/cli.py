"""Command Line Automation (CLI) for SEO TOP AUDIT v2.

Usage examples:
    python -m engine.cli crawl https://example.com --max-pages 500 --sitemap --export xlsx
    python -m engine.cli list-audits
    python -m engine.cli sitemap <audit_run_id>
    python -m engine.cli export <audit_run_id> --format csv --dataset issues
    python -m engine.cli looker <audit_run_id> --format csv
    python -m engine.cli mcp
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from engine.audit.coordinator import run_audit
from engine.crawler.crawler import CrawlConfig
from engine.export import DatasetType, ExportFormat, export_dataset
from engine.export.looker_export import export_looker_dataset
from engine.export.sitemap_generator import generate_xml_sitemap
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.paths import DEFAULT_DB_PATH
from engine.storage.repositories import AuditRunRepository


def _open_db(db_path: str | None) -> DatabaseManager:
    db = DatabaseManager(db_path or str(DEFAULT_DB_PATH))
    MigrationRunner(db).migrate()
    return db


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="seotop", description="SEO TOP AUDIT v2 CLI")
    parser.add_argument("--db", default=None, help="Path to SQLite database file.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_crawl = sub.add_parser("crawl", help="Crawl and audit a website.")
    p_crawl.add_argument("url", help="Target website URL.")
    p_crawl.add_argument("--max-pages", type=int, default=500)
    p_crawl.add_argument("--max-depth", type=int, default=5)
    p_crawl.add_argument("--concurrency", type=int, default=4)
    p_crawl.add_argument("--render-js", action="store_true")
    p_crawl.add_argument("--sitemap", action="store_true", help="Generate XML sitemap after crawl.")
    p_crawl.add_argument("--export", default=None, choices=["csv", "tsv", "json", "html", "xlsx"])
    p_crawl.add_argument("--output-dir", default=None)

    sub.add_parser("list-audits", help="List stored audit runs.")

    p_sm = sub.add_parser("sitemap", help="Generate XML sitemap from an audit run.")
    p_sm.add_argument("audit_run_id")
    p_sm.add_argument("--output-dir", default=None)
    p_sm.add_argument("--include-noindex", action="store_true")

    p_exp = sub.add_parser("export", help="Export crawl data.")
    p_exp.add_argument("audit_run_id")
    p_exp.add_argument("--dataset", default="issues", choices=["pages", "links", "issues", "workbook"])
    p_exp.add_argument("--format", default="csv", choices=["csv", "tsv", "json", "html", "xlsx"])
    p_exp.add_argument("--output-dir", default=None)

    p_looker = sub.add_parser("looker", help="Export flattened Looker Studio dataset.")
    p_looker.add_argument("audit_run_id")
    p_looker.add_argument("--format", default="csv", choices=["csv", "json"])
    p_looker.add_argument("--output-dir", default=None)

    sub.add_parser("mcp", help="Start the stdio MCP Server for AI agents.")

    args = parser.parse_args(argv)

    if args.command == "mcp":
        from engine.mcp_server import run_mcp_stdio_server

        return run_mcp_stdio_server(db_path=args.db)

    db = _open_db(args.db)
    try:
        if args.command == "list-audits":
            runs = AuditRunRepository(db).list_all_audit_runs(limit=100, offset=0)
            payload = [
                {
                    "id": r.id,
                    "target_url": r.seed_url,
                    "status": r.status,
                }
                for r in runs
            ]
            print(json.dumps(payload, indent=2, ensure_ascii=False))
            return 0

        if args.command == "crawl":
            cfg = CrawlConfig(
                seed_url=args.url,
                max_pages=args.max_pages,
                max_depth=args.max_depth,
                concurrency=args.concurrency,
                render_js=bool(args.render_js),
            )
            result = run_audit(db, cfg)
            out: dict[str, object] = {
                "audit_run_id": result.audit_run.id,
                "target_url": result.audit_run.target_url,
                "status": result.audit_run.status,
            }
            if args.sitemap:
                sm = generate_xml_sitemap(db, result.audit_run.id, output_dir=args.output_dir)
                out["sitemap"] = sm.to_dict()
            if args.export:
                exp = export_dataset(
                    db,
                    result.audit_run.id,
                    DatasetType.WORKBOOK if args.export == "xlsx" else DatasetType.ISSUES,
                    ExportFormat(args.export),
                    output_dir=Path(args.output_dir) if args.output_dir else None,
                )
                out["export_path"] = str(exp.file_path)
            print(json.dumps(out, indent=2, ensure_ascii=False))
            return 0

        if args.command == "sitemap":
            sm = generate_xml_sitemap(
                db,
                args.audit_run_id,
                output_dir=args.output_dir,
                only_indexable=not bool(args.include_noindex),
            )
            print(json.dumps(sm.to_dict(), indent=2, ensure_ascii=False))
            return 0

        if args.command == "export":
            exp = export_dataset(
                db,
                args.audit_run_id,
                DatasetType(args.dataset),
                ExportFormat(args.format),
                output_dir=Path(args.output_dir) if args.output_dir else None,
            )
            print(json.dumps({"file_path": str(exp.file_path), "rows": exp.row_count}, indent=2))
            return 0

        if args.command == "looker":
            res = export_looker_dataset(db, args.audit_run_id, fmt=args.format, output_dir=args.output_dir)
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0

        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
