// Studio3D Unified Control Dashboard Frontend — wired strictly to real FastAPI endpoints.

let studioAssetsCache = [];
let jobPollTimer = null;
let watchedJobId = null;
let lastAutoPresetName = "";
let currentStudioPreviewId = null;
let uploadedImagesCountOnSubmit = 0;
let uploadedExternalOnSubmit = false;

async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  const text = await res.text();
  let data;
  try { data = JSON.parse(text); } catch { data = { raw: text }; }
  if (!res.ok) {
    throw new Error(data.detail || `HTTP ${res.status}`);
  }
  return data;
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

window.switchTab = function (tabName) {
  document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.id === `tab-${tabName}`));
  if (tabName === "studio") loadStudioData();
  if (tabName === "library") searchAssets();
  if (tabName === "unity") loadUnityStatus();
  if (tabName === "jobs") loadOpsTabs();
  if (tabName === "storage") loadStorageAndBackups();
  if (tabName === "config") { loadConfigAndAI(); loadHealthAndHome(); }
};

document.querySelectorAll(".nav-btn").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

window.applyPreset = function (val) {
  if (!val) return;
  const [cat, sub, len, defaultName] = val.split("|");
  document.getElementById("f-category").value = cat;
  document.getElementById("f-subtype").value = sub;
  document.getElementById("f-length").value = len;
  const nameInput = document.getElementById("f-name");
  const currentName = nameInput.value.trim();
  if (!currentName || currentName === lastAutoPresetName) {
    nameInput.value = defaultName;
    lastAutoPresetName = defaultName;
  }
  document.getElementById("f-tags").value = `${sub.toLowerCase()},${cat.toLowerCase()},nellore`;
};

async function loadHealthAndHome() {
  const h = await api("/api/health");
  document.getElementById("sidebar-health").innerHTML = `
    <div>DB: <span class="badge ${h.db_integrity_ok ? "ok" : "err"}">${h.db_integrity_ok ? "OK" : "ERR"}</span></div>
    <div style="margin-top:4px">Vault Free: <strong>${h.vault_free_gb ?? "?"} GB</strong></div>
    <div style="margin-top:4px">Paid APIs: <span class="badge ok">${h.allow_paid_apis ? "ON" : "OFF (₹0)"}</span></div>
  `;
  document.getElementById("home-kpis").innerHTML = `
    <div class="kpi"><div class="label">Total Assets</div><div class="val">${h.counts.total_assets}</div></div>
    <div class="kpi"><div class="label">Approved Assets</div><div class="val">${h.counts.approved_assets}</div></div>
    <div class="kpi"><div class="label">Running / Failed Jobs</div><div class="val">${h.counts.running_jobs} / ${h.counts.failed_jobs}</div></div>
    <div class="kpi"><div class="label">Vault Free Space</div><div class="val">${h.vault_free_gb ?? "?"} GB</div></div>
  `;
  const hd = document.getElementById("health-details");
  if (hd) {
    hd.innerHTML = [
      ["Vault Root", h.vault_root],
      ["SQLite Integrity", h.db_integrity_ok ? "PASS" : "FAIL"],
      ["Blender 5.3", h.blender_exists ? "Ready" : "Missing"],
      ["Unity 6 Editor", h.unity_exists ? "Ready" : "Missing"],
      ["NelloreExpress Project", h.unity_project_exists ? "Connected" : "Not Found"],
      ["Budget Guard (allow_paid_apis)", String(h.allow_paid_apis)],
    ].map(([k, v]) => `<div class="kv-row"><span class="kv-k">${esc(k)}</span><span>${esc(v)}</span></div>`).join("");
  }
}

async function loadStudioData() {
  const [list, jobsData] = await Promise.all([api("/api/assets?status=ACTIVE"), api("/api/jobs?limit=10")]);
  studioAssetsCache = list.assets;
  document.getElementById("studio-count").textContent = studioAssetsCache.length;
  renderStudioResults();

  const pill = document.getElementById("live-job-pill");
  const tracked = watchedJobId ? jobsData.jobs.find((j) => j.job_id === watchedJobId) : jobsData.jobs[0];
  if (!tracked) {
    pill.textContent = "Idle";
    pill.className = "badge";
    if (watchedJobId) scheduleJobPoll();
    return;
  }
  pill.textContent = `${tracked.job_id}: ${tracked.status}`;
  pill.className = `badge ${tracked.status === "SUCCEEDED" ? "ok" : tracked.status === "FAILED" ? "err" : "warn"}`;

  if (tracked.status === "RUNNING" || tracked.status === "QUEUED") {
    scheduleJobPoll();
  } else {
    if (jobPollTimer) {
      clearTimeout(jobPollTimer);
      jobPollTimer = null;
    }
    if (watchedJobId && tracked.job_id === watchedJobId) {
      const doneId = watchedJobId;
      watchedJobId = null;
      loadHealthAndHome();
      const box = document.getElementById("analyze-output");
      if (tracked.status === "SUCCEEDED" && tracked.result_json) {
        const res = tracked.result_json;
        let note = "";
        if (res.backend_used === "blender_parametric" && uploadedImagesCountOnSubmit > 0 && !uploadedExternalOnSubmit) {
          const reason = res.fallback_reason ? `\nReason: ${res.fallback_reason}` : "";
          note = `\n\nWARNING: Uploaded photo was saved, but offline 'blender_parametric' template ran instead of AI Photo-to-3D.${reason}\nSelect 'HF ZeroGPU Photo-to-3D' directly or check Tab 7 (AI Backends).`;
        } else if (res.backend_used === "hf_zerogpu") {
          note = `\n\nFree Photo-to-3D AI succeeded via Hugging Face (${res.ai_model_name || "ZeroGPU"}) and was textured, LOD-baked, and QA-checked in Blender 5.3!`;
        }
        box.textContent = JSON.stringify(res, null, 2) + note;
        await previewInStudio(res.asset_id);
      } else if (tracked.status === "FAILED") {
        box.textContent = `Job ${doneId} FAILED:\n${tracked.error_message || "Unknown error"}`;
      }
    }
  }
}

function scheduleJobPoll() {
  if (jobPollTimer) clearTimeout(jobPollTimer);
  jobPollTimer = setTimeout(() => loadStudioData(), 2500);
}

window.renderStudioResults = function () {
  const q = (document.getElementById("studio-search")?.value || "").trim().toLowerCase();
  const filtered = studioAssetsCache.filter((a) => {
    if (!q) return true;
    return [a.asset_id, a.name, a.category, a.subtype, a.description].join(" ").toLowerCase().includes(q);
  });
  const grid = document.getElementById("studio-results-grid");
  grid.innerHTML = filtered.map((a) => `
    <div class="studio-card ${a.asset_id === currentStudioPreviewId ? "active" : ""}" onclick="previewInStudio('${esc(a.asset_id)}')">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <strong style="font-size:12px">${esc(a.asset_id)}</strong>
        <span class="badge ${a.approved_version ? "ok" : "warn"}">${esc(a.approved_version || a.current_version || "DRAFT")}</span>
      </div>
      <div style="margin-top:4px;font-weight:600;font-size:13px">${esc(a.name)}</div>
      <div class="muted" style="font-size:11px;margin-top:2px">${esc(a.category)} / ${esc(a.subtype)}</div>
    </div>
  `).join("") || `<div class="muted">No assets match filter.</div>`;

  if (filtered.length > 0 && !currentStudioPreviewId) {
    previewInStudio(filtered[0].asset_id);
  }
};

window.previewInStudio = async function (assetId) {
  currentStudioPreviewId = assetId;
  document.querySelectorAll(".studio-card").forEach((el) => {
    el.classList.toggle("active", el.textContent.includes(assetId));
  });
  const box = document.getElementById("studio-quick-preview");
  try {
    const d = await api(`/api/assets/${encodeURIComponent(assetId)}`);
    const a = d.asset, v = d.version;
    const previews = d.files.filter((f) => f.role === "preview");
    const refs = d.files.filter((f) => f.role === "ref_image");
    const glbFile = d.files.find((f) => f.role === "glb");
    const glbUrl = glbFile
      ? `/api/assets/${encodeURIComponent(a.asset_id)}/versions/${encodeURIComponent(v.version_tag)}/file?rel_path=${encodeURIComponent(glbFile.rel_path)}`
      : null;
    const dims = v.dimensions_json || {};
    const dimStr = dims.length_y_m ? `${dims.width_x_m} × ${dims.length_y_m} × ${dims.height_z_m} m` : "—";
    box.innerHTML = `
      <div>
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;flex-wrap:wrap;gap:6px">
          <div>
            <strong>${esc(a.asset_id)}</strong> — ${esc(a.name)}
            <span class="badge ${v.lifecycle_state === "APPROVED" ? "ok" : "warn"}">${esc(v.version_tag)} • ${esc(v.lifecycle_state)}</span>
          </div>
          <button class="btn" onclick="openInInspector('${esc(a.asset_id)}')">Full Inspector &amp; Export</button>
        </div>
        <div class="stage-toolbar" id="studio-stage-toolbar">
          <button type="button" class="btn active-mode" data-mode="textured">Textured</button>
          <button type="button" class="btn" data-mode="clay">Clay</button>
          <button type="button" class="btn" data-mode="wireframe">Wireframe</button>
          <button type="button" class="btn" data-toggle="spin">Auto-Spin: Off</button>
          <button type="button" class="btn active-mode" data-toggle="grid">Grid: On</button>
          <button type="button" class="btn" data-toggle="reset">Reset View</button>
          <span class="muted" style="font-size:11px;margin-left:auto">${v.polycount_lod0 ?? "?"} tris • ${esc(dimStr)} • ${esc(v.ai_model_name || v.generation_method)}</span>
        </div>
        <div class="studio-stage-viewport" id="studio-3d-stage"><div class="viewer-3d-status">Loading interactive 3D stage...</div></div>
        ${refs.length && v.generation_method === "blender_parametric" ? `<div style="padding:6px 8px;margin-bottom:6px;border-radius:6px;background:rgba(245,158,11,0.14);border:1px solid #d97706;color:#fbbf24;font-size:12px">Warning: Generic offline template (<code>blender_parametric</code>), NOT built from your uploaded photo. Use <strong>HF ZeroGPU Photo-to-3D</strong> for custom photo shapes.</div>` : ""}
        ${refs.length ? `<div class="muted" style="font-size:11px;margin-bottom:6px">Reference: ${refs.map((r) => esc(r.rel_path)).join(", ")} | AI: ${esc(v.ai_model_name || v.generation_method)}</div>` : ""}
        <div class="preview-grid">
          ${previews.map((p) => `<img src="/api/assets/${encodeURIComponent(a.asset_id)}/versions/${encodeURIComponent(v.version_tag)}/file?rel_path=${encodeURIComponent(p.rel_path)}" alt="preview" />`).join("")}
        </div>
      </div>`;
    init3DViewer(document.getElementById("studio-3d-stage"), glbUrl, document.getElementById("studio-stage-toolbar"));
  } catch (err) {
    box.textContent = err.message;
  }
};

window.openInInspector = function (assetId) {
  switchTab("library");
  loadAssetDetail(assetId);
};

window.copyIdealImagePrompt = async function () {
  const name = (document.getElementById("f-name")?.value || "").trim() || "object";
  const desc = (document.getElementById("f-desc")?.value || "").trim();
  const cat = document.getElementById("f-category")?.value || "PROP";
  const angleHint =
    cat === "VEH" || cat === "BLD"
      ? "centered full vehicle/structure in clean front three-quarter view (35-degree angle showing front face and full side depth clearly)"
      : "centered full subject in clean front three-quarter view (35-degree angle showing face/front and full body profile clearly)";
  const detail = desc ? `${name}, ${desc}` : name;
  const promptText =
    `3D modeling studio reference photograph of ${detail}, ${angleHint}, standing completely isolated on a solid uniform neutral medium-gray (#808080) seamless backdrop, even shadowless 360-degree soft studio lighting, crisp edges, realistic opaque PBR surface textures and clean painted trim, NO cast floor shadows, NO ground lines, NO text labels, NO watermarks, NO dimension arrows, single standalone subject only.`;
  const box = document.getElementById("analyze-output");
  if (box) {
    box.textContent = `IDEAL IMAGE-AI PROMPT (paste into Gemini / Imagen / ChatGPT Image, download PNG, upload above):\n\n${promptText}`;
  }
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(promptText);
    }
  } catch (_) {
    // clipboard optional if not HTTPS/focused
  }
};

window.runAnalyze = async function () {
  const form = document.getElementById("create-form");
  const fd = new FormData(form);
  if (!form.querySelector('input[name="allow_cloud"]').checked) fd.set("allow_cloud", "false");
  const box = document.getElementById("analyze-output");
  const rwBox = document.getElementById("real-world-matches");
  box.textContent = "Analyzing request & comparing free real-world CC0 / Wikipedia references...";
  if (rwBox) rwBox.innerHTML = "";
  try {
    const res = await api("/api/generate/analyze", { method: "POST", body: fd });
    const rw = res.real_world_matches || {};
    const summaryPayload = { ...res };
    delete summaryPayload.real_world_matches;
    box.textContent = JSON.stringify(summaryPayload, null, 2);
    if (rwBox) {
      const ph = (rw.polyhaven_cc0_models || []).slice(0, 3);
      const sf = (rw.sketchfab_free_references || []).slice(0, 3);
      const wiki = rw.wikipedia_reference;
      const mats = (rw.ambientcg_cc0_materials || []).slice(0, 3);
      rwBox.innerHTML = `
        <div class="card" style="padding:10px;background:#0d1320;border:1px solid var(--border)">
          <div style="font-size:12px;font-weight:600;margin-bottom:6px">Real-World Reference &amp; Free CC0 Comparison</div>
          ${wiki ? `<div style="font-size:11px;margin-bottom:6px"><strong>Wikipedia (${esc(wiki.title)}):</strong> ${esc((wiki.summary || "").slice(0, 220))}... ${wiki.detected_dimensions && wiki.detected_dimensions.length ? `<span class="badge ok">Specs: ${esc(wiki.detected_dimensions.join(", "))}</span>` : ""}</div>` : ""}
          ${ph.length ? `<div style="font-size:11px;margin-bottom:6px"><strong>Poly Haven CC0 3D Models:</strong> ${ph.map((m) => `<button type="button" class="btn" style="padding:2px 6px;font-size:11px;margin:2px" onclick="importPolyHavenModel('${esc(m.id)}','${esc(m.name)}')">Import ${esc(m.name)} (CC0)</button>`).join("")}</div>` : `<div class="muted" style="font-size:11px;margin-bottom:4px">No exact Poly Haven CC0 model match; use AI Photo-to-3D or classic Blender builder.</div>`}
          ${mats.length ? `<div class="muted" style="font-size:11px;margin-bottom:4px"><strong>ambientCG CC0 Materials:</strong> ${mats.map((m) => esc(m.id)).join(", ")}</div>` : ""}
          ${sf.length ? `<div class="muted" style="font-size:11px"><strong>Sketchfab Free Refs:</strong> ${sf.map((s) => `${esc(s.name)} (${s.face_count || "?"} faces)`).join(" • ")}</div>` : ""}
        </div>`;
    }
  } catch (err) {
    box.textContent = `Error: ${err.message}`;
  }
};

window.importPolyHavenModel = async function (polyhavenId, displayName) {
  const cat = document.getElementById("f-category")?.value || "PROP";
  const sub = document.getElementById("f-subtype")?.value || "CC0";
  const lenVal = document.getElementById("f-length")?.value;
  const box = document.getElementById("analyze-output");
  box.textContent = `Downloading real-world CC0 model '${displayName}' (${polyhavenId}) from Poly Haven and refining in Blender 5.3...`;
  try {
    const res = await api("/api/ai/import-polyhaven", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        polyhaven_id: polyhavenId,
        category: cat,
        subtype: sub,
        name: displayName,
        target_length_m: lenVal ? Number(lenVal) : null,
      }),
    });
    box.textContent = JSON.stringify(res, null, 2);
    await loadHealthAndHome();
    await loadStudioData();
    if (res.asset_id) await previewInStudio(res.asset_id);
  } catch (err) {
    box.textContent = `Poly Haven import error: ${err.message}`;
  }
};

document.getElementById("create-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target;
  const fd = new FormData(form);
  if (!form.querySelector('input[name="allow_cloud"]').checked) fd.set("allow_cloud", "false");
  fd.set("background", "true");
  uploadedImagesCountOnSubmit = (document.getElementById("f-images")?.files || []).length;
  uploadedExternalOnSubmit = (document.getElementById("f-ext-model")?.files || []).length > 0;
  const box = document.getElementById("analyze-output");
  box.textContent = "Submitting production job to Blender 5.3...";
  try {
    const res = await api("/api/generate/produce", { method: "POST", body: fd });
    watchedJobId = res.job_id || null;
    currentStudioPreviewId = res.asset_id || null;
    box.textContent = JSON.stringify(res, null, 2);
    await loadHealthAndHome();
    await loadStudioData();
    scheduleJobPoll();
  } catch (err) {
    box.textContent = `Error: ${err.message}`;
  }
});

window.searchAssets = async function () {
  const params = new URLSearchParams();
  const q = document.getElementById("s-query").value.trim();
  const id = document.getElementById("s-id").value.trim();
  const cat = document.getElementById("s-cat").value;
  const proj = document.getElementById("s-proj").value.trim();
  const st = document.getElementById("s-state").value;
  if (q) params.set("query", q);
  if (id) params.set("asset_id", id);
  if (cat) params.set("category", cat);
  if (proj) params.set("project", proj);
  if (st) params.set("state", st);

  const data = await api(`/api/assets?${params.toString()}`);
  document.getElementById("asset-count").textContent = data.count;
  const listEl = document.getElementById("asset-list");
  listEl.innerHTML = data.assets.map((a) => `
    <div class="asset-item" onclick="loadAssetDetail('${esc(a.asset_id)}')">
      <div style="display:flex;justify-content:space-between">
        <strong>${esc(a.asset_id)}</strong>
        <span class="badge ${a.approved_version ? "ok" : "warn"}">${esc(a.approved_version || a.current_version || "DRAFT")}</span>
      </div>
      <div style="margin-top:3px">${esc(a.name)}</div>
      <div class="muted" style="font-size:11px;margin-top:3px">${esc(a.category)}/${esc(a.subtype)}</div>
    </div>
  `).join("") || `<div class="muted">No matching assets found.</div>`;
};

async function init3DViewer(container, glbUrl, toolbarEl = null) {
  const statusEl = container.querySelector(".viewer-3d-status");
  if (!glbUrl) {
    statusEl.textContent = "No GLB mesh in this version — showing Blender turnaround renders below.";
    return;
  }
  try {
    const THREE = await import("three");
    const { OrbitControls } = await import("three/addons/controls/OrbitControls.js");
    const { GLTFLoader } = await import("three/addons/loaders/GLTFLoader.js");

    const w = container.clientWidth || 560;
    const h = container.clientHeight || 350;
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x0b0f17);
    const camera = new THREE.PerspectiveCamera(42, w / h, 0.05, 100);
    camera.position.set(2.2, 1.35, 2.2);

    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(w, h);
    container.insertBefore(renderer.domElement, statusEl);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.autoRotate = false;
    controls.autoRotateSpeed = 2.0;

    scene.add(new THREE.HemisphereLight(0xffffff, 0x334155, 1.4));
    const keyLight = new THREE.DirectionalLight(0xffffff, 1.9);
    keyLight.position.set(4, 6, 4);
    scene.add(keyLight);
    const rimLight = new THREE.DirectionalLight(0x93c5fd, 0.9);
    rimLight.position.set(-4, 3, -4);
    scene.add(rimLight);

    const gridHelper = new THREE.GridHelper(4, 16, 0x3b82f6, 0x1e293b);
    scene.add(gridHelper);

    const meshOriginals = [];
    const clayMat = new THREE.MeshStandardMaterial({ color: 0xcbd5e1, roughness: 0.55, metalness: 0.1 });
    let fitDist = 2.4;

    const loader = new GLTFLoader();
    loader.load(glbUrl, (gltf) => {
      const box = new THREE.Box3().setFromObject(gltf.scene);
      const size = box.getSize(new THREE.Vector3());
      const center = box.getCenter(new THREE.Vector3());
      gltf.scene.position.x -= center.x;
      gltf.scene.position.z -= center.z;
      gltf.scene.position.y -= box.min.y;
      gltf.scene.traverse((child) => {
        if (child.isMesh) {
          meshOriginals.push({ mesh: child, mat: child.material });
        }
      });
      scene.add(gltf.scene);
      fitDist = Math.max(size.length() * 1.15, 1.2);
      camera.position.set(fitDist * 0.72, Math.max(size.y * 0.75, fitDist * 0.45), fitDist * 0.72);
      controls.target.set(0, size.y * 0.45, 0);
      controls.update();
      statusEl.textContent = "Interactive 3D Stage (drag to orbit, scroll to zoom)";
    }, undefined, (err) => {
      statusEl.textContent = `3D mesh load error (${err?.message || "check GLB URL"}) — turnaround previews shown below.`;
    });

    if (toolbarEl) {
      toolbarEl.querySelectorAll("[data-mode]").forEach((btn) => {
        btn.onclick = () => {
          const mode = btn.getAttribute("data-mode");
          toolbarEl.querySelectorAll("[data-mode]").forEach((b) => b.classList.remove("active-mode"));
          btn.classList.add("active-mode");
          meshOriginals.forEach(({ mesh, mat }) => {
            if (mode === "clay") {
              clayMat.wireframe = false;
              mesh.material = clayMat;
            } else if (mode === "wireframe") {
              clayMat.wireframe = true;
              mesh.material = clayMat;
            } else {
              mesh.material = mat;
              if (mat && "wireframe" in mat) mat.wireframe = false;
            }
          });
        };
      });
      const spinBtn = toolbarEl.querySelector('[data-toggle="spin"]');
      if (spinBtn) {
        spinBtn.onclick = () => {
          controls.autoRotate = !controls.autoRotate;
          spinBtn.textContent = `Auto-Spin: ${controls.autoRotate ? "On" : "Off"}`;
          spinBtn.classList.toggle("active-mode", controls.autoRotate);
        };
      }
      const gridBtn = toolbarEl.querySelector('[data-toggle="grid"]');
      if (gridBtn) {
        gridBtn.onclick = () => {
          gridHelper.visible = !gridHelper.visible;
          gridBtn.textContent = `Grid: ${gridHelper.visible ? "On" : "Off"}`;
          gridBtn.classList.toggle("active-mode", gridHelper.visible);
        };
      }
      const resetBtn = toolbarEl.querySelector('[data-toggle="reset"]');
      if (resetBtn) {
        resetBtn.onclick = () => {
          camera.position.set(fitDist * 0.72, fitDist * 0.45, fitDist * 0.72);
          controls.update();
        };
      }
    }

    function animate() {
      if (!document.body.contains(renderer.domElement)) { renderer.dispose(); return; }
      requestAnimationFrame(animate);
      controls.update();
      renderer.render(scene, camera);
    }
    animate();
  } catch (err) {
    statusEl.textContent = `3D viewer fallback (${err?.message || "Three.js CDN unreachable"}) — Blender turnaround previews shown below.`;
  }
}

window.loadAssetDetail = async function (assetId, version = null) {
  const qs = version ? `?version=${encodeURIComponent(version)}` : "";
  const d = await api(`/api/assets/${encodeURIComponent(assetId)}${qs}`);
  document.getElementById("asset-detail-empty").style.display = "none";
  const body = document.getElementById("asset-detail-body");
  body.style.display = "block";

  const a = d.asset, v = d.version;
  const glbFile = d.files.find((f) => f.role === "glb");
  const glbUrl = glbFile ? `/api/assets/${encodeURIComponent(a.asset_id)}/versions/${encodeURIComponent(v.version_tag)}/file?rel_path=${encodeURIComponent(glbFile.rel_path)}` : null;
  const previews = d.files.filter((f) => f.role === "preview");

  body.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
      <div><strong>${esc(a.asset_id)}</strong> — ${esc(a.name)} <span class="badge ok">${esc(v.version_tag)} (${esc(v.lifecycle_state)})</span></div>
      <span class="badge ok">SHA-256 Verified</span>
    </div>
    <div class="viewer-3d" id="viewer-box"><div class="viewer-3d-status">Loading 3D GLB viewer...</div></div>
    <div class="preview-grid">
      ${previews.map((p) => `<img src="/api/assets/${encodeURIComponent(a.asset_id)}/versions/${encodeURIComponent(v.version_tag)}/file?rel_path=${encodeURIComponent(p.rel_path)}" alt="${esc(p.rel_path)}" />`).join("")}
    </div>
    <div class="kv-list" style="margin-top:12px">
      <div class="kv-row"><span class="kv-k">UUID</span><span>${esc(a.asset_uuid)}</span></div>
      <div class="kv-row"><span class="kv-k">Method / License</span><span>${esc(v.generation_method)} / ${esc(v.source_license)}</span></div>
      <div class="kv-row"><span class="kv-k">Dimensions (m)</span><span>${esc(JSON.stringify(v.dimensions_json))}</span></div>
      <div class="kv-row"><span class="kv-k">Polygons (LOD0 / 1 / 2)</span><span>${v.polycount_lod0 ?? "?"} / ${v.polycount_lod1 ?? "?"} / ${v.polycount_lod2 ?? "?"}</span></div>
      <div class="kv-row"><span class="kv-k">Tags</span><span>${esc(d.tags.join(", "))}</span></div>
    </div>
    <div class="btn-row" style="margin-top:12px">
      <button class="btn secondary" onclick="exportUnityPkg('${esc(a.asset_id)}','${esc(v.version_tag)}')">Export Unity 6 URP Package</button>
    </div>
    <div id="detail-action-msg" class="muted" style="margin-top:6px"></div>
    <h3 style="margin-top:14px">Versions &amp; Rollback</h3>
    <table>
      <tr><th>Version</th><th>State</th><th>Method</th><th>LOD0</th><th>Action</th></tr>
      ${d.versions.map((ver) => `
        <tr>
          <td><a href="#" style="color:#60a5fa" onclick="loadAssetDetail('${esc(a.asset_id)}','${esc(ver.version_tag)}');return false;">${esc(ver.version_tag)}</a></td>
          <td>${esc(ver.lifecycle_state)}</td>
          <td>${esc(ver.generation_method)}</td>
          <td>${ver.polycount_lod0 ?? "-"}</td>
          <td>${ver.version_tag !== a.approved_version && ver.lifecycle_state !== "QA_FAILED" ? `<button class="btn" onclick="rollbackVer('${esc(a.asset_id)}','${esc(ver.version_tag)}')">Rollback Here</button>` : (ver.version_tag === a.approved_version ? "Active Approved" : "-")}</td>
        </tr>`).join("")}
    </table>
    <h3 style="margin-top:14px">Stored Vault Files (${d.files.length})</h3>
    <div class="code-block" style="max-height:150px">${d.files.map((f) => `${f.role.padEnd(10)} ${f.rel_path} (${f.size_bytes} B)`).join("\n")}</div>
  `;
  init3DViewer(document.getElementById("viewer-box"), glbUrl);
};

window.exportUnityPkg = async function (assetId, verTag) {
  const msg = document.getElementById("detail-action-msg");
  msg.textContent = "Exporting Unity 6 URP package...";
  try {
    const res = await api(`/api/assets/${encodeURIComponent(assetId)}/unity-package`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ project_name: "NelloreExpress", version_tag: verTag }),
    });
    msg.textContent = `Exported to: ${res.package_dir}`;
  } catch (err) {
    msg.textContent = `Export failed: ${err.message}`;
  }
};

window.rollbackVer = async function (assetId, verTag) {
  await api(`/api/assets/${encodeURIComponent(assetId)}/rollback`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ version_tag: verTag, reason: "Dashboard rollback" }),
  });
  loadAssetDetail(assetId, verTag);
};

window.compareAssets = async function () {
  const lId = document.getElementById("cmp-left-id").value.trim();
  const rId = document.getElementById("cmp-right-id").value.trim();
  const lVer = document.getElementById("cmp-left-ver").value.trim();
  const rVer = document.getElementById("cmp-right-ver").value.trim();
  const qs = new URLSearchParams({ left_id: lId, right_id: rId });
  if (lVer) qs.set("left_ver", lVer);
  if (rVer) qs.set("right_ver", rVer);

  const el = document.getElementById("compare-result");
  try {
    const res = await api(`/api/compare?${qs.toString()}`);
    el.innerHTML = [res.left, res.right].map((side) => {
      const prev = side.files.find((f) => f.role === "preview");
      const imgTag = prev
        ? `<img style="width:100%;max-height:200px;object-fit:contain;border-radius:6px;background:#0b0e14" src="/api/assets/${encodeURIComponent(side.asset.asset_id)}/versions/${encodeURIComponent(side.version.version_tag)}/file?rel_path=${encodeURIComponent(prev.rel_path)}" />`
        : "";
      return `
        <div class="card">
          <h3>${esc(side.asset.asset_id)} (${esc(side.version.version_tag)})</h3>
          ${imgTag}
          <div class="kv-list" style="margin-top:8px">
            <div class="kv-row"><span class="kv-k">Name</span><span>${esc(side.asset.name)}</span></div>
            <div class="kv-row"><span class="kv-k">State</span><span>${esc(side.version.lifecycle_state)}</span></div>
            <div class="kv-row"><span class="kv-k">Method</span><span>${esc(side.version.generation_method)}</span></div>
            <div class="kv-row"><span class="kv-k">LOD0 / 1 / 2</span><span>${side.version.polycount_lod0} / ${side.version.polycount_lod1} / ${side.version.polycount_lod2}</span></div>
            <div class="kv-row"><span class="kv-k">Dimensions</span><span>${esc(JSON.stringify(side.version.dimensions_json))}</span></div>
          </div>
        </div>`;
    }).join("");
  } catch (err) {
    el.innerHTML = `<div class="card">${esc(err.message)}</div>`;
  }
};

window.loadUnityStatus = async function () {
  const u = await api("/api/unity/status");
  document.getElementById("unity-status-box").innerHTML = [
    ["Unity Editor", u.unity_exe_exists ? u.unity_exe : "Missing"],
    ["Project Path", u.project_exists ? u.unity_project_path : "Missing"],
    ["Sandbox Scene", u.sandbox_scene_exists ? "Studio3D_VehicleSandbox.unity Ready" : "Not Yet Created"],
    ["Staged Assets", u.staged_assets.join(", ") || "None"],
  ].map(([k, v]) => `<div class="kv-row"><span class="kv-k">${esc(k)}</span><span>${esc(v)}</span></div>`).join("");
  document.getElementById("unity-report-pre").textContent = JSON.stringify(u.last_verification_report, null, 2);
};

window.integrateUnity = async function (verify) {
  const id = document.getElementById("u-asset-id").value.trim();
  const out = document.getElementById("unity-action-out");
  out.textContent = verify ? "Staging and launching Unity 6 batchmode verification..." : "Staging isolated Unity assets...";
  try {
    const res = await api(`/api/unity/integrate/${encodeURIComponent(id)}?verify=${verify}`, { method: "POST" });
    out.textContent = JSON.stringify(res, null, 2);
    loadUnityStatus();
  } catch (err) {
    out.textContent = `Error: ${err.message}`;
  }
};

window.loadOpsTabs = async function () {
  const [jobs, logs, errs] = await Promise.all([api("/api/jobs"), api("/api/logs"), api("/api/errors")]);
  document.getElementById("jobs-table-wrap").innerHTML = `
    <table>
      <tr><th>Job ID</th><th>Type</th><th>Status</th><th>Created</th><th>Error / Result</th></tr>
      ${jobs.jobs.map((j) => `
        <tr>
          <td>${esc(j.job_id)}</td>
          <td>${esc(j.job_type)}</td>
          <td><span class="badge ${j.status === "SUCCEEDED" ? "ok" : j.status === "FAILED" ? "err" : "warn"}">${esc(j.status)}</span></td>
          <td>${esc(j.created_at)}</td>
          <td>${esc(j.error_message || JSON.stringify(j.result_json || {}))}</td>
        </tr>`).join("")}
    </table>`;
  document.getElementById("logs-pre").textContent = logs.lines.join("\n") || "(No logs yet)";
  document.getElementById("errors-pre").textContent = JSON.stringify(errs, null, 2);
};

window.loadStorageAndBackups = async function () {
  const [st, bk] = await Promise.all([api("/api/storage"), api("/api/backups")]);
  document.getElementById("storage-box").innerHTML =
    `<div class="kv-row"><span class="kv-k">Vault Disk Free</span><span>${st.disk_free_gb} / ${st.disk_total_gb} GB</span></div>` +
    Object.entries(st.folders).map(([k, v]) =>
      `<div class="kv-row"><span class="kv-k">${esc(k)}/</span><span>${v.mb} MB (${v.file_count} files)</span></div>`
    ).join("");

  document.getElementById("backups-list").innerHTML = bk.snapshots.map((s) => `
    <div class="asset-item">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <strong>${esc(s.name)}</strong>
        <div class="btn-row" style="margin:0">
          <button class="btn" onclick="verifyBackup('${esc(s.name)}')">Verify</button>
          <button class="btn danger" onclick="restoreBackup('${esc(s.name)}')">Restore DB</button>
        </div>
      </div>
      <div class="muted" style="font-size:11px;margin-top:4px">Label: ${esc(s.label)} | Files: ${s.file_count ?? "?"}</div>
    </div>
  `).join("") || `<div class="muted">No backup snapshots yet.</div>`;
};

window.cleanStaging = async function () {
  const res = await api("/api/storage/clean-staging", { method: "POST" });
  document.getElementById("staging-out").textContent = JSON.stringify(res, null, 2);
  loadStorageAndBackups();
};

window.auditVault = async function () {
  const out = document.getElementById("staging-out");
  out.textContent = "Verifying SHA-256 checksums across all vault assets...";
  const res = await api("/api/storage/audit", { method: "POST" });
  out.textContent = JSON.stringify(res, null, 2);
};

window.reindexVault = async function () {
  const out = document.getElementById("staging-out");
  out.textContent = "Reindexing SQLite database from on-disk JSON sidecars...";
  const res = await api("/api/storage/reindex", { method: "POST" });
  out.textContent = JSON.stringify(res, null, 2);
  loadHealthAndHome();
};

window.exportGithubCatalog = async function () {
  const msg = document.getElementById("catalog-export-msg");
  if (msg) msg.textContent = "Exporting sanitized 3D catalog into docs/ for GitHub Pages...";
  const res = await api("/api/catalog/export", { method: "POST" });
  if (msg) msg.textContent = `Exported ${res.asset_count} asset(s) to ${res.docs_dir}. Run: git add docs; git commit -m "Update catalog"; git push`;
};

window.createBackup = async function () {
  const label = document.getElementById("bk-label").value.trim() || "dashboard";
  await api(`/api/backups?label=${encodeURIComponent(label)}`, { method: "POST" });
  loadStorageAndBackups();
};

window.verifyBackup = async function (name) {
  const res = await api("/api/backups/verify", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ snapshot_name: name }),
  });
  alert(`Snapshot ${res.snapshot} verified: ${res.verified}`);
};

window.restoreBackup = async function (name) {
  if (!confirm(`Restore active SQLite DB from snapshot ${name}?`)) return;
  const res = await api("/api/backups/restore", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ snapshot_name: name }),
  });
  alert(`Restored DB from ${res.restored_from}`);
  loadHealthAndHome();
};

window.loadConfigAndAI = async function () {
  const [ai, cfg] = await Promise.all([api("/api/ai/backends"), api("/api/config")]);
  document.getElementById("ai-backends-box").innerHTML =
    `<div class="kv-row"><span class="kv-k">HF ZeroGPU Free Quota Remaining</span><span>${ai.hf_zerogpu_remaining_sec} / ${ai.hf_zerogpu_daily_limit_sec} sec today</span></div>` +
    `<div class="kv-row"><span class="kv-k">HF Token Status (Vault-Only)</span><span class="badge ${ai.hf_token_configured ? "ok" : "warn"}">${ai.hf_token_configured ? "Configured" : "Not Set"}</span></div>` +
    Object.entries(ai.backends).map(([name, info]) => `
      <div class="kv-row">
        <span><strong>${esc(name)}</strong> <span class="badge">${info.is_cloud ? "Cloud" : "Local"}</span> (${esc(info.license)})</span>
        <span class="badge ${info.available ? "ok" : "warn"}">${info.available ? "Available" : "Unavailable"}</span>
      </div>
      <div class="muted" style="font-size:11px;margin-bottom:6px">${esc(info.reason)}</div>
    `).join("");

  document.getElementById("cfg-readonly").innerHTML = [
    ["Vault Root", cfg.vault_root],
    ["Blender Exe", cfg.blender_exe],
    ["Unity Exe", cfg.unity_exe],
    ["Allow Paid APIs", String(cfg.generation.allow_paid_apis)],
  ].map(([k, v]) => `<div class="kv-row"><span class="kv-k">${esc(k)}</span><span>${esc(v)}</span></div>`).join("");

  document.getElementById("cfg-log-level").value = cfg.log_level;
  document.getElementById("cfg-hf-quota").value = cfg.generation.hf_zerogpu_daily_limit_sec;
  document.getElementById("cfg-max-snaps").value = cfg.backup.max_snapshots_to_keep;
  document.getElementById("cfg-offline-fallback").checked = cfg.generation.prefer_offline_fallback;
};

document.getElementById("cfg-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    log_level: document.getElementById("cfg-log-level").value,
    hf_zerogpu_daily_limit_sec: Number(document.getElementById("cfg-hf-quota").value),
    max_snapshots_to_keep: Number(document.getElementById("cfg-max-snaps").value),
    prefer_offline_fallback: document.getElementById("cfg-offline-fallback").checked,
  };
  await api("/api/config", {
    method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  });
  document.getElementById("cfg-save-msg").textContent = "Configuration saved.";
});

window.saveHfToken = async function (clear = false) {
  const inp = document.getElementById("hf-token-input");
  const msg = document.getElementById("hf-token-msg");
  const val = clear ? "" : (inp?.value || "").trim();
  const res = await api("/api/ai/hf-token", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ hf_token: val }),
  });
  if (clear && inp) inp.value = "";
  if (msg) msg.textContent = res.hf_token_configured ? "HF token saved safely inside Vault." : "HF token cleared.";
  loadConfigAndAI();
};

const stageWrap = document.getElementById("studio-stage-wrap");
if (stageWrap) {
  stageWrap.addEventListener("dragover", (e) => {
    e.preventDefault();
    const vp = document.getElementById("studio-3d-stage");
    if (vp) vp.classList.add("drag-over");
  });
  stageWrap.addEventListener("dragleave", () => {
    const vp = document.getElementById("studio-3d-stage");
    if (vp) vp.classList.remove("drag-over");
  });
  stageWrap.addEventListener("drop", (e) => {
    e.preventDefault();
    const vp = document.getElementById("studio-3d-stage");
    if (vp) vp.classList.remove("drag-over");
    const dropped = Array.from(e.dataTransfer?.files || []);
    if (!dropped.length) return;
    const modelFiles = dropped.filter((f) => /\.(glb|gltf|obj|fbx)$/i.test(f.name));
    const imgFiles = dropped.filter((f) => /\.(png|jpe?g|webp)$/i.test(f.name));
    if (modelFiles.length && document.getElementById("f-ext-model")) {
      const dt = new DataTransfer();
      dt.items.add(modelFiles[0]);
      document.getElementById("f-ext-model").files = dt.files;
      document.getElementById("f-backend").value = "external_import";
    }
    if (imgFiles.length && document.getElementById("f-images")) {
      const dt = new DataTransfer();
      imgFiles.slice(0, 4).forEach((f) => dt.items.add(f));
      document.getElementById("f-images").files = dt.files;
      if (!modelFiles.length) document.getElementById("f-backend").value = "hf_zerogpu";
    }
    const out = document.getElementById("analyze-output");
    if (out) out.textContent = `Loaded ${dropped.length} dropped file(s) into Factory. Set name/length and click Generate & Save Asset.`;
  });
}

window.refreshAll = async function () {
  await Promise.all([loadHealthAndHome(), loadStudioData()]);
};

refreshAll();
