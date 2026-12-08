# DEVELOPMENT ROADMAP — Unified Vision (`Phases 1–8`), Honest Audit & Approval Gates

> **Governance:** Sequential phase execution with mandatory **Founder Approval Gates (`G0`–`G8`)**.  
> **Rule:** Never mark future/untested features as verified complete. Technical verifiers update `VERIFIED COMPLETE` automatically ONLY when real acceptance tests pass; financial, infra, legal, and launch decisions stay locked behind Founder Gates.

---

## 1. Local Studio Legacy Lineage (`Studio3D v0.1 – v0.9.6`)

The local Mode A studio foundation (`D:\3DAssetVault` + Blender `5.3.0` + Unity `6000.3.29f1` + `hf_zerogpu` + Three.js Viewport Stage + Quadriflow + Antigravity MCP + GitHub Pages showcase) passed **`44/44` offline/Blender/Unity tests** (`task-1657`) + **`3/3` dashboard/catalog tests** (`task-1571`) and `studio3d vault audit` (`13` versions, `244` files verified healthy on `2026-12-08`).

Now **Ultra Master Prompt v3.0** unifies that working core with your full 8-Phase Dual-Platform, Central Asset Library, Engine/Plan Tracker, and Auto-Verified Project Control Center vision.

---

## 2. Honest Phase 1–8 Baseline Classification (Audit Date: `2026-12-08`)

> Below is the honest, non-inflated classification used to seed the **Project Control Center** database at **Gate `G2`** (no manual faked checkmarks!):

### PHASE 1 — EXISTING 3D STUDIO FOUNDATION
| Sub-Feature | Honest Initial Classification | Verified Evidence / Honest Gap |
| :--- | :--- | :--- |
| Existing project audit | `VERIFIED COMPLETE` | Phase 0 hardware/code/vault audit completed `2026-12-08` |
| Existing Blender integration | `VERIFIED COMPLETE` | `Blender 5.3.0` tested across `test_blender_engine.py` & `test_expansion_and_reliability.py` |
| Python automation | `VERIFIED COMPLETE` | CLI + FastAPI + `ProductionPipeline` verified (`47/47` tests across split runs) |
| Text-to-3D workflow | `PARTIAL` *(Parametric only)* | Parametric/recipe text works locally; true neural AI Text-to-3D (`Meshy`/`Tripo`) not wired |
| Image-to-3D workflow | `VERIFIED COMPLETE` *(HF Free)* | Multi-view + single-image `hf_zerogpu` verified (`test_generation_router.py`) |
| Reference image management | `VERIFIED COMPLETE` | Turnaround auto-crop & vault `refs/` verified (`test_prepare_reference_image_autocrops_turnaround_grid`) |
| Real 3D mesh generation | `VERIFIED COMPLETE` | Blender parametric + `hf_zerogpu` + `external_import` verified |
| Texture generation | `VERIFIED COMPLETE` *(Local Cycles/URP)* | Cycles PBR baking & URP MaskMap verified (`test_urp_mask_map_channel_packing`) |
| Material management | `PARTIAL` | Blender material count budget & fallback materials exist; standalone `MAT-*` DB catalog missing |
| 3D model import / export | `VERIFIED COMPLETE` | `.glb`/`.obj`/`.fbx`/`.blend` + Unity packaging verified; `EXP-*` standalone table missing |
| Interactive 3D viewer | `IMPLEMENTED — NOT VERIFIED` *(Live WebGL E2E)* | `importmap` + Three.js syntax/HTML/GLB endpoints pass `200 OK`; real Chrome WebGL click-drag unverified (Chrome remote debug off) |
| Error handling & history | `PARTIAL` | SQLite `jobs` & `asset_events` work; UI needs cleaner 4-Hub filtering & user-friendly error banners |

### PHASE 2 — PROFESSIONAL 3D PRODUCTION
| Sub-Feature | Honest Classification | Notes / Target Work |
| :--- | :--- | :--- |
| Geometry validation, PBR, UV, LODs, Colliders, Multi-angle PNG previews, Retopo (`Quadriflow`) | `PARTIAL / VERIFIED CORE` | Verified for current Blender pipeline; missing `bmesh` non-manifold/hole auto-repair (`TSK-PH2-MANIFOLD`) |
| Texture inspection in Web UI | `NOT STARTED` | Currently view-only turnaround PNGs; needs channel switcher (`Albedo/AO/Metallic/Normal`) |
| Rigging & Animation workflow | `NOT STARTED` | Empty `rigs/` directory exists cleanly; armature/animation pipeline unbuilt |
| Automated QA & Human Approval | `VERIFIED COMPLETE` *(Local)* | `validate_blender_output()` + `APPROVED`/`QA_PENDING` states tested |

### PHASE 3 — AI GENERATION INFRASTRUCTURE
| Sub-Feature | Honest Classification | Notes / Target Work |
| :--- | :--- | :--- |
| Adapter abstraction & quota guard | `VERIFIED COMPLETE` *(Free HF)* | `GenerationRouter` + `hf_auth.py` vault token (`allow_paid_apis = false`) |
| **Engines, Plans & Reset Countdown UI** | `NOT STARTED` | Needs `ai_engines` + `provider_subscriptions` tables + live countdown timers + external link advisor |
| Commercial adapters (`Meshy` / `Tripo`) | `NOT STARTED` | Researched in `AI-PROVIDER-RESEARCH.md`; pending Founder approval & API keys |
| Durable Cloud Queue + Cloud GPUs (`Modal`/`RunPod`) + A/B Benchmark | `NOT STARTED` | SQLite single-node `jobs` exists locally; Redis/Postgres queue + GPU containers unbuilt |

### PHASE 4 — PERMANENT ASSET LIBRARY
| Sub-Feature | Honest Classification | Notes / Target Work |
| :--- | :--- | :--- |
| UUID + Readable IDs + Versions + Checksums + Search + Backup/Audit | `VERIFIED COMPLETE` *(Local)* | Verified by `test_asset_library.py` & `studio3d vault audit` (`244` files OK) |
| Standardized `AST/PRJ/JOB/REF/TEX/MAT/VER/COL/EXP` prefixes + Collections + Favorites + Where-Used UI + License SPDX + Multi-tenant `file_blobs` | `PARTIAL / MISSING` | Currently uses category codes (`VEH-BIKE-*`) & text `project_usages`; needs normalized `projects`, `collections`, `asset_dependencies`, `file_blobs`, `license_spdx` |

### PHASES 5, 6, 7 & 8 — PUBLIC MARKETPLACE, OWN AI, CREATOR PORTAL & BUSINESS EXPANSION
- **Honest Classification:** **`NOT STARTED (0%)`** across all customer auth/RLS, shopping cart, payment webhooks, custom AI training/GPU datasets, creator payouts, and enterprise subscription tiers. Remains cleanly **UNCHECKED** until built and verified.

---

## 3. Step-by-Step Build Roadmap & Founder Gates (`G0`–`G8`)

| Gate | Implementation Phase | Concrete Deliverables | Automated Acceptance Tests Required Before Advancing |
| :---: | :--- | :--- | :--- |
| **`G0`** | **Phase 0: Discovery & Architecture *(CURRENT)*** | 10 architecture/spec docs + verified environment/test/vault baseline | Full pytest baseline + live research cited (`COMPLETE`) |
| **`G1`** | **Founder Architecture Sign-Off** | Founder confirms: (1) Upgrade current Studio UI/DB first vs separate cloud repo, (2) Cloudflare R2 + Supabase architecture, (3) Priority of Phase 1–2 Control Center + Engine Hub | **Explicit Founder Approval Required** |
| **`G2`** | **Unified DB + Engine Registry + Project Control Center Backend** | Add non-destructive SQL migrations (`ai_engines`, `provider_subscriptions`, `roadmap_*`, `verification_*`, `projects`, `collections`, `file_blobs`, `license_spdx`) + live Verifier Service running `pytest`/QA/HTTP/vault probes automatically | 1) Seed Phases 1–8 honestly (zero inflated checks); 2) Verifier toggles `IMPLEMENTED_NOT_VERIFIED` -> `VERIFIED_COMPLETE` on real test pass & reopens on injected failure; 3) Vault data zero loss |
| **`G3`** | **Clean 4-Hub UI + `Engines & Plans` + `Project Control Center` View** | Refactor Studio UI into `Workspace`, `Asset Vault`, `Engines & Plans` (best-output links, plan cards, live ticking reset countdown timers), `Project Control Center` (14 interactive modules + evidence drawer), and `⚙ System` drawer + headless Playwright E2E test suite! | Playwright Chromium headless verification: zero console errors, Three.js WebGL renders, `Textured/Clay/Wireframe` toggles work, Control Center displays real verified vs unverified percentages |
| **`G4`** | **Phase 2–3 Pro 3D & AI Pipeline Upgrade** | Non-manifold `bmesh` auto-repair, Web UI texture channel inspector, Blender `--disable-autoexec` security hardening, optional Meshy/Tripo adapter skeletons behind spend guard, Draco/mobile GLB optimization | All 10 Central Asset Library Acceptance Scenarios + Blender non-manifold + Mobile `< 3 MB` GLB verification pass automatically |
| **`G5`** | **Cloud SaaS Core (Supabase Auth + Postgres RLS + Cloudflare R2 + Credit Ledger)** | React + TS + R3F frontend portal, JWT/RLS isolation, `HOLD -> SETTLE / REFUND` atomic credit ledger, signed downloads, tenant-isolated SHA-256 deduplication | Cross-tenant access denied (`403/404`), 10-thread credit concurrency double-spend test (`1` succeeds / `9` fail), Control Center invisible to public customers |
| **`G6`** | **Public Marketplace, Payments & Security Audit** | Cart, checkout, webhook HMAC signature verification, customer library, reviews, rate-limiting & Turnstile anti-bot checks *(Paid/Legal Founder Lock)* | Payment sandbox + forged HMAC webhook rejection (`401`) + security penetration checks |
| **`G7`–`G8`** | **Own AI / Cloud GPUs, Creator Marketplace & Enterprise Scaling** | Modal/RunPod serverless GPU pipeline (commercial-clean weights), Creator onboarding/commissions/payouts, Enterprise API keys & subscriptions | Scale GPU benchmark + payout ledger reconciliation + legal license audit |

---

## 4. Mandatory 16 Acceptance Scenarios (Central Vault + Platform Integrity)
Every implementation phase from `G2` onward appends automated checks into the Control Center Verifier for:
1–10. **Central Asset Library Core:** Mint permanent motorcycle ID (`AST`/`VEH-BIKE`) -> create `v002` preserving `v001` & asset ID -> attach to 2 `PRJ` projects -> retrieve by ID -> filter by category/tag -> export model + textures (`EXP`) -> archive without deleting history -> block unauthorized user (`403`) -> detect identical file via SHA-256 -> inspect Where-Used across projects.
11. **Dual Metric Separation:** Ensure a dummy `IMPLEMENTED_NOT_VERIFIED` task **never** raises `Verified %` until its automated verifier passes.
12. **Auto-Regression Reopen:** Breaking a verified test flips its Control Center status from `VERIFIED COMPLETE` to `BLOCKED` / `NEEDS REVIEW` with failure logs preserved.
13. **Credit Double-Spend Protection:** Concurrent generation calls cannot spend negative/duplicate credits.
14. **Webhook Tamper Rejection:** Missing/bad HMAC header fails cleanly (`401`).
15. **Multi-Tenant Dedup Isolation:** Identical uploads by Tenant A & B deduplicate `file_blobs` cleanly without leaking names/URLs.
16. **Sandboxed Blender Mesh Hardening:** Malicious upload or oversized mesh safely aborts without host impact and triggers automated QA report.
