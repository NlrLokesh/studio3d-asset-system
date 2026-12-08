# INFRASTRUCTURE PLAN — Local Dev Laptop, Storage, Workers & Cloud GPU Scaling

> **Phase 0 Verified Hardware Audit (`2026-12-08`):** Direct Win32/PSDrive/Tool verification run cleanly on this workstation.

---

## 1. Verified Development Machine Capabilities & Practical Limits

| Resource | Verified Observation (`2026-12-08`) | Practical Development Impact |
| :--- | :--- | :--- |
| **CPU** | `12th Gen Intel(R) Core(TM) i5-1235U` (`10` cores / `12` logical processors) | Handles FastAPI, SQLite/FTS5, Blender CPU baking & Quadriflow cleanly; too slow for large local diffusion inference. |
| **RAM** | `15.68 GB` total | Running Blender (`~2–4 GB`) + Unity Editor (`~4–6 GB`) + Chrome + IDE concurrently hits pressure cleanly if >2 Blender processes launch simultaneously -> **cap local worker concurrency to `1`**, cap local Cycles bakes at `512–1024 px`. |
| **GPU** | `Intel(R) Iris(R) Xe Graphics` (**Zero NVIDIA CUDA**) | **Hard Blocker:** Local CUDA AI 3D generators (`TRELLIS.2`, `Hunyuan3D-2`, `InstantMesh` GPU, `Meshroom` CUDA MVS) **cannot** run locally on GPU. Inference must route via Cloud APIs or external GPU workers. |
| **OS Drive (`C:\`)** | **`20.55 GB free`** / `241.49 GB` used (inside OneDrive workspace) | Never store bulky `.blend`, raw textures, `node_modules` bloat, or SQLite DBs on `C:\` -> code/docs only! |
| **Vault Drive (`D:\`)** | **`189.71 GB free`** / `23.29 GB` used (`D:\3DAssetVault` & `D:\NelloreGame` present) | Ample fast storage outside OneDrive sync overhead for permanent Studio Vault and Unity integration tests. |
| **Installed Tools** | Python `3.10.7` (`.venv`), Blender `5.3.0`, Unity `6000.3.29f1` (`D:\Unity\...`), Git `2.55.0.windows.5`, Node `v24.19.0`, `npm 11.17.0` | Full stack ready immediately for both FastAPI/Blender backend and React/TypeScript frontend builds! |

---

## 2. Cloud Storage Evaluation — Supabase Storage vs Cloudflare R2 *(Critical Decision)*

For a 3D platform serving `.glb` files (`2–25 MB`), `.fbx` exports, and PNG PBR textures, **egress bandwidth dominates bills**:

| Metric | Supabase Storage (`Free`) | Supabase Storage (`Pro $25/mo`) | Cloudflare R2 (`Free Tier`) | Cloudflare R2 (`PayGo`) |
| :--- | :--- | :--- | :--- | :--- |
| **Included Storage** | `1 GB` | `100 GB` | **`10 GB`** | `$0.015 / GB-mo` |
| **Included Egress** | `5 GB` uncached + `5 GB` cached | `250 GB` pooled (`$0.09/GB` overage) | **UNLIMITED (`$0`)** | **UNLIMITED (`$0`)** |
| **Inactivity Risk** | Free DB/Project pauses after 7 days inactivity | Always-on | Never auto-pauses | Always-on |
| **API Compatibility** | Custom REST / S3 beta | Custom REST / S3 | Standard **S3 API (`boto3`)** | Standard **S3 API (`boto3`)** |

**Architectural Recommendation:**
- Use **Local Vault Storage (`D:\3DAssetVault`)** for **Mode A (Internal Studio)**.
- Build an abstract `StorageAdapter` from Day 1, and use **Cloudflare R2** for **Mode B (Public Customer SaaS)** binary blobs (`GLB`, `FBX`, `PNG`, `ZIP`) while keeping **Supabase strictly for PostgreSQL + Auth + RLS**! Saving `$0.09/GB` on 3D viewer previews stops a viral 3D catalog from triggering runaway egress bills.

---

## 3. Compute, Background Worker & Cloud GPU Options

### A. Backend API + Durable Job Workers *(1–10 Minute Blender & AI Tasks)*
Standard serverless functions / FastAPI `BackgroundTasks` lose running 3D jobs on deploy or hit request timeouts. Verified hosting tradeoffs:

| Option | Operational Profile | Free / Base Cost (Verified Docs) | Suitability for FastAPI + Blender Worker |
| :--- | :--- | :--- | :--- |
| **Google Cloud Run + Cloud Run Jobs** | Scales to zero (`ms` billing); HTTP timeout max 60m; event/Job triggered | `180k` vCPU-s + `360k` GiB-s + `2M` req/mo free tier | Great `₹0` launch tier for API, though heavy Blender Docker cold starts need tuning & Cloud Tasks/Jobs wiring. |
| **Fly.io Machines** | Micro-VMs; native `auto-stop` / `auto-start` on queue trigger; CLI (`fly.toml`) | ~$2.19/mo (256MB) to ~$6.69/mo (1GB RAM) per machine | Best pay-per-second worker topology: Blender worker sleeps at `$0` compute when empty, wakes on job! |
| **Railway** | Always-on containers via Git/UI | Hobby `$5/mo` -> `$15–$30+/mo` with worker | Simplest 2-service setup (API + always-on worker), slightly higher idle baseline cost. |

### B. Future Self-Hosted AI 3D Inference GPUs (Phase 3 / Phase 6 — Scale-to-Zero)
Verified per-second serverless GPU benchmarks (`2025/2026` docs):
- **Modal (Python `@app.function` scale-to-zero):** NVIDIA **L4 (24 GB)** `~$0.80/hr`, **A10 (24 GB)** `~$1.10/hr`, **A100 (40–80 GB)** `~$2.10–$2.69/hr` (+ small CPU/RAM charge).
- **RunPod Serverless (Docker containers scale-to-zero):** NVIDIA **L4 / 24GB class** `~$0.75/hr`, **A100 (80 GB) flex** `~$2.72/hr` (dedicated pods cheaper `~$1.59+/hr`).
- **Strategy:** Keep inference scale-to-zero (`L4 24GB` handles `TRELLIS`/`Hunyuan3D-2` neatly without paying idle GPU rent).

---

## 4. Phased Topology Evolution (Zero Premature Microservices)
1. **Stage 1 (Current Local Studio v0.9 -> v1.x Control Center):** FastAPI + SQLite WAL + `D:\3DAssetVault` + Blender `5.3.0` local subprocess + Free HF ZeroGPU.
2. **Stage 2 (Cloud SaaS Pilot / Gates `G4`–`G6`):** Modular FastAPI API + Supabase PostgreSQL/Auth (RLS) + Cloudflare R2 signed URLs + Fly.io / Cloud Run container running Blender worker + AI Adapters.
3. **Stage 3 (Scale & Own AI):** Dedicated Modal/RunPod serverless GPU containers behind the exact same `AI3DProviderAdapter` contract.
