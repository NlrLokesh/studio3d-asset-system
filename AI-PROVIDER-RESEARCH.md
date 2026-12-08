# AI PROVIDER & ENGINE RESEARCH — Official Capabilities, Quotas & Licenses

> **Methodology:** Every endpoint, credit figure, quota rule, and license caveat below was researched directly from live documentation during Phase 0 (`2026-12-08`). Items not verified are explicitly flagged for re-verification at subscription time.

---

## 1. Free / Open-Source Engines (Built-In ₹0 Tier & Self-Host Candidates)

### A. Hugging Face ZeroGPU + Free Community Spaces
*Already integrated in `src/studio3d/generation/backends.py` + vault auth in `hf_auth.py`.*

- **Quota Mechanics (Verified via Hugging Face Docs):**
  - Anonymous/Unauthenticated callers hit tight shared IP queue limits (`~60s` default reservation per call, frequent `ZeroGPU quota exceeded` blocks).
  - **Free HF Account Token (`HF_TOKEN`):** Removes anonymous shared IP contention cleanly.
  - **Hugging Face PRO Subscription:** Grants **25 minutes (`1,500 seconds`) per day** of shared ZeroGPU allocation, resetting on a rolling **24-hour cycle**. Note: quota deducts **reserved execution slot time**, not actual completion speed; `xlarge` GPU configurations consume quota at a **2× multiplier**.
- **Built-In / Recommended Spaces:**
  1. **`trellis-community/TRELLIS` (Multi-View / Single Image):**
     - *Endpoints:* `/preprocess_images` + `multiimages` (plus single-image fallback).
     - *License Warning (Verified):* Core **TRELLIS** weights/code are **MIT**, **HOWEVER** specific mesh extraction / Gaussian rendering helpers (`nvdiffrast`) carry restrictive NVIDIA source licenses. Self-hosting commercially requires swapping `nvdiffrast` cleanly or running clean commercial alternatives.
  2. **`tencent/Hunyuan3D-2mv` (Multi-View — Front/Back/Left/Right):**
     - *Endpoint:* `/generation_all` (`mv_image_front`, `mv_image_back`, `mv_image_left`, `mv_image_right`).
     - *License Warning (Verified):* **Tencent Hunyuan Community License** (NOT MIT/Apache-2.0) — permits commercial use up to MAU/revenue thresholds (commonly 1M MAU), requires separate license beyond scale, forbids trademark confusion, and contains regional/EU/UK/KR clauses requiring legal review before SaaS resale.
  3. **`TencentARC/InstantMesh` & `frogleo/Image-to-3D`:** Fast single-image backups; `frogleo` outputs raw untextured `.obj` (cleaned automatically via our Blender 5.3 `Quadriflow` retopo pass).
  4. **`microsoft/TRELLIS.2` (External Web Space Link):** Highest-detail web UI when downloaded manually and fed through `external_import` -> Blender 5.3 QA.

### B. Free Real-World CC0 Reference & Matching (`src/studio3d/generation/real_world_matcher.py`)
- **Poly Haven API (`api.polyhaven.com`):** Pure **CC0 (Public Domain)** real-world scanned 3D models & textures.
- **ambientCG:** Pure **CC0** PBR material packs.
- **Wikipedia Specs Lookup:** Free real-world dimensional grounding (e.g., wheelbase / length).
- **Sketchfab Search:** Mixed licenses (**CC-BY**, commercial restrictions) — strictly advisory/filtered, never unmarked.

---

## 2. Commercial API Providers (Paid SaaS Candidates — Adapters Only, Not Locked In)

### A. Meshy API v2 (`https://api.meshy.ai`)
*Candidate #1 from Master Bootstrap Prompt v1.0.*
- **Verified Capabilities & Endpoints:**
  - **Text-to-3D:** `POST /openapi/v2/text-to-3d` — Two-stage flow (`mode: "preview"` untextured mesh -> `mode: "refine"` textured mesh).
  - **Image-to-3D:** `POST /openapi/v2/image-to-3d` — Direct URL or base64 data URI.
- **Pricing & Subscription Requirements (Verified):**
  - **Free tier (`$0/mo`, 100 credits/mo):** No commercial private rights (`CC BY 4.0` attribution required) and **NO API keys**.
  - **Pro Plan (`$20/mo`, 1,000 credits/mo):** Unlocks API keys, private commercial rights, and 10 concurrent tasks.
  - **Studio (`$70/mo`, 5,500 credits/mo base)** & higher tiers (`Premium $40/mo` 3,000 credits, `Ultra $100/mo` 8,000 credits) scale credit pools & concurrency (`30`/`60`/`100` concurrent tasks).
  - **Per-Task Cost:** Standard requests start around **30 credits**, with surcharges (`+5` to `+10`) for Ultra geometry/low-poly toggles; unused monthly credits **expire** at cycle reset.
- **Rate Limits & Webhooks (Verified):**
  - 20 RPS (`Pro`–`Ultra`), 100 RPS (`Enterprise`); HTTP `429` with `Retry-After`.
  - Webhooks over HTTPS verify `X-MESHY-API-WEBHOOK-SECRET-KEY`; supports up to 5 active endpoints with retries on failure.

### B. Tripo AI API (`v3` REST API)
*Candidate #2 — Strongest Multi-View + Quad-Mesh + Auto-Rigging feature alignment.*
- **Verified Capabilities & Endpoints:**
  - **Text-to-3D:** `POST /v3/generation/text-to-3D`
  - **Image-to-3D:** `POST /v3/generation/image-to-3D`
  - **Multiview-to-3D:** `POST /v3/generation/multiview-to-3D` (native multi-angle support!)
  - **Formats Exported:** `GLB`, `FBX`, `OBJ`, `USDZ`, `STL`.
- **Pricing & Credit Mechanics (Verified):**
  - Pay-as-you-go credit top-up baseline (`1 credit = $0.01 USD`).
  - Credits are **frozen at submission** and **automatically refunded on failure/cancellation**.
  - Base generation: **10–40 credits** untextured / **20–50 credits** textured; surcharges for *Detailed Texture* (`+10`), *Quad Mesh* (`+5`), *Smart Low-Poly* (`+10–30`), *Generate in Parts* (`+20–30`), *Auto Rigging* (`~20–25`), *Animation Retargeting* (`~10`).

---

## 3. Recommended Provider Comparison Matrix for Studio3D UI (`Engines & Plans`)

| Engine / Source | Type | Best Used For | Multi-View? | Plan / Cost Model | License Safety |
| :--- | :--- | :--- | :---: | :--- | :--- |
| **Blender Parametric (`builders.py`)** | Local | Game vehicles (separated wheels/forks), low-poly buildings/props | Prompt/Params | ₹0 Unlimited | Custom Original (`100% Own`) |
| **Poly Haven (`CC0`)** | Free API | Furniture, props, foliage, workshop/room assets | Ready 3D | ₹0 Unlimited | **CC0** (`Public Domain`) |
| **`trellis-community/TRELLIS`** | Free HF | Balanced props, statues, vehicles with multi-photo input | Yes | ₹0 Free (Quota) / HF PRO | **MIT** weights *(verify `nvdiffrast` before self-host)* |
| **`tencent/Hunyuan3D-2mv`** | Free HF | 4-angle characters, animals, detailed vehicles | Yes (4 slots) | ₹0 Free (Quota) / HF PRO | **Community License** (`<1M MAU` / review terms) |
| **`microsoft/TRELLIS.2` (Web)** | Ext Link | Highest free detail via manual GLB -> Blender QA | Single/Ext | ₹0 Web Quota | Verify space terms |
| **Tripo v3 API *(Future G3+)*** | Paid API | Fast multi-view SaaS generation, quad mesh, auto-rigging | Yes (Native) | ~$0.20–$0.60+ / asset | Commercial *(verify active TOS)* |
| **Meshy API v2 *(Future G3+)*** | Paid API | Two-stage preview -> refine SaaS Text/Image-to-3D | API v2 Text/Img | $20/mo+ (`~$0.60` std asset) | Commercial on Pro+ *(verify active TOS)* |

---

## 4. Known Unknowns & Verification Checkpoints Before Subscribing
1. Actual live queue wait duration on free Hugging Face ZeroGPU varies with global demand; time-to-complete is measured dynamically in `jobs` telemetry.
2. Exact current USD/credit per model version (`Meshy-4` / `Meshy-5` vs `Tripo H3.5`) must be re-fetched via provider balance/docs before enabling `allow_paid_apis = true` at Gate `G3`/`G6`.
3. Self-hosted `TRELLIS` Docker pipeline must verify replacement of any NVIDIA Source Code License dependencies (`nvdiffrast`) with open-source rasterizers before public SaaS hosting in Phase 6.
