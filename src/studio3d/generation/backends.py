"""Pluggable local and free-cloud 3D generation backends."""

from __future__ import annotations

import importlib.util
import inspect
import json
import os
import shutil
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field

from studio3d.core.exceptions import JobExecutionError
from studio3d.core.logging_setup import get_logger
from studio3d.core.models import StudioConfig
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

    def is_available(self, config: StudioConfig) -> tuple[bool, str]:
        if self.get_remaining_quota_sec(config) < self.estimated_sec_per_call:
            return False, "Daily free Hugging Face ZeroGPU quota exhausted"
        if self.client_factory is not None:
            return True, f"Mocked/injected HF client ready ({' -> '.join(self.space_candidates)})"
        if importlib.util.find_spec("gradio_client") is None:
            return False, "Optional dependency 'gradio_client' is not installed"
        auth_note = (
            "HF_TOKEN detected"
            if os.environ.get("HF_TOKEN")
            else "anonymous IP limit (set HF_TOKEN env var for more free daily ZeroGPU quota)"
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

    def _run_trellis_community(self, client: Any, img_path: Path) -> Any:
        """Invoke trellis-community/TRELLIS (~120s free ZeroGPU budget) and return GLB output."""
        self._try_start_session(client)
        prep_raw = client.predict(image=self._wrap_file(img_path), api_name="/preprocess_image")
        prep_path = self._extract_file_path(prep_raw, prefer_model=False)
        active_img = prep_path if (prep_path is not None and prep_path.is_file()) else img_path

        return client.predict(
            image=self._wrap_file(active_img),
            seed=0,
            ss_guidance_strength=7.5,
            ss_sampling_steps=12,
            slat_guidance_strength=3.0,
            slat_sampling_steps=12,
            mesh_simplify=0.95,
            texture_size=1024,
            api_name="/generate_and_extract_glb",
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

    def _invoke_space(self, target_space: str, img_path: Path, download_dir: Path) -> Optional[Path]:
        """Connect to one HF Space and execute its schema-appropriate Image-to-3D call."""
        if self.client_factory is not None:
            client = self.client_factory(target_space)
        else:
            from gradio_client import Client  # type: ignore[import-not-found]

            download_dir.mkdir(parents=True, exist_ok=True)
            hf_token = os.environ.get("HF_TOKEN") or None
            client = Client(target_space, token=hf_token, download_files=str(download_dir))

        if not self._supports_api_name(client):
            raw = client.predict(str(img_path))
            return self._extract_file_path(raw, prefer_model=True)

        runners = {
            "trellis-community/TRELLIS": self._run_trellis_community,
            "TencentARC/InstantMesh": self._run_instantmesh,
            "frogleo/Image-to-3D": self._run_frogleo_image_to_3d,
            "microsoft/TRELLIS.2": self._run_trellis2,
            "VAST-AI/TripoSG": self._run_triposg,
        }
        runner = runners.get(target_space)
        if runner is not None:
            raw = runner(client, img_path)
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
        prepared = prepare_reference_image(request.reference_images[0], staging_dir / "prep")
        primary_img = prepared.path
        download_dir = staging_dir / "hf_downloads"
        errors: list[str] = []
        used_space: Optional[str] = None
        out_path: Optional[Path] = None

        for target_space in self.space_candidates:
            try:
                candidate = self._invoke_space(target_space, primary_img, download_dir)
                if candidate is None or not candidate.is_file() or candidate.stat().st_size == 0:
                    raise JobExecutionError(f"Space returned invalid or empty model file: {candidate}")
                out_path = candidate
                used_space = target_space
                break
            except Exception as exc:
                logger.warning("HF Space '%s' failed: %s", target_space, exc)
                errors.append(f"{target_space}: {exc}")

        if out_path is None or used_space is None:
            raise JobExecutionError(f"HF ZeroGPU failed ({'; '.join(errors)})")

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
