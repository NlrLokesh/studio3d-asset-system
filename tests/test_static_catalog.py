"""Tests for GitHub Pages static 3D catalog exporter and dashboard catalog endpoint."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from studio3d.core.config import load_config
from studio3d.core.pipeline import ProductionPipeline
from studio3d.generation.intake import AssetRequest
from studio3d.web.app import create_app
from studio3d.web.catalog_exporter import export_static_catalog


def test_export_static_catalog_sanitizes_paths_and_serves_website(tmp_path: Path) -> None:
    cfg = load_config(overrides={"vault_root": str(tmp_path / "vault"), "log_dir": str(tmp_path / "logs")})
    pipeline = ProductionPipeline(cfg)
    res = pipeline.produce_asset(
        AssetRequest(
            category="PROP",
            subtype="CHAIR",
            name="Studio Catalog Chair",
            description="Chair exported for GitHub Pages visual search",
            tags=["chair", "catalog"],
        ),
        bake_resolution=128,
        bake_samples=2,
        preview_size=128,
    )
    asset_id = res["asset_id"]

    docs_out = tmp_path / "docs"
    exported = export_static_catalog(pipeline.library, docs_out)
    assert exported["asset_count"] == 1
    assert (docs_out / "index.html").is_file()
    assert 'type="importmap"' in (docs_out / "index.html").read_text(encoding="utf-8")
    assert (docs_out / "styles.css").is_file()
    assert (docs_out / "catalog.js").is_file()
    assert (docs_out / ".nojekyll").is_file()

    catalog_text = (docs_out / "data" / "catalog.json").read_text(encoding="utf-8")
    assert str(tmp_path) not in catalog_text  # Never leaks local filesystem paths!
    catalog = json.loads(catalog_text)
    entry = catalog["assets"][0]
    assert entry["asset_id"] == asset_id
    assert (docs_out / entry["glb"]).is_file()
    assert len(entry["previews"]) == 4
    assert all((docs_out / p).is_file() for p in entry["previews"])

    # Also test dashboard endpoint
    app = create_app(config_override=cfg)
    client = TestClient(app)
    r = client.post("/api/catalog/export", params={"dest_dir": str(tmp_path / "docs2")})
    assert r.status_code == 200
    assert r.json()["asset_count"] == 1
