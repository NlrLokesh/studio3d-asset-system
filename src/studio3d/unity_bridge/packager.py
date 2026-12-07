"""Exports verified vault assets into Unity 6 URP-ready import packages."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Optional

from studio3d.core.checksums import compute_sha256
from studio3d.core.exceptions import Studio3DError
from studio3d.core.logging_setup import get_logger
from studio3d.core.models import LifecycleState, utc_now_iso
from studio3d.qa.validators import expected_unity_hierarchy
from studio3d.registry.asset_library import AssetLibrary
from studio3d.registry.storage import VaultStorage

logger = get_logger("unity_bridge.packager")


class UnityPackageExporter:
    """Packages an approved vault asset into a clean Unity 6 URP folder bundle."""

    def __init__(self, library: AssetLibrary) -> None:
        self.library = library

    def export_unity_package(
        self,
        asset_id: str,
        dest_dir: Path,
        project_name: str = "NelloreExpress",
        version_tag: Optional[str] = None,
    ) -> Path:
        """Export LOD0/1/2 FBXs, colliders, URP textures, and prefab spec JSON."""
        bundle = self.library.retrieve_asset(asset_id, version_tag=version_tag, verify_checksums=True)
        ver = bundle["version"]
        asset = bundle["asset"]
        if LifecycleState(ver["lifecycle_state"]) != LifecycleState.APPROVED:
            raise Studio3DError(
                f"Cannot package {asset_id} {ver['version_tag']}: must be APPROVED (got {ver['lifecycle_state']})"
            )

        out_root = Path(dest_dir)
        models_dir = out_root / "Models"
        textures_dir = out_root / "Textures"
        reports_dir = out_root / "Metadata"
        for d in (models_dir, textures_dir, reports_dir):
            d.mkdir(parents=True, exist_ok=True)

        copied_files: list[dict[str, Any]] = []

        def _copy_as(src: Path, dst: Path, kind: str) -> None:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied_files.append(
                {
                    "kind": kind,
                    "rel_path": dst.relative_to(out_root).as_posix(),
                    "sha256": compute_sha256(dst),
                    "size_bytes": dst.stat().st_size,
                }
            )

        for entry in bundle["files"]:
            src = Path(entry["abs_path"])
            role = entry["role"]
            name = src.name
            if role == "fbx":
                _copy_as(src, models_dir / f"{asset['asset_id']}_LOD0.fbx", "model_lod0")
            elif role == "lod" and src.suffix.lower() == ".fbx":
                _copy_as(src, models_dir / name, "model_lod")
            elif role == "collider":
                _copy_as(src, models_dir / name, "collider")
            elif role == "texture":
                if name in {"albedo.png", "normal.png", "urp_mask_map.png", "ao.png", "roughness.png", "metallic.png"}:
                    _copy_as(src, textures_dir / name, "urp_texture")

        # Pull intake analysis & blender report if present in version dir for full provenance.
        version_dir = Path(bundle["version_dir"])
        qa_report_path = version_dir / "qa_report.json"
        if qa_report_path.is_file():
            _copy_as(qa_report_path, reports_dir / "qa_report.json", "qa_report")

        prefab_spec = {
            "asset_id": asset["asset_id"],
            "asset_uuid": asset["asset_uuid"],
            "version_tag": ver["version_tag"],
            "category": asset["category"],
            "subtype": asset["subtype"],
            "target_platform": ver["target_platform"],
            "unity_render_pipeline": "URP_Lit",
            "coordinate_system": {
                "forward": "+Z",
                "up": "+Y",
                "scale": "1 unit = 1 meter",
                "dimensions_m": ver.get("dimensions_json"),
            },
            "expected_hierarchy": expected_unity_hierarchy(asset["category"], asset["subtype"]),
            "urp_material_mapping": {
                "base_map": "Textures/albedo.png",
                "mask_map": "Textures/urp_mask_map.png",
                "normal_map": "Textures/normal.png",
                "android_compression": "ASTC_6x6",
            },
            "polycount": {
                "lod0": ver.get("polycount_lod0"),
                "lod1": ver.get("polycount_lod1"),
                "lod2": ver.get("polycount_lod2"),
            },
            "generated_at": utc_now_iso(),
        }
        prefab_spec_path = out_root / "unity_prefab_spec.json"
        VaultStorage.write_json_atomic(prefab_spec_path, prefab_spec)

        manifest_path = out_root / "unity_package_manifest.json"
        VaultStorage.write_json_atomic(
            manifest_path,
            {
                "asset_id": asset["asset_id"],
                "asset_uuid": asset["asset_uuid"],
                "version_tag": ver["version_tag"],
                "project_name": project_name,
                "exported_at": utc_now_iso(),
                "prefab_spec": "unity_prefab_spec.json",
                "files": copied_files,
            },
        )

        self.library.record_project_usage(
            asset_id=asset["asset_id"],
            version_tag=ver["version_tag"],
            project_name=project_name,
            target_path=str(out_root),
            notes="Unity 6 URP package exported",
        )
        logger.info("Exported Unity 6 URP package for %s %s -> %s", asset["asset_id"], ver["version_tag"], out_root)
        return manifest_path
