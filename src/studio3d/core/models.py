"""Pydantic data models for configuration, assets, versions, jobs, and QA reports."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).isoformat()


class LifecycleState(str, Enum):
    DRAFT = "DRAFT"
    PROCESSING = "PROCESSING"
    QA_PENDING = "QA_PENDING"
    QA_FAILED = "QA_FAILED"
    APPROVED = "APPROVED"
    DEPRECATED = "DEPRECATED"


class JobStatus(str, Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class AssetBudget(BaseModel):
    lod0_max_tris: int = Field(gt=0)
    lod1_max_tris: int = Field(gt=0)
    lod2_max_tris: int = Field(gt=0)
    max_texture_size: int = Field(gt=0)
    max_materials: int = Field(gt=0)


class GenerationConfig(BaseModel):
    prefer_offline_fallback: bool = True
    allow_paid_apis: bool = False
    hf_zerogpu_daily_limit_sec: int = Field(default=300, ge=0)


class BackupConfig(BaseModel):
    max_snapshots_to_keep: int = Field(default=10, ge=1)
    verify_checksums_on_restore: bool = True


class StudioConfig(BaseModel):
    project_name: str = "Universal 3D Studio"
    vault_root: Path = Path(r"D:\3DAssetVault")
    blender_exe: Path = Path(r"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe")
    unity_exe: Path = Path(r"D:\Unity\Editors\6000.3.29f1\Editor\Unity.exe")
    unity_project_path: Path = Path(r"D:\NelloreGame")
    log_dir: Path = Path("logs")
    log_level: str = "INFO"
    default_target_platform: str = "Android"
    android_budgets: dict[str, AssetBudget] = Field(default_factory=dict)
    generation: GenerationConfig = Field(default_factory=GenerationConfig)
    backup: BackupConfig = Field(default_factory=BackupConfig)


class AssetRecord(BaseModel):
    asset_uuid: str
    asset_id: str
    category: str
    subtype: str
    name: str
    description: str = ""
    current_version: Optional[str] = None
    approved_version: Optional[str] = None
    derived_from_uuid: Optional[str] = None
    derived_from_ver: Optional[str] = None
    public_ast_id: Optional[str] = None
    is_favorite: bool = False
    status: str = "ACTIVE"
    archived_at: Optional[str] = None
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class AssetVersionRecord(BaseModel):
    version_id: str
    asset_uuid: str
    version_tag: str
    lifecycle_state: LifecycleState = LifecycleState.DRAFT
    generation_method: str
    ai_model_name: Optional[str] = None
    ai_model_version: Optional[str] = None
    blender_version: Optional[str] = None
    source_reference: Optional[str] = None
    source_license: str
    commercial_ok: bool = True
    target_platform: str = "Android"
    dimensions_json: Optional[dict[str, float]] = None
    polycount_lod0: Optional[int] = None
    polycount_lod1: Optional[int] = None
    polycount_lod2: Optional[int] = None
    texture_info_json: Optional[dict[str, Any]] = None
    change_notes: str = ""
    vault_rel_path: str
    created_at: str = Field(default_factory=utc_now_iso)
    approved_at: Optional[str] = None


class AssetFileRecord(BaseModel):
    role: str
    rel_path: str
    sha256: str
    size_bytes: int = Field(ge=0)
    created_at: str = Field(default_factory=utc_now_iso)


class JobRecord(BaseModel):
    job_id: str
    asset_uuid: Optional[str] = None
    version_tag: Optional[str] = None
    job_type: str
    status: JobStatus = JobStatus.QUEUED
    payload_json: dict[str, Any] = Field(default_factory=dict)
    result_json: Optional[dict[str, Any]] = None
    error_message: Optional[str] = None
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    created_at: str = Field(default_factory=utc_now_iso)
