"""SQLite database manager and path handling foundation.

Provides connection lifecycle management with guaranteed closure,
path classification for disk, URI, and shared in-memory configurations,
and database-level PRAGMA configuration.
"""

from __future__ import annotations

import sqlite3
import urllib.parse
import urllib.request
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Generator

if TYPE_CHECKING:
    from engine.storage.migrations import MigrationRunner


DEFAULT_BUSY_TIMEOUT_MS: Final[int] = 30000


class SQLiteFeatureError(RuntimeError):
    """Raised when runtime SQLite environment lacks required capabilities."""


@dataclass(frozen=True, slots=True)
class PathClassification:
    """Detailed attributes of a database path target."""

    raw_path: str
    resolved_path: str
    is_uri: bool
    is_memory: bool
    is_disk: bool
    fs_directory: Path | None


def classify_database_path(db_path: str | Path | None) -> PathClassification:
    """Classify a database path into memory, disk, and URI characteristics.

    Supports:
    - None or ':memory:': converted to a unique shared-memory URI
    - Shared memory URIs ('file:name?mode=memory&cache=shared')
    - Standard Windows paths (e.g. 'D:\\SEO-Audit\\data\\audit.db', 'audit.db')
    - File URIs pointing to disk (e.g. 'file:D:/SEO-Audit/audit.db')
    """
    raw_str = ":memory:" if db_path is None else str(db_path)

    if raw_str == ":memory:":
        unique_id = uuid.uuid4().hex
        resolved = f"file:mem_{unique_id}?mode=memory&cache=shared"
        return PathClassification(
            raw_path=raw_str,
            resolved_path=resolved,
            is_uri=True,
            is_memory=True,
            is_disk=False,
            fs_directory=None,
        )

    is_uri = raw_str.startswith("file:")
    is_memory = is_uri and "mode=memory" in raw_str
    is_disk = not is_memory

    fs_dir: Path | None = None
    if is_disk:
        if is_uri:
            parsed = urllib.parse.urlsplit(raw_str)
            fs_path_str = urllib.request.url2pathname(parsed.path)
            if fs_path_str:
                fs_dir = Path(fs_path_str).parent
        else:
            fs_dir = Path(raw_str).parent

    return PathClassification(
        raw_path=raw_str,
        resolved_path=raw_str,
        is_uri=is_uri,
        is_memory=is_memory,
        is_disk=is_disk,
        fs_directory=fs_dir,
    )


class DatabaseManager:
    """Manages SQLite connections, explicit transactions, and engine initialization."""

    def __init__(
        self,
        db_path: str | Path | None = None,
        *,
        busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
    ) -> None:
        self.classification = classify_database_path(db_path)
        self.db_path = self.classification.resolved_path
        self.busy_timeout_ms = busy_timeout_ms
        self._anchor_conn: sqlite3.Connection | None = None

        # Maintain an anchor connection for shared in-memory databases so the
        # schema and data remain alive across separate operations.
        if self.classification.is_memory:
            self._anchor_conn = sqlite3.connect(
                self.db_path,
                uri=self.classification.is_uri,
                isolation_level=None,
            )

    @property
    def is_memory(self) -> bool:
        """True if the target database resides entirely in memory."""
        return self.classification.is_memory

    @property
    def is_disk(self) -> bool:
        """True if the target database is persisted to disk."""
        return self.classification.is_disk

    def close(self) -> None:
        """Close the anchor connection, releasing in-memory database resources."""
        if self._anchor_conn is not None:
            self._anchor_conn.close()
            self._anchor_conn = None

    def create_connection(self) -> sqlite3.Connection:
        """Instantiate an independent SQLite connection configured with standard PRAGMAs.

        Callers are responsible for closing this connection, or preferably should
        use get_connection() or transaction() context managers.
        """
        conn = sqlite3.connect(
            self.db_path,
            uri=self.classification.is_uri,
            timeout=float(self.busy_timeout_ms) / 1000.0,
            isolation_level=None,  # Autocommit mode; transactions managed explicitly
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute(f"PRAGMA busy_timeout = {self.busy_timeout_ms};")

        if self.classification.is_disk:
            conn.execute("PRAGMA synchronous = NORMAL;")
            conn.execute("PRAGMA temp_store = MEMORY;")

        return conn

    @contextmanager
    def get_connection(self) -> Generator[sqlite3.Connection, None, None]:
        """Context manager providing an independent connection with guaranteed closure."""
        conn = self.create_connection()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection, None, None]:
        """Context manager combining guaranteed closure with explicit BEGIN/COMMIT/ROLLBACK."""
        with self.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            try:
                yield conn
                conn.execute("COMMIT;")
            except Exception:
                conn.execute("ROLLBACK;")
                raise

    def initialize_database(self, runner: MigrationRunner | None = None) -> list[int]:
        """Perform one-time initialization: disk setup, WAL mode, JSON check, and migrations.

        Returns:
            List of applied migration versions.
        """
        # 1. Ensure parent directory exists for disk databases
        if self.classification.is_disk and self.classification.fs_directory is not None:
            self.classification.fs_directory.mkdir(parents=True, exist_ok=True)

        # 2. Enable WAL mode once for disk databases only
        if self.classification.is_disk:
            init_conn = sqlite3.connect(
                self.db_path,
                uri=self.classification.is_uri,
                isolation_level=None,
            )
            try:
                current_mode = init_conn.execute("PRAGMA journal_mode;").fetchone()[0]
                if current_mode.lower() != "wal":
                    init_conn.execute("PRAGMA journal_mode = WAL;")
            finally:
                init_conn.close()

        # 3. Verify runtime JSON support
        with self.get_connection() as conn:
            self._verify_json_support(conn)

        # 4. Apply schema migrations
        if runner is None:
            from engine.storage.migrations import MigrationRunner

            runner = MigrationRunner(self)

        return runner.migrate()

    @staticmethod
    def _verify_json_support(conn: sqlite3.Connection) -> None:
        """Verify that the underlying SQLite runtime supports json_valid()."""
        try:
            row = conn.execute("SELECT json_valid('{}');").fetchone()
            if not row or row[0] != 1:
                raise RuntimeError("json_valid returned unexpected result")
        except Exception as exc:
            raise SQLiteFeatureError(
                "SQLite runtime lacks required JSON1 extension support (json_valid() is "
                "missing or failing). SEO TOP AUDIT requires SQLite 3.38 or later built "
                f"with JSON support. Underlying error: {exc}"
            ) from exc
