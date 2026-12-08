"""Procedural & Geometry Nodes 3D asset builders for Blender 5.3 across all categories.

All builders follow Studio3D conventions:
  - Forward: -Y (exports to +Z in Unity FBX), Up: +Z (exports to +Y in Unity FBX)
  - Ground contact at Z = 0.0
  - Mobile-friendly material count (<= 3-4) & Android polygon budgets
  - Vehicles export separated wheel meshes with exact axle-center origins
"""

from __future__ import annotations

import math
from typing import Any

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector


def _make_pbr_material(
    name: str,
    base_color: tuple[float, float, float, float],
    metallic: float = 0.0,
    roughness: float = 0.5,
    emission_color: tuple[float, float, float, float] | None = None,
    emission_strength: float = 0.0,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = base_color
        bsdf.inputs["Metallic"].default_value = metallic
        bsdf.inputs["Roughness"].default_value = roughness
        if emission_color is not None and emission_strength > 0:
            bsdf.inputs["Emission Color"].default_value = emission_color
            bsdf.inputs["Emission Strength"].default_value = emission_strength
    return mat


def _link_to_parent(obj: bpy.types.Object, parent: bpy.types.Object) -> None:
    bpy.context.scene.collection.objects.link(obj)
    obj.parent = parent


def _add_smooth_gn(obj: bpy.types.Object) -> None:
    """Attach a reusable Geometry Nodes SetShadeSmooth modifier."""
    mod = obj.modifiers.new(name="StudioGN_Smooth", type="NODES")
    group = bpy.data.node_groups.new(f"GN_{obj.name}", "GeometryNodeTree")
    group.interface.new_socket(name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    group.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")

    n_in = group.nodes.new("NodeGroupInput")
    n_smooth = group.nodes.new("GeometryNodeSetShadeSmooth")
    n_smooth.inputs["Shade Smooth"].default_value = True
    n_out = group.nodes.new("NodeGroupOutput")

    group.links.new(n_in.outputs["Geometry"], n_smooth.inputs["Geometry"])
    group.links.new(n_smooth.outputs["Geometry"], n_out.inputs["Geometry"])
    mod.node_group = group


def _add_box_to_bm(
    bm: bmesh.types.BMesh,
    center: tuple[float, float, float],
    size: tuple[float, float, float],
    rot_euler: tuple[float, float, float] = (0.0, 0.0, 0.0),
    mat_idx: int = 0,
) -> None:
    before = set(bm.faces)
    mat_rot = Euler(rot_euler, "XYZ").to_matrix().to_4x4()
    mat_scale = Matrix.Diagonal((size[0], size[1], size[2], 1.0))
    mat_trans = Matrix.Translation(center)
    bmesh.ops.create_cube(bm, size=1.0, matrix=mat_trans @ mat_rot @ mat_scale)
    for face in bm.faces:
        if face not in before:
            face.material_index = mat_idx


def _add_cyl_to_bm(
    bm: bmesh.types.BMesh,
    p1: Vector,
    p2: Vector,
    radius1: float,
    radius2: float | None = None,
    segments: int = 12,
    mat_idx: int = 0,
) -> None:
    if radius2 is None:
        radius2 = radius1
    diff = p2 - p1
    length = diff.length
    if length < 1e-5:
        return
    mid = (p1 + p2) * 0.5
    rot = diff.normalized().to_track_quat("Z", "Y").to_matrix().to_4x4()
    xform = Matrix.Translation(mid) @ rot
    before = set(bm.faces)
    bmesh.ops.create_cone(
        bm,
        cap_ends=True,
        cap_tris=False,
        segments=segments,
        radius1=radius1,
        radius2=radius2,
        depth=length,
        matrix=xform,
    )
    for face in bm.faces:
        if face not in before:
            face.material_index = mat_idx


def _add_icosphere_to_bm(
    bm: bmesh.types.BMesh,
    center: tuple[float, float, float],
    radius: float,
    subdivisions: int = 2,
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
    mat_idx: int = 0,
) -> None:
    before = set(bm.faces)
    xform = Matrix.Translation(center) @ Matrix.Diagonal((scale[0], scale[1], scale[2], 1.0))
    bmesh.ops.create_icosphere(bm, subdivisions=subdivisions, radius=radius, matrix=xform)
    for face in bm.faces:
        if face not in before:
            face.material_index = mat_idx


def _finalize_mesh_obj(
    name: str,
    bm: bmesh.types.BMesh,
    materials: list[bpy.types.Material],
    parent: bpy.types.Object,
    location: Vector = Vector((0.0, 0.0, 0.0)),
    smooth: bool = True,
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    obj.location = location
    for mat in materials:
        obj.data.materials.append(mat)
    if smooth:
        _add_smooth_gn(obj)
    _link_to_parent(obj, parent)
    return obj


def _build_wheel_mesh(
    name: str,
    outer_radius: float,
    tire_width: float,
    rim_radius: float,
    spokes: int,
    mat_rubber: bpy.types.Material,
    mat_metal: bpy.types.Material,
    open_spokes: bool = False,
) -> bpy.types.Object:
    """Create a wheel centered at (0,0,0) rotating around local X axis."""
    bm = bmesh.new()
    ring_segs = 20
    tube_segs = 8
    minor_r = (outer_radius - rim_radius) * 0.5
    major_r = rim_radius + minor_r

    rings: list[list[bmesh.types.BMVert]] = []
    for i in range(ring_segs):
        theta = (2.0 * math.pi * i) / ring_segs
        cy = math.cos(theta) * major_r
        cz = math.sin(theta) * major_r
        radial = Vector((0.0, math.cos(theta), math.sin(theta)))
        ring: list[bmesh.types.BMVert] = []
        for j in range(tube_segs):
            phi = (2.0 * math.pi * j) / tube_segs
            offset = Vector((math.cos(phi) * (tire_width * 0.5), 0.0, 0.0)) + radial * (
                math.sin(phi) * minor_r
            )
            ring.append(bm.verts.new(Vector((0.0, cy, cz)) + offset))
        rings.append(ring)

    for i in range(ring_segs):
        next_i = (i + 1) % ring_segs
        for j in range(tube_segs):
            next_j = (j + 1) % tube_segs
            face = bm.faces.new(
                (rings[i][j], rings[next_i][j], rings[next_i][next_j], rings[i][next_j])
            )
            face.material_index = 0

    if open_spokes:
        # Inner rim lip ring + hub only so wire spokes remain see-through
        for i in range(ring_segs):
            a0 = (2.0 * math.pi * i) / ring_segs
            a1 = (2.0 * math.pi * ((i + 1) % ring_segs)) / ring_segs
            p0 = Vector((0.0, math.cos(a0) * rim_radius * 0.94, math.sin(a0) * rim_radius * 0.94))
            p1 = Vector((0.0, math.cos(a1) * rim_radius * 0.94, math.sin(a1) * rim_radius * 0.94))
            _add_cyl_to_bm(bm, p0, p1, radius1=0.016, segments=6, mat_idx=1)
    else:
        _add_cyl_to_bm(
            bm,
            Vector((-tire_width * 0.36, 0.0, 0.0)),
            Vector((tire_width * 0.36, 0.0, 0.0)),
            radius1=rim_radius * 0.96,
            segments=18,
            mat_idx=1,
        )
    _add_cyl_to_bm(
        bm,
        Vector((-tire_width * 0.45, 0.0, 0.0)),
        Vector((tire_width * 0.45, 0.0, 0.0)),
        radius1=max(0.035, rim_radius * 0.25),
        segments=10,
        mat_idx=1,
    )
    for s in range(spokes):
        ang = (2.0 * math.pi * s) / spokes
        p_outer = Vector((0.0, math.cos(ang) * rim_radius * 0.92, math.sin(ang) * rim_radius * 0.92))
        _add_cyl_to_bm(bm, Vector((0.0, 0.0, 0.0)), p_outer, radius1=0.014, segments=6, mat_idx=1)

    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(mat_rubber)
    obj.data.materials.append(mat_metal)
    _add_smooth_gn(obj)
    return obj


# ---------------------------------------------------------------------------
# 1. VEHICLES: Motorcycles, Scooters, Auto-Rickshaws, Cars, Buses, Trucks
# ---------------------------------------------------------------------------


def _build_classic_cruiser(cfg: dict[str, Any]) -> dict[str, Any]:
    """Build a detailed classic cruiser motorcycle (e.g., Royal Enfield Bullet 350 silhouette)."""
    paint_rgba = tuple(cfg.get("paint_color", [0.035, 0.035, 0.04, 1.0]))
    wheel_r = float(cfg.get("wheel_radius_m", 0.315))
    wheelbase = float(cfg.get("wheelbase_m", 1.39))
    front_y = -wheelbase * 0.5
    rear_y = wheelbase * 0.5

    root = bpy.data.objects.new("Motorcycle_Root", None)
    bpy.context.scene.collection.objects.link(root)

    # 4 materials matching Android vehicle budget (max_materials=4)
    mat_paint = _make_pbr_material("Paint_Body", paint_rgba, metallic=0.45, roughness=0.22)
    mat_trim = _make_pbr_material("Metal_Rubber_Trim", (0.09, 0.09, 0.10, 1.0), metallic=0.35, roughness=0.62)
    mat_chrome = _make_pbr_material("Chrome_Gold_Trim", (0.76, 0.66, 0.42, 1.0), metallic=0.88, roughness=0.24)
    mat_glass = _make_pbr_material(
        "Glass_Lights",
        (0.95, 0.97, 1.0, 1.0),
        metallic=0.05,
        roughness=0.10,
        emission_color=(1.0, 0.96, 0.88, 1.0),
        emission_strength=1.6,
    )

    bm_body = bmesh.new()
    # Cradle chassis tubes
    _add_cyl_to_bm(bm_body, Vector((0, rear_y - 0.12, 0.61)), Vector((0, front_y + 0.22, 0.82)), 0.028, 0.028, 10, mat_idx=1)
    _add_cyl_to_bm(bm_body, Vector((0, front_y + 0.22, 0.82)), Vector((0, -0.22, 0.32)), 0.025, 0.025, 8, mat_idx=1)
    _add_cyl_to_bm(bm_body, Vector((0, -0.22, 0.32)), Vector((0, 0.14, 0.32)), 0.025, 0.025, 8, mat_idx=1)
    # 349cc air-cooled finned vertical cylinder + crankcases
    _add_cyl_to_bm(bm_body, Vector((-0.09, -0.05, 0.35)), Vector((0.09, -0.05, 0.35)), 0.115, 0.115, 14, mat_idx=1)
    _add_cyl_to_bm(bm_body, Vector((-0.11, 0.08, 0.34)), Vector((0.11, 0.08, 0.34)), 0.095, 0.095, 14, mat_idx=2)
    _add_cyl_to_bm(bm_body, Vector((0.0, -0.06, 0.41)), Vector((0.0, -0.09, 0.62)), 0.072, 0.068, 12, mat_idx=1)
    for k in range(6):
        z_fin = 0.45 + k * 0.026
        _add_cyl_to_bm(bm_body, Vector((0.0, -0.06 - k * 0.004, z_fin)), Vector((0.0, -0.06 - k * 0.004, z_fin + 0.010)), 0.096, 0.096, 12, mat_idx=2)
    # Exhaust header + horizontal peashooter silencer
    _add_cyl_to_bm(bm_body, Vector((0.08, -0.14, 0.47)), Vector((0.16, -0.22, 0.25)), 0.024, 0.024, 10, mat_idx=1)
    _add_cyl_to_bm(bm_body, Vector((0.16, -0.22, 0.25)), Vector((0.17, 0.18, 0.25)), 0.024, 0.026, 10, mat_idx=1)
    _add_cyl_to_bm(bm_body, Vector((0.17, 0.18, 0.25)), Vector((0.18, rear_y + 0.16, 0.27)), 0.044, 0.052, 12, mat_idx=2)
    _add_cyl_to_bm(bm_body, Vector((0.18, rear_y + 0.16, 0.27)), Vector((0.18, rear_y + 0.27, 0.275)), 0.052, 0.028, 12, mat_idx=2)
    # Swingarm & dual angled rear coil shocks
    for side in (-0.115, 0.115):
        _add_cyl_to_bm(bm_body, Vector((side, 0.10, 0.34)), Vector((side, rear_y, wheel_r)), 0.022, 0.020, 8, mat_idx=1)
        _add_cyl_to_bm(bm_body, Vector((side, rear_y - 0.04, wheel_r + 0.04)), Vector((side, rear_y - 0.20, 0.67)), 0.026, 0.022, 10, mat_idx=2)
    # Teardrop contoured cruiser fuel tank (seamless sculpted sphere profile) + gold emblem stripes
    before_tank = set(bm_body.faces)
    mat_tank = (
        Matrix.Translation((0.0, -0.23, 0.84))
        @ Euler((math.radians(-10), 0.0, 0.0), "XYZ").to_matrix().to_4x4()
        @ Matrix.Diagonal((0.155, 0.235, 0.125, 1.0))
    )
    bmesh.ops.create_uvsphere(bm_body, u_segments=16, v_segments=10, radius=1.0, matrix=mat_tank)
    for f in bm_body.faces:
        if f not in before_tank:
            f.material_index = 0
    for side in (-0.150, 0.150):
        _add_box_to_bm(bm_body, (side, -0.24, 0.84), (0.012, 0.22, 0.022), rot_euler=(math.radians(-10), 0, 0), mat_idx=2)
    # Side tool box covers + Bullet badge
    for side in (-0.115, 0.115):
        _add_box_to_bm(bm_body, (side, 0.16, 0.64), (0.04, 0.26, 0.18), mat_idx=0)
        _add_box_to_bm(bm_body, (side * 1.12, 0.16, 0.65), (0.01, 0.14, 0.04), mat_idx=2)
    # Ribbed leather bench saddle & rear chrome grab rail
    for s_idx in range(5):
        y_seg = 0.08 + s_idx * 0.11
        z_seg = 0.75 + (0.03 if s_idx >= 3 else 0.0)
        _add_box_to_bm(bm_body, (0.0, y_seg, z_seg), (0.25, 0.105, 0.095), mat_idx=1)
    _add_cyl_to_bm(bm_body, Vector((-0.12, 0.56, 0.79)), Vector((-0.12, rear_y + 0.02, 0.83)), 0.014, 0.014, 8, mat_idx=2)
    _add_cyl_to_bm(bm_body, Vector((0.12, 0.56, 0.79)), Vector((0.12, rear_y + 0.02, 0.83)), 0.014, 0.014, 8, mat_idx=2)
    _add_cyl_to_bm(bm_body, Vector((-0.12, rear_y + 0.02, 0.83)), Vector((0.12, rear_y + 0.02, 0.83)), 0.014, 0.014, 8, mat_idx=2)
    # Vintage deep rear fender & classic round tail light
    _add_box_to_bm(bm_body, (0.0, rear_y + 0.02, wheel_r + 0.38), (0.19, 0.36, 0.06), rot_euler=(math.radians(14), 0, 0), mat_idx=0)
    _add_box_to_bm(bm_body, (0.0, rear_y + 0.23, wheel_r + 0.25), (0.16, 0.06, 0.22), rot_euler=(math.radians(-26), 0, 0), mat_idx=0)
    _add_cyl_to_bm(bm_body, Vector((0.0, rear_y + 0.22, wheel_r + 0.33)), Vector((0.0, rear_y + 0.27, wheel_r + 0.33)), 0.038, 0.035, 12, mat_idx=3)
    body_obj = _finalize_mesh_obj("Body_Frame", bm_body, [mat_paint, mat_trim, mat_chrome, mat_glass], root)

    steer_pivot = Vector((0.0, front_y + 0.22, 0.82))
    bm_fork = bmesh.new()
    axle_local = Vector((0.0, front_y, wheel_r)) - steer_pivot
    for side in (-0.095, 0.095):
        _add_cyl_to_bm(bm_fork, Vector((side, 0.0, 0.09)), axle_local + Vector((side, 0.0, 0.0)), 0.024, 0.020, 10, mat_idx=2)
        # Accordion fork gaiters
        _add_cyl_to_bm(bm_fork, Vector((side, -0.02, -0.10)), Vector((side, -0.07, -0.28)), 0.034, 0.034, 10, mat_idx=1)
    # Deep classic front mudguard
    _add_box_to_bm(bm_fork, (0.0, axle_local.y - 0.01, axle_local.z + wheel_r + 0.05), (0.155, 0.42, 0.055), rot_euler=(math.radians(-12), 0, 0), mat_idx=0)
    # Classic round headlamp nacelle + chrome bezel + DRL LED face
    _add_cyl_to_bm(bm_fork, Vector((0.0, -0.04, 0.07)), Vector((0.0, -0.17, 0.07)), 0.092, 0.095, 16, mat_idx=0)
    _add_cyl_to_bm(bm_fork, Vector((0.0, -0.17, 0.07)), Vector((0.0, -0.195, 0.07)), 0.095, 0.088, 16, mat_idx=2)
    _add_cyl_to_bm(bm_fork, Vector((0.0, -0.19, 0.07)), Vector((0.0, -0.205, 0.07)), 0.078, 0.074, 16, mat_idx=3)
    # Analog twin speedometer pod + wide swept cruiser bars & round mirrors
    _add_cyl_to_bm(bm_fork, Vector((0.0, -0.03, 0.19)), Vector((0.0, -0.03, 0.24)), 0.055, 0.052, 14, mat_idx=2)
    _add_cyl_to_bm(bm_fork, Vector((-0.36, 0.05, 0.22)), Vector((0.36, 0.05, 0.22)), 0.017, 0.017, 10, mat_idx=2)
    for side in (-0.33, 0.33):
        _add_cyl_to_bm(bm_fork, Vector((side * 0.85, 0.05, 0.22)), Vector((side * 1.15, 0.08, 0.22)), 0.023, 0.023, 10, mat_idx=1)
        _add_cyl_to_bm(bm_fork, Vector((side * 0.78, 0.05, 0.23)), Vector((side * 0.90, 0.03, 0.39)), 0.008, 0.008, 6, mat_idx=2)
        _add_cyl_to_bm(bm_fork, Vector((side * 0.90, 0.04, 0.42)), Vector((side * 0.90, 0.00, 0.42)), 0.048, 0.048, 14, mat_idx=1)
    fork_obj = _finalize_mesh_obj("Steering_Fork_Handlebar", bm_fork, [mat_paint, mat_trim, mat_chrome, mat_glass], root, location=steer_pivot)

    wheel_front = _build_wheel_mesh("Wheel_Front", wheel_r, 0.11, wheel_r * 0.68, 16, mat_trim, mat_chrome, open_spokes=True)
    wheel_front.location = Vector((0.0, front_y, wheel_r))
    _link_to_parent(wheel_front, fork_obj)
    wheel_front.matrix_parent_inverse = Matrix.Translation(-steer_pivot)

    wheel_rear = _build_wheel_mesh("Wheel_Rear", wheel_r * 1.01, 0.135, wheel_r * 0.68, 16, mat_trim, mat_chrome, open_spokes=True)
    wheel_rear.location = Vector((0.0, rear_y, wheel_r * 1.01))
    _link_to_parent(wheel_rear, root)

    return {
        "root": root,
        "meshes": [body_obj, fork_obj, wheel_front, wheel_rear],
        "wheel_pivots": {
            "Wheel_Front": [round(v, 4) for v in wheel_front.matrix_world.translation],
            "Wheel_Rear": [round(v, 4) for v in wheel_rear.matrix_world.translation],
        },
        "steering_pivot": [round(v, 4) for v in steer_pivot],
    }


def build_motorcycle_commuter(params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a multi-part commuter or classic cruiser motorcycle with wheel & steering pivots."""
    cfg = params or {}
    req_text = str(cfg.get("_request_text", "")).lower()
    style = str(cfg.get("style", "")).lower()
    if style in {"classic_cruiser", "bullet", "cruiser"} or any(
        kw in req_text for kw in ("bullet", "enfield", "classic", "cruiser", "350")
    ):
        return _build_classic_cruiser(cfg)
    paint_rgba = tuple(cfg.get("paint_color", [0.72, 0.06, 0.05, 1.0]))
    wheel_r = float(cfg.get("wheel_radius_m", 0.305))
    wheelbase = float(cfg.get("wheelbase_m", 1.32))
    front_y = -wheelbase * 0.5
    rear_y = wheelbase * 0.5

    root = bpy.data.objects.new("Motorcycle_Root", None)
    bpy.context.scene.collection.objects.link(root)

    mat_paint = _make_pbr_material("Paint_Body", paint_rgba, metallic=0.35, roughness=0.28)
    mat_trim = _make_pbr_material("Metal_Rubber_Trim", (0.12, 0.12, 0.13, 1.0), metallic=0.45, roughness=0.55)
    mat_glass = _make_pbr_material(
        "Glass_Lights",
        (0.92, 0.95, 1.0, 1.0),
        metallic=0.05,
        roughness=0.12,
        emission_color=(1.0, 0.96, 0.85, 1.0),
        emission_strength=1.5,
    )

    bm_body = bmesh.new()
    _add_cyl_to_bm(bm_body, Vector((0, rear_y - 0.1, 0.62)), Vector((0, front_y + 0.18, 0.82)), 0.032, 0.032, 10, mat_idx=1)
    _add_cyl_to_bm(bm_body, Vector((0, front_y + 0.18, 0.82)), Vector((0, -0.10, 0.34)), 0.026, 0.026, 8, mat_idx=1)
    _add_box_to_bm(bm_body, (0.0, -0.03, 0.42), (0.26, 0.34, 0.28), mat_idx=1)
    _add_cyl_to_bm(bm_body, Vector((0.0, -0.05, 0.44)), Vector((0.0, -0.11, 0.64)), 0.085, 0.075, 12, mat_idx=1)
    _add_cyl_to_bm(bm_body, Vector((0.14, -0.10, 0.32)), Vector((0.17, 0.15, 0.23)), 0.025, 0.025, 8, mat_idx=1)
    _add_cyl_to_bm(bm_body, Vector((0.17, 0.15, 0.23)), Vector((0.18, rear_y + 0.18, 0.34)), 0.048, 0.042, 10, mat_idx=1)
    for side in (-0.11, 0.11):
        _add_cyl_to_bm(bm_body, Vector((side, 0.12, 0.33)), Vector((side, rear_y, wheel_r)), 0.022, 0.020, 8, mat_idx=1)
        _add_cyl_to_bm(bm_body, Vector((side, rear_y - 0.04, wheel_r + 0.03)), Vector((side, rear_y - 0.16, 0.66)), 0.022, 0.022, 8, mat_idx=1)
    _add_box_to_bm(bm_body, (0.0, -0.18, 0.81), (0.31, 0.36, 0.21), rot_euler=(math.radians(-6), 0, 0), mat_idx=0)
    _add_box_to_bm(bm_body, (0.0, -0.34, 0.83), (0.27, 0.16, 0.18), rot_euler=(math.radians(-12), 0, 0), mat_idx=0)
    _add_box_to_bm(bm_body, (0.0, 0.15, 0.67), (0.25, 0.34, 0.18), mat_idx=0)
    _add_box_to_bm(bm_body, (0.0, 0.26, 0.77), (0.24, 0.58, 0.10), rot_euler=(math.radians(4), 0, 0), mat_idx=1)
    _add_box_to_bm(bm_body, (0.0, rear_y + 0.06, 0.73), (0.20, 0.26, 0.09), rot_euler=(math.radians(10), 0, 0), mat_idx=0)
    _add_box_to_bm(bm_body, (0.0, rear_y + 0.22, 0.56), (0.14, 0.10, 0.24), rot_euler=(math.radians(-22), 0, 0), mat_idx=1)
    _add_box_to_bm(bm_body, (0.0, rear_y + 0.21, 0.71), (0.11, 0.05, 0.06), mat_idx=2)
    body_obj = _finalize_mesh_obj("Body_Frame", bm_body, [mat_paint, mat_trim, mat_glass], root)

    steer_pivot = Vector((0.0, front_y + 0.18, 0.82))
    bm_fork = bmesh.new()
    axle_local = Vector((0.0, front_y, wheel_r)) - steer_pivot
    for side in (-0.09, 0.09):
        _add_cyl_to_bm(bm_fork, Vector((side, 0.0, 0.08)), axle_local + Vector((side, 0.0, 0.0)), 0.022, 0.019, 10, mat_idx=1)
    _add_box_to_bm(bm_fork, (0.0, axle_local.y - 0.02, axle_local.z + wheel_r + 0.04), (0.15, 0.38, 0.05), rot_euler=(math.radians(-10), 0, 0), mat_idx=0)
    _add_box_to_bm(bm_fork, (0.0, -0.10, 0.05), (0.19, 0.16, 0.17), mat_idx=0)
    _add_cyl_to_bm(bm_fork, Vector((0.0, -0.16, 0.05)), Vector((0.0, -0.20, 0.05)), 0.068, 0.064, 14, mat_idx=2)
    _add_cyl_to_bm(bm_fork, Vector((-0.34, 0.03, 0.21)), Vector((0.34, 0.03, 0.21)), 0.016, 0.016, 10, mat_idx=1)
    for side in (-0.31, 0.31):
        _add_cyl_to_bm(bm_fork, Vector((side * 0.85, 0.03, 0.21)), Vector((side * 1.15, 0.05, 0.21)), 0.022, 0.022, 10, mat_idx=1)
        _add_cyl_to_bm(bm_fork, Vector((side * 0.72, 0.03, 0.22)), Vector((side * 0.88, 0.02, 0.36)), 0.008, 0.008, 6, mat_idx=1)
        _add_box_to_bm(bm_fork, (side * 0.90, 0.02, 0.37), (0.11, 0.03, 0.06), mat_idx=1)
    fork_obj = _finalize_mesh_obj("Steering_Fork_Handlebar", bm_fork, [mat_paint, mat_trim, mat_glass], root, location=steer_pivot)

    wheel_front = _build_wheel_mesh("Wheel_Front", wheel_r, 0.10, wheel_r * 0.68, 5, mat_trim, mat_paint)
    wheel_front.location = Vector((0.0, front_y, wheel_r))
    _link_to_parent(wheel_front, fork_obj)
    wheel_front.matrix_parent_inverse = Matrix.Translation(-steer_pivot)

    wheel_rear = _build_wheel_mesh("Wheel_Rear", wheel_r * 1.02, 0.125, wheel_r * 0.68, 5, mat_trim, mat_paint)
    wheel_rear.location = Vector((0.0, rear_y, wheel_r * 1.02))
    _link_to_parent(wheel_rear, root)

    return {
        "root": root,
        "meshes": [body_obj, fork_obj, wheel_front, wheel_rear],
        "wheel_pivots": {
            "Wheel_Front": [round(v, 4) for v in wheel_front.matrix_world.translation],
            "Wheel_Rear": [round(v, 4) for v in wheel_rear.matrix_world.translation],
        },
        "steering_pivot": [round(v, 4) for v in steer_pivot],
    }


def build_scooter(params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a step-through scooter with front apron, floorboard, and 0.23m wheels."""
    cfg = params or {}
    paint_rgba = tuple(cfg.get("paint_color", [0.16, 0.42, 0.74, 1.0]))
    wheel_r = float(cfg.get("wheel_radius_m", 0.23))
    wheelbase = float(cfg.get("wheelbase_m", 1.24))
    front_y = -wheelbase * 0.5
    rear_y = wheelbase * 0.5

    root = bpy.data.objects.new("Scooter_Root", None)
    bpy.context.scene.collection.objects.link(root)

    mat_paint = _make_pbr_material("Paint_Body", paint_rgba, metallic=0.25, roughness=0.30)
    mat_trim = _make_pbr_material("Metal_Rubber_Trim", (0.14, 0.14, 0.15, 1.0), metallic=0.35, roughness=0.60)
    mat_glass = _make_pbr_material("Glass_Lights", (0.95, 0.96, 1.0, 1.0), emission_color=(1.0, 0.95, 0.8, 1.0), emission_strength=1.4)

    bm_body = bmesh.new()
    # Flat floorboard + rear cowling + seat
    _add_box_to_bm(bm_body, (0.0, -0.05, 0.29), (0.36, 0.56, 0.08), mat_idx=1)
    _add_box_to_bm(bm_body, (0.0, rear_y - 0.12, 0.52), (0.40, 0.62, 0.34), mat_idx=0)
    _add_box_to_bm(bm_body, (0.0, rear_y - 0.12, 0.73), (0.28, 0.58, 0.12), mat_idx=1)
    _add_box_to_bm(bm_body, (0.0, rear_y + 0.19, 0.61), (0.14, 0.06, 0.07), mat_idx=2)
    _add_cyl_to_bm(bm_body, Vector((0.18, 0.10, 0.25)), Vector((0.20, rear_y + 0.10, 0.30)), 0.045, 0.04, 10, mat_idx=1)
    body_obj = _finalize_mesh_obj("Body_Frame", bm_body, [mat_paint, mat_trim, mat_glass], root)

    steer_pivot = Vector((0.0, front_y + 0.15, 0.78))
    bm_fork = bmesh.new()
    axle_local = Vector((0.0, front_y, wheel_r)) - steer_pivot
    _add_box_to_bm(bm_fork, (0.0, -0.04, -0.22), (0.34, 0.22, 0.54), rot_euler=(math.radians(-12), 0, 0), mat_idx=0)
    _add_box_to_bm(bm_fork, (0.0, -0.14, -0.24), (0.16, 0.06, 0.16), mat_idx=2)
    _add_cyl_to_bm(bm_fork, Vector((0.0, 0.0, 0.0)), axle_local, 0.028, 0.024, 10, mat_idx=1)
    _add_box_to_bm(bm_fork, (0.0, 0.02, 0.22), (0.44, 0.14, 0.10), mat_idx=0)
    _add_cyl_to_bm(bm_fork, Vector((-0.31, 0.02, 0.21)), Vector((0.31, 0.02, 0.21)), 0.018, 0.018, 10, mat_idx=1)
    fork_obj = _finalize_mesh_obj("Steering_Fork_Handlebar", bm_fork, [mat_paint, mat_trim, mat_glass], root, location=steer_pivot)

    w_front = _build_wheel_mesh("Wheel_Front", wheel_r, 0.095, wheel_r * 0.65, 5, mat_trim, mat_paint)
    w_front.location = Vector((0.0, front_y, wheel_r))
    _link_to_parent(w_front, fork_obj)
    w_front.matrix_parent_inverse = Matrix.Translation(-steer_pivot)

    w_rear = _build_wheel_mesh("Wheel_Rear", wheel_r, 0.105, wheel_r * 0.65, 5, mat_trim, mat_paint)
    w_rear.location = Vector((0.0, rear_y, wheel_r))
    _link_to_parent(w_rear, root)

    return {
        "root": root,
        "meshes": [body_obj, fork_obj, w_front, w_rear],
        "wheel_pivots": {
            "Wheel_Front": [round(v, 4) for v in w_front.matrix_world.translation],
            "Wheel_Rear": [round(v, 4) for v in w_rear.matrix_world.translation],
        },
        "steering_pivot": [round(v, 4) for v in steer_pivot],
    }


def build_auto_rickshaw(params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a Nellore 3-wheeler auto-rickshaw with separated front & dual rear wheel pivots."""
    cfg = params or {}
    wheel_r = float(cfg.get("wheel_radius_m", 0.25))
    wheelbase = float(cfg.get("wheelbase_m", 1.88))
    front_y = -wheelbase * 0.5
    rear_y = wheelbase * 0.5
    track_half = 0.56

    root = bpy.data.objects.new("AutoRickshaw_Root", None)
    bpy.context.scene.collection.objects.link(root)

    mat_yellow = _make_pbr_material("Auto_Yellow", tuple(cfg.get("paint_color", [0.94, 0.72, 0.08, 1.0])), metallic=0.15, roughness=0.40)
    mat_green = _make_pbr_material("Auto_Green_Canopy", (0.10, 0.44, 0.22, 1.0), metallic=0.05, roughness=0.55)
    mat_trim = _make_pbr_material("Metal_Rubber_Trim", (0.11, 0.11, 0.12, 1.0), metallic=0.35, roughness=0.65)
    mat_glass = _make_pbr_material("Glass_Lights", (0.78, 0.88, 0.96, 1.0), roughness=0.10)

    bm_body = bmesh.new()
    # Chassis floor, passenger compartment, rear cowl, driver & passenger seats
    _add_box_to_bm(bm_body, (0.0, 0.10, 0.30), (1.16, 1.92, 0.10), mat_idx=2)
    _add_box_to_bm(bm_body, (0.0, -0.58, 0.72), (0.96, 0.62, 0.74), mat_idx=0)
    _add_box_to_bm(bm_body, (0.0, 0.58, 0.74), (1.24, 0.82, 0.78), mat_idx=1)
    # Windshield frame & roof canopy + side pillars
    _add_box_to_bm(bm_body, (0.0, -0.45, 1.28), (1.02, 0.06, 0.44), rot_euler=(math.radians(-10), 0, 0), mat_idx=3)
    _add_box_to_bm(bm_body, (0.0, 0.22, 1.62), (1.26, 1.68, 0.14), mat_idx=2)
    for sx in (-0.58, 0.58):
        _add_cyl_to_bm(bm_body, Vector((sx, 0.86, 0.76)), Vector((sx, 0.86, 1.58)), 0.024, 0.024, 8, mat_idx=2)
        _add_cyl_to_bm(bm_body, Vector((sx * 0.84, -0.44, 1.05)), Vector((sx * 0.84, -0.40, 1.56)), 0.022, 0.022, 8, mat_idx=2)
    # Seats
    _add_box_to_bm(bm_body, (0.0, -0.20, 0.60), (0.48, 0.38, 0.12), mat_idx=2)
    _add_box_to_bm(bm_body, (0.0, 0.60, 0.64), (1.06, 0.46, 0.14), mat_idx=2)
    # Front mudguard & headlamp
    _add_box_to_bm(bm_body, (0.0, front_y - 0.16, 0.62), (0.16, 0.08, 0.16), mat_idx=3)
    body_obj = _finalize_mesh_obj("Body_Frame", bm_body, [mat_yellow, mat_green, mat_trim, mat_glass], root)

    steer_pivot = Vector((0.0, front_y + 0.10, 0.76))
    bm_fork = bmesh.new()
    axle_local = Vector((0.0, front_y, wheel_r)) - steer_pivot
    _add_cyl_to_bm(bm_fork, Vector((0.0, 0.0, 0.0)), axle_local, 0.032, 0.028, 10, mat_idx=2)
    _add_cyl_to_bm(bm_fork, Vector((-0.34, 0.04, 0.18)), Vector((0.34, 0.04, 0.18)), 0.018, 0.018, 10, mat_idx=2)
    fork_obj = _finalize_mesh_obj("Steering_Fork_Handlebar", bm_fork, [mat_yellow, mat_green, mat_trim, mat_glass], root, location=steer_pivot)

    wf = _build_wheel_mesh("Wheel_Front", wheel_r, 0.11, wheel_r * 0.62, 5, mat_trim, mat_yellow)
    wf.location = Vector((0.0, front_y, wheel_r))
    _link_to_parent(wf, fork_obj)
    wf.matrix_parent_inverse = Matrix.Translation(-steer_pivot)

    wrl = _build_wheel_mesh("Wheel_Rear_L", wheel_r, 0.11, wheel_r * 0.62, 5, mat_trim, mat_yellow)
    wrl.location = Vector((-track_half, rear_y, wheel_r))
    _link_to_parent(wrl, root)

    wrr = _build_wheel_mesh("Wheel_Rear_R", wheel_r, 0.11, wheel_r * 0.62, 5, mat_trim, mat_yellow)
    wrr.location = Vector((track_half, rear_y, wheel_r))
    _link_to_parent(wrr, root)

    return {
        "root": root,
        "meshes": [body_obj, fork_obj, wf, wrl, wrr],
        "wheel_pivots": {
            "Wheel_Front": [round(v, 4) for v in wf.matrix_world.translation],
            "Wheel_Rear_L": [round(v, 4) for v in wrl.matrix_world.translation],
            "Wheel_Rear_R": [round(v, 4) for v in wrr.matrix_world.translation],
        },
        "steering_pivot": [round(v, 4) for v in steer_pivot],
    }


FOUR_WHEEL_PRESETS: dict[str, dict[str, Any]] = {
    "CAR": {
        "length": 4.25,
        "width": 1.80,
        "body_h": 0.72,
        "cabin_h": 0.56,
        "cabin_len": 2.15,
        "cabin_y_offset": 0.15,
        "wheel_r": 0.33,
        "wheel_w": 0.21,
        "wheelbase": 2.62,
        "paint": (0.88, 0.89, 0.92, 1.0),
        "accent": (0.94, 0.66, 0.10, 1.0),
    },
    "BUS": {
        "length": 8.60,
        "width": 2.48,
        "body_h": 2.45,
        "cabin_h": 0.0,
        "cabin_len": 0.0,
        "cabin_y_offset": 0.0,
        "wheel_r": 0.48,
        "wheel_w": 0.28,
        "wheelbase": 4.80,
        "paint": (0.94, 0.91, 0.82, 1.0),
        "accent": (0.78, 0.14, 0.12, 1.0),
    },
    "TRUCK": {
        "length": 5.75,
        "width": 2.26,
        "body_h": 1.65,
        "cabin_h": 0.65,
        "cabin_len": 1.75,
        "cabin_y_offset": -1.85,
        "wheel_r": 0.44,
        "wheel_w": 0.26,
        "wheelbase": 3.40,
        "paint": (0.90, 0.44, 0.10, 1.0),
        "accent": (0.18, 0.34, 0.20, 1.0),
    },
}


def build_four_wheel_vehicle(subtype: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Parameterized builder for Cars, Buses, and Delivery Trucks with 4 wheel pivots."""
    cfg = params or {}
    preset = FOUR_WHEEL_PRESETS[subtype]
    L = float(cfg.get("length_m", preset["length"]))
    W = float(cfg.get("width_m", preset["width"]))
    wheel_r = float(cfg.get("wheel_radius_m", preset["wheel_r"]))
    wheel_w = preset["wheel_w"]
    wheelbase = preset["wheelbase"]
    front_y = -wheelbase * 0.5
    rear_y = wheelbase * 0.5
    track_x = W * 0.5 - wheel_w * 0.55
    clearance = wheel_r * 0.68

    root = bpy.data.objects.new(f"{subtype}_Root", None)
    bpy.context.scene.collection.objects.link(root)

    mat_paint = _make_pbr_material("Paint_Body", tuple(cfg.get("paint_color", preset["paint"])), metallic=0.25, roughness=0.35)
    mat_accent = _make_pbr_material("Accent_Body", preset["accent"], metallic=0.15, roughness=0.45)
    mat_trim = _make_pbr_material("Metal_Rubber_Trim", (0.12, 0.12, 0.13, 1.0), metallic=0.35, roughness=0.65)
    mat_glass = _make_pbr_material("Glass_Lights", (0.20, 0.32, 0.42, 1.0), roughness=0.12)

    bm = bmesh.new()
    if subtype == "CAR":
        _add_box_to_bm(bm, (0.0, 0.0, clearance + preset["body_h"] * 0.5), (W, L, preset["body_h"]), mat_idx=0)
        _add_box_to_bm(bm, (0.0, preset["cabin_y_offset"], clearance + preset["body_h"] + preset["cabin_h"] * 0.5), (W * 0.86, preset["cabin_len"], preset["cabin_h"]), mat_idx=3)
        _add_box_to_bm(bm, (0.0, preset["cabin_y_offset"], clearance + preset["body_h"] + preset["cabin_h"] + 0.03), (W * 0.84, preset["cabin_len"] * 0.88, 0.06), mat_idx=1)
        _add_box_to_bm(bm, (0.0, -L * 0.5 - 0.02, clearance + 0.24), (W * 0.96, 0.12, 0.22), mat_idx=2)
        _add_box_to_bm(bm, (0.0, L * 0.5 + 0.02, clearance + 0.24), (W * 0.96, 0.12, 0.22), mat_idx=2)
    elif subtype == "BUS":
        _add_box_to_bm(bm, (0.0, 0.0, clearance + preset["body_h"] * 0.5), (W, L, preset["body_h"]), mat_idx=0)
        _add_box_to_bm(bm, (0.0, 0.0, clearance + 0.55), (W + 0.03, L * 0.98, 0.45), mat_idx=1)
        _add_box_to_bm(bm, (0.0, -L * 0.5 - 0.01, clearance + 1.50), (W * 0.88, 0.05, 0.85), mat_idx=3)
        _add_box_to_bm(bm, (0.0, 0.10, clearance + 1.55), (W + 0.02, L * 0.84, 0.72), mat_idx=3)
    else:  # TRUCK
        # Front cab + rear cargo box + chassis rails
        _add_box_to_bm(bm, (0.0, 0.0, clearance + 0.16), (W * 0.72, L * 0.95, 0.24), mat_idx=2)
        _add_box_to_bm(bm, (0.0, -L * 0.34, clearance + 1.10), (W * 0.92, 1.68, 1.55), mat_idx=0)
        _add_box_to_bm(bm, (0.0, -L * 0.34 - 0.85, clearance + 1.32), (W * 0.84, 0.05, 0.62), mat_idx=3)
        _add_box_to_bm(bm, (0.0, 0.95, clearance + 1.32), (W, 3.65, 1.92), mat_idx=1)

    body_obj = _finalize_mesh_obj("Body_Frame", bm, [mat_paint, mat_accent, mat_trim, mat_glass], root)

    wheels_spec = [
        ("Wheel_FL", Vector((-track_x, front_y, wheel_r))),
        ("Wheel_FR", Vector((track_x, front_y, wheel_r))),
        ("Wheel_RL", Vector((-track_x, rear_y, wheel_r))),
        ("Wheel_RR", Vector((track_x, rear_y, wheel_r))),
    ]
    meshes = [body_obj]
    pivots: dict[str, list[float]] = {}
    for w_name, loc in wheels_spec:
        w_obj = _build_wheel_mesh(w_name, wheel_r, wheel_w, wheel_r * 0.62, 5, mat_trim, mat_paint)
        w_obj.location = loc
        _link_to_parent(w_obj, root)
        meshes.append(w_obj)
        pivots[w_name] = [round(v, 4) for v in loc]

    return {"root": root, "meshes": meshes, "wheel_pivots": pivots}


def build_train_locomotive(params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build an Indian Express passenger locomotive with bogies & 4 separated wheel pivots."""
    cfg = params or {}
    L = float(cfg.get("length_m", 14.2))
    W = float(cfg.get("width_m", 3.05))
    wheel_r = float(cfg.get("wheel_radius_m", 0.52))
    track_x = 0.84
    front_y = -L * 0.34
    rear_y = L * 0.34
    deck_z = wheel_r * 1.65

    root = bpy.data.objects.new("Train_Root", None)
    bpy.context.scene.collection.objects.link(root)

    mat_body = _make_pbr_material("Train_Blue_Livery", tuple(cfg.get("paint_color", [0.10, 0.28, 0.62, 1.0])), metallic=0.25, roughness=0.35)
    mat_stripe = _make_pbr_material("Train_Cream_Stripe", (0.94, 0.88, 0.72, 1.0), metallic=0.10, roughness=0.45)
    mat_trim = _make_pbr_material("Train_Bogie_Steel", (0.14, 0.14, 0.16, 1.0), metallic=0.65, roughness=0.50)
    mat_glass = _make_pbr_material("Train_Cab_Glass", (0.20, 0.32, 0.44, 1.0), roughness=0.10, emission_color=(1.0, 0.94, 0.78, 1.0), emission_strength=0.6)

    bm = bmesh.new()
    # Heavy chassis frame, bogie housings & front/rear cowcatchers
    _add_box_to_bm(bm, (0.0, 0.0, deck_z), (W * 0.96, L, 0.34), mat_idx=2)
    _add_box_to_bm(bm, (0.0, front_y, wheel_r * 1.1), (W * 0.76, 3.2, 0.42), mat_idx=2)
    _add_box_to_bm(bm, (0.0, rear_y, wheel_r * 1.1), (W * 0.76, 3.2, 0.42), mat_idx=2)
    _add_box_to_bm(bm, (0.0, -L * 0.5 - 0.18, wheel_r * 0.72), (W * 0.82, 0.36, 0.48), rot_euler=(math.radians(18), 0, 0), mat_idx=2)
    # Main locomotive body + horizontal livery stripe + roof housing
    _add_box_to_bm(bm, (0.0, 0.0, deck_z + 1.45), (W, L * 0.95, 2.55), mat_idx=0)
    _add_box_to_bm(bm, (0.0, 0.0, deck_z + 1.32), (W + 0.04, L * 0.955, 0.34), mat_idx=1)
    _add_box_to_bm(bm, (0.0, 0.0, deck_z + 2.84), (W * 0.82, L * 0.86, 0.24), mat_idx=2)
    # Cab windshields & center headlamp
    for side in (-0.72, 0.72):
        _add_box_to_bm(bm, (side, -L * 0.475 - 0.02, deck_z + 1.92), (0.86, 0.06, 0.62), mat_idx=3)
    _add_box_to_bm(bm, (0.0, -L * 0.475 - 0.03, deck_z + 2.46), (0.34, 0.08, 0.24), mat_idx=3)
    # Roof exhaust / pantograph assembly
    _add_box_to_bm(bm, (0.0, -L * 0.22, deck_z + 3.12), (1.1, 1.4, 0.34), mat_idx=2)
    _add_cyl_to_bm(bm, Vector((0.0, 0.4, deck_z + 2.95)), Vector((0.0, 0.4, deck_z + 3.45)), 0.22, 0.18, 10, mat_idx=2)

    body_obj = _finalize_mesh_obj("Body_Frame", bm, [mat_body, mat_stripe, mat_trim, mat_glass], root, smooth=False)

    wheels_spec = [
        ("Wheel_FL", Vector((-track_x, front_y, wheel_r))),
        ("Wheel_FR", Vector((track_x, front_y, wheel_r))),
        ("Wheel_RL", Vector((-track_x, rear_y, wheel_r))),
        ("Wheel_RR", Vector((track_x, rear_y, wheel_r))),
    ]
    meshes = [body_obj]
    pivots: dict[str, list[float]] = {}
    for w_name, loc in wheels_spec:
        w_obj = _build_wheel_mesh(w_name, wheel_r, 0.16, wheel_r * 0.76, 6, mat_trim, mat_stripe)
        w_obj.location = loc
        _link_to_parent(w_obj, root)
        meshes.append(w_obj)
        pivots[w_name] = [round(v, 4) for v in loc]

    return {"root": root, "meshes": meshes, "wheel_pivots": pivots}


# ---------------------------------------------------------------------------
# 2. BUILDINGS, ROADS, TREES, PROPS, CHARACTERS, ANIMALS
# ---------------------------------------------------------------------------


def build_building_house(params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build an Indian street-facing house/shop building grounded at Z=0."""
    cfg = params or {}
    w = float(cfg.get("width_m", 6.8))
    d = float(cfg.get("depth_m", 5.8))
    h = float(cfg.get("height_m", 3.5))

    root = bpy.data.objects.new("House_Root", None)
    bpy.context.scene.collection.objects.link(root)

    mat_wall = _make_pbr_material("Wall_Plaster", tuple(cfg.get("wall_color", [0.92, 0.86, 0.72, 1.0])), roughness=0.82)
    mat_trim = _make_pbr_material("Concrete_Trim", (0.42, 0.43, 0.45, 1.0), roughness=0.88)
    mat_door = _make_pbr_material("Wood_Door", (0.34, 0.20, 0.11, 1.0), roughness=0.65)
    mat_glass = _make_pbr_material("Window_Glass", (0.20, 0.34, 0.46, 1.0), roughness=0.12)

    bm = bmesh.new()
    # Plinth, main shell, roof slab, parapet walls, front awning, door, windows
    _add_box_to_bm(bm, (0.0, 0.0, 0.20), (w + 0.3, d + 0.3, 0.40), mat_idx=1)
    _add_box_to_bm(bm, (0.0, 0.0, 0.40 + h * 0.5), (w, d, h), mat_idx=0)
    _add_box_to_bm(bm, (0.0, 0.0, 0.40 + h + 0.12), (w + 0.5, d + 0.5, 0.24), mat_idx=1)
    _add_box_to_bm(bm, (0.0, -d * 0.5 + 0.12, 0.40 + h + 0.55), (w + 0.4, 0.22, 0.65), mat_idx=1)
    _add_box_to_bm(bm, (0.0, d * 0.5 - 0.12, 0.40 + h + 0.55), (w + 0.4, 0.22, 0.65), mat_idx=1)
    _add_box_to_bm(bm, (0.0, -d * 0.5 - 0.04, 1.50), (1.15, 0.08, 2.20), mat_idx=2)
    _add_box_to_bm(bm, (0.0, -d * 0.5 - 0.55, 2.75), (w * 0.72, 1.10, 0.12), rot_euler=(math.radians(12), 0, 0), mat_idx=1)
    for wx in (-w * 0.32, w * 0.32):
        _add_box_to_bm(bm, (wx, -d * 0.5 - 0.03, 1.95), (1.10, 0.08, 1.05), mat_idx=3)

    obj = _finalize_mesh_obj("House_Structure", bm, [mat_wall, mat_trim, mat_door, mat_glass], root, smooth=False)
    return {"root": root, "meshes": [obj], "wheel_pivots": {}}


def build_road_segment(params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a 2-lane modular asphalt road segment with curbs, sidewalks, and dashed lane line."""
    cfg = params or {}
    length = float(cfg.get("length_m", 10.0))
    road_w = float(cfg.get("road_width_m", 7.2))

    root = bpy.data.objects.new("Road_Root", None)
    bpy.context.scene.collection.objects.link(root)

    mat_asphalt = _make_pbr_material("Road_Asphalt", (0.14, 0.14, 0.16, 1.0), roughness=0.88)
    mat_curb = _make_pbr_material("Road_Sidewalk", (0.58, 0.58, 0.56, 1.0), roughness=0.85)
    mat_paint = _make_pbr_material("Road_Markings", (0.94, 0.94, 0.90, 1.0), roughness=0.70)

    bm = bmesh.new()
    _add_box_to_bm(bm, (0.0, 0.0, 0.05), (road_w, length, 0.10), mat_idx=0)
    for sx in (-road_w * 0.5 - 0.65, road_w * 0.5 + 0.65):
        _add_box_to_bm(bm, (sx, 0.0, 0.12), (1.30, length, 0.24), mat_idx=1)
    for dy in (-length * 0.30, 0.0, length * 0.30):
        _add_box_to_bm(bm, (0.0, dy, 0.105), (0.16, 1.60, 0.01), mat_idx=2)

    obj = _finalize_mesh_obj("Road_Segment", bm, [mat_asphalt, mat_curb, mat_paint], root, smooth=False)
    return {"root": root, "meshes": [obj], "wheel_pivots": {}}


def build_tree(params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a mobile-friendly natural tree with trunk, branches, and canopy clusters."""
    cfg = params or {}
    height = float(cfg.get("height_m", 4.8))

    root = bpy.data.objects.new("Tree_Root", None)
    bpy.context.scene.collection.objects.link(root)

    mat_bark = _make_pbr_material("Tree_Bark", (0.30, 0.20, 0.12, 1.0), roughness=0.92)
    mat_leaf = _make_pbr_material("Tree_Foliage", (0.14, 0.44, 0.16, 1.0), roughness=0.75)

    bm = bmesh.new()
    _add_cyl_to_bm(bm, Vector((0, 0, 0)), Vector((0, 0, height * 0.55)), 0.26, 0.14, 10, mat_idx=0)
    _add_cyl_to_bm(bm, Vector((0, 0, height * 0.42)), Vector((0.65, 0.35, height * 0.72)), 0.10, 0.05, 8, mat_idx=0)
    _add_cyl_to_bm(bm, Vector((0, 0, height * 0.45)), Vector((-0.60, -0.35, height * 0.70)), 0.10, 0.05, 8, mat_idx=0)
    _add_icosphere_to_bm(bm, (0.0, 0.0, height * 0.76), 1.35, subdivisions=2, scale=(1.1, 1.1, 0.82), mat_idx=1)
    _add_icosphere_to_bm(bm, (0.75, 0.40, height * 0.68), 0.95, subdivisions=2, scale=(1.0, 1.0, 0.85), mat_idx=1)
    _add_icosphere_to_bm(bm, (-0.70, -0.35, height * 0.66), 0.95, subdivisions=2, scale=(1.0, 1.0, 0.85), mat_idx=1)

    obj = _finalize_mesh_obj("Tree_Mesh", bm, [mat_bark, mat_leaf], root)
    return {"root": root, "meshes": [obj], "wheel_pivots": {}}


def build_chair_prop(params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a 4-legged cafe/household chair prop grounded at Z=0."""
    root = bpy.data.objects.new("Chair_Root", None)
    bpy.context.scene.collection.objects.link(root)

    mat_wood = _make_pbr_material("Chair_Wood", (0.46, 0.28, 0.14, 1.0), roughness=0.58)
    mat_cushion = _make_pbr_material("Chair_Cushion", (0.20, 0.28, 0.42, 1.0), roughness=0.80)

    bm = bmesh.new()
    for lx in (-0.21, 0.21):
        for ly in (-0.21, 0.21):
            _add_cyl_to_bm(bm, Vector((lx, ly, 0.0)), Vector((lx, ly, 0.45)), 0.022, 0.026, 8, mat_idx=0)
    _add_box_to_bm(bm, (0.0, 0.0, 0.47), (0.48, 0.48, 0.05), mat_idx=1)
    _add_box_to_bm(bm, (0.0, 0.21, 0.72), (0.48, 0.05, 0.46), mat_idx=0)

    obj = _finalize_mesh_obj("Chair_Mesh", bm, [mat_wood, mat_cushion], root)
    return {"root": root, "meshes": [obj], "wheel_pivots": {}}


def build_character_npc(params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a clean articulated low-poly humanoid NPC base mesh grounded at Z=0."""
    cfg = params or {}
    shirt_color = tuple(cfg.get("shirt_color", [0.18, 0.42, 0.70, 1.0]))

    root = bpy.data.objects.new("NPC_Root", None)
    bpy.context.scene.collection.objects.link(root)

    mat_skin = _make_pbr_material("NPC_Skin", (0.66, 0.46, 0.34, 1.0), roughness=0.68)
    mat_shirt = _make_pbr_material("NPC_Shirt", shirt_color, roughness=0.78)
    mat_pants = _make_pbr_material("NPC_Pants", (0.14, 0.16, 0.22, 1.0), roughness=0.82)

    bm = bmesh.new()
    # Legs (Z=0 to 0.84)
    for sx in (-0.11, 0.11):
        _add_cyl_to_bm(bm, Vector((sx, 0.0, 0.08)), Vector((sx, 0.0, 0.84)), 0.075, 0.095, 10, mat_idx=2)
        _add_box_to_bm(bm, (sx, -0.04, 0.04), (0.12, 0.22, 0.08), mat_idx=2)
    # Torso (0.84 to 1.42)
    _add_box_to_bm(bm, (0.0, 0.0, 1.13), (0.38, 0.22, 0.56), mat_idx=1)
    # Arms
    for sx in (-0.26, 0.26):
        _add_cyl_to_bm(bm, Vector((sx, 0.0, 1.36)), Vector((sx * 1.08, 0.0, 0.82)), 0.055, 0.045, 8, mat_idx=0)
    # Neck & Head (1.42 to 1.72)
    _add_cyl_to_bm(bm, Vector((0, 0, 1.40)), Vector((0, 0, 1.49)), 0.055, 0.055, 8, mat_idx=0)
    _add_icosphere_to_bm(bm, (0.0, 0.0, 1.60), 0.12, subdivisions=2, scale=(0.95, 1.0, 1.15), mat_idx=0)

    obj = _finalize_mesh_obj("NPC_Body", bm, [mat_skin, mat_shirt, mat_pants], root)
    return {"root": root, "meshes": [obj], "wheel_pivots": {}}


def build_animal_quadruped(params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a stylized quadruped animal (stray dog / cattle proxy) grounded at Z=0."""
    cfg = params or {}
    coat = tuple(cfg.get("coat_color", [0.62, 0.44, 0.24, 1.0]))

    root = bpy.data.objects.new("Animal_Root", None)
    bpy.context.scene.collection.objects.link(root)

    mat_coat = _make_pbr_material("Animal_Coat", coat, roughness=0.82)
    mat_dark = _make_pbr_material("Animal_Dark", (0.12, 0.10, 0.09, 1.0), roughness=0.65)

    bm = bmesh.new()
    # Body torso, 4 legs, neck, head, snout, tail
    _add_box_to_bm(bm, (0.0, 0.0, 0.48), (0.28, 0.72, 0.26), mat_idx=0)
    for lx in (-0.10, 0.10):
        for ly in (-0.25, 0.25):
            _add_cyl_to_bm(bm, Vector((lx, ly, 0.0)), Vector((lx, ly, 0.42)), 0.040, 0.052, 8, mat_idx=0)
    _add_cyl_to_bm(bm, Vector((0.0, -0.30, 0.52)), Vector((0.0, -0.44, 0.72)), 0.085, 0.070, 8, mat_idx=0)
    _add_icosphere_to_bm(bm, (0.0, -0.50, 0.76), 0.12, subdivisions=2, scale=(0.9, 1.15, 0.9), mat_idx=0)
    _add_box_to_bm(bm, (0.0, -0.62, 0.73), (0.08, 0.14, 0.07), mat_idx=1)
    _add_cyl_to_bm(bm, Vector((0.0, 0.35, 0.56)), Vector((0.0, 0.56, 0.72)), 0.028, 0.015, 6, mat_idx=0)

    obj = _finalize_mesh_obj("Animal_Body", bm, [mat_coat, mat_dark], root)
    return {"root": root, "meshes": [obj], "wheel_pivots": {}}


def _infer_prompt_color(text: str, default: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    t = text.lower()
    palette = {
        "red": (0.72, 0.10, 0.10, 1.0),
        "blue": (0.12, 0.30, 0.72, 1.0),
        "green": (0.14, 0.52, 0.22, 1.0),
        "gold": (0.78, 0.58, 0.16, 1.0),
        "yellow": (0.85, 0.70, 0.12, 1.0),
        "orange": (0.82, 0.38, 0.08, 1.0),
        "black": (0.06, 0.06, 0.07, 1.0),
        "white": (0.88, 0.88, 0.90, 1.0),
        "silver": (0.68, 0.70, 0.74, 1.0),
    }
    for kw, rgba in palette.items():
        if kw in t:
            return rgba
    return default


def build_generic_prop(params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a simple Geometry-Nodes-smoothed parametric prop box/crate."""
    cfg = params or {}
    dims = cfg.get("dimensions_m", [0.8, 0.8, 0.8])
    prompt_text = str(cfg.get("_request_text", ""))
    default_col = tuple(cfg.get("color", [0.45, 0.34, 0.22, 1.0]))
    color = _infer_prompt_color(prompt_text, default_col)

    root = bpy.data.objects.new("Prop_Root", None)
    bpy.context.scene.collection.objects.link(root)

    mat = _make_pbr_material("Prop_Surface", color, metallic=0.1, roughness=0.65)
    bm = bmesh.new()
    _add_box_to_bm(bm, (0.0, 0.0, dims[2] * 0.5), (dims[0], dims[1], dims[2]), mat_idx=0)
    obj = _finalize_mesh_obj("Prop_Body", bm, [mat], root)
    return {"root": root, "meshes": [obj], "wheel_pivots": {}}


BUILDERS = {
    "VEH:BIKE": build_motorcycle_commuter,
    "VEH:SCOOTER": build_scooter,
    "VEH:AUTO": build_auto_rickshaw,
    "VEH:CAR": lambda params=None: build_four_wheel_vehicle("CAR", params),
    "VEH:BUS": lambda params=None: build_four_wheel_vehicle("BUS", params),
    "VEH:TRUCK": lambda params=None: build_four_wheel_vehicle("TRUCK", params),
    "VEH:TRAIN": build_train_locomotive,
    "BLD:HOUSE": build_building_house,
    "BLD:DEFAULT": build_building_house,
    "ENV:ROAD": build_road_segment,
    "ENV:TREE": build_tree,
    "ENV:DEFAULT": build_tree,
    "PROP:CHAIR": build_chair_prop,
    "PROP:DEFAULT": build_generic_prop,
    "CHAR:NPC": build_character_npc,
    "CHAR:DEFAULT": build_character_npc,
    "ANIM:WILD": build_animal_quadruped,
    "ANIM:DEFAULT": build_animal_quadruped,
    "GEN:DEFAULT": build_generic_prop,
}
