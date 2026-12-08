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


def test_blender_quadriflow_untextured_obj_passes_lod2_and_material_qa(tmp_path: Path) -> None:
    import subprocess
    cfg = load_config(overrides={"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")})
    runner = BlenderRunner(cfg)

    # Export a dense untextured OBJ (ico sphere subdivisions=4 = 5,120 tris, 0 materials)
    raw_obj = tmp_path / "dense_untextured.obj"
    subprocess.run(
        [
            str(cfg.blender_exe),
            "--background",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python-expr",
            (
                "import bpy; bpy.ops.wm.read_factory_settings(use_empty=True); "
                "bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=4, radius=0.5); "
                f"bpy.ops.wm.obj_export(filepath=r'{raw_obj}', export_materials=False)"
            ),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert raw_obj.is_file()

    out_dir = tmp_path / "qf_out"
    qf_report = runner.run_job(
        {
            "mode": "import",
            "category": "PROP",
            "subtype": "DISPLAY",
            "asset_name": "PROP-QF-TEST",
            "input_path": str(raw_obj),
            "output_dir": str(out_dir),
            "target_length_m": 0.9,
            "params": {"quad_retopo": True},
            "bake_textures": True,
            "bake_resolution": 128,
            "bake_samples": 4,
            "preview_size": 128,
            "budgets": cfg.android_budgets["prop"].model_dump(),
        },
        timeout_sec=120,
    )
    assert qf_report["material_count"] == 1
    assert qf_report["polycount"]["lod0"] <= cfg.android_budgets["prop"].lod0_max_tris
    assert qf_report["polycount"]["lod2"] <= cfg.android_budgets["prop"].lod2_max_tris
    passed, checks = validate_blender_output(qf_report, cfg)
    assert passed is True, f"Quadriflow/LOD2 QA failed: {checks}"


def test_blender_mesh_repair_rigging_animation_and_materials(tmp_path: Path) -> None:
    from studio3d.core.pipeline import ProductionPipeline
    from studio3d.generation.intake import AssetRequest

    cfg = load_config(overrides={"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")})
    pipeline = ProductionPipeline(cfg)
    res = pipeline.produce_asset(
        AssetRequest(
            category="CHAR",
            subtype="NPC",
            name="Rigged Studio Character",
            description="Town character with humanoid rig and idle cycle",
        ),
        bake_resolution=128,
        bake_samples=2,
        preview_size=128,
    )
    assert res["qa_pass"] is True
    bundle = pipeline.library.retrieve_asset(res["asset_id"], verify_checksums=True)
    roles = {f["role"] for f in bundle["files"]}
    assert "rig" in roles
    rig_file = next(Path(f["abs_path"]) for f in bundle["files"] if f["role"] == "rig")
    assert rig_file.is_file() and rig_file.stat().st_size > 200
    tex_info = bundle["version"]["texture_info_json"]
    assert tex_info["mesh_health"]["repair_applied"] is True
    assert tex_info["rig"]["rigged"] is True and tex_info["rig"]["bone_count"] >= 10
    mats = pipeline.library.list_materials()
    assert len(mats) >= 1 and mats[0]["material_id"].startswith("MAT-")
