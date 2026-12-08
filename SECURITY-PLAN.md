# SECURITY PLAN — Multi-Tenant SaaS, Financial Integrity & Blender Sandboxing

> **Phase 0 Security Design (`Gate G0`)** — Ensures strict separation between Internal Studio and Public SaaS, financial safety, and safe 3D file processing.

---

## 1. Threat Model & Core Defenses

| Threat Vector | Impact | Mandatory Mitigation Control |
| :--- | :--- | :--- |
| **Public user accessing internal assets or Control Center** | Intellectual property & roadmap leak | Separate JWT claims/roles (`FOUNDER_ADMIN` vs `CUSTOMER`), deny all `/api/control-center/*` & `/api/storage/*` & `INTERNAL_STUDIO` records unless authenticated as Studio Admin; enable Postgres RLS on all user tables. |
| **Provider / API Key Exposure (`HF_TOKEN`, Meshy, Tripo, R2)** | Account theft & runaway spend | Never place keys in React/JS bundles, Git, SQLite DB dumps, or API responses. Store exclusively in backend secret vault (`<vault_root>/staging/hf_token.json` locally; environment/secret manager in cloud). |
| **Cross-Tenant Deduplication Privacy Leak** | Tenant B discovers Tenant A uploaded file `X` | Physical `file_blobs` table has **NO** tenant/user metadata. Tenant A and B hold isolated `asset_files` + `assets` rows, and downloads return tenant-scoped, 5-minute signed URLs only. |
| **Credit Ledger Double-Spend Race** | Parallel clicks generate N models using credits for 1 | Single ACID Postgres transaction inserts a **`HOLD`** entry with unique `idempotency_key` checking `SUM(delta_credits) >= cost` under `SERIALIZABLE` / row lock `SELECT ... FOR UPDATE`; settle on success, **`REFUND`** automatically on failure. |
| **Malicious `.blend` / `.fbx` / `.obj` / Image Upload** | RCE via embedded Blender Python drivers or memory DoS | 1) Validate file magic bytes + max MB caps.<br>2) Strip EXIF/GPS metadata from user photos.<br>3) Execute headless Blender strictly with **`--disable-autoexec`**, isolated temp container/working dir, memory limit, and hard timeout (`180s`–`300s`). Never parse untrusted user `.blend` files directly! |
| **Forged Webhook Payloads (Meshy / Payment Gateway)** | Fake job completion or free credit grants | Verify HMAC signature headers (e.g., `X-MESHY-API-WEBHOOK-SECRET-KEY`, Stripe-Signature) using constant-time comparison + replay window timestamp + processed `event_id` idempotency table. |
| **Bot Abuse & Free-Tier GPU Queue Drain** | Quota exhaustion (`ZeroGPU` / R2 ops) | Rate-limit auth/generation routes per IP & user (`429 Retry-After`), plus optional Cloudflare Turnstile / CAPTCHA gate on public registration & unauthenticated actions. |
| **Expiring Third-Party URL Dependency** | Broken 3D models after provider cache expires | Immediately stream generated `.glb` / textures from Meshy/Tripo/HF into our Vault / Cloudflare R2 before marking `JOB` complete. |

---

## 2. Safeguards Preventing Auto-Execution of Risky Actions
Even with automated **Control Center** verification enabled:
- **Hard Spend Switch (`allow_paid_apis = false` by default):** No code path may invoke a paid endpoint unless explicitly toggled on AND a monthly dollar ceiling is set.
- **Founder-Only Gate Locks:** Automated CI/Verifiers **cannot** flip financial plans, deploy public marketplace checkout, run destructive DB schema migrations, or change commercial license acceptance policies (`founder_approvals` table remains `PENDING` until explicit Founder approval).

---

## 3. Minimum Security Verification Suite (Required Before Gate `G5` Live SaaS)
1. Cross-tenant access test: User B requests User A's `AST-*` / signed download -> must return `403 / 404`.
2. Control Center RBAC test: `CUSTOMER` JWT calls `/api/control-center/*` -> must return `403`.
3. Credit concurrency test: 10 concurrent POST `/api/generate` requests with balance for 1 -> exactly 1 `HOLD` succeeds, 9 fail cleanly with `402/409`.
4. Webhook tamper test: Altered body/missing signature header -> rejected `401`, zero credits mutated.
5. Blender sandbox test: Malicious payload triggers clean rejection or safe bounded failure without filesystem escape.
