# TECHNICAL DECISIONS (ADRs) — Unified v3.0 Architecture

> Every key decision includes alternatives rejected and **reversibility paths** so the platform stays adaptable.

---

### ADR-001: Modular Monolith + Separate Worker Container (Instead of Microservices)
- **Decision:** Keep FastAPI web API, Auth, Asset Vault, Control Center, and Credit Ledger in one cleanly separated Python package (`studio3d`), deploying one stateless API container and one background Worker container.
- **Rejected Alternative:** 7+ separate microservices (User service, Asset service, Billing service, Queue service, Control Center service) with distributed tracing/message-mesh complexity.
- **Why:** Prevents network serialization overhead, enables atomic SQL transactions across `assets + credit_ledger + jobs`, and keeps deployment feasible for a solo founder / small team.
- **Reversibility:** Domain folders (`generation/`, `registry/`, `qa/`, `web/`, `unity_bridge/`) already share clean service boundaries and can be extracted into standalone FastAPI apps anytime without DB rewrites.

### ADR-002: Cloudflare R2 + Supabase Postgres/Auth (Instead of Supabase Storage for Large 3D Binaries)
- **Decision:** Abstract object storage behind `StorageAdapter` — keep **Local Vault (`D:\3DAssetVault`)** for Studio Mode A, use **Cloudflare R2 (S3-compatible, `$0` egress)** for Cloud Mode B blobs, while using **Supabase strictly for PostgreSQL + RLS + Auth**.
- **Rejected Alternative:** Storing multi-MB `.glb`/`.blend` files and 2K PNG maps directly in Supabase Storage (`5 GB` free / `250 GB` Pro limit, `$0.09/GB` egress overage).
- **Why:** 3D model viewports download `.glb` files repeatedly; zero egress billing protects SaaS unit economics cleanly.
- **Reversibility:** `StorageAdapter` isolates S3/R2 calls so swapping to AWS S3, MinIO, or Supabase Storage is a config + credential swap.

### ADR-003: Dual-Format Permanent Identity Preserving Legacy Studio3D Codes
- **Decision:** Keep immutable `UUID` PKs + generate human-readable IDs (`AST`, `PRJ`, `JOB`, `REF`, `TEX`, `MAT`, `VER`, `COL`, `EXP`, `TSK`), AND add a unique `legacy_asset_id` mapping so existing Vault IDs (`VEH-BIKE-000001`, `VEH-BIKE-000002`, `VEH-BIKE-000005`, `ANIM-DOG-000001`) remain valid forever with zero data migration loss.
- **Rejected Alternative:** Renaming existing `D:\3DAssetVault` directories or forcing `AST-*` breaks on Unity references and Vault SHA-256 manifests.
- **Reversibility:** Dual indexes allow UI search on either `AST-*` or legacy category codes seamlessly.

### ADR-004: Tenant-Isolated SHA-256 Deduplication (`file_blobs` vs `asset_files`)
- **Decision:** Store each physical byte sequence once by SHA-256 inside `file_blobs` (internal backend only), while tenant permissions, filenames, and signed URL grants live strictly in `asset_files`.
- **Rejected Alternative:** Directly exposing `/blobs/<sha256>` paths or skipping deduplication.
- **Why:** Achieves zero storage waste across versions & projects while guaranteeing Tenant B can never infer what Tenant A uploaded or obtain Tenant A's signed links.
- **Reversibility:** Standard relational split; reversible per storage bucket prefix cleanly.

### ADR-005: Tripo v3 / Self-Hosted `L4` GPUs Ahead of Paid Meshy Lock-In
- **Decision:** Keep Meshy API v2 supported via adapter (since Prompt 1 specified it as Candidate #1), **while prioritizing free HF Multi-View (`TRELLIS`, `Hunyuan3D-2mv`) locally** and treating **Tripo v3** (native multi-view + quad mesh + pay-as-you-go `$0.01/credit` with no monthly expiration) or **Modal/RunPod `L4`** as equal/superior scaling candidates behind `AI3DProviderAdapter`.
- **Why:** Protects against provider price hikes, supports multi-view directly, and preserves ₹0 local studio operation.
- **Reversibility:** Pure interface-based adapter registry (`GenerationRouter`).

### ADR-006: Clean 4-Hub UI Progressive Disclosure + Focused `Engines & Plans` Tracker
- **Decision:** Consolidate 8 flat tabs into **4 clean top-level hubs** (`Workspace`, `Asset Vault`, `Engines & Plans`, `Project Control Center`) plus a `System & Ops` drawer, exposing live provider quotas and reset countdowns in `Engines & Plans`.
- **Rejected Alternative:** Adding 14+ separate ungrouped Control Center & Subscription pages onto the top nav bar.
- **Why:** Keeps everyday 3D generation Tripo-simple while putting detailed governance and quotas one click away.

### ADR-007: Non-Inflated Dual-Metric Verification in Project Control Center
- **Decision:** Separate **`Implementation %`** (`IMPLEMENTED_NOT_VERIFIED + VERIFIED_COMPLETE`) from **`Verified %`** (`VERIFIED_COMPLETE` backed by actual passing `VerificationRun` rows), and enforce automated regression reopening + locked Founder Gates (`G0`–`G8`).
- **Why:** Prevents false confidence ("button exists != working feature") and enforces disciplined quality across all 8 phases.

### ADR-008: Progressive Frontend Migration Path (Clean Vanilla ES Modules -> React + TS + R3F)
- **Decision:** Cleanly evolve existing FastAPI-served static UI first (`G2`–`G3` clean 4-Hub upgrade), then introduce **React + TypeScript + Vite + React Three Fiber (`R3F`)** before launching public customer checkout & multi-tenant UI (`G4`–`G6`), keeping the FastAPI REST API unchanged across both.
- **Why:** Zero disruption to working `http://127.0.0.1:8765` Studio workflows while preparing clean TypeScript components for the public SaaS portal.
