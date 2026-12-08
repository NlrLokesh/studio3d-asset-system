# MASTER ARCHITECTURE — Studio3D Unified AI 3D Platform (`v3.0 Blueprint`)

> **Phase 0 Status:** Architecture & Discovery Complete (`Gate G0`) — **Pending Founder Approval (`Gate G1`) before implementation.**
> **Scope:** Unites **Mode A (Private Internal Studio)**, **Mode B (Public Customer SaaS & Marketplace)**, **Central 3D Asset Library**, **Engines / Plan / Quota Intelligence**, and the **Live Evidence-Verified Project Control Center**.

---

## 1. Dual-Environment Vision (Shared Engine, Strict Isolation)

```text
+----------------------------------------------------------------------------------------+
|                        MODULAR FRONTEND (Clean 4-Hub + System Drawer)                  |
|                                                                                        |
|  1. WORKSPACE (Create)      2. ASSET VAULT        3. ENGINES & PLANS   4. CONTROL CTR  |
|  - Tripo-style 3D Stage     - Search/ID/Tags      - Engine Advisor     - 14 Modules    |
|  - Drop Photo / GLB         - Versions v001..N    - External Links     - Phases 1-8    |
|  - Engine Advisor Pill      - Where-Used & Reuse  - Plan Quotas        - Auto Verify   |
|  - Quick Blender/Unity      - Collections & Favs  - Reset Timers       - Audit Logs    |
|                                                                                        |
|  [System Drawer]: Unity Bridge | Backups/Checksums | Vault HF/API Token Setup | Guide  |
+-------------------------------------------+--------------------------------------------+
                                            | HTTPS / REST + Signed URLs
                                            v
+----------------------------------------------------------------------------------------+
|                        MODULAR FASTAPI BACKEND (Portability-First)                     |
|                                                                                        |
|  +------------------+   +--------------------+   +----------------------------------+  |
|  | Auth & RLS Guard |   | AI Router + Plans  |   | Central Asset Library Service    |  |
|  | - Internal Admin |   | - Adapter Interface|   | - UUID + AST/PRJ/JOB/VER/... IDs |  |
|  | - Public Tenant  |   | - Quota/Reset Clock|   | - Immutable Versions & Lineage   |  |
|  | - RBAC Middleware|   | - Spend Guardrails |   | - SHA-256 Deduplicated Blobs     |  |
|  +--------+---------+   +---------+----------+   +----------------+-----------------+  |
|           |                       |                               |                    |
|  +--------v---------+   +---------v----------+   +----------------v-----------------+  |
|  | Credit Ledger    |   | Durable Job Queue  |   | Project Control Center & Verifier|  |
|  | - HOLD -> SETTLE |   | - Lease/Heartbeat  |   | - Runs pytest / QA / HTTP / Vault|  |
|  | - Auto Refund    |   | - Retry & DLQ      |   | - Updates Task Evidence History  |  |
|  +------------------+   +--------------------+   +----------------------------------+  |
+-------+-------------------------+-------------------------------+----------------------+
        |                         |                               |
        v                         v                               v
+----------------+      +--------------------+          +-------------------+
| SQLite (Local) |      | Worker Containers  |          | StorageAdapter    |
|       or       |      | - Cloud AI Clients |          | - Local D:\ Vault |
| PostgreSQL +   |      | - Blender 5.3 QA   |          | - Cloudflare R2   |
| Supabase Auth  |      |   (--disable-auto) |          | - Supabase Bucket |
+----------------+      +--------------------+          +-------------------+
```

### Tenant & Access Separation Rules
- **Mode A (`INTERNAL_STUDIO`):** Sees internal Vault assets (`VEH`, `BLD`, `ENV`, `PROP`, `CHAR`, `ANIM`), Blender/Unity integration workflows, Project Control Center (all 14 modules), and ₹0 free-first defaults.
- **Mode B (`PUBLIC_SAAS`):** Isolated strictly per `tenant_id` / `owner_user_id` via PostgreSQL Row-Level Security (RLS) and server-side RBAC. Public customers **never** see internal studio assets, internal `D:\` paths, API keys, admin cost reports, or the internal Project Control Center.

---

## 2. Clean 4-Hub UI Simplification (Zero Clutter, Actionable Only)

Currently the local Studio exposes 8 top tabs (`src/studio3d/web/static/index.html`). To keep the Studio ultra-simple and sorted as features expand across Phases 1–8:

1. **`1. Workspace (Create & Stage)`**
   - **Left Intake Card:** Minimal fields (Name, Category/Preset, Prompt or Drag-and-Drop Multi-View Photos / External `.glb`). Includes a 1-click **"Engine Advice"** strip recommending the single cleanest workflow before running.
   - **Center Viewport Stage:** Tripo-style `350px+` Three.js WebGL stage (`Textured`, `Clay`, `Wireframe`, `Auto-Spin`, `Grid`, `Reset View`) with polygon count and real-world dimensions HUD.
   - **Right Context Strip:** Version switcher, 4 turnaround thumbnails, missing-view assumption disclosure, and 1-click **Blender / Unity Export**.
2. **`2. Asset Vault (Library, Reuse & Compare)`**
   - Full-text + unique-ID search, category/tag/license filters, **Favorites & Collections**, **Where-Used Projects**, **Dependencies (`REF`, `TEX`, `MAT`)**, immutable version lineage (`v001 -> v002 -> rollback`), and side-by-side Model/Stats Comparator.
3. **`3. Engines, Plans & Quotas (Best Output Advisor + Timers)`**
   - **Recommended External & Internal Engines Directory:** Sorted cards listing exact best uses (`Vehicles` vs `Characters/Animals` vs `CC0 Props`), direct official links (e.g., `microsoft/TRELLIS.2` web UI for manual external upload, `trellis-community/TRELLIS`, `Hunyuan3D-2mv`, `Poly Haven`, `Meshy`, `Tripo`), licensing rules, and input tips.
   - **Active Plan, Quota & Countdown Panel:** Shows every connected free/paid provider plan, credits or GPU seconds left, **live ticking Quota Reset Countdown (`HH:MM:SS`)**, **Plan Expiry / Billing Renewal Date**, estimated remaining assets, and `allow_paid_apis` spend lock toggle.
4. **`4. Project Control Center`** *(Internal / Admin Only)*
   - All **14 modules** powered live by SQLite/PostgreSQL roadmap tables + automated verifier runner (Phases 1–8, dual bars for `Implemented %` vs `Verified Complete %`, evidence inspection, blocker history, auto-discovered tasks, and `G0`–`G8` Gate Lock controls).
5. **`⚙ System & Ops Drawer`** *(Secondary Modal/Drawer)*
   - Tucks away `Unity 6 Project Bridge`, `Vault Checksum Audit & Backups`, `API Token Setup (Vault-Only)`, and `Setup Guide` so everyday 3D creation stays distraction-free.

---

## 3. Replaceable Adapter Architecture

1. **`AI3DProviderAdapter`** (`src/studio3d/generation/backends.py` pattern -> cloud-ready interface)
   - Methods: `health_check()`, `quote_cost(request)`, `submit_job(request)`, `poll_or_handle_webhook(external_job_id)`, `fetch_artifacts(external_job_id, dest_dir)`, `get_quota_status()`.
   - Adapters: `HFZeroGPUAdapter`, `ExternalImportAdapter`, `BlenderParametricAdapter`, `PolyHavenCC0Adapter`, and future `MeshyV2Adapter`, `TripoV3Adapter`, `SelfHostedGPUWorkerAdapter` (`Modal` / `RunPod`).
2. **`StorageAdapter`**
   - Methods: `put_blob(sha256, bytes_or_path)`, `exists_blob(sha256)`, `create_signed_download_url(storage_key, ttl_sec, download_filename)`, `delete_blob_if_unreferenced(storage_key)`.
   - Backends: `LocalVaultStorage` (`D:\3DAssetVault`), `CloudflareR2Storage` (recommended S3-compatible zero-egress cloud default), `SupabaseBucketStorage`.
3. **`QueueBrokerAdapter`**
   - Local Phase 1–2: Durable SQLite job lease table (`jobs` + heartbeat).
   - Cloud Phase 3+: PostgreSQL `SKIP LOCKED` / PGMQ or Redis-backed worker queue (`ARQ` / `Celery`) supporting 1–10 minute jobs cleanly without HTTP timeouts.

---

## 4. End-to-End Hybrid Generation & Verification Flow

```text
User Input (Text / Single Photo / 4 Views / External GLB)
   |
   +--> [1] Pre-Flight Analyzer & Engine Advisor
   |       - Checks image resolutions, detects turnaround sheet, discloses missing views
   |       - Looks up CC0 / Wikipedia dimensions (optional free compare)
   |       - Checks Plan Quota & Spend Caps (Atomic Credit HOLD if paid public SaaS)
   |
   +--> [2] AI Provider Dispatch (Provider-Independent)
   |       - Immediately downloads resulting raw GLB/OBJ + textures into our Storage
   |       - Never leaves expiring external URLs as canonical records
   |
   +--> [3] Headless Blender 5.3 Refinement & Optimization
   |       - Sandboxed import (--disable-autoexec) -> scale & ground (min_z = 0)
   |       - Quadriflow retopo if raw/untextured -> UV check -> Cycles PBR / URP MaskMap bake
   |       - Generate LOD0/LOD1/LOD2, convex collision proxy, 4 turnaround PNG renders
   |
   +--> [4] Automated QA & License Stamping
   |       - Verifies poly budgets, material caps, texture POT dimensions, zero-grounding
   |       - Records license_spdx, commercial_ok, attribution_required on Version VER-*
   |
   +--> [5] Commit Immutable Version + Audit Checksums + Settle/Refund Credits
           - Ready in 3D Stage (Textured / Clay / Wireframe) & Asset Vault
```

---

## 5. Planned Verification Strategy Per Layer
Every phase carries automated checks wired into the **Project Control Center Verifier**:
- Backend API & Auth contracts via `FastAPI TestClient` / `httpx`
- SQLite & PostgreSQL integrity + SHA-256 tamper & deduplication checks
- Headless Blender QA tests validating real `.glb`/`.fbx` outputs against poly/material/texture budgets
- Mobile & Desktop 3D viewer checks (GLB payload limits, `importmap` resolution, zero console errors)
- Financial & security negative tests (credit double-spend concurrency, forged HMAC webhook rejection, cross-tenant RLS denial).
