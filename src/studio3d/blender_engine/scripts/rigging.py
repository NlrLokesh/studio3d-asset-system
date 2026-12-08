"""Automated Blender 5.3 armature rigging, vertex weighting, and validation animation exporter."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import bpy
from mathutils import Vector

import common


def _humanoid_skeleton(b_min: Vector, b_max: Vector) -> list[tuple[str, str | None, Vector, Vector]]:
    cx = (b_min.x + b_max.x) * 0.5
    cy = (b_min.y + b_max.y) * 0.5
    w = max(b_max.x - b_min.x, 0.25)
    h = max(b_max.z - b_min.z, 0.5)
    z0 = b_min.z
    return [
        ("Root", None, Vector((cx, cy, z0)), Vector((cx, cy, z0 + h * 0.12))),
        ("Hips", "Root", Vector((cx, cy, z0 + h * 0.48)), Vector((cx, cy, z0 + h * 0.58))),
        ("Spine", "Hips", Vector((cx, cy, z0 + h * 0.58)), Vector((cx, cy, z0 + h * 0.72))),
        ("Chest", "Spine", Vector((cx, cy, z0 + h * 0.72)), Vector((cx, cy, z0 + h * 0.83))),
        ("Neck", "Chest", Vector((cx, cy, z0 + h * 0.83)), Vector((cx, cy, z0 + h * 0.88))),
        ("Head", "Neck", Vector((cx, cy, z0 + h * 0.88)), Vector((cx, cy, z0 + h * 1.00))),
        ("UpperArm.L", "Chest", Vector((cx - w * 0.18, cy, z0 + h * 0.80)), Vector((cx - w * 0.32, cy, z0 + h * 0.65))),
        ("Forearm.L", "UpperArm.L", Vector((cx - w * 0.32, cy, z0 + h * 0.65)), Vector((cx - w * 0.44, cy, z0 + h * 0.50))),
        ("UpperArm.R", "Chest", Vector((cx + w * 0.18, cy, z0 + h * 0.80)), Vector((cx + w * 0.32, cy, z0 + h * 0.65))),
        ("Forearm.R", "UpperArm.R", Vector((cx + w * 0.32, cy, z0 + h * 0.65)), Vector((cx + w * 0.44, cy, z0 + h * 0.50))),
        ("Thigh.L", "Hips", Vector((cx - w * 0.10, cy, z0 + h * 0.47)), Vector((cx - w * 0.11, cy, z0 + h * 0.25))),
        ("Shin.L", "Thigh.L", Vector((cx - w * 0.11, cy, z0 + h * 0.25)), Vector((cx - w * 0.11, cy, z0 + h * 0.02))),
        ("Thigh.R", "Hips", Vector((cx + w * 0.10, cy, z0 + h * 0.47)), Vector((cx + w * 0.11, cy, z0 + h * 0.25))),
        ("Shin.R", "Thigh.R", Vector((cx + w * 0.11, cy, z0 + h * 0.25)), Vector((cx + w * 0.11, cy, z0 + h * 0.02))),
    ]


def _quadruped_skeleton(b_min: Vector, b_max: Vector) -> list[tuple[str, str | None, Vector, Vector]]:
    cx = (b_min.x + b_max.x) * 0.5
    ly = max(b_max.y - b_min.y, 0.3)
    w = max(b_max.x - b_min.x, 0.15)
    h = max(b_max.z - b_min.z, 0.25)
    y0, z0 = b_min.y, b_min.z
    return [
        ("Root", None, Vector((cx, (b_min.y + b_max.y) * 0.5, z0)), Vector((cx, (b_min.y + b_max.y) * 0.5, z0 + h * 0.15))),
        ("Pelvis", "Root", Vector((cx, y0 + ly * 0.72, z0 + h * 0.52)), Vector((cx, y0 + ly * 0.55, z0 + h * 0.54))),
        ("Spine", "Pelvis", Vector((cx, y0 + ly * 0.55, z0 + h * 0.54)), Vector((cx, y0 + ly * 0.34, z0 + h * 0.58))),
        ("Chest", "Spine", Vector((cx, y0 + ly * 0.34, z0 + h * 0.58)), Vector((cx, y0 + ly * 0.22, z0 + h * 0.65))),
        ("Neck", "Chest", Vector((cx, y0 + ly * 0.22, z0 + h * 0.65)), Vector((cx, y0 + ly * 0.14, z0 + h * 0.78))),
        ("Head", "Neck", Vector((cx, y0 + ly * 0.14, z0 + h * 0.78)), Vector((cx, y0 + ly * 0.02, z0 + h * 0.84))),
        ("Tail", "Pelvis", Vector((cx, y0 + ly * 0.74, z0 + h * 0.55)), Vector((cx, y0 + ly * 0.98, z0 + h * 0.70))),
        ("FrontLeg.L", "Chest", Vector((cx - w * 0.22, y0 + ly * 0.26, z0 + h * 0.52)), Vector((cx - w * 0.22, y0 + ly * 0.26, z0 + h * 0.02))),
        ("FrontLeg.R", "Chest", Vector((cx + w * 0.22, y0 + ly * 0.26, z0 + h * 0.52)), Vector((cx + w * 0.22, y0 + ly * 0.26, z0 + h * 0.02))),
        ("HindLeg.L", "Pelvis", Vector((cx - w * 0.22, y0 + ly * 0.72, z0 + h * 0.50)), Vector((cx - w * 0.22, y0 + ly * 0.72, z0 + h * 0.02))),
        ("HindLeg.R", "Pelvis", Vector((cx + w * 0.22, y0 + ly * 0.72, z0 + h * 0.50)), Vector((cx + w * 0.22, y0 + ly * 0.72, z0 + h * 0.02))),
    ]


def build_and_attach_rig(
    mesh_objs: list[bpy.types.Object],
    category: str,
    subtype: str,
    output_dir: Path,
    asset_name: str,
) -> dict[str, Any]:
    """Create a proportional Armature + cyclic idle animation and export a rigged GLB without mutating master hierarchy."""
    if not mesh_objs:
        return {"rigged": False, "bone_count": 0, "actions": [], "rigged_glb": None}

    b_min, b_max = common.world_bounds(mesh_objs)
    cat = category.upper()
    profile = "quadruped" if cat == "ANIM" else "humanoid"
    bones_spec = _quadruped_skeleton(b_min, b_max) if profile == "quadruped" else _humanoid_skeleton(b_min, b_max)

    arm_data = bpy.data.armatures.new(f"{asset_name}_Armature")
    arm_obj = bpy.data.objects.new(f"{asset_name}_Rig", arm_data)
    bpy.context.scene.collection.objects.link(arm_obj)

    common._select_only([arm_obj])
    bpy.ops.object.mode_set(mode="EDIT")
    edit_bones = arm_data.edit_bones
    bone_mids: list[tuple[str, Vector]] = []
    created_bones: dict[str, Any] = {}
    for bname, parent_name, head, tail in bones_spec:
        eb = edit_bones.new(bname)
        eb.head = head
        eb.tail = tail if (tail - head).length > 1e-4 else head + Vector((0.0, 0.0, 0.08))
        if parent_name and parent_name in created_bones:
            eb.parent = created_bones[parent_name]
        created_bones[bname] = eb
        bone_mids.append((bname, (eb.head + eb.tail) * 0.5))
    bpy.ops.object.mode_set(mode="OBJECT")

    # Add subtle idle breathing / head-nod validation animation cycle (frames 1..24).
    arm_obj.animation_data_create()
    common._select_only([arm_obj])
    bpy.ops.object.mode_set(mode="POSE")
    scene = bpy.context.scene
    scene.frame_start = 1
    scene.frame_end = 24
    head_pb = arm_obj.pose.bones.get("Head")
    chest_pb = arm_obj.pose.bones.get("Chest") or arm_obj.pose.bones.get("Spine")
    for frame, pitch, lift in ((1, 0.0, 0.0), (12, math.radians(4.5), 0.012), (24, 0.0, 0.0)):
        scene.frame_set(frame)
        if head_pb is not None:
            head_pb.rotation_mode = "XYZ"
            head_pb.rotation_euler = (pitch, 0.0, 0.0)
            head_pb.keyframe_insert(data_path="rotation_euler", frame=frame)
        if chest_pb is not None:
            chest_pb.location = (0.0, 0.0, lift)
            chest_pb.keyframe_insert(data_path="location", frame=frame)
    bpy.ops.object.mode_set(mode="OBJECT")

    action_name = f"{asset_name}_Idle_Cycle"
    if arm_obj.animation_data and arm_obj.animation_data.action:
        arm_obj.animation_data.action.name = action_name

    # Duplicate mesh objects temporarily with nearest-bone skinning weights to export clean rigged GLB.
    skinned_copies: list[bpy.types.Object] = []
    for src in mesh_objs:
        dup = src.copy()
        dup.data = src.data.copy()
        dup.matrix_world = src.matrix_world.copy()
        bpy.context.scene.collection.objects.link(dup)
        for bname, _ in bone_mids:
            dup.vertex_groups.new(name=bname)
        for v in dup.data.vertices:
            w_co = dup.matrix_world @ v.co
            best_b = min(bone_mids, key=lambda item: (w_co - item[1]).length)[0]
            dup.vertex_groups[best_b].add([v.index], 1.0, "REPLACE")
        mod = dup.modifiers.new(name="StudioRig_Armature", type="ARMATURE")
        mod.object = arm_obj
        dup.parent = arm_obj
        skinned_copies.append(dup)

    rigs_dir = output_dir / "rigs"
    rigs_dir.mkdir(parents=True, exist_ok=True)
    rigged_glb = str((rigs_dir / f"{asset_name}_rigged.glb").resolve())

    common._select_only([arm_obj, *skinned_copies])
    bpy.ops.export_scene.gltf(
        filepath=rigged_glb,
        export_format="GLB",
        use_selection=True,
        export_apply=False,
        export_yup=True,
        export_animations=True,
        export_skins=True,
    )

    for dup in skinned_copies:
        bpy.data.objects.remove(dup, do_unlink=True)
    bpy.data.objects.remove(arm_obj, do_unlink=True)

    return {
        "rigged": True,
        "rig_profile": profile,
        "armature_name": f"{asset_name}_Rig",
        "bone_count": len(bones_spec),
        "actions": [action_name],
        "rigged_glb": rigged_glb,
    }
