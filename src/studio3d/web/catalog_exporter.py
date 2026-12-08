"""Exports a self-contained static 3D Asset Showcase & Search website (GitHub Pages ready)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from studio3d.core.logging_setup import get_logger
from studio3d.core.models import LifecycleState, utc_now_iso
from studio3d.registry.asset_library import AssetLibrary
from studio3d.registry.storage import VaultStorage

logger = get_logger("web.catalog_exporter")

STATIC_CATALOG_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Studio3D — Visual 3D Asset Library</title>
  <link rel="stylesheet" href="./styles.css" />
</head>
<body>
  <header class="topbar">
    <div class="brand">
      <div class="badge-logo">3D</div>
      <div>
        <h1>Studio3D Asset Catalog</h1>
        <p>Permanent, Searchable, Game-Ready 3D Production Library</p>
      </div>
    </div>
    <div class="meta-pill" id="catalog-meta">Loading catalog...</div>
  </header>

  <section class="toolbar">
    <input id="q-search" type="search" placeholder="Search by ID (VEH-BIKE-000001), name, tags, project..." />
    <select id="q-cat">
      <option value="">All Categories</option>
    </select>
    <select id="q-proj">
      <option value="">All Projects</option>
    </select>
    <button id="q-reset" class="btn">Reset</button>
  </section>

  <main class="layout">
    <section class="cards-pane">
      <div class="pane-head">
        <h2>Assets (<span id="shown-count">0</span>)</h2>
      </div>
      <div id="asset-grid" class="asset-grid"></div>
    </section>

    <aside class="inspector-pane" id="inspector">
      <div class="empty-msg" id="inspector-empty">
        Select any 3D asset card to inspect its interactive 3D preview, turnaround renders, polycounts, dimensions, and version metadata.
      </div>
      <div id="inspector-body" style="display:none"></div>
    </aside>
  </main>

  <script type="importmap">
  {
    "imports": {
      "three": "https://unpkg.com/three@0.170.0/build/three.module.js",
      "three/addons/": "https://unpkg.com/three@0.170.0/examples/jsm/"
    }
  }
  </script>
  <script type="module" src="./catalog.js"></script>
</body>
</html>
"""

STATIC_CATALOG_CSS = r""":root {
  --bg: #0c1017;
  --surface: #151b26;
  --surface-2: #1b2332;
  --border: #273246;
  --text: #e8eef7;
  --muted: #8b98b0;
  --accent: #3b82f6;
  --green: #10b981;
}
* { box-sizing: border-box; }
body {
  margin: 0; font-family: "Segoe UI", system-ui, sans-serif;
  background: var(--bg); color: var(--text); font-size: 14px;
}
.topbar {
  display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px;
  padding: 16px 24px; background: #101520; border-bottom: 1px solid var(--border);
}
.brand { display: flex; align-items: center; gap: 12px; }
.badge-logo {
  width: 40px; height: 40px; border-radius: 10px;
  background: linear-gradient(135deg, var(--accent), var(--green));
  display: grid; place-items: center; font-weight: 800; color: #fff;
}
.brand h1 { margin: 0; font-size: 19px; }
.brand p { margin: 2px 0 0; font-size: 12px; color: var(--muted); }
.meta-pill {
  background: var(--surface); border: 1px solid var(--border); border-radius: 999px;
  padding: 6px 12px; font-size: 12px; color: var(--muted);
}
.toolbar {
  display: flex; gap: 10px; flex-wrap: wrap; padding: 14px 24px;
  background: #121824; border-bottom: 1px solid var(--border);
}
.toolbar input { flex: 2; min-width: 220px; }
.toolbar select { flex: 1; min-width: 150px; }
input, select {
  background: #0b0f16; color: var(--text); border: 1px solid var(--border);
  border-radius: 8px; padding: 9px 11px; font-size: 13px;
}
.btn {
  background: #232e42; color: var(--text); border: 1px solid var(--border);
  border-radius: 8px; padding: 9px 15px; cursor: pointer; font-weight: 600;
}
.layout {
  display: grid; grid-template-columns: 1fr 480px; gap: 18px; padding: 20px 24px;
  min-height: calc(100vh - 135px);
}
@media (max-width: 1020px) { .layout { grid-template-columns: 1fr; } }
.pane-head h2 { margin: 0 0 12px; font-size: 16px; color: #cbd5e1; }
.asset-grid {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 14px;
}
.card {
  background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
  overflow: hidden; cursor: pointer; transition: transform .12s, border-color .12s;
}
.card:hover, .card.active { border-color: var(--accent); transform: translateY(-2px); }
.card-thumb {
  width: 100%; height: 170px; object-fit: cover; background: #090d14; display: block;
}
.card-body { padding: 12px; }
.card-top { display: flex; justify-content: space-between; align-items: center; gap: 6px; }
.pill {
  display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600;
  background: #1f2b3d; color: #cbd5e1;
}
.pill.ok { background: #064e3b; color: #6ee7b7; }
.card-title { margin: 6px 0 4px; font-weight: 600; font-size: 14px; }
.card-sub { color: var(--muted); font-size: 12px; }
.inspector-pane {
  background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
  padding: 16px; height: fit-content; position: sticky; top: 16px;
}
.empty-msg { color: var(--muted); line-height: 1.5; }
.viewer-box {
  width: 100%; height: 270px; background: #0a0e16; border: 1px solid var(--border);
  border-radius: 8px; position: relative; overflow: hidden; margin: 10px 0;
}
.viewer-note {
  position: absolute; bottom: 8px; left: 8px; font-size: 11px; color: var(--muted);
  background: rgba(12,16,23,0.85); padding: 3px 7px; border-radius: 4px;
}
.thumbs-row { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-bottom: 12px; }
.thumbs-row img { width: 100%; border-radius: 6px; border: 1px solid var(--border); cursor: pointer; }
.kv { display: flex; justify-content: space-between; gap: 10px; padding: 5px 0; border-bottom: 1px solid #222c3e; font-size: 13px; }
.kv span:first-child { color: var(--muted); }
.tags { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }
"""

STATIC_CATALOG_JS = r"""let catalogData = { assets: [] };
let activeId = null;

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function init() {
  const res = await fetch("./data/catalog.json");
  catalogData = await res.json();
  document.getElementById("catalog-meta").textContent =
    `${catalogData.asset_count} Asset(s) • Updated ${new Date(catalogData.generated_at).toLocaleString()}`;

  const cats = [...new Set(catalogData.assets.map((a) => a.category))].sort();
  const catSel = document.getElementById("q-cat");
  cats.forEach((c) => {
    const o = document.createElement("option");
    o.value = c; o.textContent = c; catSel.appendChild(o);
  });

  const projs = [...new Set(catalogData.assets.flatMap((a) => a.projects || []))].sort();
  const projSel = document.getElementById("q-proj");
  projs.forEach((p) => {
    const o = document.createElement("option");
    o.value = p; o.textContent = p; projSel.appendChild(o);
  });

  document.getElementById("q-search").addEventListener("input", renderList);
  catSel.addEventListener("change", renderList);
  projSel.addEventListener("change", renderList);
  document.getElementById("q-reset").addEventListener("click", () => {
    document.getElementById("q-search").value = "";
    catSel.value = "";
    projSel.value = "";
    renderList();
  });

  renderList();
  if (catalogData.assets.length > 0) selectAsset(catalogData.assets[0].asset_id);
}

function filteredAssets() {
  const q = document.getElementById("q-search").value.trim().toLowerCase();
  const cat = document.getElementById("q-cat").value;
  const proj = document.getElementById("q-proj").value;
  return catalogData.assets.filter((a) => {
    if (cat && a.category !== cat) return false;
    if (proj && !(a.projects || []).includes(proj)) return false;
    if (!q) return true;
    const blob = [a.asset_id, a.name, a.category, a.subtype, a.description, ...(a.tags || []), ...(a.projects || [])].join(" ").toLowerCase();
    return blob.includes(q);
  });
}

function renderList() {
  const list = filteredAssets();
  document.getElementById("shown-count").textContent = list.length;
  const grid = document.getElementById("asset-grid");
  grid.innerHTML = list.map((a) => {
    const thumb = a.previews && a.previews[0] ? `./${esc(a.previews[0])}` : "";
    return `
      <article class="card ${activeId === a.asset_id ? "active" : ""}" data-id="${esc(a.asset_id)}">
        ${thumb ? `<img class="card-thumb" src="${thumb}" alt="${esc(a.name)}" loading="lazy" />` : `<div class="card-thumb"></div>`}
        <div class="card-body">
          <div class="card-top">
            <strong>${esc(a.asset_id)}</strong>
            <span class="pill ok">${esc(a.version_tag)}</span>
          </div>
          <div class="card-title">${esc(a.name)}</div>
          <div class="card-sub">${esc(a.category)} / ${esc(a.subtype)} • ${a.polycount_lod0 ?? "?"} tris</div>
        </div>
      </article>`;
  }).join("") || `<div class="empty-msg">No matching assets found.</div>`;

  grid.querySelectorAll(".card").forEach((el) => {
    el.addEventListener("click", () => selectAsset(el.dataset.id));
  });
}

async function mount3D(box, glbRel) {
  const note = box.querySelector(".viewer-note");
  if (!glbRel) { note.textContent = "No GLB exported for this asset."; return; }
  try {
    const THREE = await import("three");
    const { OrbitControls } = await import("three/addons/controls/OrbitControls.js");
    const { GLTFLoader } = await import("three/addons/loaders/GLTFLoader.js");
    const w = box.clientWidth || 440, h = box.clientHeight || 270;
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x0a0e16);
    const cam = new THREE.PerspectiveCamera(45, w / h, 0.05, 100);
    cam.position.set(2.3, 1.4, 2.3);
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setSize(w, h);
    box.insertBefore(renderer.domElement, note);
    const controls = new OrbitControls(cam, renderer.domElement);
    controls.enableDamping = true;
    scene.add(new THREE.HemisphereLight(0xffffff, 0x334155, 1.4));
    const sun = new THREE.DirectionalLight(0xffffff, 1.8);
    sun.position.set(4, 6, 4);
    scene.add(sun);
    new GLTFLoader().load(`./${glbRel}`, (gltf) => {
      const b = new THREE.Box3().setFromObject(gltf.scene);
      gltf.scene.position.sub(b.getCenter(new THREE.Vector3()));
      scene.add(gltf.scene);
      note.textContent = "Interactive 3D GLB Viewer (drag to orbit, scroll to zoom)";
    });
    (function loop() {
      if (!document.body.contains(renderer.domElement)) { renderer.dispose(); return; }
      requestAnimationFrame(loop);
      controls.update();
      renderer.render(scene, cam);
    })();
  } catch {
    note.textContent = "Turnaround PNG previews shown below (3D viewer requires WebGL/CDN).";
  }
}

function selectAsset(assetId) {
  activeId = assetId;
  renderList();
  const a = catalogData.assets.find((x) => x.asset_id === assetId);
  if (!a) return;
  document.getElementById("inspector-empty").style.display = "none";
  const body = document.getElementById("inspector-body");
  body.style.display = "block";
  body.innerHTML = `
    <div class="card-top">
      <h2 style="margin:0;font-size:17px">${esc(a.asset_id)} — ${esc(a.name)}</h2>
      <span class="pill ok">${esc(a.version_tag)} (${esc(a.lifecycle_state)})</span>
    </div>
    <p style="color:var(--muted);margin:6px 0 8px">${esc(a.description)}</p>
    <div class="viewer-box" id="cat-3d"><div class="viewer-note">Loading 3D GLB...</div></div>
    <div class="thumbs-row">
      ${(a.previews || []).map((p) => `<a href="./${esc(p)}" target="_blank"><img src="./${esc(p)}" alt="preview" /></a>`).join("")}
    </div>
    <div class="kv"><span>UUID</span><span>${esc(a.asset_uuid)}</span></div>
    <div class="kv"><span>Category / Subtype</span><span>${esc(a.category)} / ${esc(a.subtype)}</span></div>
    <div class="kv"><span>Method / License</span><span>${esc(a.generation_method)} / ${esc(a.source_license)}</span></div>
    <div class="kv"><span>Dimensions (m)</span><span>${esc(JSON.stringify(a.dimensions_m))}</span></div>
    <div class="kv"><span>LOD0 / LOD1 / LOD2</span><span>${a.polycount_lod0 ?? "?"} / ${a.polycount_lod1 ?? "?"} / ${a.polycount_lod2 ?? "?"} tris</span></div>
    <div class="kv"><span>Target Platform</span><span>${esc(a.target_platform)}</span></div>
    <div class="kv"><span>Projects</span><span>${esc((a.projects || []).join(", ") || "Reusable Master")}</span></div>
    <div class="tags">${(a.tags || []).map((t) => `<span class="pill">#${esc(t)}</span>`).join("")}</div>
    ${a.glb ? `<div style="margin-top:12px"><a class="btn" style="display:inline-block;text-decoration:none" href="./${esc(a.glb)}" download>Download Preview GLB</a></div>` : ""}
  `;
  mount3D(document.getElementById("cat-3d"), a.glb);
}

init();
"""


def export_static_catalog(library: AssetLibrary, docs_dir: Path, include_unapproved: bool = False) -> dict[str, Any]:
    """Export a sanitized, self-contained static website + GLB + PNG previews into docs_dir."""
    out_dir = Path(docs_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")
    (out_dir / "index.html").write_text(STATIC_CATALOG_HTML, encoding="utf-8")
    (out_dir / "styles.css").write_text(STATIC_CATALOG_CSS, encoding="utf-8")
    (out_dir / "catalog.js").write_text(STATIC_CATALOG_JS, encoding="utf-8")

    assets_web_root = out_dir / "assets"
    if assets_web_root.exists():
        shutil.rmtree(assets_web_root, ignore_errors=True)
    assets_web_root.mkdir(parents=True, exist_ok=True)

    records = library.search_assets(status="ACTIVE", limit=1000)
    catalog_entries: list[dict[str, Any]] = []

    for rec in records:
        ver_to_use = rec.approved_version or (rec.current_version if include_unapproved else None)
        if not ver_to_use:
            continue

        bundle = library.retrieve_asset(rec.asset_id, version_tag=ver_to_use, verify_checksums=True)
        ver = bundle["version"]
        if not include_unapproved and ver["lifecycle_state"] != LifecycleState.APPROVED.value:
            continue

        dest_asset_dir = assets_web_root / rec.asset_id / ver_to_use
        dest_asset_dir.mkdir(parents=True, exist_ok=True)

        glb_rel: str | None = None
        previews_rel: list[str] = []

        for f in bundle["files"]:
            role = f["role"]
            src = Path(f["abs_path"])
            if role == "glb" and src.is_file():
                dst = dest_asset_dir / src.name
                shutil.copy2(src, dst)
                glb_rel = dst.relative_to(out_dir).as_posix()
            elif role == "preview" and src.is_file():
                dst = dest_asset_dir / src.name
                shutil.copy2(src, dst)
                previews_rel.append(dst.relative_to(out_dir).as_posix())

        catalog_entries.append(
            {
                "asset_id": rec.asset_id,
                "asset_uuid": rec.asset_uuid,
                "name": rec.name,
                "description": rec.description,
                "category": rec.category,
                "subtype": rec.subtype,
                "version_tag": ver_to_use,
                "lifecycle_state": ver["lifecycle_state"],
                "generation_method": ver["generation_method"],
                "source_license": ver["source_license"],
                "target_platform": ver["target_platform"],
                "dimensions_m": ver.get("dimensions_json"),
                "polycount_lod0": ver.get("polycount_lod0"),
                "polycount_lod1": ver.get("polycount_lod1"),
                "polycount_lod2": ver.get("polycount_lod2"),
                "tags": bundle["tags"],
                "projects": sorted({p["project_name"] for p in bundle["projects"]}),
                "glb": glb_rel,
                "previews": sorted(previews_rel),
                "updated_at": rec.updated_at,
            }
        )

    catalog_payload = {
        "generated_at": utc_now_iso(),
        "asset_count": len(catalog_entries),
        "assets": catalog_entries,
    }
    catalog_json_path = out_dir / "data" / "catalog.json"
    VaultStorage.write_json_atomic(catalog_json_path, catalog_payload)
    logger.info("Exported static GitHub Pages catalog to %s (%d assets)", out_dir, len(catalog_entries))
    return {
        "docs_dir": str(out_dir),
        "catalog_json": str(catalog_json_path),
        "asset_count": len(catalog_entries),
    }
