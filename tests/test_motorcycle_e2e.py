"""Phase 6 end-to-end 18-step Motorcycle Production -> Retrieve -> Unity Package test."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from PIL import Image


def _run_cli(cfg_path: Path, *args: str) -> dict:
    proc = subprocess.run(
        [sys.executable, "-m", "studio3d.cli.main", "--config", str(cfg_path), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def test_motorcycle_18_step_production_close_reopen_export(tmp_path: Path) -> None:
    cfg_path = tmp_path / "cfg.json"
    cfg_path.write_text(
        json.dumps({"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")}),
        encoding="utf-8",
    )

    # 1. Prepare motorcycle reference images (side + front_3q)
    ref_dir = tmp_path / "refs"
    ref_dir.mkdir(parents=True, exist_ok=True)
    ref_side = ref_dir / "commuter_bike_side.png"
    ref_front = ref_dir / "commuter_bike_front3q.png"
    Image.new("RGB", (640, 480), color=(170, 30, 30)).save(ref_side)
    Image.new("RGB", (640, 480), color=(150, 25, 25)).save(ref_front)

    assert _run_cli(cfg_path, "init")["status"] == "ok"

    # 2-4. Analyze design, missing views, and method selection
    analysis = _run_cli(
        cfg_path,
        "generate", "analyze",
        "--category", "VEH",
        "--subtype", "BIKE",
        "--name", "Nellore Commuter Motorcycle",
        "--description", "Indian 110cc street commuter motorcycle for Nellore traffic",
        "--image", str(ref_side),
        "--image", str(ref_front),
        "--views", "side,front_3q",
        "--length", "2.05",
        "--tags", "motorcycle,commuter,nellore",
    )
    assert analysis["is_valid"] is True
    assert analysis["is_exact_replica"] is False
    assert set(analysis["missing_views"]) == {"rear_3q", "top_3q"}
    assert analysis["recommended_backend"] == "blender_parametric"

    # 5-15. Generate -> Blender refine -> Materials/Bake -> Pivots -> Colliders -> LODs -> QA -> Register
    produced = _run_cli(
        cfg_path,
        "generate", "produce",
        "--category", "VEH",
        "--subtype", "BIKE",
        "--name", "Nellore Commuter Motorcycle",
        "--description", "Indian 110cc street commuter motorcycle for Nellore traffic",
        "--image", str(ref_side),
        "--image", str(ref_front),
        "--views", "side,front_3q",
        "--length", "2.05",
        "--tags", "motorcycle,commuter,nellore",
        "--bake-res", "256",
        "--bake-samples", "4",
        "--preview-size", "256",
    )
    assert produced["asset_id"] == "VEH-BIKE-000001"
    assert produced["version_tag"] == "v001"
    assert produced["lifecycle_state"] == "APPROVED"
    assert produced["qa_pass"] is True
    assert produced["backend_used"] == "blender_parametric"

    # 16-17. Fresh subprocess (closed & reopened) searches & retrieves with SHA-256 verification
    found = _run_cli(cfg_path, "asset", "search", "--query", "motorcycle")
    assert found["count"] == 1
    assert found["assets"][0]["asset_id"] == "VEH-BIKE-000001"

    retrieved = _run_cli(cfg_path, "asset", "retrieve", "VEH-BIKE-000001")
    roles = {f["role"] for f in retrieved["files"]}
    assert {"ref_image", "raw_source", "report", "blend", "fbx", "glb", "lod", "collider", "texture", "preview"}.issubset(roles)

    # 18. Export Unity-ready package
    unity_dest = tmp_path / "unity_pkg"
    pkg_out = _run_cli(
        cfg_path,
        "unity", "package", "VEH-BIKE-000001",
        "--project", "NelloreExpress",
        "--dest", str(unity_dest),
    )
    assert Path(pkg_out["manifest"]).is_file()
    assert (unity_dest / "Models" / "VEH-BIKE-000001_LOD0.fbx").is_file()
    assert (unity_dest / "Models" / "VEH-BIKE-000001_LOD1.fbx").is_file()
    assert (unity_dest / "Models" / "VEH-BIKE-000001_LOD2.fbx").is_file()
    assert (unity_dest / "Models" / "VEH-BIKE-000001_colliders.fbx").is_file()
    assert (unity_dest / "Textures" / "albedo.png").is_file()
    assert (unity_dest / "Textures" / "normal.png").is_file()
    assert (unity_dest / "Textures" / "urp_mask_map.png").is_file()

    spec = json.loads((unity_dest / "unity_prefab_spec.json").read_text(encoding="utf-8"))
    assert spec["expected_hierarchy"] == [
        "Body_Frame",
        "Steering_Fork_Handlebar",
        "Wheel_Front",
        "Wheel_Rear",
    ]
    assert spec["unity_render_pipeline"] == "URP_Lit"

    # Confirm project usage is searchable
    by_proj = _run_cli(cfg_path, "asset", "search", "--project", "NelloreExpress")
    assert by_proj["count"] == 1
