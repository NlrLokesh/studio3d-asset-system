"""Headless Blender 5.3 production pipeline worker.

Usage:
    blender.exe --background --factory-startup --python pipeline_worker.py -- <job_spec.json>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import bpy

# Allow sibling imports inside scripts/ when Blender executes this file directly.
SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import builders  # noqa: E402
import common  # noqa: E402
import rigging  # noqa: E402


def _parse_job_spec() -> dict[str, Any]:
    argv = sys.argv
    if "--" not in argv:
        raise RuntimeError("Expected '-- <job_spec.json>' argument")
    spec_path = Path(argv[argv.index("--") + 1])
    return json.loads(spec_path.read_text(encoding="utf-8"))


def run_pipeline(spec: dict[str, Any]) -> dict[str, Any]:
    common.reset_scene()

    mode = spec.get("mode", "parametric")
    category = spec.get("category", "VEH").upper()
    subtype = spec.get("subtype", "BIKE").upper()
    asset_name = spec.get("asset_name", f"{category}_{subtype}")
    out_dir = Path(spec["output_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)

    wheel_pivots: dict[str, list[float]] = {}
    if mode == "parametric":
        key = f"{category}:{subtype}"
        builder_fn = builders.BUILDERS.get(key) or builders.BUILDERS.get(f"{category}:DEFAULT") or builders.build_generic_prop
        built = builder_fn(spec.get("params") or {})
        root_obj = built["root"]
        mesh_objs = built["meshes"]
        wheel_pivots = built.get("wheel_pivots", {})
    elif mode == "import":
        input_path = spec["input_path"]
        imported = common.import_model(input_path)
        mesh_objs = common.strip_studio_floor_planes(common.get_mesh_objects(imported))
        if not mesh_objs:
            raise RuntimeError(f"No mesh objects found in imported file: {input_path}")
        root_obj = bpy.data.objects.new(f"{asset_name}_Root", None)
        bpy.context.scene.collection.objects.link(root_obj)
        imported_set = set(imported)
        for obj in imported:
            try:
                _ = obj.name
            except ReferenceError:
                continue
            if obj is not root_obj and (obj.parent is None or obj.parent not in imported_set):
                obj.parent = root_obj
    else:
        raise ValueError(f"Unsupported pipeline mode: {mode}")

    # Apply procedural/Geometry Nodes modifiers before cleaning & exporting.
    for obj in mesh_objs:
        common.apply_all_modifiers(obj)

    mesh_health = common.inspect_and_repair_meshes(mesh_objs)
    non_manifold_edges = int(mesh_health["non_manifold_edges_after"])
    target_length = spec.get("target_length_m")
    dimensions = common.normalize_transform(root_obj, mesh_objs, target_length_m=target_length)

    budgets = spec.get("budgets") or {}
    lod0_max = int(budgets.get("lod0_max_tris", 8000))
    lod1_max = int(budgets.get("lod1_max_tris", 3500))
    lod2_max = int(budgets.get("lod2_max_tris", 1200))

    spec_params = spec.get("params") or {}
    preserve_ready = bool(spec.get("preserve_ready_asset", False))
    if mode == "import" and not preserve_ready and spec_params.get("quad_retopo", True):
        if not any(len(o.data.materials) > 0 for o in mesh_objs):
            common.quad_remesh_meshes(mesh_objs, target_quads=max(600, (lod0_max // 2) - 200))

    lod0_tris = common.count_triangles(mesh_objs) if preserve_ready else common.decimate_to_budget(mesh_objs, lod0_max)
    if mode == "import" and not preserve_ready:
        common.apply_smooth_shading(mesh_objs, angle_deg=45.0)
        common.ensure_import_material(mesh_objs, spec.get("projection_image_path"))
        common.normalize_import_pbr(mesh_objs, category)
    uv_ok = True if preserve_ready else common.unwrap_uvs(mesh_objs, overwrite_existing=(mode != "import"))

    material_details = common.extract_material_specs(mesh_objs)

    rig_summary: dict[str, Any] = {"rigged": False, "bone_count": 0, "actions": [], "rigged_glb": None}
    if spec.get("generate_rig", category in {"CHAR", "ANIM"}):
        rig_summary = rigging.build_and_attach_rig(
            mesh_objs=mesh_objs,
            category=category,
            subtype=subtype,
            output_dir=out_dir,
            asset_name=asset_name,
        )

    # Save master .blend
    blend_dir = out_dir / "blend"
    blend_dir.mkdir(parents=True, exist_ok=True)
    blend_path = str((blend_dir / f"{asset_name}.blend").resolve())
    bpy.ops.wm.save_as_mainfile(filepath=blend_path)

    # Export canonical GLB + Unity FBX (LOD0)
    exports_dir = out_dir / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    export_objs = [root_obj, *mesh_objs]
    fbx_path = str((exports_dir / f"{asset_name}.fbx").resolve())
    glb_path = str((exports_dir / f"{asset_name}.glb").resolve())
    common.export_fbx(export_objs, fbx_path)
    common.export_glb(export_objs, glb_path)

    # Bake PBR texture maps if requested
    textures_dir = out_dir / "textures"
    baked_textures: dict[str, str] = {}
    if spec.get("bake_textures", True):
        tex_res = int(spec.get("bake_resolution", 512))
        tex_samples = int(spec.get("bake_samples", 12))
        baked_textures = common.bake_pbr_atlas(
            mesh_objs,
            str(textures_dir),
            resolution=tex_res,
            samples=tex_samples,
        )

    # Generate convex colliders
    collider_paths: list[str] = []
    if spec.get("generate_colliders", True):
        colliders_dir = out_dir / "colliders"
        colliders_dir.mkdir(parents=True, exist_ok=True)
        cols = common.create_convex_colliders(mesh_objs)
        if cols:
            col_fbx = str((colliders_dir / f"{asset_name}_colliders.fbx").resolve())
            common.export_fbx(cols, col_fbx)
            collider_paths.append(col_fbx)
            for c in cols:
                bpy.data.objects.remove(c, do_unlink=True)

    # Render turnaround previews (before progressive LOD decimation mutates LOD0)
    previews: list[str] = []
    if spec.get("render_previews", True):
        previews = common.render_turnaround_previews(
            mesh_objs,
            str(out_dir / "previews"),
            res_x=int(spec.get("preview_size", 512)),
            res_y=int(spec.get("preview_size", 512)),
        )

    # Generate LOD1 and LOD2 progressively on the scene meshes
    lod_paths: dict[str, str] = {"LOD0": fbx_path}
    lod1_tris = lod0_tris
    lod2_tris = lod0_tris
    if spec.get("generate_lods", True):
        lods_dir = out_dir / "lods"
        lods_dir.mkdir(parents=True, exist_ok=True)
        lod1_tris = common.decimate_to_budget(mesh_objs, lod1_max)
        lod1_fbx = str((lods_dir / f"{asset_name}_LOD1.fbx").resolve())
        common.export_fbx(export_objs, lod1_fbx)
        lod_paths["LOD1"] = lod1_fbx

        lod2_tris = common.decimate_to_budget(mesh_objs, lod2_max)
        lod2_fbx = str((lods_dir / f"{asset_name}_LOD2.fbx").resolve())
        common.export_fbx(export_objs, lod2_fbx)
        lod_paths["LOD2"] = lod2_fbx

    material_names = sorted(
        {
            slot.material.name
            for obj in mesh_objs
            for slot in obj.material_slots
            if slot.material is not None
        }
    )

    report = {
        "status": "ok",
        "blender_version": bpy.app.version_string,
        "mode": mode,
        "category": category,
        "subtype": subtype,
        "asset_name": asset_name,
        "dimensions_m": dimensions,
        "part_names": [obj.name for obj in mesh_objs],
        "wheel_pivots": wheel_pivots,
        "polycount": {
            "lod0": lod0_tris,
            "lod1": lod1_tris,
            "lod2": lod2_tris,
        },
        "material_count": len(material_names),
        "materials": material_names,
        "material_details": material_details,
        "uv_unwrapped": uv_ok,
        "non_manifold_edges": non_manifold_edges,
        "mesh_health": mesh_health,
        "rig": rig_summary,
        "files": {
            "blend": blend_path,
            "fbx": fbx_path,
            "glb": glb_path,
            "rig": rig_summary.get("rigged_glb"),
            "lods": lod_paths,
            "colliders": collider_paths,
            "textures": baked_textures,
            "previews": previews,
        },
    }

    report_path = out_dir / "blender_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    spec = _parse_job_spec()
    report = run_pipeline(spec)
    print("STUDIO3D_BLENDER_REPORT_START")
    print(json.dumps(report))
    print("STUDIO3D_BLENDER_REPORT_END")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
