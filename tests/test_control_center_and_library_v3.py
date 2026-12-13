"""Tests for v3 Central Asset Library extensions, Engine/Quota timers & Live Control Center."""

from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from studio3d.control_center.service import ControlCenterService
from studio3d.core.config import load_config
from studio3d.core.jobs import JobManager
from studio3d.core.models import JobStatus, LifecycleState
from studio3d.generation.engine_advisor import EngineRegistryService
from studio3d.registry.asset_library import AssetLibrary
from studio3d.registry.database import SCHEMA_VERSION, DatabaseManager
from studio3d.registry.storage import VaultStorage
from studio3d.web.app import create_app


def _make_sample_asset(lib: AssetLibrary, tmp_path: Path, name: str = "Test Bullet") -> str:
    asset = lib.create_asset("VEH", "BIKE", name, description="Motorcycle model", tags=["moto"])
    staged = tmp_path / f"staged_{asset.asset_id}"
    staged.mkdir(parents=True, exist_ok=True)
    glb = staged / "model.glb"
    glb.write_bytes(b"glTF-TEST-PAYLOAD-1234567890")
    ver = lib.commit_version(
        asset_id=asset.asset_id,
        generation_method="blender_parametric",
        source_license="Custom-Original",
        files=[{"role": "glb", "src_path": glb}],
    )
    lib.record_qa_report(asset.asset_id, ver.version_tag, True, {"check": {"pass": True}})
    lib.approve_version(asset.asset_id, ver.version_tag)
    return asset.asset_id


def test_library_ast_id_projects_collections_archive_where_used_and_dedup(tmp_path: Path) -> None:
    cfg = load_config(overrides={"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")})
    storage = VaultStorage(cfg.vault_root)
    storage.initialize_vault()
    db = DatabaseManager(storage.db_path)
    assert db.initialize() == SCHEMA_VERSION

    lib = AssetLibrary(storage, db)
    asset_id = _make_sample_asset(lib, tmp_path)
    asset = lib.get_asset(asset_id)
    assert asset.public_ast_id == "AST-000001"
    # Retrieve cleanly using AST-* alias too
    assert lib.get_asset("AST-000001").asset_uuid == asset.asset_uuid

    # Favorite & search filter
    fav = lib.toggle_favorite(asset_id, True)
    assert fav.is_favorite is True
    assert len(lib.search_assets(favorite_only=True)) == 1

    # Link across 2 separate projects & 1 collection + Where-Used check
    lib.record_project_usage(asset_id, "v001", "NelloreExpress", notes="Player bike")
    lib.record_project_usage(asset_id, "v001", "TrafficShowcase", notes="Traffic NPC")
    col = lib.create_collection("Two Wheelers Pack")
    assert col["collection_id"] == "COL-000001"
    lib.add_to_collection(col["collection_id"], asset_id)

    wu = lib.where_used(asset_id)
    proj_names = {p["name"] for p in wu["projects"]}
    assert proj_names == {"NelloreExpress", "TrafficShowcase"}
    assert len(wu["collections"]) == 1
    assert len(lib.search_assets(collection_id="COL-000001")) == 1

    # SHA-256 duplicate detection
    bundle = lib.retrieve_asset(asset_id)
    glb_sha = bundle["files"][0]["sha256"]
    dupes = lib.find_duplicates_by_sha256(glb_sha)
    assert len(dupes) == 1 and dupes[0]["asset_id"] == asset_id

    # Non-destructive archive & restore preserves history and versions
    archived = lib.archive_asset(asset_id, reason="End of season")
    assert archived.status == "ARCHIVED"
    assert archived.archived_at is not None
    assert len(lib.search_assets(status="ACTIVE")) == 0
    assert len(lib.search_assets(include_archived=True)) == 1
    assert len(lib.list_versions(asset_id)) == 1
    restored = lib.restore_asset(asset_id, reason="Needed again")
    assert restored.status == "ACTIVE"


def test_engine_advisor_and_plan_timers(tmp_path: Path) -> None:
    cfg = load_config(overrides={"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")})
    storage = VaultStorage(cfg.vault_root)
    storage.initialize_vault()
    db = DatabaseManager(storage.db_path)
    db.initialize()

    svc = EngineRegistryService(db, cfg)
    ov = svc.list_overview()
    assert len(ov["engines"]) >= 5
    hf_plan = next(p for p in ov["plans"] if p["provider_key"] == "hf_zerogpu")
    assert hf_plan["seconds_until_reset"] is not None

    rec = svc.recommend("ANIM", "WILD", has_images=True, has_multiview=True)
    assert rec["recommended_engine_id"] == "hf_hunyuan2mv"

    reset_at = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    exp_at = (datetime.now(timezone.utc) + timedelta(days=20)).isoformat()
    updated = svc.upsert_plan(
        provider_key="tripo_v3",
        plan_name="Tripo Studio Test",
        is_paid=True,
        is_active=True,
        quota_unit="credits",
        quota_limit=2000,
        quota_used=250,
        quota_resets_at=reset_at,
        plan_expires_at=exp_at,
        monthly_cost_usd=29.0,
    )
    tripo = next(p for p in updated["plans"] if p["provider_key"] == "tripo_v3")
    assert tripo["quota_remaining"] == 1750
    assert tripo["seconds_until_reset"] > 10000
    assert tripo["seconds_until_expiry"] > 1000000


def test_control_center_strict_verification_regression_and_gates(tmp_path: Path) -> None:
    cfg = load_config(overrides={"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")})
    storage = VaultStorage(cfg.vault_root)
    storage.initialize_vault()
    db = DatabaseManager(storage.db_path)
    db.initialize()

    cc = ControlCenterService(db, storage, cfg)
    ov0 = cc.get_overview()
    assert len(ov0["phases"]) == 8
    assert ov0["summary"]["on_hold"] >= 50
    assert "local_active_total" in ov0["summary"] and "local_verified_pct" in ov0["summary"]
    assert cc.get_task_detail("TSK-PH5-REG")["task"]["status"] == "ON_HOLD"
    # Phases 5-8 must NEVER be inflated as completed
    for ph in ov0["phases"]:
        if ph["phase_code"] in {"PH5", "PH6", "PH7", "PH8"}:
            assert ph["verified_pct"] == 0.0
            assert ph["implementation_pct"] == 0.0

    # Quick verify upgrades fast non-pytest tasks, while skipping ON_HOLD future tasks
    run_q = cc.run_verification(scope="quick")
    assert run_q["summary"]["tasks_checked"] > 0
    assert cc.get_task_detail("TSK-PH5-REG")["task"]["status"] == "ON_HOLD"
    ov1 = cc.get_overview()
    assert ov1["summary"]["implementation_pct"] >= ov1["summary"]["verified_pct"]

    # Real pytest verification on TSK-PH1-PYTHON promotes ONLY after genuine test pass
    cc.run_verification(scope="task", target_task_id="TSK-PH1-PYTHON")
    detail = cc.get_task_detail("TSK-PH1-PYTHON")
    assert detail["task"]["status"] == "VERIFIED_COMPLETE"
    assert len(detail["evidence"]) >= 1

    # Simulate regression failure -> status must automatically reopen to BLOCKED + log history
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO task_acceptance_criteria (criterion_id, task_id, label, verifier_type, verifier_target, is_mandatory) VALUES (?, ?, ?, ?, ?, 1)",
            ("CRT-REG-FAIL", "TSK-PH1-PYTHON", "Missing sentinel file check", "FILE_CHECK", "non_existent_regression_file.xyz"),
        )
    res_reg = cc.run_verification(scope="task", target_task_id="TSK-PH1-PYTHON")
    assert res_reg["overall_pass"] is False
    reopened = cc.get_task_detail("TSK-PH1-PYTHON")
    assert reopened["task"]["status"] == "BLOCKED"
    assert any(h["new_status"] == "BLOCKED" for h in reopened["history"])

    # Founder gate lock prevents auto-approval of gated task without Founder sign-off
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO task_acceptance_criteria (criterion_id, task_id, label, verifier_type, verifier_target, is_mandatory) VALUES (?, ?, ?, ?, ?, 1)",
            ("CRT-GATED-PASS", "TSK-PH5-REG", "Dummy tech check", "CAPABILITY_CHECK", "env_and_vault_health"),
        )
    cc.run_verification(scope="task", target_task_id="TSK-PH5-REG")
    gated_detail = cc.get_task_detail("TSK-PH5-REG")
    assert gated_detail["task"]["status"] == "NEEDS_REVIEW"

    # Once Founder explicitly approves G5, verification promotes it cleanly
    cc.decide_gate("G5", "APPROVED", notes="Approved in unit test")
    cc.run_verification(scope="task", target_task_id="TSK-PH5-REG")
    assert cc.get_task_detail("TSK-PH5-REG")["task"]["status"] == "VERIFIED_COMPLETE"


def test_job_stale_recovery_and_local_text_intake(tmp_path: Path) -> None:
    cfg = load_config(overrides={"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")})
    storage = VaultStorage(cfg.vault_root)
    storage.initialize_vault()
    db = DatabaseManager(storage.db_path)
    db.initialize()

    jm = JobManager(db)
    running_job = jm.create_job("GENERATE", payload={"prompt": "red helmet"})
    jm.start_job(running_job.job_id)
    assert jm.recover_stale_running_jobs("Restart test") == 1
    recovered = jm.get_job(running_job.job_id)
    assert recovered.status == JobStatus.FAILED
    assert recovered.error_message == "Restart test"
    assert jm.recover_stale_running_jobs("Restart test") == 0

    cc = ControlCenterService(db, storage, cfg)
    txt_run = cc.run_verification(scope="task", target_task_id="TSK-PH1-TXT23D")
    assert txt_run["overall_pass"] is True
    assert cc.get_task_detail("TSK-PH1-TXT23D")["task"]["status"] == "VERIFIED_COMPLETE"


def test_v3_api_routes_and_clean_ui_markers(tmp_path: Path) -> None:
    cfg = load_config(overrides={"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")})
    app = create_app(config_override=cfg)
    client = TestClient(app)

    idx = client.get("/").text
    for marker in ("studio-stage-wrap", "studio-mode-bar", "studio-helper-drawer", "vault-ready-form", "resetHfQuota", "hf-token-input", "tab-engines", "tab-control", "tab-ops", 'type="importmap"'):
        assert marker in idx

    assert client.get("/api/engines/overview").status_code == 200
    assert client.get("/api/engines/recommend", params={"category": "VEH", "subtype": "BIKE"}).status_code == 200

    ov = client.get("/api/control-center/overview").json()
    assert len(ov["phases"]) == 8 and len(ov["founder_gates"]) == 9
    assert client.post("/api/control-center/verify", json={"scope": "quick"}).status_code == 200
    assert client.post("/api/control-center/discover").status_code == 200

    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (10, 20, 30)).save(buf, format="PNG")
    buf.seek(0)
    dup = client.post("/api/assets/check-duplicate", files=[("file", ("sample.png", buf.getvalue(), "image/png"))]).json()
    assert dup["duplicate_found"] is False and len(dup["sha256"]) == 64

    # Security hardening: reject untrusted script / .blend uploads on /api/generate/produce
    bad = client.post(
        "/api/generate/produce",
        data={"category": "PROP", "subtype": "CHAIR", "name": "Bad Upload"},
        files=[("external_model", ("evil.blend", b"BLENDER_FAKE_SCRIPT", "application/octet-stream"))],
    )
    assert bad.status_code == 400
    assert client.get("/api/materials").status_code == 200
    assert client.get("/api/engines/benchmarks").status_code == 200

    # Asset delete confirmation guard + queued job cancellation API
    cfg_live = load_config(overrides={"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")})
    storage_live = VaultStorage(cfg_live.vault_root)
    db_live = DatabaseManager(storage_live.db_path)
    lib_live = AssetLibrary(storage_live, db_live)
    aid = _make_sample_asset(lib_live, tmp_path, name="Temp Test Crate")
    assert client.delete(f"/api/assets/{aid}").status_code == 400
    deleted = client.delete(f"/api/assets/{aid}", params={"confirm": "true"})
    assert deleted.status_code == 200
    assert deleted.json()["deleted_asset_id"] == aid

    queued_job = JobManager(db_live).create_job("GENERATE", payload={"name": "Cancel Me"})
    cancelled = client.post(f"/api/jobs/{queued_job.job_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"

    # Studio inline HF token + local quota reset
    tok = client.post("/api/ai/hf-token", json={"hf_token": "hf_test_12345"})
    assert tok.status_code == 200
    assert tok.json()["hf_token_configured"] is True
    assert tok.json()["hf_zerogpu_remaining_sec"] == cfg.generation.hf_zerogpu_daily_limit_sec
    rst = client.post("/api/ai/hf-quota/reset")
    assert rst.status_code == 200
    assert rst.json()["hf_zerogpu_remaining_sec"] == cfg.generation.hf_zerogpu_daily_limit_sec
    client.post("/api/ai/hf-token", json={"hf_token": ""})

    # Direct Ready Asset Vault Import (.glb + preview image + optional .blend)
    ready_res = client.post(
        "/api/vault/import-ready",
        data={"category": "VEH", "subtype": "AUTO", "name": "Ready Glass Auto"},
        files=[
            ("model_file", ("ready.glb", b"glTF-READY-PAYLOAD-001", "application/octet-stream")),
            ("extra_blend", ("ready.blend", b"BLENDER-v503", "application/octet-stream")),
            ("preview_images", ("front.png", buf.getvalue(), "image/png")),
        ],
    )
    assert ready_res.status_code == 200
    rdata = ready_res.json()
    assert rdata["lifecycle_state"] == "APPROVED" and rdata["files_committed"] == 3
    detail_r = client.get(f"/api/assets/{rdata['asset_id']}").json()
    assert {f["role"] for f in detail_r["files"]} == {"glb", "blend", "preview"}

    # Draft asset (0 committed versions) must be selectable (200) and deletable
    draft = lib_live.create_asset("VEH", "BIKE", "Unfinished Draft Bike")
    draft_det = client.get(f"/api/assets/{draft.asset_id}")
    assert draft_det.status_code == 200 and draft_det.json()["is_draft"] is True
    assert client.delete(f"/api/assets/{draft.asset_id}", params={"confirm": "true"}).status_code == 200
