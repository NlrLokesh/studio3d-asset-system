"""SQLite database initialization, schema management, and transaction helpers."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from studio3d.core.exceptions import DatabaseError
from studio3d.core.models import utc_now_iso

SCHEMA_VERSION = 2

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

CREATE TABLE IF NOT EXISTS projects (
    project_uuid        TEXT PRIMARY KEY,
    project_id          TEXT NOT NULL UNIQUE,
    name                TEXT NOT NULL UNIQUE,
    target_engine       TEXT NOT NULL DEFAULT 'Unity6_URP',
    description         TEXT NOT NULL DEFAULT '',
    status              TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS project_assets (
    project_uuid        TEXT NOT NULL REFERENCES projects(project_uuid) ON DELETE CASCADE,
    asset_uuid          TEXT NOT NULL REFERENCES assets(asset_uuid) ON DELETE RESTRICT,
    version_tag         TEXT NOT NULL,
    notes               TEXT NOT NULL DEFAULT '',
    linked_at           TEXT NOT NULL,
    PRIMARY KEY (project_uuid, asset_uuid)
);

CREATE TABLE IF NOT EXISTS collections (
    collection_uuid     TEXT PRIMARY KEY,
    collection_id       TEXT NOT NULL UNIQUE,
    name                TEXT NOT NULL UNIQUE,
    description         TEXT NOT NULL DEFAULT '',
    created_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS collection_items (
    collection_uuid     TEXT NOT NULL REFERENCES collections(collection_uuid) ON DELETE CASCADE,
    asset_uuid          TEXT NOT NULL REFERENCES assets(asset_uuid) ON DELETE CASCADE,
    added_at            TEXT NOT NULL,
    PRIMARY KEY (collection_uuid, asset_uuid)
);

CREATE TABLE IF NOT EXISTS export_packages (
    export_uuid         TEXT PRIMARY KEY,
    export_id           TEXT NOT NULL UNIQUE,
    asset_uuid          TEXT NOT NULL REFERENCES assets(asset_uuid),
    version_tag         TEXT NOT NULL,
    project_name        TEXT NOT NULL,
    export_target       TEXT NOT NULL,
    dest_path           TEXT NOT NULL,
    created_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS materials (
    material_uuid       TEXT PRIMARY KEY,
    material_id         TEXT NOT NULL UNIQUE,
    asset_uuid          TEXT NOT NULL REFERENCES assets(asset_uuid) ON DELETE CASCADE,
    version_tag         TEXT NOT NULL,
    name                TEXT NOT NULL,
    base_color_json     TEXT NOT NULL,
    metallic            REAL NOT NULL DEFAULT 0.0,
    roughness           REAL NOT NULL DEFAULT 0.5,
    created_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_engines (
    engine_id           TEXT PRIMARY KEY,
    display_name        TEXT NOT NULL,
    provider_type       TEXT NOT NULL,
    official_url        TEXT NOT NULL,
    best_for_json       TEXT NOT NULL,
    supports_text       INTEGER NOT NULL DEFAULT 0,
    supports_image      INTEGER NOT NULL DEFAULT 1,
    supports_multiview  INTEGER NOT NULL DEFAULT 0,
    license_spdx        TEXT NOT NULL,
    commercial_ok       INTEGER NOT NULL DEFAULT 1,
    quality_tier        TEXT NOT NULL,
    workflow_tip        TEXT NOT NULL,
    is_built_in         INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS provider_plans (
    plan_id             TEXT PRIMARY KEY,
    provider_key        TEXT NOT NULL UNIQUE,
    plan_name           TEXT NOT NULL,
    is_paid             INTEGER NOT NULL DEFAULT 0,
    is_active           INTEGER NOT NULL DEFAULT 1,
    quota_unit          TEXT NOT NULL,
    quota_limit         INTEGER NOT NULL,
    quota_used          INTEGER NOT NULL DEFAULT 0,
    reset_interval      TEXT NOT NULL,
    quota_resets_at     TEXT,
    plan_expires_at     TEXT,
    monthly_cost_usd    REAL NOT NULL DEFAULT 0.0,
    notes               TEXT NOT NULL DEFAULT '',
    updated_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS roadmap_phases (
    phase_code          TEXT PRIMARY KEY,
    phase_order         INTEGER NOT NULL UNIQUE,
    title               TEXT NOT NULL,
    vision_summary      TEXT NOT NULL,
    required_gate_id    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS roadmap_tasks (
    task_id             TEXT PRIMARY KEY,
    phase_code          TEXT NOT NULL REFERENCES roadmap_phases(phase_code),
    module_key          TEXT NOT NULL,
    title               TEXT NOT NULL,
    description         TEXT NOT NULL,
    status              TEXT NOT NULL,
    is_founder_gated    INTEGER NOT NULL DEFAULT 0,
    founder_gate_id     TEXT,
    code_refs_json      TEXT NOT NULL DEFAULT '[]',
    auto_discovered     INTEGER NOT NULL DEFAULT 0,
    last_verified_at    TEXT,
    created_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS task_acceptance_criteria (
    criterion_id        TEXT PRIMARY KEY,
    task_id             TEXT NOT NULL REFERENCES roadmap_tasks(task_id) ON DELETE CASCADE,
    label               TEXT NOT NULL,
    verifier_type       TEXT NOT NULL,
    verifier_target     TEXT NOT NULL,
    is_mandatory        INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS task_dependencies (
    task_id             TEXT NOT NULL REFERENCES roadmap_tasks(task_id) ON DELETE CASCADE,
    depends_on_task_id  TEXT NOT NULL REFERENCES roadmap_tasks(task_id) ON DELETE RESTRICT,
    PRIMARY KEY (task_id, depends_on_task_id)
);

CREATE TABLE IF NOT EXISTS verification_runs (
    run_id              TEXT PRIMARY KEY,
    triggered_by        TEXT NOT NULL,
    git_commit_sha      TEXT,
    overall_pass        INTEGER NOT NULL,
    summary_json        TEXT NOT NULL,
    started_at          TEXT NOT NULL,
    finished_at         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS verification_evidence (
    evidence_id         TEXT PRIMARY KEY,
    run_id              TEXT NOT NULL REFERENCES verification_runs(run_id) ON DELETE CASCADE,
    task_id             TEXT NOT NULL REFERENCES roadmap_tasks(task_id) ON DELETE CASCADE,
    criterion_id        TEXT REFERENCES task_acceptance_criteria(criterion_id),
    passed              INTEGER NOT NULL,
    details_json        TEXT NOT NULL,
    created_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS task_status_history (
    history_id          TEXT PRIMARY KEY,
    task_id             TEXT NOT NULL REFERENCES roadmap_tasks(task_id) ON DELETE CASCADE,
    old_status          TEXT,
    new_status          TEXT NOT NULL,
    reason              TEXT NOT NULL,
    run_id              TEXT REFERENCES verification_runs(run_id),
    changed_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS founder_approvals (
    gate_id             TEXT PRIMARY KEY,
    title               TEXT NOT NULL,
    decision            TEXT NOT NULL DEFAULT 'PENDING',
    notes               TEXT NOT NULL DEFAULT '',
    decided_at          TEXT
);

CREATE TABLE IF NOT EXISTS progress_snapshots (
    snapshot_id         TEXT PRIMARY KEY,
    total_tasks         INTEGER NOT NULL,
    implemented_tasks   INTEGER NOT NULL,
    verified_tasks      INTEGER NOT NULL,
    blocked_tasks       INTEGER NOT NULL,
    implementation_pct  REAL NOT NULL,
    verified_pct        REAL NOT NULL,
    created_at          TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_files_sha256 ON asset_files(sha256);
CREATE INDEX IF NOT EXISTS idx_roadmap_phase ON roadmap_tasks(phase_code);
CREATE INDEX IF NOT EXISTS idx_roadmap_status ON roadmap_tasks(status);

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

    @staticmethod
    def _ensure_column(conn: sqlite3.Connection, table: str, column: str, ddl_type: str) -> None:
        cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type}")

    def initialize(self) -> int:
        """Create schema tables and additive v2 columns idempotently."""
        with self.transaction() as conn:
            conn.executescript(SCHEMA_SQL)
            self._ensure_column(conn, "assets", "public_ast_id", "TEXT")
            self._ensure_column(conn, "assets", "is_favorite", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "assets", "archived_at", "TEXT")
            self._ensure_column(conn, "asset_versions", "commercial_ok", "INTEGER NOT NULL DEFAULT 1")
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_assets_public_ast ON assets(public_ast_id)")

            # Backfill public AST IDs smoothly for existing Vault entries without altering asset_id.
            missing_ast = conn.execute(
                "SELECT asset_uuid, created_at FROM assets WHERE public_ast_id IS NULL ORDER BY created_at, asset_id"
            ).fetchall()
            if missing_ast:
                existing_max_row = conn.execute(
                    "SELECT public_ast_id FROM assets WHERE public_ast_id LIKE 'AST-%' ORDER BY public_ast_id DESC LIMIT 1"
                ).fetchone()
                next_seq = 1
                if existing_max_row and existing_max_row["public_ast_id"]:
                    try:
                        next_seq = int(str(existing_max_row["public_ast_id"]).split("-")[-1]) + 1
                    except ValueError:
                        next_seq = 1
                for r in missing_ast:
                    conn.execute(
                        "UPDATE assets SET public_ast_id = ? WHERE asset_uuid = ?",
                        (f"AST-{next_seq:06d}", r["asset_uuid"]),
                    )
                    next_seq += 1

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
