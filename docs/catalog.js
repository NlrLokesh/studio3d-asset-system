let catalogData = { assets: [] };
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
    const THREE = await import("https://unpkg.com/three@0.170.0/build/three.module.js");
    const { OrbitControls } = await import("https://unpkg.com/three@0.170.0/examples/jsm/controls/OrbitControls.js");
    const { GLTFLoader } = await import("https://unpkg.com/three@0.170.0/examples/jsm/loaders/GLTFLoader.js");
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
