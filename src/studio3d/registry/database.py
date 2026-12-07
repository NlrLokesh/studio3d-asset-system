"""SQLite database initialization, schema management, and transaction helpers."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from studio3d.core.exceptions import DatabaseError
from studio3d.core.models import utc_now_iso

SCHEMA_VERSION = 1

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version     INTEGER PRIMARY KEY,
    applied_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assets (
    asset_uuid          TEXT PRIMARY KEY,
    asset_id            TEXT NOT NULL UNIQUE,
    category            TEXT NOT NULL,
    subtype             TEXT NOT NULL,
    name                TEXT NOT NULL,
    description         TEXT NOT NULL DEFAULT '',
    current_version     TEXT,
    approved_version    TEXT,
    derived_from_uuid   TEXT REFERENCES assets(asset_uuid),
    derived_from_ver    TEXT,
    status              TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS asset_versions (
    version_id          TEXT PRIMARY KEY,
    asset_uuid          TEXT NOT NULL REFERENCES assets(asset_uuid) ON DELETE RESTRICT,
    version_tag         TEXT NOT NULL,
    lifecycle_state     TEXT NOT NULL,
    generation_method   TEXT NOT NULL,
    ai_model_name       TEXT,
    ai_model_version    TEXT,
    blender_version     TEXT,
    source_reference    TEXT,
    source_license      TEXT NOT NULL,
    target_platform     TEXT NOT NULL DEFAULT 'Android',
    dimensions_json     TEXT,
    polycount_lod0      INTEGER,
    polycount_lod1      INTEGER,
    polycount_lod2      INTEGER,
    texture_info_json   TEXT,
    change_notes        TEXT NOT NULL DEFAULT '',
    vault_rel_path      TEXT NOT NULL,
    created_at          TEXT NOT NULL,
    approved_at         TEXT,
    UNIQUE(asset_uuid, version_tag)
);

CREATE TABLE IF NOT EXISTS asset_files (
    file_id             INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id          TEXT NOT NULL REFERENCES asset_versions(version_id) ON DELETE CASCADE,
    role                TEXT NOT NULL,
    rel_path            TEXT NOT NULL,
    sha256              TEXT NOT NULL,
    size_bytes          INTEGER NOT NULL,
    created_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS asset_tags (
    asset_uuid          TEXT NOT NULL REFERENCES assets(asset_uuid) ON DELETE CASCADE,
    tag                 TEXT NOT NULL,
    PRIMARY KEY (asset_uuid, tag)
);

CREATE TABLE IF NOT EXISTS project_usages (
    usage_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_uuid          TEXT NOT NULL REFERENCES assets(asset_uuid),
    version_tag         TEXT NOT NULL,
    project_name        TEXT NOT NULL,
    target_path         TEXT,
    exported_at         TEXT NOT NULL,
    notes               TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS qa_reports (
    report_id           TEXT PRIMARY KEY,
    version_id          TEXT NOT NULL REFERENCES asset_versions(version_id),
    overall_pass        INTEGER NOT NULL,
    checks_json         TEXT NOT NULL,
    created_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    job_id              TEXT PRIMARY KEY,
    asset_uuid          TEXT REFERENCES assets(asset_uuid),
    version_tag         TEXT,
    job_type            TEXT NOT NULL,
    status              TEXT NOT NULL,
    payload_json        TEXT NOT NULL,
    result_json         TEXT,
    error_message       TEXT,
    started_at          TEXT,
    finished_at         TEXT,
    created_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS asset_events (
    event_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_uuid          TEXT NOT NULL REFERENCES assets(asset_uuid),
    version_tag         TEXT,
    event_type          TEXT NOT NULL,
    details_json        TEXT,
    created_at          TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_assets_category_subtype ON assets(category, subtype);
CREATE INDEX IF NOT EXISTS idx_assets_status ON assets(status);
CREATE INDEX IF NOT EXISTS idx_versions_asset ON asset_versions(asset_uuid);
CREATE INDEX IF NOT EXISTS idx_files_version ON asset_files(version_id);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);

CREATE VIRTUAL TABLE IF NOT EXISTS assets_fts USING fts5(
    asset_id,
    name,
    category,
    subtype,
    description,
    tags,
    projects
);
"""


class DatabaseManager:
    """Manages SQLite connections, initialization, and safe transactions."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)

    def connect(self) -> sqlite3.Connection:
        """Open a SQLite connection configured with WAL mode and foreign keys."""
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(self.db_path), timeout=10.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA busy_timeout = 5000;")
            return conn
        except sqlite3.Error as exc:
            raise DatabaseError(f"Failed to connect to SQLite DB at {self.db_path}: {exc}") from exc

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Yield a SQLite connection that commits on success and rolls back on error."""
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except sqlite3.Error as exc:
            conn.rollback()
            raise DatabaseError(f"Database transaction failed: {exc}") from exc
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self) -> int:
        """Create schema tables idempotently and return the applied schema version."""
        with self.transaction() as conn:
            conn.executescript(SCHEMA_SQL)
            existing = conn.execute(
                "SELECT version FROM schema_migrations WHERE version = ?",
                (SCHEMA_VERSION,),
            ).fetchone()
            if existing is None:
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    (SCHEMA_VERSION, utc_now_iso()),
                )
        return SCHEMA_VERSION

    def integrity_check(self) -> bool:
        """Run SQLite PRAGMA integrity_check and return True if database is healthy."""
        conn = self.connect()
        try:
            row = conn.execute("PRAGMA integrity_check;").fetchone()
            return bool(row and row[0] == "ok")
        finally:
            conn.close()
