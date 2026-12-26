"""Integration test proving Sitebulb-parity modules work through IPC & Developer PDF."""

from __future__ import annotations

import io
import json
from pathlib import Path

from reportlab.platypus import Paragraph

from engine.desktop_bridge import DesktopBridge
from engine.reports.data_loader import ReportDataLoader
from engine.reports.styles import ReportStyles
from engine.reports.v2_sections import build_v2_developer_appendices
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.repositories import (
    AuditRunRepository,
    ProjectRepository,
    SiteArtifactRepository,
)


def test_parity_artifact_persists_ipc_and_renders_appendix_m(tmp_path: Path) -> None:
    db_path = tmp_path / "parity_int.db"
    db = DatabaseManager(str(db_path))
    MigrationRunner(db).migrate()
    proj = ProjectRepository(db).create_project("ParityInt", "https://example.com")
    run = AuditRunRepository(db).create_audit_run(proj.id, "https://example.com", {"max_pages": 10})

    from engine.storage.models import SiteArtifactRecord

    SiteArtifactRepository(db).upsert_artifact(
        SiteArtifactRecord(
            audit_run_id=run.id,
            artifact_type="rendering_info",
            url="https://example.com/",
            status_code=200,
            content_type="",
            content="",
            parsed={
                "enabled": True,
                "site_diagnostics": {
                    "sitebulb_parity": {
                        "url": "https://example.com/",
                        "link_locations": {"nav": 4, "main": 6, "header": 1, "aside": 0, "footer": 3, "unknown": 0},
                        "tech_stack": [{"name": "Next.js", "category": "Frontend Framework", "confidence": "high", "evidence": "HTML contains '/_next/static/'"}],
                        "security_depth": {"findings_count": 2, "scripts_missing_sri": ["https://cdn.x/a.js"], "styles_missing_sri": []},
                        "cookies": {"cookie_count": 1, "consent_banner_detected": True},
                        "performance": {"dom_node_count": 420, "render_blocking_scripts": 0, "images_non_modern_format": 2, "compressed": True, "cwv_field_metrics": "unavailable"},
                    }
                },
            },
        )
    )

    # 1. Verify Developer PDF Appendix M renders from persisted artifact
    data = ReportDataLoader().load(db, run.id)
    flowables = build_v2_developer_appendices(data, ReportStyles(), [])
    joined = "\n".join(f.text for f in flowables if isinstance(f, Paragraph))
    from reportlab.platypus import Table

    assert "Appendix M: Sitebulb-Parity Diagnostics" in joined
    assert "nav=4, main=6" in joined
    table_text = " ".join(
        cell.text
        for f in flowables
        if isinstance(f, Table)
        for row in f._cellvalues
        for cell in row
        if isinstance(cell, Paragraph)
    )
    assert "Next.js" in table_text
    db.close()

    # 2. Verify DesktopBridge NDJSON IPC returns persisted parity artifact
    out_buf = io.StringIO()
    bridge = DesktopBridge(stdout=out_buf)
    try:
        bridge.handle_command_line(json.dumps({"request_id": "1", "action": "init", "db_path": str(db_path)}))
        bridge.handle_command_line(json.dumps({"request_id": "2", "action": "get_sitebulb_parity_diagnostics", "audit_run_id": run.id}))
        events = [json.loads(line) for line in out_buf.getvalue().splitlines() if line.strip()]
        ev = next(e for e in events if e.get("request_id") == "2")
        assert ev["type"] == "ack"
        assert ev["data"]["available"] is True
        assert ev["data"]["parity"]["tech_stack"][0]["name"] == "Next.js"
    finally:
        if bridge.db is not None:
            bridge.db.close()
