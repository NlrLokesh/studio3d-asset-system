# PROJECT CONTEXT — Studio3D Unified Ecosystem (`v3.0 Phase 0 Baseline`)

> **Platform Name:** Studio3D Unified AI 3D Platform & Central Asset Ecosystem  
> **Operating Modes:** **Mode A** (`Private Internal Studio` — Local & Unity `NelloreExpress`) + **Mode B** (`Public Customer SaaS & Creator Marketplace` — Target Evolution)  
> **Current Governance Gate:** **`G0` Discovery & Architecture Audit Complete (`2026-12-08`)** — Awaiting Founder **`G1`** Approval before v3 implementation.

---

## 1. Mission & Connected Master Vision

Unite our working internal 3D production studio (`D:\3DAssetVault` + Blender `5.3.0` + Unity `6000.3.29f1` + `hf_zerogpu` + Quadriflow) with a clean, scalable, security-hardened **dual-environment platform**:
1. **Mode A — Private Internal Production Studio:** Produce game-ready 3D vehicles, animals, characters, buildings, roads, trees, and props with ₹0 free-first defaults, multi-view reconstruction, Blender QA, Unity URP integration, and clean Tripo-style viewport inspection.
2. **Mode B — Public Customer Platform & Creator Marketplace:** Public auth/RLS multi-tenancy, Text/Image/Multi-Image-to-3D, Tripo-style mobile-friendly R3F viewer, atomic credit ledger, subscriptions, marketplace checkout, and future custom GPU AI models.
3. **Central 3D Asset Library & Identity System:** Permanent `UUID` + readable IDs (`AST`, `PRJ`, `JOB`, `VER`, `REF`, `TEX`, `MAT`, `COL`, `EXP`), deduplicated physical storage, immutable versions, Where-Used project reuse, and commercial licensing tracking.
4. **Live Project Control Center & Engine/Plan Intelligence Hub:** Automated evidence-backed progress tracking across Phases 1–8 (`Implemented` vs `Verified Complete` — zero fake checkmarks!) + sorted Engine Output Advisor & live Quota/Reset Countdown Timers.

---

## 2. Verified Workstation & Tool Environment (`2026-12-08`)

| Component | Verified Value | Practical Impact |
| :--- | :--- | :--- |
| **CPU** | `12th Gen Intel(R) Core(TM) i5-1235U` (`10` cores / `12` logical processors) | Good for FastAPI, SQLite, Blender CPU automation (`max 1` heavy job at a time) |
| **RAM** | `15.68 GB` | Restrict concurrent Blender bakes + Unity Editor; cap local Cycles bakes `<= 1024 px` |
| **GPU** | `Intel(R) Iris(R) Xe Graphics` *(no NVIDIA CUDA)* | **Blocks local CUDA neural 3D inference** — AI routes via Free Cloud Spaces / APIs / Future Cloud GPUs |
| **OS Disk (`C:\`)** | **`20.55 GB free`** / `241.49 GB` used (OneDrive synced) | Keep lightweight code/docs only on `C:\` |
| **Vault Disk (`D:\`)** | **`189.71 GB free`** / `23.29 GB` used | Permanent home of `D:\3DAssetVault` (`13` asset versions, `244` files verified healthy) & `D:\NelloreGame` |
| **Blender** | `5.3.0` (`C:\Program Files\Blender Foundation\Blender 5.3\blender.exe`) | Headless `--background` pipeline, Cycles bake, Quadriflow retopo, GLB/FBX export |
| **Unity** | `6000.3.29f1` (`D:\Unity\Editors\6000.3.29f1\Editor\Unity.exe`) | Active URP target (`D:\NelloreGame`); protected by isolated staging under `Assets/_Project/Studio3D_Imported/` |
| **Python / Node / Git** | Python `3.10.7` (`.venv`), Node `v24.19.0`, `npm 11.17.0`, Git `2.55.0.windows.5` | Supports both FastAPI backend tests and React/TypeScript SaaS builds |

---

## 3. Verified Pre-Gate Baseline Summary (`2026-12-08`)
- **Offline, Blender & Unity Integration Suites (`task-1657`):** **`44 passed in 354.11s`** (`0` failed, `0` skipped) across `test_asset_library.py`, `test_blender_engine.py`, `test_expansion_and_reliability.py`, `test_foundation.py`, `test_generation_router.py`, `test_motorcycle_e2e.py`, and `test_unity_integration.py`.
- **Dashboard & Static Catalog Suites (`task-1571`, zero code changes since):** **`3 passed in 35.66s`** (`test_dashboard.py`, `test_static_catalog.py`).
- **Vault Integrity Audit (`studio3d vault audit`):** `healthy: true`, `db_integrity_ok: true`, `versions_checked: 13`, `files_verified: 244`, zero corrupt/missing/unindexed files.
- **Note on Existing Automated Chrome Inspection:** Chrome remote debugging (`DevToolsActivePort`) was unavailable for headless Chrome DevTools driving; JS syntax (`node --check`) and live HTTP route/importmap/GLB probes succeeded (`200 OK`).

---

## 4. Phase 0 Architecture Documentation Suite
- [MASTER-ARCHITECTURE.md](MASTER-ARCHITECTURE.md) — Dual-mode platform, Clean 4-Hub UI simplification, Replaceable Adapters
- [DATABASE-DESIGN.md](DATABASE-DESIGN.md) — Portable SQLite/Postgres schema + RLS + Vault Identity + Control Center + Engine Quotas
- [AI-PROVIDER-RESEARCH.md](AI-PROVIDER-RESEARCH.md) — Verified official Meshy v2, Tripo v3, HF ZeroGPU, TRELLIS & Hunyuan3D-2 licenses
- [INFRASTRUCTURE-PLAN.md](INFRASTRUCTURE-PLAN.md) — Hardware bounds, Cloudflare R2 vs Supabase Storage, Fly/Cloud Run/Railway, Modal/RunPod GPUs
- [SECURITY-PLAN.md](SECURITY-PLAN.md) — Threat model, Tenant isolation, Atomic Credit Ledger, Webhook HMAC, Blender `--disable-autoexec`
- [COST-ESTIMATION.md](COST-ESTIMATION.md) — `₹0` baseline vs API/Cloud GPU/Egress scaling math
- [TECHNICAL-DECISIONS.md](TECHNICAL-DECISIONS.md) — Architectural Decision Records (`ADR-001`..`ADR-008`)
- [BLENDER-3D-QA-PIPELINE.md](BLENDER-3D-QA-PIPELINE.md) — Existing Blender `5.3.0` + Android budgets + Phase 2 gaps
- [DEVELOPMENT-ROADMAP.md](DEVELOPMENT-ROADMAP.md) — Honest Phase 1–8 Audit Classification, Control Center Matrix & Approval Gates (`G0`–`G8`)
