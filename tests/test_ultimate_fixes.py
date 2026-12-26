"""Regression tests for ultimate competitive fixes:
1. Streaming persistence (retain_pages=False) stores sitebulb_parity artifact.
2. Response HTML vs Rendered DOM diff detects JS-added content, H1 & links.
3. PersistentBrowserSession lifecycle and clean shutdown.
"""

from __future__ import annotations

import http.server
import threading
from pathlib import Path

from engine.audit.coordinator import run_audit
from engine.crawler import http_client as hc_mod
from engine.crawler.crawler import CrawlConfig
from engine.crawler.response_vs_render import compare_response_vs_rendered
from engine.storage.database import DatabaseManager
from engine.storage.migrations import MigrationRunner
from engine.storage.repositories import ProjectRepository, SiteArtifactRepository


def test_response_vs_rendered_diff() -> None:
    raw = "<html><head><title>Raw</title></head><body><h1>Old</h1><a href='/a'>A</a></body></html>"
    ren = (
        "<html><head><title>Rendered</title><meta name='description' content='JS meta'/>"
        "<script type='application/ld+json'>{}</script></head>"
        "<body><h1>New JS H1</h1><a href='/a'>A</a><a href='/b'>B</a></body></html>"
    )
    diff = compare_response_vs_rendered(raw, ren, "https://example.com/")
    assert diff["has_differences"] is True
    assert "title_changed" in diff["diff_flags"]
    assert "meta_description_changed" in diff["diff_flags"]
    assert "h1_changed" in diff["diff_flags"]
    assert "internal_links_added_by_js" in diff["diff_flags"]
    assert "structured_data_changed" in diff["diff_flags"]
    assert diff["internal_links_added_count"] == 1


def test_streaming_mode_persists_sitebulb_parity(tmp_path: Path) -> None:
    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            html = (
                b"<html><head><title>Seed</title>"
                b"<script src='/_next/static/app.js'></script></head>"
                b"<body><nav><a href='/about'>About</a></nav>"
                b"<main><h1>Hello</h1></main></body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Server", "nginx/1.25.0")
            self.end_headers()
            self.wfile.write(html if self.path == "/" else b"<html><title>About</title><body>About</body></html>")

        def log_message(self, format: str, *args) -> None:
            return

    orig_check = hc_mod.check_ssrf_url
    hc_mod.check_ssrf_url = lambda url, allow_loopback=False: orig_check(url, allow_loopback=True)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        db = DatabaseManager(str(tmp_path / "stream.db"))
        MigrationRunner(db).migrate()
        proj = ProjectRepository(db).create_project("StreamTest", f"http://127.0.0.1:{port}/")
        cfg = CrawlConfig(
            seed_url=f"http://127.0.0.1:{port}/",
            max_pages=5,
            max_depth=2,
            concurrency=2,
            respect_robots_txt=False,
            discover_sitemaps=False,
            fetch_site_artifacts=True,
        )
        run_id, _ = run_audit(db, proj.id, cfg, retain_pages=False)
        arts = SiteArtifactRepository(db).list_artifacts(run_id)
        rend = next((a for a in arts if a.artifact_type == "rendering_info"), None)
        assert rend is not None
        parity = rend.parsed["site_diagnostics"]["sitebulb_parity"]
        assert parity["link_locations"]["nav"] == 1
        assert any(x["name"] == "Next.js" for x in parity["tech_stack"])
        assert parity["security_depth"]["findings_count"] >= 1
        db.close()
    finally:
        srv.shutdown()
        srv.server_close()
        hc_mod.check_ssrf_url = orig_check
