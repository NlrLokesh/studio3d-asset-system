"""Automated technical, structural, and Android mobile QA validators across all categories."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from studio3d.blender_engine.textures import inspect_texture
from studio3d.core.models import AssetBudget, StudioConfig

CATEGORY_TO_BUDGET_KEY = {
    "VEH": "vehicle",
    "BLD": "building",
    "ENV": "environment",
    "PROP": "prop",
    "CHAR": "character",
    "ANIM": "animal",
    "GEN": "prop",
}

VEHICLE_EXPECTED_HIERARCHY: dict[str, tuple[set[str], tuple[str, ...]]] = {
    "BIKE": (
        {"Body_Frame", "Steering_Fork_Handlebar", "Wheel_Front", "Wheel_Rear"},
        ("Wheel_Front", "Wheel_Rear"),
    ),
    "SCOOTER": (
        {"Body_Frame", "Steering_Fork_Handlebar", "Wheel_Front", "Wheel_Rear"},
        ("Wheel_Front", "Wheel_Rear"),
    ),
    "AUTO": (
        {"Body_Frame", "Steering_Fork_Handlebar", "Wheel_Front", "Wheel_Rear_L", "Wheel_Rear_R"},
        ("Wheel_Front", "Wheel_Rear_L", "Wheel_Rear_R"),
    ),
    "CAR": (
        {"Body_Frame", "Wheel_FL", "Wheel_FR", "Wheel_RL", "Wheel_RR"},
        ("Wheel_FL", "Wheel_FR", "Wheel_RL", "Wheel_RR"),
    ),
    "BUS": (
        {"Body_Frame", "Wheel_FL", "Wheel_FR", "Wheel_RL", "Wheel_RR"},
        ("Wheel_FL", "Wheel_FR", "Wheel_RL", "Wheel_RR"),
    ),
    "TRUCK": (
        {"Body_Frame", "Wheel_FL", "Wheel_FR", "Wheel_RL", "Wheel_RR"},
        ("Wheel_FL", "Wheel_FR", "Wheel_RL", "Wheel_RR"),
    ),
    "TRAIN": (
        {"Body_Frame", "Wheel_FL", "Wheel_FR", "Wheel_RL", "Wheel_RR"},
        ("Wheel_FL", "Wheel_FR", "Wheel_RL", "Wheel_RR"),
    ),
}

DEFAULT_FALLBACK_BUDGET = AssetBudget(
    lod0_max_tris=8000,
    lod1_max_tris=3500,
    lod2_max_tris=1200,
    max_texture_size=1024,
    max_materials=3,
)


def expected_unity_hierarchy(category: str, subtype: str) -> list[str]:
    """Return expected Unity child hierarchy names for a given category/subtype."""
    cat = category.strip().upper()
    sub = subtype.strip().upper()
    if cat == "VEH" and sub in VEHICLE_EXPECTED_HIERARCHY:
        return sorted(VEHICLE_EXPECTED_HIERARCHY[sub][0])
    return ["Root"]


def validate_blender_output(report: dict[str, Any], config: StudioConfig) -> tuple[bool, dict[str, Any]]:
    """Validate Blender production output against technical, hierarchy, and Android budgets."""
    category = str(report.get("category", "PROP")).upper()
    subtype = str(report.get("subtype", "")).upper()
    budget_key = CATEGORY_TO_BUDGET_KEY.get(category, "prop")
    budget = config.android_budgets.get(budget_key, DEFAULT_FALLBACK_BUDGET)

    checks: dict[str, dict[str, Any]] = {}

    # 1. Polygon counts across LODs
    poly = report.get("polycount", {})
    lod0 = int(poly.get("lod0", 0))
    lod1 = int(poly.get("lod1", 0))
    lod2 = int(poly.get("lod2", 0))
    checks["polycount_lod0"] = {
        "pass": 0 < lod0 <= budget.lod0_max_tris,
        "actual": lod0,
        "limit": budget.lod0_max_tris,
    }
    checks["polycount_lod1"] = {
        "pass": 0 < lod1 <= budget.lod1_max_tris and lod1 <= lod0,
        "actual": lod1,
        "limit": budget.lod1_max_tris,
    }
    checks["polycount_lod2"] = {
        "pass": 0 < lod2 <= budget.lod2_max_tris and lod2 <= lod1,
        "actual": lod2,
        "limit": budget.lod2_max_tris,
    }

    # 2. Material count
    mat_count = int(report.get("material_count", 0))
    checks["material_budget"] = {
        "pass": 0 < mat_count <= budget.max_materials,
        "actual": mat_count,
        "limit": budget.max_materials,
    }

    # 3. Dimensions and grounding
    dims = report.get("dimensions_m", {})
    min_z = float(dims.get("min_z_m", 999.0))
    lx = float(dims.get("width_x_m", 0.0))
    ly = float(dims.get("length_y_m", 0.0))
    lz = float(dims.get("height_z_m", 0.0))
    checks["dimensions_valid"] = {
        "pass": lx > 0.05 and ly > 0.05 and lz > 0.05,
        "dimensions_m": dims,
    }
    checks["grounded_at_zero"] = {
        "pass": abs(min_z) <= 0.02,
        "min_z_m": min_z,
    }

    # 4. UV unwrapping
    checks["uv_unwrapped"] = {
        "pass": bool(report.get("uv_unwrapped", False)),
    }

    # 5. Vehicle hierarchy & axle pivots across 2-, 3-, and 4-wheelers
    if category == "VEH" and subtype in VEHICLE_EXPECTED_HIERARCHY:
        req_parts, req_pivots = VEHICLE_EXPECTED_HIERARCHY[subtype]
        parts = set(report.get("part_names", []))
        pivots = report.get("wheel_pivots", {})
        checks["vehicle_hierarchy"] = {
            "pass": req_parts.issubset(parts),
            "missing_parts": sorted(req_parts - parts),
        }
        checks["vehicle_wheel_pivots"] = {
            "pass": all(p in pivots for p in req_pivots),
            "pivots": pivots,
        }

    # 6. Required files exist & non-empty
    files = report.get("files", {})
    for key in ("blend", "fbx", "glb"):
        p = Path(files[key]) if files.get(key) else None
        checks[f"file_{key}"] = {
            "pass": bool(p and p.is_file() and p.stat().st_size > 0),
            "path": str(p) if p else None,
        }

    previews = [Path(p) for p in files.get("previews", [])]
    checks["turnaround_previews"] = {
        "pass": len(previews) >= 4 and all(p.is_file() and p.stat().st_size > 0 for p in previews),
        "count": len(previews),
    }

    colliders = [Path(p) for p in files.get("colliders", [])]
    checks["colliders_present"] = {
        "pass": len(colliders) >= 1 and all(p.is_file() and p.stat().st_size > 0 for p in colliders),
        "count": len(colliders),
    }

    # 7. Texture sizing & URP MaskMap presence
    textures = files.get("textures", {})
    tex_ok = True
    tex_details: dict[str, Any] = {}
    for t_name, t_path in textures.items():
        tp = Path(t_path)
        if not tp.is_file():
            tex_ok = False
            tex_details[t_name] = {"exists": False}
            continue
        info = inspect_texture(tp)
        within_budget = (
            info["power_of_two"]
            and info["width"] <= budget.max_texture_size
            and info["height"] <= budget.max_texture_size
        )
        if not within_budget:
            tex_ok = False
        tex_details[t_name] = {**info, "within_budget": within_budget}
    if textures:
        tex_ok = tex_ok and ("urp_mask_map" in textures)
    checks["textures_android_budget"] = {
        "pass": tex_ok if textures else False,
        "details": tex_details,
    }

    # 8. Mesh repair & rigging telemetry (when present in report)
    mesh_health = report.get("mesh_health")
    if isinstance(mesh_health, dict):
        checks["mesh_geometry_repair"] = {
            "pass": bool(mesh_health.get("repair_applied", False))
            and bool(mesh_health.get("normals_recalculated", False)),
            **mesh_health,
        }
    rig_info = report.get("rig")
    if isinstance(rig_info, dict) and rig_info.get("rigged"):
        rig_path = Path(rig_info["rigged_glb"]) if rig_info.get("rigged_glb") else None
        checks["rig_validation"] = {
            "pass": bool(rig_path and rig_path.is_file() and rig_path.stat().st_size > 0)
            and int(rig_info.get("bone_count", 0)) > 0
            and len(rig_info.get("actions", [])) >= 1,
            "bone_count": rig_info.get("bone_count"),
            "actions": rig_info.get("actions"),
        }

    overall_pass = all(c["pass"] for c in checks.values())
    return overall_pass, checks
