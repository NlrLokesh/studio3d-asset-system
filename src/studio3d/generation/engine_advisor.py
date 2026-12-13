"""AI Engine Advisor, external best-output directory, and live subscription/quota/timer tracker."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from studio3d.core.models import StudioConfig, utc_now_iso
from studio3d.generation.backends import HuggingFaceZeroGPUBackend
from studio3d.generation.hf_auth import resolve_hf_token
from studio3d.registry.database import DatabaseManager

ENGINE_SEEDS: list[dict[str, Any]] = [
    {
        "engine_id": "hf_trellis_mv",
        "display_name": "HF TRELLIS (Multi-View 360° Free)",
        "provider_type": "BUILT_IN_FREE",
        "official_url": "https://huggingface.co/spaces/trellis-community/TRELLIS",
        "best_for": ["PROP", "VEH", "BLD", "GEN"],
        "supports_text": False,
        "supports_image": True,
        "supports_multiview": True,
        "license_spdx": "MIT (weights; swap nvdiffrast if self-hosting)",
        "commercial_ok": True,
        "quality_tier": "HIGH",
        "workflow_tip": "Upload 2–4 clean studio views on solid #808080 background + save free HF_TOKEN for full 360° native textures.",
        "is_built_in": True,
    },
    {
        "engine_id": "hf_hunyuan2mv",
        "display_name": "Tencent Hunyuan3D-2mv (4-Angle Multi-View Free)",
        "provider_type": "BUILT_IN_FREE",
        "official_url": "https://huggingface.co/spaces/tencent/Hunyuan3D-2mv",
        "best_for": ["CHAR", "ANIM", "VEH", "PROP"],
        "supports_text": False,
        "supports_image": True,
        "supports_multiview": True,
        "license_spdx": "Tencent Hunyuan Community (<1M MAU limit)",
        "commercial_ok": True,
        "quality_tier": "HIGH",
        "workflow_tip": "Best free built-in model when uploading front, back, left, and right turnaround shots cleanly.",
        "is_built_in": True,
    },
    {
        "engine_id": "external_trellis2",
        "display_name": "Microsoft TRELLIS.2 Web Space (Manual .glb Import)",
        "provider_type": "EXTERNAL_WEB_LINK",
        "official_url": "https://huggingface.co/spaces/microsoft/TRELLIS.2",
        "best_for": ["VEH", "ANIM", "CHAR", "PROP"],
        "supports_text": False,
        "supports_image": True,
        "supports_multiview": False,
        "license_spdx": "MIT",
        "commercial_ok": True,
        "quality_tier": "ULTRA",
        "workflow_tip": "For highest free AI detail: generate PBR .glb directly at Microsoft TRELLIS.2, download GLB, and drop it into Studio External Import for Blender Quadriflow + LODs + Unity MaskMap.",
        "is_built_in": False,
    },
    {
        "engine_id": "blender_parametric",
        "display_name": "Blender 5.3 Procedural + Quadriflow Engine",
        "provider_type": "LOCAL_ENGINE",
        "official_url": "https://www.blender.org/",
        "best_for": ["VEH", "BLD", "ENV", "PROP"],
        "supports_text": True,
        "supports_image": False,
        "supports_multiview": False,
        "license_spdx": "Custom-Original",
        "commercial_ok": True,
        "quality_tier": "GAME_READY",
        "workflow_tip": "Guaranteed separated wheel/steering pivots for NelloreExpress vehicles + strict Android poly/URP budgets offline.",
        "is_built_in": True,
    },
    {
        "engine_id": "polyhaven_cc0",
        "display_name": "Poly Haven Real-World CC0 Models & ambientCG",
        "provider_type": "BUILT_IN_FREE",
        "official_url": "https://polyhaven.com/models",
        "best_for": ["PROP", "ENV", "BLD"],
        "supports_text": True,
        "supports_image": False,
        "supports_multiview": False,
        "license_spdx": "CC0-1.0",
        "commercial_ok": True,
        "quality_tier": "ULTRA",
        "workflow_tip": "For everyday furniture, tools, rocks, and foliage: search Real-World CC0 matches in Analyze first — genuine 1-click CC0 photogrammetry.",
        "is_built_in": True,
    },
    {
        "engine_id": "tripo_v3",
        "display_name": "Tripo 3D v3 API (Future Paid / Pay-As-You-Go)",
        "provider_type": "PAID_API",
        "official_url": "https://www.tripo3d.ai/api",
        "best_for": ["VEH", "CHAR", "ANIM", "PROP"],
        "supports_text": True,
        "supports_image": True,
        "supports_multiview": True,
        "license_spdx": "Commercial TOS (verify on subscription)",
        "commercial_ok": True,
        "quality_tier": "ULTRA",
        "workflow_tip": "Pay-as-you-go ($0.01/credit); supports native Multi-View-to-3D, quad mesh (+5), and auto-rigging (+20–25) with failed-task credit refunds. Requires Founder Gate G3+.",
        "is_built_in": False,
    },
    {
        "engine_id": "meshy_v2",
        "display_name": "Meshy API v2 (Future Paid Subscription)",
        "provider_type": "PAID_API",
        "official_url": "https://docs.meshy.ai/",
        "best_for": ["PROP", "CHAR", "BLD", "GEN"],
        "supports_text": True,
        "supports_image": True,
        "supports_multiview": False,
        "license_spdx": "Commercial on Pro+ (Free=CC-BY-4.0)",
        "commercial_ok": True,
        "quality_tier": "ULTRA",
        "workflow_tip": "Pro ($20/mo, 1,000 non-rolling credits/mo) unlocks API v2 two-stage preview+refine Text/Image-to-3D + HMAC webhooks. Requires Founder Gate G3+.",
        "is_built_in": False,
    },
]


def _next_utc_midnight_iso() -> str:
    now = datetime.now(timezone.utc)
    nxt = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return nxt.isoformat()


def _seconds_until(iso_ts: Optional[str]) -> Optional[int]:
    if not iso_ts:
        return None
    try:
        dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = int((dt - datetime.now(timezone.utc)).total_seconds())
        return max(0, delta)
    except ValueError:
        return None


class EngineRegistryService:
    """Manages engine recommendations, official links, active plans, quotas & reset timers."""

    def __init__(self, db: DatabaseManager, config: StudioConfig) -> None:
        self.db = db
        self.config = config

    def ensure_seeded(self) -> None:
        now = utc_now_iso()
        with self.db.transaction() as conn:
            for e in ENGINE_SEEDS:
                conn.execute(
                    """
                    INSERT INTO ai_engines (
                        engine_id, display_name, provider_type, official_url, best_for_json,
                        supports_text, supports_image, supports_multiview, license_spdx,
                        commercial_ok, quality_tier, workflow_tip, is_built_in
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(engine_id) DO UPDATE SET
                        display_name = excluded.display_name,
                        provider_type = excluded.provider_type,
                        official_url = excluded.official_url,
                        best_for_json = excluded.best_for_json,
                        supports_text = excluded.supports_text,
                        supports_image = excluded.supports_image,
                        supports_multiview = excluded.supports_multiview,
                        license_spdx = excluded.license_spdx,
                        commercial_ok = excluded.commercial_ok,
                        quality_tier = excluded.quality_tier,
                        workflow_tip = excluded.workflow_tip,
                        is_built_in = excluded.is_built_in
                    """,
                    (
                        e["engine_id"],
                        e["display_name"],
                        e["provider_type"],
                        e["official_url"],
                        json.dumps(e["best_for"]),
                        int(e["supports_text"]),
                        int(e["supports_image"]),
                        int(e["supports_multiview"]),
                        e["license_spdx"],
                        int(e["commercial_ok"]),
                        e["quality_tier"],
                        e["workflow_tip"],
                        int(e["is_built_in"]),
                    ),
                )

            hf_limit = max(0, int(self.config.generation.hf_zerogpu_daily_limit_sec))
            hf_rem = HuggingFaceZeroGPUBackend().get_remaining_quota_sec(self.config)
            hf_used = max(0, hf_limit - hf_rem)
            has_token = bool(resolve_hf_token(self.config))
            hf_plan_name = "Free HF Token ZeroGPU" if has_token else "Anonymous HF ZeroGPU (Queue Limited)"

            default_plans = [
                (
                    "PLAN-HF-ZEROGPU",
                    "hf_zerogpu",
                    hf_plan_name,
                    0,
                    1,
                    "sec",
                    hf_limit,
                    hf_used,
                    "DAILY_UTC_MIDNIGHT",
                    _next_utc_midnight_iso(),
                    None,
                    0.0,
                    "Add free HF_TOKEN in System -> Vault Token Manager to avoid anonymous IP limits; PRO (~25m/day) resets rolling 24h.",
                    now,
                ),
                (
                    "PLAN-LOCAL-BLENDER",
                    "blender_local",
                    "Local Blender 5.3 + Quadriflow (Offline)",
                    0,
                    1,
                    "unlimited",
                    999999,
                    0,
                    "NONE",
                    None,
                    None,
                    0.0,
                    "Always ₹0 offline on local workstation (cap local batch concurrency to 1 for 16 GB RAM).",
                    now,
                ),
                (
                    "PLAN-TRIPO-V3",
                    "tripo_v3",
                    "Tripo v3 Pay-As-You-Go (Not Subscribed)",
                    1,
                    0,
                    "credits",
                    0,
                    0,
                    "TOPUP_NONE",
                    None,
                    None,
                    0.0,
                    "1 credit = $0.01 USD (~30-50 credits textured multi-view); requires Founder Gate approval + API key.",
                    now,
                ),
                (
                    "PLAN-MESHY-V2",
                    "meshy_v2",
                    "Meshy API v2 Pro (Not Subscribed)",
                    1,
                    0,
                    "credits",
                    0,
                    0,
                    "MONTHLY_NON_ROLLING",
                    None,
                    None,
                    20.0,
                    "Pro tier $20/mo = 1,000 non-rolling monthly credits (~30+ credits/asset); requires Founder Gate approval.",
                    now,
                ),
            ]
            for p in default_plans:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO provider_plans (
                        plan_id, provider_key, plan_name, is_paid, is_active, quota_unit,
                        quota_limit, quota_used, reset_interval, quota_resets_at,
                        plan_expires_at, monthly_cost_usd, notes, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    p,
                )
            # Keep HF plan telemetry synced to live vault tracker, token status & 24h server cooldown.
            cd = HuggingFaceZeroGPUBackend.get_server_cooldown_info(self.config)
            if cd["in_cooldown"]:
                conn.execute(
                    """
                    UPDATE provider_plans
                    SET plan_name = ?, quota_limit = ?, quota_used = ?,
                        quota_resets_at = ?, updated_at = ?
                    WHERE provider_key = 'hf_zerogpu' AND is_paid = 0
                    """,
                    (f"{hf_plan_name} [24h Cooldown]", hf_limit, hf_limit, cd["cooldown_until"], now),
                )
            else:
                conn.execute(
                    """
                    UPDATE provider_plans
                    SET plan_name = ?, quota_limit = ?, quota_used = ?,
                        quota_resets_at = COALESCE(quota_resets_at, ?), updated_at = ?
                    WHERE provider_key = 'hf_zerogpu' AND is_paid = 0
                    """,
                    (hf_plan_name, hf_limit, hf_used, _next_utc_midnight_iso(), now),
                )

    def recommend(
        self,
        category: str = "PROP",
        subtype: str = "",
        has_images: bool = False,
        has_multiview: bool = False,
    ) -> dict[str, Any]:
        """Return clear sorted engine advice tailored to the target asset without overwhelming UI."""
        self.ensure_seeded()
        cat = category.strip().upper()
        sub = subtype.strip().upper()

        if cat == "VEH" and sub == "BIKE":
            primary_id = "blender_parametric"
            why = "Motorcycles needing animated/steerable wheels & forks must separate geometry pivots via Blender Parametric (or Multi-View TRELLIS + Blender split)."
        elif has_multiview or has_images:
            primary_id = "hf_hunyuan2mv" if (has_multiview and cat in {"CHAR", "ANIM", "VEH"}) else "hf_trellis_mv"
            why = "Multi-view photos unlock 360° textures via TRELLIS or Hunyuan3D-2mv; use neutral #808080 backdrop for crisp edges."
        elif cat in {"PROP", "ENV", "BLD"}:
            primary_id = "polyhaven_cc0"
            why = "Check free Poly Haven CC0 photogrammetry matches first via Analyze; otherwise use Blender Parametric or photo-to-3D."
        else:
            primary_id = "blender_parametric"
            why = "Offline Blender 5.3 generates valid game-ready baseline meshes in seconds for ₹0."

        return {
            "category": cat,
            "subtype": sub,
            "recommended_engine_id": primary_id,
            "best_external_ultra_id": "external_trellis2",
            "reason": why,
            "allow_paid_apis": self.config.generation.allow_paid_apis,
        }

    def list_overview(self) -> dict[str, Any]:
        """Return engine directory, live active plans with reset countdowns, and token/spend flags."""
        self.ensure_seeded()
        conn = self.db.connect()
        try:
            engines_raw = conn.execute(
                "SELECT * FROM ai_engines ORDER BY is_built_in DESC, quality_tier ASC, display_name ASC"
            ).fetchall()
            plans_raw = conn.execute(
                "SELECT * FROM provider_plans ORDER BY is_active DESC, is_paid ASC, provider_key ASC"
            ).fetchall()
        finally:
            conn.close()

        engines = []
        for r in engines_raw:
            engines.append(
                {
                    "engine_id": r["engine_id"],
                    "display_name": r["display_name"],
                    "provider_type": r["provider_type"],
                    "official_url": r["official_url"],
                    "best_for": json.loads(r["best_for_json"]),
                    "supports_text": bool(r["supports_text"]),
                    "supports_image": bool(r["supports_image"]),
                    "supports_multiview": bool(r["supports_multiview"]),
                    "license_spdx": r["license_spdx"],
                    "commercial_ok": bool(r["commercial_ok"]),
                    "quality_tier": r["quality_tier"],
                    "workflow_tip": r["workflow_tip"],
                    "is_built_in": bool(r["is_built_in"]),
                }
            )

        plans = []
        for p in plans_raw:
            limit = int(p["quota_limit"])
            used = int(p["quota_used"])
            remaining = max(0, limit - used) if p["quota_unit"] != "unlimited" else limit
            resets_at = p["quota_resets_at"]
            # Roll midnight forward automatically if stale
            if resets_at and _seconds_until(resets_at) == 0 and p["reset_interval"] == "DAILY_UTC_MIDNIGHT":
                resets_at = _next_utc_midnight_iso()
            secs_reset = _seconds_until(resets_at)
            secs_expiry = _seconds_until(p["plan_expires_at"])
            plans.append(
                {
                    "plan_id": p["plan_id"],
                    "provider_key": p["provider_key"],
                    "plan_name": p["plan_name"],
                    "is_paid": bool(p["is_paid"]),
                    "is_active": bool(p["is_active"]),
                    "quota_unit": p["quota_unit"],
                    "quota_limit": limit,
                    "quota_used": used,
                    "quota_remaining": remaining,
                    "reset_interval": p["reset_interval"],
                    "quota_resets_at": resets_at,
                    "seconds_until_reset": secs_reset,
                    "plan_expires_at": p["plan_expires_at"],
                    "seconds_until_expiry": secs_expiry,
                    "monthly_cost_usd": float(p["monthly_cost_usd"]),
                    "notes": p["notes"],
                    "updated_at": p["updated_at"],
                }
            )

        return {
            "hf_token_configured": bool(resolve_hf_token(self.config)),
            "allow_paid_apis": self.config.generation.allow_paid_apis,
            "prefer_offline_fallback": self.config.generation.prefer_offline_fallback,
            "engines": engines,
            "plans": plans,
        }

    def upsert_plan(
        self,
        provider_key: str,
        plan_name: str,
        is_paid: bool = False,
        is_active: bool = True,
        quota_unit: str = "credits",
        quota_limit: int = 1000,
        quota_used: int = 0,
        reset_interval: str = "MONTHLY_NON_ROLLING",
        quota_resets_at: Optional[str] = None,
        plan_expires_at: Optional[str] = None,
        monthly_cost_usd: float = 0.0,
        notes: str = "",
    ) -> dict[str, Any]:
        """Create or update a tracked free/subscribed plan quota, reset timer, and expiry."""
        self.ensure_seeded()
        key = provider_key.strip().lower()
        plan_id = f"PLAN-{key.upper().replace('_', '-')}"
        now = utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO provider_plans (
                    plan_id, provider_key, plan_name, is_paid, is_active, quota_unit,
                    quota_limit, quota_used, reset_interval, quota_resets_at,
                    plan_expires_at, monthly_cost_usd, notes, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(provider_key) DO UPDATE SET
                    plan_name = excluded.plan_name,
                    is_paid = excluded.is_paid,
                    is_active = excluded.is_active,
                    quota_unit = excluded.quota_unit,
                    quota_limit = excluded.quota_limit,
                    quota_used = excluded.quota_used,
                    reset_interval = excluded.reset_interval,
                    quota_resets_at = excluded.quota_resets_at,
                    plan_expires_at = excluded.plan_expires_at,
                    monthly_cost_usd = excluded.monthly_cost_usd,
                    notes = excluded.notes,
                    updated_at = excluded.updated_at
                """,
                (
                    plan_id,
                    key,
                    plan_name.strip(),
                    int(is_paid),
                    int(is_active),
                    quota_unit,
                    max(0, int(quota_limit)),
                    max(0, int(quota_used)),
                    reset_interval,
                    quota_resets_at or None,
                    plan_expires_at or None,
                    float(monthly_cost_usd),
                    notes.strip(),
                    now,
                ),
            )
        return self.list_overview()

    def get_provider_benchmarks(self) -> list[dict[str, Any]]:
        """Aggregate real quality & polycount metrics across asset versions by provider/method."""
        self.ensure_seeded()
        conn = self.db.connect()
        try:
            rows = conn.execute(
                """
                SELECT
                    generation_method,
                    COALESCE(ai_model_name, generation_method) AS model_name,
                    COUNT(*) AS version_count,
                    SUM(CASE WHEN lifecycle_state = 'APPROVED' THEN 1 ELSE 0 END) AS approved_count,
                    ROUND(AVG(polycount_lod0), 0) AS avg_lod0_tris,
                    MAX(source_license) AS sample_license
                FROM asset_versions
                GROUP BY generation_method, COALESCE(ai_model_name, generation_method)
                ORDER BY version_count DESC, approved_count DESC
                """
            ).fetchall()
            out = []
            for r in rows:
                cnt = int(r["version_count"])
                app = int(r["approved_count"] or 0)
                out.append(
                    {
                        "generation_method": r["generation_method"],
                        "model_name": r["model_name"],
                        "version_count": cnt,
                        "approved_count": app,
                        "qa_pass_rate_pct": round((app / cnt) * 100.0, 1) if cnt else 0.0,
                        "avg_lod0_tris": int(r["avg_lod0_tris"]) if r["avg_lod0_tris"] is not None else None,
                        "sample_license": r["sample_license"],
                    }
                )
            return out
        finally:
            conn.close()
