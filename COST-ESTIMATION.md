# COST ESTIMATION — ₹0 Local Studio vs Cloud SaaS & Hybrid GPU Break-Even

> **Integrity Rule:** All external figures below come directly from verified documentation checked on `2026-12-08`. Variable/volatile rates are explicitly flagged as approximate estimates — confirm live pricing tables before enabling paid SaaS tiers at Gates `G3`/`G6`.

---

## 1. Monthly Fixed & Per-Asset Infrastructure Costs Across Stages

### Stage A — Mode A: Local Production Studio (`Current State`)
| Component | Provider | Monthly Cost | Per-Asset Cost | Notes |
| :--- | :--- | :---: | :---: | :--- |
| Backend + 3D UI | Local FastAPI + Vanilla/R3F | **$0 (₹0)** | $0 | Runs on localhost (`127.0.0.1:8765`) |
| Database + Storage | SQLite WAL + `D:\3DAssetVault` | **$0 (₹0)** | $0 | `189.71 GB` free verified |
| Blender QA & Bake | Blender `5.3.0` local | **$0 (₹0)** | $0 | Zero per-seat licenses |
| AI Photo-to-3D | Free HF ZeroGPU + Free Token | **$0 (₹0)** | $0 | Subject to daily queue limits (`allow_paid_apis = false`) |
| Real-World CC0 | Poly Haven / ambientCG / Wiki | **$0 (₹0)** | $0 | Open CC0 assets |
| **Total Mode A** | — | **$0 / month** | **$0** | **Sustainable permanently for internal game production.** |

---

### Stage B — Optional Pro AI Acceleration (Still Personal / Studio Team)
If upgrading AI generation speed/consistency without launching full public SaaS yet:
- **Hugging Face PRO *(Optional)*:** ~**25 mins (`1,500s`) / day** ZeroGPU allocation (shared NVIDIA GPUs; ~`15–25` single/multi-view generations per day depending on reserved `@spaces.GPU` duration & 2× multiplier on large pools).
- **Tripo API Pay-As-You-Go *(Candidate Paid API)*:** Baseline `1 credit = $0.01 USD`. Textured Single/Multiview generation is **~30–50 credits (`$0.30–$0.50` / asset)**, plus `+5` Quad Mesh (`+$0.05`), `+20–25` Auto-Rig (`+$0.20–$0.25`). Unused credits don't forcibly reset on top-ups; failures auto-refund.
- **Meshy Pro Plan *(Candidate Paid API)*:** **$20 / month** (`1,000` monthly credits, non-rolling, unlocks API v2 keys & private commercial rights, ~`10` concurrent tasks). At **~30–40 credits** per asset, equals ~**25–33 standard assets/mo** (~**`$0.60–$0.80` / asset**). *Note: Credits expire at billing cycle reset.*

---

### Stage C — Cloud Self-Hosted Open-Source GPU vs Paid APIs (Phase 3 / Phase 6)
Assume a single `TRELLIS` or `Hunyuan3D-2` inference + export runs ~`45–90 seconds` on an **NVIDIA L4 (24 GB)** GPU:
- **Modal L4 (`~$0.80/hr`):** `60 sec` = **~$0.013** (+ small CPU/RAM overhead `~$0.002–$0.005`), **~`$0.02–$0.03` per raw mesh**.
- **RunPod Serverless L4/24GB (`~$0.75/hr`):** `60 sec` = **~$0.0125**, plus cold-start container warm overhead.
- **Takeaway:** Self-hosted serverless `L4` inference is **10×–25× cheaper per asset (`~$0.02–$0.04`)** than Commercial APIs (`~$0.30–$0.80`), **ONCE volume justifies maintaining Docker GPU workers & swapping non-commercial dependencies (`nvdiffrast`)**. Start SaaS pilots with Pay-As-You-Go APIs first (`$0` maintenance), then switch heavy volume to Modal/RunPod at Phase 3/6!

---

## 2. Cloud Hosting & Storage Scaling Math (Mode B Public SaaS)

### Scenario 1 — Low-Traffic Public Pilot (`100` Users, `500` Assets Stored `~10 MB avg` = `5 GB`, `100 GB/mo` 3D Viewer Downloads)
| Layer | Recommended Stack | Free Tier Coverage | Expected Monthly Bill |
| :--- | :--- | :--- | :---: |
| **DB + Auth + RLS** | **Supabase Free -> Pro** | Free: `500 MB` DB (pauses if inactive 7d) / Pro: **`$25/mo`** (`8 GB` DB, 100k MAU, Spend Cap on) | **`$0`–`$25`** |
| **Object Storage & 3D Egress** | **Cloudflare R2** *(vs Supabase Storage)* | **`10 GB` storage + UNLIMITED Egress Free** *(Supabase Free would hit 5 GB egress cap & fail!)* | **`$0.00`** |
| **FastAPI + Blender Worker** | **Fly.io Machines** *(auto-stop/start)* or Cloud Run Jobs | Pay-per-second when Blender processes uploads | **`$0`–`$10`** |
| **AI Generation Credits** | Pass-through user credits (`Tripo` / `Meshy` / `L4`) | Paid strictly out of user credit purchases (`allow_paid_apis` ceiling) | **Variable (Margin-Positive)** |
| **Fixed Infra Subtotal** | — | — | **~$0–$35 / mo** *(before AI usage)* |

### Scenario 2 — Growing SaaS (`1,000` Active Users, `10,000` Assets `~100 GB`, `1.5 TB/mo` Viewer Egress)
- **Why R2 Wins Massively Here:**
  - On **Supabase Pro (`250 GB` included, `$0.09/GB` overage)**: `1,500 GB - 250 GB` = `1,250 GB × $0.09` = **`$112.50 / mo` extra in egress fees alone**.
  - On **Cloudflare R2 (`10 GB` free, `$0.015/GB` storage, `$0` egress)**: `90 GB × $0.015` = **`$1.35 / mo` total for storage & 1.5 TB egress**!
- **Savings:** Over **`$110+/mo`** saved immediately just by choosing R2 behind `StorageAdapter`.

---

## 3. Hidden / Volatile Cost Risks Requiring Founder Gates
1. **Unbounded AI retries:** Always cap max automatic retries on paid APIs (`max_retries = 1` for paid vs `2` for free) so failed cloud providers don't double-charge.
2. **Oversized Raw Uploads:** Always compress web preview `.glb` targets (`< 3–5 MB`) to cut both storage GB and mobile browser RAM crashes.
3. **Currency & Tier Shifts:** Meshy, Tripo, Supabase, and R2 tariffs change independently — monitor via the **Engines, Plans & Quotas Hub** with automated spend alerts.
