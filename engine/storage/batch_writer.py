"""Thread-safe batch persistence writer for live crawler audits.

Buffers CrawledPage objects emitted by crawler workers, transforms them into
PageRecord, PageSeoMetadata, and LinkRecord models, and flushes them atomically
to SQLite using bounded memory and fail-safe error escalation.
"""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING, Any, Sequence

from engine.crawler.crawler import CancellationToken, CrawledPage, CrawlStats
from engine.storage.database import DatabaseManager
from engine.storage.models import (
    AuditStatus,
    LinkRecord,
    PageRecord,
    PageSeoMetadata,
    SubresourceRecord,
    is_eligible_subresource_url,
)
from engine.storage.repositories import (
    AuditRunRepository,
    LinkRepository,
    PageRepository,
    PageSeoMetadataRepository,
    SubresourceRepository,
)

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


class StoragePersistenceError(RuntimeError):
    """Raised when an audit cannot be completed due to database persistence failure."""


class FatalStorageError(RuntimeError):
    """Raised when database is completely unreachable during audit finalization."""


class AuditBatchWriter:
    """Thread-safe, bounded batch persister for crawler execution sessions."""

    def __init__(
        self,
        db: DatabaseManager,
        audit_run_id: str,
        cancellation_token: CancellationToken,
        *,
        batch_size: int = 50,
    ) -> None:
        self.db = db
        self.audit_run_id = audit_run_id
        self.cancellation_token = cancellation_token
        self.batch_size = max(1, batch_size)

        self._lock = threading.Lock()
        self._buffer: list[CrawledPage] = []
        self._unpersisted_records: list[CrawledPage] = []
        self._persisted_count: int = 0
        self._persistence_error: Exception | None = None
        self._is_finalized: bool = False

    @property
    def has_persistence_error(self) -> bool:
        """True if an unrecovered database persistence error occurred."""
        with self._lock:
            return self._persistence_error is not None

    @property
    def persistence_error(self) -> Exception | None:
        """The underlying database exception that caused persistence to fail."""
        with self._lock:
            return self._persistence_error

    @property
    def unpersisted_count(self) -> int:
        """Count of pages that were crawled but failed to persist."""
        with self._lock:
            return len(self._unpersisted_records)

    @property
    def persisted_count(self) -> int:
        """Count of pages successfully persisted to SQLite."""
        with self._lock:
            return self._persisted_count

    def on_page_crawled(self, page: CrawledPage) -> None:
        """Thread-safe callback invoked by crawler worker threads upon page completion."""
        with self._lock:
            if self._persistence_error is not None:
                self._unpersisted_records.append(page)
                return

            self._buffer.append(page)
            if len(self._buffer) >= self.batch_size:
                self._flush_locked()

    def flush(self) -> None:
        """Explicitly flush all currently buffered records to SQLite."""
        with self._lock:
            self._flush_locked()

    def _flush_locked(self) -> None:
        """Internal flush implementation; MUST be called while holding self._lock."""
        if not self._buffer:
            return

        if self._persistence_error is not None:
            self._unpersisted_records.extend(self._buffer)
            self._buffer.clear()
            return

        batch = list(self._buffer)
        self._buffer.clear()

        try:
            with self.db.transaction() as conn:
                page_repo = PageRepository(conn)
                meta_repo = PageSeoMetadataRepository(conn)
                link_repo = LinkRepository(conn)
                subresource_repo = SubresourceRepository(conn)

                meta_records: list[PageSeoMetadata] = []
                link_records: list[LinkRecord] = []
                subresource_records: list[SubresourceRecord] = []

                for crawled_page in batch:
                    # 1. Insert page to obtain auto-generated ID
                    p_rec = PageRecord.from_crawled_page(self.audit_run_id, crawled_page)
                    p_rec = page_repo.insert_page(p_rec)
                    assert p_rec.id is not None

                    # 2. Extract and stage SEO metadata
                    if crawled_page.html_data is not None:
                        m_rec = PageSeoMetadata.from_parsed_html(
                            page_id=p_rec.id,
                            audit_run_id=self.audit_run_id,
                            html_data=crawled_page.html_data,
                        )
                        meta_records.append(m_rec)

                        # 3. Extract and stage outgoing hyperlinks
                        for lk_info in crawled_page.html_data.links:
                            l_rec = LinkRecord.from_link_info(
                                audit_run_id=self.audit_run_id,
                                source_page_id=p_rec.id,
                                link=lk_info,
                            )
                            link_records.append(l_rec)

                        # 4. Extract and stage eligible embedded subresources
                        for sub_info in crawled_page.html_data.subresources:
                            if is_eligible_subresource_url(sub_info.url):
                                s_rec = SubresourceRecord.from_subresource_info(
                                    audit_run_id=self.audit_run_id,
                                    page_id=p_rec.id,
                                    subresource=sub_info,
                                )
                                subresource_records.append(s_rec)

                # 5. Bulk insert metadata records
                if meta_records:
                    meta_repo.insert_metadata_bulk(meta_records)

                # 6. Bulk insert links (duplicates preserved)
                if link_records:
                    link_repo.insert_links_bulk(link_records)

                # 7. Bulk insert subresources (duplicates handled deterministically)
                if subresource_records:
                    subresource_repo.insert_subresources_bulk(subresource_records)

            self._persisted_count += len(batch)
        except Exception as exc:
            self._persistence_error = exc
            self._unpersisted_records.extend(batch)
            logger.error(
                "AuditBatchWriter failed to persist batch for audit %s: %s",
                self.audit_run_id,
                exc,
                exc_info=True,
            )
            # Signal cancellation to crawler workers immediately
            self.cancellation_token.cancel()

    def finalize(
        self,
        intended_status: AuditStatus | str,
        *,
        completed_at: str | None = None,
        stats: CrawlStats | dict[str, Any] | None = None,
        errors: Sequence[str] | None = None,
        discovered_urls: Sequence[str] | set[str] | None = None,
    ) -> AuditStatus:
        """Finalize storage session: flushes buffer, links internal targets, updates status.

        Persistence errors or unpersisted records FORCIBLY override the intended status
        to 'failed' and append diagnostic logs.

        Raises:
            FatalStorageError: If SQLite is completely unreachable to save final status.
        """
        with self._lock:
            self._flush_locked()
            has_error = self._persistence_error is not None
            unpersisted = len(self._unpersisted_records)
            persistence_err = self._persistence_error

        final_errors = list(errors or [])

        # If any database persistence failure occurred, force status to FAILED
        if has_error or unpersisted > 0:
            final_status = AuditStatus.FAILED
            if persistence_err is not None:
                final_errors.append(f"Storage persistence error: {persistence_err}")
            if unpersisted > 0:
                final_errors.append(
                    f"Storage persistence incomplete: {unpersisted} pages could not be persisted"
                )
        else:
            final_status = (
                intended_status
                if isinstance(intended_status, AuditStatus)
                else AuditStatus.from_str(intended_status)
            )

        # Resolve internal link targets only if page writes succeeded
        if final_status != AuditStatus.FAILED:
            try:
                with self.db.transaction() as conn:
                    LinkRepository(conn).link_internal_targets(self.audit_run_id)
            except Exception as link_exc:
                logger.error(
                    "Failed to resolve internal link targets for audit %s: %s",
                    self.audit_run_id,
                    link_exc,
                )
                final_status = AuditStatus.FAILED
                final_errors.append(f"Internal link resolution error: {link_exc}")

        # Update final status, statistics, and error log in audit_runs
        try:
            with self.db.transaction() as conn:
                AuditRunRepository(conn).update_completion(
                    audit_run_id=self.audit_run_id,
                    status=final_status,
                    completed_at=completed_at,
                    stats=stats,
                    errors=final_errors,
                    discovered_urls=discovered_urls,
                )
        except Exception as db_exc:
            logger.critical(
                "Fatal storage outage: unable to update final status for audit %s: %s",
                self.audit_run_id,
                db_exc,
                exc_info=True,
            )
            raise FatalStorageError(
                f"Database outage during audit finalization for {self.audit_run_id}: {db_exc}"
            ) from db_exc

        with self._lock:
            self._is_finalized = True

        return final_status
