"""End-to-end API tests verifying every control in the Phase 8 Dashboard connects to real services."""

from __future__ import annotations

import io
import json
import time
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from studio3d.core.config import load_config
from studio3d.web.app import create_app


def test_dashboard_all_20_controls_wired_to_real_operations(tmp_path: Path) -> None:
    cfg_file = tmp_path / "dash_cfg.json"
    mock_unity = tmp_path / "MockUnity"
    (mock_unity / "Assets").mkdir(parents=True)
    (mock_unity / "ProjectSettings").mkdir(parents=True)

    cfg = load_config(
        overrides={
            "vault_root": str(tmp_path / "vault"),
            "log_dir": str(tmp_path / "logs"),
            "unity_project_path": str(mock_unity),
        }
    )
    cfg_file.write_text(json.dumps(cfg.model_dump(mode="json"), indent=2), encoding="utf-8")

    app = create_app(config_path=cfg_file, config_override=cfg)
    client = TestClient(app)

    # 1. HTML UI & static files
    r_idx = client.get("/")
    assert r_idx.status_code == 200
    assert "Studio3D" in r_idx.text
    assert 'type="importmap"' in r_idx.text
    assert "three/addons/" in r_idx.text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/styles.css").status_code == 200

    # 2. Health & AI backends
    health = client.get("/api/health").json()
    assert health["status"] == "healthy"
    assert health["db_integrity_ok"] is True
    assert health["allow_paid_apis"] is False

    backends = client.get("/api/ai/backends").json()
    assert backends["backends"]["blender_parametric"]["available"] is True

    # 3. Analyze request
    r_an = client.post(
        "/api/generate/analyze",
        data={"category": "PROP", "subtype": "CRATE", "name": "Dash Crate", "description": "Wooden crate"},
    )
    assert r_an.status_code == 200
    assert r_an.json()["recommended_backend"] == "blender_parametric"

    # 4. Produce real asset via Blender (sync=false -> runs full pipeline now)
    r_prod = client.post(
        "/api/generate/produce",
        data={
            "category": "PROP",
            "subtype": "CRATE",
            "name": "Dashboard Crate",
            "description": "Crate produced via dashboard API",
            "bake_resolution": "128",
            "bake_samples": "4",
            "preview_size": "128",
            "background": "false",
        },
    )
    assert r_prod.status_code == 200
    prod_res = r_prod.json()["result"]
    asset_id = prod_res["asset_id"]
    assert asset_id == "PROP-CRATE-000001"
    assert prod_res["qa_pass"] is True

    # 5. Asset library, search, detail, file serving (GLB + preview), comparison
    assets = client.get("/api/assets", params={"query": "Crate"}).json()
    assert assets["count"] == 1

    detail = client.get(f"/api/assets/{asset_id}").json()
    assert detail["checksums_verified"] is True
    glb_rel = next(f["rel_path"] for f in detail["files"] if f["role"] == "glb")
    r_glb = client.get(f"/api/assets/{asset_id}/versions/v001/file", params={"rel_path": glb_rel})
    assert r_glb.status_code == 200
    assert len(r_glb.content) > 100

    cmp_res = client.get("/api/compare", params={"left_id": asset_id, "right_id": asset_id}).json()
    assert cmp_res["left"]["asset"]["asset_id"] == asset_id

    # 6. Export Unity package & stage isolated Unity integration
    r_pkg = client.post(f"/api/assets/{asset_id}/unity-package", json={"project_name": "NelloreExpress"})
    assert r_pkg.status_code == 200
    assert Path(r_pkg.json()["manifest"]).is_file()

    u_status = client.get("/api/unity/status").json()
    assert u_status["project_exists"] is True

    r_int = client.post(f"/api/unity/integrate/{asset_id}", params={"verify": "false"})
    assert r_int.status_code == 200
    assert Path(r_int.json()["staged"]["editor_script"]).is_file()

    # 7. Jobs, logs, errors, storage, clean-staging
    assert len(client.get("/api/jobs").json()["jobs"]) >= 1
    assert len(client.get("/api/logs").json()["lines"]) >= 1
    assert "failed_jobs" in client.get("/api/errors").json()
    assert client.get("/api/storage").json()["folders"]["assets"]["bytes"] > 0
    assert client.post("/api/storage/clean-staging").status_code == 200

    # 8. Backups: create -> list -> verify -> restore
    bk = client.post("/api/backups", params={"label": "api_test"}).json()
    assert bk["verified"] is True
    assert len(client.get("/api/backups").json()["snapshots"]) >= 1
    assert client.post("/api/backups/verify", json={"snapshot_name": bk["name"]}).json()["verified"] is True
    assert client.post("/api/backups/restore", json={"snapshot_name": bk["name"]}).json()["status"] == "ok"

    # 9. Config read & patch + vault-only HF token management + Tripo-stage UI markers
    patched = client.patch("/api/config", json={"log_level": "DEBUG", "max_snapshots_to_keep": 5}).json()
    assert patched["log_level"] == "DEBUG"
    assert patched["backup"]["max_snapshots_to_keep"] == 5

    tok_res = client.post("/api/ai/hf-token", json={"hf_token": "hf_test_vault_only"})
    assert tok_res.status_code == 200 and tok_res.json()["hf_token_configured"] is True
    ai_info = client.get("/api/ai/backends").json()
    assert ai_info["hf_token_configured"] is True
    assert "hf_test_vault_only" not in json.dumps(ai_info)
    assert client.post("/api/ai/hf-token", json={"hf_token": ""}).json()["hf_token_configured"] is False

    html_now = client.get("/").text
    assert "studio-stage-wrap" in html_now and "hf-token-input" in html_now


def test_dashboard_background_job_with_laptop_image_upload(tmp_path: Path) -> None:
    mock_unity = tmp_path / "MockUnity"
    (mock_unity / "Assets").mkdir(parents=True)
    (mock_unity / "ProjectSettings").mkdir(parents=True)
    cfg = load_config(
        overrides={
            "vault_root": str(tmp_path / "vault"),
            "log_dir": str(tmp_path / "logs"),
            "unity_project_path": str(mock_unity),
        }
    )
    app = create_app(config_override=cfg)
    client = TestClient(app)

    buf = io.BytesIO()
    Image.new("RGB", (512, 512), color=(140, 90, 40)).save(buf, format="PNG")
    buf.seek(0)

    r_q = client.post(
        "/api/generate/produce",
        data={
            "category": "ANIM",
            "subtype": "WILD",
            "name": "Uploaded Photo Dog",
            "description": "Dog from laptop photo",
            "bake_resolution": "128",
            "bake_samples": "2",
            "preview_size": "128",
            "allow_cloud": "false",
            "background": "true",
        },
        files=[("images", ("laptop_dog.png", buf.getvalue(), "image/png"))],
    )
    assert r_q.status_code == 200
    body = r_q.json()
    assert body["mode"] == "queued"
    job_id = body["job_id"]
    asset_id = body["asset_id"]
    assert asset_id == "ANIM-WILD-000001"

    # Immediately visible in /api/jobs BEFORE completion so frontend never cancels polling early!
    jobs_now = client.get("/api/jobs").json()["jobs"]
    assert any(j["job_id"] == job_id for j in jobs_now)

    # Poll until SUCCEEDED
    final_job = None
    for _ in range(90):
        jobs_list = client.get("/api/jobs").json()["jobs"]
        match = next(j for j in jobs_list if j["job_id"] == job_id)
        if match["status"] in ("SUCCEEDED", "FAILED"):
            final_job = match
            break
        time.sleep(0.5)

    assert final_job is not None and final_job["status"] == "SUCCEEDED"
    detail = client.get(f"/api/assets/{asset_id}").json()
    assert detail["asset"]["approved_version"] == "v001"
    assert any(f["role"] == "ref_image" for f in detail["files"])
