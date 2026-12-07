"""SQLite hot snapshot backup, metadata mirroring, verification, and restore."""

from __future__ import annotations

import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from studio3d.core.checksums import compute_sha256, verify_sha256
from studio3d.core.exceptions import BackupError, ChecksumMismatchError
from studio3d.core.logging_setup import get_logger
from studio3d.core.models import utc_now_iso
from studio3d.registry.database import DatabaseManager
from studio3d.registry.storage import VaultStorage

logger = get_logger("backup")

METADATA_SIDECAR_NAMES = {
    "asset.json",
    "version.json",
    "manifest.json",
    "qa_report.json",
}


class BackupManager:
    """Creates, verifies, prunes, and restores vault database & metadata snapshots."""

    def __init__(self, storage: VaultStorage, db: DatabaseManager, max_snapshots: int = 10) -> None:
        self.storage = storage
        self.db = db
        self.max_snapshots = max(1, max_snapshots)

    def create_snapshot(self, label: str = "manual") -> Path:
        """Create a consistent SQLite hot backup and copy all JSON sidecar manifests."""
        if not self.db.db_path.is_file():
            raise BackupError(f"Database file does not exist: {self.db.db_path}")

        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        safe_label = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in label)
        snapshot_dir = self.storage.backups_dir / f"{stamp}_{safe_label}"
        snapshot_dir.mkdir(parents=True, exist_ok=True)

        db_backup_path = snapshot_dir / "asset_library.sqlite"
        src_conn = self.db.connect()
        dst_conn = sqlite3.connect(str(db_backup_path))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()

        # Copy all sidecar JSON manifests so asset identity & history can be reconstructed.
        sidecar_root = snapshot_dir / "metadata"
        if self.storage.assets_dir.exists():
            for src_file in self.storage.assets_dir.rglob("*.json"):
                if src_file.name in METADATA_SIDECAR_NAMES:
                    rel = src_file.relative_to(self.storage.assets_dir)
                    dst_file = sidecar_root / rel
                    dst_file.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_file, dst_file)

        files_manifest: list[dict[str, Any]] = []
        for item in sorted(snapshot_dir.rglob("*")):
            if item.is_file() and item.name != "backup_manifest.json":
                rel_str = item.relative_to(snapshot_dir).as_posix()
                files_manifest.append(
                    {
                        "rel_path": rel_str,
                        "sha256": compute_sha256(item),
                        "size_bytes": item.stat().st_size,
                    }
                )

        manifest_payload = {
            "created_at": utc_now_iso(),
            "label": safe_label,
            "db_file": "asset_library.sqlite",
            "file_count": len(files_manifest),
            "files": files_manifest,
        }
        VaultStorage.write_json_atomic(snapshot_dir / "backup_manifest.json", manifest_payload)
        self._prune_old_snapshots()
        logger.info("Created backup snapshot at %s (%d files)", snapshot_dir, len(files_manifest))
        return snapshot_dir

    def verify_snapshot(self, snapshot_dir: Path) -> bool:
        """Verify backup_manifest.json SHA-256 digests and SQLite integrity."""
        manifest_path = snapshot_dir / "backup_manifest.json"
        if not manifest_path.is_file():
            raise BackupError(f"Missing backup_manifest.json in {snapshot_dir}")

        manifest = VaultStorage.read_json(manifest_path)
        for entry in manifest.get("files", []):
            target = snapshot_dir / entry["rel_path"]
            try:
                verify_sha256(target, entry["sha256"])
            except ChecksumMismatchError as exc:
                raise BackupError(str(exc)) from exc

        db_backup = snapshot_dir / manifest.get("db_file", "asset_library.sqlite")
        if not db_backup.is_file():
            raise BackupError(f"Missing database snapshot: {db_backup}")

        backup_db = DatabaseManager(db_backup)
        if not backup_db.integrity_check():
            raise BackupError(f"SQLite integrity_check failed on {db_backup}")
        return True

    def restore_database(self, snapshot_dir: Path, verify_first: bool = True) -> None:
        """Restore the active vault SQLite database from a verified snapshot."""
        if verify_first:
            self.verify_snapshot(snapshot_dir)

        src_db = snapshot_dir / "asset_library.sqlite"
        if not src_db.is_file():
            raise BackupError(f"Snapshot DB not found: {src_db}")

        self.db.db_path.parent.mkdir(parents=True, exist_ok=True)
        src_conn = sqlite3.connect(str(src_db))
        dst_conn = sqlite3.connect(str(self.db.db_path))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()

        if not self.db.integrity_check():
            raise BackupError("Restored database failed integrity check")
        logger.info("Restored SQLite database from snapshot %s", snapshot_dir)

    def _prune_old_snapshots(self) -> None:
        if not self.storage.backups_dir.exists():
            return
        snapshots = sorted(
            [p for p in self.storage.backups_dir.iterdir() if p.is_dir()],
            key=lambda p: p.name,
        )
        excess = len(snapshots) - self.max_snapshots
        if excess > 0:
            for old_dir in snapshots[:excess]:
                shutil.rmtree(old_dir, ignore_errors=True)
                logger.info("Pruned old backup snapshot %s", old_dir)
