"""Comprehensive tests for Phase 3 Permanent 3D Asset Library."""

from __future__ import annotations

import json
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from studio3d.core.exceptions import (
    AssetNotFoundError,
    ChecksumMismatchError,
    ImmutableVersionError,
    Studio3DError,
)
from studio3d.core.models import LifecycleState
from studio3d.registry.asset_library import AssetLibrary
from studio3d.registry.database import DatabaseManager
from studio3d.registry.storage import VaultStorage


def _make_library(tmp_path: Path) -> tuple[AssetLibrary, VaultStorage, DatabaseManager]:
    storage = VaultStorage(tmp_path / "vault")
    storage.initialize_vault()
    db = DatabaseManager(storage.db_path)
    db.initialize()
    return AssetLibrary(storage, db), storage, db


def _seed_sample_files(src_dir: Path) -> list[dict[str, str]]:
    src_dir.mkdir(parents=True, exist_ok=True)
    files = {
        "ref_image": ("front_ref.png", b"PNG-FAKE-REF"),
        "blend": ("bike.blend", b"BLENDER-FILE-DATA"),
        "fbx": ("bike.fbx", b"FBX-EXPORT-DATA"),
        "glb": ("bike.glb", b"GLB-EXPORT-DATA"),
        "texture": ("albedo.png", b"ALBEDO-TEXTURE"),
        "preview": ("turnaround_01.png", b"PREVIEW-PNG"),
    }
    specs: list[dict[str, str]] = []
    for role, (fname, data) in files.items():
        p = src_dir / fname
        p.write_bytes(data)
        specs.append({"role": role, "src_path": str(p)})
    return specs


def test_unique_ids_across_categories_and_uuid_permanence(tmp_path: Path) -> None:
    lib, storage, _ = _make_library(tmp_path)
    bike1 = lib.create_asset("VEH", "BIKE", "Commuter Motorcycle", tags=["motorcycle", "two-wheeler"])
    bike2 = lib.create_asset("VEH", "BIKE", "Scooter 125cc", tags=["scooter"])
    car1 = lib.create_asset("VEH", "CAR", "Sedan Taxi")
    bus1 = lib.create_asset("VEH", "BUS", "RTC City Bus")
    house1 = lib.create_asset("BLD", "HOUSE", "Nellore Row House")
    road1 = lib.create_asset("ENV", "ROAD", "Two Lane Asphalt Road")
    chair1 = lib.create_asset("PROP", "CHAIR", "Plastic Cafe Chair")

    assert bike1.asset_id == "VEH-BIKE-000001"
    assert bike2.asset_id == "VEH-BIKE-000002"
    assert car1.asset_id == "VEH-CAR-000001"
    assert bus1.asset_id == "VEH-BUS-000001"
    assert house1.asset_id == "BLD-HOUSE-000001"
    assert road1.asset_id == "ENV-ROAD-000001"
    assert chair1.asset_id == "PROP-CHAIR-000001"
    uuid.UUID(bike1.asset_uuid)

    specs = _seed_sample_files(tmp_path / "inputs")
    v1 = lib.commit_version(
        asset_id=bike1.asset_id,
        generation_method="blender_parametric",
        source_license="Custom-Original",
        blender_version="5.3.0",
        dimensions_json={"x_m": 0.78, "y_m": 1.12, "z_m": 2.05},
        polycount_lod0=6400,
        polycount_lod1=2800,
        polycount_lod2=950,
        files=specs,
        change_notes="Initial motorcycle build",
    )
    assert v1.version_tag == "v001"
    assert v1.asset_uuid == bike1.asset_uuid

    asset_sidecar = VaultStorage.read_json(storage.assets_dir / "VEH" / "VEH-BIKE-000001" / "asset.json")
    assert asset_sidecar["asset_uuid"] == bike1.asset_uuid
    assert asset_sidecar["current_version"] == "v001"


def test_version_immutability_qa_gate_and_rollback(tmp_path: Path) -> None:
    lib, storage, _ = _make_library(tmp_path)
    bike = lib.create_asset("VEH", "BIKE", "Nellore Commuter Bike", tags=["nellore", "bike"])
    specs_v1 = _seed_sample_files(tmp_path / "v1_src")

    lib.commit_version(
        asset_id=bike.asset_id,
        generation_method="blender_parametric",
        source_license="Custom-Original",
        files=specs_v1,
        change_notes="v1 base",
    )

    # Cannot overwrite existing v001
    with pytest.raises(ImmutableVersionError):
        lib.commit_version(
            asset_id=bike.asset_id,
            generation_method="blender_parametric",
            source_license="Custom-Original",
            files=specs_v1,
            explicit_version_tag="v001",
        )

    # Cannot approve without QA report
    with pytest.raises(Studio3DError):
        lib.approve_version(bike.asset_id, "v001")

    # Record failed QA -> cannot approve; then pass -> approve
    lib.record_qa_report(bike.asset_id, "v001", False, {"lod0_tris": 15000})
    with pytest.raises(Studio3DError):
        lib.approve_version(bike.asset_id, "v001")

    lib.record_qa_report(bike.asset_id, "v001", True, {"lod0_tris": 6200})
    approved_v1 = lib.approve_version(bike.asset_id, "v001")
    assert approved_v1.lifecycle_state == LifecycleState.APPROVED

    # Cannot re-run QA against an already approved version
    with pytest.raises(ImmutableVersionError):
        lib.record_qa_report(bike.asset_id, "v001", False, {"tamper": True})

    # Commit v002 and approve it
    specs_v2 = _seed_sample_files(tmp_path / "v2_src")
    v2 = lib.commit_version(
        asset_id=bike.asset_id,
        generation_method="hybrid",
        ai_model_name="TRELLIS.2",
        ai_model_version="4B",
        source_license="MIT",
        files=specs_v2,
        change_notes="Refined fuel tank & headlamp",
    )
    assert v2.version_tag == "v002"
    lib.record_qa_report(bike.asset_id, "v002", True, {"lod0_tris": 6100})
    lib.approve_version(bike.asset_id, "v002")

    # Rollback to v001 preserves v002 files on disk & logs ROLLBACK
    rolled = lib.rollback_version(bike.asset_id, "v001", reason="Prefer v001 silhouette")
    assert rolled.approved_version == "v001"
    assert (storage.assets_dir / "VEH" / bike.asset_id / "v002" / "exports" / "bike.fbx").is_file()
    history_types = [e["event_type"] for e in lib.get_history(bike.asset_id)]
    assert "ROLLBACK" in history_types


def test_variation_lineage_search_and_multi_project_reuse(tmp_path: Path) -> None:
    lib, _, _ = _make_library(tmp_path)
    master = lib.create_asset(
        "VEH",
        "BIKE",
        "Standard Commuter Bike",
        description="110cc Indian street motorcycle",
        tags=["commuter", "traffic"],
    )
    specs = _seed_sample_files(tmp_path / "master_src")
    lib.commit_version(master.asset_id, "blender_parametric", "Custom-Original", specs)
    lib.record_qa_report(master.asset_id, "v001", True, {"ok": True})
    lib.approve_version(master.asset_id, "v001")

    # Create independent variation (police bike) without altering master
    variant = lib.create_variation(
        master.asset_id,
        name="Nellore Police Motorcycle",
        description="Police patrol variant with siren and decals",
        tags=["police", "patrol"],
    )
    assert variant.asset_id == "VEH-BIKE-000002"
    assert variant.derived_from_uuid == master.asset_uuid
    assert variant.derived_from_ver == "v001"
    assert lib.get_asset(master.asset_id).approved_version == "v001"

    # Export master into two independent projects
    exp1 = lib.export_version_files(master.asset_id, tmp_path / "proj_nellore", project_name="NelloreExpress")
    exp2 = lib.export_version_files(master.asset_id, tmp_path / "proj_highway", project_name="HighwayRunner")
    assert exp1.is_file() and exp2.is_file()

    # Search by ID, keyword (FTS5), category, project, version, and lifecycle state
    assert [a.asset_id for a in lib.search_assets(asset_id=master.asset_id)] == [master.asset_id]
    assert [a.asset_id for a in lib.search_assets(query="commuter")] == [master.asset_id]
    assert [a.asset_id for a in lib.search_assets(query="police")] == [variant.asset_id]
    assert [a.asset_id for a in lib.search_assets(project="NelloreExpress")] == [master.asset_id]
    assert [a.asset_id for a in lib.search_assets(project="HighwayRunner")] == [master.asset_id]
    assert [a.asset_id for a in lib.search_assets(category="VEH", version="v001", lifecycle_state=LifecycleState.APPROVED)] == [master.asset_id]


def test_checksum_tamper_detection_on_retrieve(tmp_path: Path) -> None:
    lib, storage, _ = _make_library(tmp_path)
    bike = lib.create_asset("VEH", "BIKE", "Integrity Check Bike")
    specs = _seed_sample_files(tmp_path / "tamper_src")
    lib.commit_version(bike.asset_id, "blender_parametric", "Custom-Original", specs)

    bundle = lib.retrieve_asset(bike.asset_id, "v001", verify_checksums=True)
    assert len(bundle["files"]) == len(specs)

    # Tamper with stored FBX
    stored_fbx = storage.assets_dir / "VEH" / bike.asset_id / "v001" / "exports" / "bike.fbx"
    stored_fbx.write_bytes(b"CORRUPTED")
    with pytest.raises(ChecksumMismatchError):
        lib.retrieve_asset(bike.asset_id, "v001", verify_checksums=True)

    # Unknown asset fails cleanly
    with pytest.raises(AssetNotFoundError):
        lib.retrieve_asset("VEH-BIKE-999999")


def test_save_close_reopen_search_and_reuse_across_subprocesses(tmp_path: Path) -> None:
    cfg_path = tmp_path / "studio_cfg.json"
    cfg_path.write_text(
        json.dumps({"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")}),
        encoding="utf-8",
    )
    specs = _seed_sample_files(tmp_path / "cli_src")
    fbx_path = next(s["src_path"] for s in specs if s["role"] == "fbx")
    blend_path = next(s["src_path"] for s in specs if s["role"] == "blend")

    def run_cli(*cli_args: str) -> dict:
        proc = subprocess.run(
            [sys.executable, "-m", "studio3d.cli.main", "--config", str(cfg_path), *cli_args],
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(proc.stdout)

    # Session 1: init, create, commit, QA, approve, then process exits
    assert run_cli("init")["status"] == "ok"
    created = run_cli(
        "asset", "create",
        "--category", "VEH",
        "--subtype", "BIKE",
        "--name", "Pulsar Style Motorcycle",
        "--description", "Sport commuter motorcycle for Nellore traffic",
        "--tags", "motorcycle,sports,nellore",
    )
    asset_id = created["asset_id"]
    assert asset_id == "VEH-BIKE-000001"

    committed = run_cli(
        "asset", "commit", asset_id,
        "--method", "blender_parametric",
        "--license", "Custom-Original",
        "--file", f"fbx={fbx_path}",
        "--file", f"blend={blend_path}",
    )
    assert committed["version_tag"] == "v001"
    assert run_cli("asset", "qa", asset_id, "v001", "--pass")["passed"] is True
    assert run_cli("asset", "approve", asset_id, "v001")["lifecycle_state"] == "APPROVED"

    # Session 2 (fresh Python process): search, retrieve with SHA-256 verify, export for reuse
    found = run_cli("asset", "search", "--query", "motorcycle")
    assert found["count"] == 1
    assert found["assets"][0]["asset_id"] == asset_id

    retrieved = run_cli("asset", "retrieve", asset_id)
    assert retrieved["version"]["version_tag"] == "v001"
    assert len(retrieved["files"]) == 2

    export_dest = tmp_path / "reused_export"
    exported = run_cli(
        "asset", "export", asset_id,
        "--dest", str(export_dest),
        "--project", "NelloreExpress",
    )
    assert Path(exported["export_manifest"]).is_file()
    assert (export_dest / "exports" / "bike.fbx").is_file()


def test_delete_asset_requires_confirm_and_cleans_db_and_disk(tmp_path: Path) -> None:
    lib, storage, _ = _make_library(tmp_path)
    draft = lib.create_asset("ANIM", "DOMESTIC", "Accidental Test Draft", tags=["test"])
    specs = _seed_sample_files(tmp_path / "del_src")
    lib.commit_version(draft.asset_id, "blender_parametric", "Custom-Original", specs)
    lib.record_qa_report(draft.asset_id, "v001", True, {"ok": True})
    lib.approve_version(draft.asset_id, "v001")
    lib.export_version_files(draft.asset_id, tmp_path / "exp_del", project_name="TestProj")

    asset_dir = storage.assets_dir / "ANIM" / draft.asset_id
    assert asset_dir.is_dir()

    # Must refuse without confirm=True
    with pytest.raises(Studio3DError, match="confirm=True"):
        lib.delete_asset(draft.asset_id, confirm=False)
    assert asset_dir.is_dir()

    # Confirmation deletes DB rows, FTS index, and on-disk folder cleanly
    summary = lib.delete_asset(draft.asset_id, confirm=True)
    assert summary["deleted_asset_id"] == draft.asset_id
    assert summary["deleted_versions"] == 1
    assert summary["removed_disk"] is True
    assert not asset_dir.exists()
    assert lib.search_assets(asset_id=draft.asset_id, status=None) == []
    assert lib.audit_vault()["healthy"] is True
