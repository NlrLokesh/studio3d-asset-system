"""Tests for Phase 7 Unity Integration Bridge (non-destructive staging)."""

from __future__ import annotations

import json
from pathlib import Path

from studio3d.core.config import load_config
from studio3d.core.pipeline import ProductionPipeline
from studio3d.generation.intake import AssetRequest
from studio3d.unity_bridge.integrator import UnityIntegrator


def test_unity_integrator_stages_isolated_files_without_touching_existing_game(tmp_path: Path) -> None:
    cfg = load_config(overrides={"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")})
    pipeline = ProductionPipeline(cfg)

    res = pipeline.produce_asset(
        AssetRequest(
            category="VEH",
            subtype="BIKE",
            name="Test Unity Bike",
            description="Commuter bike for Unity staging test",
            target_length_m=2.05,
        ),
        bake_resolution=128,
        bake_samples=4,
        preview_size=128,
    )
    asset_id = res["asset_id"]

    # Create mock NelloreGame layout with existing protected files
    fake_unity = tmp_path / "MockNelloreGame"
    (fake_unity / "Assets" / "_Project" / "Prefabs" / "Vehicles").mkdir(parents=True)
    (fake_unity / "ProjectSettings").mkdir(parents=True)
    protected_prefab = fake_unity / "Assets" / "_Project" / "Prefabs" / "Vehicles" / "PF_Motorbike.prefab"
    protected_prefab.write_text("ORIGINAL-PF-MOTORBIKE", encoding="utf-8")

    integrator = UnityIntegrator(cfg, pipeline.library)
    staged = integrator.stage_isolated_integration(asset_id, unity_project_path=fake_unity)

    assert staged["import_dir"].is_dir()
    assert (staged["import_dir"] / "Models" / f"{asset_id}_LOD0.fbx").is_file()
    assert (staged["import_dir"] / "Textures" / "urp_mask_map.png").is_file()
    assert staged["editor_script"].is_file()
    cs_text = staged["editor_script"].read_text(encoding="utf-8")
    assert f'private const string AssetId = "{asset_id}";' in cs_text
    assert "Studio3D_VehicleSandbox.unity" in cs_text

    # Existing protected game asset remains completely untouched
    assert protected_prefab.read_text(encoding="utf-8") == "ORIGINAL-PF-MOTORBIKE"
    manifest = json.loads(staged["manifest_path"].read_text(encoding="utf-8"))
    assert manifest["asset_id"] == asset_id
