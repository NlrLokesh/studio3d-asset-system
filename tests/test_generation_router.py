"""Tests for Phase 5 AI 3D Generation Engine, Intake Analysis, and Fallback Routing."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from studio3d.core.config import load_config
from studio3d.core.exceptions import JobExecutionError
from studio3d.core.pipeline import ProductionPipeline
from studio3d.generation.backends import (
    BlenderParametricBackend,
    ExternalImportBackend,
    HuggingFaceZeroGPUBackend,
    LocalTripoSRBackend,
)
from studio3d.generation.hf_auth import resolve_hf_token, save_hf_token
from studio3d.generation.image_prep import prepare_reference_image
from studio3d.generation.intake import AssetRequest
from studio3d.generation.real_world_matcher import compare_real_world_assets
from studio3d.generation.router import GenerationRouter
from studio3d.mcp_server import handle_mcp_request


def _make_png(path: Path, size: tuple[int, int] = (512, 512)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color=(180, 40, 40)).save(path)
    return path


def test_single_image_discloses_missing_views_and_approximate_nature(tmp_path: Path) -> None:
    cfg = load_config(overrides={"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")})
    router = GenerationRouter(cfg)
    img = _make_png(tmp_path / "side.png", (640, 480))

    analysis = router.analyze(
        AssetRequest(
            category="VEH",
            subtype="BIKE",
            name="Red Commuter Bike",
            reference_images=[img],
            view_angles=["side"],
        )
    )
    assert analysis.is_valid is True
    assert analysis.is_exact_replica is False
    assert "front_3q" in analysis.missing_views
    assert "rear_3q" in analysis.missing_views
    assert any("Single reference photo cannot reveal hidden surfaces" in a for a in analysis.reconstruction_assumptions)
    assert analysis.recommended_backend == "blender_parametric"


def test_multi_view_analysis_and_low_res_warning(tmp_path: Path) -> None:
    cfg = load_config(overrides={"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")})
    router = GenerationRouter(cfg)
    imgs = [
        _make_png(tmp_path / "v1.png", (128, 128)),
        _make_png(tmp_path / "v2.png", (512, 512)),
        _make_png(tmp_path / "v3.png", (512, 512)),
    ]

    analysis = router.analyze(
        AssetRequest(
            category="PROP",
            subtype="CHAIR",
            name="Cafe Chair",
            reference_images=imgs,
            view_angles=["front", "side", "back"],
        )
    )
    assert analysis.is_valid is True
    assert analysis.missing_views == []
    assert any("Low-resolution" in w for w in analysis.warnings)


def test_hf_zerogpu_quota_and_automatic_fallback(tmp_path: Path) -> None:
    cfg = load_config(
        overrides={
            "vault_root": str(tmp_path / "vault"),
            "log_dir": str(tmp_path / "logs"),
            "generation": {
                "prefer_offline_fallback": True,
                "allow_paid_apis": False,
                "hf_zerogpu_daily_limit_sec": 60,
            },
        }
    )
    img = _make_png(tmp_path / "chair.png")
    fake_glb = tmp_path / "space_out.glb"
    fake_glb.write_bytes(b"glTF-FAKE-PAYLOAD")

    class _FakeClient:
        def __init__(self, _space: str) -> None:
            pass

        def predict(self, _img: str) -> str:
            return str(fake_glb)

    hf = HuggingFaceZeroGPUBackend(estimated_sec_per_call=60, client_factory=_FakeClient)
    router = GenerationRouter(
        cfg,
        backends=[BlenderParametricBackend(), ExternalImportBackend(), hf, LocalTripoSRBackend()],
    )

    # First call uses free ZeroGPU cloud quota (60s of 60s)
    req = AssetRequest(category="PROP", subtype="CHAIR", name="Wooden Chair", reference_images=[img])
    _, res1 = router.generate(req, tmp_path / "s1")
    assert res1.backend_name == "hf_zerogpu"
    assert res1.is_cloud is True
    assert hf.get_remaining_quota_sec(cfg) == 0

    # Second call automatically falls back to offline blender_parametric once daily quota hits 0
    _, res2 = router.generate(req, tmp_path / "s2")
    assert res2.backend_name == "blender_parametric"
    assert res2.is_cloud is False

    # Offline mode skips cloud even if quota were available
    req_offline = AssetRequest(
        category="PROP",
        subtype="CHAIR",
        name="Offline Chair",
        reference_images=[img],
        allow_cloud=False,
    )
    _, res3 = router.generate(req_offline, tmp_path / "s3")
    assert res3.backend_name == "blender_parametric"


def test_external_import_backend_feeds_pipeline_with_real_blender(tmp_path: Path) -> None:
    cfg = load_config(overrides={"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")})
    pipeline = ProductionPipeline(cfg)

    # First produce a real parametric prop GLB to act as a stand-in TRELLIS.2 web export.
    p1 = pipeline.produce_asset(
        AssetRequest(
            category="PROP",
            subtype="CRATE",
            name="Seed Crate",
            description="Wooden street crate",
            tags=["crate", "prop"],
        ),
        bake_resolution=128,
        bake_samples=4,
        preview_size=128,
    )
    assert p1["qa_pass"] is True
    bundle1 = pipeline.library.retrieve_asset(p1["asset_id"])
    glb_file = next(Path(f["abs_path"]) for f in bundle1["files"] if f["role"] == "glb")

    # Now ingest that GLB through external_import backend -> Blender cleanup/bake/LOD/QA -> register
    p2 = pipeline.produce_asset(
        AssetRequest(
            category="PROP",
            subtype="CRATE",
            name="Imported Space Crate",
            description="Crate imported from external TRELLIS.2 GLB",
            external_model_path=glb_file,
            external_model_source="TRELLIS.2",
            external_model_license="MIT",
            target_length_m=1.1,
            tags=["imported", "trellis"],
        ),
        bake_resolution=128,
        bake_samples=4,
        preview_size=128,
    )
    assert p2["backend_used"] == "external_import"
    assert p2["qa_pass"] is True
    assert p2["lifecycle_state"] == "APPROVED"


def test_cli_generate_backends_and_analyze(tmp_path: Path) -> None:
    cfg_path = tmp_path / "cfg.json"
    cfg_path.write_text(
        json.dumps({"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")}),
        encoding="utf-8",
    )
    img = _make_png(tmp_path / "bike.png")

    b_proc = subprocess.run(
        [sys.executable, "-m", "studio3d.cli.main", "--config", str(cfg_path), "generate", "backends"],
        capture_output=True,
        text=True,
        check=True,
    )
    backends = json.loads(b_proc.stdout)
    assert backends["blender_parametric"]["available"] is True
    assert backends["external_import"]["available"] is True
    assert backends["blender_parametric"]["is_cloud"] is False
    assert backends["hf_zerogpu"]["is_cloud"] is True

    a_proc = subprocess.run(
        [
            sys.executable, "-m", "studio3d.cli.main", "--config", str(cfg_path),
            "generate", "analyze",
            "--category", "VEH", "--subtype", "BIKE", "--name", "Test Bike",
            "--image", str(img), "--views", "side",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    analysis = json.loads(a_proc.stdout)
    assert analysis["is_exact_replica"] is False
    assert analysis["recommended_backend"] == "blender_parametric"


def test_hf_zerogpu_free_spaces_and_fallback(tmp_path: Path) -> None:
    cfg = load_config(
        overrides={
            "vault_root": str(tmp_path / "vault"),
            "log_dir": str(tmp_path / "logs"),
            "generation": {"prefer_offline_fallback": True, "hf_zerogpu_daily_limit_sec": 180},
        }
    )
    img = _make_png(tmp_path / "husky.png")
    seg_img = _make_png(tmp_path / "husky_seg.png")
    preview_mp4 = tmp_path / "preview.mp4"
    preview_mp4.write_bytes(b"mp4")
    trellis_glb = tmp_path / "trellis.glb"
    trellis_glb.write_bytes(b"glTF-TRELLIS")
    instant_obj = tmp_path / "instant.obj"
    instant_obj.write_bytes(b"v 0 0 0")
    instant_glb = tmp_path / "instant.glb"
    instant_glb.write_bytes(b"glTF-INSTANT")

    called_endpoints: list[tuple[str, str]] = []

    class _SpaceClient:
        def __init__(self, space_id: str, fail_primary: bool = False) -> None:
            self.space_id = space_id
            self.fail_primary = fail_primary

        def predict(self, *args, api_name=None, **kwargs):
            called_endpoints.append((self.space_id, str(api_name)))
            if self.space_id == "trellis-community/TRELLIS":
                if self.fail_primary and api_name == "/generate_and_extract_glb":
                    raise RuntimeError("ZeroGPU quota busy")
                if api_name == "/start_session":
                    return None
                if api_name == "/preprocess_image":
                    return {"path": str(seg_img)}
                if api_name == "/generate_and_extract_glb":
                    # Tuple includes .mp4 first; _extract_file_path must pick .glb
                    return (str(preview_mp4), str(instant_obj), str(trellis_glb))
            elif self.space_id == "TencentARC/InstantMesh":
                if api_name == "/preprocess":
                    return {"path": str(seg_img)}
                if api_name == "/generate_mvs":
                    return {"path": str(seg_img)}
                if api_name == "/make3d":
                    # Returns (obj, glb); must prefer .glb over .obj
                    return (str(instant_obj), str(instant_glb))
            raise AssertionError(f"Unexpected endpoint {self.space_id} {api_name}")

    # 1. Default primary trellis-community/TRELLIS extracts .glb over .mp4/.obj in tuple
    hf_ok = HuggingFaceZeroGPUBackend(client_factory=lambda sp: _SpaceClient(sp, fail_primary=False))
    router_ok = GenerationRouter(cfg, backends=[BlenderParametricBackend(), hf_ok])
    req = AssetRequest(category="ANIM", subtype="DOG", name="Husky", reference_images=[img])
    _, res1 = router_ok.generate(req, tmp_path / "s_ok")
    assert res1.backend_name == "hf_zerogpu"
    assert res1.ai_model_name == "trellis-community/TRELLIS"
    assert res1.input_model_path is not None and res1.input_model_path.read_bytes() == b"glTF-TRELLIS"
    assert ("trellis-community/TRELLIS", "/preprocess_image") in called_endpoints
    assert ("trellis-community/TRELLIS", "/generate_and_extract_glb") in called_endpoints

    # 2. When primary raises, falls back automatically to TencentARC/InstantMesh
    called_endpoints.clear()
    hf_fb = HuggingFaceZeroGPUBackend(client_factory=lambda sp: _SpaceClient(sp, fail_primary=True))
    router_fb = GenerationRouter(cfg, backends=[BlenderParametricBackend(), hf_fb])
    _, res2 = router_fb.generate(req, tmp_path / "s_fb")
    assert res2.backend_name == "hf_zerogpu"
    assert res2.ai_model_name == "TencentARC/InstantMesh"
    assert res2.input_model_path is not None and res2.input_model_path.read_bytes() == b"glTF-INSTANT"
    assert ("TencentARC/InstantMesh", "/make3d") in called_endpoints

    # 3. Total Space failure on Auto Select does not consume quota and records fallback_reason
    before_sec = hf_fb.get_remaining_quota_sec(cfg)

    class _DownClient:
        def predict(self, *args, api_name=None, **kwargs):
            raise RuntimeError("Space unavailable")

    hf_down = HuggingFaceZeroGPUBackend(client_factory=lambda _sp: _DownClient())
    router_down = GenerationRouter(cfg, backends=[BlenderParametricBackend(), hf_down])
    _, res3 = router_down.generate(req, tmp_path / "s_down")
    assert res3.backend_name == "blender_parametric"
    assert res3.fallback_reason is not None and "hf_zerogpu" in res3.fallback_reason
    assert hf_down.get_remaining_quota_sec(cfg) == before_sec

    # 4. Explicit preferred_backend='hf_zerogpu' never silently substitutes a blocky parametric template
    req_explicit = AssetRequest(
        category="ANIM",
        subtype="DOG",
        name="Husky Explicit",
        reference_images=[img],
        preferred_backend="hf_zerogpu",
    )
    with pytest.raises(JobExecutionError, match="hf_zerogpu"):
        router_down.generate(req_explicit, tmp_path / "s_exp")


def test_prepare_reference_image_autocrops_turnaround_grid(tmp_path: Path) -> None:
    # Build synthetic 2x2 uniform-backdrop turnaround sheet with dark bottom caption bars
    sheet = Image.new("RGB", (600, 400), color=(122, 120, 128))
    draw = ImageDraw.Draw(sheet)
    # 4 subjects in 2x2 quadrants
    draw.rectangle((45, 25, 225, 145), fill=(30, 30, 35))
    draw.rectangle((95, 160, 175, 178), fill=(40, 40, 45))  # detached label pill
    draw.rectangle((355, 25, 535, 145), fill=(210, 210, 210))
    draw.rectangle((45, 225, 225, 355), fill=(60, 60, 70))
    draw.rectangle((355, 225, 535, 355), fill=(190, 190, 200))

    sheet_path = tmp_path / "turnaround.png"
    sheet.save(sheet_path)

    prep = prepare_reference_image(sheet_path, tmp_path / "prep")
    assert prep.was_grid_cropped is True
    assert prep.grid_shape == (2, 2)
    assert prep.path.is_file() and prep.texproj_path is not None and prep.texproj_path.is_file()
    cropped = Image.open(prep.path)
    # Hero subject alone is <= ~230px wide instead of 600px full grid
    assert cropped.width < 300 and cropped.height < 200


def test_frogleo_tuple_prefers_existing_local_file_over_static_url(tmp_path: Path) -> None:
    cfg = load_config(
        overrides={
            "vault_root": str(tmp_path / "vault"),
            "log_dir": str(tmp_path / "logs"),
            "generation": {"prefer_offline_fallback": False, "hf_zerogpu_daily_limit_sec": 120},
        }
    )
    img = _make_png(tmp_path / "bike.png")
    local_obj = tmp_path / "white_mesh.obj"
    local_obj.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")

    class _FrogClient:
        def predict(self, *args, api_name=None, **kwargs):
            return (
                "<iframe src='/static/uuid/white_mesh.html'></iframe>",
                {"interactive": True, "value": str(local_obj)},
                "/static/uuid/white_mesh.glb",
                "/static/uuid/white_mesh.obj",
            )

    hf = HuggingFaceZeroGPUBackend(
        space_id="frogleo/Image-to-3D",
        client_factory=lambda _sp: _FrogClient(),
    )
    router = GenerationRouter(cfg, backends=[hf])
    req = AssetRequest(category="PROP", subtype="CHAIR", name="Test Mesh", reference_images=[img])
    _, res = router.generate(req, tmp_path / "s_frog")
    assert res.ai_model_name == "frogleo/Image-to-3D"
    assert res.input_model_path is not None and res.input_model_path.suffix == ".obj"


def test_real_world_compare_and_mcp_server_roundtrip(tmp_path: Path) -> None:
    cfg_path = tmp_path / "mcp_cfg.json"
    cfg_path.write_text(
        json.dumps({"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")}),
        encoding="utf-8",
    )
    cfg = load_config(cfg_path)

    # 1. MCP initialize & tool discovery
    init_resp = handle_mcp_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, cfg_path)
    assert init_resp is not None and init_resp["result"]["serverInfo"]["name"] == "studio3d-mcp"
    list_resp = handle_mcp_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, cfg_path)
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert {"studio3d_health", "studio3d_real_world_compare", "studio3d_produce_asset"}.issubset(tool_names)

    # 2. Produce asset via MCP tool (using fast offline classic cruiser flag check via search)
    health_resp = handle_mcp_request(
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "studio3d_health", "arguments": {}}},
        cfg_path,
    )
    assert "healthy" in health_resp["result"]["content"][0]["text"]

    # 3. Offline real-world comparison runs cleanly without network errors
    rw = compare_real_world_assets("Royal Enfield Bullet 350", category="VEH", config=cfg, allow_network=False)
    assert rw["query"] == "Royal Enfield Bullet 350"
    assert "bullet" in rw["tokens"]


def test_vault_hf_token_and_multiview_trellis_hunyuan_dispatch(tmp_path: Path) -> None:
    cfg = load_config(
        overrides={
            "vault_root": str(tmp_path / "vault"),
            "log_dir": str(tmp_path / "logs"),
            "generation": {"prefer_offline_fallback": False, "hf_zerogpu_daily_limit_sec": 300},
        }
    )
    assert resolve_hf_token(cfg) is None
    assert save_hf_token(cfg, "hf_demo_vault_token") is True
    assert resolve_hf_token(cfg) == "hf_demo_vault_token"
    save_hf_token(cfg, "")
    assert resolve_hf_token(cfg) is None

    imgs = [
        _make_png(tmp_path / "front.png"),
        _make_png(tmp_path / "side.png"),
        _make_png(tmp_path / "back.png"),
    ]
    out_glb = tmp_path / "mv_out.glb"
    out_glb.write_bytes(b"glTF-MV")
    seen_calls: list[tuple[str, str, dict]] = []

    class _MVClient:
        def __init__(self, space_id: str, fail_trellis: bool = False) -> None:
            self.space_id = space_id
            self.fail_trellis = fail_trellis

        def predict(self, *args, api_name=None, **kwargs):
            seen_calls.append((self.space_id, str(api_name), dict(kwargs)))
            if self.space_id == "trellis-community/TRELLIS":
                if api_name == "/start_session":
                    return None
                if api_name == "/preprocess_image":
                    return {"path": str(imgs[0])}
                if api_name == "/preprocess_images":
                    return [{"path": str(imgs[1])}, {"path": str(imgs[2])}]
                if api_name == "/generate_and_extract_glb":
                    if self.fail_trellis:
                        raise RuntimeError("TRELLIS busy")
                    assert len(kwargs.get("multiimages", [])) == 2
                    return (str(out_glb), str(out_glb), str(out_glb))
            elif self.space_id == "tencent/Hunyuan3D-2mv":
                if api_name == "/generation_all":
                    assert kwargs.get("mv_image_front") is not None
                    assert kwargs.get("mv_image_left") is not None
                    assert kwargs.get("mv_image_back") is not None
                    return (str(out_glb), str(out_glb), "<html></html>", {}, 1234)
            raise AssertionError(f"Unexpected {self.space_id} {api_name}")

    req = AssetRequest(
        category="ANIM",
        subtype="DOG",
        name="MultiView Dog",
        reference_images=imgs,
        view_angles=["front", "side", "back"],
    )
    hf1 = HuggingFaceZeroGPUBackend(client_factory=lambda sp: _MVClient(sp, fail_trellis=False))
    _, r1 = GenerationRouter(cfg, backends=[hf1]).generate(req, tmp_path / "mv1")
    assert r1.ai_model_name == "trellis-community/TRELLIS"
    assert any(ep == "/preprocess_images" for _, ep, _ in seen_calls)

    seen_calls.clear()
    hf2 = HuggingFaceZeroGPUBackend(client_factory=lambda sp: _MVClient(sp, fail_trellis=True))
    _, r2 = GenerationRouter(cfg, backends=[hf2]).generate(req, tmp_path / "mv2")
    assert r2.ai_model_name == "tencent/Hunyuan3D-2mv"


def test_hf_zerogpu_server_cooldown_24h_tracking(tmp_path: Path) -> None:
    cfg = load_config(overrides={"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")})
    img = tmp_path / "car.png"
    Image.new("RGB", (256, 256), color=(60, 140, 80)).save(img)

    class _QuotaHitClient:
        def predict(self, *args, api_name=None, **kwargs):
            raise RuntimeError("You have exceeded your ZeroGPU runs limit.")

    hf = HuggingFaceZeroGPUBackend(client_factory=lambda _sp: _QuotaHitClient())
    router = GenerationRouter(cfg, backends=[hf])
    req = AssetRequest(category="VEH", subtype="AUTO", name="Cooldown Auto", reference_images=[img])

    with pytest.raises(JobExecutionError):
        router.generate(req, tmp_path / "s_cd")

    cd = HuggingFaceZeroGPUBackend.get_server_cooldown_info(cfg)
    assert cd["in_cooldown"] is True and cd["remaining_sec"] > 0
    ok, reason = hf.is_available(cfg)
    assert ok is False and "24h ZeroGPU limit" in reason

    HuggingFaceZeroGPUBackend.reset_daily_quota(cfg)
    assert HuggingFaceZeroGPUBackend.get_server_cooldown_info(cfg)["in_cooldown"] is False
    assert hf.is_available(cfg)[0] is True
