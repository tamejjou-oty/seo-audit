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
    CrawlQueueRecord,
    CrawlQueueStatus,
    IssueRecord,
    LinkRecord,
    PageRecord,
    PageSeoMetadata,
    Project,
    SiteArtifactRecord,
    SubresourceRecord,
    is_eligible_subresource_url,
)
from engine.storage.repositories import (
    AuditRunRepository,
    CrawlQueueRepository,
    IssueRepository,
    LinkRepository,
    PageRepository,
    PageSeoMetadataRepository,
    ProjectRepository,
    SiteArtifactRepository,
    SubresourceRepository,
)
from engine.storage.schema_v1 import ALL_MIGRATIONS, MIGRATION_V1
from engine.storage.schema_v2 import MIGRATION_V2
from engine.storage.schema_v3 import MIGRATION_V3
from engine.storage.schema_v4 import MIGRATION_V4

__all__ = [
    "ALL_MIGRATIONS",
    "DEFAULT_BUSY_TIMEOUT_MS",
    "AuditBatchWriter",
    "AuditRun",
    "AuditRunRepository",
    "AuditStatus",
    "CrawlQueueRecord",
    "CrawlQueueRepository",
    "CrawlQueueStatus",
    "DatabaseManager",
    "FatalStorageError",
    "IssueRecord",
    "IssueRepository",
    "LinkRecord",
    "LinkRepository",
    "MIGRATION_V1",
    "MIGRATION_V2",
    "MIGRATION_V3",
    "MIGRATION_V4",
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
    "SiteArtifactRecord",
    "SiteArtifactRepository",
    "StoragePersistenceError",
    "SubresourceRecord",
    "SubresourceRepository",
    "classify_database_path",
    "compute_migration_checksum",
    "is_eligible_subresource_url",
]
