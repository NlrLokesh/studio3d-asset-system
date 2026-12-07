"""Filesystem vault layout, atomic JSON sidecars, and safe path utilities."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from studio3d.core.exceptions import VaultStorageError

VAULT_SUBDIRS = ("db", "assets", "staging", "exports", "backups")


class VaultStorage:
    """Manages permanent vault directories, staging workspaces, and atomic JSON writes."""

    def __init__(self, vault_root: Path) -> None:
        self.vault_root = Path(vault_root)

    @property
    def db_path(self) -> Path:
        return self.vault_root / "db" / "asset_library.sqlite"

    @property
    def assets_dir(self) -> Path:
        return self.vault_root / "assets"

    @property
    def staging_dir(self) -> Path:
        return self.vault_root / "staging"

    @property
    def exports_dir(self) -> Path:
        return self.vault_root / "exports"

    @property
    def backups_dir(self) -> Path:
        return self.vault_root / "backups"

    def initialize_vault(self) -> list[Path]:
        """Ensure the permanent vault root and all standard subdirectories exist."""
        created: list[Path] = []
        try:
            self.vault_root.mkdir(parents=True, exist_ok=True)
            for subdir in VAULT_SUBDIRS:
                target = self.vault_root / subdir
                if not target.exists():
                    created.append(target)
                target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise VaultStorageError(
                f"Failed to initialize vault directories under {self.vault_root}: {exc}"
            ) from exc
        return created

    def resolve_safe_path(self, relative_path: str | Path) -> Path:
        """Resolve a relative path strictly inside vault_root, blocking traversal."""
        root_resolved = self.vault_root.resolve()
        candidate = (root_resolved / relative_path).resolve()
        try:
            candidate.relative_to(root_resolved)
        except ValueError as exc:
            raise VaultStorageError(
                f"Path escapes vault root ({root_resolved}): {relative_path}"
            ) from exc
        return candidate

    def allocate_job_staging(self, job_id: str) -> Path:
        """Create and return a clean staging directory for a job."""
        job_dir = self.resolve_safe_path(Path("staging") / job_id)
        job_dir.mkdir(parents=True, exist_ok=True)
        return job_dir

    def cleanup_job_staging(self, job_id: str) -> None:
        """Remove a job's staging folder if it exists."""
        job_dir = self.resolve_safe_path(Path("staging") / job_id)
        if job_dir.exists():
            shutil.rmtree(job_dir)

    @staticmethod
    def write_json_atomic(target_path: Path, payload: Any) -> None:
        """Write JSON atomically via a temporary file in the same directory."""
        target_path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(payload, indent=2, sort_keys=False) + "\n"
        fd, tmp_name = tempfile.mkstemp(
            dir=str(target_path.parent),
            prefix=f".{target_path.name}.",
            suffix=".tmp",
        )
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(serialized)
            os.replace(tmp_path, target_path)
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise

    @staticmethod
    def read_json(target_path: Path) -> Any:
        """Read and parse a UTF-8 JSON file."""
        return json.loads(target_path.read_text(encoding="utf-8"))
