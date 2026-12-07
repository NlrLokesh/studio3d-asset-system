# DEVELOPMENT ROADMAP

> **Governance:** Sequential phase execution with mandatory **Founder Approval Gates (`G0`–`G9`)**.

---

## Phase Overview & Status

| Phase | Title | Gate | Status | Key Deliverables |
| :---: | :--- | :---: | :---: | :--- |
| **0** | Discovery & Environment Inspection | **G0** | `COMPLETE AND VERIFIED` | Environment audit, hardware/budget analysis, initial motorcycle flow *(Approved by Founder)* |
| **1** | Research & Architecture | **G1** | `COMPLETE AND VERIFIED` | System architecture, DB schema, vault spec, ADRs, roadmap, cost & risk analysis *(Approved by Founder)* |
| **2** | System Foundation | **G2** | `COMPLETE AND VERIFIED` | `.venv` (Python 3.10), config manager, logging, job runner, SQLite init, vault dirs, backup tool, `pytest` suite *(Approved by Founder)* |
| **3** | Permanent 3D Asset Library | **G3** | `COMPLETE AND VERIFIED` | ID minting (`VEH-BIKE-000001` + UUID), immutable `v001`/`v002` storage, SHA-256 verification, FTS5 search, rollback, close/reopen test *(Approved by Founder)* |
| **4** | Blender 5.3 Production Engine | **G4** | `COMPLETE AND VERIFIED` | Headless Blender driver, normalization, part/pivot separation, UV & Cycles PBR baking, URP MaskMap packer, LODs, colliders, thumbnails, QA checks *(Approved by Founder)* |
| **5** | AI 3D Generation Engine | **G4** | `COMPLETE AND VERIFIED` | Pluggable backend router (`blender_parametric`, `external_import`, `hf_zerogpu`, optional CPU `triposr`), multi-view analysis & assumption disclosure *(Approved by Founder)* |
| **6** | First Complete Asset Workflow (Motorcycle) | **G5** | `COMPLETE AND VERIFIED` | End-to-end motorcycle production from reference images -> Blender -> QA -> `VEH-BIKE-000001` save -> close/reopen -> retrieve -> Unity export *(Approved by Founder)* |
| **7** | `NelloreExpress` Unity Integration | **G6** | `COMPLETE AND VERIFIED` | Read-only audit of `D:\NelloreGame` vehicle scripts/prefabs, isolated sandbox test scene, wheel/physics setup, prefab integration *(Approved by Founder)* |
| **8** | Permanent Control Dashboard | **G7** | `COMPLETE AND VERIFIED` | FastAPI + local web UI + Three.js `.glb` previewer with all 20 controls backed by real implemented jobs *(Approved by Founder)* |
| **9** | Expansion & Reliability | **G8 / G9** | `COMPLETE AND VERIFIED` | Multi-category builders (`VEH:SCOOTER/AUTO/CAR/BUS/TRUCK`, `BLD:HOUSE`, `ENV:ROAD/TREE`, `PROP:CHAIR`, `CHAR:NPC`, `ANIM:WILD`), `audit_vault`, `reindex_from_vault`, Android budgets |

---

## Detailed Next Steps (Upon Gate G1 Approval)

### Phase 2 — System Foundation (Target Gate G2)
1. Create isolated Python `.venv` using `C:\Users\nello\AppData\Local\Programs\Python\Python310\python.exe`.
2. Install lightweight core packages (`pydantic`, `pytest`, `pillow`, `fastapi`, `uvicorn` — evaluated cleanly).
3. Initialize `D:\3DAssetVault` directory skeleton and `asset_library.sqlite` (WAL + FTS5).
4. Implement `core/config.py`, `core/logging.py`, `core/checksums.py`, `core/jobs.py`, and `registry/backup.py`.
5. Run automated `pytest` verification covering DB creation, job lifecycle, config loading, and backup/restore.

### Phase 3 — Permanent 3D Asset Library (Target Gate G3)
1. Implement ID generator, UUID minting, `asset.json` / `version.json` / `manifest.json` writers.
2. Implement immutable version commit (`v001` -> `v002`), rollback, and lineage tracking (`derived_from`).
3. Implement SQLite FTS5 search (by ID, name, category, tags, project, status) and CLI commands.
4. Test full **Save -> Close Process -> Reopen -> Search -> Checksum Verify -> Retrieve** cycle.
