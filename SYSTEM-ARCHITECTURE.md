# SYSTEM ARCHITECTURE

> **Status:** Proposed for **Gate G1 Approval** (Phase 1)  
> **Primary Pattern:** Local Modular Monolith + Headless Blender Worker + Pluggable Free AI Backends + Immutable `D:\3DAssetVault`

---

## 1. Architectural Recommendation & Rationale

### Recommended Primary Architecture
A **Python-orchestrated Modular Monolith** running in an isolated `.venv` (Python 3.10.7), communicating with:
1. **SQLite (WAL + FTS5)** + JSON sidecar manifests for ACID indexing, full-text search, and portable backups.
2. **Immutable Filesystem Vault** on **`D:\3DAssetVault`** (`189.73 GB` free, outside OneDrive).
3. **Blender 5.3.0 Headless Worker** (`blender.exe --background --python ...`) for all 3D geometry, procedural/parametric modelling, part separation, UV unwrapping, Cycles/Principled PBR baking, LODs, colliders, thumbnails, and FBX/GLB export.
4. **Pluggable Generation Backends** prioritizing free/offline reliability first and free cloud AI second.
5. **Unity 6 Bridge** (Phase 7) producing Unity-ready FBX/texture packages matching `NelloreExpress` URP conventions.

### Why Modular Monolith (Instead of Microservices or Heavy Local AI Frameworks)
- **Hardware Fit:** 16 GB RAM and Intel Iris Xe cannot sustain Docker/Kubernetes, multiple microservice runtimes, or PyTorch CUDA inference servers.
- **Zero-Cost Reliability:** If cloud free tiers hit daily limits (e.g., Hugging Face ZeroGPU's 5-minute/day limit), the local Blender parametric/procedural engine and external `.glb` import path keep production 100% functional at ₹0.
- **Maintainability:** Clear Python package boundaries inside one repo allow seamless progression from CLI (Phase 2–6) to a local web dashboard (Phase 8) using the exact same service layer.

---

## 2. System Context & Pipeline Diagram

```mermaid
flowchart TD
    U["Founder / Operator (CLI & Phase 8 Dashboard)"] --> IN["Intake & Analysis Module"]
    IN -->|"Images / Text / Specs"| RT["Generation Method Router"]

    subgraph GEN["Pluggable Generation Backends (Free-First)"]
        G1["1. Blender 5.3 Parametric / Procedural Engine (Offline, Free)"]
        G2["2. External Web Space Import (.glb/.obj from TRELLIS.2 / TripoSG)"]
        G3["3. Optional HF ZeroGPU Adapter (gradio_client, <=5 min/day quota)"]
        G4["4. Optional Local CPU Fallback (TripoSR experimental)"]
    end

    RT --> G1
    RT --> G2
    RT --> G3
    RT --> G4

    G1 --> BL["Blender 5.3 Headless Production Engine"]
    G2 --> BL
    G3 --> BL
    G4 --> BL

    subgraph BPE["Blender Production Pipeline"]
        B1["Normalize Scale & Orientation (+Z Forward, +Y Up)"]
        B2["Part Separation & Wheel/Fork Pivots"]
        B3["Retopology / Decimate & Smart UV Unwrap"]
        B4["PBR Material Setup & Texture Baking (1K/512px)"]
        B5["LOD0 / LOD1 / LOD2 + Convex Colliders + Renders"]
        B1 --> B2 --> B3 --> B4 --> B5
    end

    BL --> BPE --> QA["Automated QA & Validation Gate"]
    QA -->|"Pass"| REG["Asset Registry & Version Manager"]
    QA -->|"Fail"| LOG["Job Error & QA Report"]

    subgraph VAULT["Permanent Storage (D:\\3DAssetVault)"]
        DB[("SQLite DB (WAL + FTS5)")]
        FS["Immutable Version Folders (v001, v002...) + SHA-256"]
        BK["Automated Snapshots / Backups"]
    end

    REG --> DB
    REG --> FS
    REG --> BK

    FS --> EXP["Unity 6 Export & Package Bridge"]
    EXP -->|"Sandboxed Test Scene First"| UNI["NelloreExpress (D:\\NelloreGame, Unity 6000.3.29f1 Android)"]
```

---

## 3. Technology Comparison & Evidence

### A. AI 3D Generation Options (Evaluated for ₹0 & i5-1235U / Iris Xe)
| Technology | License / Cost | Hardware Reality | Free Cloud Availability | Role in System |
| :--- | :--- | :--- | :--- | :--- |
| **Blender 5.3 Procedural / Parametric Templates** | GPL / Output owned by creator; **₹0** | Runs fast locally on i5-1235U CPU | Always available offline | **Primary reliable backbone** for vehicles, roads, buildings, props & wheel/fork rigs |
| **Microsoft TRELLIS / TRELLIS.2 (4B)** | **MIT** (free commercial; check aux model cards like DINOv3) | Needs **16–24 GB+ VRAM** (impossible locally) | Official HF Space (`microsoft/TRELLIS.2`); ZeroGPU **5 min/day** free authenticated | **Primary AI Image-to-3D** via manual web export or quota-aware `gradio_client` |
| **TripoSG** | **MIT** (free commercial) | Needs **8–12 GB VRAM** | HF Spaces / Colab free T4 (~15 GB VRAM) | Secondary AI shape generator |
| **InstantMesh** | **Apache-2.0** (free commercial) | Needs **8–12 GB+ VRAM** | Colab free T4 / HF Spaces | Secondary multi-view reconstruction |
| **TripoSR** | **MIT** (free commercial) | ~4.2–6 GB VRAM; **runs on CPU slowly** | Optional local CPU or HF Space | Offline experimental fallback only (lower fidelity, fused mesh) |
| **Hunyuan3D 2.0 / 2.1 / 2.5** | Tencent Community (**restricted in EU, UK, South Korea**; <1M MAU) | 6–29 GB VRAM (no CPU) | Demo spaces only | Optional external import only if license jurisdiction verified |
| **FLUX.1 [schnell] / MV-Adapter** | FLUX schnell: **Apache-2.0**; MV-Adapter: **Apache-2.0** | Cloud GPU only | HF Spaces (`VAST-AI/MV-Adapter` etc.) | Text -> reference image -> multi-view -> 3D chaining |
| **Meshroom / COLMAP Photogrammetry** | Open-source | Dense MVS requires **NVIDIA CUDA** (COLMAP sparse + OpenMVS works slowly on CPU) | Local CPU sparse/OpenMVS only | Deferred / optional for matte real-world objects (poor on glossy vehicles) |

### B. Export Format & Unity 6 URP Compatibility
| Format | Unity 6 Native Support | PBR Channel Mapping | Decision |
| :--- | :--- | :--- | :--- |
| **FBX (`.fbx`)** | **Native** in Unity 6 (zero extra packages; already used in `D:\NelloreGame\Assets\_Project\Art\Vehicles\`) | Explicit URP Lit textures: Albedo (`RGBA`), Normal, **Mask Map** (`R=Metallic, G=AO, A=Smoothness`) | **Primary Unity Export Format** |
| **GLB / glTF 2.0 (`.glb`)** | Requires `glTFast` package unless pre-converted; natively supported by Blender 5.3 & web viewers | glTF Metallic-Roughness (`G=Roughness, B=Metallic`) | **Canonical Intermediate, AI Ingest & Web 3D Preview Format** |

### C. Database & Dashboard Selection
- **Database:** **SQLite 3.37.2** (built into Python 3.10.7, **FTS5 verified**) + JSON sidecar files (`asset.json`, `version.json`). Zero server overhead, atomic transactions, single-file backup.
- **Dashboard (Phase 8):** **FastAPI + lightweight local Web UI + Three.js `.glb` viewer** (`localhost`, local-only). Chosen over Tkinter/PyQt because Three.js natively renders `.glb` 3D previews cleanly without heavyweight desktop OpenGL bindings on Intel Iris Xe.

---

## 4. Module Responsibilities & Repository Layout

### Workspace Repository (`c:\Users\nello\OneDrive\Desktop\doubt anti grav`)
```text
doubt anti grav/
├── PROJECT-CONTEXT.md
├── SYSTEM-ARCHITECTURE.md
├── ASSET-LIBRARY-SPECIFICATION.md
├── DEVELOPMENT-ROADMAP.md
├── DECISION-LOG.md
├── TEST-REPORT.md
├── CHANGELOG.md
├── pyproject.toml                  # Python project & pytest config (Phase 2)
├── config/
│   └── default_config.json         # Paths (Blender, Unity, D:\3DAssetVault), budgets, quotas
├── src/
│   └── studio3d/
│       ├── __init__.py
│       ├── core/                   # Config loader, structured logging, exceptions, checksums, job runner
│       ├── registry/               # SQLite schema, migrations, FTS5 search, immutable versioning, backup
│       ├── generation/             # Router + backends (blender_parametric, external_import, hf_zerogpu, triposr_cpu)
│       ├── blender_engine/         # Subprocess driver + bpy worker scripts (vehicles, cleanup, UV, bake, LOD, QA, render)
│       ├── qa/                     # Mesh, scale, pivot, texture, Android budget validators
│       ├── unity_bridge/           # FBX + URP MaskMap packer + Unity prefab spec generator
│       ├── cli/                    # Click/Argparse commands for full Phase 2–7 headless operation
│       └── web/                    # Phase 8 FastAPI API + local dashboard UI (strictly wired to real services)
└── tests/                          # Unit, integration, Blender worker, and persistence tests
```

---

## 5. End-to-End Data Flow (Motorcycle Example: `VEH-BIKE-000001`)

1. **Intake:** User supplies 2–4 reference photos (side/front-quarter/rear-quarter) + target (`Android`, `NelloreExpress`). Job `JOB-YYYYMMDD-0001` created in SQLite.
2. **Analysis & Routing:** Intake checks available views, logs unseen surfaces (e.g., underside/exhaust side if 1 photo), and routes to **Hybrid Blender Parametric + AI Base Mesh** (or **Offline Blender Parametric Assembly** if offline/quota reached).
3. **Raw Generation:** Output saved to `D:\3DAssetVault\staging\<job_id>\raw\`.
4. **Blender 5.3 Refinement:** Headless worker normalizes scale (`~2.05m` length, wheels resting at `Y=0`, `+Z` forward), separates `Body_Frame`, `Steering_Fork_Handlebar`, `Wheel_Front`, `Wheel_Rear`, sets wheel center pivots, unwraps UVs, bakes 1024×1024 PBR maps (Albedo, Normal, Roughness/Metallic + Unity URP Mask Map), builds `LOD0`/`LOD1`/`LOD2` and convex colliders, renders 4 turnaround PNGs.
5. **QA Gate:** Automated validator verifies watertightness/manifold bounds, pivot heights, triangle counts (`LOD0 <= 8,000`), texture dimensions, and generates `qa_report.json`.
6. **Registration (`v001`):** Mints `VEH-BIKE-000001` + permanent UUIDv4, copies all artifacts to `D:\3DAssetVault\assets\VEH\VEH-BIKE-000001\v001\`, computes SHA-256 hashes, writes `asset.json` & `version.json`, commits to SQLite + FTS5.
7. **Reuse & Export:** Application can close and reopen; searching `VEH-BIKE-000001` or `"motorcycle"` retrieves `v001`, verifies checksums, and exports a Unity-ready package (`VEH-BIKE-000001.fbx` + URP textures + prefab spec) for isolated testing in `D:\NelloreGame`.

---

## 6. Cost Analysis

| Component | Software / Service | Cost (₹) | Commercial Terms |
| :--- | :--- | :---: | :--- |
| Orchestration & DB | Python 3.10.7, SQLite 3.37.2, FastAPI, pytest | ₹0 | Open-source (PSF / Public Domain / MIT) |
| 3D Production Engine | Blender 5.3.0 (`bpy`, Cycles, FBX/glTF) | ₹0 | GPL (generated 3D assets & scripts owned by user) |
| AI 3D (Primary Cloud) | Hugging Face Spaces (`TRELLIS.2`, `TripoSG`) within free ZeroGPU tier or manual web export | ₹0 | MIT model weights; free tier capped (~5 min/day ZeroGPU) |
| AI 3D (Offline) | Blender Parametric/Procedural Generator + optional CPU TripoSR | ₹0 | Open-source / MIT |
| Game Engine & Android SDK | Unity 6 (`6000.3.29f1`) + AndroidPlayer | ₹0 | Existing installed Unity Personal/Free license |
| **Total Mandatory Cost** | | **₹0** | **Zero mandatory paid subscriptions or APIs** |

---

## 7. Key Risks & Mitigations

1. **ZeroGPU Daily Limit (5 min/day) or Space Downtime:** Mitigated by keeping Blender Parametric generation + Manual `.glb` import as first-class backends so the pipeline never stalls.
2. **AI Fused Vehicle Geometry:** AI single-mesh outputs fuse wheels to fenders. Mitigated by modular Blender wheel/fork replacement or automated bounding/part-separation templates.
3. **16 GB RAM / CPU Bake Speed:** Cycles CPU baking at 2K/4K can exhaust RAM or take minutes. Mitigated by capping default Android bakes to `1024×1024` (32–64 samples with denoiser) and explicit memory cleanup between Blender jobs.
4. **C:\ Disk Exhaustion / OneDrive Locks:** Mitigated by storing `D:\3DAssetVault` strictly on `D:\` (`189.73 GB` free) with configurable paths and automated backups.
5. **Unity `NelloreExpress` Regression:** Mitigated by inspecting `VehicleController.cs` & `PF_Motorbike.prefab` in Phase 7 read-only first, then testing in an isolated Unity scene before touching main scenes.
