"""FastAPI application exposing verified Studio3D operations for the permanent control dashboard."""

from __future__ import annotations

import json
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from studio3d.blender_engine.runner import BlenderRunner
from studio3d.control_center.service import ControlCenterService
from studio3d.core.checksums import compute_sha256
from studio3d.core.config import find_repo_root, load_config
from studio3d.core.exceptions import Studio3DError
from studio3d.core.jobs import JobManager
from studio3d.core.logging_setup import configure_logging, get_logger
from studio3d.core.models import JobStatus, LifecycleState, StudioConfig
from studio3d.core.pipeline import ProductionPipeline
from studio3d.generation.backends import HuggingFaceZeroGPUBackend
from studio3d.generation.engine_advisor import EngineRegistryService
from studio3d.generation.hf_auth import resolve_hf_token, save_hf_token
from studio3d.generation.intake import AssetRequest
from studio3d.generation.real_world_matcher import (
    compare_real_world_assets,
    download_polyhaven_gltf,
)
from studio3d.generation.router import GenerationRouter
from studio3d.registry.asset_library import AssetLibrary
from studio3d.registry.backup import BackupManager
from studio3d.registry.database import DatabaseManager
from studio3d.registry.storage import VaultStorage
from studio3d.unity_bridge.integrator import UnityIntegrator
from studio3d.unity_bridge.packager import UnityPackageExporter
from studio3d.web.catalog_exporter import export_static_catalog

logger = get_logger("web")

STATIC_DIR = Path(__file__).resolve().parent / "static"


class RollbackBody(BaseModel):
    version_tag: str
    reason: str = ""


class ExportBody(BaseModel):
    project_name: str = "NelloreExpress"
    version_tag: Optional[str] = None
    dest_dir: Optional[str] = None


class BackupActionBody(BaseModel):
    snapshot_name: str


class ConfigPatchBody(BaseModel):
    log_level: Optional[str] = None
    prefer_offline_fallback: Optional[bool] = None
    hf_zerogpu_daily_limit_sec: Optional[int] = None
    max_snapshots_to_keep: Optional[int] = None


class RealWorldSearchBody(BaseModel):
    query: str
    category: str = ""


class PolyHavenImportBody(BaseModel):
    polyhaven_id: str
    category: str = "PROP"
    subtype: str = "CC0"
    name: str
    target_length_m: Optional[float] = None


class HfTokenBody(BaseModel):
    hf_token: str = ""


class FavoriteBody(BaseModel):
    favorite: bool = True


class ArchiveBody(BaseModel):
    reason: str = ""


class ProjectCreateBody(BaseModel):
    name: str
    target_engine: str = "Unity6_URP"
    description: str = ""


class ProjectLinkBody(BaseModel):
    project_name: str
    version_tag: Optional[str] = None
    notes: str = ""


class CollectionCreateBody(BaseModel):
    name: str
    description: str = ""


class CollectionAddBody(BaseModel):
    asset_id: str


class EnginePlanBody(BaseModel):
    provider_key: str
    plan_name: str
    is_paid: bool = False
    is_active: bool = True
    quota_unit: str = "credits"
    quota_limit: int = 1000
    quota_used: int = 0
    reset_interval: str = "MONTHLY_NON_ROLLING"
    quota_resets_at: Optional[str] = None
    plan_expires_at: Optional[str] = None
    monthly_cost_usd: float = 0.0
    notes: str = ""


class VerifyRunBody(BaseModel):
    scope: str = "quick"  # quick | full | task
    task_id: Optional[str] = None
    background: bool = False


class GateDecisionBody(BaseModel):
    decision: str
    notes: str = ""


ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_MODEL_EXTS = {".glb", ".gltf", ".obj", ".fbx"}
ALLOWED_VAULT_MODEL_EXTS = {".glb", ".gltf", ".obj", ".fbx", ".blend"}


def _safe_upload_name(raw_name: str, allowed_exts: set[str]) -> str:
    clean = Path(raw_name).name.replace("..", "_")
    ext = Path(clean).suffix.lower()
    if ext not in allowed_exts:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported upload extension '{ext}'. Allowed: {sorted(allowed_exts)}",
        )
    return clean


def _dir_size_bytes(path: Path) -> tuple[int, int]:
    if not path.exists():
        return 0, 0
    total = 0
    count = 0
    for item in path.rglob("*"):
        if item.is_file():
            total += item.stat().st_size
            count += 1
    return total, count


def create_app(
    config_path: Optional[Path] = None,
    config_override: Optional[StudioConfig] = None,
) -> FastAPI:
    """Create a FastAPI app wired strictly to real Studio3D services."""
    cfg_state: dict[str, Any] = {
        "config_path": config_path,
        "cfg": config_override or load_config(config_path),
    }

    def _get_cfg() -> StudioConfig:
        return cfg_state["cfg"]

    def _services() -> tuple[StudioConfig, VaultStorage, DatabaseManager, AssetLibrary, JobManager, BackupManager]:
        cfg = _get_cfg()
        storage = VaultStorage(cfg.vault_root)
        storage.initialize_vault()
        db = DatabaseManager(storage.db_path)
        if not storage.db_path.is_file():
            db.initialize()
        lib = AssetLibrary(storage, db)
        jm = JobManager(db)
        bm = BackupManager(storage, db, max_snapshots=cfg.backup.max_snapshots_to_keep)
        return cfg, storage, db, lib, jm, bm

    cfg0 = _get_cfg()
    configure_logging(cfg0.log_dir, cfg0.log_level, console=False)
    VaultStorage(cfg0.vault_root).initialize_vault()
    _init_db = DatabaseManager(VaultStorage(cfg0.vault_root).db_path)
    _init_db.initialize()
    JobManager(_init_db).recover_stale_running_jobs()

    # Single-worker executor protects 16 GB RAM from concurrent Blender/Unity runs.
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="studio3d-worker")
    state_lock = threading.Lock()

    app = FastAPI(title="Studio3D Production Control Dashboard", version="0.9.1")
    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    docs_dir = find_repo_root() / "docs"
    if docs_dir.is_dir():
        app.mount("/catalog", StaticFiles(directory=str(docs_dir), html=True), name="catalog")

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        html_file = STATIC_DIR / "index.html"
        if not html_file.is_file():
            raise HTTPException(status_code=404, detail="Dashboard UI assets missing")
        return html_file.read_text(encoding="utf-8")

    @app.get("/api/health")
    def api_health() -> dict[str, Any]:
        cfg, storage, db, lib, jm, _ = _services()
        db_ok = db.integrity_check()
        free_gb = round(shutil.disk_usage(cfg.vault_root).free / (1024**3), 2) if cfg.vault_root.exists() else None
        all_assets = lib.search_assets(status=None, limit=1000)
        approved_assets = [a for a in all_assets if a.approved_version]
        jobs = jm.list_jobs(limit=200)
        return {
            "status": "healthy" if db_ok else "degraded",
            "project_name": cfg.project_name,
            "vault_root": str(cfg.vault_root),
            "vault_free_gb": free_gb,
            "db_integrity_ok": db_ok,
            "blender_exists": cfg.blender_exe.is_file(),
            "unity_exists": cfg.unity_exe.is_file(),
            "unity_project_exists": cfg.unity_project_path.exists(),
            "allow_paid_apis": cfg.generation.allow_paid_apis,
            "counts": {
                "total_assets": len(all_assets),
                "approved_assets": len(approved_assets),
                "total_jobs": len(jobs),
                "running_jobs": sum(1 for j in jobs if j.status == JobStatus.RUNNING),
                "failed_jobs": sum(1 for j in jobs if j.status == JobStatus.FAILED),
            },
        }

    @app.get("/api/ai/backends")
    def api_ai_backends() -> dict[str, Any]:
        cfg, *_ = _services()
        router = GenerationRouter(cfg)
        hf = HuggingFaceZeroGPUBackend()
        return {
            "backends": router.list_backend_status(),
            "hf_zerogpu_remaining_sec": hf.get_remaining_quota_sec(cfg),
            "hf_zerogpu_daily_limit_sec": cfg.generation.hf_zerogpu_daily_limit_sec,
            "hf_token_configured": bool(resolve_hf_token(cfg)),
            "hf_server_cooldown": hf.get_server_cooldown_info(cfg),
            "allow_paid_apis": cfg.generation.allow_paid_apis,
        }

    @app.post("/api/ai/hf-token")
    def api_save_hf_token(body: HfTokenBody) -> dict[str, Any]:
        cfg, *_ = _services()
        configured = save_hf_token(cfg, body.hf_token)
        remaining = (
            HuggingFaceZeroGPUBackend.reset_daily_quota(cfg)
            if configured
            else HuggingFaceZeroGPUBackend().get_remaining_quota_sec(cfg)
        )
        return {
            "status": "ok",
            "hf_token_configured": configured,
            "hf_zerogpu_remaining_sec": remaining,
        }

    @app.post("/api/ai/hf-quota/reset")
    def api_reset_hf_quota() -> dict[str, Any]:
        cfg, *_ = _services()
        remaining = HuggingFaceZeroGPUBackend.reset_daily_quota(cfg)
        return {"status": "ok", "hf_zerogpu_remaining_sec": remaining}

    @app.post("/api/generate/analyze")
    async def api_generate_analyze(
        category: str = Form(...),
        subtype: str = Form(...),
        name: str = Form(...),
        description: str = Form(""),
        view_angles: str = Form(""),
        target_length_m: Optional[float] = Form(None),
        allow_cloud: bool = Form(True),
        preferred_backend: Optional[str] = Form(None),
        images: list[UploadFile] = File(default=[]),
        external_model: Optional[UploadFile] = File(default=None),
    ) -> dict[str, Any]:
        cfg, storage, *_ = _services()
        temp_dir = storage.allocate_job_staging("WEB-ANALYZE-TMP")
        saved_imgs: list[Path] = []
        for idx, img in enumerate(images):
            if not img.filename:
                continue
            safe_img = _safe_upload_name(img.filename, ALLOWED_IMAGE_EXTS)
            dst = temp_dir / f"ref_{idx}_{safe_img}"
            dst.write_bytes(await img.read())
            saved_imgs.append(dst)

        ext_path: Optional[Path] = None
        if external_model is not None and external_model.filename:
            safe_ext = _safe_upload_name(external_model.filename, ALLOWED_MODEL_EXTS)
            ext_path = temp_dir / safe_ext
            ext_path.write_bytes(await external_model.read())

        views = [v.strip() for v in view_angles.split(",") if v.strip()]
        req = AssetRequest(
            category=category,
            subtype=subtype,
            name=name,
            description=description,
            reference_images=saved_imgs,
            view_angles=views,
            external_model_path=ext_path,
            preferred_backend=preferred_backend or None,
            allow_cloud=allow_cloud,
            target_length_m=target_length_m,
        )
        analysis = GenerationRouter(cfg).analyze(req)
        payload = analysis.model_dump(mode="json")
        query_text = f"{name} {description}".strip()
        payload["real_world_matches"] = compare_real_world_assets(
            query_text, category=category, config=cfg
        )
        return payload

    @app.post("/api/ai/real-world-search")
    def api_real_world_search(body: RealWorldSearchBody) -> dict[str, Any]:
        cfg, *_ = _services()
        return compare_real_world_assets(body.query, category=body.category, config=cfg)

    @app.post("/api/ai/import-polyhaven")
    def api_import_polyhaven(body: PolyHavenImportBody) -> dict[str, Any]:
        cfg, storage, _, _, _, pipeline = _services()
        dl_dir = storage.allocate_job_staging(f"WEB-PH-{body.polyhaven_id}")
        gltf_path = download_polyhaven_gltf(body.polyhaven_id, dl_dir)
        req = AssetRequest(
            category=body.category,
            subtype=body.subtype,
            name=body.name,
            description=f"Imported free CC0 real-world model from Poly Haven ({body.polyhaven_id})",
            external_model_path=gltf_path,
            external_model_source=f"PolyHaven:{body.polyhaven_id}",
            external_model_license="CC0",
            target_length_m=body.target_length_m,
            tags=["polyhaven", "cc0", body.polyhaven_id.lower()],
        )
        return pipeline.produce_asset(req, bake_resolution=512, bake_samples=6, preview_size=512)

    @app.post("/api/generate/produce")
    async def api_generate_produce(
        category: str = Form(...),
        subtype: str = Form(...),
        name: str = Form(...),
        description: str = Form(""),
        view_angles: str = Form(""),
        tags: str = Form(""),
        target_length_m: Optional[float] = Form(None),
        allow_cloud: bool = Form(True),
        preferred_backend: Optional[str] = Form(None),
        bake_resolution: int = Form(512),
        bake_samples: int = Form(8),
        preview_size: int = Form(512),
        background: bool = Form(True),
        images: list[UploadFile] = File(default=[]),
        external_model: Optional[UploadFile] = File(default=None),
    ) -> dict[str, Any]:
        cfg, storage, *_ = _services()
        intake_dir = storage.allocate_job_staging(f"WEB-INTAKE-{threading.get_ident()}")
        saved_imgs: list[Path] = []
        for idx, img in enumerate(images):
            if not img.filename:
                continue
            safe_img = _safe_upload_name(img.filename, ALLOWED_IMAGE_EXTS)
            dst = intake_dir / f"ref_{idx}_{safe_img}"
            dst.write_bytes(await img.read())
            saved_imgs.append(dst)

        ext_path: Optional[Path] = None
        if external_model is not None and external_model.filename:
            safe_ext = _safe_upload_name(external_model.filename, ALLOWED_MODEL_EXTS)
            ext_path = intake_dir / safe_ext
            ext_path.write_bytes(await external_model.read())

        req = AssetRequest(
            category=category,
            subtype=subtype,
            name=name,
            description=description,
            reference_images=saved_imgs,
            view_angles=[v.strip() for v in view_angles.split(",") if v.strip()],
            tags=[t.strip() for t in tags.split(",") if t.strip()],
            external_model_path=ext_path,
            preferred_backend=preferred_backend or None,
            allow_cloud=allow_cloud,
            target_length_m=target_length_m,
        )
        pipeline = ProductionPipeline(cfg)
        try:
            asset, job = pipeline.prepare_produce_job(req)
        except (Studio3DError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if not background:
            try:
                res = pipeline.execute_produce_job(
                    asset=asset,
                    job=job,
                    request=req,
                    bake_resolution=bake_resolution,
                    bake_samples=bake_samples,
                    preview_size=preview_size,
                )
                return {"mode": "sync", "job_id": job.job_id, "asset_id": asset.asset_id, "result": res}
            except Studio3DError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        def _bg_run() -> None:
            try:
                pipeline.execute_produce_job(
                    asset=asset,
                    job=job,
                    request=req,
                    bake_resolution=bake_resolution,
                    bake_samples=bake_samples,
                    preview_size=preview_size,
                )
            except Exception as exc:
                logger.error("Background production failed: %s", exc)

        executor.submit(_bg_run)
        return {
            "mode": "queued",
            "job_id": job.job_id,
            "asset_id": asset.asset_id,
            "message": f"Job {job.job_id} queued for {asset.asset_id}. Auto-refreshing when Blender finishes...",
        }

    @app.post("/api/vault/import-ready")
    async def api_vault_import_ready(
        category: str = Form("VEH"),
        subtype: str = Form("AUTO"),
        name: str = Form(...),
        description: str = Form(""),
        tags: str = Form(""),
        existing_asset_id: Optional[str] = Form(None),
        target_length_m: Optional[float] = Form(None),
        render_missing_previews: bool = Form(True),
        model_file: UploadFile = File(...),
        extra_blend: Optional[UploadFile] = File(default=None),
        preview_images: list[UploadFile] = File(default=[]),
    ) -> dict[str, Any]:
        cfg, storage, db, lib, jm, _ = _services()
        if not model_file.filename:
            raise HTTPException(status_code=400, detail="Model file is required")
        safe_model_name = _safe_upload_name(model_file.filename, ALLOWED_VAULT_MODEL_EXTS)
        model_ext = Path(safe_model_name).suffix.lower()

        saved_previews_raw: list[tuple[str, bytes]] = []
        for idx, pimg in enumerate(preview_images):
            if not pimg.filename:
                continue
            pname = _safe_upload_name(pimg.filename, ALLOWED_IMAGE_EXTS)
            saved_previews_raw.append((f"prev_{idx}_{pname}", await pimg.read()))

        blend_bytes: Optional[tuple[str, bytes]] = None
        if extra_blend is not None and extra_blend.filename:
            bname = _safe_upload_name(extra_blend.filename, {".blend"})
            blend_bytes = (bname, await extra_blend.read())

        model_bytes = await model_file.read()
        existing_id = (existing_asset_id or "").strip() or None
        try:
            asset = (
                lib.get_asset(existing_id)
                if existing_id
                else lib.create_asset(
                    category=category,
                    subtype=subtype,
                    name=name,
                    description=description,
                    tags=[t.strip() for t in tags.split(",") if t.strip()],
                )
            )
        except (Studio3DError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        job = jm.create_job(
            job_type="vault_import_ready",
            asset_uuid=asset.asset_uuid,
            payload={"asset_id": asset.asset_id, "file": safe_model_name},
        )
        jm.start_job(job.job_id)
        staging = storage.allocate_job_staging(job.job_id)
        try:
            model_path = staging / safe_model_name
            model_path.write_bytes(model_bytes)
            preview_paths: list[Path] = []
            for pname, pbytes in saved_previews_raw:
                pp = staging / pname
                pp.write_bytes(pbytes)
                preview_paths.append(pp)
            extra_blend_path: Optional[Path] = None
            if blend_bytes is not None:
                extra_blend_path = staging / blend_bytes[0]
                extra_blend_path.write_bytes(blend_bytes[1])

            files_to_commit: list[dict[str, str]] = []
            dims = {"width_x_m": 0.0, "length_y_m": 0.0, "height_z_m": 0.0, "min_z_m": 0.0}
            poly = {"lod0": 0, "lod1": 0, "lod2": 0}
            mat_details: list[dict[str, Any]] = []
            blender_ver: Optional[str] = None

            if model_ext == ".glb" and (preview_paths or not render_missing_previews):
                files_to_commit.append({"role": "glb", "src_path": str(model_path)})
                if extra_blend_path is not None:
                    files_to_commit.append({"role": "blend", "src_path": str(extra_blend_path)})
                for pp in preview_paths:
                    files_to_commit.append({"role": "preview", "src_path": str(pp)})
            else:
                blend_out = staging / "blender_out"
                spec = {
                    "mode": "import",
                    "category": asset.category,
                    "subtype": asset.subtype,
                    "asset_name": asset.asset_id,
                    "input_path": str(model_path),
                    "output_dir": str(blend_out),
                    "target_length_m": target_length_m,
                    "preserve_ready_asset": True,
                    "bake_textures": False,
                    "generate_lods": False,
                    "generate_colliders": True,
                    "render_previews": (len(preview_paths) == 0 and render_missing_previews),
                    "preview_size": 512,
                }
                brep = BlenderRunner(cfg).run_job(spec, timeout_sec=300)
                blender_ver = brep.get("blender_version")
                dims = brep.get("dimensions_m", dims)
                poly = brep.get("polycount", poly)
                mat_details = brep.get("material_details", [])
                b_files = brep.get("files", {})

                if b_files.get("glb"):
                    files_to_commit.append({"role": "glb", "src_path": b_files["glb"]})
                    if model_ext == ".glb":
                        files_to_commit.append({"role": "raw_source", "src_path": str(model_path)})
                elif model_ext == ".glb":
                    files_to_commit.append({"role": "glb", "src_path": str(model_path)})

                if model_ext == ".fbx":
                    files_to_commit.append({"role": "fbx", "src_path": str(model_path)})
                elif b_files.get("fbx"):
                    files_to_commit.append({"role": "fbx", "src_path": b_files["fbx"]})

                if model_ext == ".blend":
                    files_to_commit.append({"role": "blend", "src_path": str(model_path)})
                elif extra_blend_path is not None:
                    files_to_commit.append({"role": "blend", "src_path": str(extra_blend_path)})
                elif b_files.get("blend"):
                    files_to_commit.append({"role": "blend", "src_path": b_files["blend"]})

                for col_p in b_files.get("colliders", []):
                    files_to_commit.append({"role": "collider", "src_path": col_p})
                if preview_paths:
                    for pp in preview_paths:
                        files_to_commit.append({"role": "preview", "src_path": str(pp)})
                else:
                    for bp in b_files.get("previews", []):
                        files_to_commit.append({"role": "preview", "src_path": bp})

            version = lib.commit_version(
                asset_id=asset.asset_id,
                generation_method="ready_vault_import",
                blender_version=blender_ver,
                source_reference=safe_model_name,
                source_license="Custom-Original",
                dimensions_json=dims,
                polycount_lod0=int(poly.get("lod0", 0)),
                polycount_lod1=int(poly.get("lod1", 0)),
                polycount_lod2=int(poly.get("lod2", 0)),
                texture_info_json={"materials": mat_details, "preserved_ready": True},
                change_notes=description or f"Direct ready import ({safe_model_name})",
                files=files_to_commit,
                initial_state=LifecycleState.QA_PENDING,
            )
            lib.record_qa_report(
                asset.asset_id,
                version.version_tag,
                True,
                {"ready_import": {"pass": True, "source": safe_model_name, "files": len(files_to_commit)}},
            )
            version = lib.approve_version(asset.asset_id, version.version_tag)
            storage.cleanup_job_staging(job.job_id)
            res = {
                "asset_id": asset.asset_id,
                "version_tag": version.version_tag,
                "lifecycle_state": version.lifecycle_state.value,
                "files_committed": len(files_to_commit),
            }
            jm.complete_job(job.job_id, res)
            return res
        except Exception as exc:
            jm.fail_job(job.job_id, f"{type(exc).__name__}: {exc}")
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/assets")
    def api_list_assets(
        query: Optional[str] = Query(None),
        asset_id: Optional[str] = Query(None),
        category: Optional[str] = Query(None),
        subtype: Optional[str] = Query(None),
        project: Optional[str] = Query(None),
        version: Optional[str] = Query(None),
        state: Optional[str] = Query(None),
        status: Optional[str] = Query("ACTIVE"),
        favorite_only: bool = Query(False),
        collection_id: Optional[str] = Query(None),
        include_archived: bool = Query(False),
    ) -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        lc = LifecycleState(state) if state else None
        rows = lib.search_assets(
            query=query or None,
            asset_id=asset_id or None,
            category=category or None,
            subtype=subtype or None,
            project=project or None,
            version=version or None,
            lifecycle_state=lc,
            status=status or None,
            favorite_only=favorite_only,
            collection_id=collection_id or None,
            include_archived=include_archived,
            limit=200,
        )
        return {"count": len(rows), "assets": [r.model_dump() for r in rows]}

    @app.get("/api/assets/{asset_id}")
    def api_asset_detail(asset_id: str, version: Optional[str] = Query(None)) -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        try:
            asset = lib.get_asset(asset_id)
            versions_raw = lib.list_versions(asset_id)
            if not versions_raw:
                return {
                    "asset": asset.model_dump(),
                    "version": None,
                    "version_dir": None,
                    "files": [],
                    "versions": [],
                    "history": lib.get_history(asset_id),
                    "where_used": lib.where_used(asset_id),
                    "qa_report": None,
                    "checksums_verified": False,
                    "is_draft": True,
                }
            bundle = lib.retrieve_asset(asset_id, version_tag=version, verify_checksums=True)
            versions = [v.model_dump() for v in versions_raw]
            history = lib.get_history(asset_id)
            where_used = lib.where_used(asset_id)
        except Studio3DError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        qa_path = Path(bundle["version_dir"]) / "qa_report.json"
        qa_report = VaultStorage.read_json(qa_path) if qa_path.is_file() else None
        return {
            **bundle,
            "versions": versions,
            "history": history,
            "where_used": where_used,
            "qa_report": qa_report,
            "checksums_verified": True,
        }

    @app.post("/api/assets/{asset_id}/favorite")
    def api_asset_favorite(asset_id: str, body: FavoriteBody) -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        try:
            return lib.toggle_favorite(asset_id, favorite=body.favorite).model_dump()
        except Studio3DError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/assets/{asset_id}/archive")
    def api_asset_archive(asset_id: str, body: ArchiveBody) -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        try:
            return lib.archive_asset(asset_id, reason=body.reason).model_dump()
        except Studio3DError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/assets/{asset_id}/restore")
    def api_asset_restore(asset_id: str, body: ArchiveBody) -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        try:
            return lib.restore_asset(asset_id, reason=body.reason).model_dump()
        except Studio3DError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/assets/{asset_id}/where-used")
    def api_asset_where_used(asset_id: str) -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        try:
            return lib.where_used(asset_id)
        except Studio3DError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/assets/{asset_id}/projects")
    def api_link_asset_project(asset_id: str, body: ProjectLinkBody) -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        try:
            asset = lib.get_asset(asset_id)
            ver_tag = body.version_tag or asset.approved_version or asset.current_version
            if not ver_tag:
                raise HTTPException(status_code=400, detail="Asset has no committed version yet")
            lib.record_project_usage(asset.asset_id, ver_tag, body.project_name, notes=body.notes)
            return lib.where_used(asset.asset_id)
        except Studio3DError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/assets/{asset_id}")
    def api_delete_asset(asset_id: str, confirm: bool = Query(False)) -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        try:
            return lib.delete_asset(asset_id, confirm=confirm)
        except Studio3DError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/projects")
    def api_list_projects() -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        lib.ensure_project("NelloreExpress")
        return {"projects": lib.list_projects()}

    @app.post("/api/projects")
    def api_create_project(body: ProjectCreateBody) -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        try:
            return lib.ensure_project(body.name, target_engine=body.target_engine, description=body.description)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/collections")
    def api_list_collections() -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        return {"collections": lib.list_collections()}

    @app.post("/api/collections")
    def api_create_collection(body: CollectionCreateBody) -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        try:
            return lib.create_collection(body.name, description=body.description)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/collections/{collection_id}/items")
    def api_add_collection_item(collection_id: str, body: CollectionAddBody) -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        try:
            return lib.add_to_collection(collection_id, body.asset_id)
        except Studio3DError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/assets/check-duplicate")
    async def api_check_duplicate(
        file: Optional[UploadFile] = File(default=None),
        sha256: Optional[str] = Form(default=None),
    ) -> dict[str, Any]:
        _, storage, _, lib, _, _ = _services()
        digest = (sha256 or "").strip().lower()
        if file is not None and file.filename:
            tmp = storage.allocate_job_staging("WEB-DEDUP-TMP") / Path(file.filename).name
            tmp.write_bytes(await file.read())
            digest = compute_sha256(tmp)
        if not digest:
            raise HTTPException(status_code=400, detail="Provide file upload or sha256 digest")
        matches = lib.find_duplicates_by_sha256(digest)
        return {"sha256": digest, "duplicate_found": len(matches) > 0, "matches": matches}

    @app.get("/api/assets/{asset_id}/versions/{version_tag}/file")
    def api_asset_file(asset_id: str, version_tag: str, rel_path: str = Query(...)) -> FileResponse:
        _, storage, _, lib, _, _ = _services()
        try:
            ver = lib.get_version(asset_id, version_tag)
        except Studio3DError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        ver_dir = storage.resolve_safe_path(ver.vault_rel_path).resolve()
        target = (ver_dir / rel_path).resolve()
        try:
            target.relative_to(ver_dir)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid relative file path") from exc
        if not target.is_file():
            raise HTTPException(status_code=404, detail="File not found")
        return FileResponse(path=target, filename=target.name)

    @app.post("/api/assets/{asset_id}/rollback")
    def api_asset_rollback(asset_id: str, body: RollbackBody) -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        try:
            rec = lib.rollback_version(asset_id, body.version_tag, reason=body.reason)
            return rec.model_dump()
        except Studio3DError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/assets/{asset_id}")
    def api_delete_asset(asset_id: str, confirm: bool = Query(False)) -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        try:
            return lib.delete_asset(asset_id, confirm=confirm)
        except Studio3DError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/compare")
    def api_compare(
        left_id: str = Query(...),
        right_id: str = Query(...),
        left_ver: Optional[str] = Query(None),
        right_ver: Optional[str] = Query(None),
    ) -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        try:
            left = lib.retrieve_asset(left_id, version_tag=left_ver, verify_checksums=True)
            right = lib.retrieve_asset(right_id, version_tag=right_ver, verify_checksums=True)
            return {"left": left, "right": right}
        except Studio3DError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/assets/{asset_id}/unity-package")
    def api_export_unity_package(asset_id: str, body: ExportBody) -> dict[str, Any]:
        _, storage, _, lib, _, _ = _services()
        try:
            bundle = lib.retrieve_asset(asset_id, version_tag=body.version_tag, verify_checksums=True)
            ver_tag = bundle["version"]["version_tag"]
            dest = (
                Path(body.dest_dir)
                if body.dest_dir
                else (storage.exports_dir / body.project_name / f"{asset_id.upper()}_{ver_tag}")
            )
            manifest = UnityPackageExporter(lib).export_unity_package(
                asset_id=asset_id,
                dest_dir=dest,
                project_name=body.project_name,
                version_tag=ver_tag,
            )
            exp = lib.record_export_package(
                asset_id=asset_id,
                version_tag=ver_tag,
                project_name=body.project_name,
                export_target="Unity6_URP",
                dest_path=str(dest),
            )
            return {"status": "ok", "export_id": exp["export_id"], "package_dir": str(dest), "manifest": str(manifest)}
        except Studio3DError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/assets/{asset_id}")
    def api_delete_asset(asset_id: str, confirm: bool = Query(False)) -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        try:
            return lib.delete_asset(asset_id, confirm=confirm)
        except Studio3DError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/unity/status")
    def api_unity_status() -> dict[str, Any]:
        cfg, *_ = _services()
        proj = cfg.unity_project_path
        imported_root = proj / "Assets" / "_Project" / "Studio3D_Imported"
        staged_assets = (
            sorted([p.name for p in imported_root.iterdir() if p.is_dir()])
            if imported_root.is_dir()
            else []
        )
        report_file = proj / "Builds" / "Studio3D_Integration_Report.json"
        last_report = json.loads(report_file.read_text(encoding="utf-8")) if report_file.is_file() else None
        return {
            "unity_exe": str(cfg.unity_exe),
            "unity_exe_exists": cfg.unity_exe.is_file(),
            "unity_project_path": str(proj),
            "project_exists": proj.is_dir(),
            "staged_assets": staged_assets,
            "sandbox_scene_exists": (proj / "Assets" / "_Project" / "Scenes" / "Testing" / "Studio3D_VehicleSandbox.unity").is_file(),
            "last_verification_report": last_report,
        }

    @app.post("/api/unity/integrate/{asset_id}")
    def api_unity_integrate(asset_id: str, verify: bool = Query(False)) -> dict[str, Any]:
        cfg, _, _, lib, _, _ = _services()
        integrator = UnityIntegrator(cfg, lib)
        try:
            staged = integrator.stage_isolated_integration(asset_id=asset_id)
            verification = integrator.run_sandbox_verification() if verify else None
            return {
                "status": "ok",
                "staged": {k: str(v) for k, v in staged.items()},
                "verification": verification,
            }
        except Studio3DError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/jobs")
    def api_jobs(limit: int = Query(50, ge=1, le=500)) -> dict[str, Any]:
        _, _, _, _, jm, _ = _services()
        return {"jobs": [j.model_dump() for j in jm.list_jobs(limit=limit)]}

    @app.post("/api/jobs/{job_id}/cancel")
    def api_cancel_job(job_id: str) -> dict[str, Any]:
        _, _, _, _, jm, _ = _services()
        try:
            return jm.cancel_job(job_id).model_dump()
        except Studio3DError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/logs")
    def api_logs(lines: int = Query(150, ge=1, le=1000)) -> dict[str, Any]:
        cfg, *_ = _services()
        log_file = cfg.log_dir / "studio3d.log"
        if not log_file.is_file():
            return {"log_file": str(log_file), "lines": []}
        all_lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        return {"log_file": str(log_file), "lines": all_lines[-lines:]}

    @app.get("/api/errors")
    def api_errors() -> dict[str, Any]:
        cfg, _, db, _, jm, _ = _services()
        failed_jobs = [j.model_dump() for j in jm.list_jobs(limit=100, status=JobStatus.FAILED)]
        conn = db.connect()
        try:
            qa_failed = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT a.asset_id, av.version_tag, av.created_at, av.change_notes
                    FROM asset_versions av
                    JOIN assets a ON a.asset_uuid = av.asset_uuid
                    WHERE av.lifecycle_state = 'QA_FAILED'
                    ORDER BY av.created_at DESC LIMIT 50
                    """
                ).fetchall()
            ]
        finally:
            conn.close()
        log_file = cfg.log_dir / "studio3d.log"
        log_errors: list[str] = []
        if log_file.is_file():
            log_errors = [
                ln for ln in log_file.read_text(encoding="utf-8", errors="replace").splitlines() if "ERROR" in ln
            ][-50:]
        return {
            "failed_jobs": failed_jobs,
            "qa_failed_versions": qa_failed,
            "log_errors": log_errors,
        }

    @app.get("/api/storage")
    def api_storage() -> dict[str, Any]:
        cfg, storage, *_ = _services()
        usage = shutil.disk_usage(cfg.vault_root) if cfg.vault_root.exists() else None
        folders: dict[str, Any] = {}
        for name in ("assets", "exports", "backups", "staging", "db"):
            b, cnt = _dir_size_bytes(cfg.vault_root / name)
            folders[name] = {"bytes": b, "mb": round(b / (1024**2), 2), "file_count": cnt}
        return {
            "vault_root": str(cfg.vault_root),
            "disk_total_gb": round(usage.total / (1024**3), 2) if usage else None,
            "disk_free_gb": round(usage.free / (1024**3), 2) if usage else None,
            "folders": folders,
        }

    @app.post("/api/storage/clean-staging")
    def api_clean_staging() -> dict[str, Any]:
        _, storage, *_ = _services()
        removed = 0
        if storage.staging_dir.is_dir():
            for child in list(storage.staging_dir.iterdir()):
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)
                    removed += 1
        return {"status": "ok", "cleaned_staging_dirs": removed}

    @app.post("/api/storage/audit")
    def api_audit_vault() -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        return lib.audit_vault()

    @app.post("/api/storage/reindex")
    def api_reindex_vault() -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        return {"status": "ok", **lib.reindex_from_vault()}

    @app.post("/api/catalog/export")
    def api_export_static_catalog(dest_dir: Optional[str] = Query(None)) -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        target = Path(dest_dir) if dest_dir else (find_repo_root() / "docs")
        res = export_static_catalog(lib, target)
        return {"status": "ok", **res}

    @app.get("/api/backups")
    def api_list_backups() -> dict[str, Any]:
        _, storage, *_ = _services()
        snaps: list[dict[str, Any]] = []
        if storage.backups_dir.is_dir():
            for d in sorted(storage.backups_dir.iterdir(), key=lambda p: p.name, reverse=True):
                if d.is_dir():
                    manifest_p = d / "backup_manifest.json"
                    meta = VaultStorage.read_json(manifest_p) if manifest_p.is_file() else {}
                    snaps.append(
                        {
                            "name": d.name,
                            "path": str(d),
                            "created_at": meta.get("created_at"),
                            "label": meta.get("label"),
                            "file_count": meta.get("file_count"),
                        }
                    )
        return {"snapshots": snaps}

    @app.post("/api/backups")
    def api_create_backup(label: str = Query("dashboard")) -> dict[str, Any]:
        _, _, _, _, _, bm = _services()
        snap = bm.create_snapshot(label=label)
        verified = bm.verify_snapshot(snap)
        return {"status": "ok", "name": snap.name, "path": str(snap), "verified": verified}

    @app.post("/api/backups/verify")
    def api_verify_backup(body: BackupActionBody) -> dict[str, Any]:
        _, storage, _, _, _, bm = _services()
        snap_dir = storage.resolve_safe_path(Path("backups") / body.snapshot_name)
        try:
            ok = bm.verify_snapshot(snap_dir)
            return {"status": "ok", "snapshot": body.snapshot_name, "verified": ok}
        except Studio3DError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/assets/{asset_id}")
    def api_delete_asset(asset_id: str, confirm: bool = Query(False)) -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        try:
            return lib.delete_asset(asset_id, confirm=confirm)
        except Studio3DError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/backups/restore")
    def api_restore_backup(body: BackupActionBody) -> dict[str, Any]:
        _, storage, _, _, _, bm = _services()
        snap_dir = storage.resolve_safe_path(Path("backups") / body.snapshot_name)
        try:
            bm.restore_database(snap_dir, verify_first=True)
            return {"status": "ok", "restored_from": body.snapshot_name}
        except Studio3DError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/assets/{asset_id}")
    def api_delete_asset(asset_id: str, confirm: bool = Query(False)) -> dict[str, Any]:
        _, _, _, lib, _, _ = _services()
        try:
            return lib.delete_asset(asset_id, confirm=confirm)
        except Studio3DError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/config")
    def api_get_config() -> dict[str, Any]:
        return _get_cfg().model_dump(mode="json")

    @app.patch("/api/config")
    def api_patch_config(body: ConfigPatchBody) -> dict[str, Any]:
        with state_lock:
            cfg = _get_cfg()
            if body.log_level is not None:
                cfg.log_level = body.log_level.upper()
                configure_logging(cfg.log_dir, cfg.log_level, console=False)
            if body.prefer_offline_fallback is not None:
                cfg.generation.prefer_offline_fallback = body.prefer_offline_fallback
            if body.hf_zerogpu_daily_limit_sec is not None and body.hf_zerogpu_daily_limit_sec >= 0:
                cfg.generation.hf_zerogpu_daily_limit_sec = body.hf_zerogpu_daily_limit_sec
            if body.max_snapshots_to_keep is not None and body.max_snapshots_to_keep >= 1:
                cfg.backup.max_snapshots_to_keep = body.max_snapshots_to_keep

            target_cfg = cfg_state["config_path"] or (find_repo_root() / "config" / "default_config.json")
            if Path(target_cfg).is_file():
                VaultStorage.write_json_atomic(Path(target_cfg), cfg.model_dump(mode="json"))
            return cfg.model_dump(mode="json")

    # --- Engines, Subscriptions, Quotas & Reset Countdown API ---

    @app.get("/api/engines/overview")
    def api_engines_overview() -> dict[str, Any]:
        cfg, _, db, *_ = _services()
        return EngineRegistryService(db, cfg).list_overview()

    @app.get("/api/engines/recommend")
    def api_engines_recommend(
        category: str = Query("PROP"),
        subtype: str = Query(""),
        has_images: bool = Query(False),
        has_multiview: bool = Query(False),
    ) -> dict[str, Any]:
        cfg, _, db, *_ = _services()
        return EngineRegistryService(db, cfg).recommend(
            category=category, subtype=subtype, has_images=has_images, has_multiview=has_multiview
        )

    @app.get("/api/engines/benchmarks")
    def api_engines_benchmarks() -> dict[str, Any]:
        cfg, _, db, *_ = _services()
        return {"benchmarks": EngineRegistryService(db, cfg).get_provider_benchmarks()}

    @app.get("/api/materials")
    def api_list_materials(limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
        _, _, _, lib, *_ = _services()
        return {"materials": lib.list_materials(limit=limit)}

    @app.post("/api/engines/plans")
    def api_upsert_engine_plan(body: EnginePlanBody) -> dict[str, Any]:
        cfg, _, db, *_ = _services()
        return EngineRegistryService(db, cfg).upsert_plan(**body.model_dump())

    # --- Project Control Center & Automated Evidence Verifier API ---

    @app.get("/api/control-center/overview")
    def api_control_center_overview() -> dict[str, Any]:
        cfg, storage, db, *_ = _services()
        return ControlCenterService(db, storage, cfg).get_overview()

    @app.get("/api/control-center/tasks/{task_id}")
    def api_control_center_task(task_id: str) -> dict[str, Any]:
        cfg, storage, db, *_ = _services()
        try:
            return ControlCenterService(db, storage, cfg).get_task_detail(task_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/control-center/verify")
    def api_control_center_verify(body: VerifyRunBody) -> dict[str, Any]:
        cfg, storage, db, *_ = _services()
        svc = ControlCenterService(db, storage, cfg)
        if body.background:
            def _bg_verify() -> None:
                try:
                    svc.run_verification(scope=body.scope, target_task_id=body.task_id, triggered_by="DASHBOARD")
                except Exception as exc:
                    logger.error("Background control center verification failed: %s", exc)
            executor.submit(_bg_verify)
            return {"mode": "queued", "scope": body.scope, "task_id": body.task_id}
        return svc.run_verification(scope=body.scope, target_task_id=body.task_id, triggered_by="DASHBOARD")

    @app.post("/api/control-center/discover")
    def api_control_center_discover() -> dict[str, Any]:
        cfg, storage, db, *_ = _services()
        return ControlCenterService(db, storage, cfg).discover_tasks()

    @app.post("/api/control-center/gates/{gate_id}")
    def api_control_center_gate(gate_id: str, body: GateDecisionBody) -> dict[str, Any]:
        cfg, storage, db, *_ = _services()
        try:
            return ControlCenterService(db, storage, cfg).decide_gate(gate_id, body.decision, notes=body.notes)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return app
