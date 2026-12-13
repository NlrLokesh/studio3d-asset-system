// Studio3D Unified Dashboard — Clean 4-Hub Workspace, Engine/Quota Timers, Vault & Project Control Center

let studioAssetsCache = [];
let jobPollTimer = null;
let watchedJobId = null;
let lastAutoPresetName = "";
let currentStudioPreviewId = null;
let uploadedImagesCountOnSubmit = 0;
let uploadedExternalOnSubmit = false;
let controlCenterCache = null;
let currentCCView = "roadmap";
let countdownTimerHandle = null;
let currentStudioMode = "auto";
let cachedAiBackends = null;

async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  const text = await res.text();
  let data;
  try { data = JSON.parse(text); } catch { data = { raw: text }; }
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data;
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

function fmtSecondsLeft(isoTarget) {
  if (!isoTarget) return "No reset scheduled";
  const ms = Date.parse(isoTarget) - Date.now();
  if (Number.isNaN(ms)) return isoTarget;
  if (ms <= 0) return "Resetting now (00:00:00)";
  const totalSec = Math.floor(ms / 1000);
  const d = Math.floor(totalSec / 86400);
  const h = Math.floor((totalSec % 86400) / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  const hms = [h, m, s].map((v) => String(v).padStart(2, "0")).join(":");
  return d > 0 ? `${d}d ${hms}` : hms;
}

function startCountdownLoop() {
  if (countdownTimerHandle) clearInterval(countdownTimerHandle);
  const tick = () => {
    document.querySelectorAll("[data-countdown-target]").forEach((el) => {
      const target = el.getAttribute("data-countdown-target");
      const prefix = el.getAttribute("data-countdown-prefix") || "";
      el.textContent = `${prefix}${fmtSecondsLeft(target)}`;
    });
  };
  tick();
  countdownTimerHandle = setInterval(tick, 1000);
}

// --- NAVIGATION ---

window.switchTab = function (tabName) {
  document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.id === `tab-${tabName}`));
  if (tabName === "studio") { loadStudioData(); updateStudioEngineAdvice(); }
  if (tabName === "library") { loadCollectionsDropdown(); searchAssets(); }
  if (tabName === "engines") loadEnginesOverview();
  if (tabName === "control") loadControlCenter();
  if (tabName === "ops") { loadUnityStatus(); loadConfigAndAI(); loadHealthAndHome(); }
};

window.switchOpsView = function (viewName, btn) {
  document.querySelectorAll("#tab-ops .pill-btn").forEach((b) => b.classList.remove("active"));
  if (btn) btn.classList.add("active");
  document.querySelectorAll("#tab-ops .sub-panel").forEach((p) => p.classList.toggle("active", p.id === `ops-${viewName}`));
  if (viewName === "unity") loadUnityStatus();
  if (viewName === "jobs") loadOpsTabs();
  if (viewName === "storage") loadStorageAndBackups();
  if (viewName === "config") { loadConfigAndAI(); loadHealthAndHome(); }
};

document.querySelectorAll(".nav-btn").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

// --- HUB 1: STUDIO WORKSPACE & ENGINE ADVICE ---

window.applyPreset = function (val) {
  if (!val) return;
  const [cat, sub, len, defaultName] = val.split("|");
  document.getElementById("f-category").value = cat;
  document.getElementById("f-subtype").value = sub;
  document.getElementById("f-length").value = len;
  const nameInput = document.getElementById("f-name");
  const cur = nameInput.value.trim();
  if (!cur || cur === lastAutoPresetName) {
    nameInput.value = defaultName;
    lastAutoPresetName = defaultName;
  }
  document.getElementById("f-tags").value = `${sub.toLowerCase()},${cat.toLowerCase()},nellore`;
  updateStudioEngineAdvice();
};

window.setStudioMode = function (mode) {
  currentStudioMode = mode || "auto";
  document.querySelectorAll("#studio-mode-bar .mode-chip").forEach((b) => {
    b.classList.toggle("active", b.dataset.mode === currentStudioMode);
  });
  const sel = document.getElementById("f-backend");
  if (sel) {
    if (currentStudioMode === "external") sel.value = "external_import";
    else if (currentStudioMode === "hf") sel.value = "hf_zerogpu";
    else if (currentStudioMode === "local") {
      const tripoOk = cachedAiBackends?.backends?.local_cpu_triposr?.available;
      sel.value = tripoOk ? "local_cpu_triposr" : "blender_parametric";
    } else {
      sel.value = "";
    }
  }
  updateStudioEngineAdvice();
};

window.focusExternalModelInput = function () {
  const inp = document.getElementById("f-ext-model");
  if (!inp) return;
  inp.classList.add("highlight-ring");
  inp.scrollIntoView({ behavior: "smooth", block: "center" });
  inp.focus();
  setTimeout(() => inp.classList.remove("highlight-ring"), 2500);
};

window.saveStudioHfToken = async function (clear = false) {
  const inp = document.getElementById("studio-hf-token-input");
  const msg = document.getElementById("studio-hf-token-msg");
  try {
    const res = await api("/api/ai/hf-token", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ hf_token: clear ? "" : (inp?.value || "").trim() }),
    });
    if (clear && inp) inp.value = "";
    if (msg) {
      msg.textContent = res.hf_token_configured
        ? `Token saved safely in Vault! Local quota reset (${res.hf_zerogpu_remaining_sec}s ready).`
        : "HF token cleared.";
    }
    await Promise.all([loadHealthAndHome(), updateStudioEngineAdvice()]);
  } catch (err) {
    if (msg) msg.textContent = `Error: ${err.message}`;
  }
};

window.resetHfQuota = async function () {
  try {
    const res = await api("/api/ai/hf-quota/reset", { method: "POST" });
    const msg = document.getElementById("studio-hf-token-msg") || document.getElementById("hf-token-msg");
    if (msg) msg.textContent = `Local daily quota reset to ${res.hf_zerogpu_remaining_sec}s.`;
    await Promise.all([loadHealthAndHome(), updateStudioEngineAdvice()]);
  } catch (err) {
    const msg = document.getElementById("studio-hf-token-msg") || document.getElementById("hf-token-msg");
    if (msg) msg.textContent = `Error: ${err.message}`;
  }
};

window.updateStudioEngineAdvice = async function () {
  const pill = document.getElementById("studio-engine-advice");
  const drawer = document.getElementById("studio-helper-drawer");
  if (!pill) return;
  const cat = document.getElementById("f-category")?.value || "PROP";
  const sub = document.getElementById("f-subtype")?.value || "";
  const imgCount = document.getElementById("f-images")?.files?.length || 0;
  const extCount = document.getElementById("f-ext-model")?.files?.length || 0;
  try {
    const [rec, ai] = await Promise.all([
      api(`/api/engines/recommend?category=${encodeURIComponent(cat)}&subtype=${encodeURIComponent(sub)}&has_images=${imgCount > 0}&has_multiview=${imgCount >= 2}`),
      api("/api/ai/backends"),
    ]);
    cachedAiBackends = ai;
    const hf = ai.backends?.hf_zerogpu || {};
    const tripo = ai.backends?.local_cpu_triposr || {};
    const hfReady = Boolean(hf.available);
    const hasToken = Boolean(ai.hf_token_configured);
    const remSec = ai.hf_zerogpu_remaining_sec ?? 0;
    const cd = ai.hf_server_cooldown || {};
    const cdText = cd.in_cooldown ? ` • Server Cooldown: <strong data-countdown-target="${esc(cd.cooldown_until)}" data-countdown-prefix=""></strong>` : "";

    if (imgCount > 0 && !extCount && !hfReady) {
      pill.innerHTML = `<strong style="color:#f59e0b">⚠️ Photo-to-3D Offline (${esc(hf.reason || "Unavailable")}):</strong> Generating now will use a generic boxy Blender template instead of your photos. Use Option 1 or Option 2 below!${cdText}`;
    } else if (extCount > 0) {
      pill.innerHTML = `<strong>External 3D Model Ready:</strong> Blender 5.3 will automatically scale, retopo, bake PBR, generate LODs + colliders, and save to Vault.`;
    } else {
      pill.innerHTML = `<strong>Engine Advice (${esc(rec.recommended_engine_id)}):</strong> ${esc(rec.reason)} • HF Quota: <strong>${remSec}s</strong> (${hasToken ? "Token OK" : "No Token"})${cdText} <a href="#" onclick="switchTab('engines');return false;" style="color:#93c5fd">Compare Engines</a>`;
    }
    startCountdownLoop();

    if (!drawer) return;
    const showWarnDrawer = imgCount > 0 && !extCount && !hfReady && currentStudioMode === "auto";
    const modeToRender = showWarnDrawer ? "warn_all" : currentStudioMode;

    if (modeToRender === "auto") {
      drawer.style.display = "none";
      drawer.classList.remove("warn");
      return;
    }

    drawer.style.display = "block";
    drawer.classList.toggle("warn", modeToRender === "warn_all");

    if (modeToRender === "external") {
      drawer.innerHTML = `
        <div style="font-weight:700;margin-bottom:4px">1. Best Free Quality: External .glb/.obj → Blender QA Pipeline</div>
        <div class="muted" style="margin-bottom:8px">Generate or download a <code>.glb</code> / <code>.obj</code> from any free source below, then upload it in <strong>External 3D Model (.glb/.obj/.fbx)</strong> (attach 1 photo too if the mesh is gray/untextured).</div>
        <div style="font-size:11px;color:var(--muted);margin-bottom:4px"><strong>A. Hugging Face Free (Daily ZeroGPU Quota):</strong></div>
        <div class="btn-row" style="margin:0 0 8px">
          <a class="btn primary" href="https://huggingface.co/spaces/microsoft/TRELLIS.2" target="_blank" rel="noopener">TRELLIS.2 (Full Color)</a>
          <a class="btn secondary" href="https://huggingface.co/spaces/tencent/Hunyuan3D-2mv" target="_blank" rel="noopener">Hunyuan3D-2mv (4-View)</a>
        </div>
        <div style="font-size:11px;color:var(--muted);margin-bottom:4px"><strong>B. Free Starter Credits (Works Even When HF Quota Is Full):</strong></div>
        <div class="btn-row" style="margin:0 0 8px">
          <a class="btn" href="https://www.tripo3d.ai/" target="_blank" rel="noopener">Tripo3D Web</a>
          <a class="btn" href="https://www.meshy.ai/" target="_blank" rel="noopener">Meshy Web</a>
          <a class="btn" href="https://hyper3d.ai/" target="_blank" rel="noopener">Hyper3D Rodin</a>
        </div>
        <div style="font-size:11px;color:var(--muted);margin-bottom:4px"><strong>C. Free CC0 Libraries &amp; Import:</strong></div>
        <div class="btn-row" style="margin:0">
          <a class="btn" href="https://sketchfab.com/features/free-3d-models" target="_blank" rel="noopener">Sketchfab Free</a>
          <button type="button" class="btn" onclick="runAnalyze()">Search Poly Haven CC0</button>
          <button type="button" class="btn primary" onclick="focusExternalModelInput()">Select Downloaded .glb / .obj</button>
        </div>`;
    } else if (modeToRender === "hf") {
      drawer.innerHTML = `
        <div style="font-weight:700;margin-bottom:4px">2. Built-In Photo-to-3D (HF ZeroGPU): <span class="badge ${hfReady ? "ok" : "warn"}">${hfReady ? `Ready (${remSec}s left)` : esc(hf.reason || "Needs Token / Reset")}</span></div>
        ${cd.in_cooldown ? `<div class="muted" style="color:#fbbf24;margin-bottom:6px">⏳ Hugging Face server 24h rolling limit reached — resets in <strong data-countdown-target="${esc(cd.cooldown_until)}"></strong> (local 300s counter resets at 5:30 AM IST independently).</div>` : ""}
        <div class="muted" style="margin-bottom:8px">Token status: <strong>${hasToken ? "Saved in Vault" : "Not Set"}</strong> • Get a free Read token at <a href="https://huggingface.co/settings/tokens" target="_blank" rel="noopener" style="color:#93c5fd">huggingface.co/settings/tokens</a> and paste it right here:</div>
        <div class="form-row" style="margin-bottom:6px">
          <input type="password" id="studio-hf-token-input" placeholder="hf_xxxxxxxxxxxxxxxxxxxxxxxxx" style="flex:1" />
          <button type="button" class="btn primary" onclick="saveStudioHfToken(false)">Save Token &amp; Reset</button>
          <button type="button" class="btn secondary" onclick="resetHfQuota()">Reset Quota</button>
          <button type="button" class="btn" onclick="switchTab('ops');switchOpsView('config');">Full Settings</button>
        </div>
        <div id="studio-hf-token-msg" class="muted" style="font-size:11px"></div>`;
    } else if (modeToRender === "local") {
      const tripoOk = Boolean(tripo.available);
      drawer.innerHTML = `
        <div style="font-weight:700;margin-bottom:4px">5. Offline / Local AI Mode</div>
        <div style="margin-bottom:6px"><strong>Blender 5.3 Parametric:</strong> <span class="badge ok">Ready (₹0 Offline)</span> — Fast procedural templates with prompt colors.</div>
        <div style="margin-bottom:6px"><strong>Local CPU TripoSR:</strong> <span class="badge ${tripoOk ? "ok" : "warn"}">${tripoOk ? "Installed & Ready" : "Not Installed"}</span> ${tripoOk ? "" : `<span class="muted">(Requires optional <code>torch</code> + <code>tsr</code>; slow on CPU without NVIDIA GPU)</span>`}</div>
        ${tripoOk ? "" : `<div class="muted" style="font-size:11px">Optional install in venv: <code>.\\.venv\\Scripts\\pip install torch tsr</code> • Or use <a href="#" onclick="setStudioMode('external');return false;" style="color:#93c5fd">1. External .glb</a> for free high-detail GPU output.</div>`}`;
    } else {
      drawer.innerHTML = `
        <div style="font-weight:700;margin-bottom:6px;color:#fbbf24">Choose how to generate from your ${imgCount} photo(s):</div>
        <div class="btn-row" style="margin:0">
          <button type="button" class="btn primary" onclick="setStudioMode('external')">1. Open Free TRELLIS.2 / Import .glb</button>
          <button type="button" class="btn secondary" onclick="setStudioMode('hf')">2. Add Free HF Token / Reset Quota</button>
          <button type="button" class="btn" onclick="setStudioMode('local')">5. Check Local Offline AI</button>
        </div>`;
    }
  } catch {
    // Non-fatal UI hint
  }
};

async function loadHealthAndHome() {
  const [h, eng] = await Promise.all([api("/api/health"), api("/api/engines/overview")]);
  const hfPlan = (eng.plans || []).find((p) => p.provider_key === "hf_zerogpu");
  const remStr = hfPlan ? `${hfPlan.quota_remaining}s / ${hfPlan.quota_limit}s` : "--";

  document.getElementById("sidebar-health").innerHTML = `
    <div>DB: <span class="badge ${h.db_integrity_ok ? "ok" : "err"}">${h.db_integrity_ok ? "OK" : "ERR"}</span></div>
    <div style="margin-top:4px">Vault Free: <strong>${h.vault_free_gb ?? "?"} GB</strong></div>
    <div style="margin-top:4px">Paid Lock: <span class="badge ok">${h.allow_paid_apis ? "ON" : "OFF (₹0)"}</span></div>
  `;
  document.getElementById("home-kpis").innerHTML = `
    <div class="kpi"><div class="label">Vault Assets</div><div class="val">${h.counts.total_assets} <span class="muted" style="font-size:12px">(${h.counts.approved_assets} approved)</span></div></div>
    <div class="kpi"><div class="label">Running / Failed Jobs</div><div class="val">${h.counts.running_jobs} / ${h.counts.failed_jobs}</div></div>
    <div class="kpi"><div class="label">HF Free Quota Left</div><div class="val" style="font-size:16px">${esc(remStr)}</div>${hfPlan?.quota_resets_at ? `<div class="muted" style="font-size:11px" data-countdown-target="${esc(hfPlan.quota_resets_at)}" data-countdown-prefix="Resets in "></div>` : ""}</div>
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
  startCountdownLoop();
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
    if (jobPollTimer) { clearTimeout(jobPollTimer); jobPollTimer = null; }
    if (watchedJobId && tracked.job_id === watchedJobId) {
      const doneId = watchedJobId;
      watchedJobId = null;
      loadHealthAndHome();
      const box = document.getElementById("analyze-output");
      if (tracked.status === "SUCCEEDED" && tracked.result_json) {
        const res = tracked.result_json;
        let note = "";
        if (res.backend_used === "blender_parametric" && uploadedImagesCountOnSubmit > 0 && !uploadedExternalOnSubmit) {
          note = `\n\nNOTE: Uploaded photo saved, offline template ran (${res.fallback_reason || "fallback"}). Check Engines & Plans or select HF ZeroGPU directly.`;
        } else if (res.backend_used === "hf_zerogpu") {
          note = `\n\nFree Photo-to-3D AI succeeded via Hugging Face (${res.ai_model_name || "ZeroGPU"}) + Blender 5.3 QA!`;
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
    return [a.asset_id, a.public_ast_id, a.name, a.category, a.subtype, a.description].join(" ").toLowerCase().includes(q);
  });
  const grid = document.getElementById("studio-results-grid");
  grid.innerHTML = filtered.map((a) => `
    <div class="studio-card ${a.asset_id === currentStudioPreviewId ? "active" : ""}" onclick="previewInStudio('${esc(a.asset_id)}')">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <strong style="font-size:12px">${esc(a.asset_id)}</strong>
        <span class="badge ${a.approved_version ? "ok" : "warn"}">${esc(a.approved_version || a.current_version || "DRAFT")}</span>
      </div>
      <div style="margin-top:4px;font-weight:600;font-size:13px">${a.is_favorite ? "★ " : ""}${esc(a.name)}</div>
      <div class="muted" style="font-size:11px;margin-top:2px">${esc(a.public_ast_id || "")} • ${esc(a.category)}/${esc(a.subtype)}</div>
    </div>
  `).join("") || `<div class="muted">No assets match filter.</div>`;

  if (filtered.length > 0 && !currentStudioPreviewId) previewInStudio(filtered[0].asset_id);
};

window.previewInStudio = async function (assetId) {
  currentStudioPreviewId = assetId;
  document.querySelectorAll(".studio-card").forEach((el) => el.classList.toggle("active", el.textContent.includes(assetId)));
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
            <strong>${esc(a.asset_id)}</strong> <span class="badge">${esc(a.public_ast_id || "")}</span> — ${esc(a.name)}
            <span class="badge ${v.lifecycle_state === "APPROVED" ? "ok" : "warn"}">${esc(v.version_tag)} • ${esc(v.lifecycle_state)}</span>
          </div>
          <div class="btn-row" style="margin:0">
            <button class="btn" onclick="toggleStudioFavorite('${esc(a.asset_id)}', ${!a.is_favorite})">${a.is_favorite ? "★" : "☆"}</button>
            ${glbUrl ? `<a class="btn secondary" href="${glbUrl}" download>Download GLB</a>` : ""}
            <button class="btn" onclick="openInInspector('${esc(a.asset_id)}')">Vault Inspector</button>
          </div>
        </div>
        <div class="stage-toolbar" id="studio-stage-toolbar">
          <button type="button" class="btn active-mode" data-mode="textured">Textured</button>
          <button type="button" class="btn" data-mode="clay">Clay</button>
          <button type="button" class="btn" data-mode="wireframe">Wireframe</button>
          <button type="button" class="btn" data-toggle="spin">Auto-Spin: Off</button>
          <button type="button" class="btn active-mode" data-toggle="grid">Grid: On</button>
          <button type="button" class="btn" data-toggle="reset">Reset View</button>
          <span class="muted" style="font-size:11px;margin-left:auto">${v.polycount_lod0 ?? "?"} tris • ${esc(dimStr)} • ${esc(v.source_license || "MIT")}</span>
        </div>
        <div class="studio-stage-viewport" id="studio-3d-stage"><div class="viewer-3d-status">Loading interactive 3D stage...</div></div>
        ${refs.length && v.generation_method === "blender_parametric" ? `<div style="padding:6px 8px;margin-bottom:6px;border-radius:6px;background:rgba(245,158,11,0.14);border:1px solid #d97706;color:#fbbf24;font-size:12px">Warning: Generic offline template (<code>blender_parametric</code>), NOT built from uploaded photo.</div>` : ""}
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
  const angleHint = cat === "VEH" || cat === "BLD"
    ? "centered full vehicle/structure in clean front three-quarter view (35-degree angle showing front face and full side depth clearly)"
    : "centered full subject in clean front three-quarter view (35-degree angle showing face/front and full body profile clearly)";
  const detail = desc ? `${name}, ${desc}` : name;
  const promptText = `3D modeling studio reference photograph of ${detail}, ${angleHint}, standing completely isolated on a solid uniform neutral medium-gray (#808080) seamless backdrop, even shadowless 360-degree soft studio lighting, crisp edges, realistic opaque PBR surface textures and clean painted trim, NO cast floor shadows, NO ground lines, NO text labels, NO watermarks, NO dimension arrows, single standalone subject only.`;
  const box = document.getElementById("analyze-output");
  if (box) box.textContent = `IDEAL IMAGE-AI PROMPT:\n\n${promptText}`;
  try { if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(promptText); } catch (_) {}
};

window.checkDuplicateUpload = async function () {
  const imgFile = document.getElementById("f-images")?.files?.[0];
  const extFile = document.getElementById("f-ext-model")?.files?.[0];
  const file = extFile || imgFile;
  const box = document.getElementById("analyze-output");
  if (!file) { box.textContent = "Attach an image or 3D model first to check SHA-256 duplicates."; return; }
  const fd = new FormData();
  fd.append("file", file);
  const res = await api("/api/assets/check-duplicate", { method: "POST", body: fd });
  box.textContent = res.duplicate_found
    ? `DUPLICATE DETECTED (SHA-256: ${res.sha256}):\n` + JSON.stringify(res.matches, null, 2)
    : `No duplicate found in Vault (SHA-256: ${res.sha256}).`;
};

window.runAnalyze = async function () {
  const form = document.getElementById("create-form");
  const fd = new FormData(form);
  if (!form.querySelector('input[name="allow_cloud"]').checked) fd.set("allow_cloud", "false");
  const box = document.getElementById("analyze-output");
  const rwBox = document.getElementById("real-world-matches");
  box.textContent = "Analyzing request & comparing free real-world CC0 references...";
  if (rwBox) rwBox.innerHTML = "";
  try {
    const res = await api("/api/generate/analyze", { method: "POST", body: fd });
    const rw = res.real_world_matches || {};
    const summaryPayload = { ...res };
    delete summaryPayload.real_world_matches;
    box.textContent = JSON.stringify(summaryPayload, null, 2);
    if (rwBox) {
      const ph = (rw.polyhaven_cc0_models || []).slice(0, 3);
      const wiki = rw.wikipedia_reference;
      const mats = (rw.ambientcg_cc0_materials || []).slice(0, 3);
      rwBox.innerHTML = `
        <div class="card" style="padding:10px;background:#0d1320">
          <div style="font-size:12px;font-weight:600;margin-bottom:6px">Real-World CC0 &amp; Engineering Comparison</div>
          ${wiki ? `<div style="font-size:11px;margin-bottom:6px"><strong>Wikipedia (${esc(wiki.title)}):</strong> ${esc((wiki.summary || "").slice(0, 200))}...</div>` : ""}
          ${ph.length ? `<div style="font-size:11px;margin-bottom:6px"><strong>Poly Haven CC0:</strong> ${ph.map((m) => `<button type="button" class="btn" style="padding:2px 6px;font-size:11px;margin:2px" onclick="importPolyHavenModel('${esc(m.id)}','${esc(m.name)}')">Import ${esc(m.name)} (CC0)</button>`).join("")}</div>` : ""}
          ${mats.length ? `<div class="muted" style="font-size:11px"><strong>ambientCG Materials:</strong> ${mats.map((m) => esc(m.id)).join(", ")}</div>` : ""}
        </div>`;
    }
  } catch (err) {
    box.textContent = `Error: ${err.message}`;
  }
};

window.importPolyHavenModel = async function (polyId, polyName) {
  const box = document.getElementById("analyze-output");
  const cat = document.getElementById("f-category")?.value || "PROP";
  const sub = document.getElementById("f-subtype")?.value || "CC0";
  const lenVal = document.getElementById("f-length")?.value;
  box.textContent = `Downloading & baking Poly Haven CC0 model '${polyId}'...`;
  try {
    const res = await api("/api/ai/import-polyhaven", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ polyhaven_id: polyId, category: cat, subtype: sub, name: polyName || polyId, target_length_m: lenVal ? Number(lenVal) : null }),
    });
    box.textContent = `Imported CC0 model as ${res.asset_id}!\n` + JSON.stringify(res, null, 2);
    await loadStudioData();
    await previewInStudio(res.asset_id);
  } catch (err) {
    box.textContent = `Poly Haven import failed: ${err.message}`;
  }
};

document.getElementById("create-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target;
  const fd = new FormData(form);
  if (!form.querySelector('input[name="allow_cloud"]').checked) fd.set("allow_cloud", "false");
  fd.set("background", "true");
  uploadedImagesCountOnSubmit = form.querySelector('#f-images')?.files?.length || 0;
  uploadedExternalOnSubmit = Boolean(form.querySelector('#f-ext-model')?.files?.length);
  const box = document.getElementById("analyze-output");
  box.textContent = "Queueing production job...";
  try {
    const res = await api("/api/generate/produce", { method: "POST", body: fd });
    box.textContent = JSON.stringify(res, null, 2);
    watchedJobId = res.job_id;
    scheduleJobPoll();
    loadStudioData();
  } catch (err) {
    box.textContent = `Error: ${err.message}`;
  }
});

// --- HUB 2: PERMANENT ASSET VAULT ---

async function loadCollectionsDropdown() {
  const res = await api("/api/collections");
  const sel = document.getElementById("s-collection");
  if (!sel) return;
  const prev = sel.value;
  sel.innerHTML = `<option value="">All Collections</option>` + (res.collections || []).map((c) =>
    `<option value="${esc(c.collection_id)}">${esc(c.collection_id)} — ${esc(c.name)} (${c.item_count})</option>`
  ).join("");
  if (prev) sel.value = prev;
}

window.createProjectUI = async function () {
  const name = document.getElementById("new-proj-name")?.value.trim();
  if (!name) return;
  await api("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
  document.getElementById("new-proj-name").value = "";
  alert(`Project '${name}' ready!`);
};

window.createCollectionUI = async function () {
  const name = document.getElementById("new-col-name")?.value.trim();
  if (!name) return;
  await api("/api/collections", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
  document.getElementById("new-col-name").value = "";
  await loadCollectionsDropdown();
};

window.searchAssets = async function () {
  const params = new URLSearchParams();
  const val = (id) => document.getElementById(id)?.value.trim() || "";
  if (val("s-query")) params.set("query", val("s-query"));
  if (val("s-id")) params.set("asset_id", val("s-id"));
  if (val("s-cat")) params.set("category", val("s-cat"));
  if (val("s-proj")) params.set("project", val("s-proj"));
  if (val("s-collection")) params.set("collection_id", val("s-collection"));
  if (val("s-state")) params.set("state", val("s-state"));
  if (document.getElementById("s-fav")?.checked) params.set("favorite_only", "true");
  if (document.getElementById("s-archived")?.checked) { params.set("include_archived", "true"); params.set("status", ""); }

  const data = await api(`/api/assets?${params.toString()}`);
  document.getElementById("asset-count").textContent = data.count;
  document.getElementById("asset-list").innerHTML = data.assets.map((a) => `
    <div class="asset-item" onclick="loadAssetDetail('${esc(a.asset_id)}')">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <strong>${a.is_favorite ? "★ " : ""}${esc(a.asset_id)}</strong>
        <span class="badge ${a.status === "ARCHIVED" ? "err" : a.approved_version ? "ok" : "warn"}">${a.status === "ARCHIVED" ? "ARCHIVED" : esc(a.approved_version || a.current_version || "DRAFT")}</span>
      </div>
      <div style="margin-top:3px">${esc(a.name)}</div>
      <div class="muted" style="font-size:11px;margin-top:2px">${esc(a.public_ast_id || "")} • ${esc(a.category)}/${esc(a.subtype)}</div>
    </div>
  `).join("") || `<div class="muted">No matching assets found.</div>`;
};

async function init3DViewer(container, glbUrl, toolbarEl = null) {
  const statusEl = container.querySelector(".viewer-3d-status");
  if (!glbUrl) { statusEl.textContent = "No GLB mesh in this version — showing Blender turnaround renders below."; return; }
  try {
    const THREE = await import("three");
    const { OrbitControls } = await import("three/addons/controls/OrbitControls.js");
    const { GLTFLoader } = await import("three/addons/loaders/GLTFLoader.js");

    const w = container.clientWidth || 540, h = container.clientHeight || 340;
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
      gltf.scene.traverse((child) => { if (child.isMesh) meshOriginals.push({ mesh: child, mat: child.material }); });
      scene.add(gltf.scene);
      fitDist = Math.max(size.length() * 1.15, 1.2);
      camera.near = Math.max(0.01, fitDist * 0.002);
      camera.far = Math.max(200, fitDist * 12);
      camera.updateProjectionMatrix();
      camera.position.set(fitDist * 0.72, Math.max(size.y * 0.75, fitDist * 0.45), fitDist * 0.72);
      controls.target.set(0, size.y * 0.45, 0);
      controls.update();
      statusEl.textContent = "Interactive 3D Stage (drag to orbit, scroll to zoom)";
    }, undefined, (err) => {
      statusEl.textContent = `3D mesh load error (${err?.message || "check GLB URL"}) — previews shown below.`;
    });

    if (toolbarEl) {
      toolbarEl.querySelectorAll("[data-mode]").forEach((btn) => {
        btn.onclick = () => {
          const mode = btn.getAttribute("data-mode");
          toolbarEl.querySelectorAll("[data-mode]").forEach((b) => b.classList.remove("active-mode"));
          btn.classList.add("active-mode");
          meshOriginals.forEach(({ mesh, mat }) => {
            if (mode === "clay") { clayMat.wireframe = false; mesh.material = clayMat; }
            else if (mode === "wireframe") { clayMat.wireframe = true; mesh.material = clayMat; }
            else { mesh.material = mat; if (mat && "wireframe" in mat) mat.wireframe = false; }
          });
        };
      });
      const spinBtn = toolbarEl.querySelector('[data-toggle="spin"]');
      if (spinBtn) spinBtn.onclick = () => {
        controls.autoRotate = !controls.autoRotate;
        spinBtn.textContent = `Auto-Spin: ${controls.autoRotate ? "On" : "Off"}`;
        spinBtn.classList.toggle("active-mode", controls.autoRotate);
      };
      const gridBtn = toolbarEl.querySelector('[data-toggle="grid"]');
      if (gridBtn) gridBtn.onclick = () => {
        gridHelper.visible = !gridHelper.visible;
        gridBtn.textContent = `Grid: ${gridHelper.visible ? "On" : "Off"}`;
        gridBtn.classList.toggle("active-mode", gridHelper.visible);
      };
      const resetBtn = toolbarEl.querySelector('[data-toggle="reset"]');
      if (resetBtn) resetBtn.onclick = () => {
        camera.position.set(fitDist * 0.72, fitDist * 0.45, fitDist * 0.72);
        controls.update();
      };
    }

    (function animate() {
      if (!document.body.contains(renderer.domElement)) { renderer.dispose(); return; }
      requestAnimationFrame(animate);
      controls.update();
      renderer.render(scene, camera);
    })();
  } catch (err) {
    statusEl.textContent = `3D viewer fallback (${err?.message || "Three.js CDN unreachable"}) — turnaround previews shown below.`;
  }
}

window.loadAssetDetail = async function (assetId, version = null) {
  const qs = version ? `?version=${encodeURIComponent(version)}` : "";
  const d = await api(`/api/assets/${encodeURIComponent(assetId)}${qs}`);
  document.getElementById("asset-detail-empty").style.display = "none";
  const body = document.getElementById("asset-detail-body");
  body.style.display = "block";

  const a = d.asset, v = d.version, wu = d.where_used || {};
  if (d.is_draft || !v) {
    body.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;flex-wrap:wrap;gap:6px">
        <div><strong>${esc(a.asset_id)}</strong> <span class="badge">${esc(a.public_ast_id || "")}</span> — ${esc(a.name)} <span class="badge warn">DRAFT (No Version Committed)</span></div>
        <div class="btn-row" style="margin:0">
          ${a.status === "ARCHIVED"
            ? `<button class="btn secondary" onclick="restoreAssetUI('${esc(a.asset_id)}')">Restore</button>`
            : `<button class="btn" onclick="archiveAssetUI('${esc(a.asset_id)}')">Archive</button>`}
          <button class="btn danger" onclick="deleteAssetUI('${esc(a.asset_id)}')">Delete Draft Asset</button>
        </div>
      </div>
      <div class="muted" style="margin-bottom:12px">This asset has no committed 3D version yet (often from an interrupted or failed generation job). You can safely delete this draft or attach a new version via <strong>+ Import Ready Model</strong>.</div>
      <div class="kv-list">
        <div class="kv-row"><span class="kv-k">UUID</span><span>${esc(a.asset_uuid)}</span></div>
        <div class="kv-row"><span class="kv-k">Category / Subtype</span><span>${esc(a.category)} / ${esc(a.subtype)}</span></div>
        <div class="kv-row"><span class="kv-k">Created</span><span>${esc(a.created_at)}</span></div>
      </div>`;
    return;
  }
  const glbFile = d.files.find((f) => f.role === "glb");
  const blendFile = d.files.find((f) => f.role === "blend");
  const fbxFile = d.files.find((f) => f.role === "fbx");
  const rigFile = d.files.find((f) => f.role === "rig");
  const textures = d.files.filter((f) => f.role === "texture");
  const glbUrl = glbFile ? `/api/assets/${encodeURIComponent(a.asset_id)}/versions/${encodeURIComponent(v.version_tag)}/file?rel_path=${encodeURIComponent(glbFile.rel_path)}` : null;
  const blendUrl = blendFile ? `/api/assets/${encodeURIComponent(a.asset_id)}/versions/${encodeURIComponent(v.version_tag)}/file?rel_path=${encodeURIComponent(blendFile.rel_path)}` : null;
  const fbxUrl = fbxFile ? `/api/assets/${encodeURIComponent(a.asset_id)}/versions/${encodeURIComponent(v.version_tag)}/file?rel_path=${encodeURIComponent(fbxFile.rel_path)}` : null;
  const rigUrl = rigFile ? `/api/assets/${encodeURIComponent(a.asset_id)}/versions/${encodeURIComponent(v.version_tag)}/file?rel_path=${encodeURIComponent(rigFile.rel_path)}` : null;
  const previews = d.files.filter((f) => f.role === "preview");
  const meshHealth = v.texture_info_json?.mesh_health || {};
  const rigMeta = v.texture_info_json?.rig || {};

  body.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;flex-wrap:wrap;gap:6px">
      <div><strong>${esc(a.asset_id)}</strong> <span class="badge">${esc(a.public_ast_id || "")}</span> — ${esc(a.name)} <span class="badge ok">${esc(v.version_tag)} (${esc(v.lifecycle_state)})</span></div>
      <div class="btn-row" style="margin:0">
        <button class="btn" onclick="toggleAssetFavorite('${esc(a.asset_id)}', ${!a.is_favorite})">${a.is_favorite ? "★ Unfavorite" : "☆ Favorite"}</button>
        ${a.status === "ARCHIVED"
          ? `<button class="btn secondary" onclick="restoreAssetUI('${esc(a.asset_id)}')">Restore</button>`
          : `<button class="btn danger" onclick="archiveAssetUI('${esc(a.asset_id)}')">Archive</button>`}
      </div>
    </div>
    <div class="viewer-3d" id="viewer-3d-box"><div class="viewer-3d-status">Loading 3D viewer...</div></div>
    <div class="preview-grid">
      ${previews.map((p) => `<img src="/api/assets/${encodeURIComponent(a.asset_id)}/versions/${encodeURIComponent(v.version_tag)}/file?rel_path=${encodeURIComponent(p.rel_path)}" alt="preview" />`).join("")}
    </div>
    <div class="kv-list" style="margin-top:12px">
      <div class="kv-row"><span class="kv-k">UUID</span><span>${esc(a.asset_uuid)}</span></div>
      <div class="kv-row"><span class="kv-k">License &amp; Provenance</span><span>${esc(v.source_license)} (Commercial: ${v.commercial_ok ? "Yes" : "Verify"}) • ${esc(v.generation_method)}</span></div>
      <div class="kv-row"><span class="kv-k">LOD Polycounts</span><span>LOD0 ${v.polycount_lod0 ?? "-"} | LOD1 ${v.polycount_lod1 ?? "-"} | LOD2 ${v.polycount_lod2 ?? "-"}</span></div>
      <div class="kv-row"><span class="kv-k">Dimensions (m)</span><span>${esc(JSON.stringify(v.dimensions_json || {}))}</span></div>
      ${meshHealth.repair_applied ? `<div class="kv-row"><span class="kv-k">Mesh Health &amp; Repair</span><span>Non-manifold before/after: ${meshHealth.non_manifold_edges_before ?? 0} &rarr; ${meshHealth.non_manifold_edges_after ?? 0} | Holes filled: ${meshHealth.holes_filled ?? 0}</span></div>` : ""}
      ${rigMeta.rigged ? `<div class="kv-row"><span class="kv-k">Rig &amp; Animation</span><span>${esc(rigMeta.rig_profile)} (${rigMeta.bone_count} bones) • Actions: ${esc((rigMeta.actions || []).join(", "))}</span></div>` : ""}
    </div>

    <details class="compact-box" style="margin-top:10px" id="pbr-inspector-box">
      <summary>PBR Texture Maps &amp; UV Channel Inspector (${textures.length} maps)</summary>
      <div id="pbr-inspector-grid" class="preview-grid" style="margin-top:8px">
        ${textures.map((t) => {
          const url = `/api/assets/${encodeURIComponent(a.asset_id)}/versions/${encodeURIComponent(v.version_tag)}/file?rel_path=${encodeURIComponent(t.rel_path)}`;
          const mapName = t.rel_path.split("/").pop();
          return `<div style="background:#0d121b;padding:6px;border-radius:6px;border:1px solid var(--border);text-align:center">
            <a href="${url}" target="_blank"><img src="${url}" alt="${esc(mapName)}" style="aspect-ratio:1/1;object-fit:cover" /></a>
            <div style="font-size:11px;margin-top:4px">${esc(mapName)}</div>
          </div>`;
        }).join("") || `<div class="muted" style="font-size:11px">No baked texture maps recorded.</div>`}
      </div>
    </details>

    <div class="card" style="margin-top:10px;padding:10px;background:#101621">
      <h3 style="margin-bottom:6px">Where Used &amp; Multi-Project Reuse</h3>
      <div style="font-size:12px;margin-bottom:6px">
        Projects: ${(wu.projects || []).map((p) => `<span class="badge info">${esc(p.project_id)} ${esc(p.name)} (${esc(p.version_tag)})</span>`).join(" ") || "<span class='muted'>None linked yet</span>"}
      </div>
      <div style="font-size:12px;margin-bottom:8px">
        Collections: ${(wu.collections || []).map((c) => `<span class="badge">${esc(c.collection_id)} ${esc(c.name)}</span>`).join(" ") || "<span class='muted'>None</span>"}
        | Exports: ${(wu.exports || []).length}
      </div>
      <div class="form-row">
        <input id="link-proj-name" placeholder="Link to project (e.g. NelloreCity)..." style="flex:1" />
        <button class="btn" onclick="linkProjectUI('${esc(a.asset_id)}')">Link Project</button>
        <input id="link-col-name" placeholder="Collection ID/Name..." style="flex:1" />
        <button class="btn" onclick="linkCollectionUI('${esc(a.asset_id)}')">+ Collection</button>
      </div>
    </div>

    <h3 style="margin-top:14px">Versions &amp; Rollback</h3>
    <div>
      ${d.versions.map((ver) => `
        <div class="kv-row">
          <span><strong>${esc(ver.version_tag)}</strong> (${esc(ver.lifecycle_state)}) — ${esc(ver.change_notes || ver.generation_method)}</span>
          <span>
            <button class="btn" onclick="loadAssetDetail('${esc(a.asset_id)}','${esc(ver.version_tag)}')">Inspect</button>
            <button class="btn secondary" onclick="rollbackAsset('${esc(a.asset_id)}','${esc(ver.version_tag)}')">Set Current</button>
          </span>
        </div>`).join("")}
    </div>
    <h3 style="margin-top:14px">Export &amp; Downloads (Blender / Unity)</h3>
    <div class="muted" style="font-size:11px;margin-bottom:8px">
      Vault Folder: <code>${esc(d.version_dir || "")}</code>
      <button class="btn" style="padding:2px 8px;font-size:11px;margin-left:6px" onclick="navigator.clipboard?.writeText(${JSON.stringify(String(d.version_dir || ""))});document.getElementById('asset-export-msg').textContent='Copied Vault folder path to clipboard.';">Copy Path</button>
    </div>
    <div class="btn-row">
      <button class="btn primary" onclick="exportUnity('${esc(a.asset_id)}','${esc(v.version_tag)}')">Export Unity 6 Package</button>
      ${glbUrl ? `<a class="btn secondary" href="${glbUrl}" download>Download GLB</a>` : ""}
      ${blendUrl ? `<a class="btn" href="${blendUrl}" download>Download .blend (Blender)</a>` : ""}
      ${fbxUrl ? `<a class="btn" href="${fbxUrl}" download>Download .fbx (Unity)</a>` : ""}
      ${rigUrl ? `<a class="btn secondary" href="${rigUrl}" download>Download Rigged GLB</a>` : ""}
      <button class="btn danger" onclick="deleteAssetUI('${esc(a.asset_id)}')">Delete Asset</button>
    </div>
    <div id="asset-export-msg" class="muted" style="margin-top:6px"></div>
    <details class="compact-box" style="margin-top:10px">
      <summary>QA Report Breakdown (${d.qa_report ? (d.qa_report.overall_pass ? "PASS" : "FAIL") : "None"})</summary>
      <pre class="code-block" style="margin-top:8px;max-height:220px">${esc(JSON.stringify(d.qa_report || { note: "No QA report recorded." }, null, 2))}</pre>
    </details>
    <h3 style="margin-top:14px">Files (SHA-256 Verified)</h3>
    <div style="max-height:140px;overflow:auto">
      ${d.files.map((f) => `
        <div class="kv-row">
          <span>${esc(f.role)} — <code>${esc(f.rel_path)}</code> (${f.size_bytes} B)</span>
          <a class="badge" style="text-decoration:none" href="/api/assets/${encodeURIComponent(a.asset_id)}/versions/${encodeURIComponent(v.version_tag)}/file?rel_path=${encodeURIComponent(f.rel_path)}" download>Get</a>
        </div>`).join("")}
    </div>
  `;
  init3DViewer(document.getElementById("viewer-3d-box"), glbUrl);
};

window.toggleStudioFavorite = async function (assetId, fav) {
  await api(`/api/assets/${encodeURIComponent(assetId)}/favorite`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ favorite: fav }) });
  await loadStudioData();
  await previewInStudio(assetId);
};
window.toggleAssetFavorite = async function (assetId, fav) {
  await api(`/api/assets/${encodeURIComponent(assetId)}/favorite`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ favorite: fav }) });
  await loadAssetDetail(assetId);
  searchAssets();
};
window.deleteAssetUI = async function (assetId) {
  if (!confirm(`Permanently delete ${assetId} from Vault & Disk? Use Archive instead if you want to keep history.`)) return;
  await api(`/api/assets/${encodeURIComponent(assetId)}?confirm=true`, { method: "DELETE" });
  document.getElementById("asset-detail-body").style.display = "none";
  document.getElementById("asset-detail-empty").style.display = "block";
  if (currentStudioPreviewId === assetId) currentStudioPreviewId = null;
  await searchAssets();
  await loadHealthAndHome();
};
window.archiveAssetUI = async function (assetId) {
  await api(`/api/assets/${encodeURIComponent(assetId)}/archive`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ reason: "Archived from Vault UI" }) });
  await loadAssetDetail(assetId);
  searchAssets();
};
window.restoreAssetUI = async function (assetId) {
  await api(`/api/assets/${encodeURIComponent(assetId)}/restore`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ reason: "Restored from Vault UI" }) });
  await loadAssetDetail(assetId);
  searchAssets();
};
window.linkProjectUI = async function (assetId) {
  const proj = document.getElementById("link-proj-name")?.value.trim();
  if (!proj) return;
  await api(`/api/assets/${encodeURIComponent(assetId)}/projects`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ project_name: proj }) });
  await loadAssetDetail(assetId);
};
window.linkCollectionUI = async function (assetId) {
  const col = document.getElementById("link-col-name")?.value.trim();
  if (!col) return;
  await api(`/api/collections/${encodeURIComponent(col)}/items`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ asset_id: assetId }) });
  await loadAssetDetail(assetId);
  loadCollectionsDropdown();
};
window.rollbackAsset = async function (assetId, ver) {
  await api(`/api/assets/${encodeURIComponent(assetId)}/rollback`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version_tag: ver, reason: "Dashboard rollback" }) });
  loadAssetDetail(assetId, ver);
};
window.exportUnity = async function (assetId, ver) {
  const res = await api(`/api/assets/${encodeURIComponent(assetId)}/unity-package`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ project_name: "NelloreExpress", version_tag: ver }) });
  document.getElementById("asset-export-msg").textContent = `Exported ${res.export_id || ""}: ${res.package_dir}`;
  loadAssetDetail(assetId, ver);
};

document.getElementById("vault-ready-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const msg = document.getElementById("vault-ready-msg");
  const modelInp = document.getElementById("vr-model");
  const prevInp = document.getElementById("vr-previews");
  const blendInp = document.getElementById("vr-blend");
  if (!modelInp?.files?.length) {
    if (msg) msg.textContent = "Please choose a 3D file (.blend, .glb, .fbx, or .obj).";
    return;
  }
  const fd = new FormData();
  fd.append("existing_asset_id", document.getElementById("vr-existing")?.value || "");
  fd.append("name", document.getElementById("vr-name")?.value || "Ready Asset");
  fd.append("category", document.getElementById("vr-cat")?.value || "VEH");
  fd.append("subtype", document.getElementById("vr-sub")?.value || "AUTO");
  fd.append("render_missing_previews", document.getElementById("vr-render-prev")?.checked ? "true" : "false");
  fd.append("model_file", modelInp.files[0]);
  if (blendInp?.files?.length) fd.append("extra_blend", blendInp.files[0]);
  if (prevInp?.files?.length) {
    for (const f of prevInp.files) fd.append("preview_images", f);
  }
  if (msg) msg.textContent = "Importing ready asset into Vault (Blender exports .glb/previews if needed)...";
  try {
    const res = await api("/api/vault/import-ready", { method: "POST", body: fd });
    if (msg) msg.textContent = `Saved ${res.asset_id} ${res.version_tag} (${res.lifecycle_state}, ${res.files_committed} files).`;
    await Promise.all([searchAssets(), loadStudioData(), loadHealthAndHome()]);
    await loadAssetDetail(res.asset_id, res.version_tag);
  } catch (err) {
    if (msg) msg.textContent = `Error: ${err.message}`;
  }
});

// --- HUB 3: ENGINES, EXTERNAL LINKS, PLANS & LIVE TIMERS ---

window.loadEnginesOverview = async function () {
  const [data, bench] = await Promise.all([api("/api/engines/overview"), api("/api/engines/benchmarks")]);
  const benchBox = document.getElementById("engines-benchmark-box");
  if (benchBox) {
    const rows = bench.benchmarks || [];
    benchBox.innerHTML = rows.length ? `<table>
      <thead><tr><th>Method</th><th>AI Model</th><th>Versions</th><th>Approved</th><th>QA Pass Rate</th><th>Avg LOD0 Tris</th><th>License</th></tr></thead>
      <tbody>${rows.map((r) => `<tr><td>${esc(r.generation_method)}</td><td>${esc(r.model_name)}</td><td>${r.version_count}</td><td>${r.approved_count}</td><td>${r.qa_pass_rate_pct}%</td><td>${r.avg_lod0_tris ?? "-"}</td><td><code>${esc(r.sample_license)}</code></td></tr>`).join("")}</tbody></table>` : "No vault generations benchmarked yet.";
  }
  const plansBox = document.getElementById("plans-timer-grid");
  plansBox.innerHTML = (data.plans || []).map((p) => {
    const pct = p.quota_unit === "unlimited" ? 100 : (p.quota_limit > 0 ? Math.min(100, Math.round((p.quota_remaining / p.quota_limit) * 100)) : 0);
    return `
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
          <strong>${esc(p.plan_name)}</strong>
          <span class="badge ${p.is_active ? "ok" : "warn"}">${p.is_active ? (p.is_paid ? `$${p.monthly_cost_usd}/mo Active` : "Free Active") : "Inactive / Not Subscribed"}</span>
        </div>
        <div class="kv-row"><span class="kv-k">Remaining Quota</span><span><strong>${p.quota_unit === "unlimited" ? "Unlimited" : `${p.quota_remaining} / ${p.quota_limit} ${p.quota_unit}`}</strong></span></div>
        <div class="progress-track" style="margin:8px 0"><div class="progress-fill ${pct < 25 ? "amber" : ""}" style="width:${pct}%"></div></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:6px">
          ${p.quota_resets_at ? `<span class="countdown-chip" data-countdown-target="${esc(p.quota_resets_at)}" data-countdown-prefix="Resets in: ">Resets...</span>` : `<span class="badge">Reset: ${esc(p.reset_interval)}</span>`}
          ${p.plan_expires_at ? `<span class="countdown-chip" style="color:#fcd34d" data-countdown-target="${esc(p.plan_expires_at)}" data-countdown-prefix="Expires in: ">Expires...</span>` : ""}
        </div>
        <div class="muted" style="font-size:11px;margin-top:8px">${esc(p.notes)}</div>
      </div>`;
  }).join("");

  const dirBox = document.getElementById("engines-directory-grid");
  dirBox.innerHTML = (data.engines || []).map((e) => `
    <div class="card" style="background:#111620">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
        <strong>${esc(e.display_name)}</strong>
        <span class="badge ${e.provider_type === "PAID_API" ? "warn" : "ok"}">${esc(e.quality_tier)}</span>
      </div>
      <div style="font-size:11px;margin-bottom:6px">
        Best for: ${(e.best_for || []).map((c) => `<span class="badge info">${esc(c)}</span>`).join(" ")}
        • License: <code>${esc(e.license_spdx)}</code>
      </div>
      <div class="muted" style="font-size:12px;margin-bottom:8px">${esc(e.workflow_tip)}</div>
      <div class="btn-row" style="margin:0">
        <a class="btn" href="${esc(e.official_url)}" target="_blank" rel="noopener">Open Source / Docs</a>
        ${e.supports_multiview ? `<span class="badge ok">Multi-View</span>` : ""}
      </div>
    </div>`).join("");

  startCountdownLoop();
};

window.applyPlanPreset = function (presetKey) {
  const nextDay = new Date(Date.now() + 24 * 3600 * 1000).toISOString().slice(0, 16);
  const nextMonth = new Date(Date.now() + 30 * 24 * 3600 * 1000).toISOString().slice(0, 16);
  const set = (id, v) => { const el = document.getElementById(id); if (el) el.value = v; };
  if (presetKey === "hf_free") {
    set("pl-key", "hf_zerogpu"); set("pl-name", "Free HF Token ZeroGPU"); set("pl-unit", "sec");
    set("pl-limit", 300); set("pl-used", 0); set("pl-cost", 0); set("pl-reset", nextDay); set("pl-expiry", "");
    document.getElementById("pl-paid").checked = false; document.getElementById("pl-active").checked = true;
  } else if (presetKey === "hf_pro") {
    set("pl-key", "hf_zerogpu"); set("pl-name", "Hugging Face PRO (ZeroGPU 25m/day)"); set("pl-unit", "sec");
    set("pl-limit", 1500); set("pl-used", 0); set("pl-cost", 9); set("pl-reset", nextDay); set("pl-expiry", nextMonth);
    document.getElementById("pl-paid").checked = true; document.getElementById("pl-active").checked = true;
  } else if (presetKey === "tripo") {
    set("pl-key", "tripo_v3"); set("pl-name", "Tripo v3 Pay-As-You-Go"); set("pl-unit", "credits");
    set("pl-limit", 1000); set("pl-used", 0); set("pl-cost", 10); set("pl-reset", ""); set("pl-expiry", "");
    document.getElementById("pl-paid").checked = true; document.getElementById("pl-active").checked = true;
  } else if (presetKey === "meshy") {
    set("pl-key", "meshy_v2"); set("pl-name", "Meshy Pro Monthly"); set("pl-unit", "credits");
    set("pl-limit", 1000); set("pl-used", 0); set("pl-cost", 20); set("pl-reset", nextMonth); set("pl-expiry", nextMonth);
    document.getElementById("pl-paid").checked = true; document.getElementById("pl-active").checked = true;
  }
};

document.getElementById("plan-upsert-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const toIso = (val) => val ? new Date(val).toISOString() : null;
  await api("/api/engines/plans", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      provider_key: document.getElementById("pl-key").value,
      plan_name: document.getElementById("pl-name").value,
      quota_unit: document.getElementById("pl-unit").value,
      quota_limit: Number(document.getElementById("pl-limit").value),
      quota_used: Number(document.getElementById("pl-used").value),
      monthly_cost_usd: Number(document.getElementById("pl-cost").value),
      quota_resets_at: toIso(document.getElementById("pl-reset").value),
      plan_expires_at: toIso(document.getElementById("pl-expiry").value),
      is_paid: document.getElementById("pl-paid").checked,
      is_active: document.getElementById("pl-active").checked,
      notes: document.getElementById("pl-notes").value,
    }),
  });
  await loadEnginesOverview();
  await loadHealthAndHome();
});

// --- HUB 4: PROJECT CONTROL CENTER (14 MODULES, PHASES 1-8, REAL VERIFICATION) ---

window.loadControlCenter = async function () {
  controlCenterCache = await api("/api/control-center/overview");
  const s = controlCenterCache.summary;
  document.getElementById("cc-kpis").innerHTML = `
    <div class="kpi">
      <div class="label">Local Studio Ready (Active Core)</div>
      <div class="val" style="color:#6ee7b7">${s.local_verified_pct}% <span class="muted" style="font-size:12px">(${s.verified}/${s.local_active_total})</span></div>
      <div class="progress-track" style="margin-top:6px"><div class="progress-fill" style="width:${s.local_verified_pct}%"></div></div>
    </div>
    <div class="kpi">
      <div class="label">Full SaaS Vision Progress</div>
      <div class="val" style="color:#93c5fd">${s.verified_pct}% <span class="muted" style="font-size:12px">(${s.verified}/${s.total} • impl ${s.implementation_pct}%)</span></div>
      <div class="progress-track" style="margin-top:6px"><div class="progress-fill blue" style="width:${s.verified_pct}%"></div></div>
    </div>
    <div class="kpi"><div class="label">On Hold (Future Cloud / SaaS)</div><div class="val" style="color:#93c5fd">${s.on_hold} <span class="muted" style="font-size:12px">held for G4–G8</span></div></div>
    <div class="kpi"><div class="label">Blockers / Incomplete Active</div><div class="val" style="color:${s.blocked ? "#fca5a5" : "#cbd5e1"}">${s.blocked} <span class="muted" style="font-size:12px">(${s.implemented_not_verified + s.in_progress + s.not_started} pending)</span></div></div>
  `;
  renderControlCenterView();
};

window.switchCCView = function (viewKey, btn) {
  currentCCView = viewKey;
  document.querySelectorAll("#cc-module-pills .pill-btn").forEach((b) => b.classList.remove("active"));
  if (btn) btn.classList.add("active");
  renderControlCenterView();
};

function statusBadge(st) {
  if (st === "VERIFIED_COMPLETE") return `<span class="badge ok">VERIFIED COMPLETE</span>`;
  if (st === "IMPLEMENTED_NOT_VERIFIED") return `<span class="badge warn">IMPLEMENTED — NOT VERIFIED</span>`;
  if (st === "IN_PROGRESS") return `<span class="badge info">IN PROGRESS</span>`;
  if (st === "ON_HOLD") return `<span class="badge" style="background:#1e293b;color:#94a3b8">ON HOLD (FUTURE)</span>`;
  if (st === "BLOCKED" || st === "NEEDS_REVIEW") return `<span class="badge err">${esc(st.replace(/_/g, " "))}</span>`;
  return `<span class="badge">${esc(st.replace(/_/g, " "))}</span>`;
}

function taskRowHtml(t) {
  const icon = t.status === "VERIFIED_COMPLETE" ? "✅"
    : t.status === "IMPLEMENTED_NOT_VERIFIED" ? "🧪"
    : t.status === "IN_PROGRESS" ? "⏳"
    : t.status === "ON_HOLD" ? "⏸️"
    : t.status === "BLOCKED" || t.status === "NEEDS_REVIEW" ? "⚠️" : "☐";
  return `
    <div class="cc-task-row" onclick="openTaskModal('${esc(t.task_id)}')">
      <div style="display:flex;align-items:center;gap:10px;min-width:0">
        <span class="chk-icon">${icon}</span>
        <div>
          <div><strong>${esc(t.title)}</strong> ${t.is_founder_gated ? `<span class="badge warn">Gate ${esc(t.founder_gate_id)}</span>` : ""}</div>
          <div class="muted" style="font-size:11px">${esc(t.task_id)} • ${esc(t.description)}</div>
        </div>
      </div>
      <div style="flex-shrink:0">${statusBadge(t.status)}</div>
    </div>`;
}

window.renderControlCenterView = function () {
  if (!controlCenterCache) return;
  const body = document.getElementById("cc-main-body");
  const q = (document.getElementById("cc-search")?.value || "").trim().toLowerCase();
  const stFilter = document.getElementById("cc-status-filter")?.value || "";
  const matchTask = (t) => (!q || [t.task_id, t.title, t.description, t.phase_code].join(" ").toLowerCase().includes(q)) && (!stFilter || t.status === stFilter);

  if (currentCCView === "roadmap") {
    body.innerHTML = controlCenterCache.phases.map((p, idx) => {
      const ts = p.tasks.filter(matchTask);
      if (q || stFilter ? ts.length === 0 : false) return "";
      return `
        <details class="cc-phase-card" ${idx < 4 ? "open" : ""}>
          <summary class="cc-phase-head">
            <div>
              <strong>${esc(p.title)}</strong>
              <div class="muted" style="font-size:11px">${esc(p.vision_summary)}</div>
            </div>
            <div style="min-width:190px;text-align:right">
              <div style="font-size:12px">Verified <strong>${p.verified_pct}%</strong> (${p.verified}/${p.total})</div>
              <div class="progress-track" style="margin-top:4px"><div class="progress-fill" style="width:${p.verified_pct}%"></div></div>
            </div>
          </summary>
          <div>${ts.map(taskRowHtml).join("") || `<div class="muted" style="padding:10px">No matching tasks.</div>`}</div>
        </details>`;
    }).join("") || `<div class="card muted">No roadmap items match filter.</div>`;
    return;
  }

  if (["ai_tech", "quality_3d", "asset_library", "marketplace", "infrastructure"].includes(currentCCView)) {
    const mod = controlCenterCache.modules[currentCCView] || { tasks: [], verified_pct: 0, implementation_pct: 0, total: 0 };
    const ts = mod.tasks.filter(matchTask);
    body.innerHTML = `
      <div class="card">
        <div class="header-row"><h3>${esc(currentCCView.toUpperCase())} Module (${mod.verified_pct}% Verified | ${mod.implementation_pct}% Implemented)</h3></div>
        ${ts.map(taskRowHtml).join("") || `<div class="muted">No tasks match filter.</div>`}
      </div>`;
    return;
  }

  if (currentCCView === "testing") {
    body.innerHTML = `
      <div class="card">
        <h3>Automated Verification Runs &amp; Evidence Ledger</h3>
        ${(controlCenterCache.verification_runs || []).map((r) => `
          <div class="kv-row">
            <span><strong>${esc(r.run_id)}</strong> (${esc(r.triggered_by)}, scope=<code>${esc(r.summary.scope)}</code>, commit=<code>${esc(r.git_commit_sha || "-")}</code>)</span>
            <span>${r.overall_pass ? `<span class="badge ok">PASS</span>` : `<span class="badge err">REOPENED ${r.summary.reopened}</span>`} • verified ${r.summary.verified_complete}/${r.summary.tasks_checked}</span>
          </div>`).join("") || `<div class="muted">No verification runs recorded yet. Click 'Run Quick Verify' above.</div>`}
      </div>`;
    return;
  }

  if (currentCCView === "pending") {
    const ts = (controlCenterCache.pending_tasks || []).filter(matchTask);
    body.innerHTML = `<div class="card"><h3>Next Pending &amp; Unverified Actions</h3>${ts.map(taskRowHtml).join("") || `<div class="muted">None pending in filter.</div>`}</div>`;
    return;
  }

  if (currentCCView === "blockers") {
    const ts = (controlCenterCache.blockers || []).filter(matchTask);
    body.innerHTML = `<div class="card"><h3>Active Blockers &amp; Needs-Review Items</h3>${ts.map(taskRowHtml).join("") || `<div class="muted">Zero blocked items right now.</div>`}</div>`;
    return;
  }

  if (currentCCView === "gates") {
    body.innerHTML = `<div class="card"><h3>Founder Decisions &amp; Approval Gates (G0–G8)</h3>${(controlCenterCache.founder_gates || []).map((g) => `
      <div class="kv-row" style="padding:10px 0;align-items:center">
        <div>
          <strong>${esc(g.title)}</strong>
          <div class="muted" style="font-size:11px">${esc(g.notes || "Awaiting Founder review")} ${g.decided_at ? `• ${esc(g.decided_at)}` : ""}</div>
        </div>
        <div class="btn-row" style="margin:0">
          <span class="badge ${g.decision === "APPROVED" ? "ok" : g.decision === "REJECTED" ? "err" : "warn"}">${esc(g.decision)}</span>
          <button class="btn secondary" onclick="decideFounderGate('${esc(g.gate_id)}','APPROVED')">Approve</button>
          <button class="btn" onclick="decideFounderGate('${esc(g.gate_id)}','REVISION_REQUESTED')">Revise</button>
        </div>
      </div>`).join("")}</div>`;
    return;
  }

  if (currentCCView === "history") {
    body.innerHTML = `<div class="card"><h3>Immutable Development &amp; Verification History</h3>${(controlCenterCache.history || []).map((h) => `
      <div class="kv-row">
        <span><code>${esc(h.task_id)}</code>: ${esc(h.old_status || "-")} &rarr; <strong>${esc(h.new_status)}</strong> — ${esc(h.reason)}</span>
        <span class="muted" style="font-size:11px">${esc(h.changed_at)}</span>
      </div>`).join("") || `<div class="muted">No status transitions recorded yet.</div>`}</div>`;
  }
};

window.runControlVerification = async function (scope, taskId = null) {
  const msg = document.getElementById("cc-verify-msg");
  const prevRunId = controlCenterCache?.verification_runs?.[0]?.run_id || null;
  if (scope === "full" && !taskId) {
    msg.textContent = "Running full pytest + Blender QA suite in background (updating automatically when finished)...";
    await api("/api/control-center/verify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ scope, task_id: taskId, background: true }),
    });
    const poll = async () => {
      const ov = await api("/api/control-center/overview");
      const latest = ov.verification_runs?.[0];
      if (latest && latest.run_id !== prevRunId) {
        msg.textContent = `Full Run ${latest.run_id} finished: checked=${latest.summary.tasks_checked}, verified=${latest.summary.verified_complete}, reopened=${latest.summary.reopened}`;
        await loadControlCenter();
      } else {
        setTimeout(poll, 3500);
      }
    };
    setTimeout(poll, 3500);
    return;
  }
  msg.textContent = "Running real capability & vault checks...";
  const res = await api("/api/control-center/verify", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scope, task_id: taskId, background: false }),
  });
  msg.textContent = `Run ${res.run_id} finished: checked=${res.summary.tasks_checked}, verified=${res.summary.verified_complete}, reopened=${res.summary.reopened}`;
  await loadControlCenter();
};

window.discoverControlTasks = async function () {
  const res = await api("/api/control-center/discover", { method: "POST" });
  document.getElementById("cc-verify-msg").textContent = `Task discovery finished: proposed ${res.discovered_count} new task(s).`;
  await loadControlCenter();
};

window.decideFounderGate = async function (gateId, decision) {
  const notes = prompt(`Notes for Gate ${gateId} (${decision}):`, "") ?? "";
  await api(`/api/control-center/gates/${encodeURIComponent(gateId)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ decision, notes }),
  });
  await loadControlCenter();
};

window.openTaskModal = async function (taskId) {
  const d = await api(`/api/control-center/tasks/${encodeURIComponent(taskId)}`);
  const t = d.task;
  document.getElementById("modal-task-title").textContent = `${t.task_id} — ${t.title}`;
  document.getElementById("modal-task-body").innerHTML = `
    <div style="margin-bottom:10px">${statusBadge(t.status)} ${t.is_founder_gated ? `<span class="badge warn">Founder Gate ${esc(t.founder_gate_id)} Required</span>` : ""}</div>
    <p>${esc(t.description)}</p>
    <div class="btn-row" style="margin-bottom:12px">
      <button class="btn primary" onclick="verifySingleTaskModal('${esc(t.task_id)}')">Verify This Task Now (Real Run)</button>
    </div>
    <h3>Acceptance Criteria</h3>
    ${(d.acceptance_criteria || []).map((c) => `<div class="kv-row"><span>${esc(c.label)}</span><code>${esc(c.verifier_type)}: ${esc(c.verifier_target)}</code></div>`).join("") || "<div class='muted'>Future phase criteria not yet defined.</div>"}
    <h3 style="margin-top:12px">Latest Evidence</h3>
    <div style="max-height:140px;overflow:auto">
      ${(d.evidence || []).map((ev) => `<div class="kv-row"><span>${ev.passed ? "✅ PASS" : "❌ FAIL"} — ${esc(ev.details_json)}</span><span class="muted" style="font-size:11px">${esc(ev.created_at)}</span></div>`).join("") || "<div class='muted'>No verification evidence recorded yet.</div>"}
    </div>
    <h3 style="margin-top:12px">Status History</h3>
    <div style="max-height:140px;overflow:auto">
      ${(d.history || []).map((h) => `<div class="kv-row"><span>${esc(h.old_status)} &rarr; ${esc(h.new_status)}: ${esc(h.reason)}</span><span class="muted" style="font-size:11px">${esc(h.changed_at)}</span></div>`).join("") || "<div class='muted'>Initial state.</div>"}
    </div>
  `;
  document.getElementById("task-modal").classList.add("open");
};

window.verifySingleTaskModal = async function (taskId) {
  await runControlVerification("task", taskId);
  await openTaskModal(taskId);
};

window.closeTaskModal = function () {
  document.getElementById("task-modal").classList.remove("open");
};

// --- HUB 5: SYSTEM, UNITY, COMPARE, BACKUPS, CONFIG & HF TOKEN ---

window.compareAssets = async function () {
  const params = new URLSearchParams({
    left_id: document.getElementById("cmp-left-id").value.trim(),
    right_id: document.getElementById("cmp-right-id").value.trim(),
  });
  const lv = document.getElementById("cmp-left-ver").value.trim();
  const rv = document.getElementById("cmp-right-ver").value.trim();
  if (lv) params.set("left_ver", lv);
  if (rv) params.set("right_ver", rv);
  const res = await api(`/api/compare?${params.toString()}`);
  const renderSide = (side, label) => {
    const a = side.asset, v = side.version, prev = side.files.filter((f) => f.role === "preview");
    return `<div class="card"><h3>${label}: ${esc(a.asset_id)} (${esc(v.version_tag)})</h3>
      <div class="kv-list">
        <div class="kv-row"><span class="kv-k">Name</span><span>${esc(a.name)}</span></div>
        <div class="kv-row"><span class="kv-k">LOD0/1/2</span><span>${v.polycount_lod0}/${v.polycount_lod1}/${v.polycount_lod2}</span></div>
        <div class="kv-row"><span class="kv-k">License</span><span>${esc(v.source_license)}</span></div>
      </div>
      <div class="preview-grid">${prev.map((p) => `<img src="/api/assets/${encodeURIComponent(a.asset_id)}/versions/${encodeURIComponent(v.version_tag)}/file?rel_path=${encodeURIComponent(p.rel_path)}" />`).join("")}</div>
    </div>`;
  };
  document.getElementById("compare-result").innerHTML = renderSide(res.left, "Left") + renderSide(res.right, "Right");
};

window.loadUnityStatus = async function () {
  const u = await api("/api/unity/status");
  document.getElementById("unity-status-box").innerHTML = `
    <div class="kv-list">
      <div class="kv-row"><span class="kv-k">Unity Project</span><span>${esc(u.unity_project_path)}</span></div>
      <div class="kv-row"><span class="kv-k">Staged Assets</span><span>${esc(u.staged_assets.join(", ") || "None")}</span></div>
      <div class="kv-row"><span class="kv-k">Sandbox Scene</span><span>${u.sandbox_scene_exists ? "Ready" : "Will auto-create"}</span></div>
    </div>`;
  document.getElementById("unity-report-pre").textContent = JSON.stringify(u.last_verification_report || { note: "No verification run yet." }, null, 2);
};

window.integrateUnity = async function (verify) {
  const assetId = document.getElementById("u-asset-id").value.trim();
  const out = document.getElementById("unity-action-out");
  out.textContent = verify ? "Staging into Unity sandbox + running headless Unity verification..." : "Staging isolated prefab package...";
  const res = await api(`/api/unity/integrate/${encodeURIComponent(assetId)}?verify=${verify}`, { method: "POST" });
  out.textContent = JSON.stringify(res, null, 2);
  loadUnityStatus();
};

window.cancelJobUI = async function (jobId) {
  await api(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST" });
  loadOpsTabs();
};

window.loadOpsTabs = async function () {
  const [jobs, errs, logs] = await Promise.all([api("/api/jobs?limit=40"), api("/api/errors"), api("/api/logs?lines=80")]);
  document.getElementById("jobs-table-wrap").innerHTML = `<table>
    <thead><tr><th>Job ID</th><th>Type</th><th>Status</th><th>Asset ID</th><th>Created</th><th>Action</th></tr></thead>
    <tbody>${jobs.jobs.map((j) => `<tr><td><code>${esc(j.job_id)}</code></td><td>${esc(j.job_type)}</td><td><span class="badge ${j.status === "SUCCEEDED" ? "ok" : j.status === "FAILED" ? "err" : "warn"}">${esc(j.status)}</span></td><td>${esc(j.payload_json?.asset_id || "-")}</td><td>${esc(j.created_at)}</td><td>${j.status === "QUEUED" ? `<button class="btn danger" style="padding:2px 7px;font-size:11px" onclick="cancelJobUI('${esc(j.job_id)}')">Cancel</button>` : "-"}</td></tr>`).join("")}</tbody></table>`;
  document.getElementById("errors-pre").textContent = JSON.stringify(errs, null, 2);
  document.getElementById("logs-pre").textContent = logs.lines.join("\n") || "No log entries yet.";
};

window.loadStorageAndBackups = async function () {
  const [st, bk] = await Promise.all([api("/api/storage"), api("/api/backups")]);
  document.getElementById("storage-box").innerHTML = `<div class="kv-list">` +
    `<div class="kv-row"><span class="kv-k">Vault Free Space</span><span>${st.disk_free_gb} / ${st.disk_total_gb} GB</span></div>` +
    Object.entries(st.folders).map(([k, v]) => `<div class="kv-row"><span class="kv-k">${esc(k)}/</span><span>${v.mb} MB (${v.file_count} files)</span></div>`).join("") +
    `</div>`;
  document.getElementById("backups-list").innerHTML = bk.snapshots.map((s) => `
    <div class="asset-item">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <strong>${esc(s.name)}</strong>
        <div><button class="btn" onclick="verifyBackup('${esc(s.name)}')">Verify</button> <button class="btn danger" onclick="restoreBackup('${esc(s.name)}')">Restore</button></div>
      </div>
      <div class="muted" style="font-size:11px;margin-top:4px">Label: ${esc(s.label)} | Files: ${s.file_count ?? "?"}</div>
    </div>`).join("") || `<div class="muted">No backup snapshots yet.</div>`;
};

window.cleanStaging = async () => { document.getElementById("staging-out").textContent = JSON.stringify(await api("/api/storage/clean-staging", { method: "POST" }), null, 2); loadStorageAndBackups(); };
window.auditVault = async () => { document.getElementById("staging-out").textContent = JSON.stringify(await api("/api/storage/audit", { method: "POST" }), null, 2); };
window.reindexVault = async () => { document.getElementById("staging-out").textContent = JSON.stringify(await api("/api/storage/reindex", { method: "POST" }), null, 2); loadHealthAndHome(); };
window.exportGithubCatalog = async () => { const r = await api("/api/catalog/export", { method: "POST" }); const el = document.getElementById("catalog-export-msg"); if (el) el.textContent = `Exported ${r.asset_count} asset(s) into docs/.`; };
window.createBackup = async () => { await api(`/api/backups?label=${encodeURIComponent(document.getElementById("bk-label").value.trim() || "dashboard")}`, { method: "POST" }); loadStorageAndBackups(); };
window.verifyBackup = async (n) => { const r = await api("/api/backups/verify", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ snapshot_name: n }) }); alert(`Verified: ${r.verified}`); };
window.restoreBackup = async (n) => { if (confirm(`Restore DB from ${n}?`)) { await api("/api/backups/restore", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ snapshot_name: n }) }); loadHealthAndHome(); } };

window.loadConfigAndAI = async function () {
  const [ai, cfg] = await Promise.all([api("/api/ai/backends"), api("/api/config")]);
  document.getElementById("ai-backends-box").innerHTML =
    `<div class="kv-row"><span class="kv-k">HF ZeroGPU Quota Left</span><span>${ai.hf_zerogpu_remaining_sec} / ${ai.hf_zerogpu_daily_limit_sec} s</span></div>` +
    `<div class="kv-row"><span class="kv-k">HF Token (Vault-Only)</span><span class="badge ${ai.hf_token_configured ? "ok" : "warn"}">${ai.hf_token_configured ? "Configured" : "Not Set"}</span></div>`;
  document.getElementById("cfg-readonly").innerHTML = [["Vault Root", cfg.vault_root], ["Allow Paid APIs", String(cfg.generation.allow_paid_apis)]].map(([k, v]) => `<div class="kv-row"><span class="kv-k">${esc(k)}</span><span>${esc(v)}</span></div>`).join("");
  document.getElementById("cfg-log-level").value = cfg.log_level;
  document.getElementById("cfg-hf-quota").value = cfg.generation.hf_zerogpu_daily_limit_sec;
  document.getElementById("cfg-max-snaps").value = cfg.backup.max_snapshots_to_keep;
  document.getElementById("cfg-offline-fallback").checked = cfg.generation.prefer_offline_fallback;
};

document.getElementById("cfg-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  await api("/api/config", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      log_level: document.getElementById("cfg-log-level").value,
      hf_zerogpu_daily_limit_sec: Number(document.getElementById("cfg-hf-quota").value),
      max_snapshots_to_keep: Number(document.getElementById("cfg-max-snaps").value),
      prefer_offline_fallback: document.getElementById("cfg-offline-fallback").checked,
    }),
  });
  document.getElementById("cfg-save-msg").textContent = "Configuration saved.";
});

window.saveHfToken = async function (clear = false) {
  const inp = document.getElementById("hf-token-input");
  const msg = document.getElementById("hf-token-msg");
  const res = await api("/api/ai/hf-token", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ hf_token: clear ? "" : (inp?.value || "").trim() }) });
  if (clear && inp) inp.value = "";
  if (msg) msg.textContent = res.hf_token_configured ? "HF token saved safely inside Vault." : "HF token cleared.";
  loadConfigAndAI();
};

const stageWrap = document.getElementById("studio-stage-wrap");
if (stageWrap) {
  stageWrap.addEventListener("dragover", (e) => { e.preventDefault(); document.getElementById("studio-3d-stage")?.classList.add("drag-over"); });
  stageWrap.addEventListener("dragleave", () => document.getElementById("studio-3d-stage")?.classList.remove("drag-over"));
  stageWrap.addEventListener("drop", (e) => {
    e.preventDefault();
    document.getElementById("studio-3d-stage")?.classList.remove("drag-over");
    const dropped = Array.from(e.dataTransfer?.files || []);
    if (!dropped.length) return;
    const modelFiles = dropped.filter((f) => /\.(glb|gltf|obj|fbx)$/i.test(f.name));
    const imgFiles = dropped.filter((f) => /\.(png|jpe?g|webp)$/i.test(f.name));
    if (modelFiles.length && document.getElementById("f-ext-model")) {
      const dt = new DataTransfer(); dt.items.add(modelFiles[0]);
      document.getElementById("f-ext-model").files = dt.files;
      setStudioMode("external");
    }
    if (imgFiles.length && document.getElementById("f-images")) {
      const dt = new DataTransfer(); imgFiles.slice(0, 4).forEach((f) => dt.items.add(f));
      document.getElementById("f-images").files = dt.files;
      if (!modelFiles.length) setStudioMode("hf");
    }
    updateStudioEngineAdvice();
    const out = document.getElementById("analyze-output");
    if (out) out.textContent = `Loaded ${dropped.length} dropped file(s) into Factory.`;
  });
}

window.refreshAll = async function () {
  await Promise.all([loadHealthAndHome(), loadStudioData()]);
};

refreshAll();
updateStudioEngineAdvice();
