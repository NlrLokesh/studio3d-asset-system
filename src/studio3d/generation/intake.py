"""Asset request intake analysis, image validation, and assumption disclosure."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field

from studio3d.core.models import StudioConfig

RECOMMENDED_VEHICLE_VIEWS = ["side", "front_3q", "rear_3q", "top_3q"]
RECOMMENDED_GENERIC_VIEWS = ["front", "side", "back"]


class AssetRequest(BaseModel):
    category: str = "VEH"
    subtype: str = "BIKE"
    name: str
    description: str = ""
    reference_images: list[Path] = Field(default_factory=list)
    view_angles: list[str] = Field(default_factory=list)
    external_model_path: Optional[Path] = None
    external_model_source: Optional[str] = None  # e.g. "TRELLIS.2", "TripoSG"
    external_model_license: str = "MIT"
    preferred_backend: Optional[str] = None
    allow_cloud: bool = True
    target_length_m: Optional[float] = None
    params: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    target_platform: str = "Android"


class IntakeAnalysis(BaseModel):
    is_valid: bool
    category: str
    subtype: str
    image_count: int
    image_resolutions: list[dict[str, Any]] = Field(default_factory=list)
    has_text_description: bool
    has_external_model: bool
    missing_views: list[str] = Field(default_factory=list)
    recommended_additional_views: list[str] = Field(default_factory=list)
    reconstruction_assumptions: list[str] = Field(default_factory=list)
    is_exact_replica: bool = False
    recommended_backend: str
    fallback_chain: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def analyze_request(
    request: AssetRequest,
    config: StudioConfig,
    available_backends: dict[str, tuple[bool, str]],
) -> IntakeAnalysis:
    """Inspect reference images/text/external model and select generation strategy honestly."""
    cat = request.category.strip().upper()
    sub = request.subtype.strip().upper()
    warnings: list[str] = []
    resolutions: list[dict[str, Any]] = []
    valid = True

    for img_path in request.reference_images:
        if not img_path.is_file():
            warnings.append(f"Reference image not found: {img_path}")
            valid = False
            continue
        try:
            with Image.open(img_path) as im:
                w, h = im.size
                resolutions.append({"path": str(img_path), "width": w, "height": h})
                if min(w, h) < 256:
                    warnings.append(
                        f"Low-resolution reference image ({w}x{h}) at {img_path.name}; details will be approximate."
                    )
        except (UnidentifiedImageError, OSError) as exc:
            warnings.append(f"Invalid image file {img_path}: {exc}")
            valid = False

    has_external = False
    if request.external_model_path is not None:
        if request.external_model_path.is_file():
            has_external = True
        else:
            warnings.append(f"External 3D model file not found: {request.external_model_path}")
            valid = False

    has_text = bool(request.description.strip())
    if not request.reference_images and not has_text and not has_external:
        warnings.append("Request provides no reference images, text description, or external 3D model.")

    expected_views = RECOMMENDED_VEHICLE_VIEWS if cat == "VEH" else RECOMMENDED_GENERIC_VIEWS
    provided_views = {v.strip().lower() for v in request.view_angles if v.strip()}
    img_count = len(resolutions)

    missing_views: list[str] = []
    assumptions: list[str] = []

    if has_external:
        assumptions.append(
            f"External AI/source model ({request.external_model_source or 'unverified'}) treated as approximate geometry; Blender cleanup, scaling, and PBR baking will be applied."
        )
    elif img_count == 0:
        missing_views = list(expected_views)
        assumptions.append(
            "No reference photos provided: geometry generated purely from parametric template and/or text specification (approximate design, not an exact replica)."
        )
    elif img_count == 1:
        missing_views = [v for v in expected_views if v not in provided_views] or list(expected_views[1:])
        assumptions.append(
            "Single reference photo cannot reveal hidden surfaces (opposite side, rear, top, underside) or exact real-world dimensions."
        )
        assumptions.append(
            "Symmetrical / parametric reconstruction assumptions applied for unseen surfaces; output is an approximate model, NOT an exact replica."
        )
    else:
        if provided_views:
            missing_views = [v for v in expected_views if v not in provided_views]
        elif img_count < len(expected_views):
            missing_views = expected_views[img_count:]
        if missing_views:
            assumptions.append(
                f"Unphotographed angles ({', '.join(missing_views)}) inferred via symmetry and category proportions."
            )

    if cat == "VEH" and request.target_length_m is None:
        assumptions.append("No explicit length provided; standard category dimensions assumed (e.g., ~2.05m motorcycle).")

    # Backend selection respecting free-first & hardware realism.
    if request.preferred_backend:
        rec = request.preferred_backend
    elif has_external:
        rec = "external_import"
    elif cat == "VEH" and sub == "BIKE":
        # Vehicles needing separated rolling/steering parts always anchor on blender_parametric.
        rec = "blender_parametric"
    elif img_count >= 1 and request.allow_cloud and available_backends.get("hf_zerogpu", (False, ""))[0]:
        rec = "hf_zerogpu"
    else:
        rec = "blender_parametric"

    fallback_chain = [rec]
    if request.allow_cloud and "hf_zerogpu" not in fallback_chain and img_count >= 1 and not has_external:
        if available_backends.get("hf_zerogpu", (False, ""))[0]:
            fallback_chain.append("hf_zerogpu")
    if "blender_parametric" not in fallback_chain:
        fallback_chain.append("blender_parametric")

    return IntakeAnalysis(
        is_valid=valid,
        category=cat,
        subtype=sub,
        image_count=img_count,
        image_resolutions=resolutions,
        has_text_description=has_text,
        has_external_model=has_external,
        missing_views=missing_views,
        recommended_additional_views=list(missing_views),
        reconstruction_assumptions=assumptions,
        is_exact_replica=False,
        recommended_backend=rec,
        fallback_chain=fallback_chain,
        warnings=warnings,
    )
