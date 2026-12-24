"""Audit Coordinator orchestrating live crawl execution and streaming SQLite persistence.

Integrates Crawler, CancellationToken, and AuditBatchWriter into an atomic,
resilient execution pipeline that guarantees data persistence before finalization.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING, Any, Callable

from engine.crawler.crawler import (
    CancellationToken,
    CrawlConfig,
    CrawledPage,
    Crawler,
    CrawlResult,
    CrawlStatus,
)
from engine.storage.batch_writer import AuditBatchWriter, StoragePersistenceError
from engine.storage.database import DatabaseManager
from engine.storage.models import AuditStatus, SiteArtifactRecord
from engine.storage.repositories import (
    AuditRunRepository,
    CrawlQueueRepository,
    ProjectRepository,
    SiteArtifactRepository,
)

if TYPE_CHECKING:
    from engine.crawler.http_client import HttpClient

logger = logging.getLogger(__name__)


class AuditCoordinatorError(RuntimeError):
    """Raised when an audit cannot be started due to invalid inputs or configuration."""


def run_audit(
    db: DatabaseManager,
    project_id: str,
    config: CrawlConfig,
    *,
    http_client: HttpClient | None = None,
    cancellation_token: CancellationToken | None = None,
    batch_size: int = 50,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    retain_pages: bool = False,
) -> tuple[str, CrawlResult]:
    """Execute a complete audit run with real-time streaming batch persistence.

    Lifecycle:
    1. Validates the requested project and crawl configuration.
    2. Records the audit run in 'pending' status.
    3. Initializes a shared CancellationToken.
    4. Initializes the AuditBatchWriter using that token.
    5. Transitions the audit run status to 'running'.
    6. Executes the Crawler with the shared token and writer callback.
    7. Captures crawl result or fatal crawler exception.
    8. Maps crawler outcome to appropriate audit status (completed, max_pages_reached,
       cancelled, or failed).
    9. Finalizes writer persistence, resolving internal link targets and updating
       final statistics, error logs, and discovered URLs.
    10. Enforces that persistence failures override intended status to 'failed'.

    Returns:
        tuple[str, CrawlResult]: The generated audit_run_id and the final CrawlResult.

    Raises:
        AuditCoordinatorError: If project_id does not exist or configuration is invalid.
        StoragePersistenceError: If crawled data could not be persisted to the database.
        Exception: If the crawler raised an unhandled fatal error.
    """
    # 1. Validate project existence
    project_repo = ProjectRepository(db)
    project = project_repo.get_project_by_id(project_id)
    if project is None:
        raise AuditCoordinatorError(f"Project '{project_id}' does not exist.")

    # 2. Record initial pending audit run
    audit_repo = AuditRunRepository(db)
    audit_run = audit_repo.create_audit_run(
        project_id=project_id,
        seed_url=config.seed_url,
        config=config,
    )
    audit_run_id = audit_run.id

    # 3. Create or reuse shared CancellationToken
    token = cancellation_token if cancellation_token is not None else CancellationToken()

    # 4. Instantiate batch writer with shared cancellation token
    writer = AuditBatchWriter(
        db=db,
        audit_run_id=audit_run_id,
        cancellation_token=token,
        batch_size=batch_size,
    )

    # 5. Transition audit run to 'running'
    audit_repo.update_status(audit_run_id, AuditStatus.RUNNING)

    # 6. Instantiate crawler with shared token, writer callback, and optional progress
    crawled_count = 0
    progress_lock = threading.Lock()
    crawl_start_time = time.time()

    def _page_crawled_callback(page: CrawledPage) -> None:
        writer.on_page_crawled(page)
        if on_progress is not None:
            nonlocal crawled_count
            with progress_lock:
                crawled_count += 1
                current_count = crawled_count
            try:
                now = time.time()
                elapsed = max(0.1, now - crawl_start_time)
                speed = round(current_count / elapsed, 2)
                disc_count = getattr(writer, "discovered_urls_count", 0) or current_count
                remaining = max(0, disc_count - current_count)
                eta = round(remaining / speed, 1) if speed > 0 and remaining > 0 else 0.0

                on_progress({
                    "audit_run_id": audit_run_id,
                    "crawled_count": current_count,
                    "url": page.url,
                    "final_url": page.final_url,
                    "status_code": page.status_code,
                    "depth": page.depth,
                    "content_type": page.content_type,
                    "response_time_ms": page.response_time_ms,
                    "success": page.success,
                    "error": page.error,
                    "queue_size": remaining,
                    "crawl_speed": speed,
                    "eta_seconds": eta,
                })
            except Exception as cb_err:
                logger.warning("on_progress callback raised exception: %s", cb_err)

    crawler = Crawler(
        config=config,
        http_client=http_client,
        cancellation_token=token,
        on_page_crawled=(
            _page_crawled_callback if on_progress is not None else writer.on_page_crawled
        ),
        retain_pages=retain_pages,
        queue_repo=CrawlQueueRepository(db),
        audit_run_id=audit_run_id,
    )

    # 7. Execute crawl run
    crawl_result: CrawlResult | None = None
    crawler_exc: Exception | None = None

    try:
        crawl_result = crawler.run()
    except Exception as exc:
        crawler_exc = exc
        logger.error("Crawler threw fatal exception during audit %s: %s", audit_run_id, exc)

    # 8. Map crawler outcomes to intended audit status
    if crawler_exc is not None:
        intended_status = AuditStatus.FAILED
        errors = [f"Crawler fatal exception: {crawler_exc}"]
        stats = None
        discovered_urls = None
    elif crawl_result is not None:
        if token.is_cancelled or crawl_result.status == CrawlStatus.CANCELLED:
            intended_status = AuditStatus.CANCELLED
        elif crawl_result.status == CrawlStatus.MAX_PAGES_REACHED:
            intended_status = AuditStatus.MAX_PAGES_REACHED
        elif crawl_result.status == CrawlStatus.COMPLETED:
            intended_status = AuditStatus.COMPLETED
        else:
            intended_status = AuditStatus.FAILED
        errors = crawl_result.errors
        stats = crawl_result.stats
        discovered_urls = crawl_result.discovered_urls
    else:
        intended_status = AuditStatus.FAILED
        errors = ["Crawl terminated with unknown state"]
        stats = None
        discovered_urls = None

    # 9. Finalize writer persistence
    finalize_exc: Exception | None = None
    final_status: AuditStatus | None = None

    try:
        final_status = writer.finalize(
            intended_status=intended_status,
            stats=stats,
            errors=errors,
            discovered_urls=discovered_urls,
        )
    except Exception as f_exc:
        finalize_exc = f_exc
        logger.error("Finalization failed for audit %s: %s", audit_run_id, f_exc)

    # 10. Prioritize error reporting without hiding crawler exception
    if crawler_exc is not None:
        if finalize_exc is not None:
            # Annotate crawler exception with finalization context
            if hasattr(crawler_exc, "add_note"):
                crawler_exc.add_note(f"Storage finalization error: {finalize_exc}")
            if crawler_exc.__cause__ is None:
                crawler_exc.__cause__ = finalize_exc
        raise crawler_exc

    if finalize_exc is not None:
        raise finalize_exc

    if writer.has_persistence_error:
        raise StoragePersistenceError(
            f"Audit '{audit_run_id}' encountered database persistence failure: "
            f"{writer.persistence_error}"
        )

    if final_status == AuditStatus.FAILED and intended_status != AuditStatus.FAILED:
        raise StoragePersistenceError(
            f"Audit '{audit_run_id}' was forced to FAILED due to incomplete storage persistence: "
            f"{writer.unpersisted_count} records were dropped."
        )

    assert crawl_result is not None
    # Persist any collected site-level artifacts (robots.txt, llms.txt, sitemaps, rendering_info)
    if getattr(crawl_result, "site_artifacts", None):
        artifact_repo = SiteArtifactRepository(db)
        for art in crawl_result.site_artifacts:
            try:
                artifact_repo.upsert_artifact(
                    SiteArtifactRecord(
                        audit_run_id=audit_run_id,
                        artifact_type=str(art.get("artifact_type", "")),
                        url=str(art.get("url", "")),
                        status_code=art.get("status_code"),
                        content_type=str(art.get("content_type", "")),
                        content=str(art.get("content", "")),
                        parsed=dict(art.get("parsed") or {}),
                    )
                )
            except Exception as art_err:
                logger.warning("Failed to persist site artifact %s: %s", art.get("url"), art_err)
    return audit_run_id, crawl_result
