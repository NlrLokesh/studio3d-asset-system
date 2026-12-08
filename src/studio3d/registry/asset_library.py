"""Permanent 3D Asset Library: identity, immutable versioning, search, lineage, and reuse."""

from __future__ import annotations

import json
import re
import shutil
import uuid
from pathlib import Path
from typing import Any, Optional

from studio3d.core.checksums import compute_sha256, verify_sha256
from studio3d.core.exceptions import (
    AssetNotFoundError,
    ImmutableVersionError,
    Studio3DError,
    VaultStorageError,
)
from studio3d.core.logging_setup import get_logger
from studio3d.core.models import (
    AssetFileRecord,
    AssetRecord,
    AssetVersionRecord,
    LifecycleState,
    utc_now_iso,
)
from studio3d.registry.database import DatabaseManager
from studio3d.registry.storage import VaultStorage

logger = get_logger("asset_library")

VERSION_SUBDIRS = (
    "refs",
    "source",
    "blend",
    "exports",
    "textures",
    "lods",
    "colliders",
    "rigs",
    "previews",
    "reports",
)

ROLE_TO_SUBDIR = {
    "ref_image": "refs",
    "ref_doc": "refs",
    "raw_source": "source",
    "blend": "blend",
    "fbx": "exports",
    "glb": "exports",
    "export": "exports",
    "texture": "textures",
    "lod": "lods",
    "collider": "colliders",
    "rig": "rigs",
    "preview": "previews",
    "report": "reports",
}

TOKEN_RE = re.compile(r"^[A-Z0-9]{2,8}$")


def _normalize_code(token: str, label: str) -> str:
    cleaned = token.strip().upper()
    if not TOKEN_RE.match(cleaned):
        raise ValueError(f"Invalid {label} code '{token}': expected 2-8 alphanumeric characters")
    return cleaned


class AssetLibrary:
    """Manages permanent asset identity, immutable versions, FTS5 search, and reuse."""

    def __init__(self, storage: VaultStorage, db: DatabaseManager) -> None:
        self.storage = storage
        self.db = db

    def create_asset(
        self,
        category: str,
        subtype: str,
        name: str,
        description: str = "",
        tags: Optional[list[str]] = None,
        derived_from_asset_id: Optional[str] = None,
        derived_from_version: Optional[str] = None,
    ) -> AssetRecord:
        """Mint a unique human-readable Asset ID + UUIDv4 and persist asset.json."""
        cat = _normalize_code(category, "category")
        sub = _normalize_code(subtype, "subtype")
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Asset name must not be empty")

        now = utc_now_iso()
        asset_uuid = str(uuid.uuid4())
        clean_tags = sorted({t.strip().lower() for t in (tags or []) if t.strip()})

        derived_uuid: Optional[str] = None
        if derived_from_asset_id:
            parent = self.get_asset(derived_from_asset_id)
            derived_uuid = parent.asset_uuid
            if derived_from_version is None:
                derived_from_version = parent.approved_version or parent.current_version

        with self.db.transaction() as conn:
            prefix = f"{cat}-{sub}-"
            row = conn.execute(
                "SELECT asset_id FROM assets WHERE asset_id LIKE ? ORDER BY asset_id DESC LIMIT 1",
                (f"{prefix}%",),
            ).fetchone()
            next_seq = 1
            if row is not None:
                try:
                    next_seq = int(str(row["asset_id"]).split("-")[-1]) + 1
                except ValueError:
                    next_seq = 1
            asset_id = f"{prefix}{next_seq:06d}"

            ast_row = conn.execute(
                "SELECT public_ast_id FROM assets WHERE public_ast_id LIKE 'AST-%' ORDER BY public_ast_id DESC LIMIT 1"
            ).fetchone()
            next_ast_seq = 1
            if ast_row is not None and ast_row["public_ast_id"]:
                try:
                    next_ast_seq = int(str(ast_row["public_ast_id"]).split("-")[-1]) + 1
                except ValueError:
                    next_ast_seq = 1
            public_ast_id = f"AST-{next_ast_seq:06d}"

            record = AssetRecord(
                asset_uuid=asset_uuid,
                asset_id=asset_id,
                public_ast_id=public_ast_id,
                category=cat,
                subtype=sub,
                name=clean_name,
                description=description.strip(),
                derived_from_uuid=derived_uuid,
                derived_from_ver=derived_from_version,
                is_favorite=False,
                status="ACTIVE",
                created_at=now,
                updated_at=now,
            )

            conn.execute(
                """
                INSERT INTO assets (
                    asset_uuid, asset_id, public_ast_id, category, subtype, name, description,
                    current_version, approved_version, derived_from_uuid,
                    derived_from_ver, is_favorite, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.asset_uuid,
                    record.asset_id,
                    record.public_ast_id,
                    record.category,
                    record.subtype,
                    record.name,
                    record.description,
                    record.current_version,
                    record.approved_version,
                    record.derived_from_uuid,
                    record.derived_from_ver,
                    0,
                    record.status,
                    record.created_at,
                    record.updated_at,
                ),
            )

            for tag in clean_tags:
                conn.execute(
                    "INSERT OR IGNORE INTO asset_tags (asset_uuid, tag) VALUES (?, ?)",
                    (record.asset_uuid, tag),
                )

            self._log_event(
                conn,
                record.asset_uuid,
                None,
                "CREATED",
                {
                    "asset_id": record.asset_id,
                    "derived_from": derived_from_asset_id,
                    "derived_from_version": derived_from_version,
                },
                now,
            )
            self._sync_fts(conn, record.asset_uuid)

        asset_dir = self.storage.resolve_safe_path(Path("assets") / cat / asset_id)
        asset_dir.mkdir(parents=True, exist_ok=True)
        self._write_asset_sidecar(record, clean_tags)
        logger.info("Registered asset %s (uuid=%s)", record.asset_id, record.asset_uuid)
        return record

    def commit_version(
        self,
        asset_id: str,
        generation_method: str,
        source_license: str,
        files: list[dict[str, Any]],
        ai_model_name: Optional[str] = None,
        ai_model_version: Optional[str] = None,
        blender_version: Optional[str] = None,
        source_reference: Optional[str] = None,
        target_platform: str = "Android",
        dimensions_json: Optional[dict[str, float]] = None,
        polycount_lod0: Optional[int] = None,
        polycount_lod1: Optional[int] = None,
        polycount_lod2: Optional[int] = None,
        texture_info_json: Optional[dict[str, Any]] = None,
        change_notes: str = "",
        initial_state: LifecycleState = LifecycleState.QA_PENDING,
        explicit_version_tag: Optional[str] = None,
    ) -> AssetVersionRecord:
        """Create an immutable new version (v001, v002...) and copy + hash all files."""
        asset = self.get_asset(asset_id)
        if not files:
            raise ValueError("Cannot commit an asset version without at least one file")

        with self.db.transaction() as conn:
            existing_tags = [
                r["tag"]
                for r in conn.execute(
                    "SELECT tag FROM asset_tags WHERE asset_uuid = ? ORDER BY tag",
                    (asset.asset_uuid,),
                ).fetchall()
            ]
            versions = conn.execute(
                "SELECT version_tag FROM asset_versions WHERE asset_uuid = ? ORDER BY version_tag DESC",
                (asset.asset_uuid,),
            ).fetchall()

            if explicit_version_tag is not None:
                if not re.match(r"^v\d{3}$", explicit_version_tag):
                    raise ValueError(f"Version tag must match vNNN: {explicit_version_tag}")
                if any(r["version_tag"] == explicit_version_tag for r in versions):
                    raise ImmutableVersionError(
                        f"Version {explicit_version_tag} already exists for {asset_id} and is immutable"
                    )
                version_tag = explicit_version_tag
            else:
                next_num = 1
                if versions:
                    highest = max(int(str(r["version_tag"])[1:]) for r in versions)
                    next_num = highest + 1
                version_tag = f"v{next_num:03d}"

            rel_version_path = (Path("assets") / asset.category / asset.asset_id / version_tag).as_posix()
            version_dir = self.storage.resolve_safe_path(rel_version_path)
            if version_dir.exists():
                raise ImmutableVersionError(
                    f"Version directory already exists on disk and cannot be overwritten: {version_dir}"
                )

        # Stage and copy files outside DB lock, cleaning up on error before committing DB row.
        now = utc_now_iso()
        version_id = f"{asset.asset_uuid}:{version_tag}"
        file_records: list[AssetFileRecord] = []

        try:
            version_dir.mkdir(parents=True, exist_ok=False)
            for sub in VERSION_SUBDIRS:
                (version_dir / sub).mkdir(exist_ok=True)

            seen_rel_paths: set[str] = set()
            for spec in files:
                src_path = Path(spec["src_path"])
                role = str(spec["role"]).strip().lower()
                if not src_path.is_file():
                    raise VaultStorageError(f"Source file not found for version commit: {src_path}")
                if role not in ROLE_TO_SUBDIR:
                    raise ValueError(f"Unsupported file role '{role}'")

                subdir = ROLE_TO_SUBDIR[role]
                dest_name = str(spec.get("dest_name") or src_path.name)
                rel_file = (Path(subdir) / dest_name).as_posix()
                if rel_file in seen_rel_paths:
                    raise ValueError(f"Duplicate destination path in version commit: {rel_file}")
                seen_rel_paths.add(rel_file)

                dest_path = (version_dir / rel_file).resolve()
                dest_path.relative_to(version_dir.resolve())
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_path, dest_path)

                file_records.append(
                    AssetFileRecord(
                        role=role,
                        rel_path=rel_file,
                        sha256=compute_sha256(dest_path),
                        size_bytes=dest_path.stat().st_size,
                        created_at=now,
                    )
                )

            version_rec = AssetVersionRecord(
                version_id=version_id,
                asset_uuid=asset.asset_uuid,
                version_tag=version_tag,
                lifecycle_state=initial_state,
                generation_method=generation_method,
                ai_model_name=ai_model_name,
                ai_model_version=ai_model_version,
                blender_version=blender_version,
                source_reference=source_reference,
                source_license=source_license,
                target_platform=target_platform,
                dimensions_json=dimensions_json,
                polycount_lod0=polycount_lod0,
                polycount_lod1=polycount_lod1,
                polycount_lod2=polycount_lod2,
                texture_info_json=texture_info_json,
                change_notes=change_notes,
                vault_rel_path=rel_version_path,
                created_at=now,
                approved_at=now if initial_state == LifecycleState.APPROVED else None,
            )

            VaultStorage.write_json_atomic(version_dir / "version.json", version_rec.model_dump())
            VaultStorage.write_json_atomic(
                version_dir / "manifest.json",
                {
                    "asset_id": asset.asset_id,
                    "asset_uuid": asset.asset_uuid,
                    "version_tag": version_tag,
                    "created_at": now,
                    "files": [f.model_dump() for f in file_records],
                },
            )
        except Exception:
            if version_dir.exists():
                shutil.rmtree(version_dir, ignore_errors=True)
            raise

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO asset_versions (
                    version_id, asset_uuid, version_tag, lifecycle_state,
                    generation_method, ai_model_name, ai_model_version,
                    blender_version, source_reference, source_license,
                    target_platform, dimensions_json, polycount_lod0,
                    polycount_lod1, polycount_lod2, texture_info_json,
                    change_notes, vault_rel_path, created_at, approved_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    version_rec.version_id,
                    version_rec.asset_uuid,
                    version_rec.version_tag,
                    version_rec.lifecycle_state.value,
                    version_rec.generation_method,
                    version_rec.ai_model_name,
                    version_rec.ai_model_version,
                    version_rec.blender_version,
                    version_rec.source_reference,
                    version_rec.source_license,
                    version_rec.target_platform,
                    json.dumps(dimensions_json) if dimensions_json is not None else None,
                    version_rec.polycount_lod0,
                    version_rec.polycount_lod1,
                    version_rec.polycount_lod2,
                    json.dumps(texture_info_json) if texture_info_json is not None else None,
                    version_rec.change_notes,
                    version_rec.vault_rel_path,
                    version_rec.created_at,
                    version_rec.approved_at,
                ),
            )

            for f in file_records:
                conn.execute(
                    """
                    INSERT INTO asset_files (version_id, role, rel_path, sha256, size_bytes, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        version_rec.version_id,
                        f.role,
                        f.rel_path,
                        f.sha256,
                        f.size_bytes,
                        f.created_at,
                    ),
                )

            conn.execute(
                "UPDATE assets SET current_version = ?, updated_at = ? WHERE asset_uuid = ?",
                (version_tag, now, asset.asset_uuid),
            )
            self._log_event(
                conn,
                asset.asset_uuid,
                version_tag,
                "VERSIONED",
                {"file_count": len(file_records), "change_notes": change_notes},
                now,
            )

        updated_asset = self.get_asset(asset_id)
        self._write_asset_sidecar(updated_asset, existing_tags)
        logger.info("Committed %s %s (%d files)", asset.asset_id, version_tag, len(file_records))
        return version_rec

    def record_qa_report(
        self,
        asset_id: str,
        version_tag: str,
        overall_pass: bool,
        checks: dict[str, Any],
    ) -> str:
        """Store a QA validation report for a version and update its lifecycle state."""
        version = self.get_version(asset_id, version_tag)
        if version.lifecycle_state == LifecycleState.APPROVED:
            raise ImmutableVersionError(
                f"{asset_id} {version_tag} is already APPROVED and immutable"
            )

        now = utc_now_iso()
        report_id = f"QA-{uuid.uuid4().hex[:12].upper()}"
        new_state = LifecycleState.QA_PENDING if overall_pass else LifecycleState.QA_FAILED

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO qa_reports (report_id, version_id, overall_pass, checks_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (report_id, version.version_id, 1 if overall_pass else 0, json.dumps(checks), now),
            )
            conn.execute(
                "UPDATE asset_versions SET lifecycle_state = ? WHERE version_id = ?",
                (new_state.value, version.version_id),
            )
            self._log_event(
                conn,
                version.asset_uuid,
                version_tag,
                "QA_PASSED" if overall_pass else "QA_FAILED",
                {"report_id": report_id},
                now,
            )

        version_dir = self.storage.resolve_safe_path(version.vault_rel_path)
        VaultStorage.write_json_atomic(
            version_dir / "qa_report.json",
            {
                "report_id": report_id,
                "asset_id": asset_id,
                "version_tag": version_tag,
                "overall_pass": overall_pass,
                "checks": checks,
                "created_at": now,
            },
        )
        updated_ver = self.get_version(asset_id, version_tag)
        VaultStorage.write_json_atomic(version_dir / "version.json", updated_ver.model_dump())
        return report_id

    def approve_version(self, asset_id: str, version_tag: str) -> AssetVersionRecord:
        """Approve a version only after verifying a passing QA report and intact checksums."""
        asset = self.get_asset(asset_id)
        version = self.get_version(asset_id, version_tag)
        if version.lifecycle_state == LifecycleState.QA_FAILED:
            raise Studio3DError(f"Cannot approve {asset_id} {version_tag}: QA failed")

        # Verify all files exist & match SHA-256 before approving.
        self.verify_version_integrity(asset_id, version_tag)

        now = utc_now_iso()
        with self.db.transaction() as conn:
            qa_row = conn.execute(
                """
                SELECT overall_pass FROM qa_reports
                WHERE version_id = ?
                ORDER BY created_at DESC, rowid DESC LIMIT 1
                """,
                (version.version_id,),
            ).fetchone()
            if qa_row is None or int(qa_row["overall_pass"]) != 1:
                raise Studio3DError(
                    f"Cannot approve {asset_id} {version_tag} without a passing QA report"
                )

            conn.execute(
                """
                UPDATE asset_versions
                SET lifecycle_state = ?, approved_at = ?
                WHERE version_id = ?
                """,
                (LifecycleState.APPROVED.value, now, version.version_id),
            )
            conn.execute(
                "UPDATE assets SET approved_version = ?, updated_at = ? WHERE asset_uuid = ?",
                (version_tag, now, asset.asset_uuid),
            )
            self._log_event(conn, asset.asset_uuid, version_tag, "APPROVED", {}, now)

        version_dir = self.storage.resolve_safe_path(version.vault_rel_path)
        updated_ver = self.get_version(asset_id, version_tag)
        VaultStorage.write_json_atomic(version_dir / "version.json", updated_ver.model_dump())
        self._sync_asset_sidecar(asset_id)
        logger.info("Approved %s %s", asset_id, version_tag)
        return updated_ver

    def rollback_version(self, asset_id: str, target_version_tag: str, reason: str = "") -> AssetRecord:
        """Roll back approved_version pointer to an earlier valid version without deleting newer files."""
        asset = self.get_asset(asset_id)
        target = self.get_version(asset_id, target_version_tag)
        self.verify_version_integrity(asset_id, target_version_tag)

        if target.lifecycle_state == LifecycleState.QA_FAILED:
            raise Studio3DError(f"Cannot roll back to QA_FAILED version {target_version_tag}")

        now = utc_now_iso()
        previous_approved = asset.approved_version
        with self.db.transaction() as conn:
            if previous_approved and previous_approved != target_version_tag:
                conn.execute(
                    """
                    UPDATE asset_versions
                    SET lifecycle_state = ?
                    WHERE asset_uuid = ? AND version_tag = ? AND lifecycle_state = ?
                    """,
                    (
                        LifecycleState.DEPRECATED.value,
                        asset.asset_uuid,
                        previous_approved,
                        LifecycleState.APPROVED.value,
                    ),
                )
            conn.execute(
                """
                UPDATE asset_versions
                SET lifecycle_state = ?, approved_at = COALESCE(approved_at, ?)
                WHERE version_id = ?
                """,
                (LifecycleState.APPROVED.value, now, target.version_id),
            )
            conn.execute(
                "UPDATE assets SET approved_version = ?, updated_at = ? WHERE asset_uuid = ?",
                (target_version_tag, now, asset.asset_uuid),
            )
            self._log_event(
                conn,
                asset.asset_uuid,
                target_version_tag,
                "ROLLBACK",
                {"from_version": previous_approved, "to_version": target_version_tag, "reason": reason},
                now,
            )

        self._sync_asset_sidecar(asset_id)
        logger.info("Rolled back %s from %s to %s", asset_id, previous_approved, target_version_tag)
        return self.get_asset(asset_id)

    def create_variation(
        self,
        source_asset_id: str,
        name: str,
        description: str = "",
        subtype: Optional[str] = None,
        tags: Optional[list[str]] = None,
    ) -> AssetRecord:
        """Create a new independent asset ID derived from an existing master asset."""
        source = self.get_asset(source_asset_id)
        return self.create_asset(
            category=source.category,
            subtype=subtype or source.subtype,
            name=name,
            description=description,
            tags=tags,
            derived_from_asset_id=source.asset_id,
            derived_from_version=source.approved_version or source.current_version,
        )

    def record_project_usage(
        self,
        asset_id: str,
        version_tag: str,
        project_name: str,
        target_path: Optional[str] = None,
        notes: str = "",
    ) -> None:
        """Record reuse of a specific asset version in a game/project."""
        asset = self.get_asset(asset_id)
        self.get_version(asset.asset_id, version_tag)
        now = utc_now_iso()
        clean_proj = project_name.strip()
        proj = self.ensure_project(clean_proj)
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO project_usages (asset_uuid, version_tag, project_name, target_path, exported_at, notes)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (asset.asset_uuid, version_tag, clean_proj, target_path, now, notes),
            )
            conn.execute(
                """
                INSERT INTO project_assets (project_uuid, asset_uuid, version_tag, notes, linked_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(project_uuid, asset_uuid) DO UPDATE SET
                    version_tag = excluded.version_tag,
                    notes = CASE WHEN excluded.notes != '' THEN excluded.notes ELSE project_assets.notes END,
                    linked_at = excluded.linked_at
                """,
                (proj["project_uuid"], asset.asset_uuid, version_tag, notes, now),
            )
            self._log_event(
                conn,
                asset.asset_uuid,
                version_tag,
                "USED_IN_PROJECT",
                {"project": clean_proj, "project_id": proj["project_id"], "target_path": target_path},
                now,
            )
            self._sync_fts(conn, asset.asset_uuid)

    def verify_version_integrity(self, asset_id: str, version_tag: str) -> list[Path]:
        """Verify every registered file for a version exists and passes SHA-256."""
        version = self.get_version(asset_id, version_tag)
        version_dir = self.storage.resolve_safe_path(version.vault_rel_path)

        conn = self.db.connect()
        try:
            rows = conn.execute(
                "SELECT rel_path, sha256 FROM asset_files WHERE version_id = ? ORDER BY rel_path",
                (version.version_id,),
            ).fetchall()
        finally:
            conn.close()

        verified_paths: list[Path] = []
        for row in rows:
            file_path = (version_dir / row["rel_path"]).resolve()
            file_path.relative_to(version_dir.resolve())
            verify_sha256(file_path, row["sha256"])
            verified_paths.append(file_path)
        return verified_paths

    def retrieve_asset(
        self,
        asset_id: str,
        version_tag: Optional[str] = None,
        verify_checksums: bool = True,
    ) -> dict[str, Any]:
        """Retrieve asset metadata, version info, and verified file paths."""
        asset = self.get_asset(asset_id)
        resolved_ver = version_tag or asset.approved_version or asset.current_version
        if not resolved_ver:
            raise AssetNotFoundError(f"Asset {asset_id} has no committed versions yet")

        version = self.get_version(asset_id, resolved_ver)
        if verify_checksums:
            self.verify_version_integrity(asset_id, resolved_ver)

        version_dir = self.storage.resolve_safe_path(version.vault_rel_path)
        conn = self.db.connect()
        try:
            file_rows = conn.execute(
                "SELECT role, rel_path, sha256, size_bytes FROM asset_files WHERE version_id = ? ORDER BY rel_path",
                (version.version_id,),
            ).fetchall()
            tags = [
                r["tag"]
                for r in conn.execute(
                    "SELECT tag FROM asset_tags WHERE asset_uuid = ? ORDER BY tag",
                    (asset.asset_uuid,),
                ).fetchall()
            ]
            projects = [
                dict(r)
                for r in conn.execute(
                    "SELECT project_name, version_tag, target_path, exported_at FROM project_usages WHERE asset_uuid = ? ORDER BY exported_at DESC",
                    (asset.asset_uuid,),
                ).fetchall()
            ]
        finally:
            conn.close()

        return {
            "asset": asset.model_dump(),
            "version": version.model_dump(),
            "version_dir": str(version_dir),
            "tags": tags,
            "projects": projects,
            "files": [
                {
                    "role": r["role"],
                    "rel_path": r["rel_path"],
                    "abs_path": str((version_dir / r["rel_path"]).resolve()),
                    "sha256": r["sha256"],
                    "size_bytes": r["size_bytes"],
                }
                for r in file_rows
            ],
        }

    def export_version_files(
        self,
        asset_id: str,
        dest_dir: Path,
        version_tag: Optional[str] = None,
        project_name: Optional[str] = None,
        roles: Optional[set[str]] = None,
        require_approved: bool = True,
    ) -> Path:
        """Copy verified files from an immutable version into dest_dir for safe reuse."""
        bundle = self.retrieve_asset(asset_id, version_tag=version_tag, verify_checksums=True)
        ver_state = LifecycleState(bundle["version"]["lifecycle_state"])
        resolved_ver = bundle["version"]["version_tag"]
        if require_approved and ver_state != LifecycleState.APPROVED:
            raise Studio3DError(
                f"Cannot export {asset_id} {resolved_ver}: state is {ver_state.value}, expected APPROVED"
            )

        out_dir = Path(dest_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        exported_files: list[dict[str, Any]] = []
        for entry in bundle["files"]:
            if roles is not None and entry["role"] not in roles:
                continue
            src = Path(entry["abs_path"])
            dst = (out_dir / entry["rel_path"]).resolve()
            dst.relative_to(out_dir.resolve())
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            exported_files.append(
                {
                    "role": entry["role"],
                    "rel_path": entry["rel_path"],
                    "sha256": entry["sha256"],
                    "size_bytes": entry["size_bytes"],
                }
            )

        manifest_path = out_dir / "export_manifest.json"
        VaultStorage.write_json_atomic(
            manifest_path,
            {
                "asset_id": asset_id.strip().upper(),
                "asset_uuid": bundle["asset"]["asset_uuid"],
                "version_tag": resolved_ver,
                "project_name": project_name,
                "exported_at": utc_now_iso(),
                "files": exported_files,
            },
        )
        if project_name:
            self.record_project_usage(
                asset_id=asset_id,
                version_tag=resolved_ver,
                project_name=project_name,
                target_path=str(out_dir),
                notes="Exported bundle",
            )
        logger.info("Exported %s %s to %s (%d files)", asset_id, resolved_ver, out_dir, len(exported_files))
        return manifest_path

    def search_assets(
        self,
        query: Optional[str] = None,
        asset_id: Optional[str] = None,
        category: Optional[str] = None,
        subtype: Optional[str] = None,
        project: Optional[str] = None,
        version: Optional[str] = None,
        lifecycle_state: Optional[LifecycleState] = None,
        status: Optional[str] = "ACTIVE",
        favorite_only: bool = False,
        collection_id: Optional[str] = None,
        include_archived: bool = False,
        limit: int = 50,
    ) -> list[AssetRecord]:
        """Search assets across ID, AST ID, FTS5 keywords, category, project, collections, favorites, and status."""
        clauses: list[str] = []
        params: list[Any] = []

        if asset_id:
            clean_id = asset_id.strip().upper()
            clauses.append("(a.asset_id = ? OR a.public_ast_id = ?)")
            params.extend([clean_id, clean_id])
        if category:
            clauses.append("a.category = ?")
            params.append(category.strip().upper())
        if subtype:
            clauses.append("a.subtype = ?")
            params.append(subtype.strip().upper())
        if status and not include_archived:
            clauses.append("a.status = ?")
            params.append(status.strip().upper())
        elif not include_archived and status is not None:
            clauses.append("a.status != 'ARCHIVED'")
        if favorite_only:
            clauses.append("a.is_favorite = 1")
        if collection_id:
            clauses.append(
                "EXISTS (SELECT 1 FROM collection_items ci JOIN collections c ON c.collection_uuid = ci.collection_uuid WHERE ci.asset_uuid = a.asset_uuid AND (c.collection_id = ? OR LOWER(c.name) = LOWER(?)))"
            )
            params.extend([collection_id.strip().upper(), collection_id.strip()])
        if query:
            # Tokenize safely for FTS5 prefix matching without syntax injection.
            tokens = [re.sub(r"[^A-Za-z0-9_-]", "", t) for t in query.strip().split()]
            tokens = [t for t in tokens if t]
            if tokens:
                fts_expr = " AND ".join(f'"{t}"*' for t in tokens)
                clauses.append(
                    "(a.asset_id IN (SELECT asset_id FROM assets_fts WHERE assets_fts MATCH ?) OR UPPER(COALESCE(a.public_ast_id, '')) LIKE ?)"
                )
                params.extend([fts_expr, f"%{query.strip().upper()}%"])
        if project:
            clauses.append(
                "(EXISTS (SELECT 1 FROM project_usages pu WHERE pu.asset_uuid = a.asset_uuid AND LOWER(pu.project_name) = LOWER(?)) "
                "OR EXISTS (SELECT 1 FROM project_assets pa JOIN projects p ON p.project_uuid = pa.project_uuid WHERE pa.asset_uuid = a.asset_uuid AND (LOWER(p.name) = LOWER(?) OR p.project_id = ?)))"
            )
            params.extend([project.strip(), project.strip(), project.strip().upper()])
        if version:
            clauses.append(
                "EXISTS (SELECT 1 FROM asset_versions av WHERE av.asset_uuid = a.asset_uuid AND av.version_tag = ?)"
            )
            params.append(version.strip())
        if lifecycle_state:
            clauses.append(
                "EXISTS (SELECT 1 FROM asset_versions av WHERE av.asset_uuid = a.asset_uuid AND av.lifecycle_state = ?)"
            )
            params.append(lifecycle_state.value)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT a.* FROM assets a {where_sql} ORDER BY a.is_favorite DESC, a.updated_at DESC, a.asset_id ASC LIMIT ?"
        params.append(limit)

        conn = self.db.connect()
        try:
            rows = conn.execute(sql, tuple(params)).fetchall()
            return [self._row_to_asset(r) for r in rows]
        finally:
            conn.close()

    def get_asset(self, asset_id: str) -> AssetRecord:
        conn = self.db.connect()
        try:
            key = asset_id.strip().upper()
            row = conn.execute(
                "SELECT * FROM assets WHERE asset_id = ? OR public_ast_id = ?",
                (key, key),
            ).fetchone()
            if row is None:
                raise AssetNotFoundError(f"Asset not found: {asset_id}")
            return self._row_to_asset(row)
        finally:
            conn.close()

    def get_version(self, asset_id: str, version_tag: str) -> AssetVersionRecord:
        asset = self.get_asset(asset_id)
        conn = self.db.connect()
        try:
            row = conn.execute(
                "SELECT * FROM asset_versions WHERE asset_uuid = ? AND version_tag = ?",
                (asset.asset_uuid, version_tag),
            ).fetchone()
            if row is None:
                raise AssetNotFoundError(f"Version {version_tag} not found for asset {asset_id}")
            return self._row_to_version(row)
        finally:
            conn.close()

    def list_versions(self, asset_id: str) -> list[AssetVersionRecord]:
        asset = self.get_asset(asset_id)
        conn = self.db.connect()
        try:
            rows = conn.execute(
                "SELECT * FROM asset_versions WHERE asset_uuid = ? ORDER BY version_tag ASC",
                (asset.asset_uuid,),
            ).fetchall()
            return [self._row_to_version(r) for r in rows]
        finally:
            conn.close()

    def get_history(self, asset_id: str) -> list[dict[str, Any]]:
        asset = self.get_asset(asset_id)
        conn = self.db.connect()
        try:
            rows = conn.execute(
                "SELECT event_id, version_tag, event_type, details_json, created_at FROM asset_events WHERE asset_uuid = ? ORDER BY event_id ASC",
                (asset.asset_uuid,),
            ).fetchall()
            return [
                {
                    "event_id": r["event_id"],
                    "version_tag": r["version_tag"],
                    "event_type": r["event_type"],
                    "details": json.loads(r["details_json"]) if r["details_json"] else {},
                    "created_at": r["created_at"],
                }
                for r in rows
            ]
        finally:
            conn.close()

    def _sync_asset_sidecar(self, asset_id: str) -> None:
        asset = self.get_asset(asset_id)
        conn = self.db.connect()
        try:
            tags = [
                r["tag"]
                for r in conn.execute(
                    "SELECT tag FROM asset_tags WHERE asset_uuid = ? ORDER BY tag",
                    (asset.asset_uuid,),
                ).fetchall()
            ]
        finally:
            conn.close()
        self._write_asset_sidecar(asset, tags)

    def _write_asset_sidecar(self, asset: AssetRecord, tags: list[str]) -> None:
        asset_dir = self.storage.resolve_safe_path(Path("assets") / asset.category / asset.asset_id)
        payload = asset.model_dump()
        payload["tags"] = tags
        VaultStorage.write_json_atomic(asset_dir / "asset.json", payload)

    @staticmethod
    def _log_event(
        conn: Any,
        asset_uuid: str,
        version_tag: Optional[str],
        event_type: str,
        details: dict[str, Any],
        created_at: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO asset_events (asset_uuid, version_tag, event_type, details_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (asset_uuid, version_tag, event_type, json.dumps(details), created_at),
        )

    @staticmethod
    def _sync_fts(conn: Any, asset_uuid: str) -> None:
        row = conn.execute("SELECT * FROM assets WHERE asset_uuid = ?", (asset_uuid,)).fetchone()
        if row is None:
            return
        tags = [
            r["tag"]
            for r in conn.execute(
                "SELECT tag FROM asset_tags WHERE asset_uuid = ? ORDER BY tag",
                (asset_uuid,),
            ).fetchall()
        ]
        projects = [
            r["project_name"]
            for r in conn.execute(
                "SELECT DISTINCT project_name FROM project_usages WHERE asset_uuid = ? ORDER BY project_name",
                (asset_uuid,),
            ).fetchall()
        ]
        conn.execute("DELETE FROM assets_fts WHERE asset_id = ?", (row["asset_id"],))
        conn.execute(
            """
            INSERT INTO assets_fts (asset_id, name, category, subtype, description, tags, projects)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["asset_id"],
                row["name"],
                row["category"],
                row["subtype"],
                row["description"],
                " ".join(tags),
                " ".join(projects),
            ),
        )

    @staticmethod
    def _row_to_asset(row: Any) -> AssetRecord:
        keys = row.keys()
        return AssetRecord(
            asset_uuid=row["asset_uuid"],
            asset_id=row["asset_id"],
            public_ast_id=row["public_ast_id"] if "public_ast_id" in keys else None,
            category=row["category"],
            subtype=row["subtype"],
            name=row["name"],
            description=row["description"],
            current_version=row["current_version"],
            approved_version=row["approved_version"],
            derived_from_uuid=row["derived_from_uuid"],
            derived_from_ver=row["derived_from_ver"],
            is_favorite=bool(row["is_favorite"]) if "is_favorite" in keys else False,
            status=row["status"],
            archived_at=row["archived_at"] if "archived_at" in keys else None,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_version(row: Any) -> AssetVersionRecord:
        return AssetVersionRecord(
            version_id=row["version_id"],
            asset_uuid=row["asset_uuid"],
            version_tag=row["version_tag"],
            lifecycle_state=LifecycleState(row["lifecycle_state"]),
            generation_method=row["generation_method"],
            ai_model_name=row["ai_model_name"],
            ai_model_version=row["ai_model_version"],
            blender_version=row["blender_version"],
            source_reference=row["source_reference"],
            source_license=row["source_license"],
            target_platform=row["target_platform"],
            dimensions_json=json.loads(row["dimensions_json"]) if row["dimensions_json"] else None,
            polycount_lod0=row["polycount_lod0"],
            polycount_lod1=row["polycount_lod1"],
            polycount_lod2=row["polycount_lod2"],
            texture_info_json=json.loads(row["texture_info_json"]) if row["texture_info_json"] else None,
            change_notes=row["change_notes"],
            vault_rel_path=row["vault_rel_path"],
            created_at=row["created_at"],
            approved_at=row["approved_at"],
        )

    def audit_vault(self) -> dict[str, Any]:
        """Verify database integrity, SHA-256 checksums across all versions, and detect unindexed disk assets."""
        db_ok = self.db.integrity_check()
        conn = self.db.connect()
        try:
            ver_rows = conn.execute(
                """
                SELECT a.asset_id, av.version_tag
                FROM asset_versions av
                JOIN assets a ON a.asset_uuid = av.asset_uuid
                ORDER BY a.asset_id ASC, av.version_tag ASC
                """
            ).fetchall()
            known_ids = {
                r["asset_id"] for r in conn.execute("SELECT asset_id FROM assets").fetchall()
            }
        finally:
            conn.close()

        versions_checked = 0
        files_verified = 0
        issues: list[dict[str, str]] = []
        for row in ver_rows:
            versions_checked += 1
            aid = row["asset_id"]
            vtag = row["version_tag"]
            try:
                verified_paths = self.verify_version_integrity(aid, vtag)
                files_verified += len(verified_paths)
            except Exception as exc:
                issues.append({"asset_id": aid, "version_tag": vtag, "error": str(exc)})

        unindexed: list[str] = []
        if self.storage.assets_dir.is_dir():
            for asset_json in sorted(self.storage.assets_dir.glob("*/*/asset.json")):
                try:
                    data = VaultStorage.read_json(asset_json)
                    aid = str(data.get("asset_id", "")).upper()
                    if aid and aid not in known_ids:
                        unindexed.append(aid)
                except Exception as exc:
                    issues.append({"asset_id": asset_json.parent.name, "version_tag": "-", "error": str(exc)})

        healthy = db_ok and len(issues) == 0 and len(unindexed) == 0
        return {
            "healthy": healthy,
            "db_integrity_ok": db_ok,
            "versions_checked": versions_checked,
            "files_verified": files_verified,
            "corrupted_or_missing": issues,
            "unindexed_on_disk": unindexed,
        }

    def reindex_from_vault(self) -> dict[str, int]:
        """Rebuild SQLite asset/version/file/QA tables idempotently from on-disk JSON sidecars."""
        self.db.initialize()
        if not self.storage.assets_dir.is_dir():
            return {"assets_indexed": 0, "versions_indexed": 0, "files_indexed": 0}

        asset_payloads: list[tuple[Path, dict[str, Any]]] = []
        for asset_json in sorted(self.storage.assets_dir.glob("*/*/asset.json")):
            asset_payloads.append((asset_json.parent, VaultStorage.read_json(asset_json)))

        assets_indexed = 0
        versions_indexed = 0
        files_indexed = 0

        with self.db.transaction() as conn:
            # Pass 1: insert assets without derived_from_uuid to satisfy self-referential FK order.
            for _, a_data in asset_payloads:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO assets (
                        asset_uuid, asset_id, category, subtype, name, description,
                        current_version, approved_version, derived_from_uuid,
                        derived_from_ver, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?)
                    """,
                    (
                        a_data["asset_uuid"],
                        a_data["asset_id"],
                        a_data["category"],
                        a_data["subtype"],
                        a_data["name"],
                        a_data.get("description", ""),
                        a_data.get("current_version"),
                        a_data.get("approved_version"),
                        a_data.get("derived_from_ver"),
                        a_data.get("status", "ACTIVE"),
                        a_data["created_at"],
                        a_data["updated_at"],
                    ),
                )
                for tag in a_data.get("tags", []):
                    conn.execute(
                        "INSERT OR IGNORE INTO asset_tags (asset_uuid, tag) VALUES (?, ?)",
                        (a_data["asset_uuid"], tag),
                    )
                assets_indexed += 1

            # Pass 2: link derived_from_uuid and index all versions/files/QA sidecars.
            for asset_dir, a_data in asset_payloads:
                if a_data.get("derived_from_uuid"):
                    conn.execute(
                        "UPDATE assets SET derived_from_uuid = ? WHERE asset_uuid = ?",
                        (a_data["derived_from_uuid"], a_data["asset_uuid"]),
                    )

                for ver_json in sorted(asset_dir.glob("v*/version.json")):
                    ver_dir = ver_json.parent
                    v_data = VaultStorage.read_json(ver_json)
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO asset_versions (
                            version_id, asset_uuid, version_tag, lifecycle_state,
                            generation_method, ai_model_name, ai_model_version,
                            blender_version, source_reference, source_license,
                            target_platform, dimensions_json, polycount_lod0,
                            polycount_lod1, polycount_lod2, texture_info_json,
                            change_notes, vault_rel_path, created_at, approved_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            v_data["version_id"],
                            v_data["asset_uuid"],
                            v_data["version_tag"],
                            v_data["lifecycle_state"],
                            v_data["generation_method"],
                            v_data.get("ai_model_name"),
                            v_data.get("ai_model_version"),
                            v_data.get("blender_version"),
                            v_data.get("source_reference"),
                            v_data["source_license"],
                            v_data.get("target_platform", "Android"),
                            json.dumps(v_data["dimensions_json"]) if v_data.get("dimensions_json") is not None else None,
                            v_data.get("polycount_lod0"),
                            v_data.get("polycount_lod1"),
                            v_data.get("polycount_lod2"),
                            json.dumps(v_data["texture_info_json"]) if v_data.get("texture_info_json") is not None else None,
                            v_data.get("change_notes", ""),
                            v_data["vault_rel_path"],
                            v_data["created_at"],
                            v_data.get("approved_at"),
                        ),
                    )
                    versions_indexed += 1

                    manifest_json = ver_dir / "manifest.json"
                    if manifest_json.is_file():
                        m_data = VaultStorage.read_json(manifest_json)
                        existing_files = conn.execute(
                            "SELECT COUNT(*) FROM asset_files WHERE version_id = ?",
                            (v_data["version_id"],),
                        ).fetchone()[0]
                        if existing_files == 0:
                            for f_entry in m_data.get("files", []):
                                conn.execute(
                                    """
                                    INSERT INTO asset_files (version_id, role, rel_path, sha256, size_bytes, created_at)
                                    VALUES (?, ?, ?, ?, ?, ?)
                                    """,
                                    (
                                        v_data["version_id"],
                                        f_entry["role"],
                                        f_entry["rel_path"],
                                        f_entry["sha256"],
                                        f_entry["size_bytes"],
                                        f_entry.get("created_at", v_data["created_at"]),
                                    ),
                                )
                                files_indexed += 1

                    qa_json = ver_dir / "qa_report.json"
                    if qa_json.is_file():
                        q_data = VaultStorage.read_json(qa_json)
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO qa_reports (report_id, version_id, overall_pass, checks_json, created_at)
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (
                                q_data["report_id"],
                                v_data["version_id"],
                                1 if q_data["overall_pass"] else 0,
                                json.dumps(q_data["checks"]),
                                q_data["created_at"],
                            ),
                        )

                self._sync_fts(conn, a_data["asset_uuid"])

        logger.info(
            "Reindexed vault from disk: %d assets, %d versions, %d files",
            assets_indexed,
            versions_indexed,
            files_indexed,
        )
        return {
            "assets_indexed": assets_indexed,
            "versions_indexed": versions_indexed,
            "files_indexed": files_indexed,
        }

    def delete_asset(self, asset_id: str, confirm: bool = False) -> dict[str, Any]:
        """Permanently delete an asset, its SQLite records, and its vault folder (requires confirm=True)."""
        if not confirm:
            raise Studio3DError(
                f"Refusing to delete '{asset_id}' without explicit confirmation (confirm=True)"
            )
        asset = self.get_asset(asset_id)
        asset_dir = self.storage.resolve_safe_path(Path("assets") / asset.category / asset.asset_id)

        with self.db.transaction() as conn:
            dependents = [
                r["asset_id"]
                for r in conn.execute(
                    "SELECT asset_id FROM assets WHERE derived_from_uuid = ?",
                    (asset.asset_uuid,),
                ).fetchall()
            ]
            if dependents:
                raise Studio3DError(
                    f"Cannot delete '{asset.asset_id}' because dependent assets exist: {', '.join(dependents)}"
                )

            ver_ids = [
                r["version_id"]
                for r in conn.execute(
                    "SELECT version_id FROM asset_versions WHERE asset_uuid = ?",
                    (asset.asset_uuid,),
                ).fetchall()
            ]
            for vid in ver_ids:
                conn.execute("DELETE FROM qa_reports WHERE version_id = ?", (vid,))
                conn.execute("DELETE FROM asset_files WHERE version_id = ?", (vid,))

            conn.execute("DELETE FROM project_usages WHERE asset_uuid = ?", (asset.asset_uuid,))
            conn.execute("DELETE FROM project_assets WHERE asset_uuid = ?", (asset.asset_uuid,))
            conn.execute("DELETE FROM collection_items WHERE asset_uuid = ?", (asset.asset_uuid,))
            conn.execute("DELETE FROM export_packages WHERE asset_uuid = ?", (asset.asset_uuid,))
            conn.execute("DELETE FROM materials WHERE asset_uuid = ?", (asset.asset_uuid,))
            conn.execute("DELETE FROM jobs WHERE asset_uuid = ?", (asset.asset_uuid,))
            conn.execute("DELETE FROM asset_events WHERE asset_uuid = ?", (asset.asset_uuid,))
            conn.execute("DELETE FROM asset_tags WHERE asset_uuid = ?", (asset.asset_uuid,))
            conn.execute("DELETE FROM asset_versions WHERE asset_uuid = ?", (asset.asset_uuid,))
            conn.execute("DELETE FROM assets_fts WHERE asset_id = ?", (asset.asset_id,))
            conn.execute("DELETE FROM assets WHERE asset_uuid = ?", (asset.asset_uuid,))

        removed_disk = False
        if asset_dir.exists():
            shutil.rmtree(asset_dir)
            removed_disk = True

        logger.warning("Deleted vault asset %s (%d version(s), removed_disk=%s)", asset.asset_id, len(ver_ids), removed_disk)
        return {
            "deleted_asset_id": asset.asset_id,
            "deleted_versions": len(ver_ids),
            "removed_disk": removed_disk,
        }

    # --- Central Library Add-On Extensions (Favorites, Archive, Projects, Collections, Dedup, Where-Used) ---

    def toggle_favorite(self, asset_id: str, favorite: bool = True) -> AssetRecord:
        """Mark or unmark an asset as favorite without altering versions."""
        asset = self.get_asset(asset_id)
        now = utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE assets SET is_favorite = ?, updated_at = ? WHERE asset_uuid = ?",
                (1 if favorite else 0, now, asset.asset_uuid),
            )
            self._log_event(conn, asset.asset_uuid, None, "FAVORITE_SET", {"is_favorite": favorite}, now)
        return self.get_asset(asset.asset_id)

    def archive_asset(self, asset_id: str, reason: str = "") -> AssetRecord:
        """Archive an asset without deleting history, versions, or disk files."""
        asset = self.get_asset(asset_id)
        now = utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE assets SET status = 'ARCHIVED', archived_at = ?, updated_at = ? WHERE asset_uuid = ?",
                (now, now, asset.asset_uuid),
            )
            self._log_event(conn, asset.asset_uuid, None, "ARCHIVED", {"reason": reason}, now)
        self._sync_asset_sidecar(asset.asset_id)
        return self.get_asset(asset.asset_id)

    def restore_asset(self, asset_id: str, reason: str = "") -> AssetRecord:
        """Restore an archived asset back to ACTIVE status."""
        asset = self.get_asset(asset_id)
        now = utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE assets SET status = 'ACTIVE', archived_at = NULL, updated_at = ? WHERE asset_uuid = ?",
                (now, asset.asset_uuid),
            )
            self._log_event(conn, asset.asset_uuid, None, "RESTORED", {"reason": reason}, now)
        self._sync_asset_sidecar(asset.asset_id)
        return self.get_asset(asset.asset_id)

    def ensure_project(
        self,
        name: str,
        target_engine: str = "Unity6_URP",
        description: str = "",
    ) -> dict[str, Any]:
        """Get or create a permanent PRJ-* project record."""
        clean = name.strip()
        if not clean:
            raise ValueError("Project name must not be empty")
        now = utc_now_iso()
        with self.db.transaction() as conn:
            existing = conn.execute("SELECT * FROM projects WHERE LOWER(name) = LOWER(?)", (clean,)).fetchone()
            if existing is not None:
                return dict(existing)
            last = conn.execute(
                "SELECT project_id FROM projects WHERE project_id LIKE 'PRJ-%' ORDER BY project_id DESC LIMIT 1"
            ).fetchone()
            next_seq = 1
            if last is not None:
                try:
                    next_seq = int(str(last["project_id"]).split("-")[-1]) + 1
                except ValueError:
                    next_seq = 1
            project_uuid = str(uuid.uuid4())
            project_id = f"PRJ-{next_seq:06d}"
            conn.execute(
                """
                INSERT INTO projects (project_uuid, project_id, name, target_engine, description, status, created_at)
                VALUES (?, ?, ?, ?, ?, 'ACTIVE', ?)
                """,
                (project_uuid, project_id, clean, target_engine, description.strip(), now),
            )
            row = conn.execute("SELECT * FROM projects WHERE project_uuid = ?", (project_uuid,)).fetchone()
            return dict(row)

    def list_projects(self) -> list[dict[str, Any]]:
        conn = self.db.connect()
        try:
            rows = conn.execute(
                """
                SELECT p.*, COUNT(pa.asset_uuid) AS asset_count
                FROM projects p
                LEFT JOIN project_assets pa ON pa.project_uuid = p.project_uuid
                GROUP BY p.project_uuid
                ORDER BY p.project_id ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def where_used(self, asset_id: str) -> dict[str, Any]:
        """Return every project, collection, export, and historical usage referencing an asset."""
        asset = self.get_asset(asset_id)
        conn = self.db.connect()
        try:
            projs = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT p.project_id, p.name, p.target_engine, pa.version_tag, pa.notes, pa.linked_at
                    FROM project_assets pa
                    JOIN projects p ON p.project_uuid = pa.project_uuid
                    WHERE pa.asset_uuid = ?
                    ORDER BY pa.linked_at DESC
                    """,
                    (asset.asset_uuid,),
                ).fetchall()
            ]
            cols = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT c.collection_id, c.name, ci.added_at
                    FROM collection_items ci
                    JOIN collections c ON c.collection_uuid = ci.collection_uuid
                    WHERE ci.asset_uuid = ?
                    ORDER BY c.collection_id ASC
                    """,
                    (asset.asset_uuid,),
                ).fetchall()
            ]
            exps = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT export_id, version_tag, project_name, export_target, dest_path, created_at
                    FROM export_packages
                    WHERE asset_uuid = ?
                    ORDER BY created_at DESC
                    """,
                    (asset.asset_uuid,),
                ).fetchall()
            ]
            legacy = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT version_tag, project_name, target_path, exported_at, notes
                    FROM project_usages
                    WHERE asset_uuid = ?
                    ORDER BY exported_at DESC
                    """,
                    (asset.asset_uuid,),
                ).fetchall()
            ]
            return {
                "asset_id": asset.asset_id,
                "public_ast_id": asset.public_ast_id,
                "projects": projs,
                "collections": cols,
                "exports": exps,
                "legacy_usages": legacy,
            }
        finally:
            conn.close()

    def create_collection(self, name: str, description: str = "") -> dict[str, Any]:
        clean = name.strip()
        if not clean:
            raise ValueError("Collection name must not be empty")
        now = utc_now_iso()
        with self.db.transaction() as conn:
            existing = conn.execute("SELECT * FROM collections WHERE LOWER(name) = LOWER(?)", (clean,)).fetchone()
            if existing is not None:
                return dict(existing)
            last = conn.execute(
                "SELECT collection_id FROM collections WHERE collection_id LIKE 'COL-%' ORDER BY collection_id DESC LIMIT 1"
            ).fetchone()
            next_seq = 1
            if last is not None:
                try:
                    next_seq = int(str(last["collection_id"]).split("-")[-1]) + 1
                except ValueError:
                    next_seq = 1
            collection_uuid = str(uuid.uuid4())
            collection_id = f"COL-{next_seq:06d}"
            conn.execute(
                "INSERT INTO collections (collection_uuid, collection_id, name, description, created_at) VALUES (?, ?, ?, ?, ?)",
                (collection_uuid, collection_id, clean, description.strip(), now),
            )
            return dict(conn.execute("SELECT * FROM collections WHERE collection_uuid = ?", (collection_uuid,)).fetchone())

    def add_to_collection(self, collection_id_or_name: str, asset_id: str) -> dict[str, Any]:
        asset = self.get_asset(asset_id)
        key = collection_id_or_name.strip()
        now = utc_now_iso()
        with self.db.transaction() as conn:
            col = conn.execute(
                "SELECT * FROM collections WHERE collection_id = ? OR LOWER(name) = LOWER(?)",
                (key.upper(), key),
            ).fetchone()
            if col is None:
                raise Studio3DError(f"Collection not found: {collection_id_or_name}")
            conn.execute(
                "INSERT OR IGNORE INTO collection_items (collection_uuid, asset_uuid, added_at) VALUES (?, ?, ?)",
                (col["collection_uuid"], asset.asset_uuid, now),
            )
            return {"collection_id": col["collection_id"], "asset_id": asset.asset_id}

    def list_collections(self) -> list[dict[str, Any]]:
        conn = self.db.connect()
        try:
            rows = conn.execute(
                """
                SELECT c.*, COUNT(ci.asset_uuid) AS item_count
                FROM collections c
                LEFT JOIN collection_items ci ON ci.collection_uuid = c.collection_uuid
                GROUP BY c.collection_uuid
                ORDER BY c.collection_id ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def record_export_package(
        self,
        asset_id: str,
        version_tag: str,
        project_name: str,
        export_target: str,
        dest_path: str,
    ) -> dict[str, Any]:
        asset = self.get_asset(asset_id)
        now = utc_now_iso()
        with self.db.transaction() as conn:
            last = conn.execute(
                "SELECT export_id FROM export_packages WHERE export_id LIKE 'EXP-%' ORDER BY export_id DESC LIMIT 1"
            ).fetchone()
            next_seq = 1
            if last is not None:
                try:
                    next_seq = int(str(last["export_id"]).split("-")[-1]) + 1
                except ValueError:
                    next_seq = 1
            export_uuid = str(uuid.uuid4())
            export_id = f"EXP-{next_seq:06d}"
            conn.execute(
                """
                INSERT INTO export_packages (export_uuid, export_id, asset_uuid, version_tag, project_name, export_target, dest_path, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (export_uuid, export_id, asset.asset_uuid, version_tag, project_name, export_target, dest_path, now),
            )
            return dict(conn.execute("SELECT * FROM export_packages WHERE export_uuid = ?", (export_uuid,)).fetchone())

    def find_duplicates_by_sha256(self, sha256: str) -> list[dict[str, Any]]:
        """Detect existing vault assets/versions containing an identical physical file SHA-256."""
        clean = sha256.strip().lower()
        conn = self.db.connect()
        try:
            rows = conn.execute(
                """
                SELECT a.asset_id, a.public_ast_id, a.name, av.version_tag, af.role, af.rel_path, af.size_bytes, af.sha256
                FROM asset_files af
                JOIN asset_versions av ON av.version_id = af.version_id
                JOIN assets a ON a.asset_uuid = av.asset_uuid
                WHERE af.sha256 = ?
                ORDER BY a.created_at ASC
                """,
                (clean,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def record_materials(
        self,
        asset_id: str,
        version_tag: str,
        material_details: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Persist extracted PBR material specs with permanent MAT-* IDs."""
        if not material_details:
            return []
        asset = self.get_asset(asset_id)
        now = utc_now_iso()
        inserted: list[dict[str, Any]] = []
        with self.db.transaction() as conn:
            last = conn.execute(
                "SELECT material_id FROM materials WHERE material_id LIKE 'MAT-%' ORDER BY material_id DESC LIMIT 1"
            ).fetchone()
            next_seq = 1
            if last is not None:
                try:
                    next_seq = int(str(last["material_id"]).split("-")[-1]) + 1
                except ValueError:
                    next_seq = 1
            for mat in material_details:
                mat_uuid = str(uuid.uuid4())
                mat_id = f"MAT-{next_seq:06d}"
                next_seq += 1
                conn.execute(
                    """
                    INSERT INTO materials (
                        material_uuid, material_id, asset_uuid, version_tag, name,
                        base_color_json, metallic, roughness, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        mat_uuid,
                        mat_id,
                        asset.asset_uuid,
                        version_tag,
                        str(mat.get("name", "Material")),
                        json.dumps(mat.get("base_color", [0.8, 0.8, 0.8, 1.0])),
                        float(mat.get("metallic", 0.0)),
                        float(mat.get("roughness", 0.5)),
                        now,
                    ),
                )
                inserted.append({"material_id": mat_id, "name": mat.get("name"), "version_tag": version_tag})
        return inserted

    def list_materials(self, limit: int = 100) -> list[dict[str, Any]]:
        conn = self.db.connect()
        try:
            rows = conn.execute(
                """
                SELECT m.*, a.asset_id, a.name AS asset_name
                FROM materials m
                JOIN assets a ON a.asset_uuid = m.asset_uuid
                ORDER BY m.created_at DESC, m.material_id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["base_color"] = json.loads(d.pop("base_color_json"))
                out.append(d)
            return out
        finally:
            conn.close()
