# TEST REPORT

> **Rule:** Only report tests/checks as passing if actually executed and observed without skipped assertions.

---

## 1. Phase 0 & Phase 1 Environment Verification Checks

| Check ID | Target | Command / Method | Observed Result | Status |
| :---: | :--- | :--- | :--- | :---: |
| **ENV-01** | Workspace cleanliness | `Get-ChildItem -Force` | Empty workspace before Phase 1 docs | `PASS` |
| **ENV-02** | Drive space | `[System.IO.DriveInfo]::GetDrives()` | `C:\` 24.44 GB free / 262.03 GB; `D:\` 189.73 GB free / 213.00 GB | `PASS` |
| **ENV-03** | Blender 5.3 CLI | `blender.exe --version` & `--background --python-expr` | `Blender 5.3.0` (`02f0899d78e3`), Python `3.13.13` | `PASS` |
| **ENV-04** | Blender 5.3 Operators & Cycles | `--background --python-expr` | `SET_CYCLES_OK: CYCLES`, `HAS_FBX_EXP: True`, `HAS_GLTF_EXP: True`, `HAS_QUADRIFLOW: True`, `HAS_SMART_UV: True`, `HAS_BAKE: True` | `PASS` |
| **ENV-05** | Standalone Python & SQLite | `Python310\python.exe --version` & `sqlite3` FTS5 test | `Python 3.10.7`, `pip 22.2.2`, `SQLite 3.37.2`, `FTS5_OK: True` | `PASS` |
| **ENV-06** | Global `python` / `py` PATH | `python --version` & `py --list` | WindowsApps stub fails; `py` reports no registered Pythons (use explicit `Python310\python.exe` for `.venv`) | `KNOWN LIMITATION` |
| **ENV-07** | Unity 6 & Android Toolchain | Directory inspection of `D:\Unity\Editors\6000.3.29f1` | `Unity.exe`, `AndroidPlayer` (`SDK`, `NDK`, `OpenJDK`, `Apk`), `windowsstandalonesupport` present | `PASS` |
| **ENV-08** | `NelloreExpress` Structure | Directory listing of `D:\NelloreGame` | `Art\Vehicles\`, `Prefabs\Vehicles\`, `Scripts\Vehicles\`, `Tools\Blender\`, `Builds\NelloreExpress_Android.apk` present; file reads blocked by sandbox | `PARTIAL` |
| **ENV-09** | Git & Node.js | `git --version`, `node --version`, `npm --version` | `git 2.55.0.windows.5`, `node v24.19.0`, `npm 11.17.0` | `PASS` |

---

## 2. Phase 2 Foundation Test Execution (`tests/test_foundation.py`)

Command: `.\.venv\Scripts\python.exe -m pytest`  
Observed Result: **`9 passed in 2.15s`** (Python 3.10.7, pytest 9.2.0)

| Test Case | Coverage | Result |
| :--- | :--- | :---: |
| `test_config_loads_and_supports_overrides` | Config JSON loading, Android budgets, `allow_paid_apis=False` | `PASS` |
| `test_config_missing_file_raises` | `ConfigurationError` on missing config | `PASS` |
| `test_logging_writes_rotating_file` | Rotating file handler creation & message flush | `PASS` |
| `test_checksum_compute_and_detect_corruption` | SHA-256 compute, verify, and `ChecksumMismatchError` detection | `PASS` |
| `test_vault_storage_and_path_traversal_guard` | Vault subdirs, path escape guard, atomic JSON, staging cleanup | `PASS` |
| `test_database_schema_fts5_and_integrity` | Schema migration, `PRAGMA integrity_check`, SQLite FTS5 query | `PASS` |
| `test_job_manager_lifecycle_success_failure_cancel` | Job ID minting, `QUEUED->RUNNING->SUCCEEDED/FAILED/CANCELLED` | `PASS` |
| `test_backup_snapshot_verify_and_restore` | SQLite hot backup, metadata copy, SHA-256 verify, restore & tamper detection | `PASS` |
| `test_cli_init_health_backup_jobs` | End-to-end `studio3d init`, `health`, `backup create`, `jobs list` | `PASS` |

---

## 3. Phase 3 Permanent Asset Library Test Execution (`tests/test_asset_library.py`)

Command: `.\.venv\Scripts\python.exe -m pytest`  
Observed Result: **`14 passed in 7.77s`** (9 Phase 2 + 5 Phase 3 tests)

| Test Case | Coverage | Result |
| :--- | :--- | :---: |
| `test_unique_ids_across_categories_and_uuid_permanence` | Sequential IDs (`VEH-BIKE-000001`..`PROP-CHAIR-000001`), UUIDv4 permanence, `asset.json` sidecar | `PASS` |
| `test_version_immutability_qa_gate_and_rollback` | Blocks `v001` overwrite (`ImmutableVersionError`), enforces passing QA before approval, `v002` commit, rollback preserving `v002` | `PASS` |
| `test_variation_lineage_search_and_multi_project_reuse` | Independent variation minting, master protection, FTS5/category/project/version/state search, multi-project export | `PASS` |
| `test_checksum_tamper_detection_on_retrieve` | SHA-256 tamper detection on stored FBX (`ChecksumMismatchError`) and `AssetNotFoundError` | `PASS` |
| `test_save_close_reopen_search_and_reuse_across_subprocesses` | Real CLI subprocess session 1 (create/commit/qa/approve) -> exit -> session 2 (search/retrieve/export) | `PASS` |

---

## 4. Phase 4 Blender Production Engine Test Execution (`tests/test_blender_engine.py`)

Command: `.\.venv\Scripts\python.exe -m pytest`  
Observed Result: **`17 passed in 62.50s`** (9 Phase 2 + 5 Phase 3 + 3 Phase 4 tests)

| Test Case | Coverage | Result |
| :--- | :--- | :---: |
| `test_urp_mask_map_channel_packing` | Pillow URP MaskMap packing (`R=Metallic`, `G=AO`, `B=0`, `A=1-Roughness`) & resizing | `PASS` |
| `test_blender_parametric_motorcycle_full_pipeline_and_qa` | Real Blender 5.3 `--background` motorcycle build, Geometry Nodes, part/wheel pivots, Cycles CPU bake, URP MaskMap, LOD0/1/2, colliders, 4 EEVEE previews, `validate_blender_output` | `PASS` |
| `test_blender_import_glb_and_batch_processing` | `run_batch`, GLB export & re-import (`mode="import"`), scale/ground normalization, QA pass | `PASS` |

---

## 5. Phase 5 AI 3D Generation Engine Test Execution (`tests/test_generation_router.py`)

Command: `.\.venv\Scripts\python.exe -m pytest`  
Observed Result: **`22 passed in 84.61s`** (9 Phase 2 + 5 Phase 3 + 3 Phase 4 + 5 Phase 5 tests)

| Test Case | Coverage | Result |
| :--- | :--- | :---: |
| `test_single_image_discloses_missing_views_and_approximate_nature` | Single-photo missing-view detection, `is_exact_replica=False`, hidden-surface assumptions | `PASS` |
| `test_multi_view_analysis_and_low_res_warning` | Multi-view coverage check and low-res image warning | `PASS` |
| `test_hf_zerogpu_quota_and_automatic_fallback` | Quota enforcement (300s/day cap), fallback to `blender_parametric`, `allow_cloud=False` isolation | `PASS` |
| `test_external_import_backend_feeds_pipeline_with_real_blender` | `external_import` `.glb` -> Blender 5.3 -> QA -> permanent `AssetLibrary` registration | `PASS` |
| `test_cli_generate_backends_and_analyze` | `studio3d generate backends` & `studio3d generate analyze` CLI verification | `PASS` |

---

## 6. Phase 6 End-to-End Motorcycle Workflow Execution (`tests/test_motorcycle_e2e.py` + Live Vault)

1. **Automated Suite (`.\.venv\Scripts\python.exe -m pytest`):**
   - Observed Result: **`23 passed in 94.21s`** (includes `test_motorcycle_18_step_production_close_reopen_export`).
2. **Live Production Run into `D:\3DAssetVault`:**
   - Produced `VEH-BIKE-000001` (`v001`, UUID `01198d2b-cc8c-4621-bb01-6bdc449aaec5`, `APPROVED`, QA `QA-D45576FD3CA2`, `1024×1024` textures, `LOD0=2020`, `LOD1=2020`, `LOD2=1126` tris, `0.7651m × 2.05m × 1.2874m`).
   - Verified fresh-process `asset search`, `asset retrieve` (18 files SHA-256 verified), `unity package` (`D:\3DAssetVault\exports\NelloreExpress\VEH-BIKE-000001_v001`), and verified backup snapshot `20261206_193641_372171_phase6_bike`.

---

## 7. Phase 7 Unity Integration Execution (`tests/test_unity_integration.py` + Unity 6 Batchmode)

1. **Automated Suite (`.\.venv\Scripts\python.exe -m pytest`):**
   - Observed Result: **`24 passed in 107.31s`** (includes `test_unity_integrator_stages_isolated_files_without_touching_existing_game`).
2. **Live Unity 6 (`6000.3.29f1`) Batchmode Sandbox Verification (`studio3d unity integrate VEH-BIKE-000001 --verify`):**
   - Active Build Target: `Android`
   - Isolated Sandbox Scene: `Assets/_Project/Scenes/Testing/Studio3D_VehicleSandbox.unity` (`NelloreWorld.unity`, `PF_Motorbike.prefab`, `VehicleController.cs`, and `EditorBuildSettings.asset` untouched)
   - Generated Prefab: `Assets/_Project/Studio3D_Imported/VEH-BIKE-000001/PF_VEH-BIKE-000001.prefab` (`Universal Render Pipeline/Lit`, `LODGroup` 3 levels, kinematic `Rigidbody`, `BoxCollider`, `Pivot_Wheel_Front`, `Pivot_Wheel_Rear`, `DriverSeatAnchor`)
   - 90-Frame `VehicleController.StepVehicleMotion` Physics Test: `distance_moved_m = 20.721`, `final_speed_mps = 28.5`, `front_wheel_rotated = true`, `rear_wheel_rotated = true`, `grounded_on_road = true`, `overall_pass = true` (Report: `D:\NelloreGame\Builds\Studio3D_Integration_Report.json`).

---

## 8. Phase 8 Permanent Control Dashboard Execution (`tests/test_dashboard.py` + Live Uvicorn Probe)

1. **Dashboard API & Blender E2E Test (`.\.venv\Scripts\python.exe -m pytest tests/test_dashboard.py`, run with localhost loopback allowed):**
   - Observed Result: **`1 passed in 18.50s`** (`test_dashboard_all_20_controls_wired_to_real_operations` — exercises HTML/JS/CSS, `/api/health`, `/api/ai/backends`, `/api/generate/analyze`, `/api/generate/produce` with real Blender, `/api/assets` search/detail/GLB download/compare, `/api/assets/.../unity-package`, `/api/unity/status` & `integrate`, `/api/jobs`, `/api/logs`, `/api/errors`, `/api/storage` & `clean-staging`, `/api/backups` create/verify/restore, `/api/config` GET+PATCH).
2. **Sandboxed Core Regression Suite (`.\.venv\Scripts\python.exe -m pytest --ignore=tests/test_dashboard.py`):**
   - Observed Result: **`24 passed in 107.73s`**.
3. **Live Uvicorn HTTP Probe against `D:\3DAssetVault` & `D:\NelloreGame` (`127.0.0.1:8765`):**
   - Observed Result: `200 OK` on `/`, `/api/health` (`healthy`, `189.75 GB` free, `1` approved asset), `/api/assets/VEH-BIKE-000001`, `/api/unity/status`, `/api/storage`, `/api/backups`, and `/api/ai/backends`; clean shutdown.

---

## 9. Phase 9 Expansion & Reliability Execution (`tests/test_expansion_and_reliability.py` + Full Regression)

1. **Sandboxed Full Core + Expansion Suite (`.\.venv\Scripts\python.exe -m pytest --ignore=tests/test_dashboard.py`):**
   - Observed Result: **`36 passed in 323.18s`** (0 failed, 0 skipped) — verifies `VEH:BIKE`, `VEH:SCOOTER`, `VEH:AUTO`, `VEH:CAR`, `VEH:BUS`, `VEH:TRUCK`, `BLD:HOUSE`, `ENV:ROAD`, `ENV:TREE`, `PROP:CHAIR`, `PROP:DEFAULT`, `CHAR:NPC`, `ANIM:WILD` in real Blender 5.3 + QA validation + SQLite wipe & `reindex_from_vault()` + `audit_vault()` tamper detection.
2. **Dashboard Suite (`.\.venv\Scripts\python.exe -m pytest tests/test_dashboard.py`, localhost loopback allowed):**
   - Observed Result: **`1 passed in 13.26s`** (total **37/37 tests passing** after final code edits).
3. **Live `D:\3DAssetVault` Audit & Snapshot (`studio3d vault audit` + `studio3d backup create --label phase9_final`):**
   - Observed Result: `healthy: true`, `db_integrity_ok: true`, `versions_checked: 1`, `files_verified: 18`, `corrupted_or_missing: []`, `unindexed_on_disk: []`, snapshot `20261207_174128_827550_phase9_final` verified (`true`).

---

## 10. GitHub Pages Static 3D Catalog & Website Export (`tests/test_static_catalog.py`)
- **`studio3d web export-catalog`:** Exported sanitized `docs/` static site (`index.html`, `styles.css`, `catalog.js`, `data/catalog.json`, `assets/VEH-BIKE-000001/v001/{.glb, 4 previews}`).
- **`pytest tests/test_static_catalog.py tests/test_dashboard.py`:** **`2 passed in 18.63s`** (verified zero local-path leaks in `catalog.json` + `/api/catalog/export`).

---

## 11. Unified Studio UI, `VEH:TRAIN`, & 6-Asset Fleet Verification
- **`VEH:TRAIN` + Disaster Recovery (`pytest tests/test_expansion_and_reliability.py -k "TRAIN or disaster"`):** **`2 passed in 64.46s`**.
- **Unified Dashboard + Static Catalog (`pytest tests/test_static_catalog.py tests/test_dashboard.py`):** **`2 passed in 22.50s`**.
- **Live `D:\3DAssetVault` (`studio3d vault audit`):** `healthy: true`, `db_integrity_ok: true`, `versions_checked: 6`, `files_verified: 108` (`VEH-BIKE-000001`, `VEH-AUTO-000001`, `VEH-CAR-000001`, `VEH-BUS-000001`, `VEH-TRAIN-000001`, `BLD-HOUSE-000001`).
- **Live `docs/` GitHub Pages Catalog:** `6` approved assets exported cleanly with relative `.glb` + preview PNG paths.

---

## 12. HF ZeroGPU Photo-to-3D Adapter & Confirmation Asset Delete Verification

1. **Core, Asset Library, Generation Router & Blender Expansion Suites (`pytest tests/test_asset_library.py tests/test_generation_router.py tests/test_foundation.py tests/test_expansion_and_reliability.py -v`):**
   - Observed Result: **`34 passed in 277.57s`** (`0 failed, 0 skipped`), including `test_hf_zerogpu_free_spaces_and_fallback` and `test_delete_asset_requires_confirm_and_cleans_db_and_disk`.
2. **Dashboard & Static Catalog Suites (`pytest tests/test_dashboard.py tests/test_static_catalog.py -v`, loopback allowed):**
   - Observed Result: **`3 passed in 77.16s`** (`0 failed, 0 skipped`).
3. **Live Free HF Space Probing (`trellis-community/TRELLIS`, `TencentARC/InstantMesh`, `microsoft/TRELLIS.2`, `tencent/Hunyuan3D-2.1`, `VAST-AI/TripoSG`):**
   - Verified `gradio_client 2.7.2` connectivity and schemas: `microsoft/TRELLIS.2` (`360s`) and `tencent/Hunyuan3D-2.1` (`270s`) reject non-PRO ZeroGPU calls; `VAST-AI/TripoSG` raises upstream `RuntimeError`; `trellis-community/TRELLIS` (`/preprocess_image`) and `TencentARC/InstantMesh` (`/preprocess` -> `/generate_mvs`) run free ZeroGPU steps cleanly until anonymous IP ZeroGPU quota (`0s` left) is exhausted, prompting `HF_TOKEN` auth or manual `.glb` import.
4. **Live `D:\3DAssetVault` Audit & Snapshot (`studio3d asset delete ANIM-DOMESTIC-000001 --confirm` -> `studio3d vault audit` -> `studio3d web export-catalog` -> `studio3d backup create --label post_cleanup`):**
   - Observed Result: `healthy: true`, `db_integrity_ok: true`, `versions_checked: 6`, `files_verified: 108`, `corrupted_or_missing: []`, `unindexed_on_disk: []`, `docs/` asset count `6`, backup `20261207_200638_412833_post_cleanup` verified (`true`).

---

## 13. Turnaround Auto-Crop, Blender UV/Grounding Fix & Live `ANIM-DOG-000001` Production

- **Live End-to-End `ANIM-DOG-000001` ("Siberian Husky Puppy") QA (`QA-3D497BF2F9B2`):** `overall_pass: true`, `lifecycle_state: APPROVED`, `ai_model_name: trellis-community/TRELLIS`, `LOD0: 4700` (`LOD1: 2068`, `LOD2: 752`), `material_count: 1`, `dimensions_m: 0.1929 x 0.65 x 0.5531` (`min_z_m: 0.0`), `6` Android 512px PBR textures + `urp_mask_map`, `4` turnaround previews verified visually.
- **Verification Suites Run Post-Edit:**
  - `pytest tests/test_asset_library.py tests/test_generation_router.py tests/test_foundation.py tests/test_blender_engine.py tests/test_expansion_and_reliability.py -v`: **`38 passed in 328.45s`** (`0 failed, 0 skipped`).
  - `pytest tests/test_dashboard.py tests/test_static_catalog.py -v` (loopback allowed): **`3 passed in 47.43s`** (`0 failed, 0 skipped`).

---

## 14. Real-World Matching, Antigravity MCP & Classic Cruiser (`VEH-BIKE-000002`) Verification

- **Post-Edit Suites:**
  - `pytest tests/test_generation_router.py tests/test_asset_library.py tests/test_foundation.py tests/test_blender_engine.py tests/test_motorcycle_e2e.py -v`: **`28 passed in 107.45s`** (`0 failed, 0 skipped`), including `test_frogleo_tuple_prefers_existing_local_file_over_static_url` and `test_real_world_compare_and_mcp_server_roundtrip`.
  - `pytest tests/test_dashboard.py tests/test_static_catalog.py -v` (loopback allowed): **`3 passed in 30.08s`** (`0 failed, 0 skipped`). *(Existing `test_expansion_and_reliability.py` and `test_unity_integration.py` were not re-run in this pass.)*
- **Live Verification (`D:\3DAssetVault` & Remote APIs):**
  - `frogleo/Image-to-3D` live call on `media_1796715529045_352b2e5a.jpg`: auto-selected `r2,c2` colored perspective panel (`450x314`) and returned `hf_raw.obj` (`330,230` bytes) cleanly.
  - `VEH-BIKE-000002` ("Royal Enfield Bullet 350"): `QA-3043B3620F32` `overall_pass: true`, `lifecycle_state: APPROVED`; turnaround PNGs visually verified open-spoke wheels, teardrop tank, engine fins, and peashooter silencer.
  - `studio3d vault audit`: `healthy: true`, `versions_checked: 8`, `files_verified: 146`, `docs/` catalog count `8`, backup `20261208_081210_525492_bullet_and_mcp` verified (`true`).

---

## 15. Tripo-Style Studio, Multi-View AI, Quadriflow Retopo & Vault HF Auth Verification

- **Post-Edit Suites:**
  - `.\.venv\Scripts\python.exe -m pytest tests/test_generation_router.py tests/test_blender_engine.py tests/test_asset_library.py tests/test_foundation.py tests/test_motorcycle_e2e.py -v`: **`30 passed in 136.25s`** (`0 failed, 0 skipped`), including `test_vault_hf_token_and_multiview_trellis_hunyuan_dispatch` and `test_blender_quadriflow_untextured_obj_passes_lod2_and_material_qa`.
  - `.\.venv\Scripts\python.exe -m pytest tests/test_dashboard.py tests/test_static_catalog.py -v` (loopback allowed): **`3 passed in 41.99s`** (`0 failed, 0 skipped`), including `/api/ai/hf-token` and dashboard control wiring checks. *(Existing `tests/test_expansion_and_reliability.py` and `tests/test_unity_integration.py` were not re-run in this pass.)*
- **Live Verification (`v3_raw.obj` Quadriflow Test):**
  - Direct Blender 5.3 `Quadriflow` test on `v3_raw.obj` completed with `QF_DIRECT_OK: 3456`.

---

## 16. Unified v3 Control Center, Engine/Quota Timers, Central Vault & 4-Hub UI Verification (`2026-12-08`)

- **Post-Edit Automated Suites (`38` passed total across 8 of 9 test files):**
  - `node --check src/studio3d/web/static/app.js`: **`JS_SYNTAX_OK`**.
  - `.\.venv\Scripts\python.exe -m pytest tests/test_control_center_and_library_v3.py -k "not test_v3_api_routes" -v`: **`3 passed, 1 deselected in 5.27s`** (`0 failed, 0 skipped`).
  - `.\.venv\Scripts\python.exe -m pytest tests/test_foundation.py tests/test_asset_library.py tests/test_generation_router.py -v`: **`25 passed in 64.74s`** (`0 failed, 0 skipped`).
  - `.\.venv\Scripts\python.exe -m pytest tests/test_dashboard.py tests/test_static_catalog.py tests/test_control_center_and_library_v3.py -k "test_dashboard or test_export_static_catalog or test_v3_api_routes" -v` (`BypassSandbox: true` for FastAPI `TestClient`): **`4 passed, 3 deselected in 30.19s`** (`0 failed, 0 skipped`).
  - `.\.venv\Scripts\python.exe -m pytest tests/test_blender_engine.py tests/test_motorcycle_e2e.py tests/test_unity_integration.py -v`: **`6 passed in 94.68s`** (`0 failed, 0 skipped`).
  - *(Scope disclosure: `tests/test_expansion_and_reliability.py` passed `13/13` during Phase 0 baseline `task-1657` prior to `v2` DB migration and was not re-run individually after the UI refactor.)*
- **Live Vault Migration & Dashboard Endpoint Verification (`http://127.0.0.1:8765`):**
  - Created verified safety backup `D:\3DAssetVault\backups\20261208_141704_916327_pre_v3_g2_g3` (`verified: true`).
  - Upgraded Vault DB cleanly to `schema_version: 2` (`studio3d init`), followed by `studio3d vault audit`: **`healthy: true`, `db_integrity_ok: true`, `versions_checked: 13`, `files_verified: 244`**.
  - Probed live `/` + `/api/engines/overview` + `POST /api/control-center/verify {"scope":"quick"}` + `/api/control-center/overview`: **`UI_OK=True ENGINES=7 PLANS=4 CC_TOTAL=105 CC_IMPL_PCT=40.0 CC_VER_PCT=33.3 VERIFIED_N=35`**.

---

## 17. Phase 2 Pro 3D (Repair, Rigging/Animation, MAT Catalog, Benchmarks & Hardening) Verification (`2026-12-08`)

- **Complete Post-Final-Edit Suite (`52 passed, 0 failed, 0 skipped` across ALL 10 test files):**
  - `node --check src/studio3d/web/static/app.js`: **`JS_SYNTAX_OK`**.
  - `.\.venv\Scripts\python.exe -m pytest tests/test_control_center_and_library_v3.py -k "not test_v3_api_routes" -v`: **`3 passed, 1 deselected in 5.33s`**.
  - `.\.venv\Scripts\python.exe -m pytest tests/test_blender_engine.py tests/test_asset_library.py tests/test_foundation.py tests/test_generation_router.py tests/test_motorcycle_e2e.py tests/test_unity_integration.py tests/test_expansion_and_reliability.py -v`: **`45 passed in 320.26s`**, including `test_blender_mesh_repair_rigging_animation_and_materials` and all 12 parameterized category builders (`VEH`, `BLD`, `ENV`, `PROP`, `CHAR`, `ANIM`).
  - `.\.venv\Scripts\python.exe -m pytest tests/test_dashboard.py tests/test_static_catalog.py tests/test_control_center_and_library_v3.py -k "test_dashboard or test_export_static_catalog or test_v3_api_routes" -v` (`BypassSandbox: true` for FastAPI `TestClient`): **`4 passed, 3 deselected in 30.49s`**, including `.blend` upload rejection (`400`), `/api/materials`, and `/api/engines/benchmarks`.
- **Live Server & Vault Verification (`http://127.0.0.1:8765`):**
  - `studio3d init`: `schema_version: 2` (`materials` table added cleanly).
  - `studio3d vault audit`: **`healthy: true`, `db_integrity_ok: true`, `versions_checked: 13`, `files_verified: 244`**.
  - Live HTTP probe: **`UI_V098=True BENCH_GROUPS=4 MAT_API_OK=True CC_IMPL_PCT=46.7 CC_VER_PCT=40.0 VERIFIED_N=42 G2=APPROVED G3=APPROVED`**.

---

## 18. `ON_HOLD` Future Separation, Local Resilience & Live Verification (`2026-12-08`)

- **Complete Post-Final-Edit Suite (`53 passed, 0 failed, 0 skipped` across ALL 10 test files):**
  - `node --check src/studio3d/web/static/app.js`: **`JS_SYNTAX_OK`**.
  - `.\.venv\Scripts\python.exe -m pytest tests/test_control_center_and_library_v3.py -k "not test_v3_api_routes" tests/test_asset_library.py tests/test_foundation.py tests/test_generation_router.py -v`: **`29 passed, 1 deselected in 54.04s`** (`0 failed, 0 skipped`), including `test_job_stale_recovery_and_local_text_intake` and `ON_HOLD` skip assertions.
  - `.\.venv\Scripts\python.exe -m pytest tests/test_blender_engine.py tests/test_motorcycle_e2e.py tests/test_unity_integration.py -v`: **`7 passed in 115.31s`** (`0 failed, 0 skipped`).
  - `.\.venv\Scripts\python.exe -m pytest tests/test_dashboard.py tests/test_static_catalog.py tests/test_control_center_and_library_v3.py -k "test_dashboard or test_export_static_catalog or test_v3_api_routes" -v` (`BypassSandbox: true` for FastAPI `TestClient`): **`4 passed, 4 deselected in 40.56s`** (`0 failed, 0 skipped`), including asset delete `400`/`200` confirmation guard and `/api/jobs/{job_id}/cancel`.
  - `.\.venv\Scripts\python.exe -m pytest tests/test_expansion_and_reliability.py -v`: **`13 passed in 171.81s`** (`0 failed, 0 skipped`).
- **Live Server & Control Center Verification (`http://127.0.0.1:8765`, daemon `task-2174`):**
  - `UI_V099=True`, `PRESET_UI=True`, `STALE_RUNNING_JOBS=0`.
  - `CC_TOTAL=106`, `ON_HOLD=55`, `LOCAL_ACTIVE=51`, `VERIFIED=51`, `IMPL_NOT_VER=0`, `BLOCKED=0`, **`LOCAL_VERIFIED_PCT=100.0%`**, `FULL_VERIFIED_PCT=48.1%`.
  - Phase breakdown: `PH1: 14/14 (100.0% local)`, `PH2: 15/15 (100.0% local)`, `PH3: 7/12 (5 on_hold, 100.0% local)`, `PH4: 15/15 (100.0% local)`, `PH5: 0/16 (on_hold)`, `PH6: 0/13 (on_hold)`, `PH7: 0/12 (on_hold)`, `PH8: 0/9 (on_hold)`.
