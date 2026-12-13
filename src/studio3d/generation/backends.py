"""Pluggable local and free-cloud 3D generation backends."""

from __future__ import annotations

import importlib.util
import inspect
import json
import os
import shutil
from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field

from studio3d.core.exceptions import JobExecutionError
from studio3d.core.logging_setup import get_logger
from studio3d.core.models import StudioConfig
from studio3d.generation.hf_auth import resolve_hf_token
from studio3d.generation.image_prep import prepare_reference_image
from studio3d.generation.intake import AssetRequest, IntakeAnalysis

logger = get_logger("generation.backends")


class BackendResult(BaseModel):
    backend_name: str
    is_cloud: bool
    blender_mode: str  # "parametric" or "import"
    input_model_path: Optional[Path] = None
    projection_image_path: Optional[Path] = None
    ai_model_name: Optional[str] = None
    ai_model_version: Optional[str] = None
    source_license: str
    params: dict[str, Any] = Field(default_factory=dict)
    assumptions: list[str] = Field(default_factory=list)
    fallback_reason: Optional[str] = None


class GenerationBackend(ABC):
    """Abstract base for all local and cloud 3D generation backends."""

    name: str
    is_cloud: bool
    source_license: str

    @abstractmethod
    def is_available(self, config: StudioConfig) -> tuple[bool, str]:
        """Return (available, reason) without making paid calls."""

    @abstractmethod
    def generate(
        self,
        request: AssetRequest,
        analysis: IntakeAnalysis,
        staging_dir: Path,
        config: StudioConfig,
    ) -> BackendResult:
        """Produce either a parametric spec or an intermediate 3D file for Blender refinement."""


class BlenderParametricBackend(GenerationBackend):
    """Offline, zero-cost Blender 5.3 procedural/parametric assembly backend."""

    name = "blender_parametric"
    is_cloud = False
    source_license = "Custom-Original"

    def is_available(self, config: StudioConfig) -> tuple[bool, str]:
        if Path(config.blender_exe).is_file():
            return True, "Offline Blender 5.3 parametric engine ready"
        return False, f"Blender executable not found at {config.blender_exe}"

    def generate(
        self,
        request: AssetRequest,
        analysis: IntakeAnalysis,
        staging_dir: Path,
        config: StudioConfig,
    ) -> BackendResult:
        staging_dir.mkdir(parents=True, exist_ok=True)
        recipe = {
            "category": analysis.category,
            "subtype": analysis.subtype,
            "name": request.name,
            "description": request.description,
            "params": request.params,
            "assumptions": analysis.reconstruction_assumptions,
        }
        recipe_path = staging_dir / "parametric_recipe.json"
        recipe_path.write_text(json.dumps(recipe, indent=2), encoding="utf-8")

        return BackendResult(
            backend_name=self.name,
            is_cloud=self.is_cloud,
            blender_mode="parametric",
            input_model_path=recipe_path,
            ai_model_name=None,
            ai_model_version=None,
            source_license=self.source_license,
            params=request.params,
            assumptions=list(analysis.reconstruction_assumptions),
        )


class ExternalImportBackend(GenerationBackend):
    """Ingests pre-generated .glb/.gltf/.obj/.fbx models from free web Spaces (e.g. TRELLIS.2)."""

    name = "external_import"
    is_cloud = False
    source_license = "MIT"

    SUPPORTED_EXTS = {".glb", ".gltf", ".obj", ".fbx"}

    def is_available(self, config: StudioConfig) -> tuple[bool, str]:
        return True, "Local external 3D model importer ready"

    def generate(
        self,
        request: AssetRequest,
        analysis: IntakeAnalysis,
        staging_dir: Path,
        config: StudioConfig,
    ) -> BackendResult:
        src = request.external_model_path
        if src is None or not src.is_file():
            raise JobExecutionError("external_import requires an existing external_model_path")
        if src.suffix.lower() not in self.SUPPORTED_EXTS:
            raise JobExecutionError(f"Unsupported external model extension: {src.suffix}")

        staging_dir.mkdir(parents=True, exist_ok=True)
        copied = staging_dir / f"external_raw{src.suffix.lower()}"
        shutil.copy2(src, copied)
        proj_path: Optional[Path] = None
        if request.reference_images:
            prep = prepare_reference_image(request.reference_images[0], staging_dir / "prep")
            proj_path = prep.texproj_path

        return BackendResult(
            backend_name=self.name,
            is_cloud=False,
            blender_mode="import",
            input_model_path=copied,
            projection_image_path=proj_path,
            ai_model_name=request.external_model_source or "ExternalWebSpace",
            ai_model_version=None,
            source_license=request.external_model_license,
            params=request.params,
            assumptions=list(analysis.reconstruction_assumptions),
        )


class HuggingFaceZeroGPUBackend(GenerationBackend):
    """Free Hugging Face Spaces ZeroGPU adapter (TRELLIS.2 -> TripoSG fallback) via gradio_client."""

    name = "hf_zerogpu"
    is_cloud = True
    source_license = "MIT"
    DEFAULT_SPACES: tuple[str, ...] = (
        "trellis-community/TRELLIS",
        "tencent/Hunyuan3D-2mv",
        "TencentARC/InstantMesh",
        "frogleo/Image-to-3D",
    )
    MODEL_EXTENSIONS: tuple[str, ...] = (".glb", ".gltf", ".fbx", ".obj", ".ply")

    def __init__(
        self,
        space_id: str = "trellis-community/TRELLIS",
        estimated_sec_per_call: int = 60,
        client_factory: Optional[Any] = None,
        space_candidates: Optional[list[str] | tuple[str, ...]] = None,
    ) -> None:
        self.space_id = space_id
        self.estimated_sec_per_call = estimated_sec_per_call
        self.client_factory = client_factory
        if space_candidates is not None:
            self.space_candidates = tuple(space_candidates)
        elif space_id == self.DEFAULT_SPACES[0]:
            self.space_candidates = self.DEFAULT_SPACES
        else:
            self.space_candidates = (space_id,)

    @staticmethod
    def _quota_file(config: StudioConfig) -> Path:
        return Path(config.vault_root) / "staging" / "hf_zerogpu_quota.json"

    def get_remaining_quota_sec(self, config: StudioConfig) -> int:
        limit = config.generation.hf_zerogpu_daily_limit_sec
        q_file = self._quota_file(config)
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if not q_file.is_file():
            return limit
        try:
            data = json.loads(q_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return limit
        if data.get("date") != today:
            return limit
        used = int(data.get("used_sec", 0))
        return max(0, limit - used)

    def _consume_quota(self, config: StudioConfig, seconds: int) -> None:
        q_file = self._quota_file(config)
        q_file.parent.mkdir(parents=True, exist_ok=True)
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        used = 0
        if q_file.is_file():
            try:
                old = json.loads(q_file.read_text(encoding="utf-8"))
                if old.get("date") == today:
                    used = int(old.get("used_sec", 0))
            except (OSError, json.JSONDecodeError):
                used = 0
        q_file.write_text(
            json.dumps({"date": today, "used_sec": used + seconds}, indent=2),
            encoding="utf-8",
        )

    @classmethod
    def get_server_cooldown_info(cls, config: StudioConfig) -> dict[str, Any]:
        """Return whether HF remote ZeroGPU server rejected this account/IP within the 24h rolling window."""
        q_file = cls._quota_file(config)
        if not q_file.is_file():
            return {"in_cooldown": False, "cooldown_until": None, "remaining_sec": 0}
        try:
            data = json.loads(q_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"in_cooldown": False, "cooldown_until": None, "remaining_sec": 0}
        until = data.get("server_cooldown_until")
        if not until:
            return {"in_cooldown": False, "cooldown_until": None, "remaining_sec": 0}
        try:
            dt = datetime.fromisoformat(str(until).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            rem = int((dt - datetime.now(timezone.utc)).total_seconds())
            if rem > 0:
                return {"in_cooldown": True, "cooldown_until": dt.isoformat(), "remaining_sec": rem}
        except ValueError:
            pass
        return {"in_cooldown": False, "cooldown_until": None, "remaining_sec": 0}

    @classmethod
    def _record_server_cooldown(cls, config: StudioConfig, hours: int = 24) -> str:
        """Persist HF's rolling 24h server cooldown timestamp into hf_zerogpu_quota.json."""
        q_file = cls._quota_file(config)
        q_file.parent.mkdir(parents=True, exist_ok=True)
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        data: dict[str, Any] = {"date": today, "used_sec": 0}
        if q_file.is_file():
            try:
                old = json.loads(q_file.read_text(encoding="utf-8"))
                if old.get("date") == today:
                    data["used_sec"] = int(old.get("used_sec", 0))
            except (OSError, json.JSONDecodeError):
                pass
        until = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()
        data["server_cooldown_until"] = until
        q_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return until

    @classmethod
    def reset_daily_quota(cls, config: StudioConfig) -> int:
        """Reset today's local ZeroGPU quota tracker and server cooldown timestamp."""
        q_file = cls._quota_file(config)
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        q_file.parent.mkdir(parents=True, exist_ok=True)
        q_file.write_text(
            json.dumps({"date": today, "used_sec": 0, "server_cooldown_until": None}, indent=2),
            encoding="utf-8",
        )
        return config.generation.hf_zerogpu_daily_limit_sec

    def is_available(self, config: StudioConfig) -> tuple[bool, str]:
        cd = self.get_server_cooldown_info(config)
        if cd["in_cooldown"]:
            hrs = max(1, round(cd["remaining_sec"] / 3600))
            return False, f"HF Server 24h ZeroGPU limit reached (~{hrs}h left)"
        if self.get_remaining_quota_sec(config) < self.estimated_sec_per_call:
            return False, "Daily free Hugging Face ZeroGPU quota exhausted"
        if self.client_factory is not None:
            return True, f"Mocked/injected HF client ready ({' -> '.join(self.space_candidates)})"
        if importlib.util.find_spec("gradio_client") is None:
            return False, "Optional dependency 'gradio_client' is not installed"
        auth_note = (
            "HF_TOKEN configured"
            if resolve_hf_token(config)
            else "anonymous IP limit (save free HF_TOKEN in Tab 7 for 360° TRELLIS/Hunyuan3D-2mv)"
        )
        return True, f"Hugging Face ZeroGPU adapter ready ({' -> '.join(self.space_candidates)}; {auth_note})"

    @staticmethod
    def _wrap_file(path: Path) -> Any:
        """Wrap a local file path using gradio_client.handle_file when available."""
        if importlib.util.find_spec("gradio_client") is not None:
            from gradio_client import handle_file  # type: ignore[import-not-found]

            return handle_file(str(path))
        return str(path)

    @classmethod
    def _extract_file_path(cls, result: Any, prefer_model: bool = True) -> Optional[Path]:
        """Normalize Gradio str, dict(path/value), or tuple/list outputs into a Path."""
        if isinstance(result, Path):
            return result
        if isinstance(result, str) and result.strip():
            return Path(result)
        if isinstance(result, dict):
            for key in ("path", "value", "url"):
                if key in result and result[key]:
                    extracted = cls._extract_file_path(result[key], prefer_model=prefer_model)
                    if extracted is not None:
                        return extracted
            return None
        if isinstance(result, (tuple, list)):
            candidates = [cls._extract_file_path(item, prefer_model=prefer_model) for item in result]
            valid = [p for p in candidates if p is not None]
            if not valid:
                return None
            # Prefer paths that already exist on the local filesystem (e.g., downloaded Gradio files)
            # over server-relative URL strings like '/static/.../white_mesh.glb'.
            existing = [p for p in valid if p.is_file() and p.stat().st_size > 0]
            pool = existing if existing else valid
            if prefer_model:
                for ext in cls.MODEL_EXTENSIONS:
                    for p in pool:
                        if p.suffix.lower() == ext:
                            return p
            return pool[0]
        return None

    @staticmethod
    def _supports_api_name(client: Any) -> bool:
        """Detect whether client.predict accepts Gradio api_name keyword calls."""
        try:
            sig = inspect.signature(client.predict)
        except (TypeError, ValueError):
            return False
        return "api_name" in sig.parameters or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )

    @staticmethod
    def _try_start_session(client: Any) -> None:
        """Initialize Gradio per-session scratch state when the Space exposes /start_session."""
        try:
            client.predict(api_name="/start_session")
        except Exception as exc:
            logger.debug("Optional /start_session skipped: %s", exc)

    def _run_trellis_community(
        self,
        client: Any,
        img_path: Path,
        extra_images: Optional[list[Path]] = None,
        view_angles: Optional[list[str]] = None,
    ) -> Any:
        """Invoke trellis-community/TRELLIS (single or multi-image) and return GLB output."""
        self._try_start_session(client)
        prep_raw = client.predict(image=self._wrap_file(img_path), api_name="/preprocess_image")
        prep_path = self._extract_file_path(prep_raw, prefer_model=False)
        active_img = prep_path if (prep_path is not None and prep_path.is_file()) else img_path

        multiimages_payload: list[dict[str, Any]] = []
        if extra_images:
            gallery_in = [{"image": self._wrap_file(p), "caption": None} for p in extra_images[:3]]
            try:
                prep_multi = client.predict(images=gallery_in, api_name="/preprocess_images")
                if isinstance(prep_multi, list):
                    for item in prep_multi:
                        ep = self._extract_file_path(item, prefer_model=False)
                        if ep is not None and ep.is_file():
                            multiimages_payload.append({"image": self._wrap_file(ep), "caption": None})
            except Exception as exc:
                logger.debug("TRELLIS /preprocess_images skipped (%s); falling back to single image", exc)

        return client.predict(
            image=self._wrap_file(active_img),
            multiimages=multiimages_payload,
            seed=0,
            ss_guidance_strength=7.5,
            ss_sampling_steps=12,
            slat_guidance_strength=3.0,
            slat_sampling_steps=12,
            multiimage_algo="stochastic",
            mesh_simplify=0.95,
            texture_size=1024,
            api_name="/generate_and_extract_glb",
        )

    def _run_hunyuan2mv(
        self,
        client: Any,
        img_path: Path,
        extra_images: Optional[list[Path]] = None,
        view_angles: Optional[list[str]] = None,
    ) -> Any:
        """Invoke tencent/Hunyuan3D-2mv multi-view textured GLB generator."""
        all_imgs = [img_path, *(extra_images or [])]
        views = [v.strip().lower() for v in (view_angles or [])]
        slots: dict[str, Optional[Path]] = {"front": None, "back": None, "left": None, "right": None}
        unassigned: list[Path] = []
        for idx, p in enumerate(all_imgs):
            v = views[idx] if idx < len(views) else ""
            if "front" in v and slots["front"] is None:
                slots["front"] = p
            elif "back" in v or "rear" in v and slots["back"] is None:
                slots["back"] = p
            elif ("left" in v or "side" in v) and slots["left"] is None:
                slots["left"] = p
            elif "right" in v and slots["right"] is None:
                slots["right"] = p
            else:
                unassigned.append(p)
        for slot_name in ("front", "left", "back", "right"):
            if slots[slot_name] is None and unassigned:
                slots[slot_name] = unassigned.pop(0)
        hero = slots["front"] or img_path
        return client.predict(
            image=self._wrap_file(hero),
            mv_image_front=self._wrap_file(slots["front"]) if slots["front"] else None,
            mv_image_back=self._wrap_file(slots["back"]) if slots["back"] else None,
            mv_image_left=self._wrap_file(slots["left"]) if slots["left"] else None,
            mv_image_right=self._wrap_file(slots["right"]) if slots["right"] else None,
            steps=15,
            guidance_scale=5.0,
            seed=1234,
            octree_resolution=256,
            check_box_rembg=True,
            api_name="/generation_all",
        )

    def _run_instantmesh(self, client: Any, img_path: Path) -> Any:
        """Invoke TencentARC/InstantMesh (~60s/step ZeroGPU budget) preprocess -> MVS -> make3d."""
        prep_raw = client.predict(
            input_image=self._wrap_file(img_path),
            do_remove_background=True,
            api_name="/preprocess",
        )
        prep_path = self._extract_file_path(prep_raw, prefer_model=False)
        active_img = prep_path if (prep_path is not None and prep_path.is_file()) else img_path

        client.predict(
            input_image=self._wrap_file(active_img),
            sample_steps=50,
            sample_seed=42,
            api_name="/generate_mvs",
        )
        return client.predict(api_name="/make3d")

    def _run_frogleo_image_to_3d(self, client: Any, img_path: Path) -> Any:
        """Invoke frogleo/Image-to-3D (free Hunyuan3D-2 shape endpoint without ZeroGPU quota limits)."""
        return client.predict(
            image=self._wrap_file(img_path),
            steps=12,
            guidance_scale=5.5,
            seed=1234,
            octree_resolution=320,
            num_chunks=8000,
            target_face_num=16000,
            randomize_seed=True,
            api_name="/gen_shape",
        )

    def _run_trellis2(self, client: Any, img_path: Path) -> Any:
        """Invoke microsoft/TRELLIS.2 preprocess + Android-budgeted GLB generation."""
        self._try_start_session(client)
        prep_raw = client.predict(input=self._wrap_file(img_path), api_name="/preprocess_image")
        prep_path = self._extract_file_path(prep_raw, prefer_model=False)
        active_img = prep_path if (prep_path is not None and prep_path.is_file()) else img_path

        return client.predict(
            image=self._wrap_file(active_img),
            seed=0,
            resolution="512",
            ss_guidance_strength=7.5,
            ss_guidance_rescale=0.7,
            ss_sampling_steps=12,
            ss_rescale_t=5.0,
            shape_slat_guidance_strength=7.5,
            shape_slat_guidance_rescale=0.5,
            shape_slat_sampling_steps=12,
            shape_slat_rescale_t=3.0,
            tex_slat_guidance_strength=1.0,
            tex_slat_guidance_rescale=0.0,
            tex_slat_sampling_steps=12,
            tex_slat_rescale_t=3.0,
            decimation_target=100000,
            texture_size=1024,
            api_name="/generate_glb",
        )

    def _run_triposg(self, client: Any, img_path: Path) -> Any:
        """Invoke VAST-AI/TripoSG segmentation, mesh generation, and optional texture baking."""
        self._try_start_session(client)
        seg_raw = client.predict(image=self._wrap_file(img_path), api_name="/run_segmentation")
        seg_path = self._extract_file_path(seg_raw, prefer_model=False)
        active_img = seg_path if (seg_path is not None and seg_path.is_file()) else img_path

        mesh_raw = client.predict(
            image=self._wrap_file(active_img),
            seed=0,
            num_inference_steps=50,
            guidance_scale=7.0,
            simplify=True,
            target_face_num=100000,
            api_name="/image_to_3d",
        )
        mesh_path = self._extract_file_path(mesh_raw, prefer_model=True)
        if mesh_path is None or not mesh_path.is_file():
            return mesh_raw

        try:
            tex_raw = client.predict(
                image=self._wrap_file(active_img),
                mesh_path=self._wrap_file(mesh_path),
                seed=0,
                api_name="/run_texture",
            )
            tex_path = self._extract_file_path(tex_raw, prefer_model=True)
            if tex_path is not None and tex_path.is_file():
                return tex_path
        except Exception as exc:
            logger.warning("TripoSG texture pass skipped (%s); using untextured mesh", exc)
        return mesh_path

    def _invoke_space(
        self,
        target_space: str,
        img_path: Path,
        download_dir: Path,
        config: Optional[StudioConfig] = None,
        extra_images: Optional[list[Path]] = None,
        view_angles: Optional[list[str]] = None,
    ) -> Optional[Path]:
        """Connect to one HF Space and execute its schema-appropriate Image-to-3D call."""
        if self.client_factory is not None:
            client = self.client_factory(target_space)
        else:
            from gradio_client import Client  # type: ignore[import-not-found]

            download_dir.mkdir(parents=True, exist_ok=True)
            hf_token = resolve_hf_token(config)
            client = Client(target_space, token=hf_token, download_files=str(download_dir))

        if not self._supports_api_name(client):
            raw = client.predict(str(img_path))
            return self._extract_file_path(raw, prefer_model=True)

        if target_space == "trellis-community/TRELLIS":
            raw = self._run_trellis_community(client, img_path, extra_images=extra_images, view_angles=view_angles)
        elif target_space == "tencent/Hunyuan3D-2mv":
            raw = self._run_hunyuan2mv(client, img_path, extra_images=extra_images, view_angles=view_angles)
        elif target_space == "TencentARC/InstantMesh":
            raw = self._run_instantmesh(client, img_path)
        elif target_space == "frogleo/Image-to-3D":
            raw = self._run_frogleo_image_to_3d(client, img_path)
        elif target_space == "microsoft/TRELLIS.2":
            raw = self._run_trellis2(client, img_path)
        elif target_space == "VAST-AI/TripoSG":
            raw = self._run_triposg(client, img_path)
        else:
            raw = client.predict(image=self._wrap_file(img_path), api_name="/predict")
        return self._extract_file_path(raw, prefer_model=True)

    def generate(
        self,
        request: AssetRequest,
        analysis: IntakeAnalysis,
        staging_dir: Path,
        config: StudioConfig,
    ) -> BackendResult:
        ok, reason = self.is_available(config)
        if not ok:
            raise JobExecutionError(f"hf_zerogpu unavailable: {reason}")
        if not request.reference_images:
            raise JobExecutionError("hf_zerogpu requires at least one reference image")

        staging_dir.mkdir(parents=True, exist_ok=True)
        prep_dir = staging_dir / "prep"
        prepared_list = [prepare_reference_image(p, prep_dir) for p in request.reference_images]
        prepared = prepared_list[0]
        primary_img = prepared.path
        extra_imgs = [pr.path for pr in prepared_list[1:]]
        download_dir = staging_dir / "hf_downloads"
        errors: list[str] = []
        used_space: Optional[str] = None
        out_path: Optional[Path] = None

        for target_space in self.space_candidates:
            # Hunyuan3D-2mv only improves on multi-view input; skip it when only 1 single photo is supplied.
            if target_space == "tencent/Hunyuan3D-2mv" and not extra_imgs and self.client_factory is None:
                continue
            try:
                candidate = self._invoke_space(
                    target_space,
                    primary_img,
                    download_dir,
                    config=config,
                    extra_images=extra_imgs,
                    view_angles=request.view_angles,
                )
                if candidate is None or not candidate.is_file() or candidate.stat().st_size == 0:
                    raise JobExecutionError(f"Space returned invalid or empty model file: {candidate}")
                out_path = candidate
                used_space = target_space
                break
            except Exception as exc:
                logger.warning("HF Space '%s' failed: %s", target_space, exc)
                errors.append(f"{target_space}: {exc}")

        if out_path is None or used_space is None:
            joined = "; ".join(errors)
            low = joined.lower()
            if "zerogpu" in low and any(k in low for k in ("exceeded", "limit", "quota")):
                self._record_server_cooldown(config, hours=24)
            raise JobExecutionError(f"HF ZeroGPU failed ({joined})")

        self._consume_quota(config, self.estimated_sec_per_call)
        staged_model = staging_dir / f"hf_raw{out_path.suffix.lower() or '.glb'}"
        shutil.copy2(out_path, staged_model)

        assumptions = list(analysis.reconstruction_assumptions)
        if prepared.was_grid_cropped:
            assumptions.append(prepared.notes)

        return BackendResult(
            backend_name=self.name,
            is_cloud=True,
            blender_mode="import",
            input_model_path=staged_model,
            projection_image_path=prepared.texproj_path,
            ai_model_name=used_space,
            ai_model_version="ZeroGPU-Free",
            source_license=self.source_license,
            params=request.params,
            assumptions=assumptions,
        )


class LocalTripoSRBackend(GenerationBackend):
    """Optional experimental local CPU TripoSR backend (only active if torch + tsr installed)."""

    name = "local_cpu_triposr"
    is_cloud = False
    source_license = "MIT"

    def is_available(self, config: StudioConfig) -> tuple[bool, str]:
        has_torch = importlib.util.find_spec("torch") is not None
        has_tsr = importlib.util.find_spec("tsr") is not None
        if not (has_torch and has_tsr):
            return False, "Optional local TripoSR dependencies (torch, tsr) are not installed"
        return True, "Local CPU TripoSR available (slow CPU inference)"

    def generate(
        self,
        request: AssetRequest,
        analysis: IntakeAnalysis,
        staging_dir: Path,
        config: StudioConfig,
    ) -> BackendResult:
        ok, reason = self.is_available(config)
        if not ok:
            raise JobExecutionError(f"local_cpu_triposr unavailable: {reason}")
        raise JobExecutionError("Local TripoSR runtime invocation requires model weights setup")
