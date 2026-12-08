"""Generation router separating local/cloud backends and enforcing fallback."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from studio3d.core.exceptions import JobExecutionError
from studio3d.core.logging_setup import get_logger
from studio3d.core.models import StudioConfig
from studio3d.generation.backends import (
    BackendResult,
    BlenderParametricBackend,
    ExternalImportBackend,
    GenerationBackend,
    HuggingFaceZeroGPUBackend,
    LocalTripoSRBackend,
)
from studio3d.generation.intake import AssetRequest, IntakeAnalysis, analyze_request

logger = get_logger("generation.router")


class GenerationRouter:
    """Evaluates requests, enforces free-first & cloud rules, and runs with fallback."""

    def __init__(
        self,
        config: StudioConfig,
        backends: Optional[list[GenerationBackend]] = None,
    ) -> None:
        self.config = config
        default_backends: list[GenerationBackend] = [
            BlenderParametricBackend(),
            ExternalImportBackend(),
            HuggingFaceZeroGPUBackend(),
            LocalTripoSRBackend(),
        ]
        self.backends: dict[str, GenerationBackend] = {
            b.name: b for b in (backends if backends is not None else default_backends)
        }

    def list_backend_status(self) -> dict[str, dict[str, Any]]:
        status: dict[str, dict[str, Any]] = {}
        for name, backend in self.backends.items():
            ok, reason = backend.is_available(self.config)
            status[name] = {
                "available": ok,
                "is_cloud": backend.is_cloud,
                "license": backend.source_license,
                "reason": reason,
            }
        return status

    def analyze(self, request: AssetRequest) -> IntakeAnalysis:
        avail_map = {name: b.is_available(self.config) for name, b in self.backends.items()}
        return analyze_request(request, self.config, avail_map)

    def generate(self, request: AssetRequest, staging_dir: Path) -> tuple[IntakeAnalysis, BackendResult]:
        """Analyze request and execute the best available backend with automatic fallback."""
        if self.config.generation.allow_paid_apis:
            logger.warning("allow_paid_apis is enabled, though only free backends are registered.")

        analysis = self.analyze(request)
        if not analysis.is_valid:
            raise JobExecutionError(f"Invalid asset request: {'; '.join(analysis.warnings)}")

        errors: list[str] = []
        for backend_name in analysis.fallback_chain:
            backend = self.backends.get(backend_name)
            if backend is None:
                errors.append(f"{backend_name}: not registered")
                continue
            if backend.is_cloud and not request.allow_cloud:
                errors.append(f"{backend_name}: skipped because allow_cloud=False")
                continue
            ok, reason = backend.is_available(self.config)
            if not ok:
                errors.append(f"{backend_name}: unavailable ({reason})")
                continue
            try:
                logger.info("Executing generation backend '%s' (is_cloud=%s)", backend_name, backend.is_cloud)
                result = backend.generate(request, analysis, staging_dir, self.config)
                if errors:
                    result.fallback_reason = "; ".join(errors)
                return analysis, result
            except Exception as exc:
                logger.warning("Backend '%s' failed (%s); trying fallback", backend_name, exc)
                errors.append(f"{backend_name}: {exc}")

        raise JobExecutionError(f"All generation backends failed: {'; '.join(errors)}")
