# CHANGELOG

All notable project milestones, architectural decisions, and phase completions are recorded in this file.

---

## [0.1.0] - 2026-12-07 — Phase 0 & Phase 1 (Discovery & Architecture)

### Added
- Completed read-only Phase 0 environment inspection and received Founder Gate **G0** approval.
- Verified local toolchain capabilities: `Blender 5.3.0` (Cycles, FBX, glTF, Quadriflow, Smart UV, Bake), `Python 3.10.7` (`SQLite 3.37.2` + `FTS5`), `Unity 6000.3.29f1` (`AndroidPlayer`), `Git 2.55.0`, `Node.js v24.19.0`.
- Authored Phase 1 foundational architecture & specification documentation:
  - `PROJECT-CONTEXT.md`
  - `SYSTEM-ARCHITECTURE.md`
  - `ASSET-LIBRARY-SPECIFICATION.md`
  - `DEVELOPMENT-ROADMAP.md`
  - `DECISION-LOG.md`
  - `TEST-REPORT.md`
  - `CHANGELOG.md`

### Decisions
- **ADR-001 (G0 Approved):** Split storage so code/docs stay in workspace and permanent asset vault lives on `D:\3DAssetVault` (`189.73 GB` free).
- **ADR-002 (G0 Approved):** Adopt a ₹0 Free-First Hybrid AI + Offline Blender Parametric generation architecture.
- **ADR-003 to ADR-007 (Pending G1):** Proposed Modular Monolith in Python 3.10 + headless Blender 5.3, SQLite WAL + FTS5 + JSON sidecars, FBX + URP MaskMap primary Unity export, immutable `vNNN` versioning, and Phase 8 FastAPI/Three.js dashboard.

---

## [0.2.0] - 2026-12-07 — Phase 2 (System Foundation)

### Added
- Created Python `3.10.7` `.venv` and installed `studio3d` (`pydantic 2.14.4`, `pillow 12.3.0`, `pytest 9.2.0`).
- Implemented core foundation under `src/studio3d/`:
  - `core/config.py`, `core/exceptions.py`, `core/models.py`, `core/logging_setup.py`, `core/checksums.py`, `core/jobs.py`
  - `registry/database.py` (SQLite WAL + FTS5 schema), `registry/storage.py` (atomic JSON + vault dirs), `registry/backup.py` (hot snapshot, SHA-256 verification, restore)
  - `cli/main.py` (`studio3d init`, `health`, `backup create/verify`, `jobs list`)
- Added `config/default_config.json`, `pyproject.toml`, `.gitignore`, and `tests/test_foundation.py` (`9/9` passing).
- Initialized permanent vault at `D:\3DAssetVault` and verified database integrity.

---

## [0.3.0] - 2026-12-07 — Phase 3 (Permanent 3D Asset Library)

### Added
- Implemented `AssetLibrary` in `src/studio3d/registry/asset_library.py`:
  - Unique ID minting (`<CATEGORY>-<SUBTYPE>-<6-DIGIT-SEQ>`) + immutable UUIDv4.
  - Immutable `v001`/`v002` version directories with SHA-256 `manifest.json`, `asset.json`, `version.json`, and `qa_report.json` sidecars.
  - Mandatory QA-pass gate before approval, audit event log, non-destructive `rollback_version`, and variation lineage (`create_variation`).
  - Full-text & structured search (`asset_id`, FTS5 `query`, `category`, `subtype`, `project`, `version`, `lifecycle_state`, `status`).
  - Checksum-verified `retrieve_asset` and safe multi-project `export_version_files`.
- Added `studio3d asset {create, commit, qa, approve, rollback, search, retrieve, export, history}` CLI commands in `src/studio3d/cli/main.py`.
- Added `tests/test_asset_library.py` (`14/14` total tests passing including multi-process save/close/reopen/search/export).

---

## [0.4.0] - 2026-12-07 — Phase 4 (Blender 5.3 Production Engine)

### Added
- Implemented Blender 5.3 headless worker scripts in `src/studio3d/blender_engine/scripts/`:
  - `common.py`: GLB/FBX/OBJ import, scale & ground normalization, mesh cleanup, decimation, Smart UV unwrap, convex colliders, Cycles CPU PBR bake (Albedo, Roughness, Normal, AO, Metallic via Emission), 4-angle EEVEE turnaround previews, Unity FBX (`-Z` forward, `Y` up) + GLB export.
  - `builders.py`: Reusable `bmesh` + Geometry Nodes parametric builders (`VEH:BIKE` commuter motorcycle with `Body_Frame`, `Steering_Fork_Handlebar`, `Wheel_Front`, `Wheel_Rear` and axle pivots; `PROP:DEFAULT`).
  - `pipeline_worker.py`: Unified headless Blender runner emitting `blender_report.json`.
- Implemented `BlenderRunner` (`src/studio3d/blender_engine/runner.py`) with `--python-exit-code 1` error surfacing, batch processing (`run_batch`), and automatic URP MaskMap packing (`src/studio3d/blender_engine/textures.py`).
- Implemented `validate_blender_output` (`src/studio3d/qa/validators.py`) enforcing Android polygon/material/texture budgets, grounding, hierarchy, pivots, and file presence.
- Fixed deterministic QA report ordering (`utc_now_iso` microsecond precision + `rowid DESC` tie-breaker).
- Added `tests/test_blender_engine.py`; full suite verified (`17/17` passing).

---

## [0.5.0] - 2026-12-07 — Phase 5 (AI 3D Generation Engine)

### Added
- Implemented `src/studio3d/generation/`:
  - `intake.py`: `AssetRequest`, `IntakeAnalysis`, image resolution inspection, single-photo hidden-surface disclosure (`is_exact_replica=False`), missing-view prompts, and method selection.
  - `backends.py`: Pluggable backends separating local and cloud execution (`BlenderParametricBackend`, `ExternalImportBackend`, quota-tracked `HuggingFaceZeroGPUBackend`, optional `LocalTripoSRBackend`).
  - `router.py`: `GenerationRouter` with automatic fallback chain and `allow_cloud` enforcement.
- Implemented `ProductionPipeline` (`src/studio3d/core/pipeline.py`) orchestrating Intake -> Generation -> Blender 5.3 -> QA -> `AssetLibrary` immutable commit.
- Added `studio3d generate {backends, analyze, produce}` CLI commands.
- Added `tests/test_generation_router.py`; full test suite verified (`22/22` passing).

---

## [0.6.0] - 2026-12-07 — Phase 6 (First Complete Asset Workflow — Motorcycle)

### Added
- Implemented `UnityPackageExporter` in `src/studio3d/unity_bridge/packager.py` and `studio3d unity package` CLI command.
- Added `tests/test_motorcycle_e2e.py` verifying all 18 production, close/reopen, retrieval, and Unity packaging steps (`23/23` tests passing).
- Executed live production run registering permanent asset **`VEH-BIKE-000001`** (`v001`, `APPROVED`) in `D:\3DAssetVault` with 18 SHA-256 verified files, exported Unity 6 URP package to `D:\3DAssetVault\exports\NelloreExpress\VEH-BIKE-000001_v001`, and created verified backup snapshot `20261206_193641_372171_phase6_bike`.

---

## [0.7.0] - 2026-12-07 — Phase 7 (`NelloreExpress` Unity Integration)

### Added
- Audited `D:\NelloreGame` vehicle architecture (`VehicleController.cs`, `VehicleSpecProfile.cs`, `TrafficVehicleAgent.cs`, `PF_Motorbike.prefab`, `VehiclePhase4Builder.cs`, `AndroidOptimizationPhase10Builder.cs`) without modifying any existing game assets or scenes.
- Implemented `UnityIntegrator` (`src/studio3d/unity_bridge/integrator.py`) and `studio3d unity integrate` CLI command.
- Created isolated Unity integration (`Assets/_Project/Studio3D_Imported/VEH-BIKE-000001/` + `Assets/_Project/Editor/Studio3D/Studio3DVehicleIntegration.cs` + `Assets/_Project/Scenes/Testing/Studio3D_VehicleSandbox.unity`).
- Verified in real Unity 6 (`6000.3.29f1`) batchmode (`Android` build target): `PF_VEH-BIKE-000001.prefab` compiled cleanly with URP Lit ASTC 6×6 textures, 3 LOD levels, unrotated wheel pivots, kinematic `Rigidbody` + `BoxCollider`, and passed 90-frame driving/steering/wheel-spin physics (`20.721m` moved, `overall_pass=true`).
- Added `tests/test_unity_integration.py`; full suite verified (`24/24` passing).

---

## [0.8.0] - 2026-12-07 — Phase 8 (Permanent Control Dashboard)

### Added
- Installed `fastapi 0.162.5`, `uvicorn 0.54.0`, `python-multipart 0.0.32`, and `httpx 0.29.0` into `.venv`.
- Implemented FastAPI control plane (`src/studio3d/web/app.py`) and browser dashboard UI (`src/studio3d/web/static/{index.html, styles.css, app.js}`) wiring all 20 required capabilities to real services, plus Three.js `.glb` preview with offline Blender turnaround PNG fallback.
- Added `studio3d dashboard --host 127.0.0.1 --port 8765` CLI command.
- Added `tests/test_dashboard.py` (`1/1` passing) alongside `24/24` core tests and verified live Uvicorn HTTP responses against `D:\3DAssetVault`.

---

## [0.9.0] - 2026-12-07 — Phase 9 (Expansion & Reliability)

### Added
- Expanded Blender 5.3 parametric/Geometry Nodes builders in `src/studio3d/blender_engine/scripts/builders.py` to support `VEH:SCOOTER`, `VEH:AUTO`, `VEH:CAR`, `VEH:BUS`, `VEH:TRUCK`, `BLD:HOUSE`, `ENV:ROAD`, `ENV:TREE`, `PROP:CHAIR`, `CHAR:NPC`, and `ANIM:WILD` alongside `VEH:BIKE` and `PROP:DEFAULT`.
- Expanded Android budgets (`vehicle`, `building`, `environment`, `prop`, `character`, `animal`) in `config/default_config.json`, `src/studio3d/qa/validators.py`, `src/studio3d/blender_engine/runner.py`, and `src/studio3d/unity_bridge/packager.py`.
- Implemented `AssetLibrary.audit_vault()` and `AssetLibrary.reindex_from_vault()` in `src/studio3d/registry/asset_library.py` for full SHA-256 vault auditing and SQLite disaster recovery from on-disk JSON sidecars.
- Added `studio3d vault {audit, reindex}` CLI commands, `/api/storage/{audit, reindex}` endpoints, and UI category/audit controls.
- Added `tests/test_expansion_and_reliability.py`; verified all **37/37** tests (`36` sandboxed + `1` dashboard E2E) and live vault audit/snapshot (`20261207_174128_827550_phase9_final`).

---

## [0.9.1] - 2026-12-07 — Visual Website, GitHub Pages Catalog & Git Repository Setup

### Added
- Implemented `export_static_catalog` (`src/studio3d/web/catalog_exporter.py`), `studio3d web export-catalog` CLI command, and `/api/catalog/export` + `/catalog/` static mount in the dashboard.
- Exported live `docs/` GitHub Pages searchable 3D asset catalog containing `VEH-BIKE-000001` (`.glb` + 4 turnaround PNGs + sanitized `catalog.json`).
- Added `Launch_Studio3D_Dashboard.bat` one-click launcher and comprehensive `README.md` with GitHub Pages publishing steps.
- Added `tests/test_static_catalog.py` (`2/2` web/catalog tests passing).
- Initialized Git repository on branch `main` with clean `.gitignore` excluding `.venv/`, `logs/`, and `.sqlite` artifacts.

---

## [0.9.2] - 2026-12-07 — Unified Studio UI, `VEH:TRAIN`, & 6-Asset Starter Fleet

### Added
- Added parametric `VEH:TRAIN` Indian Express locomotive builder (`src/studio3d/blender_engine/scripts/builders.py`) and QA hierarchy validation (`src/studio3d/qa/validators.py`).
- Upgraded local dashboard UI (`src/studio3d/web/static/{index.html, styles.css, app.js}`) into a unified **Studio (Factory + Live Results)** layout with quick category presets, automatic job polling, and built-in **Where Files Are & Guide** tab.
- Made `export_static_catalog` resilient to OneDrive folder locks (`ignore_errors=True` cleanup).
- Produced `VEH-AUTO-000001`, `VEH-CAR-000001`, `VEH-BUS-000001`, `VEH-TRAIN-000001`, and `BLD-HOUSE-000001` into `D:\3DAssetVault` (`6` approved assets, `108` SHA-256 verified files), backed up (`starter_fleet`), and exported all `6` into `docs/`.

---

## [0.9.3] - 2026-12-08 — Live Free HF ZeroGPU Adapter, Vault Cleanup & Confirmation Delete

### Added
- Added `gradio_client>=1.0.0` to `pyproject.toml` dependencies (`gradio_client 2.7.2` installed in `.venv`).
- Upgraded `HuggingFaceZeroGPUBackend` (`src/studio3d/generation/backends.py`) with `gradio_client.handle_file(...)` support, real schema-mapped calls for `trellis-community/TRELLIS` and `TencentARC/InstantMesh` (plus `microsoft/TRELLIS.2` and `VAST-AI/TripoSG`), automatic Space fallback, `.glb`-prioritized output normalization, and `HF_TOKEN` env support notice.
- Added confirmation-gated `AssetLibrary.delete_asset(asset_id, confirm=True)` (`src/studio3d/registry/asset_library.py`) and CLI `studio3d asset delete <ASSET_ID> --confirm` (`src/studio3d/cli/main.py`).
- Clarified single-view photo cropping guidance in `src/studio3d/web/static/index.html` and photo fallback/cloud notices in `src/studio3d/web/static/app.js`.
- Added unit coverage in `tests/test_generation_router.py` and `tests/test_asset_library.py`.

### Vault Maintenance
- Removed the accidental `ANIM-DOMESTIC-000001` test asset from `D:\3DAssetVault`, audited integrity (`6` approved versions, `108` verified files, `healthy: true`), refreshed `docs/` (`6` assets), and saved verified snapshot `20261207_200638_412833_post_cleanup`.

---

## [0.9.4] - 2026-12-08 — Auto Turnaround Crop, No Silent Fallbacks, Blender Import UV/Grounding Fixes & Live AI Husky

### Added
- Added `src/studio3d/generation/image_prep.py` (`prepare_reference_image`) to automatically detect uniform-backdrop multi-view turnaround sheets (cropping hero single view + stripping caption-pill strips) and build seamless edge-bled `_texproj.png` maps for untextured imports.
- Added `frogleo/Image-to-3D` runner to `HuggingFaceZeroGPUBackend.DEFAULT_SPACES` (`trellis-community/TRELLIS` -> `TencentARC/InstantMesh` -> `frogleo/Image-to-3D`) so photo-to-3D works even when ZeroGPU shared IP quota hits `0s`.
- Added `ensure_import_material` in `src/studio3d/blender_engine/scripts/common.py` so untextured `.obj`/`.glb` imports automatically receive a photo-projected or neutral PBR material.
- Added bright fallback warning banner in Studio quick-preview (`src/studio3d/web/static/app.js`) and stopped `preferred_backend="hf_zerogpu"` from silently falling back to blocky `blender_parametric` templates (`src/studio3d/generation/intake.py`).

### Fixed
- **Critical `.glb` Import UV Scramble Fix (`common.py` / `pipeline_worker.py`):** Preserved existing AI-generated UV maps on `mode == "import"` instead of overwriting them with `smart_project`, and preserved source UV bindings during Cycles proxy baking (`Studio3DBakeUV`).
- **Critical `.glb` Hierarchy Grounding & Scale Fix (`pipeline_worker.py`):** Parented top-level imported transform nodes (`obj.parent is None or obj.parent not in imported_set`) under `<ASSET>_Root` so `normalize_transform` properly scales and grounds imported `.glb` assets at `min_z_m == 0.0`.
- **Vault Fleet Updated:** Removed stray `huskey` fallbacks and produced `ANIM-DOG-000001` ("Siberian Husky Puppy", `trellis-community/TRELLIS` + Blender 5.3 cleanup, `4700` LOD0 tris, `0.65m`, `min_z=0.0`, `QA PASS`, `v001 APPROVED`).

---

## [0.9.5] - 2026-12-08 — Real-World Free Asset Comparison, Antigravity MCP Server & Classic Cruiser Bullet 350

### Added
- Implemented free real-world comparison & CC0 import engine (`src/studio3d/generation/real_world_matcher.py`) querying Poly Haven CC0 models (`api.polyhaven.com`), Wikipedia specs, ambientCG materials, Sketchfab CC0/CC-BY search, and local Vault.
- Added `/api/ai/real-world-search`, `/api/ai/import-polyhaven`, and automatic real-world reference comparison inside `/api/generate/analyze` (`src/studio3d/web/app.py`) + 1-click CC0 import controls in the Studio UI (`src/studio3d/web/static/{index.html, app.js}`).
- Implemented stdio MCP server (`src/studio3d/mcp_server.py`, `studio3d mcp` CLI command), registered `"studio3d"` in Antigravity global `mcp_config.json`, and added workspace skill `.agents/skills/studio3d-creator/SKILL.md`.
- Added `_build_classic_cruiser` (`src/studio3d/blender_engine/scripts/builders.py`) with 16 see-through spoked wheels, sculpted teardrop black-and-gold tank, 349cc finned air-cooled engine, peashooter exhaust, dual rear shocks, round DRL headlamp, and Android budgets.

### Fixed
- Fixed `_extract_file_path` in `src/studio3d/generation/backends.py` to prefer existing downloaded files (e.g. `frogleo/Image-to-3D` `.obj`) over server-relative `/static/...` URL strings.
- Upgraded `src/studio3d/generation/image_prep.py` to score all multi-row turnaround cells by chroma/contrast so colored profile/3Q panels are chosen instead of gray wireframes.
- Cleaned up `VEH-BIKE-000002..000007` test runs and rebuilt `VEH-BIKE-000002` ("Royal Enfield Bullet 350", `2.145m`, `QA PASS`, `v001 APPROVED`, `8` approved assets total in Vault and `docs/`).

---

## [0.9.6] - 2026-12-08 — Tripo-Style Studio Stage, Multi-View AI, Quadriflow Retopo & Vault HF Auth

### Added
- Implemented vault-only Hugging Face token manager (`src/studio3d/generation/hf_auth.py` with `resolve_hf_token` and `save_hf_token`) storing credentials strictly under `<vault_root>/staging/hf_token.json` so no token ever enters Git.
- Added `/api/ai/hf-token` (`HfTokenBody` in `src/studio3d/web/app.py`) and surfaced `hf_token_configured` on `/api/ai/backends`.
- Upgraded `HuggingFaceZeroGPUBackend` (`src/studio3d/generation/backends.py`) with `DEFAULT_SPACES = ("trellis-community/TRELLIS", "tencent/Hunyuan3D-2mv", "TencentARC/InstantMesh", "frogleo/Image-to-3D")` and true multi-view inference (`_run_trellis_community` via `/preprocess_images` + `multiimages`; `_run_hunyuan2mv` via `/generation_all` front/back/left/right slots).
- Added Tripo-style viewport-first 3D Studio UI (`src/studio3d/web/static/{styles.css, index.html, app.js}`) featuring the `#studio-stage-wrap` / `#studio-3d-stage` `350px` canvas (`Textured`, `Clay`, `Wireframe`, `Auto-Spin`, `Grid`, `Reset View`), drag-and-drop photo/GLB upload, and Tab 7 `#hf-token-input` (`saveHfToken()`).

### Fixed
- Added Blender 5.3 `Quadriflow` retopology (`quad_remesh_meshes` using `bpy.ops.object.quadriflow_remesh` in `src/studio3d/blender_engine/scripts/common.py`) for untextured (`0`-material) `.obj` imports in `pipeline_worker.py`, eliminating blocky silhouettes while smoothing normals.
- Added planar dissolve (`DISSOLVE`) fallback inside `decimate_to_budget` (`src/studio3d/blender_engine/scripts/common.py`) so `LOD2` reliably meets strict triangle budgets.

---

## [1.0.0] - 2026-12-08 — Unified v3 Architecture Docs, Live Project Control Center, Engine Quota Timers & Clean 4-Hub Studio

### Added
- Completed comprehensive Phase 0 (`Gate G0`) Discovery & Architecture suite (`MASTER-ARCHITECTURE.md`, `DATABASE-DESIGN.md`, `AI-PROVIDER-RESEARCH.md`, `INFRASTRUCTURE-PLAN.md`, `SECURITY-PLAN.md`, `COST-ESTIMATION.md`, `TECHNICAL-DECISIONS.md`, `BLENDER-3D-QA-PIPELINE.md`, plus updated `PROJECT-CONTEXT.md` and `DEVELOPMENT-ROADMAP.md`).
- Upgraded SQLite schema non-destructively to `SCHEMA_VERSION = 2` (`src/studio3d/registry/database.py`) adding `public_ast_id` (`AST-*`), `projects` (`PRJ-*`), `project_assets`, `collections` (`COL-*`), `collection_items`, `export_packages` (`EXP-*`), `ai_engines`, `provider_plans`, and full Project Control Center ledger tables (`roadmap_phases`, `roadmap_tasks`, `task_acceptance_criteria`, `task_dependencies`, `verification_runs`, `verification_evidence`, `task_status_history`, `founder_approvals`, `progress_snapshots`).
- Extended `AssetLibrary` (`src/studio3d/registry/asset_library.py`) with favorite toggles, non-destructive archive/restore preserving version history, multi-project reuse & `where_used()`, collections, SHA-256 duplicate lookup (`find_duplicates_by_sha256`), and `EXP-*` tracking.
- Implemented `EngineRegistryService` (`src/studio3d/generation/engine_advisor.py`) with best-engine category recommendations, official external ultra-output source links, and live quota/reset countdown timers + subscription plan management.
- Implemented `ControlCenterService` (`src/studio3d/control_center/`) seeding all `105` milestones across Phases 1–8 and Gates `G0`–`G8` with real automated capability/vault/pytest verifiers, automatic regression reopening, task discovery, and Founder Gate locking.
- Redesigned dashboard (`src/studio3d/web/app.py` + `src/studio3d/web/static/{styles.css, index.html, app.js}`) into the uncluttered **4-Hub + System Drawer UI**: `1. Studio Workspace`, `2. Asset Vault`, `3. Engines & Plans` (with live ticking countdown timers), `4. Project Control Center` (14 interactive modules + task evidence modal + Gate controls), and `System, Unity & Ops`.

---

## [1.1.0] - 2026-12-08 — Phase 2 Pro 3D Production: Mesh Repair, Rigging/Animation, PBR Inspector, Benchmarks & Hardening

### Added
- **Automated Mesh Inspection & Repair (`src/studio3d/blender_engine/scripts/common.py`):** Added `inspect_and_repair_meshes` (duplicate weld, loose vertex removal, degenerate face dissolve, boundary hole fill, outward normal recalc) reporting structured `mesh_health` telemetry to QA reports (`qa/validators.py`).
- **Procedural Armature Rigging & Cyclic Animation (`src/studio3d/blender_engine/scripts/rigging.py`):** Implemented proportional `Humanoid_Rig` (`CHAR`) and `Quadruped_Rig` (`ANIM`) skeleton generation, nearest-bone vertex weights, 24-frame `Idle_Cycle` animation keyframes, and `rigs/<asset>_rigged.glb` export persisted under Vault `rigs/` (`role="rig"`).
- **Material Catalog (`MAT-*`), PBR Channel Inspector UI & Provider Benchmarks:** Added `materials` table + `/api/materials` endpoint (`asset_library.py`), collapsible **PBR Texture Maps & UV Channel Inspector** (`#pbr-inspector-grid`) and rigged GLB download in Asset Vault (`app.js`), and live **Provider Quality & QA Benchmarks** (`EngineRegistryService.get_provider_benchmarks` + `/api/engines/benchmarks`).

### Security
- Hardened `BlenderRunner` subprocess invocation (`--disable-autoexec` alongside `--factory-startup`) and added strict upload extension allowlist + basename sanitization (`_safe_upload_name`) in `src/studio3d/web/app.py` rejecting `.blend` / script uploads cleanly (`400 Bad Request`).

---

## [1.1.1] - 2026-12-08 — ON_HOLD Future SaaS Separation & Local Studio Polish

### Added
- **Explicit `ON_HOLD` Future Task Separation (`src/studio3d/control_center/{seed_data.py, service.py}`):** Marked all `55` future Cloud/SaaS/Marketplace/Own-AI milestones (`50` across Phases 5–8 + `5` future cloud/paid tasks in Phase 3) as `ON_HOLD` (`[On Hold — Future ...]`), skipped during automated verification sweeps so they remain cleanly at `0.0%` for Founder reference while surfacing **`Local Studio Ready %`** alongside full SaaS vision %.
- **Seed Criteria Sync:** Updated `ControlCenterService.ensure_seeded()` to upsert acceptance criteria changes cleanly and retire migrated legacy criteria (`CRT-PH1-TXT-2`, `CRT-PH3-QUE-2`) from existing Vault databases.
- **Local Prompt Color Builder (`src/studio3d/blender_engine/scripts/builders.py`):** Added `_infer_prompt_color` so text prompts specifying colors (`red`, `blue`, `green`, `gold`, `yellow`, `orange`, `black`, `white`, `silver`) drive procedural PBR surface colors cleanly offline.
- **Worker Resilience, Cancellation & Confirmed Asset Delete (`core/jobs.py`, `web/app.py`, `web/static/*`):** Added startup `JobManager.recover_stale_running_jobs()`, `POST /api/jobs/{job_id}/cancel`, `DELETE /api/assets/{asset_id}?confirm=true`, and background `Full Verify` (`background: true`) with live UI status polling (`?v=0.9.9`), 1-click Subscription Preset buttons (`applyPlanPreset`), Stage quick `★/☆` Favorite & `Download GLB`, Vault `QA Report Breakdown` + confirmed delete, and Ops queued job Cancel controls.

### Fixed
- Removed two duplicate `@app.delete("/api/assets/{asset_id}")` route definitions in `src/studio3d/web/app.py` so OpenAPI schema generation remains clean.
