"""Shared Blender 5.3 headless mesh, UV, baking, LOD, collider, and export helpers.

Runs inside Blender's bundled Python (3.13) -- standard library + bpy/bmesh/mathutils only.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

import bmesh
import bpy
from mathutils import Vector


def reset_scene() -> None:
    """Reset Blender to an empty factory scene."""
    bpy.ops.wm.read_factory_settings(use_empty=True)


def get_mesh_objects(objects: list[bpy.types.Object] | None = None) -> list[bpy.types.Object]:
    """Return all MESH objects in the provided list or the active scene."""
    pool = objects if objects is not None else list(bpy.context.scene.objects)
    return [obj for obj in pool if obj.type == "MESH"]


def import_model(filepath: str) -> list[bpy.types.Object]:
    """Import GLB, GLTF, FBX, OBJ, or safe .blend datablocks and return newly created objects."""
    ext = Path(filepath).suffix.lower()
    before = set(bpy.data.objects)
    if ext in {".glb", ".gltf"}:
        bpy.ops.import_scene.gltf(filepath=filepath)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=filepath)
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=filepath)
    elif ext == ".blend":
        # Safe datablock-only load: imports objects/meshes/materials without running embedded scripts.
        with bpy.data.libraries.load(filepath, link=False) as (data_from, data_to):
            data_to.objects = list(data_from.objects)
        for obj in data_to.objects:
            if obj is not None and obj.name not in bpy.context.scene.collection.objects:
                bpy.context.scene.collection.objects.link(obj)
    else:
        raise ValueError(f"Unsupported 3D import format: {ext}")
    return [obj for obj in bpy.data.objects if obj not in before]


def strip_studio_floor_planes(mesh_objs: list[bpy.types.Object]) -> list[bpy.types.Object]:
    """Remove oversized studio ground/backdrop slabs (e.g. 200m Studio_Ground) when real meshes exist."""
    if len(mesh_objs) <= 1:
        return mesh_objs
    kept: list[bpy.types.Object] = []
    dropped: list[bpy.types.Object] = []
    for obj in mesh_objs:
        name_l = obj.name.lower()
        corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
        xs = [p.x for p in corners]
        ys = [p.y for p in corners]
        zs = [p.z for p in corners]
        span_xy = max(max(xs) - min(xs), max(ys) - min(ys))
        height_z = max(zs) - min(zs)
        is_named_floor = "studio_ground" in name_l or "studio_floor" in name_l
        is_huge_flat_slab = span_xy >= 25.0 and height_z <= 0.35
        if is_named_floor or is_huge_flat_slab:
            dropped.append(obj)
        else:
            kept.append(obj)
    if not kept:
        return mesh_objs
    for obj in dropped:
        bpy.data.objects.remove(obj, do_unlink=True)
    return kept


def count_triangles(mesh_objs: list[bpy.types.Object]) -> int:
    """Count evaluated triangles across mesh objects."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    total = 0
    for obj in mesh_objs:
        eval_obj = obj.evaluated_get(depsgraph)
        mesh = eval_obj.to_mesh()
        mesh.calc_loop_triangles()
        total += len(mesh.loop_triangles)
        eval_obj.to_mesh_clear()
    return total


def world_bounds(mesh_objs: list[bpy.types.Object]) -> tuple[Vector, Vector]:
    """Compute combined world-space AABB (min_corner, max_corner)."""
    mins = [float("inf"), float("inf"), float("inf")]
    maxs = [float("-inf"), float("-inf"), float("-inf")]
    for obj in mesh_objs:
        for corner in obj.bound_box:
            world_pt = obj.matrix_world @ Vector(corner)
            for idx in range(3):
                mins[idx] = min(mins[idx], world_pt[idx])
                maxs[idx] = max(maxs[idx], world_pt[idx])
    if mins[0] == float("inf"):
        return Vector((0.0, 0.0, 0.0)), Vector((0.0, 0.0, 0.0))
    return Vector(mins), Vector(maxs)


def normalize_transform(
    root_obj: bpy.types.Object,
    mesh_objs: list[bpy.types.Object],
    target_length_m: float | None = None,
) -> dict[str, float]:
    """Center X/Y around origin, rest min-Z on Z=0, and optionally scale longest horizontal axis."""
    bpy.context.view_layer.update()
    b_min, b_max = world_bounds(mesh_objs)
    size = b_max - b_min

    if target_length_m is not None and target_length_m > 0:
        longest_horiz = max(size.x, size.y, 1e-4)
        scale_factor = target_length_m / longest_horiz
        root_obj.scale = root_obj.scale * scale_factor
        bpy.context.view_layer.update()
        b_min, b_max = world_bounds(mesh_objs)
        size = b_max - b_min

    center_x = (b_min.x + b_max.x) * 0.5
    center_y = (b_min.y + b_max.y) * 0.5
    shift = Vector((-center_x, -center_y, -b_min.z))
    root_obj.location = root_obj.location + shift
    bpy.context.view_layer.update()

    b_min, b_max = world_bounds(mesh_objs)
    final_size = b_max - b_min
    return {
        "width_x_m": round(float(final_size.x), 4),
        "length_y_m": round(float(final_size.y), 4),
        "height_z_m": round(float(final_size.z), 4),
        "min_z_m": round(float(b_min.z), 4),
    }


def apply_all_modifiers(obj: bpy.types.Object) -> None:
    """Apply all modifiers on a mesh object safely."""
    if obj.type != "MESH" or not obj.modifiers:
        return
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    for mod in list(obj.modifiers):
        try:
            bpy.ops.object.modifier_apply(modifier=mod.name)
        except RuntimeError:
            pass


def clean_mesh(obj: bpy.types.Object, merge_distance: float = 0.0005) -> int:
    """Merge duplicate vertices, remove degenerate faces, recalculate normals; return non-manifold edge count."""
    return int(inspect_and_repair_mesh(obj, merge_distance=merge_distance)["non_manifold_edges_after"])


def inspect_and_repair_mesh(
    obj: bpy.types.Object,
    merge_distance: float = 0.0005,
    fill_holes_max_sides: int = 8,
) -> dict[str, Any]:
    """Repair duplicates, loose verts, degenerate faces & small holes; return geometry health metrics."""
    if obj.type != "MESH":
        return {
            "non_manifold_edges_before": 0,
            "non_manifold_edges_after": 0,
            "loose_verts_removed": 0,
            "degenerate_dissolved": 0,
            "holes_filled": 0,
            "normals_recalculated": False,
        }
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    nm_before = sum(1 for edge in bm.edges if not edge.is_manifold)

    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=merge_distance)
    loose_verts = [v for v in bm.verts if not v.link_edges]
    loose_removed = len(loose_verts)
    if loose_verts:
        bmesh.ops.delete(bm, geom=loose_verts, context="VERTS")

    deg_before = sum(1 for f in bm.faces if f.calc_area() <= 1e-10)
    if deg_before > 0:
        bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=1e-6)
    deg_after = sum(1 for f in bm.faces if f.calc_area() <= 1e-10)

    holes_filled = 0
    boundary_edges = [e for e in bm.edges if e.is_boundary]
    if boundary_edges and len(boundary_edges) <= 256:
        faces_before = len(bm.faces)
        try:
            bmesh.ops.holes_fill(bm, edges=boundary_edges, sides=fill_holes_max_sides)
            holes_filled = max(0, len(bm.faces) - faces_before)
        except RuntimeError:
            holes_filled = 0

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    nm_after = sum(1 for edge in bm.edges if not edge.is_manifold)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    return {
        "non_manifold_edges_before": nm_before,
        "non_manifold_edges_after": nm_after,
        "loose_verts_removed": loose_removed,
        "degenerate_dissolved": max(0, deg_before - deg_after),
        "holes_filled": holes_filled,
        "normals_recalculated": True,
    }


def inspect_and_repair_meshes(mesh_objs: list[bpy.types.Object]) -> dict[str, Any]:
    """Run mesh inspection & automated repair across all meshes and aggregate health metrics."""
    agg = {
        "meshes_checked": 0,
        "non_manifold_edges_before": 0,
        "non_manifold_edges_after": 0,
        "loose_verts_removed": 0,
        "degenerate_dissolved": 0,
        "holes_filled": 0,
        "normals_recalculated": True,
        "repair_applied": True,
    }
    for obj in mesh_objs:
        rep = inspect_and_repair_mesh(obj)
        agg["meshes_checked"] += 1
        agg["non_manifold_edges_before"] += rep["non_manifold_edges_before"]
        agg["non_manifold_edges_after"] += rep["non_manifold_edges_after"]
        agg["loose_verts_removed"] += rep["loose_verts_removed"]
        agg["degenerate_dissolved"] += rep["degenerate_dissolved"]
        agg["holes_filled"] += rep["holes_filled"]
    return agg


def extract_material_specs(mesh_objs: list[bpy.types.Object]) -> list[dict[str, Any]]:
    """Extract Principled BSDF parameters across all materials used by meshes."""
    seen: dict[str, dict[str, Any]] = {}
    for obj in mesh_objs:
        for slot in obj.material_slots:
            mat = slot.material
            if mat is None or mat.name in seen:
                continue
            entry: dict[str, Any] = {
                "name": mat.name,
                "base_color": [0.8, 0.8, 0.8, 1.0],
                "metallic": 0.0,
                "roughness": 0.5,
            }
            if mat.use_nodes and mat.node_tree:
                bsdf = mat.node_tree.nodes.get("Principled BSDF")
                if bsdf is not None:
                    entry["base_color"] = [round(float(c), 3) for c in bsdf.inputs["Base Color"].default_value]
                    entry["metallic"] = round(float(bsdf.inputs["Metallic"].default_value), 3)
                    entry["roughness"] = round(float(bsdf.inputs["Roughness"].default_value), 3)
            seen[mat.name] = entry
    return [seen[k] for k in sorted(seen.keys())]


def quad_remesh_meshes(mesh_objs: list[bpy.types.Object], target_quads: int = 3400) -> bool:
    """Retopologize untextured meshes with Blender Quadriflow for smooth manifold quad loops."""
    remeshed_any = False
    for obj in mesh_objs:
        if obj.type != "MESH" or len(obj.data.polygons) < 40:
            continue
        _select_only([obj])
        per_obj_target = max(400, target_quads // max(1, len(mesh_objs)))
        try:
            bpy.ops.object.quadriflow_remesh(
                target_faces=per_obj_target,
                use_preserve_sharp=True,
                preserve_attributes=True,
                smooth_normals=True,
            )
            remeshed_any = True
        except Exception:
            # Skip safely on tiny open-sheet/degenerate meshes without aborting the job.
            pass
    return remeshed_any


def decimate_to_budget(mesh_objs: list[bpy.types.Object], max_tris: int) -> int:
    """Apply progressive collapse + planar dissolve decimation until under max_tris."""
    current = count_triangles(mesh_objs)
    for _ in range(3):
        if current <= max_tris or current == 0:
            break
        ratio = max(0.05, min(1.0, (max_tris * 0.90) / float(current)))
        for obj in mesh_objs:
            mod = obj.modifiers.new(name="BudgetDecimate", type="DECIMATE")
            mod.decimate_type = "COLLAPSE"
            mod.ratio = ratio
            mod.use_collapse_triangulate = True
            apply_all_modifiers(obj)
        after = count_triangles(mesh_objs)
        if after >= current:
            break
        current = after

    # Fallback planar dissolve + collapse if non-manifold edges stalled Collapse decimate
    if current > max_tris and current > 0:
        for obj in mesh_objs:
            mod_p = obj.modifiers.new(name="PlanarDecimate", type="DECIMATE")
            mod_p.decimate_type = "DISSOLVE"
            mod_p.angle_limit = math.radians(14.0)
            apply_all_modifiers(obj)
        current = count_triangles(mesh_objs)
        if current > max_tris:
            ratio = max(0.05, min(1.0, (max_tris * 0.90) / float(current)))
            for obj in mesh_objs:
                mod = obj.modifiers.new(name="BudgetDecimate2", type="DECIMATE")
                mod.decimate_type = "COLLAPSE"
                mod.ratio = ratio
                mod.use_collapse_triangulate = True
                apply_all_modifiers(obj)
            current = count_triangles(mesh_objs)
    return current


def apply_smooth_shading(mesh_objs: list[bpy.types.Object], angle_deg: float = 45.0) -> None:
    """Smooth curved triangles cleanly while keeping sharp creases crisp."""
    for obj in mesh_objs:
        if obj.type != "MESH" or not obj.data.polygons:
            continue
        _select_only([obj])
        try:
            bpy.ops.object.shade_smooth_by_angle(angle=math.radians(angle_deg))
        except RuntimeError:
            obj.data.polygons.foreach_set("use_smooth", [True] * len(obj.data.polygons))
            obj.data.update()


def unwrap_uvs(
    mesh_objs: list[bpy.types.Object],
    island_margin: float = 0.02,
    overwrite_existing: bool = True,
) -> bool:
    """Ensure every mesh has UVs using Smart UV Project (optionally keeping existing UVs)."""
    for obj in mesh_objs:
        has_uvs = len(obj.data.uv_layers) > 0
        if has_uvs and not overwrite_existing:
            continue
        if not has_uvs:
            obj.data.uv_layers.new(name="UVMap")
        bpy.ops.object.select_all(action="DESELECT")
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=island_margin)
        bpy.ops.object.mode_set(mode="OBJECT")
    return all(len(obj.data.uv_layers) > 0 for obj in mesh_objs)


def ensure_import_material(
    mesh_objs: list[bpy.types.Object],
    projection_image_path: str | None = None,
) -> None:
    """Ensure imported untextured meshes get photo-projected fur/coat or neutral clay PBR material."""
    if not mesh_objs or any(len(obj.data.materials) > 0 for obj in mesh_objs):
        return

    img_path = Path(projection_image_path) if projection_image_path else None
    if img_path and img_path.is_file():
        b_min, b_max = world_bounds(mesh_objs)
        size = b_max - b_min
        use_x = size.x >= size.y
        span = max(size.x if use_x else size.y, 1e-4)
        min_h = b_min.x if use_x else b_min.y

        pts = [obj.matrix_world @ v.co for obj in mesh_objs for v in obj.data.vertices]
        left_top = [p.z for p in pts if (p.x if use_x else p.y) < min_h + span * 0.35]
        right_top = [p.z for p in pts if (p.x if use_x else p.y) > min_h + span * 0.65]
        mesh_tall_at_min = (max(left_top) if left_top else 0.0) >= (max(right_top) if right_top else 0.0)

        loaded_img = bpy.data.images.load(str(img_path))
        img_tall_at_left = True
        meta_path = img_path.with_suffix(".json")
        if meta_path.is_file():
            import json as _json

            try:
                img_tall_at_left = bool(_json.loads(meta_path.read_text(encoding="utf-8")).get("tall_at_left", True))
            except Exception:
                img_tall_at_left = True

        flip_u = (mesh_tall_at_min != img_tall_at_left)

        for obj in mesh_objs:
            mesh = obj.data
            proj_uv = mesh.uv_layers.get("PhotoProjUV") or mesh.uv_layers.new(name="PhotoProjUV")
            bake_uv = mesh.uv_layers.get("UVMap") or mesh.uv_layers.new(name="UVMap")
            mesh.uv_layers.active = bake_uv
            for poly in mesh.polygons:
                for loop_idx in poly.loop_indices:
                    v_idx = mesh.loops[loop_idx].vertex_index
                    wp = obj.matrix_world @ mesh.vertices[v_idx].co
                    coord_h = wp.x if use_x else wp.y
                    u_norm = (coord_h - min_h) / span
                    if flip_u:
                        u_norm = 1.0 - u_norm
                    v_norm = (wp.z - b_min.z) / max(size.z, 1e-4)
                    proj_uv.data[loop_idx].uv = (max(0.0, min(1.0, u_norm)), max(0.0, min(1.0, v_norm)))

        mat = bpy.data.materials.new("PhotoProjectedMat")
        mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()
        out_node = nt.nodes.new("ShaderNodeOutputMaterial")
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.inputs["Roughness"].default_value = 0.78
        uv_node = nt.nodes.new("ShaderNodeUVMap")
        uv_node.uv_map = "PhotoProjUV"
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = loaded_img
        tex.extension = "EXTEND"
        nt.links.new(uv_node.outputs["UV"], tex.inputs["Vector"])
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        nt.links.new(bsdf.outputs["BSDF"], out_node.inputs["Surface"])
    else:
        mat = bpy.data.materials.new("ImportedClayMat")
        mat.use_nodes = True
        bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf:
            bsdf.inputs["Base Color"].default_value = (0.76, 0.76, 0.78, 1.0)
            bsdf.inputs["Roughness"].default_value = 0.60

    for obj in mesh_objs:
        obj.data.materials.clear()
        obj.data.materials.append(mat)


def normalize_import_pbr(mesh_objs: list[bpy.types.Object], category: str) -> None:
    """Fix glTF default Metallic=1.0 / Roughness=1.0 matte fallback on imported AI meshes."""
    for obj in mesh_objs:
        for mat in obj.data.materials:
            if not mat or not mat.use_nodes or not mat.node_tree:
                continue
            bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if not bsdf:
                continue
            r_in = bsdf.inputs.get("Roughness")
            m_in = bsdf.inputs.get("Metallic")
            # glTF 2.0 leaves metallicFactor=1.0, roughnessFactor=1.0 when omitted; tune unlinked scalars.
            if r_in and m_in and not r_in.is_linked and not m_in.is_linked:
                if float(r_in.default_value) >= 0.90 and float(m_in.default_value) >= 0.90:
                    if category == "VEH":
                        m_in.default_value = 0.22
                        r_in.default_value = 0.34
                        coat = bsdf.inputs.get("Coat Weight")
                        if coat:
                            coat.default_value = 0.25
                    else:
                        m_in.default_value = 0.05
                        r_in.default_value = 0.58


def create_convex_colliders(
    mesh_objs: list[bpy.types.Object],
    parent_obj: bpy.types.Object | None = None,
) -> list[bpy.types.Object]:
    """Generate simplified convex-hull collision meshes for each mesh object."""
    colliders: list[bpy.types.Object] = []
    for obj in mesh_objs:
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        if len(bm.verts) < 4:
            bm.free()
            continue
        hull = bmesh.ops.convex_hull(bm, input=bm.verts)
        geom = set(hull.get("geom", []))
        for face in list(bm.faces):
            if face not in geom:
                bm.faces.remove(face)
        for edge in list(bm.edges):
            if edge not in geom and not edge.link_faces:
                bm.edges.remove(edge)
        for vert in list(bm.verts):
            if vert not in geom and not vert.link_edges:
                bm.verts.remove(vert)

        col_mesh = bpy.data.meshes.new(f"COL_{obj.name}_Mesh")
        bm.to_mesh(col_mesh)
        bm.free()

        col_obj = bpy.data.objects.new(f"COL_{obj.name}", col_mesh)
        bpy.context.scene.collection.objects.link(col_obj)
        col_obj.matrix_world = obj.matrix_world.copy()
        if parent_obj is not None:
            col_obj.parent = parent_obj
            col_obj.matrix_parent_inverse = parent_obj.matrix_world.inverted()
        colliders.append(col_obj)
    return colliders


def _select_only(objects: list[bpy.types.Object]) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objects:
        obj.select_set(True)
    if objects:
        bpy.context.view_layer.objects.active = objects[0]


def export_fbx(objects: list[bpy.types.Object], filepath: str) -> None:
    """Export selected objects to Unity-compatible FBX (+Z forward, +Y up)."""
    Path(filepath).parent.mkdir(parents=True, exist_ok=True)
    _select_only(objects)
    bpy.ops.export_scene.fbx(
        filepath=filepath,
        use_selection=True,
        apply_scale_options="FBX_SCALE_ALL",
        axis_forward="-Z",
        axis_up="Y",
        bake_space_transform=True,
        use_mesh_modifiers=True,
        path_mode="COPY",
        embed_textures=False,
    )


def export_glb(objects: list[bpy.types.Object], filepath: str, export_animations: bool = True) -> None:
    """Export selected objects to canonical GLB (glTF 2.0)."""
    Path(filepath).parent.mkdir(parents=True, exist_ok=True)
    _select_only(objects)
    bpy.ops.export_scene.gltf(
        filepath=filepath,
        export_format="GLB",
        use_selection=True,
        export_apply=True,
        export_yup=True,
        export_animations=export_animations,
    )


def bake_pbr_atlas(
    mesh_objs: list[bpy.types.Object],
    output_dir: str,
    resolution: int = 512,
    samples: int = 16,
) -> dict[str, str]:
    """Bake Albedo, Roughness, Metallic, AO, and Normal maps via Cycles CPU onto a combined bake proxy."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if not mesh_objs:
        return {}

    # Duplicate and join into a single temporary bake proxy sharing UVs without modifying master meshes.
    copies: list[bpy.types.Object] = []
    for obj in mesh_objs:
        dup = obj.copy()
        dup.data = obj.data.copy()
        bpy.context.scene.collection.objects.link(dup)
        dup.matrix_world = obj.matrix_world.copy()
        copies.append(dup)

    _select_only(copies)
    if len(copies) > 1:
        bpy.ops.object.join()
    proxy = bpy.context.active_object
    if proxy.data.uv_layers:
        src_uv_name = proxy.data.uv_layers[0].name
        for mat in proxy.data.materials:
            if mat is None or not mat.use_nodes:
                continue
            nt = mat.node_tree
            for tex_node in list(nt.nodes):
                if tex_node.type == "TEX_IMAGE" and not tex_node.inputs["Vector"].is_linked:
                    uv_in = nt.nodes.new("ShaderNodeUVMap")
                    uv_in.uv_map = src_uv_name
                    nt.links.new(uv_in.outputs["UV"], tex_node.inputs["Vector"])
        bake_uv = proxy.data.uv_layers.get("Studio3DBakeUV") or proxy.data.uv_layers.new(name="Studio3DBakeUV")
        proxy.data.uv_layers.active = bake_uv
    unwrap_uvs([proxy], island_margin=0.015, overwrite_existing=True)

    scene = bpy.context.scene
    prev_engine = scene.render.engine
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.render.bake.margin = 4

    # Ensure each material on proxy has an image target node; store originals for cleanup.
    if not proxy.data.materials:
        mat = bpy.data.materials.new("DefaultBakeMat")
        mat.use_nodes = True
        proxy.data.materials.append(mat)

    bake_nodes: list[tuple[bpy.types.NodeTree, bpy.types.Node]] = []
    for mat in proxy.data.materials:
        if mat is None:
            continue
        mat.use_nodes = True
        nt = mat.node_tree
        node = nt.nodes.new("ShaderNodeTexImage")
        node.name = "__Studio3DBakeTarget"
        nt.nodes.active = node
        bake_nodes.append((nt, node))

    saved_paths: dict[str, str] = {}
    passes = [
        ("albedo", "DIFFUSE", "sRGB", "albedo.png"),
        ("roughness", "ROUGHNESS", "Non-Color", "roughness.png"),
        ("normal", "NORMAL", "Non-Color", "normal.png"),
        ("ao", "AO", "Non-Color", "ao.png"),
    ]

    for key, bake_type, colorspace, fname in passes:
        img = bpy.data.images.new(f"Bake_{key}", width=resolution, height=resolution, alpha=False)
        img.colorspace_settings.name = colorspace
        for nt, node in bake_nodes:
            node.image = img
            nt.nodes.active = node
            node.select = True

        scene.cycles.bake_type = bake_type
        if bake_type == "DIFFUSE":
            scene.render.bake.use_pass_direct = False
            scene.render.bake.use_pass_indirect = False
            scene.render.bake.use_pass_color = True
        bpy.ops.object.bake(type=bake_type)

        out_path = str((out_dir / fname).resolve())
        img.filepath_raw = out_path
        img.file_format = "PNG"
        img.save()
        saved_paths[key] = out_path
        bpy.data.images.remove(img)

    # Bake Metallic channel via EMIT pass by temporarily feeding Metallic scalar into Emission Color.
    metal_img = bpy.data.images.new("Bake_metallic", width=resolution, height=resolution, alpha=False)
    metal_img.colorspace_settings.name = "Non-Color"
    saved_links: list[tuple[bpy.types.NodeTree, bpy.types.Node, Any]] = []
    for mat in proxy.data.materials:
        if mat is None:
            continue
        nt = mat.node_tree
        bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is None:
            continue
        m_val = float(bsdf.inputs["Metallic"].default_value)
        orig_color = tuple(bsdf.inputs["Emission Color"].default_value)
        orig_strength = float(bsdf.inputs["Emission Strength"].default_value)
        saved_links.append((nt, bsdf, (orig_color, orig_strength)))
        bsdf.inputs["Emission Color"].default_value = (m_val, m_val, m_val, 1.0)
        bsdf.inputs["Emission Strength"].default_value = 1.0

    for nt, node in bake_nodes:
        node.image = metal_img
        nt.nodes.active = node
        node.select = True
    scene.cycles.bake_type = "EMIT"
    bpy.ops.object.bake(type="EMIT")
    metal_path = str((out_dir / "metallic.png").resolve())
    metal_img.filepath_raw = metal_path
    metal_img.file_format = "PNG"
    metal_img.save()
    saved_paths["metallic"] = metal_path
    bpy.data.images.remove(metal_img)

    # Restore emission settings & remove temporary proxy object.
    for _, bsdf, (orig_color, orig_strength) in saved_links:
        bsdf.inputs["Emission Color"].default_value = orig_color
        bsdf.inputs["Emission Strength"].default_value = orig_strength

    bpy.data.objects.remove(proxy, do_unlink=True)
    scene.render.engine = prev_engine
    return saved_paths


def render_turnaround_previews(
    mesh_objs: list[bpy.types.Object],
    output_dir: str,
    res_x: int = 512,
    res_y: int = 512,
) -> list[str]:
    """Render 4 turnaround preview PNGs (front_3q, side, rear_3q, top_3q) with EEVEE."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if not mesh_objs:
        return []

    b_min, b_max = world_bounds(mesh_objs)
    center = (b_min + b_max) * 0.5
    radius = max((b_max - b_min).length * 0.5, 0.5)
    dist = radius * 2.7

    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = res_x
    scene.render.resolution_y = res_y
    scene.render.film_transparent = False

    # Soft neutral studio world & 3-point lighting.
    world = bpy.data.worlds.new("StudioWorld")
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.16, 0.18, 0.21, 1.0)
        bg.inputs["Strength"].default_value = 0.9
    scene.world = world

    temp_objects: list[bpy.types.Object] = []
    sun_data = bpy.data.lights.new("KeySun", type="SUN")
    sun_data.energy = 2.8
    sun = bpy.data.objects.new("KeySun", sun_data)
    sun.rotation_euler = (math.radians(48), math.radians(15), math.radians(38))
    scene.collection.objects.link(sun)
    temp_objects.append(sun)

    fill_data = bpy.data.lights.new("FillArea", type="AREA")
    fill_data.energy = 120.0
    fill_data.size = 4.0
    fill = bpy.data.objects.new("FillArea", fill_data)
    fill.location = center + Vector((-dist, -dist * 0.5, dist * 0.8))
    scene.collection.objects.link(fill)
    temp_objects.append(fill)

    cam_data = bpy.data.cameras.new("PreviewCam")
    cam_data.lens = 45.0
    cam = bpy.data.objects.new("PreviewCam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    temp_objects.append(cam)

    angles = [
        ("preview_front_3q.png", Vector((0.75, -0.85, 0.45))),
        ("preview_side.png", Vector((1.0, 0.0, 0.12))),
        ("preview_rear_3q.png", Vector((-0.75, 0.85, 0.45))),
        ("preview_top_3q.png", Vector((0.55, -0.55, 0.95))),
    ]
    rendered: list[str] = []
    for fname, direction in angles:
        cam.location = center + direction.normalized() * dist
        aim = (center - cam.location).to_track_quat("-Z", "Y")
        cam.rotation_euler = aim.to_euler()
        out_path = str((out_dir / fname).resolve())
        scene.render.filepath = out_path
        bpy.ops.render.render(write_still=True)
        rendered.append(out_path)

    for obj in temp_objects:
        bpy.data.objects.remove(obj, do_unlink=True)
    return rendered
