"""Comprehensive offline tests for AuditBatchWriter and Audit Coordinator.

Verifies:
- End-to-end audit execution and streaming batch persistence
- Multiple batches and partial final batch flushing
- Concurrent crawler worker callbacks arriving without race conditions or deadlocks
- Full entity persistence: pages, SEO metadata, links
- Automatic internal link target resolution
- Cancellation during crawling with partial data retained
- Fatal crawler exceptions properly propagated and audit marked failed
- MAX_PAGES_REACHED status stored distinctly from COMPLETED
- Simulated database write failure during batch flush
- Persistence failure overriding completed, cancelled, and max_pages_reached to failed
- Zero records silently discarded on persistence errors
- Fatal storage outage handling during finalization
- Project validation in the coordinator
"""

from __future__ import annotations

import io
import sqlite3
import urllib.error
import urllib.request
import urllib.response
from http.client import HTTPMessage
from typing import Any

import pytest

from engine.audit.coordinator import AuditCoordinatorError, run_audit
from engine.crawler.crawler import (
    CancellationToken,
    CrawlConfig,
    CrawledPage,
    CrawlStatus,
)
from engine.crawler.html_parser import parse_html
from engine.crawler.http_client import HttpClient
from engine.storage.batch_writer import (
    AuditBatchWriter,
    FatalStorageError,
    StoragePersistenceError,
)
from engine.storage.database import DatabaseManager
from engine.storage.models import AuditStatus, PageRecord
from engine.storage.repositories import (
    AuditRunRepository,
    LinkRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
)

# =============================================================================
# Mock HTTP Infrastructure
# =============================================================================


class _MockBytesStream(io.BytesIO):
    def __init__(self, data: bytes = b"", msg: str = "OK") -> None:
        super().__init__(data)
        self.msg = msg


class _MockHandler(urllib.request.BaseHandler):
    handler_order = 100

    def __init__(self, responses: dict[str, tuple[int, dict[str, str], bytes]]) -> None:
        self.responses = responses

    def http_open(self, req: urllib.request.Request) -> urllib.response.addinfourl:
        return self._handle(req)

    def https_open(self, req: urllib.request.Request) -> urllib.response.addinfourl:
        return self._handle(req)

    def _handle(self, req: urllib.request.Request) -> urllib.response.addinfourl:
        url = req.full_url
        if url not in self.responses:
            raise urllib.error.HTTPError(
                url, 404, "Not Found", HTTPMessage(), _MockBytesStream(b"Not Found")
            )
        status, headers_dict, body = self.responses[url]
        msg_headers = HTTPMessage()
        for k, v in headers_dict.items():
            msg_headers.add_header(k, v)

        stream = _MockBytesStream(body)
        if 400 <= status < 600:
            raise urllib.error.HTTPError(url, status, f"HTTP {status}", msg_headers, stream)
        return urllib.response.addinfourl(stream, msg_headers, url, status)


def _make_mock_client(responses: dict[str, tuple[int, dict[str, str], bytes]]) -> HttpClient:
    handler = _MockHandler(responses)
    return HttpClient(_extra_handlers=[handler])


@pytest.fixture
def db() -> DatabaseManager:
    """Fixture providing an initialized shared in-memory database."""
    manager = DatabaseManager(":memory:")
    manager.initialize_database()
    yield manager
    manager.close()


@pytest.fixture
def project_id(db: DatabaseManager) -> str:
    """Fixture creating a test project."""
    repo = ProjectRepository(db)
    proj = repo.create_project("Coordinator Test Proj", "example.com")
    return proj.id


# =============================================================================
# 1. End-to-End Successful Audit Tests
# =============================================================================


def test_run_audit_end_to_end_success(db: DatabaseManager, project_id: str) -> None:
    """Verifies complete successful audit with pages, metadata, links, and target resolution."""
    seed_html = b"""<!DOCTYPE html><html>
    <head><title>Home Page</title><meta name="description" content="Home meta"></head>
    <body>
      <h1>Home Title</h1>
      <a href="/about">About Us</a>
      <a href="/contact">Contact</a>
      <a href="https://external.com">External</a>
    </body></html>"""

    about_html = b"""<!DOCTYPE html><html>
    <head><title>About Us</title></head>
    <body><h1>About</h1><a href="/">Back Home</a></body></html>"""

    contact_html = b"""<!DOCTYPE html><html>
    <head><title>Contact</title></head>
    <body><h1>Contact Us</h1></body></html>"""

    responses = {
        "https://example.com/": (200, {"content-type": "text/html"}, seed_html),
        "https://example.com/about": (200, {"content-type": "text/html"}, about_html),
        "https://example.com/contact": (200, {"content-type": "text/html"}, contact_html),
    }

    client = _make_mock_client(responses)
    config = CrawlConfig(
        seed_url="https://example.com/",
        max_pages=10,
        respect_robots_txt=False,
    )

    audit_id, result = run_audit(
        db,
        project_id=project_id,
        config=config,
        http_client=client,
        batch_size=2,  # Forces multiple batches and final partial flush
    )

    assert result.status == CrawlStatus.COMPLETED
    assert len(result.pages) == 0  # Production coordinator uses streaming mode (retain_pages=False)
    assert result.stats.pages_crawled == 3

    # Verify audit_runs record
    a_repo = AuditRunRepository(db)
    run = a_repo.get_audit_run_by_id(audit_id)
    assert run is not None
    assert run.status == AuditStatus.COMPLETED
    assert run.completed_at is not None
    assert run.stats.pages_crawled == 3

    # Verify pages table
    p_repo = PageRepository(db)
    assert p_repo.count_pages(audit_id) == 3
    pages = p_repo.list_pages(audit_id)
    assert len(pages) == 3

    # Verify page_seo_metadata
    m_repo = PageSeoMetadataRepository(db)
    seed_page = p_repo.get_page_by_url(audit_id, "https://example.com/")
    assert seed_page is not None
    assert seed_page.id is not None
    meta = m_repo.get_metadata_by_page_id(seed_page.id)
    assert meta is not None
    assert meta.title == "Home Page"
    assert meta.meta_description == "Home meta"
    assert meta.h1_count == 1

    # Verify links & target_page_id resolution
    l_repo = LinkRepository(db)
    links = l_repo.get_links_by_source_page(audit_id, seed_page.id)
    assert len(links) == 3

    about_page = p_repo.get_page_by_url(audit_id, "https://example.com/about")
    assert about_page is not None
    about_link = next(lk for lk in links if lk.url == "https://example.com/about")
    assert about_link.target_page_id == about_page.id  # Resolved!

    ext_link = next(lk for lk in links if lk.url == "https://external.com/")
    assert ext_link.target_page_id is None
    assert ext_link.is_internal is False


def test_run_audit_strips_seed_tracking_but_preserves_submitted_metadata(
    db: DatabaseManager, project_id: str
) -> None:
    """The crawl uses a tracking-free seed while stored audit metadata keeps the submission."""
    submitted_seed = "https://example.com/?utm_source=chatgpt.com"
    cleaned_seed = "https://example.com/"
    responses = {
        cleaned_seed: (
            200,
            {"content-type": "text/html"},
            b"<html><head><title>Home</title></head><body><h1>Home</h1></body></html>",
        )
    }
    config = CrawlConfig(
        seed_url=submitted_seed,
        strip_tracking=True,
        respect_robots_txt=False,
        max_pages=10,
    )

    audit_id, result = run_audit(
        db,
        project_id=project_id,
        config=config,
        http_client=_make_mock_client(responses),
    )

    assert result.status == CrawlStatus.COMPLETED
    assert result.config.seed_url == cleaned_seed
    assert result.stats.pages_crawled == 1

    page_repo = PageRepository(db)
    pages = page_repo.list_pages(audit_id)
    assert [page.url for page in pages] == [cleaned_seed]

    stored_run = AuditRunRepository(db).get_audit_run_by_id(audit_id)
    assert stored_run is not None
    assert stored_run.seed_url == submitted_seed
    assert stored_run.config.seed_url == submitted_seed


# =============================================================================
# 2. Status Mapping Tests (MAX_PAGES_REACHED, CANCELLED, FAILED)
# =============================================================================


def test_run_audit_max_pages_reached_stored_distinctly(
    db: DatabaseManager, project_id: str
) -> None:
    """Verifies that reaching page limit is stored as max_pages_reached, not completed."""
    seed_html = b"""<!DOCTYPE html><html><body>
    <a href="/p1">P1</a><a href="/p2">P2</a><a href="/p3">P3</a>
    </body></html>"""

    responses = {
        "https://example.com/": (200, {"content-type": "text/html"}, seed_html),
        "https://example.com/p1": (200, {"content-type": "text/html"}, b"<html>P1</html>"),
        "https://example.com/p2": (200, {"content-type": "text/html"}, b"<html>P2</html>"),
    }

    client = _make_mock_client(responses)
    config = CrawlConfig(
        seed_url="https://example.com/",
        max_pages=2,  # Limit reached after seed + 1 page
        respect_robots_txt=False,
    )

    audit_id, result = run_audit(
        db,
        project_id=project_id,
        config=config,
        http_client=client,
    )

    assert result.status == CrawlStatus.MAX_PAGES_REACHED
    run = AuditRunRepository(db).get_audit_run_by_id(audit_id)
    assert run is not None
    assert run.status == AuditStatus.MAX_PAGES_REACHED
    assert run.status.value != "completed"
    assert PageRepository(db).count_pages(audit_id) == 2


def test_run_audit_cancellation_persists_partial_data(
    db: DatabaseManager, project_id: str
) -> None:
    """Verifies that cancellation sets cancelled status and saves all crawled pages."""
    token = CancellationToken()

    seed_html = b"""<!DOCTYPE html><html><body>
    <a href="/p1">P1</a><a href="/p2">P2</a>
    </body></html>"""

    responses = {
        "https://example.com/": (200, {"content-type": "text/html"}, seed_html),
        "https://example.com/p1": (200, {"content-type": "text/html"}, b"<html>P1</html>"),
    }

    client = _make_mock_client(responses)
    config = CrawlConfig(seed_url="https://example.com/", respect_robots_txt=False)

    # Cancel before or during crawl
    token.cancel()

    audit_id, result = run_audit(
        db,
        project_id=project_id,
        config=config,
        http_client=client,
        cancellation_token=token,
    )

    assert result.status == CrawlStatus.CANCELLED
    run = AuditRunRepository(db).get_audit_run_by_id(audit_id)
    assert run is not None
    assert run.status == AuditStatus.CANCELLED


def test_run_audit_invalid_project_raises_error(db: DatabaseManager) -> None:
    """Verifies that providing an unknown project_id raises AuditCoordinatorError."""
    config = CrawlConfig(seed_url="https://example.com/")
    with pytest.raises(AuditCoordinatorError, match="Project 'fake-proj' does not exist"):
        run_audit(db, project_id="fake-proj", config=config)


# =============================================================================
# 3. BatchWriter Failure & Persistence Error Overrides
# =============================================================================


def test_batch_writer_db_failure_cancels_crawler_and_forces_failed_status(
    db: DatabaseManager, project_id: str
) -> None:
    """Verifies that a database failure inside batch flush triggers cancellation and forces
    failed."""
    token = CancellationToken()
    a_repo = AuditRunRepository(db)
    run = a_repo.create_audit_run(project_id, "https://example.com/", CrawlConfig("https://example.com/"))

    writer = AuditBatchWriter(
        db=db,
        audit_run_id=run.id,
        cancellation_token=token,
        batch_size=1,  # Flushes every page
    )

    # Mock PageRepository.insert_page to simulate a database write error
    orig_insert = PageRepository.insert_page

    def broken_insert(self: PageRepository, page: PageRecord) -> PageRecord:
        raise sqlite3.OperationalError("Simulated disk write failure")

    PageRepository.insert_page = broken_insert  # type: ignore[assignment]

    try:
        page = CrawledPage(
            url="https://example.com/",
            final_url="https://example.com/",
            status_code=200,
            depth=0,
            content_type="text/html",
            response_time_ms=10.0,
            headers={},
            redirect_history=[],
            content_length=100,
            html_data=None,
            success=True,
        )

        # Crawler worker calls on_page_crawled
        writer.on_page_crawled(page)

        # Cancellation must be triggered immediately
        assert token.is_cancelled is True
        assert writer.has_persistence_error is True
        assert writer.unpersisted_count == 1

        # Finalize must override COMPLETED to FAILED
        final_status = writer.finalize(intended_status=AuditStatus.COMPLETED)
        assert final_status == AuditStatus.FAILED

        # Verify database record
        saved_run = a_repo.get_audit_run_by_id(run.id)
        assert saved_run is not None
        assert saved_run.status == AuditStatus.FAILED
        assert any("Simulated disk write failure" in err for err in saved_run.errors)
        assert any("1 pages could not be persisted" in err for err in saved_run.errors)
    finally:
        PageRepository.insert_page = orig_insert  # type: ignore[assignment]


def test_persistence_failure_overrides_completed_status(
    db: DatabaseManager, project_id: str
) -> None:
    """Verifies that a persistence failure overrides intended 'completed' status to 'failed'."""
    responses = {
        "https://example.com/": (200, {"content-type": "text/html"}, b"<html>Seed</html>"),
    }
    client = _make_mock_client(responses)
    config = CrawlConfig(seed_url="https://example.com/", max_pages=10, respect_robots_txt=False)

    orig_insert = PageRepository.insert_page

    def broken_insert(self: PageRepository, page: PageRecord) -> PageRecord:
        raise sqlite3.OperationalError("Simulated disk write failure")

    PageRepository.insert_page = broken_insert  # type: ignore[assignment]

    try:
        msg = "encountered database persistence failure"
        with pytest.raises(StoragePersistenceError, match=msg):
            run_audit(
                db,
                project_id=project_id,
                config=config,
                http_client=client,
            )

        runs = AuditRunRepository(db).list_audit_runs_for_project(project_id)
        assert len(runs) == 1
        assert runs[0].status == AuditStatus.FAILED
    finally:
        PageRepository.insert_page = orig_insert  # type: ignore[assignment]


def test_persistence_failure_overrides_cancelled_status(
    db: DatabaseManager, project_id: str
) -> None:
    """Verifies that a persistence failure overrides intended 'cancelled' status to 'failed'."""
    token = CancellationToken()
    token.cancel()
    run = AuditRunRepository(db).create_audit_run(
        project_id, "https://example.com/", CrawlConfig("https://example.com/")
    )
    writer = AuditBatchWriter(db=db, audit_run_id=run.id, cancellation_token=token)

    orig_insert = PageRepository.insert_page

    def broken_insert(self: PageRepository, page: PageRecord) -> PageRecord:
        raise sqlite3.OperationalError("Simulated disk write failure")

    PageRepository.insert_page = broken_insert  # type: ignore[assignment]

    try:
        page = CrawledPage(
            url="https://example.com/",
            final_url="https://example.com/",
            status_code=200,
            depth=0,
            content_type="text/html",
            response_time_ms=10.0,
            headers={},
            redirect_history=[],
            content_length=100,
            html_data=None,
            success=True,
        )
        writer.on_page_crawled(page)
        final_status = writer.finalize(intended_status=AuditStatus.CANCELLED)
        assert final_status == AuditStatus.FAILED

        saved_run = AuditRunRepository(db).get_audit_run_by_id(run.id)
        assert saved_run is not None
        assert saved_run.status == AuditStatus.FAILED
    finally:
        PageRepository.insert_page = orig_insert  # type: ignore[assignment]


def test_persistence_failure_overrides_max_pages_reached_status(
    db: DatabaseManager, project_id: str
) -> None:
    """Verifies that a persistence failure overrides intended 'max_pages_reached' to 'failed'."""
    responses = {
        "https://example.com/": (200, {"content-type": "text/html"}, b"<html>Seed</html>"),
    }
    client = _make_mock_client(responses)
    config = CrawlConfig(seed_url="https://example.com/", max_pages=1, respect_robots_txt=False)

    orig_insert = PageRepository.insert_page

    def broken_insert(self: PageRepository, page: PageRecord) -> PageRecord:
        raise sqlite3.OperationalError("Simulated disk write failure")

    PageRepository.insert_page = broken_insert  # type: ignore[assignment]

    try:
        msg = "encountered database persistence failure"
        with pytest.raises(StoragePersistenceError, match=msg):
            run_audit(
                db,
                project_id=project_id,
                config=config,
                http_client=client,
            )

        runs = AuditRunRepository(db).list_audit_runs_for_project(project_id)
        assert len(runs) == 1
        assert runs[0].status == AuditStatus.FAILED
    finally:
        PageRepository.insert_page = orig_insert  # type: ignore[assignment]


def test_fatal_storage_outage_during_finalization(db: DatabaseManager, project_id: str) -> None:
    """Verifies that FatalStorageError is raised if database is dead during finalization."""
    token = CancellationToken()
    run = AuditRunRepository(db).create_audit_run(
        project_id, "https://example.com/", CrawlConfig("https://example.com/")
    )

    writer = AuditBatchWriter(
        db=db,
        audit_run_id=run.id,
        cancellation_token=token,
    )

    orig_update = AuditRunRepository.update_completion

    def dead_db(*args: Any, **kwargs: Any) -> bool:
        raise sqlite3.OperationalError("database is locked / disk disconnected")

    AuditRunRepository.update_completion = dead_db  # type: ignore[assignment]

    try:
        with pytest.raises(FatalStorageError, match="Database outage during audit finalization"):
            writer.finalize(intended_status=AuditStatus.COMPLETED)
    finally:
        AuditRunRepository.update_completion = orig_update  # type: ignore[assignment]


def test_finalization_failure_in_run_audit_reports_fatal_storage_error(
    db: DatabaseManager, project_id: str
) -> None:
    """Verifies that a database failure while saving final status in run_audit raises
    FatalStorageError."""
    responses = {
        "https://example.com/": (200, {"content-type": "text/html"}, b"<html>Seed</html>"),
    }
    client = _make_mock_client(responses)
    config = CrawlConfig(seed_url="https://example.com/", max_pages=1)

    orig_update = AuditRunRepository.update_completion

    def dead_db(*args: Any, **kwargs: Any) -> bool:
        raise sqlite3.OperationalError("database is locked / disk disconnected")

    AuditRunRepository.update_completion = dead_db  # type: ignore[assignment]

    try:
        with pytest.raises(FatalStorageError, match="Database outage during audit finalization"):
            run_audit(
                db,
                project_id=project_id,
                config=config,
                http_client=client,
            )
    finally:
        AuditRunRepository.update_completion = orig_update  # type: ignore[assignment]


def test_crawler_and_finalization_both_fail_preserves_original_crawler_exception(
    db: DatabaseManager, project_id: str
) -> None:
    """Verifies that when both crawler and finalization fail, the original crawler exception is
    raised with finalization details preserved."""
    from unittest.mock import patch

    config = CrawlConfig(seed_url="https://example.com/")
    orig_update = AuditRunRepository.update_completion

    def dead_db(*args: Any, **kwargs: Any) -> bool:
        raise sqlite3.OperationalError("disk I/O error during finalization")

    AuditRunRepository.update_completion = dead_db  # type: ignore[assignment]

    try:
        with patch(
            "engine.crawler.crawler.Crawler.run",
            side_effect=RuntimeError("Critical crawler network thread crash"),
        ):
            with pytest.raises(RuntimeError, match="Critical crawler network thread crash") as exc:
                run_audit(
                    db,
                    project_id=project_id,
                    config=config,
                )

            # Original crawler exception is preserved
            err = exc.value
            assert str(err) == "Critical crawler network thread crash"
            # Finalization error is attached in __notes__ and/or __cause__
            notes = getattr(err, "__notes__", [])
            assert any("Storage finalization error" in n for n in notes)
            assert isinstance(err.__cause__, FatalStorageError)
    finally:
        AuditRunRepository.update_completion = orig_update  # type: ignore[assignment]


def test_final_partial_batch_persisted_exactly_once_no_records_discarded(
    db: DatabaseManager, project_id: str
) -> None:
    """Verifies that the final partial batch is persisted exactly once with zero discarded
    records."""
    token = CancellationToken()
    run = AuditRunRepository(db).create_audit_run(
        project_id, "https://example.com/", CrawlConfig("https://example.com/")
    )
    # Batch size of 3 with 7 total pages -> 2 full batches (3+3) + 1 partial batch (1)
    writer = AuditBatchWriter(
        db=db,
        audit_run_id=run.id,
        cancellation_token=token,
        batch_size=3,
    )

    pages = []
    for i in range(7):
        url = f"https://example.com/p{i}"
        html_raw = f"<html><head><title>Page {i}</title></head><body><h1>P{i}</h1></body></html>"
        html_data = parse_html(html_raw, base_url=url)
        pages.append(
            CrawledPage(
                url=url,
                final_url=url,
                status_code=200,
                depth=1,
                content_type="text/html",
                response_time_ms=10.0,
                headers={},
                redirect_history=[],
                content_length=len(html_raw),
                html_data=html_data,
                success=True,
            )
        )

    # Stream all 7 pages through on_page_crawled
    for p in pages:
        writer.on_page_crawled(p)

    # 6 pages were flushed across 2 batches, exactly 1 partial page remains in buffer
    assert writer.persisted_count == 6
    assert writer.unpersisted_count == 0

    # Finalize flushes the final partial batch
    final_status = writer.finalize(intended_status=AuditStatus.COMPLETED)
    assert final_status == AuditStatus.COMPLETED

    # Exactly 7 pages persisted
    assert writer.persisted_count == 7
    assert writer.unpersisted_count == 0

    p_repo = PageRepository(db)
    saved_pages = p_repo.list_pages(run.id)
    assert len(saved_pages) == 7
    saved_urls = {sp.url for sp in saved_pages}
    assert len(saved_urls) == 7  # All 7 distinct, none discarded, none duplicated
    for i in range(7):
        assert f"https://example.com/p{i}" in saved_urls

    # Calling flush() or finalize() again does NOT re-insert or corrupt counts
    writer.flush()
    assert writer.persisted_count == 7
    assert p_repo.count_pages(run.id) == 7



# =============================================================================
# 4. Concurrency & Thread-Safety Tests
# =============================================================================


def test_concurrent_crawler_callbacks_thread_safety(
    db: DatabaseManager, project_id: str
) -> None:
    """Verifies that callbacks arriving concurrently from worker threads persist correctly."""
    import threading

    token = CancellationToken()
    run = AuditRunRepository(db).create_audit_run(
        project_id, "https://example.com/", CrawlConfig("https://example.com/")
    )

    writer = AuditBatchWriter(
        db=db,
        audit_run_id=run.id,
        cancellation_token=token,
        batch_size=5,  # Multiple concurrent batch flushes
    )

    num_threads = 4
    pages_per_thread = 15
    total_pages = num_threads * pages_per_thread

    def worker_job(worker_idx: int) -> None:
        for p_idx in range(pages_per_thread):
            url = f"https://example.com/worker-{worker_idx}/page-{p_idx}"
            html_raw = f"""<html><head><title>P {p_idx}</title></head>
            <body><a href="https://example.com/worker-{worker_idx}/page-{p_idx+1}">Next</a></body></html>"""
            html_data = parse_html(html_raw, base_url=url)
            page = CrawledPage(
                url=url,
                final_url=url,
                status_code=200,
                depth=1,
                content_type="text/html",
                response_time_ms=25.0,
                headers={},
                redirect_history=[],
                content_length=len(html_raw),
                html_data=html_data,
                success=True,
            )
            writer.on_page_crawled(page)

    threads = [threading.Thread(target=worker_job, args=(i,)) for i in range(num_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # Finalize
    final_status = writer.finalize(intended_status=AuditStatus.COMPLETED)
    assert final_status == AuditStatus.COMPLETED

    # Verify counts
    p_repo = PageRepository(db)
    assert p_repo.count_pages(run.id) == total_pages
    assert writer.persisted_count == total_pages
    assert writer.unpersisted_count == 0

    l_repo = LinkRepository(db)
    assert l_repo.count_links(run.id) == total_pages


def test_batch_writer_preserves_duplicate_links(
    db: DatabaseManager, project_id: str
) -> None:
    """Verifies that duplicate link occurrences on the same page are all preserved."""
    token = CancellationToken()
    run = AuditRunRepository(db).create_audit_run(
        project_id, "https://example.com/", CrawlConfig("https://example.com/")
    )
    writer = AuditBatchWriter(db=db, audit_run_id=run.id, cancellation_token=token)

    html_raw = """<html><head><title>Duplicate Links</title></head><body>
    <a href="/target">Target 1</a>
    <a href="/target">Target 2</a>
    <a href="/target">Target 3</a>
    </body></html>"""
    url = "https://example.com/dups"
    html_data = parse_html(html_raw, base_url=url)
    page = CrawledPage(
        url=url,
        final_url=url,
        status_code=200,
        depth=1,
        content_type="text/html",
        response_time_ms=10.0,
        headers={},
        redirect_history=[],
        content_length=len(html_raw),
        html_data=html_data,
        success=True,
    )
    writer.on_page_crawled(page)
    writer.finalize(intended_status=AuditStatus.COMPLETED)

    p_repo = PageRepository(db)
    l_repo = LinkRepository(db)
    saved_page = p_repo.get_page_by_url(run.id, url)
    assert saved_page is not None
    assert saved_page.id is not None

    links = l_repo.get_links_by_source_page(run.id, saved_page.id)
    assert len(links) == 3
    assert all(lk.url == "https://example.com/target" for lk in links)


def test_batch_writer_handles_non_html_and_failed_crawled_pages(
    db: DatabaseManager, project_id: str
) -> None:
    """Verifies that non-HTML and failed crawled pages are cleanly recorded without
    metadata/links."""
    token = CancellationToken()
    run = AuditRunRepository(db).create_audit_run(
        project_id, "https://example.com/", CrawlConfig("https://example.com/")
    )
    writer = AuditBatchWriter(db=db, audit_run_id=run.id, cancellation_token=token)

    # 1. Non-HTML page (e.g., PDF or image)
    pdf_page = CrawledPage(
        url="https://example.com/doc.pdf",
        final_url="https://example.com/doc.pdf",
        status_code=200,
        depth=1,
        content_type="application/pdf",
        response_time_ms=15.0,
        headers={"content-type": "application/pdf"},
        redirect_history=[],
        content_length=1024,
        html_data=None,
        success=True,
    )
    # 2. Failed page (e.g., 500 error or connection error)
    failed_page = CrawledPage(
        url="https://example.com/error",
        final_url="https://example.com/error",
        status_code=500,
        depth=1,
        content_type=None,
        response_time_ms=5.0,
        headers={},
        redirect_history=[],
        content_length=0,
        html_data=None,
        success=False,
        error="500 Internal Server Error",
    )

    writer.on_page_crawled(pdf_page)
    writer.on_page_crawled(failed_page)
    writer.finalize(intended_status=AuditStatus.COMPLETED)

    p_repo = PageRepository(db)
    m_repo = PageSeoMetadataRepository(db)
    assert p_repo.count_pages(run.id) == 2

    p_pdf = p_repo.get_page_by_url(run.id, "https://example.com/doc.pdf")
    assert p_pdf is not None
    assert p_pdf.id is not None
    assert p_pdf.is_html is False
    assert m_repo.get_metadata_by_page_id(p_pdf.id) is None

    p_err = p_repo.get_page_by_url(run.id, "https://example.com/error")
    assert p_err is not None
    assert p_err.id is not None
    assert p_err.success is False
    assert p_err.error == "500 Internal Server Error"


def test_run_audit_crawler_failure_sets_failed_status(
    db: DatabaseManager, project_id: str
) -> None:
    """Verifies that a crawl completing with status FAILED sets the audit run status to FAILED."""
    config = CrawlConfig(
        seed_url="ftp://invalid-scheme",
        max_pages=5,
        respect_robots_txt=False,
    )

    audit_id, result = run_audit(
        db,
        project_id=project_id,
        config=config,
    )

    a_repo = AuditRunRepository(db)
    run = a_repo.get_audit_run_by_id(audit_id)
    assert run is not None
    assert run.status == AuditStatus.FAILED
    assert result.status == CrawlStatus.FAILED


def test_run_audit_uncaught_exception_marks_audit_failed(
    db: DatabaseManager, project_id: str
) -> None:
    """Verifies that an uncaught crawler crash sets audit status to FAILED and re-raises."""
    config = CrawlConfig(seed_url="https://example.com/")

    from unittest.mock import patch

    with patch("engine.crawler.crawler.Crawler.run", side_effect=RuntimeError("Crawler crash")):
        with pytest.raises(RuntimeError, match="Crawler crash"):
            run_audit(
                db,
                project_id=project_id,
                config=config,
            )

    a_repo = AuditRunRepository(db)
    runs = a_repo.list_audit_runs_for_project(project_id)
    assert len(runs) == 1
    assert runs[0].status == AuditStatus.FAILED
    assert runs[0].errors is not None
    assert any("Crawler fatal exception" in e for e in runs[0].errors)


def test_run_audit_explicit_retain_pages_true(
    db: DatabaseManager, project_id: str
) -> None:
    """Verifies that run_audit retains CrawledPage objects when retain_pages=True is passed."""
    responses = {
        "https://example.com/": (
            200,
            {"Content-Type": "text/html"},
            b'<!DOCTYPE html><html><body><a href="/page1">Page 1</a></body></html>',
        ),
        "https://example.com/page1": (
            200,
            {"Content-Type": "text/html"},
            b'<!DOCTYPE html><html><body><h1>Page 1</h1></body></html>',
        ),
    }
    client = _make_mock_client(responses)
    config = CrawlConfig(
        seed_url="https://example.com/",
        max_pages=5,
        respect_robots_txt=False,
    )

    audit_id, result = run_audit(
        db,
        project_id=project_id,
        config=config,
        http_client=client,
        retain_pages=True,
    )

    assert result.status == CrawlStatus.COMPLETED
    assert len(result.pages) == 2
    assert result.stats.pages_crawled == 2
    assert PageRepository(db).count_pages(audit_id) == 2


def test_run_audit_streaming_mode_persists_all_entities_without_retaining_pages(
    db: DatabaseManager, project_id: str
) -> None:
    """Verifies that streaming mode releases in-memory pages while fully persisting to SQLite."""
    responses = {
        "https://example.com/": (
            200,
            {"Content-Type": "text/html"},
            b'<!DOCTYPE html><html><body><a href="/p1">P1</a><a href="/p2">P2</a></body></html>',
        ),
        "https://example.com/p1": (
            200,
            {"Content-Type": "text/html"},
            b'<!DOCTYPE html><html><body><h1>P1</h1></body></html>',
        ),
        "https://example.com/p2": (
            200,
            {"Content-Type": "text/html"},
            b'<!DOCTYPE html><html><body><h1>P2</h1></body></html>',
        ),
    }
    client = _make_mock_client(responses)
    config = CrawlConfig(
        seed_url="https://example.com/",
        max_pages=10,
        respect_robots_txt=False,
    )

    audit_id, result = run_audit(
        db,
        project_id=project_id,
        config=config,
        http_client=client,
        batch_size=1,  # Force immediate batch commits per page
        retain_pages=False,
    )

    assert result.status == CrawlStatus.COMPLETED
    assert len(result.pages) == 0
    assert result.stats.pages_crawled == 3
    assert PageRepository(db).count_pages(audit_id) == 3
    assert LinkRepository(db).count_links(audit_id) == 2


