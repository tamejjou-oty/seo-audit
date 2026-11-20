"""Schema migration framework for SEO TOP AUDIT.

Executes ordered sequences of atomic SQL statements inside explicit transactions,
enforces SHA-256 integrity verification of applied migrations, and prevents
uncontrolled partial migration states without custom SQL tokenizers.
"""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Final, Sequence

if TYPE_CHECKING:
    from engine.storage.database import DatabaseManager


class MigrationError(RuntimeError):
    """Base exception for database schema migration errors."""


class MigrationIntegrityError(MigrationError):
    """Raised when an applied migration has been altered or checksum verification fails."""


def compute_migration_checksum(
    version: int,
    name: str,
    statements: tuple[str, ...],
) -> str:
    """Compute a deterministic SHA-256 hash preserving exact SQL statement contents.

    Uses length-prefixed framing of exact statement bytes to prevent boundary ambiguities
    or unintended alteration of whitespace inside string literals.
    """
    hasher = hashlib.sha256()
    header = f"VERSION:{version}|NAME:{name}|COUNT:{len(statements)}\n"
    hasher.update(header.encode("utf-8"))

    for idx, stmt in enumerate(statements):
        stmt_bytes = stmt.encode("utf-8")
        prefix = f"STMT:{idx}:BYTES:{len(stmt_bytes)}\n"
        hasher.update(prefix.encode("utf-8"))
        hasher.update(stmt_bytes)
        hasher.update(b"\n")

    return hasher.hexdigest()


@dataclass(frozen=True, slots=True)
class Migration:
    """Represents a discrete, ordered database schema revision."""

    version: int
    name: str
    statements: tuple[str, ...]
    checksum: str

    @classmethod
    def create(cls, version: int, name: str, statements: tuple[str, ...]) -> Migration:
        """Construct a migration with its deterministically calculated checksum."""
        checksum = compute_migration_checksum(version, name, statements)
        return cls(
            version=version,
            name=name,
            statements=statements,
            checksum=checksum,
        )


MIGRATIONS_TABLE_DDL: Final[str] = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL,
    checksum TEXT NOT NULL
);
"""


class MigrationRunner:
    """Applies schema migrations inside controlled transactions and enforces integrity."""

    def __init__(
        self,
        db: DatabaseManager,
        migrations: Sequence[Migration] | None = None,
    ) -> None:
        self.db = db
        if migrations is None:
            from engine.storage.schema_v1 import ALL_MIGRATIONS

            self.migrations = tuple(sorted(ALL_MIGRATIONS, key=lambda m: m.version))
        else:
            self.migrations = tuple(sorted(migrations, key=lambda m: m.version))

    def migrate(self) -> list[int]:
        """Apply all pending migrations in ascending order.

        Each migration runs in its own atomic transaction. If a migration fails,
        its statements are rolled back without committing a record in schema_migrations.

        Returns:
            List of newly applied migration versions.
        """
        # 1. Ensure tracking table exists
        with self.db.transaction() as conn:
            conn.execute(MIGRATIONS_TABLE_DDL)

        # 2. Verify integrity of all previously applied migrations
        with self.db.transaction() as conn:
            applied_map = self._verify_applied_migrations(conn)

        # 3. Apply each pending migration in its own transaction
        applied_versions: list[int] = []
        for migration in self.migrations:
            if migration.version not in applied_map:
                with self.db.transaction() as conn:
                    self._apply_single_migration(conn, migration)
                applied_versions.append(migration.version)

        return applied_versions

    def _verify_applied_migrations(self, conn: sqlite3.Connection) -> dict[int, str]:
        """Verify that previously applied migrations match current code definitions.

        Raises:
            MigrationIntegrityError: If a stored migration has been modified or is missing.
        """
        cursor = conn.cursor()
        cursor.execute("SELECT version, name, checksum FROM schema_migrations ORDER BY version ASC")
        rows = cursor.fetchall()

        code_migrations_by_version = {m.version: m for m in self.migrations}
        applied_map: dict[int, str] = {}

        for row in rows:
            v: int = row["version"]
            name: str = row["name"]
            stored_checksum: str = row["checksum"]
            applied_map[v] = stored_checksum

            if v not in code_migrations_by_version:
                raise MigrationIntegrityError(
                    f"Database contains applied migration v{v} ('{name}') which is "
                    "missing from the application's migration registry."
                )

            code_migration = code_migrations_by_version[v]
            if stored_checksum != code_migration.checksum:
                raise MigrationIntegrityError(
                    f"Migration checksum mismatch for v{v} ('{code_migration.name}'). "
                    f"Stored: {stored_checksum}, Code: {code_migration.checksum}. "
                    "Applied migrations must never be altered."
                )

        return applied_map

    @staticmethod
    def _apply_single_migration(conn: sqlite3.Connection, migration: Migration) -> None:
        """Execute all statements of a migration and record it in schema_migrations."""
        cursor = conn.cursor()
        for stmt in migration.statements:
            cursor.execute(stmt)

        applied_at = datetime.now(timezone.utc).isoformat()
        cursor.execute(
            """
            INSERT INTO schema_migrations (version, name, applied_at, checksum)
            VALUES (?, ?, ?, ?);
            """,
            (
                migration.version,
                migration.name,
                applied_at,
                migration.checksum,
            ),
        )
