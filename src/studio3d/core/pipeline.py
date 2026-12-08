"""End-to-end production orchestrator connecting GenerationRouter, BlenderRunner, QA, and AssetLibrary."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from studio3d.blender_engine.runner import BlenderRunner
from studio3d.core.exceptions import JobExecutionError
from studio3d.core.jobs import JobManager
from studio3d.core.logging_setup import get_logger
from studio3d.core.models import AssetRecord, JobRecord, LifecycleState, StudioConfig
from studio3d.generation.intake import AssetRequest
from studio3d.generation.router import GenerationRouter
from studio3d.qa.validators import CATEGORY_TO_BUDGET_KEY, DEFAULT_FALLBACK_BUDGET, validate_blender_output
from studio3d.registry.asset_library import AssetLibrary
from studio3d.registry.database import DatabaseManager
from studio3d.registry.storage import VaultStorage

logger = get_logger("pipeline")


class ProductionPipeline:
    """Orchestrates Intake -> Generation -> Blender 5.3 -> QA -> Permanent Registration."""

    def __init__(
        self,
        config: StudioConfig,
        router: Optional[GenerationRouter] = None,
        blender_runner: Optional[BlenderRunner] = None,
    ) -> None:
        self.config = config
        self.storage = VaultStorage(config.vault_root)
        self.db = DatabaseManager(self.storage.db_path)
        self.library = AssetLibrary(self.storage, self.db)
        self.jobs = JobManager(self.db)
        self.router = router or GenerationRouter(config)
        self.blender = blender_runner or BlenderRunner(config)

    def prepare_produce_job(
        self,
        request: AssetRequest,
        existing_asset_id: Optional[str] = None,
    ) -> tuple[AssetRecord, JobRecord]:
        """Register/fetch asset identity and mint a QUEUED job synchronously before execution."""
        self.storage.initialize_vault()
        self.db.initialize()

        if existing_asset_id:
            asset = self.library.get_asset(existing_asset_id)
        else:
            asset = self.library.create_asset(
                category=request.category,
                subtype=request.subtype,
                name=request.name,
                description=request.description,
                tags=request.tags,
            )

        job = self.jobs.create_job(
            job_type="produce_asset",
            asset_uuid=asset.asset_uuid,
            payload={"asset_id": asset.asset_id, "name": request.name},
        )
        return asset, job

    def execute_produce_job(
        self,
        asset: AssetRecord,
        job: JobRecord,
        request: AssetRequest,
        bake_resolution: int = 512,
        bake_samples: int = 8,
        preview_size: int = 512,
        auto_approve_if_passed: bool = True,
        change_notes: str = "",
    ) -> dict[str, Any]:
        """Execute an already-queued production job through Blender, QA, and immutable commit."""

        def _execute(_job: Any) -> dict[str, Any]:
            staging = self.storage.allocate_job_staging(job.job_id)
            gen_dir = staging / "generated"
            blend_dir = staging / "blender_out"

            analysis, gen_res = self.router.generate(request, gen_dir)

            budget_key = CATEGORY_TO_BUDGET_KEY.get(analysis.category, "prop")
            budget = self.config.android_budgets.get(budget_key, DEFAULT_FALLBACK_BUDGET)

            spec_params = dict(gen_res.params)
            if request.name or request.description:
                spec_params.setdefault("_request_text", f"{request.name} {request.description}".strip())

            blender_spec: dict[str, Any] = {
                "mode": gen_res.blender_mode,
                "category": analysis.category,
                "subtype": analysis.subtype,
                "asset_name": asset.asset_id,
                "output_dir": str(blend_dir),
                "target_length_m": request.target_length_m,
                "params": spec_params,
                "bake_textures": True,
                "bake_resolution": bake_resolution,
                "bake_samples": bake_samples,
                "preview_size": preview_size,
                "render_previews": True,
                "generate_lods": True,
                "generate_colliders": True,
                "budgets": budget.model_dump(),
            }
            if gen_res.blender_mode == "import":
                blender_spec["input_path"] = str(gen_res.input_model_path)
                if gen_res.projection_image_path and gen_res.projection_image_path.is_file():
                    blender_spec["projection_image_path"] = str(gen_res.projection_image_path)

            blender_report = self.blender.run_job(blender_spec, timeout_sec=300)
            qa_pass, qa_checks = validate_blender_output(blender_report, self.config)

            analysis_path = staging / "intake_analysis.json"
            analysis_path.write_text(json.dumps(analysis.model_dump(), indent=2), encoding="utf-8")

            files_to_commit: list[dict[str, str]] = []
            for img in request.reference_images:
                if img.is_file():
                    files_to_commit.append({"role": "ref_image", "src_path": str(img)})
            if gen_res.input_model_path and gen_res.input_model_path.is_file():
                files_to_commit.append({"role": "raw_source", "src_path": str(gen_res.input_model_path)})
            files_to_commit.append({"role": "report", "src_path": str(analysis_path)})

            b_files = blender_report["files"]
            files_to_commit.append({"role": "blend", "src_path": b_files["blend"]})
            files_to_commit.append({"role": "fbx", "src_path": b_files["fbx"]})
            files_to_commit.append({"role": "glb", "src_path": b_files["glb"]})

            for lod_tag, lod_path in b_files.get("lods", {}).items():
                if lod_tag != "LOD0":
                    files_to_commit.append({"role": "lod", "src_path": lod_path})
            for col_path in b_files.get("colliders", []):
                files_to_commit.append({"role": "collider", "src_path": col_path})
            for tex_path in b_files.get("textures", {}).values():
                files_to_commit.append({"role": "texture", "src_path": tex_path})
            if b_files.get("rig") and Path(b_files["rig"]).is_file():
                files_to_commit.append({"role": "rig", "src_path": b_files["rig"]})
            for prev_path in b_files.get("previews", []):
                files_to_commit.append({"role": "preview", "src_path": prev_path})

            dims = blender_report["dimensions_m"]
            poly = blender_report["polycount"]
            version = self.library.commit_version(
                asset_id=asset.asset_id,
                generation_method=gen_res.backend_name,
                ai_model_name=gen_res.ai_model_name,
                ai_model_version=gen_res.ai_model_version,
                blender_version=blender_report.get("blender_version"),
                source_reference=request.description or ", ".join(str(p) for p in request.reference_images),
                source_license=gen_res.source_license,
                target_platform=request.target_platform,
                dimensions_json=dims,
                polycount_lod0=poly["lod0"],
                polycount_lod1=poly["lod1"],
                polycount_lod2=poly["lod2"],
                texture_info_json={
                    "resolution": bake_resolution,
                    "maps": sorted(b_files.get("textures", {}).keys()),
                    "materials": blender_report.get("material_details", []),
                    "mesh_health": blender_report.get("mesh_health"),
                    "rig": blender_report.get("rig"),
                },
                change_notes=change_notes or f"Generated via {gen_res.backend_name}",
                files=files_to_commit,
                initial_state=LifecycleState.QA_PENDING,
            )
            if blender_report.get("material_details"):
                self.library.record_materials(
                    asset.asset_id,
                    version.version_tag,
                    blender_report["material_details"],
                )

            report_id = self.library.record_qa_report(
                asset_id=asset.asset_id,
                version_tag=version.version_tag,
                overall_pass=qa_pass,
                checks=qa_checks,
            )
            if qa_pass and auto_approve_if_passed:
                version = self.library.approve_version(asset.asset_id, version.version_tag)

            self.storage.cleanup_job_staging(job.job_id)
            return {
                "asset_id": asset.asset_id,
                "asset_uuid": asset.asset_uuid,
                "version_tag": version.version_tag,
                "lifecycle_state": version.lifecycle_state.value,
                "backend_used": gen_res.backend_name,
                "ai_model_name": gen_res.ai_model_name,
                "fallback_reason": gen_res.fallback_reason,
                "is_exact_replica": analysis.is_exact_replica,
                "assumptions": gen_res.assumptions or analysis.reconstruction_assumptions,
                "missing_views": analysis.missing_views,
                "qa_report_id": report_id,
                "qa_pass": qa_pass,
            }

        finished = self.jobs.run_job(job.job_id, _execute)
        if finished.result_json is None:
            raise JobExecutionError("Pipeline job completed without result payload")
        return finished.result_json

    def produce_asset(
        self,
        request: AssetRequest,
        existing_asset_id: Optional[str] = None,
        bake_resolution: int = 512,
        bake_samples: int = 8,
        preview_size: int = 512,
        auto_approve_if_passed: bool = True,
        change_notes: str = "",
    ) -> dict[str, Any]:
        """Execute full tracked production workflow synchronously and register immutable version."""
        asset, job = self.prepare_produce_job(request, existing_asset_id=existing_asset_id)
        return self.execute_produce_job(
            asset=asset,
            job=job,
            request=request,
            bake_resolution=bake_resolution,
            bake_samples=bake_samples,
            preview_size=preview_size,
            auto_approve_if_passed=auto_approve_if_passed,
            change_notes=change_notes,
        )
