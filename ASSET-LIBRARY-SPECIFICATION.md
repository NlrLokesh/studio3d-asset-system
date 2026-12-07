# ASSET LIBRARY SPECIFICATION

> **Vault Root (Default):** `D:\3DAssetVault` (outside OneDrive, on `D:\` with `189.73 GB` free)  
> **Database:** `D:\3DAssetVault\db\asset_library.sqlite` (SQLite 3.37.2, WAL mode, FTS5 enabled)  
> **Portability Guarantee:** Every asset folder contains canonical JSON sidecars (`asset.json`, `version.json`, `qa_report.json`) so the database can be rebuilt from disk at any time.

---

## 1. Unique Asset Identity & Naming Standard

Every registered asset has **two permanent identifiers** independent of versions (`v001`, `v002`, ...):
1. **Human-Readable Asset ID:** `<CATEGORY>-<SUBTYPE>-<6-DIGIT-SEQ>`
   - Examples:
     - `VEH-BIKE-000001` (Motorcycles & Scooters)
     - `VEH-AUTO-000001` (Auto-rickshaws)
     - `VEH-CAR-000001` (Cars & Taxis)
     - `VEH-BUS-000001` (Buses)
     - `VEH-TRUCK-000001` (Trucks & Delivery Vans)
     - `BLD-HOUSE-000001` (Buildings & Houses)
     - `ENV-ROAD-000001` (Roads & Infrastructure)
     - `ENV-TREE-000001` (Trees & Foliage)
     - `PROP-CHAIR-000001` (Props & Furniture)
     - `CHAR-NPC-000001` (Characters & NPCs)
     - `ANIM-WILD-000001` (Animals & Wildlife)
     - `GEN-MISC-000001` (Other Assets)
2. **Internal UUID:** Standard `UUIDv4` (e.g., `f47ac10b-58cc-4372-a567-0e02b2c3d479`) used for internal foreign keys and cross-vault integrity.
3. **Lineage / Variations:** Creating an independent variant (e.g., a Police Motorcycle from a Commuter Motorcycle) mints a **new Asset ID** (`VEH-BIKE-000002`) and records `derived_from_asset_id` + `derived_from_version` without modifying the master asset.

---

## 2. Permanent Vault Directory Structure (`D:\3DAssetVault`)

```text
D:\3DAssetVault\
├── db\
│   └── asset_library.sqlite
├── staging\                        # Temporary working area per job (cleaned after commit/failure)
│   └── JOB-20261207-0001\
├── exports\                        # Packaged Unity-ready bundles ready for target projects
│   └── NelloreExpress\
│       └── VEH-BIKE-000001_v001\
├── backups\                        # Timestamped DB snapshots + manifest archives
│   └── 2026-12-07_010000\
└── assets\
    └── VEH\
        └── VEH-BIKE-000001\
            ├── asset.json          # Master identity, lineage, current_approved_version
            └── v001\
                ├── version.json    # Complete version metadata, dimensions, polycount, license, model info
                ├── qa_report.json  # Automated QA checks + reviewer signoff
                ├── manifest.json   # Relative file list + SHA-256 checksums + byte sizes
                ├── refs\           # Original reference images & prompt text
                ├── source\         # Raw generated model (.glb/.obj) or parametric recipe JSON
                ├── blend\          # Master Blender 5.3 project (VEH-BIKE-000001_v001.blend)
                ├── exports\        # Unity FBX + canonical GLB
                ├── textures\       # PBR maps (Albedo, Normal, Roughness, Metallic, AO, URP_MaskMap)
                ├── lods\           # LOD0, LOD1, LOD2 meshes
                ├── colliders\      # Simplified collision meshes
                ├── rigs\           # Rig / pivot / animation definitions (JSON or FBX anims)
                └── previews\       # Rendered turnaround PNGs (front, side, 3/4, top)
```

---

## 3. Version Management & Immutability Rules

1. **Sequential Versions:** `v001`, `v002`, `v003`, ... (zero-padded 3 digits).
2. **Never Silently Overwrite:** Once a version reaches `APPROVED` (or is committed to `vNNN`), its files are treated as **immutable** (read-only flags + SHA-256 verification). Edits always create `v(N+1)`.
3. **Rollback:** Rolling back updates `current_approved_version` in `assets` + `asset.json` and logs an audit entry in `asset_events` without deleting newer versions.
4. **Master Protection:** Deleting an approved asset requires explicit founder confirmation and soft-archives (`status = 'ARCHIVED'`) before any file removal.

---

## 4. SQLite Database Schema Design

```sql
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE assets (
    asset_uuid          TEXT PRIMARY KEY,
    asset_id            TEXT NOT NULL UNIQUE,      -- e.g. VEH-BIKE-000001
    category            TEXT NOT NULL,             -- VEH, BLD, ENV, PROP, CHAR, ANIM, GEN
    subtype             TEXT NOT NULL,             -- BIKE, CAR, HOUSE, ROAD, etc.
    name                TEXT NOT NULL,
    description         TEXT NOT NULL DEFAULT '',
    current_version     TEXT,                      -- e.g. v001 (latest committed)
    approved_version    TEXT,                      -- e.g. v001 (latest QA-approved)
    derived_from_uuid   TEXT REFERENCES assets(asset_uuid),
    derived_from_ver    TEXT,
    status              TEXT NOT NULL DEFAULT 'ACTIVE', -- ACTIVE, ARCHIVED
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

CREATE TABLE asset_versions (
    version_id          TEXT PRIMARY KEY,          -- "<asset_uuid>:v001"
    asset_uuid          TEXT NOT NULL REFERENCES assets(asset_uuid) ON DELETE RESTRICT,
    version_tag         TEXT NOT NULL,             -- v001, v002...
    lifecycle_state     TEXT NOT NULL,             -- DRAFT, PROCESSING, QA_PENDING, QA_FAILED, APPROVED, DEPRECATED
    generation_method   TEXT NOT NULL,             -- blender_parametric, external_import, hf_zerogpu, hybrid
    ai_model_name       TEXT,
    ai_model_version    TEXT,
    blender_version     TEXT,
    source_reference    TEXT,                      -- image paths / prompt summary
    source_license      TEXT NOT NULL,             -- e.g. MIT, Apache-2.0, Custom-Original
    target_platform     TEXT NOT NULL DEFAULT 'Android',
    dimensions_json     TEXT,                      -- {"x_m": 0.78, "y_m": 1.12, "z_m": 2.05}
    polycount_lod0      INTEGER,
    polycount_lod1      INTEGER,
    polycount_lod2      INTEGER,
    texture_info_json   TEXT,                      -- {"max_res": 1024, "maps": [...]}
    change_notes        TEXT NOT NULL DEFAULT '',
    vault_rel_path      TEXT NOT NULL,             -- assets/VEH/VEH-BIKE-000001/v001
    created_at          TEXT NOT NULL,
    approved_at         TEXT,
    UNIQUE(asset_uuid, version_tag)
);

CREATE TABLE asset_files (
    file_id             INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id          TEXT NOT NULL REFERENCES asset_versions(version_id) ON DELETE CASCADE,
    role                TEXT NOT NULL,             -- ref_image, raw_source, blend, fbx, glb, texture, lod, collider, preview, report
    rel_path            TEXT NOT NULL,
    sha256              TEXT NOT NULL,
    size_bytes          INTEGER NOT NULL,
    created_at          TEXT NOT NULL
);

CREATE TABLE asset_tags (
    asset_uuid          TEXT NOT NULL REFERENCES assets(asset_uuid) ON DELETE CASCADE,
    tag                 TEXT NOT NULL,
    PRIMARY KEY (asset_uuid, tag)
);

CREATE TABLE project_usages (
    usage_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_uuid          TEXT NOT NULL REFERENCES assets(asset_uuid),
    version_tag         TEXT NOT NULL,
    project_name        TEXT NOT NULL,             -- e.g. NelloreExpress
    target_path         TEXT,                      -- e.g. Assets/_Project/Art/Vehicles/...
    exported_at         TEXT NOT NULL,
    notes               TEXT DEFAULT ''
);

CREATE TABLE qa_reports (
    report_id           TEXT PRIMARY KEY,
    version_id          TEXT NOT NULL REFERENCES asset_versions(version_id),
    overall_pass        INTEGER NOT NULL,          -- 0 or 1
    checks_json         TEXT NOT NULL,             -- detailed per-check metrics & pass/fail
    created_at          TEXT NOT NULL
);

CREATE TABLE jobs (
    job_id              TEXT PRIMARY KEY,          -- JOB-YYYYMMDD-NNNN
    asset_uuid          TEXT REFERENCES assets(asset_uuid),
    version_tag         TEXT,
    job_type            TEXT NOT NULL,             -- generate, refine, qa, export, backup
    status              TEXT NOT NULL,             -- QUEUED, RUNNING, SUCCEEDED, FAILED, CANCELLED
    payload_json        TEXT NOT NULL,
    result_json         TEXT,
    error_message       TEXT,
    started_at          TEXT,
    finished_at         TEXT,
    created_at          TEXT NOT NULL
);

CREATE TABLE asset_events (
    event_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_uuid          TEXT NOT NULL REFERENCES assets(asset_uuid),
    version_tag         TEXT,
    event_type          TEXT NOT NULL,             -- CREATED, VERSIONED, QA_PASSED, APPROVED, ROLLBACK, EXPORTED
    details_json        TEXT,
    created_at          TEXT NOT NULL
);

-- Full-Text Search Index
CREATE VIRTUAL TABLE assets_fts USING fts5(
    asset_id,
    name,
    category,
    subtype,
    description,
    tags,
    projects
);
```

---

## 5. Asset Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> DRAFT: Register Intake
    DRAFT --> PROCESSING: Start Generation / Blender Job
    PROCESSING --> QA_PENDING: Blender Export Complete
    PROCESSING --> QA_FAILED: Generation / Blender Error
    QA_PENDING --> APPROVED: All Visual/Tech/Android Checks Pass
    QA_PENDING --> QA_FAILED: Validation Failure
    QA_FAILED --> PROCESSING: Retry / New Parameter Run
    APPROVED --> DEPRECATED: Superseded or Rolled Back (Files Kept)
```

---

## 6. Android & Unity 6 Quality Budgets (Initial Baseline for Motorcycles)

| Metric | Target Budget (Android Mobile URP) | Validation Rule |
| :--- | :--- | :--- |
| **Coordinate System** | Unity Left-Handed Export (`+Z` Forward, `+Y` Up, `1 unit = 1 meter`) | Verified via bounding box & FBX axis transform |
| **Motorcycle Dimensions** | Length `1.8m – 2.3m`, Width `0.65m – 0.90m`, Height `1.0m – 1.35m` | Wheel bottom rests at `Y = 0.0 ± 0.01m` |
| **Required Hierarchy** | Root -> `Body_Frame`, `Steering_Fork_Handlebar`, `Wheel_Front`, `Wheel_Rear`, `Colliders` | Wheel origins centered on axle for rotation |
| **Polygon Count** | `LOD0 <= 8,000 tris`, `LOD1 <= 3,500 tris`, `LOD2 <= 1,200 tris` | Hard QA cap for mobile traffic density |
| **Textures** | Max `1024×1024` (LOD0), packed URP MaskMap (`R=Metallic, G=AO, A=Smoothness`) | Power-of-two dimensions; ASTC 4x4/6x6 ready |
| **Materials** | `<= 3` materials per vehicle (`Paint_Body`, `Metal_Rubber_Trim`, `Glass_Lights`) | Minimizes mobile draw calls |
| **Integrity** | All referenced files present, non-zero bytes, valid SHA-256 | Verified on save and on retrieval |
