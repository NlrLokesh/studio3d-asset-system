"""Automated verification tests for Phase 2 System Foundation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from studio3d.cli.main import main as cli_main
from studio3d.core.checksums import compute_sha256, verify_sha256
from studio3d.core.config import load_config
from studio3d.core.exceptions import (
    BackupError,
    ChecksumMismatchError,
    ConfigurationError,
    JobExecutionError,
    VaultStorageError,
)
from studio3d.core.jobs import JobManager
from studio3d.core.logging_setup import configure_logging
from studio3d.core.models import JobStatus
from studio3d.registry.backup import BackupManager
from studio3d.registry.database import SCHEMA_VERSION, DatabaseManager
from studio3d.registry.storage import VaultStorage


def test_config_loads_and_supports_overrides(tmp_path: Path) -> None:
    cfg = load_config(overrides={"vault_root": str(tmp_path / "vault")})
    assert cfg.vault_root == tmp_path / "vault"
    assert cfg.generation.allow_paid_apis is False
    assert "vehicle" in cfg.android_budgets
    assert cfg.android_budgets["vehicle"].lod0_max_tris == 8000


def test_config_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError):
        load_config(config_path=tmp_path / "missing.json")


def test_logging_writes_rotating_file(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    logger = configure_logging(log_dir, level="DEBUG", console=False)
    logger.info("foundation test log line")
    for h in list(logger.handlers):
        h.flush()
        h.close()
    log_file = log_dir / "studio3d.log"
    assert log_file.is_file()
    assert "foundation test log line" in log_file.read_text(encoding="utf-8")


def test_checksum_compute_and_detect_corruption(tmp_path: Path) -> None:
    target = tmp_path / "mesh.bin"
    target.write_bytes(b"motorcycle-geometry-payload")
    digest = compute_sha256(target)
    verify_sha256(target, digest)

    target.write_bytes(b"corrupted-payload")
    with pytest.raises(ChecksumMismatchError):
        verify_sha256(target, digest)


def test_vault_storage_and_path_traversal_guard(tmp_path: Path) -> None:
    vault = VaultStorage(tmp_path / "vault")
    vault.initialize_vault()
    for name in ("db", "assets", "staging", "exports", "backups"):
        assert (vault.vault_root / name).is_dir()

    with pytest.raises(VaultStorageError):
        vault.resolve_safe_path("../../outside.txt")

    staging = vault.allocate_job_staging("JOB-20261207-0001")
    assert staging.is_dir()
    sidecar = staging / "asset.json"
    VaultStorage.write_json_atomic(sidecar, {"asset_id": "VEH-BIKE-000001"})
    assert VaultStorage.read_json(sidecar)["asset_id"] == "VEH-BIKE-000001"
    vault.cleanup_job_staging("JOB-20261207-0001")
    assert not staging.exists()


def test_database_schema_fts5_and_integrity(tmp_path: Path) -> None:
    vault = VaultStorage(tmp_path / "vault")
    vault.initialize_vault()
    db = DatabaseManager(vault.db_path)
    applied = db.initialize()
    assert applied == SCHEMA_VERSION
    assert db.integrity_check() is True

    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO assets_fts (asset_id, name, category, subtype, description, tags, projects) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("VEH-BIKE-000001", "Commuter Motorcycle", "VEH", "BIKE", "Indian street bike", "motorcycle", "NelloreExpress"),
        )
        rows = conn.execute(
            "SELECT asset_id FROM assets_fts WHERE assets_fts MATCH 'motorcycle'"
        ).fetchall()
    assert [r["asset_id"] for r in rows] == ["VEH-BIKE-000001"]


def test_job_manager_lifecycle_success_failure_cancel(tmp_path: Path) -> None:
    vault = VaultStorage(tmp_path / "vault")
    vault.initialize_vault()
    db = DatabaseManager(vault.db_path)
    db.initialize()
    jm = JobManager(db)

    j1 = jm.create_job("foundation_check", {"step": 1})
    assert j1.status == JobStatus.QUEUED
    done = jm.run_job(j1.job_id, lambda job: {"ok": True, "id": job.job_id})
    assert done.status == JobStatus.SUCCEEDED
    assert done.result_json == {"ok": True, "id": j1.job_id}

    j2 = jm.create_job("failing_job", {})
    with pytest.raises(RuntimeError):
        jm.run_job(j2.job_id, lambda _job: (_ for _ in ()).throw(RuntimeError("boom")))
    failed = jm.get_job(j2.job_id)
    assert failed.status == JobStatus.FAILED
    assert "RuntimeError: boom" in (failed.error_message or "")

    j3 = jm.create_job("cancelled_job", {})
    cancelled = jm.cancel_job(j3.job_id)
    assert cancelled.status == JobStatus.CANCELLED

    with pytest.raises(JobExecutionError):
        jm.start_job(j1.job_id)


def test_backup_snapshot_verify_and_restore(tmp_path: Path) -> None:
    vault = VaultStorage(tmp_path / "vault")
    vault.initialize_vault()
    db = DatabaseManager(vault.db_path)
    db.initialize()

    # Seed a job and a sidecar file
    jm = JobManager(db)
    j = jm.create_job("seed_job", {"note": "before_backup"})
    sidecar = vault.assets_dir / "VEH" / "VEH-BIKE-000001" / "asset.json"
    VaultStorage.write_json_atomic(sidecar, {"asset_id": "VEH-BIKE-000001"})

    bm = BackupManager(vault, db, max_snapshots=2)
    snap = bm.create_snapshot(label="test")
    assert bm.verify_snapshot(snap) is True
    assert (snap / "metadata" / "VEH" / "VEH-BIKE-000001" / "asset.json").is_file()

    # Mutate active DB after backup, then restore from snapshot
    jm.create_job("after_backup", {"note": "should_vanish"})
    assert len(jm.list_jobs()) == 2
    bm.restore_database(snap)
    restored_jobs = jm.list_jobs()
    assert len(restored_jobs) == 1
    assert restored_jobs[0].job_id == j.job_id

    # Tampering with snapshot DB triggers BackupError
    (snap / "asset_library.sqlite").write_bytes(b"corrupted")
    with pytest.raises(BackupError):
        bm.verify_snapshot(snap)


def test_cli_init_health_backup_jobs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    cfg_file = tmp_path / "cfg.json"
    cfg_file.write_text(
        json.dumps(
            {
                "vault_root": str(tmp_path / "vault"),
                "log_dir": str(tmp_path / "logs"),
            }
        ),
        encoding="utf-8",
    )

    assert cli_main(["--config", str(cfg_file), "init"]) == 0
    init_out = json.loads(capsys.readouterr().out)
    assert init_out["status"] == "ok"

    assert cli_main(["--config", str(cfg_file), "health"]) == 0
    health_out = json.loads(capsys.readouterr().out)
    assert health_out["db_integrity_ok"] is True

    assert cli_main(["--config", str(cfg_file), "backup", "create", "--label", "cli"]) == 0
    backup_out = json.loads(capsys.readouterr().out)
    assert backup_out["verified"] is True

    assert cli_main(["--config", str(cfg_file), "jobs", "list"]) == 0
    jobs_out = json.loads(capsys.readouterr().out)
    assert jobs_out["jobs"] == []
