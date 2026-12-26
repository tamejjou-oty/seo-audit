"""Regression & integration tests for XML Sitemap Generator (v2.0.0)."""

from __future__ import annotations

import io
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest

from engine.desktop_bridge import DesktopBridge
from engine.export.sitemap_generator import SITEMAP_MAX_URLS, generate_xml_sitemap
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.models import PageRecord, PageSeoMetadata
from engine.storage.repositories import (
    AuditRunRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
)

SM_NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}


def _setup_db(tmp_path: Path, name: str = "sm_reg.db") -> tuple[DatabaseManager, str]:
    db = DatabaseManager(str(tmp_path / name))
    MigrationRunner(db).migrate()
    proj = ProjectRepository(db).create_project("SitemapQA", "https://example.com")
    run = AuditRunRepository(db).create_audit_run(proj.id, "https://example.com", {"max_pages": 100})
    return db, run.id


def _parse_locs(xml_path: str | Path) -> list[str]:
    tree = ET.parse(str(xml_path))
    root = tree.getroot()
    return [el.text.strip() for el in root.findall(".//sm:loc", SM_NS) if el.text]


def test_list_meta_robots_and_directives_exact_regression(tmp_path: Path) -> None:
    """Reproduces the exact v2.0.0 bug where meta_robots is a list[str]."""
    db, run_id = _setup_db(tmp_path)
    try:
        pr = PageRepository(db)
        mr = PageSeoMetadataRepository(db)

        p_ok = pr.insert_page(
            PageRecord(
                audit_run_id=run_id,
                url="https://example.com/",
                final_url="https://example.com/",
                status_code=200,
                depth=0,
                content_type="text/html; charset=utf-8",
            )
        )
        p_meta_noindex = pr.insert_page(
            PageRecord(
                audit_run_id=run_id,
                url="https://example.com/hidden-meta",
                final_url="https://example.com/hidden-meta",
                status_code=200,
                depth=1,
                content_type="text/html",
            )
        )
        p_dir_noindex = pr.insert_page(
            PageRecord(
                audit_run_id=run_id,
                url="https://example.com/hidden-dir",
                final_url="https://example.com/hidden-dir",
                status_code=200,
                depth=1,
                content_type="text/html",
            )
        )
        p_header_noindex = pr.insert_page(
            PageRecord(
                audit_run_id=run_id,
                url="https://example.com/hidden-header",
                final_url="https://example.com/hidden-header",
                status_code=200,
                depth=1,
                content_type="text/html",
                headers={"X-Robots-Tag": "NOINDEX, nofollow"},
            )
        )

        # Exact runtime structure produced by html_parser -> PageSeoMetadata
        mr.insert_metadata(
            PageSeoMetadata(
                page_id=p_ok.id,
                audit_run_id=run_id,
                meta_robots=["index, follow"],
                robots_directives=["follow", "index"],
                canonical_url="https://example.com/",
            )
        )
        mr.insert_metadata(
            PageSeoMetadata(
                page_id=p_meta_noindex.id,
                audit_run_id=run_id,
                meta_robots=["noindex, follow"],
                robots_directives=["follow"],
            )
        )
        mr.insert_metadata(
            PageSeoMetadata(
                page_id=p_dir_noindex.id,
                audit_run_id=run_id,
                meta_robots=[],
                robots_directives=["noindex"],
            )
        )
        mr.insert_metadata(
            PageSeoMetadata(
                page_id=p_header_noindex.id,
                audit_run_id=run_id,
                meta_robots=["index, follow"],
                robots_directives=["index"],
            )
        )

        res = generate_xml_sitemap(db, run_id, output_dir=tmp_path / "out")
        assert not res.is_index
        assert res.url_count == 1
        assert res.skipped_count == 3
        assert _parse_locs(res.primary_file) == ["https://example.com/"]
    finally:
        db.close()


def test_list_content_type_and_missing_malformed_metadata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Safely handles list content_type, list X-Robots-Tag, missing & malformed metadata."""
    db, run_id = _setup_db(tmp_path)
    try:
        fake_pages = [
            SimpleNamespace(
                id=1,
                url="https://example.com/list-html",
                final_url="https://example.com/list-html",
                status_code=200,
                depth="1",
                content_type=["text/html", "charset=utf-8"],
                headers={"x-robots-tag": ["index", "follow"]},
            ),
            SimpleNamespace(
                id=2,
                url="https://example.com/list-pdf",
                final_url="https://example.com/list-pdf",
                status_code=200,
                depth=1,
                content_type=["application/pdf"],
                headers={},
            ),
            SimpleNamespace(
                id=3,
                url="https://example.com/list-xrobots-noindex",
                final_url="https://example.com/list-xrobots-noindex",
                status_code=200,
                depth=1,
                content_type="text/html",
                headers={"X-Robots-Tag": ["all", "noindex"]},
            ),
            SimpleNamespace(
                id=4,
                url="https://example.com/no-metadata",
                final_url=None,
                status_code=200,
                depth=None,
                content_type="text/html",
                headers=None,
            ),
            SimpleNamespace(
                id=5,
                url="not-a-valid-url",
                final_url=None,
                status_code=200,
                depth=1,
                content_type="text/html",
                headers={},
            ),
        ]
        fake_meta = [
            SimpleNamespace(
                page_id=1,
                meta_robots=["index", "follow"],
                robots_directives=None,
                canonical_url=["https://example.com/list-html"],
            ),
            SimpleNamespace(
                page_id=4,
                meta_robots=None,
                robots_directives=None,
                canonical_url="http://[::invalid",
            ),
        ]
        monkeypatch.setattr(PageRepository, "list_pages", lambda self, *a, **kw: fake_pages)
        monkeypatch.setattr(PageSeoMetadataRepository, "list_metadata_for_audit", lambda self, *a, **kw: fake_meta)

        res = generate_xml_sitemap(db, run_id, output_dir=tmp_path / "out")
        assert res.url_count == 2
        assert res.skipped_count == 3
        locs = _parse_locs(res.primary_file)
        assert "https://example.com/list-html" in locs
        assert "https://example.com/no-metadata" in locs
    finally:
        db.close()


def test_canonical_and_status_filtering(tmp_path: Path) -> None:
    db, run_id = _setup_db(tmp_path)
    try:
        pr = PageRepository(db)
        mr = PageSeoMetadataRepository(db)

        p_self = pr.insert_page(PageRecord(audit_run_id=run_id, url="https://example.com/a", final_url="https://example.com/a", status_code=200, content_type="text/html"))
        p_other_canon = pr.insert_page(PageRecord(audit_run_id=run_id, url="https://example.com/b?ref=1", final_url="https://example.com/b?ref=1", status_code=200, content_type="text/html"))
        pr.insert_page(PageRecord(audit_run_id=run_id, url="https://example.com/404", final_url="https://example.com/404", status_code=404, content_type="text/html"))

        mr.insert_metadata(PageSeoMetadata(page_id=p_self.id, audit_run_id=run_id, canonical_url="https://example.com/a/"))
        mr.insert_metadata(PageSeoMetadata(page_id=p_other_canon.id, audit_run_id=run_id, canonical_url="https://example.com/canonical-target"))

        res_strict = generate_xml_sitemap(db, run_id, output_dir=tmp_path / "strict", only_canonical=True)
        assert _parse_locs(res_strict.primary_file) == ["https://example.com/a"]

        res_loose = generate_xml_sitemap(db, run_id, output_dir=tmp_path / "loose", only_canonical=False)
        assert set(_parse_locs(res_loose.primary_file)) == {
            "https://example.com/a",
            "https://example.com/b?ref=1",
        }
    finally:
        db.close()


def test_over_50000_urls_creates_valid_sitemap_index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifies automatic sitemapindex splitting strictly above 50,000 URLs."""
    db, run_id = _setup_db(tmp_path)
    try:
        total = SITEMAP_MAX_URLS + 2
        fake_pages = [
            SimpleNamespace(
                id=i,
                url=f"https://example.com/p/{i}",
                final_url=f"https://example.com/p/{i}",
                status_code=200,
                depth=1,
                content_type="text/html",
                headers={},
            )
            for i in range(1, total + 1)
        ]
        monkeypatch.setattr(PageRepository, "list_pages", lambda self, *a, **kw: fake_pages)
        monkeypatch.setattr(PageSeoMetadataRepository, "list_metadata_for_audit", lambda self, *a, **kw: [])

        res = generate_xml_sitemap(db, run_id, output_dir=tmp_path / "big")
        assert res.is_index is True
        assert res.url_count == total
        assert len(res.files) == 3  # part1 (50,000) + part2 (2) + sitemap_index

        index_tree = ET.parse(res.primary_file)
        assert index_tree.getroot().tag.endswith("sitemapindex")
        assert len(_parse_locs(res.primary_file)) == 2
        assert len(_parse_locs(res.files[0])) == SITEMAP_MAX_URLS
        assert len(_parse_locs(res.files[1])) == 2
    finally:
        db.close()


def test_validation_errors_are_explicit(tmp_path: Path) -> None:
    db, run_id = _setup_db(tmp_path)
    try:
        with pytest.raises(ValueError, match="non-empty"):
            generate_xml_sitemap(db, "   ")
        with pytest.raises(ValueError, match="not found"):
            generate_xml_sitemap(db, "does-not-exist")
        with pytest.raises(ValueError, match="Invalid changefreq"):
            generate_xml_sitemap(db, run_id, changefreq="every_century")
        with pytest.raises(ValueError, match="max_urls_per_file"):
            generate_xml_sitemap(db, run_id, max_urls_per_file=0)
    finally:
        db.close()


def test_desktop_bridge_ipc_generate_xml_sitemap_end_to_end(tmp_path: Path) -> None:
    """Verifies DesktopBridge NDJSON IPC path invokes sitemap generator and emits valid XML."""
    db_path = tmp_path / "ipc_sm.db"
    db = DatabaseManager(str(db_path))
    MigrationRunner(db).migrate()
    proj = ProjectRepository(db).create_project("IPC", "https://example.com")
    run = AuditRunRepository(db).create_audit_run(proj.id, "https://example.com", {"max_pages": 10})
    p = PageRepository(db).insert_page(
        PageRecord(
            audit_run_id=run.id,
            url="https://example.com/",
            final_url="https://example.com/",
            status_code=200,
            depth=0,
            content_type="text/html",
        )
    )
    PageSeoMetadataRepository(db).insert_metadata(
        PageSeoMetadata(
            page_id=p.id,
            audit_run_id=run.id,
            meta_robots=["index", "follow"],
            robots_directives=["index", "follow"],
        )
    )
    db.close()

    out_buf = io.StringIO()
    bridge = DesktopBridge(stdout=out_buf)
    try:
        bridge.handle_command_line(json.dumps({"request_id": "r1", "action": "init", "db_path": str(db_path)}))
        bridge.handle_command_line(
            json.dumps({
                "request_id": "r2",
                "action": "generate_xml_sitemap",
                "audit_run_id": run.id,
                "output_dir": str(tmp_path / "ipc_out"),
                "only_indexable": True,
            })
        )
        events = [json.loads(line) for line in out_buf.getvalue().splitlines() if line.strip()]
        sm_event = next(e for e in events if e.get("request_id") == "r2")
        assert sm_event["type"] == "ack", f"Unexpected error event: {sm_event}"
        assert sm_event["status"] == "ok"
        assert sm_event["data"]["url_count"] == 1
        assert _parse_locs(sm_event["data"]["primary_file"]) == ["https://example.com/"]
    finally:
        if bridge.db is not None:
            bridge.db.close()
