"""Model Context Protocol (MCP) Server for SEO TOP AUDIT v2.

Implements a zero-dependency stdio JSON-RPC 2.0 MCP server so AI assistants
(Claude, Cursor, Antigravity, etc.) can inspect audits, compare runs, detect
near duplicates, segment URLs, and generate XML sitemaps directly.
"""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from engine.comparison import compare_audit_runs
from engine.export.looker_export import export_looker_dataset
from engine.export.sitemap_generator import generate_xml_sitemap
from engine.intelligence.near_duplicate import detect_near_duplicates_for_audit
from engine.intelligence.segmentation import compute_segmentation_report
from engine.intelligence.semantic_clustering import analyze_semantic_clustering_for_audit
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.paths import DEFAULT_DB_PATH
from engine.storage.repositories import AuditRunRepository, IssueRepository, PageRepository

SERVER_INFO = {"name": "seo-top-audit-mcp", "version": "2.0.0"}

TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "name": "list_audits",
        "description": "List stored SEO audit runs in the local SQLite database.",
        "inputSchema": {"type": "object", "properties": {"limit": {"type": "integer", "default": 20}}},
    },
    {
        "name": "list_issues",
        "description": "List SEO issues detected for a specific audit_run_id.",
        "inputSchema": {
            "type": "object",
            "required": ["audit_run_id"],
            "properties": {
                "audit_run_id": {"type": "string"},
                "limit": {"type": "integer", "default": 50},
            },
        },
    },
    {
        "name": "generate_sitemap",
        "description": "Generate an XML sitemap from a completed audit run.",
        "inputSchema": {
            "type": "object",
            "required": ["audit_run_id"],
            "properties": {"audit_run_id": {"type": "string"}},
        },
    },
    {
        "name": "detect_near_duplicates",
        "description": "Run SimHash near-duplicate content detection on an audit run.",
        "inputSchema": {
            "type": "object",
            "required": ["audit_run_id"],
            "properties": {
                "audit_run_id": {"type": "string"},
                "min_similarity": {"type": "number", "default": 85.0},
            },
        },
    },
    {
        "name": "segment_audit",
        "description": "Group crawled URLs into segments and calculate per-segment health scores.",
        "inputSchema": {
            "type": "object",
            "required": ["audit_run_id"],
            "properties": {"audit_run_id": {"type": "string"}},
        },
    },
    {
        "name": "semantic_clusters",
        "description": "Run local TF-IDF semantic similarity & content clustering on an audit run.",
        "inputSchema": {
            "type": "object",
            "required": ["audit_run_id"],
            "properties": {"audit_run_id": {"type": "string"}},
        },
    },
    {
        "name": "compare_audits",
        "description": "Compare two audit runs side-by-side.",
        "inputSchema": {
            "type": "object",
            "required": ["baseline_id", "current_id"],
            "properties": {"baseline_id": {"type": "string"}, "current_id": {"type": "string"}},
        },
    },
    {
        "name": "export_looker",
        "description": "Export a flattened Looker Studio CSV/JSON dataset.",
        "inputSchema": {
            "type": "object",
            "required": ["audit_run_id"],
            "properties": {"audit_run_id": {"type": "string"}, "format": {"type": "string", "default": "csv"}},
        },
    },
]


class SeoMcpServer:
    """Handles MCP JSON-RPC 2.0 requests against the local SQLite database."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        if name == "list_audits":
            runs = AuditRunRepository(self.db).list_all_audit_runs(limit=int(arguments.get("limit", 20)), offset=0)
            return [{"id": r.id, "target_url": r.seed_url, "status": r.status} for r in runs]
        if name == "list_issues":
            issues = IssueRepository(self.db).list_issues_for_audit(
                str(arguments["audit_run_id"]), limit=int(arguments.get("limit", 50)), offset=0
            )
            return [
                {
                    "code": getattr(i, "code", ""),
                    "severity": str(getattr(i, "severity", "")),
                    "message": getattr(i, "message", ""),
                    "page_id": getattr(i, "page_id", None),
                }
                for i in issues
            ]
        if name == "generate_sitemap":
            return generate_xml_sitemap(self.db, str(arguments["audit_run_id"])).to_dict()
        if name == "detect_near_duplicates":
            return detect_near_duplicates_for_audit(
                self.db,
                str(arguments["audit_run_id"]),
                min_similarity=float(arguments.get("min_similarity", 85.0)),
            )
        if name == "segment_audit":
            return compute_segmentation_report(self.db, str(arguments["audit_run_id"]))
        if name == "semantic_clusters":
            return analyze_semantic_clustering_for_audit(self.db, str(arguments["audit_run_id"]))
        if name == "compare_audits":
            return compare_audit_runs(self.db, str(arguments["baseline_id"]), str(arguments["current_id"])).to_dict()
        if name == "export_looker":
            return export_looker_dataset(
                self.db, str(arguments["audit_run_id"]), fmt=str(arguments.get("format", "csv"))
            )
        raise ValueError(f"Unknown MCP tool: '{name}'")

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any] | None:
        method = req.get("method")
        req_id = req.get("id")
        params = req.get("params") or {}

        if method == "notifications/initialized":
            return None

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": SERVER_INFO,
                    "capabilities": {"tools": {}},
                },
            }
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_SCHEMA}}
        if method == "tools/call":
            tool_name = str(params.get("name") or "")
            tool_args = params.get("arguments") or {}
            try:
                out = self.call_tool(tool_name, tool_args)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=2)}],
                        "isError": False,
                    },
                }
            except Exception as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True},
                }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }


def run_mcp_stdio_server(
    *,
    db_path: str | None = None,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
) -> int:
    """Run the MCP server loop over stdio."""
    in_stream = stdin or sys.stdin
    out_stream = stdout or sys.stdout
    db = DatabaseManager(db_path or str(DEFAULT_DB_PATH))
    MigrationRunner(db).migrate()
    server = SeoMcpServer(db)
    try:
        for line in in_stream:
            text = line.strip()
            if not text:
                continue
            try:
                req = json.loads(text)
            except Exception:
                continue
            resp = server.handle_request(req)
            if resp is not None:
                out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out_stream.flush()
        return 0
    finally:
        db.close()
