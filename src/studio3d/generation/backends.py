"""Pluggable local and free-cloud 3D generation backends."""

from __future__ import annotations

import importlib.util
import json
import shutil
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field

from studio3d.core.exceptions import JobExecutionError
from studio3d.core.logging_setup import get_logger
from studio3d.core.models import StudioConfig
from studio3d.generation.intake import AssetRequest, IntakeAnalysis

logger = get_logger("generation.backends")


class BackendResult(BaseModel):
    backend_name: str
    is_cloud: bool
    blender_mode: str  # "parametric" or "import"
    input_model_path: Optional[Path] = None
    ai_model_name: Optional[str] = None
    ai_model_version: Optional[str] = None
    source_license: str
    params: dict[str, Any] = Field(default_factory=dict)
    assumptions: list[str] = Field(default_factory=list)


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

        return BackendResult(
            backend_name=self.name,
            is_cloud=False,
            blender_mode="import",
            input_model_path=copied,
            ai_model_name=request.external_model_source or "ExternalWebSpace",
            ai_model_version=None,
            source_license=request.external_model_license,
            params=request.params,
            assumptions=list(analysis.reconstruction_assumptions),
        )


class HuggingFaceZeroGPUBackend(GenerationBackend):
    """Optional free Hugging Face Spaces ZeroGPU adapter via gradio_client with daily quota tracking."""

    name = "hf_zerogpu"
    is_cloud = True
    source_license = "MIT"

    def __init__(
        self,
        space_id: str = "microsoft/TRELLIS.2",
        estimated_sec_per_call: int = 60,
        client_factory: Optional[Any] = None,
    ) -> None:
        self.space_id = space_id
        self.estimated_sec_per_call = estimated_sec_per_call
        self.client_factory = client_factory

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
            return True, f"Mocked/injected HF client ready for {self.space_id}"
        if importlib.util.find_spec("gradio_client") is None:
            return False, "Optional dependency 'gradio_client' is not installed"
        return True, f"Hugging Face ZeroGPU adapter ready ({self.space_id})"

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

        if self.client_factory is not None:
            client = self.client_factory(self.space_id)
        else:
            from gradio_client import Client  # type: ignore[import-not-found]

            client = Client(self.space_id)

        staging_dir.mkdir(parents=True, exist_ok=True)
        out_path = Path(client.predict(str(request.reference_images[0])))
        if not out_path.is_file():
            raise JobExecutionError(f"HF Space did not return a valid model file: {out_path}")

        self._consume_quota(config, self.estimated_sec_per_call)
        staged_model = staging_dir / f"hf_raw{out_path.suffix.lower() or '.glb'}"
        shutil.copy2(out_path, staged_model)

        return BackendResult(
            backend_name=self.name,
            is_cloud=True,
            blender_mode="import",
            input_model_path=staged_model,
            ai_model_name=self.space_id,
            ai_model_version="ZeroGPU-Free",
            source_license=self.source_license,
            params=request.params,
            assumptions=list(analysis.reconstruction_assumptions),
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
