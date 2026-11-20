"""SEO TOP AUDIT SQLite Storage Foundation and Repositories."""

from __future__ import annotations

from engine.storage.batch_writer import (
    AuditBatchWriter,
    FatalStorageError,
    StoragePersistenceError,
)
from engine.storage.database import (
    DEFAULT_BUSY_TIMEOUT_MS,
    DatabaseManager,
    PathClassification,
    SQLiteFeatureError,
    classify_database_path,
)
from engine.storage.migrations import (
    Migration,
    MigrationError,
    MigrationIntegrityError,
    MigrationRunner,
    compute_migration_checksum,
)
from engine.storage.models import (
    AuditRun,
    AuditStatus,
    IssueRecord,
    LinkRecord,
    PageRecord,
    PageSeoMetadata,
    Project,
)
from engine.storage.repositories import (
    AuditRunRepository,
    IssueRepository,
    LinkRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
)
from engine.storage.schema_v1 import ALL_MIGRATIONS, MIGRATION_V1

__all__ = [
    "ALL_MIGRATIONS",
    "DEFAULT_BUSY_TIMEOUT_MS",
    "AuditBatchWriter",
    "AuditRun",
    "AuditRunRepository",
    "AuditStatus",
    "DatabaseManager",
    "FatalStorageError",
    "IssueRecord",
    "IssueRepository",
    "LinkRecord",
    "LinkRepository",
    "MIGRATION_V1",
    "Migration",
    "MigrationError",
    "MigrationIntegrityError",
    "MigrationRunner",
    "PageRecord",
    "PageRepository",
    "PageSeoMetadata",
    "PageSeoMetadataRepository",
    "PathClassification",
    "Project",
    "ProjectRepository",
    "SQLiteFeatureError",
    "StoragePersistenceError",
    "classify_database_path",
    "compute_migration_checksum",
]
