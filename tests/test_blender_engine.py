"""Real headless Blender 5.3 integration tests for Phase 4."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from studio3d.blender_engine.runner import BlenderRunner
from studio3d.blender_engine.textures import pack_urp_mask_map
from studio3d.core.config import load_config
from studio3d.qa.validators import validate_blender_output


def test_urp_mask_map_channel_packing(tmp_path: Path) -> None:
    metal = tmp_path / "m.png"
    ao = tmp_path / "ao.png"
    rough = tmp_path / "r.png"
    out = tmp_path / "mask.png"

    Image.new("L", (64, 64), color=200).save(metal)
    Image.new("L", (64, 64), color=180).save(ao)
    Image.new("L", (64, 64), color=55).save(rough)  # Smoothness should be 255 - 55 = 200

    pack_urp_mask_map(metal, ao, rough, out, max_size=32)
    with Image.open(out) as packed:
        assert packed.size == (32, 32)
        assert packed.mode == "RGBA"
        r, g, b, a = packed.getpixel((0, 0))
        assert r == 200
        assert g == 180
        assert b == 0
        assert a == 200


def test_blender_parametric_motorcycle_full_pipeline_and_qa(tmp_path: Path) -> None:
    cfg = load_config(overrides={"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")})
    runner = BlenderRunner(cfg)

    out_dir = tmp_path / "bike_out"
    report = runner.run_job(
        {
            "mode": "parametric",
            "category": "VEH",
            "subtype": "BIKE",
            "asset_name": "VEH-BIKE-TEST",
            "output_dir": str(out_dir),
            "target_length_m": 2.05,
            "bake_textures": True,
            "bake_resolution": 256,
            "bake_samples": 4,
            "preview_size": 256,
            "render_previews": True,
            "generate_lods": True,
            "generate_colliders": True,
            "budgets": cfg.android_budgets["vehicle"].model_dump(),
        },
        timeout_sec=180,
    )

    assert report["status"] == "ok"
    assert set(report["part_names"]) == {
        "Body_Frame",
        "Steering_Fork_Handlebar",
        "Wheel_Front",
        "Wheel_Rear",
    }
    assert "Wheel_Front" in report["wheel_pivots"]
    assert "Wheel_Rear" in report["wheel_pivots"]
    assert Path(report["files"]["textures"]["urp_mask_map"]).is_file()
    assert len(report["files"]["previews"]) == 4

    passed, checks = validate_blender_output(report, cfg)
    assert passed is True, f"QA failed: {checks}"


def test_blender_import_glb_and_batch_processing(tmp_path: Path) -> None:
    cfg = load_config(overrides={"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")})
    runner = BlenderRunner(cfg)

    # First generate a GLB via PROP:DEFAULT, then re-import it via mode="import"
    prop_out = tmp_path / "prop_out"
    import_out = tmp_path / "import_out"

    batch_specs = [
        {
            "mode": "parametric",
            "category": "PROP",
            "subtype": "CRATE",
            "asset_name": "PROP-CRATE-TEST",
            "output_dir": str(prop_out),
            "bake_textures": True,
            "bake_resolution": 128,
            "bake_samples": 4,
            "preview_size": 128,
            "budgets": cfg.android_budgets["prop"].model_dump(),
        }
    ]
    res1 = runner.run_batch(batch_specs, timeout_sec=120)
    assert len(res1) == 1 and res1[0]["status"] == "ok"
    glb_src = res1[0]["report"]["files"]["glb"]

    imported_report = runner.run_job(
        {
            "mode": "import",
            "category": "PROP",
            "subtype": "IMPORTED",
            "asset_name": "PROP-IMPORT-TEST",
            "input_path": glb_src,
            "output_dir": str(import_out),
            "target_length_m": 1.2,
            "bake_textures": True,
            "bake_resolution": 128,
            "bake_samples": 4,
            "preview_size": 128,
            "budgets": cfg.android_budgets["prop"].model_dump(),
        },
        timeout_sec=120,
    )
    assert imported_report["status"] == "ok"
    assert abs(imported_report["dimensions_m"]["min_z_m"]) <= 0.02
    passed, checks = validate_blender_output(imported_report, cfg)
    assert passed is True, f"Imported QA failed: {checks}"
