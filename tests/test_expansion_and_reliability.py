"""Phase 9 tests: Multi-category Blender 5.3 builders, QA budgets, Vault Audit & Disk Reindex."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from studio3d.blender_engine.runner import BlenderRunner
from studio3d.core.config import load_config
from studio3d.core.pipeline import ProductionPipeline
from studio3d.generation.intake import AssetRequest
from studio3d.qa.validators import CATEGORY_TO_BUDGET_KEY, validate_blender_output
from studio3d.registry.asset_library import AssetLibrary
from studio3d.registry.database import DatabaseManager
from studio3d.registry.storage import VaultStorage
from studio3d.unity_bridge.packager import UnityPackageExporter


@pytest.mark.parametrize(
    "category,subtype,expected_parts",
    [
        ("VEH", "SCOOTER", {"Body_Frame", "Steering_Fork_Handlebar", "Wheel_Front", "Wheel_Rear"}),
        ("VEH", "AUTO", {"Body_Frame", "Steering_Fork_Handlebar", "Wheel_Front", "Wheel_Rear_L", "Wheel_Rear_R"}),
        ("VEH", "CAR", {"Body_Frame", "Wheel_FL", "Wheel_FR", "Wheel_RL", "Wheel_RR"}),
        ("VEH", "BUS", {"Body_Frame", "Wheel_FL", "Wheel_FR", "Wheel_RL", "Wheel_RR"}),
        ("VEH", "TRUCK", {"Body_Frame", "Wheel_FL", "Wheel_FR", "Wheel_RL", "Wheel_RR"}),
        ("VEH", "TRAIN", {"Body_Frame", "Wheel_FL", "Wheel_FR", "Wheel_RL", "Wheel_RR"}),
        ("BLD", "HOUSE", {"House_Structure"}),
        ("ENV", "ROAD", {"Road_Segment"}),
        ("ENV", "TREE", {"Tree_Mesh"}),
        ("PROP", "CHAIR", {"Chair_Mesh"}),
        ("CHAR", "NPC", {"NPC_Body"}),
        ("ANIM", "WILD", {"Animal_Body"}),
    ],
)
def test_all_categories_blender_build_and_qa(
    tmp_path: Path,
    category: str,
    subtype: str,
    expected_parts: set[str],
) -> None:
    cfg = load_config(overrides={"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")})
    runner = BlenderRunner(cfg)
    budget_key = CATEGORY_TO_BUDGET_KEY[category]
    budget = cfg.android_budgets[budget_key]

    report = runner.run_job(
        {
            "mode": "parametric",
            "category": category,
            "subtype": subtype,
            "asset_name": f"{category}-{subtype}-TEST",
            "output_dir": str(tmp_path / f"out_{category}_{subtype}"),
            "bake_textures": True,
            "bake_resolution": 128,
            "bake_samples": 2,
            "preview_size": 128,
            "render_previews": True,
            "generate_lods": True,
            "generate_colliders": True,
            "budgets": budget.model_dump(),
        },
        timeout_sec=180,
    )
    assert report["status"] == "ok"
    assert expected_parts.issubset(set(report["part_names"]))
    passed, checks = validate_blender_output(report, cfg)
    assert passed is True, f"{category}:{subtype} QA failed: {checks}"


def test_vault_audit_and_disk_reindex_disaster_recovery(tmp_path: Path) -> None:
    vault_root = tmp_path / "vault"
    cfg = load_config(overrides={"vault_root": str(vault_root), "log_dir": str(tmp_path / "logs")})
    pipeline = ProductionPipeline(cfg)

    auto_res = pipeline.produce_asset(
        AssetRequest(
            category="VEH",
            subtype="AUTO",
            name="Nellore Yellow Auto Rickshaw",
            description="Classic 3-wheeler passenger auto",
            tags=["auto", "rickshaw", "nellore"],
        ),
        bake_resolution=128,
        bake_samples=2,
        preview_size=128,
    )
    assert auto_res["asset_id"] == "VEH-AUTO-000001"
    assert auto_res["qa_pass"] is True

    house_res = pipeline.produce_asset(
        AssetRequest(
            category="BLD",
            subtype="HOUSE",
            name="Nellore Street House",
            description="Single story street shopfront",
            tags=["building", "house"],
        ),
        bake_resolution=128,
        bake_samples=2,
        preview_size=128,
    )
    assert house_res["asset_id"] == "BLD-HOUSE-000001"
    assert house_res["qa_pass"] is True

    # Unity prefab spec accurately reflects 3-wheeler hierarchy
    pkg_manifest = UnityPackageExporter(pipeline.library).export_unity_package(
        "VEH-AUTO-000001", tmp_path / "auto_pkg", project_name="NelloreExpress"
    )
    spec = json.loads((pkg_manifest.parent / "unity_prefab_spec.json").read_text(encoding="utf-8"))
    assert "Wheel_Rear_L" in spec["expected_hierarchy"]
    assert "Wheel_Rear_R" in spec["expected_hierarchy"]

    # Audit passes cleanly before tampering
    audit_ok = pipeline.library.audit_vault()
    assert audit_ok["healthy"] is True
    assert audit_ok["versions_checked"] == 2
    assert audit_ok["corrupted_or_missing"] == []

    # Simulate total SQLite DB loss -> delete SQLite files -> rebuild purely from disk JSON sidecars
    storage = VaultStorage(vault_root)
    for db_file in storage.db_path.parent.glob("asset_library.sqlite*"):
        db_file.unlink()

    fresh_db = DatabaseManager(storage.db_path)
    fresh_db.initialize()
    fresh_lib = AssetLibrary(storage, fresh_db)
    reindexed = fresh_lib.reindex_from_vault()
    assert reindexed["assets_indexed"] == 2
    assert reindexed["versions_indexed"] == 2
    assert reindexed["files_indexed"] > 10

    # FTS5 search & SHA-256 retrieve work identically after DB rebuild
    assert [a.asset_id for a in fresh_lib.search_assets(query="rickshaw")] == ["VEH-AUTO-000001"]
    assert [a.asset_id for a in fresh_lib.search_assets(query="house")] == ["BLD-HOUSE-000001"]
    assert fresh_lib.audit_vault()["healthy"] is True

    # Tamper with one file on disk -> audit_vault catches it cleanly
    bundle = fresh_lib.retrieve_asset("VEH-AUTO-000001")
    fbx_file = next(Path(f["abs_path"]) for f in bundle["files"] if f["role"] == "fbx")
    fbx_file.write_bytes(b"TAMPERED-BYTES")
    audit_fail = fresh_lib.audit_vault()
    assert audit_fail["healthy"] is False
    assert len(audit_fail["corrupted_or_missing"]) == 1
    assert audit_fail["corrupted_or_missing"][0]["asset_id"] == "VEH-AUTO-000001"
