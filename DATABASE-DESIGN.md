# DATABASE DESIGN — Unified Platform, Asset Vault, Control Center & Engine Quotas

> **Phase 0 Status:** Schema Design (`Gate G0`) — **Pending Founder Approval (`Gate G1`) before creating migrations.**
> **Portability Strategy:** All entities use clean standard relational SQL types compatible with both **SQLite 3.37+ (existing local `D:\3DAssetVault`)** and **PostgreSQL 15+ / Supabase (multi-tenant cloud)** via Alembic/SQL migrations.

---

## 1. Dual-Layer Identity System (Never Reused)

Every core entity has **both**:
1. **`id` (`UUIDv4`):** Internal immutable primary key (`TEXT` UUID in SQLite, `UUID` in PostgreSQL).
2. **`public_id` (`TEXT UNIQUE`):** Permanent human-readable ID generated via atomic sequence counters, **never mutated or reused** even after archiving:

| Prefix | Entity | Example Format | Legacy Studio3D Compatibility |
| :--- | :--- | :--- | :--- |
| **`AST`** | Central 3D Asset | `AST-VEH-000001` or `AST-000001` | Preserves `VEH-BIKE-000001` via immutable `legacy_asset_id` unique column so existing Vault IDs never break! |
| **`PRJ`** | Project / Game / Workspace | `PRJ-000001` (`NelloreExpress`) | Replaces free-text `project_name` strings in `project_usages` |
| **`JOB`** | Generation / Blender / Verify Job | `JOB-20261208-0001` | Matches existing `jobs.job_id` pattern |
| **`REF`** | Reference Image / Multi-View Set | `REF-000001` | Upgrades `asset_files(role='ref_image')` into tracked refs |
| **`TEX`** | Texture Map / Set (Albedo/URP Mask) | `TEX-000001` | Upgrades `asset_files(role='texture')` |
| **`MAT`** | Material Definition | `MAT-000001` | Tracks metallic/roughness/shader metadata |
| **`VER`** | Immutable Asset Version (`v001`..) | `VER-000001` | Maps 1:1 alongside `(asset_uuid, version_tag)` |
| **`COL`** | Curated Asset Collection / Pack | `COL-000001` | Groups assets across categories/projects |
| **`EXP`** | Export Package (Unity/Blender/Web) | `EXP-000001` | Audits every generated Unity or download bundle |
| **`TSK`** | Control Center Roadmap Task | `TSK-PH1-001` | Permanent tracking IDs across Phases 1–8 |

---

## 2. Entity-Relationship Overview

```text
[tenants] --1:N--> [users]
    |
    +--1:N--> [projects (PRJ)] <---M:N via [project_assets]---> [assets (AST)]
    |                                                                |
    |                                                               1:N
    |                                                                v
    +--1:N--> [collections (COL)] <---M:N---> [assets]      [asset_versions (VER)]
    |                                                         |    |    |
    +--1:N--> [credit_ledger]                                 |    |   1:N -> [qa_reports]
                                                              |   1:N -> [exports (EXP)]
[file_blobs (sha256, storage_key)] <---N:1--- [asset_files] <-+
  (Physical bytes stored ONCE;                                +--> [asset_dependencies]
   tenant isolation stays on asset_files!)                         (VER -> REF/TEX/MAT)

[ai_engines] --1:N--> [provider_subscriptions (Plans, Quotas, Reset Timers)]
[jobs (JOB)] --references--> AST / VER / ai_engines / credit_ledger

[roadmap_phases] --1:N--> [roadmap_milestones] --1:N--> [roadmap_tasks (TSK)]
                                                              |
    +--- [task_acceptance_criteria] <--- verified by --- [verification_runs]
    +--- [verification_evidence] + [task_status_history]
    +--- [founder_approvals (G0..G8)] + [progress_snapshots]
```

---

## 3. Core PostgreSQL / Portable SQL DDL Specification

### 3.1 Tenancy, Auth & Credits
```sql
CREATE TABLE tenants (
    tenant_uuid     UUID PRIMARY KEY,
    slug            TEXT NOT NULL UNIQUE,
    workspace_mode  TEXT NOT NULL CHECK (workspace_mode IN ('INTERNAL_STUDIO', 'PUBLIC_CUSTOMER')),
    plan_tier       TEXT NOT NULL DEFAULT 'FREE',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE users (
    user_uuid       UUID PRIMARY KEY,
    tenant_uuid     UUID NOT NULL REFERENCES tenants(tenant_uuid),
    auth_subject    TEXT UNIQUE, -- Supabase auth.uid() when deployed to cloud
    email           TEXT UNIQUE,
    role            TEXT NOT NULL CHECK (role IN ('FOUNDER_ADMIN', 'STUDIO_ARTIST', 'CUSTOMER', 'CREATOR')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Atomic transactional credit ledger (prevents double-spend races)
CREATE TABLE credit_ledger (
    entry_uuid      UUID PRIMARY KEY,
    tenant_uuid     UUID NOT NULL REFERENCES tenants(tenant_uuid),
    job_id          TEXT REFERENCES jobs(job_id),
    entry_type      TEXT NOT NULL CHECK (entry_type IN ('GRANT', 'PURCHASE', 'HOLD', 'SETTLE', 'REFUND', 'EXPIRE')),
    delta_credits   INTEGER NOT NULL, -- Negative for HOLD/EXPIRE, Positive for GRANT/REFUND
    idempotency_key TEXT NOT NULL UNIQUE,
    notes           TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### 3.2 Central Asset Library, Deduplicated Storage & Versioning
```sql
-- Global physical byte registry (NO user metadata or prompt stored here!)
CREATE TABLE file_blobs (
    blob_uuid       UUID PRIMARY KEY,
    sha256          TEXT NOT NULL UNIQUE,
    byte_size       BIGINT NOT NULL CHECK (byte_size >= 0),
    mime_type       TEXT NOT NULL,
    storage_backend TEXT NOT NULL, -- 'local_vault', 'cloudflare_r2', 'supabase'
    storage_key     TEXT NOT NULL UNIQUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE projects (
    project_uuid    UUID PRIMARY KEY,
    project_id      TEXT NOT NULL UNIQUE, -- PRJ-000001
    tenant_uuid     UUID NOT NULL REFERENCES tenants(tenant_uuid),
    name            TEXT NOT NULL,
    target_engine   TEXT NOT NULL DEFAULT 'Unity6_URP',
    description     TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'ARCHIVED')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE assets (
    asset_uuid      UUID PRIMARY KEY,
    asset_id        TEXT NOT NULL UNIQUE,       -- AST-VEH-000001
    legacy_asset_id TEXT UNIQUE,                -- Preserves VEH-BIKE-000001 cleanly
    tenant_uuid     UUID NOT NULL REFERENCES tenants(tenant_uuid),
    owner_user_uuid UUID NOT NULL REFERENCES users(user_uuid),
    visibility      TEXT NOT NULL DEFAULT 'PRIVATE' CHECK (visibility IN ('PRIVATE', 'TEAM', 'PUBLIC_MARKETPLACE')),
    category        TEXT NOT NULL,
    subtype         TEXT NOT NULL,
    name            TEXT NOT NULL,
    description     TEXT NOT NULL DEFAULT '',
    original_source TEXT NOT NULL,              -- AI_TEXT | AI_IMAGE | AI_MULTIVIEW | USER_UPLOAD | CC0_IMPORT | PARAMETRIC
    current_version TEXT,                       -- e.g. 'v002'
    approved_version TEXT,                      -- e.g. 'v001'
    status          TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'ARCHIVED', 'DELETED_SOFT')),
    is_favorite     BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    archived_at     TIMESTAMPTZ
);

CREATE TABLE asset_versions (
    version_uuid        UUID PRIMARY KEY,
    version_id          TEXT NOT NULL UNIQUE, -- VER-000001
    asset_uuid          UUID NOT NULL REFERENCES assets(asset_uuid) ON DELETE RESTRICT,
    parent_version_uuid UUID REFERENCES asset_versions(version_uuid),
    version_tag         TEXT NOT NULL,        -- v001, v002...
    version_kind        TEXT NOT NULL DEFAULT 'ORIGINAL' CHECK (version_kind IN ('ORIGINAL', 'MODIFIED', 'OPTIMIZED', 'APPROVED_SNAPSHOT')),
    lifecycle_state     TEXT NOT NULL,        -- DRAFT | PROCESSING | QA_PENDING | QA_FAILED | APPROVED | DEPRECATED
    ai_provider         TEXT NOT NULL,
    ai_model_name       TEXT,
    ai_model_version    TEXT,
    generation_prompt   TEXT NOT NULL DEFAULT '',
    assumptions_json    JSONB NOT NULL DEFAULT '[]',
    missing_views_json  JSONB NOT NULL DEFAULT '[]',
    license_spdx        TEXT NOT NULL DEFAULT 'MIT',
    commercial_ok       BOOLEAN NOT NULL DEFAULT TRUE,
    attribution_req     BOOLEAN NOT NULL DEFAULT FALSE,
    dimensions_json     JSONB,
    polycount_lod0      INTEGER,
    polycount_lod1      INTEGER,
    polycount_lod2      INTEGER,
    texture_info_json   JSONB,
    change_notes        TEXT NOT NULL DEFAULT '',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    approved_at         TIMESTAMPTZ,
    UNIQUE (asset_uuid, version_tag)
);

-- Tenant-scoped link from asset version to physical blob (prevents cross-tenant leakage!)
CREATE TABLE asset_files (
    file_uuid           UUID PRIMARY KEY,
    file_public_id      TEXT NOT NULL UNIQUE, -- REF-/TEX-/EXP- or file code
    tenant_uuid         UUID NOT NULL REFERENCES tenants(tenant_uuid),
    version_uuid        UUID NOT NULL REFERENCES asset_versions(version_uuid) ON DELETE CASCADE,
    blob_uuid           UUID NOT NULL REFERENCES file_blobs(blob_uuid),
    role                TEXT NOT NULL,        -- ref_image | raw_source | blend | glb | fbx | obj | texture | lod | collider | preview | report
    rel_path            TEXT NOT NULL,
    original_filename   TEXT NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE asset_dependencies (
    dep_uuid            UUID PRIMARY KEY,
    source_version_uuid UUID NOT NULL REFERENCES asset_versions(version_uuid) ON DELETE CASCADE,
    dependency_type     TEXT NOT NULL CHECK (dependency_type IN ('REF', 'TEX', 'MAT', 'CHILD_ASSET')),
    target_id           TEXT NOT NULL, -- REF-*, TEX-*, MAT-*, or AST-*
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE project_assets (
    link_uuid           UUID PRIMARY KEY,
    project_uuid        UUID NOT NULL REFERENCES projects(project_uuid) ON DELETE CASCADE,
    asset_uuid          UUID NOT NULL REFERENCES assets(asset_uuid) ON DELETE RESTRICT,
    pinned_version_tag  TEXT NOT NULL,
    notes               TEXT NOT NULL DEFAULT '',
    linked_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (project_uuid, asset_uuid)
);

CREATE TABLE collections (
    collection_uuid     UUID PRIMARY KEY,
    collection_id       TEXT NOT NULL UNIQUE, -- COL-000001
    tenant_uuid         UUID NOT NULL REFERENCES tenants(tenant_uuid),
    name                TEXT NOT NULL,
    description         TEXT NOT NULL DEFAULT '',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE collection_items (
    collection_uuid     UUID NOT NULL REFERENCES collections(collection_uuid) ON DELETE CASCADE,
    asset_uuid          UUID NOT NULL REFERENCES assets(asset_uuid) ON DELETE CASCADE,
    PRIMARY KEY (collection_uuid, asset_uuid)
);

CREATE TABLE exports (
    export_uuid         UUID PRIMARY KEY,
    export_id           TEXT NOT NULL UNIQUE, -- EXP-000001
    tenant_uuid         UUID NOT NULL REFERENCES tenants(tenant_uuid),
    asset_uuid          UUID NOT NULL REFERENCES assets(asset_uuid),
    version_tag         TEXT NOT NULL,
    export_target       TEXT NOT NULL, -- Unity6_URP | Blender | Web_GLB | FBX_ZIP
    manifest_json       JSONB NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### 3.3 AI Engine Registry, Subscription Plans, Quotas & Reset Timers
```sql
CREATE TABLE ai_engines (
    engine_id           TEXT PRIMARY KEY, -- hf_trellis, hf_hunyuan2mv, external_trellis2, meshy_v2, tripo_v3, polyhaven_cc0, blender_quadriflow
    display_name        TEXT NOT NULL,
    provider_type       TEXT NOT NULL CHECK (provider_type IN ('BUILT_IN_FREE', 'EXTERNAL_WEB_LINK', 'PAID_API', 'LOCAL_ENGINE', 'CLOUD_GPU')),
    official_url        TEXT NOT NULL,
    best_for_categories JSONB NOT NULL,   -- ["VEH", "PROP", ...]
    supports_text_to_3d BOOLEAN NOT NULL,
    supports_img_to_3d  BOOLEAN NOT NULL,
    supports_multiview  BOOLEAN NOT NULL,
    license_spdx        TEXT NOT NULL,
    commercial_ok       BOOLEAN NOT NULL,
    quality_tier        TEXT NOT NULL,    -- ULTRA | HIGH | MEDIUM | APPROX_FALLBACK
    workflow_tip        TEXT NOT NULL
);

CREATE TABLE provider_subscriptions (
    subscription_uuid   UUID PRIMARY KEY,
    tenant_uuid         UUID NOT NULL REFERENCES tenants(tenant_uuid),
    provider_key        TEXT NOT NULL,    -- hf_zerogpu | meshy | tripo | modal | runpod
    plan_name           TEXT NOT NULL,    -- Free ₹0 | HF PRO | Meshy Pro ($20/mo) | Tripo PayGo
    is_paid_plan        BOOLEAN NOT NULL DEFAULT FALSE,
    auth_configured     BOOLEAN NOT NULL DEFAULT FALSE,
    quota_unit          TEXT NOT NULL,    -- zerogpu_sec | credits | usd_cents
    quota_limit         INTEGER NOT NULL,
    quota_used          INTEGER NOT NULL DEFAULT 0,
    reset_interval      TEXT NOT NULL,    -- DAILY_24H | MONTHLY_BILLING | TOPUP_NONE
    quota_resets_at     TIMESTAMPTZ,      -- Powers live ticking countdown timer in UI!
    plan_expires_at     TIMESTAMPTZ,      -- Powers renewal / expiration alert in UI!
    estimated_cost_per_asset INTEGER NOT NULL DEFAULT 0,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### 3.4 Project Control Center & Automated Verification Schema
```sql
CREATE TABLE roadmap_phases (
    phase_code          TEXT PRIMARY KEY, -- PH1..PH8
    phase_order         INTEGER NOT NULL UNIQUE,
    title               TEXT NOT NULL,
    vision_summary      TEXT NOT NULL,
    required_gate_id    TEXT NOT NULL     -- G1..G8
);

CREATE TABLE roadmap_tasks (
    task_id             TEXT PRIMARY KEY, -- TSK-PH1-001
    phase_code          TEXT NOT NULL REFERENCES roadmap_phases(phase_code),
    milestone_group     TEXT NOT NULL,    -- Control Center module mapping (Asset Library, Marketplace, 3D Quality, etc.)
    title               TEXT NOT NULL,
    description         TEXT NOT NULL,
    status              TEXT NOT NULL CHECK (status IN (
                            'NOT_STARTED','PLANNED','IN_PROGRESS',
                            'IMPLEMENTED_NOT_VERIFIED','VERIFIED_COMPLETE',
                            'BLOCKED','NEEDS_REVIEW','DEPRECATED'
                        )),
    is_founder_gated    BOOLEAN NOT NULL DEFAULT FALSE,
    founder_gate_id     TEXT,             -- Non-null for financial/infra/legal milestones
    code_refs_json      JSONB NOT NULL DEFAULT '[]',
    auto_discovered     BOOLEAN NOT NULL DEFAULT FALSE,
    last_verified_at    TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE task_acceptance_criteria (
    criterion_id        UUID PRIMARY KEY,
    task_id             TEXT NOT NULL REFERENCES roadmap_tasks(task_id) ON DELETE CASCADE,
    criterion_label     TEXT NOT NULL,
    verifier_type       TEXT NOT NULL, -- PYTEST | HTTP_PROBE | VAULT_AUDIT | BLENDER_QA | MANUAL_FOUNDER
    verifier_target     TEXT NOT NULL, -- e.g. 'tests/test_asset_library.py::test_save_close_reopen_search_and_reuse_across_subprocesses'
    is_mandatory        BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE task_dependencies (
    task_id             TEXT NOT NULL REFERENCES roadmap_tasks(task_id) ON DELETE CASCADE,
    depends_on_task_id  TEXT NOT NULL REFERENCES roadmap_tasks(task_id) ON DELETE RESTRICT,
    PRIMARY KEY (task_id, depends_on_task_id)
);

CREATE TABLE verification_runs (
    run_uuid            UUID PRIMARY KEY,
    triggered_by        TEXT NOT NULL, -- CLI | DASHBOARD | SCHEDULED | CI
    git_commit_sha      TEXT,
    overall_pass        BOOLEAN NOT NULL,
    summary_json        JSONB NOT NULL,
    started_at          TIMESTAMPTZ NOT NULL,
    finished_at         TIMESTAMPTZ
);

CREATE TABLE verification_evidence (
    evidence_uuid       UUID PRIMARY KEY,
    run_uuid            UUID NOT NULL REFERENCES verification_runs(run_uuid) ON DELETE CASCADE,
    task_id             TEXT NOT NULL REFERENCES roadmap_tasks(task_id) ON DELETE CASCADE,
    criterion_id        UUID REFERENCES task_acceptance_criteria(criterion_id),
    passed              BOOLEAN NOT NULL,
    actual_output_excerpt TEXT NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE task_status_history (
    history_uuid        UUID PRIMARY KEY,
    task_id             TEXT NOT NULL REFERENCES roadmap_tasks(task_id) ON DELETE CASCADE,
    old_status          TEXT,
    new_status          TEXT NOT NULL,
    reason              TEXT NOT NULL,
    run_uuid            UUID REFERENCES verification_runs(run_uuid),
    changed_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE founder_approvals (
    gate_id             TEXT PRIMARY KEY, -- G0..G8
    title               TEXT NOT NULL,
    decision            TEXT NOT NULL DEFAULT 'PENDING' CHECK (decision IN ('PENDING','APPROVED','REJECTED','REVISION_REQUESTED')),
    decided_by          TEXT,
    notes               TEXT NOT NULL DEFAULT '',
    decided_at          TIMESTAMPTZ
);

CREATE TABLE progress_snapshots (
    snapshot_uuid       UUID PRIMARY KEY,
    total_tasks         INTEGER NOT NULL,
    implemented_tasks   INTEGER NOT NULL, -- IMPLEMENTED_NOT_VERIFIED + VERIFIED_COMPLETE
    verified_tasks      INTEGER NOT NULL, -- Strictly VERIFIED_COMPLETE only
    blocked_tasks       INTEGER NOT NULL,
    implementation_pct  NUMERIC(5,2) NOT NULL,
    verified_pct        NUMERIC(5,2) NOT NULL,
    captured_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

---

## 4. Row-Level Security (RLS) Policy Rules (Cloud / Supabase Phase)
- `assets`, `asset_versions`, `asset_files`, `projects`, `collections`, `exports`, `credit_ledger`:
  - `SELECT / INSERT / UPDATE`: restricted to `tenant_uuid = auth.jwt()->>'tenant_uuid'` (or `visibility = 'PUBLIC_MARKETPLACE'` / purchased license row for read-only marketplace preview).
- `roadmap_*`, `verification_*`, `founder_approvals`, `ai_engines`:
  - **ZERO public customer access (`role IN ('FOUNDER_ADMIN')` only).**
- `file_blobs`:
  - Accessible **only** via backend service role; frontend never sees direct `storage_key` paths.
