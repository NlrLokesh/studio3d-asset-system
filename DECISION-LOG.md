# DECISION LOG

All major architectural and tooling decisions are recorded here with context, alternatives, and approval status.

---

### ADR-001: Split Storage Between Workspace (`C:\`) and Permanent Vault (`D:\3DAssetVault`)
- **Date:** 2026-12-07
- **Status:** `APPROVED` (Gate G0)
- **Context:** `C:\` has only `24.44 GB` free and the workspace resides inside OneDrive. `D:\` has `189.73 GB` free outside OneDrive.
- **Decision:** Keep source code, configuration templates, tests, and documentation in `c:\Users\nello\OneDrive\Desktop\doubt anti grav`; store the SQLite database, `.blend` files, textures, exports, staging, and backups in `D:\3DAssetVault`.
- **Consequences:** Prevents `C:\` exhaustion and avoids OneDrive file-locking/corruption on SQLite and large binary assets.

---

### ADR-002: Free-First Hybrid AI & Procedural Generation Architecture
- **Date:** 2026-12-07
- **Status:** `APPROVED` (Gate G0)
- **Context:** Hardware is Intel i5-1235U / 16 GB RAM / Intel Iris Xe (no NVIDIA CUDA). Budget is ₹0. Heavy local AI 3D models (TRELLIS.2 24 GB VRAM, Hunyuan3D 16–29 GB VRAM, Step1X-3D 24–32 GB VRAM) cannot run locally, and free Hugging Face ZeroGPU is capped at ~5 min/day.
- **Decision:** Build a pluggable generation router with **(1) Offline Blender 5.3 Procedural/Parametric Assemblies** as the guaranteed zero-cost backbone, **(2) External Web-Space `.glb`/`.obj` Import** (e.g., manual TRELLIS.2/TripoSG exports), **(3) Optional Quota-Aware HF `gradio_client` Adapter**, and **(4) Optional Experimental CPU TripoSR**.
- **Consequences:** System never breaks when cloud quotas exhaust or internet is offline, while still leveraging state-of-the-art free AI 3D models.

---

### ADR-003: Modular Monolith Architecture in Python 3.10 + Headless Blender 5.3 Workers
- **Date:** 2026-12-07
- **Status:** `APPROVED` (Gate G1)
- **Context:** 16 GB RAM cannot afford multi-container microservices. Standalone `Python 3.10.7` and `Blender 5.3.0` (`Python 3.13.13` embedded) are already installed.
- **Decision:** Implement a single modular Python package (`studio3d`) orchestrating headless `blender.exe --background --python ...` subprocesses for all geometry, baking, LOD, collider, and render tasks.
- **Alternatives Rejected:** Microservices / Docker (too heavy, Docker not installed); pure Blender addon UI (poor database/search/web-dashboard ergonomics).

---

### ADR-004: SQLite (WAL + FTS5) + Portable JSON Sidecars for Asset Registry
- **Date:** 2026-12-07
- **Status:** `APPROVED` (Gate G1)
- **Context:** Needs fast search by ID/name/category/tags/project, ACID transactions, zero admin overhead, and long-term portability.
- **Decision:** Use Python 3.10's built-in SQLite `3.37.2` with `WAL` mode + `FTS5` virtual table, paired with per-asset/per-version JSON sidecars (`asset.json`, `version.json`, `manifest.json`) on disk.
- **Alternatives Rejected:** PostgreSQL (unnecessary background service); JSON-only flat files (slow search, poor transactional safety).

---

### ADR-005: FBX Primary Export for Unity 6 URP + GLB Canonical Intermediate
- **Date:** 2026-12-07
- **Status:** `APPROVED` (Gate G1)
- **Context:** `D:\NelloreGame` runs Unity `6000.3.29f1` with URP (`URPProjectSettings.asset`) and already uses `.fbx` files in `Assets\_Project\Art\Vehicles\`. Unity does not import `.glb` natively without third-party/extra packages (`glTFast`), and URP Lit expects Metallic-Smoothness Mask Maps (`R=Metallic, G=AO, A=Smoothness`) rather than glTF Metallic-Roughness.
- **Decision:** Store `.glb` internally for AI ingest and Phase 8 Three.js preview, and export **`.fbx` + URP-packed textures** (`Albedo`, `Normal`, `MaskMap`) as the primary Unity 6 integration output.

---

### ADR-006: Immutable Version Directories (`v001`, `v002`) with SHA-256 Checksums
- **Date:** 2026-12-07
- **Status:** `APPROVED` (Gate G1)
- **Context:** Master assets must never be silently overwritten, and corrupted/missing files must be detectable.
- **Decision:** Each committed version lives in its own `vNNN/` directory with a `manifest.json` recording SHA-256 hashes and byte sizes. Approved versions are never mutated; changes mint `v(N+1)`.

---

### ADR-007: Local FastAPI + Web/Three.js Dashboard (Deferred to Phase 8)
- **Date:** 2026-12-07
- **Status:** `APPROVED` (Gate G1)
- **Context:** Premature UI creation leads to mock buttons. A browser-based local UI with Three.js renders `.glb` previews reliably on Intel Iris Xe without Qt/OpenGL packaging issues.
- **Decision:** Build the entire core pipeline CLI-first in Phases 2–7, then expose only verified real operations through FastAPI in Phase 8.
