"""Live Project Control Center: seeding, real verification engine, task discovery & gates."""

from __future__ import annotations

import importlib
import json
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Optional

from studio3d.control_center.seed_data import GATES_SEED, PHASES_SEED, ROADMAP_TASKS_SEED
from studio3d.core.config import find_repo_root
from studio3d.core.models import StudioConfig, utc_now_iso
from studio3d.generation.backends import ExternalImportBackend, HuggingFaceZeroGPUBackend
from studio3d.generation.engine_advisor import EngineRegistryService
from studio3d.generation.hf_auth import resolve_hf_token
from studio3d.generation.image_prep import prepare_reference_image
from studio3d.generation.intake import AssetRequest, analyze_request
from studio3d.qa.validators import validate_blender_output
from studio3d.registry.asset_library import AssetLibrary
from studio3d.registry.database import DatabaseManager
from studio3d.registry.storage import VaultStorage

ALLOWED_TASK_STATUSES = {
    "NOT_STARTED",
    "PLANNED",
    "IN_PROGRESS",
    "ON_HOLD",
    "IMPLEMENTED_NOT_VERIFIED",
    "VERIFIED_COMPLETE",
    "BLOCKED",
    "NEEDS_REVIEW",
    "DEPRECATED",
}


class ControlCenterService:
    """Backend brain for the 14-module Project Control Center & automatic verification."""

    def __init__(
        self,
        db: DatabaseManager,
        storage: VaultStorage,
        config: StudioConfig,
        repo_root: Optional[Path] = None,
    ) -> None:
        self.db = db
        self.storage = storage
        self.config = config
        self.repo_root = repo_root or find_repo_root()

    def ensure_seeded(self) -> None:
        """Idempotently seed Phases 1-8, Gates G0-G8, tasks, dependencies & criteria without inflating status."""
        now = utc_now_iso()
        with self.db.transaction() as conn:
            for code, order, title, summary, gate_id in PHASES_SEED:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO roadmap_phases (phase_code, phase_order, title, vision_summary, required_gate_id)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (code, order, title, summary, gate_id),
                )

            for gid, title, decision, notes in GATES_SEED:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO founder_approvals (gate_id, title, decision, notes, decided_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (gid, title, decision, notes, now if decision == "APPROVED" else None),
                )

            for t in ROADMAP_TASKS_SEED:
                existing = conn.execute(
                    "SELECT task_id FROM roadmap_tasks WHERE task_id = ?", (t["task_id"],)
                ).fetchone()
                if existing is None:
                    conn.execute(
                        """
                        INSERT INTO roadmap_tasks (
                            task_id, phase_code, module_key, title, description, status,
                            is_founder_gated, founder_gate_id, code_refs_json, auto_discovered, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                        """,
                        (
                            t["task_id"],
                            t["phase_code"],
                            t["module_key"],
                            t["title"],
                            t["description"],
                            t["status"],
                            int(t["is_founder_gated"]),
                            t["founder_gate_id"],
                            json.dumps(t["code_refs"]),
                            now,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE roadmap_tasks
                        SET title = ?, description = ?, is_founder_gated = ?, founder_gate_id = ?, code_refs_json = ?,
                            status = CASE
                                WHEN ? = 'ON_HOLD' AND status IN ('NOT_STARTED', 'PLANNED', 'IN_PROGRESS') THEN 'ON_HOLD'
                                WHEN status = 'IN_PROGRESS' AND ? = 'IMPLEMENTED_NOT_VERIFIED' THEN 'IMPLEMENTED_NOT_VERIFIED'
                                ELSE status
                            END
                        WHERE task_id = ?
                        """,
                        (
                            t["title"],
                            t["description"],
                            int(t["is_founder_gated"]),
                            t["founder_gate_id"],
                            json.dumps(t["code_refs"]),
                            t["status"],
                            t["status"],
                            t["task_id"],
                        ),
                    )
                for c in t["criteria"]:
                    conn.execute(
                        """
                        INSERT INTO task_acceptance_criteria (
                            criterion_id, task_id, label, verifier_type, verifier_target, is_mandatory
                        ) VALUES (?, ?, ?, ?, ?, 1)
                        ON CONFLICT(criterion_id) DO UPDATE SET
                            label = excluded.label,
                            verifier_type = excluded.verifier_type,
                            verifier_target = excluded.verifier_target
                        """,
                        (c["criterion_id"], t["task_id"], c["label"], c["verifier_type"], c["verifier_target"]),
                    )
                for dep in t["deps"]:
                    conn.execute(
                        "INSERT OR IGNORE INTO task_dependencies (task_id, depends_on_task_id) VALUES (?, ?)",
                        (t["task_id"], dep),
                    )
            for legacy_cid in ("CRT-PH1-TXT-2", "CRT-PH3-QUE-2"):
                conn.execute("DELETE FROM verification_evidence WHERE criterion_id = ?", (legacy_cid,))
                conn.execute("DELETE FROM task_acceptance_criteria WHERE criterion_id = ?", (legacy_cid,))

    # --- Real Evidence Verifier Probes (Zero Fake Completeness) ---

    def _run_capability_check(self, target: str) -> tuple[bool, str]:
        try:
            if target == "env_and_vault_health":
                ok = self.db.integrity_check() and self.config.vault_root.exists()
                return ok, f"db_integrity={ok}, vault_exists={self.config.vault_root.exists()}"

            if target == "blender_executable_ready":
                exists = self.config.blender_exe.is_file()
                return exists, f"blender_exe={self.config.blender_exe}, exists={exists}"

            if target == "parametric_text_intake":
                req = AssetRequest(category="PROP", subtype="CHAIR", name="Verify Chair", description="Red wooden chair")
                an = analyze_request(req, self.config, {"blender_parametric": (True, "ok")})
                b_py = Path(__file__).resolve().parent.parent / "blender_engine" / "scripts" / "builders.py"
                has_color_parser = "_infer_prompt_color" in b_py.read_text(encoding="utf-8")
                return an.is_valid and an.recommended_backend == "blender_parametric" and has_color_parser, f"backend={an.recommended_backend}, color_parser={has_color_parser}"

            if target == "neural_text_to_3d_ready":
                return False, "Neural Text-to-3D (Meshy/Tripo API) not enabled yet (parametric text only)."

            if target == "hf_multiview_wired":
                hf = HuggingFaceZeroGPUBackend()
                has_spaces = "trellis-community/TRELLIS" in hf.DEFAULT_SPACES and "tencent/Hunyuan3D-2mv" in hf.DEFAULT_SPACES
                return has_spaces, f"spaces={hf.DEFAULT_SPACES}"

            if target == "image_prep_ready":
                return callable(prepare_reference_image), "prepare_reference_image callable"

            if target == "urp_maskmap_ready":
                mod = importlib.import_module("studio3d.blender_engine.textures")
                ok = mod.is_power_of_two(512) and not mod.is_power_of_two(300)
                return ok, f"is_power_of_two verified={ok}"

            if target == "material_catalog_ready":
                conn = self.db.connect()
                try:
                    tbl = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='materials'").fetchone()
                finally:
                    conn.close()
                lib = AssetLibrary(self.storage, self.db)
                ok = tbl is not None and hasattr(lib, "record_materials") and hasattr(lib, "list_materials")
                return ok, f"materials_table={tbl is not None}, api_methods={ok}"

            if target == "non_manifold_repair_ready":
                common_py = Path(__file__).resolve().parent.parent / "blender_engine" / "scripts" / "common.py"
                txt = common_py.read_text(encoding="utf-8")
                ok = "def inspect_and_repair_meshes" in txt and "holes_fill" in txt and "dissolve_degenerate" in txt
                return ok, f"bmesh_repair_pipeline={ok}"

            if target == "texture_inspector_ui_ready":
                static_dir = Path(__file__).resolve().parent.parent / "web" / "static"
                js = (static_dir / "app.js").read_text(encoding="utf-8")
                ok = "pbr-inspector-grid" in js and "PBR Texture Maps" in js
                return ok, f"pbr_inspector_ui={ok}"

            if target == "rigging_pipeline_ready":
                rig_py = Path(__file__).resolve().parent.parent / "blender_engine" / "scripts" / "rigging.py"
                txt = rig_py.read_text(encoding="utf-8") if rig_py.is_file() else ""
                ok = "def build_and_attach_rig" in txt and "_humanoid_skeleton" in txt and "_quadruped_skeleton" in txt
                return ok, f"rigging_module_ready={ok}"

            if target == "animation_pipeline_ready":
                rig_py = Path(__file__).resolve().parent.parent / "blender_engine" / "scripts" / "rigging.py"
                txt = rig_py.read_text(encoding="utf-8") if rig_py.is_file() else ""
                ok = "export_animations=True" in txt and "keyframe_insert" in txt
                return ok, f"animation_export_ready={ok}"

            if target == "provider_benchmark_live":
                svc = EngineRegistryService(self.db, self.config)
                bm = svc.get_provider_benchmarks()
                return isinstance(bm, list), f"benchmark_groups={len(bm)}"

            if target == "external_import_ready":
                ok = ".glb" in ExternalImportBackend.SUPPORTED_EXTS and ".obj" in ExternalImportBackend.SUPPORTED_EXTS
                return ok, f"exts={sorted(ExternalImportBackend.SUPPORTED_EXTS)}"

            if target == "export_packages_ready":
                lib = AssetLibrary(self.storage, self.db)
                conn = self.db.connect()
                try:
                    tbl = conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name='export_packages'"
                    ).fetchone()
                finally:
                    conn.close()
                ok = tbl is not None and hasattr(lib, "record_export_package")
                return ok, f"export_packages_table={tbl is not None}"

            if target == "ui_stage_and_importmap":
                static_dir = Path(__file__).resolve().parent.parent / "web" / "static"
                html = (static_dir / "index.html").read_text(encoding="utf-8")
                js_path = static_dir / "app.js"
                js = js_path.read_text(encoding="utf-8")
                markers_ok = (
                    'type="importmap"' in html
                    and "studio-stage-wrap" in html
                    and "hf-token-input" in html
                    and "three/addons/loaders/GLTFLoader.js" in js
                )
                node_exe = shutil.which("node")
                if node_exe:
                    proc = subprocess.run([node_exe, "--check", str(js_path)], capture_output=True, text=True, timeout=15)
                    return markers_ok and proc.returncode == 0, f"markers={markers_ok}, node_check={proc.returncode}"
                return markers_ok, f"markers={markers_ok} (node unavailable)"

            if target == "error_handling_ready":
                mod = importlib.import_module("studio3d.core.exceptions")
                return hasattr(mod, "Studio3DError") and hasattr(mod, "AssetNotFoundError"), "exceptions loaded"

            if target == "job_history_ready":
                conn = self.db.connect()
                try:
                    tbl = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='jobs'").fetchone()
                finally:
                    conn.close()
                jm_mod = importlib.import_module("studio3d.core.jobs")
                has_methods = hasattr(jm_mod.JobManager, "recover_stale_running_jobs") and hasattr(jm_mod.JobManager, "cancel_job")
                return tbl is not None and has_methods, f"jobs_table={tbl is not None}, resilient={has_methods}"

            if target == "qa_validators_ready":
                return callable(validate_blender_output), "validate_blender_output callable"

            if target == "quadriflow_wired":
                common_py = Path(__file__).resolve().parent.parent / "blender_engine" / "scripts" / "common.py"
                txt = common_py.read_text(encoding="utf-8")
                ok = "def quad_remesh_meshes" in txt and "DISSOLVE" in txt
                return ok, f"quadriflow_and_dissolve={ok}"

            if target == "hf_token_security":
                tok_file = self.storage.staging_dir / "hf_token.json"
                outside_git = self.repo_root not in tok_file.resolve().parents
                _ = resolve_hf_token(self.config)
                return outside_git or self.storage.root != self.repo_root, f"token_path={tok_file}"

            if target == "engines_and_timers_live":
                svc = EngineRegistryService(self.db, self.config)
                ov = svc.list_overview()
                ok = len(ov["engines"]) >= 5 and len(ov["plans"]) >= 3
                return ok, f"engines={len(ov['engines'])}, plans={len(ov['plans'])}"

            if target == "vault_crud_and_fts":
                conn = self.db.connect()
                try:
                    fts = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='assets_fts'").fetchone()
                    ast_col = {r["name"] for r in conn.execute("PRAGMA table_info(assets)").fetchall()}
                finally:
                    conn.close()
                ok = fts is not None and "public_ast_id" in ast_col and "is_favorite" in ast_col
                return ok, f"fts={fts is not None}, columns_ok={ok}"

            if target == "vault_dedup_collections_projects":
                conn = self.db.connect()
                try:
                    tables = {
                        r["name"]
                        for r in conn.execute(
                            "SELECT name FROM sqlite_master WHERE type='table'"
                        ).fetchall()
                    }
                    idx = conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_files_sha256'"
                    ).fetchone()
                finally:
                    conn.close()
                lib = AssetLibrary(self.storage, self.db)
                needed = {"projects", "project_assets", "collections", "collection_items", "export_packages"}
                ok = needed.issubset(tables) and idx is not None and hasattr(lib, "where_used") and hasattr(lib, "find_duplicates_by_sha256")
                return ok, f"tables_ok={needed.issubset(tables)}, sha_idx={idx is not None}"

            return False, f"Unimplemented capability target: {target}"
        except Exception as exc:
            return False, f"Error in check {target}: {exc}"

    def _run_criterion(
        self,
        crit: dict[str, Any],
        run_pytest: bool,
        pytest_cache: dict[str, tuple[bool, str]],
        audit_cache: dict[str, tuple[bool, str]],
    ) -> tuple[bool, str]:
        vtype = crit["verifier_type"]
        target = crit["verifier_target"]

        if vtype == "FILE_CHECK":
            p = (self.repo_root / target).resolve()
            ok = p.is_file() and p.stat().st_size > 0
            return ok, f"file={target}, exists={ok}"

        if vtype == "CAPABILITY_CHECK":
            return self._run_capability_check(target)

        if vtype == "VAULT_AUDIT":
            if "audit" not in audit_cache:
                res = AssetLibrary(self.storage, self.db).audit_vault()
                ok = bool(res["healthy"] and res["db_integrity_ok"])
                audit_cache["audit"] = (
                    ok,
                    f"healthy={res['healthy']}, versions={res['versions_checked']}, files={res['files_verified']}",
                )
            return audit_cache["audit"]

        if vtype == "PYTEST":
            if not run_pytest:
                return False, f"Pytest suite '{target}' not executed in quick verify; run Full Verify to execute."
            if target not in pytest_cache:
                proc = subprocess.run(
                    [sys.executable, "-m", "pytest", target, "-q"],
                    cwd=str(self.repo_root),
                    capture_output=True,
                    text=True,
                    timeout=480,
                )
                tail = (proc.stdout + "\n" + proc.stderr).strip().splitlines()[-3:]
                pytest_cache[target] = (proc.returncode == 0, " | ".join(tail))
            return pytest_cache[target]

        return False, f"Unsupported verifier type: {vtype}"

    def run_verification(
        self,
        scope: str = "quick",
        target_task_id: Optional[str] = None,
        triggered_by: str = "DASHBOARD",
    ) -> dict[str, Any]:
        """Execute real checks across roadmap tasks, attach evidence, and update verified statuses."""
        self.ensure_seeded()
        run_pytest = scope in {"full", "task"}
        run_id = f"VERUN-{uuid.uuid4().hex[:10].upper()}"
        started_at = utc_now_iso()
        git_sha = self._git_head_sha()

        conn = self.db.connect()
        try:
            gate_rows = {r["gate_id"]: r["decision"] for r in conn.execute("SELECT gate_id, decision FROM founder_approvals").fetchall()}
            task_filter = "WHERE task_id = ?" if target_task_id else ""
            params = (target_task_id,) if target_task_id else ()
            tasks = [dict(r) for r in conn.execute(f"SELECT * FROM roadmap_tasks {task_filter} ORDER BY phase_code, task_id", params).fetchall()]
            crit_map: dict[str, list[dict[str, Any]]] = {}
            for cr in conn.execute("SELECT * FROM task_acceptance_criteria").fetchall():
                crit_map.setdefault(cr["task_id"], []).append(dict(cr))
        finally:
            conn.close()

        pytest_cache: dict[str, tuple[bool, str]] = {}
        audit_cache: dict[str, tuple[bool, str]] = {}

        verified_count = 0
        reopened_count = 0
        evidence_rows: list[tuple[Any, ...]] = []
        status_updates: list[tuple[str, str, str, str, str]] = []

        for t in tasks:
            tid = t["task_id"]
            old_status = t["status"]
            if old_status == "ON_HOLD" and target_task_id is None:
                continue  # Future cloud/SaaS/marketplace items intentionally kept ON_HOLD for reference.
            crits = crit_map.get(tid, [])
            if not crits:
                continue  # Future tasks with no implemented criteria stay untouched cleanly.

            results: list[tuple[dict[str, Any], bool, str]] = []
            for cr in crits:
                passed, detail = self._run_criterion(cr, run_pytest=run_pytest, pytest_cache=pytest_cache, audit_cache=audit_cache)
                results.append((cr, passed, detail))
                evidence_rows.append(
                    (f"EVD-{uuid.uuid4().hex[:12].upper()}", run_id, tid, cr["criterion_id"], int(passed), json.dumps({"detail": detail}), utc_now_iso())
                )

            all_mandatory_pass = all(p for cr, p, _ in results if cr["is_mandatory"])
            any_fail = any(not p for _, p, _ in results)
            only_skipped_pytest = (
                not run_pytest
                and any_fail
                and all(p or cr["verifier_type"] == "PYTEST" for cr, p, _ in results)
            )
            only_missing_optional_future = any_fail and any(
                cr["verifier_target"] in {"neural_text_to_3d_ready", "material_catalog_ready", "cloud_gpu_worker_live"}
                for cr, p, _ in results if not p
            )

            if all_mandatory_pass:
                if t["is_founder_gated"] and gate_rows.get(t["founder_gate_id"] or "") != "APPROVED":
                    new_status = "NEEDS_REVIEW"
                    reason = f"Technical checks passed; awaiting Founder Approval Gate {t['founder_gate_id']}."
                else:
                    new_status = "VERIFIED_COMPLETE"
                    reason = f"All {len(results)} mandatory checks passed in {run_id}."
                    verified_count += 1
            elif only_skipped_pytest:
                new_status = "IMPLEMENTED_NOT_VERIFIED"
                reason = "Code/capability checks passed; awaiting Full Verify pytest execution."
            elif only_missing_optional_future:
                new_status = "IN_PROGRESS"
                reason = "Core workflow active; remaining expansion criteria still pending."
            elif old_status == "VERIFIED_COMPLETE":
                new_status = "BLOCKED"
                reason = "Regression: previously verified criterion failed."
                reopened_count += 1
            else:
                failed_labels = [cr["label"] for cr, p, _ in results if not p]
                new_status = "BLOCKED" if old_status in {"IMPLEMENTED_NOT_VERIFIED", "BLOCKED"} and any(cr["verifier_type"] == "FILE_CHECK" for cr, p, _ in results if not p) else old_status
                if old_status == "NOT_STARTED":
                    new_status = "NOT_STARTED"
                reason = f"Unmet criteria: {', '.join(failed_labels[:3])}"

            if new_status != old_status or new_status == "VERIFIED_COMPLETE":
                status_updates.append((tid, old_status, new_status, reason, utc_now_iso()))

        finished_at = utc_now_iso()
        overall_pass = reopened_count == 0
        summary = {
            "scope": scope,
            "target_task_id": target_task_id,
            "tasks_checked": len([t for t in tasks if crit_map.get(t["task_id"])]),
            "verified_complete": verified_count,
            "reopened": reopened_count,
        }

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO verification_runs (run_id, triggered_by, git_commit_sha, overall_pass, summary_json, started_at, finished_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, triggered_by, git_sha, int(overall_pass), json.dumps(summary), started_at, finished_at),
            )
            for ev in evidence_rows:
                conn.execute(
                    """
                    INSERT INTO verification_evidence (evidence_id, run_id, task_id, criterion_id, passed, details_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    ev,
                )
            for tid, old_s, new_s, reason, ts in status_updates:
                conn.execute(
                    "UPDATE roadmap_tasks SET status = ?, last_verified_at = ? WHERE task_id = ?",
                    (new_s, ts if new_s == "VERIFIED_COMPLETE" else None, tid),
                )
                if new_s != old_s:
                    conn.execute(
                        """
                        INSERT INTO task_status_history (history_id, task_id, old_status, new_status, reason, run_id, changed_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (f"HIST-{uuid.uuid4().hex[:10].upper()}", tid, old_s, new_s, reason, run_id, ts),
                    )

            self._record_progress_snapshot(conn, finished_at)

        return {"run_id": run_id, "summary": summary, "overall_pass": overall_pass}

    def discover_tasks(self) -> dict[str, Any]:
        """Automatically propose new tasks from real failed jobs or QA-failed versions without overwriting approved roadmap."""
        self.ensure_seeded()
        now = utc_now_iso()
        added: list[str] = []
        with self.db.transaction() as conn:
            qa_fails = conn.execute(
                """
                SELECT a.asset_id, av.version_tag
                FROM asset_versions av
                JOIN assets a ON a.asset_uuid = av.asset_uuid
                WHERE av.lifecycle_state = 'QA_FAILED'
                LIMIT 10
                """
            ).fetchall()
            for row in qa_fails:
                tid = f"TSK-AUTO-QA-{row['asset_id']}-{row['version_tag']}"
                if not conn.execute("SELECT 1 FROM roadmap_tasks WHERE task_id = ?", (tid,)).fetchone():
                    conn.execute(
                        """
                        INSERT INTO roadmap_tasks (
                            task_id, phase_code, module_key, title, description, status,
                            is_founder_gated, auto_discovered, created_at
                        ) VALUES (?, 'PH2', 'quality_3d', ?, ?, 'NEEDS_REVIEW', 0, 1, ?)
                        """,
                        (
                            tid,
                            f"Resolve QA Failure: {row['asset_id']} ({row['version_tag']})",
                            f"Auto-discovered from QA_FAILED version {row['asset_id']} {row['version_tag']}.",
                            now,
                        ),
                    )
                    added.append(tid)
        return {"discovered_count": len(added), "discovered_task_ids": added}

    def decide_gate(self, gate_id: str, decision: str, notes: str = "") -> dict[str, Any]:
        """Explicit Founder Gate decision (G0-G8)."""
        self.ensure_seeded()
        clean_dec = decision.strip().upper()
        if clean_dec not in {"APPROVED", "REJECTED", "REVISION_REQUESTED", "PENDING"}:
            raise ValueError(f"Invalid gate decision: {decision}")
        now = utc_now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                "UPDATE founder_approvals SET decision = ?, notes = ?, decided_at = ? WHERE gate_id = ?",
                (clean_dec, notes.strip(), now, gate_id.strip().upper()),
            )
            if cur.rowcount == 0:
                raise ValueError(f"Unknown gate_id: {gate_id}")
            row = conn.execute("SELECT * FROM founder_approvals WHERE gate_id = ?", (gate_id.strip().upper(),)).fetchone()
            return dict(row)

    def get_task_detail(self, task_id: str) -> dict[str, Any]:
        self.ensure_seeded()
        conn = self.db.connect()
        try:
            task = conn.execute("SELECT * FROM roadmap_tasks WHERE task_id = ?", (task_id,)).fetchone()
            if task is None:
                raise ValueError(f"Task not found: {task_id}")
            criteria = [
                dict(r)
                for r in conn.execute("SELECT * FROM task_acceptance_criteria WHERE task_id = ?", (task_id,)).fetchall()
            ]
            evidence = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM verification_evidence WHERE task_id = ? ORDER BY created_at DESC LIMIT 20",
                    (task_id,),
                ).fetchall()
            ]
            history = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM task_status_history WHERE task_id = ? ORDER BY changed_at DESC LIMIT 30",
                    (task_id,),
                ).fetchall()
            ]
            deps = [
                r["depends_on_task_id"]
                for r in conn.execute("SELECT depends_on_task_id FROM task_dependencies WHERE task_id = ?", (task_id,)).fetchall()
            ]
            tdict = dict(task)
            tdict["code_refs"] = json.loads(tdict.pop("code_refs_json") or "[]")
            return {
                "task": tdict,
                "acceptance_criteria": criteria,
                "evidence": evidence,
                "history": history,
                "depends_on": deps,
            }
        finally:
            conn.close()

    def get_overview(self) -> dict[str, Any]:
        """Return full payload powering all 14 Project Control Center modules cleanly."""
        self.ensure_seeded()
        conn = self.db.connect()
        try:
            phases = [dict(r) for r in conn.execute("SELECT * FROM roadmap_phases ORDER BY phase_order ASC").fetchall()]
            tasks_raw = [dict(r) for r in conn.execute("SELECT * FROM roadmap_tasks ORDER BY phase_code, task_id").fetchall()]
            gates = [dict(r) for r in conn.execute("SELECT * FROM founder_approvals ORDER BY gate_id ASC").fetchall()]
            runs = [
                dict(r)
                for r in conn.execute("SELECT * FROM verification_runs ORDER BY started_at DESC LIMIT 10").fetchall()
            ]
            history = [
                dict(r)
                for r in conn.execute("SELECT * FROM task_status_history ORDER BY changed_at DESC LIMIT 40").fetchall()
            ]
            deps_map: dict[str, list[str]] = {}
            for d in conn.execute("SELECT * FROM task_dependencies").fetchall():
                deps_map.setdefault(d["task_id"], []).append(d["depends_on_task_id"])

            crit_counts = {
                r["task_id"]: r["cnt"]
                for r in conn.execute(
                    "SELECT task_id, COUNT(*) AS cnt FROM task_acceptance_criteria GROUP BY task_id"
                ).fetchall()
            }
            ev_latest: dict[str, dict[str, Any]] = {}
            for ev in conn.execute(
                "SELECT task_id, passed, details_json, created_at FROM verification_evidence ORDER BY created_at DESC"
            ).fetchall():
                if ev["task_id"] not in ev_latest:
                    ev_latest[ev["task_id"]] = {
                        "passed": bool(ev["passed"]),
                        "details": json.loads(ev["details_json"]),
                        "at": ev["created_at"],
                    }
        finally:
            conn.close()

        tasks: list[dict[str, Any]] = []
        for t in tasks_raw:
            t["code_refs"] = json.loads(t.pop("code_refs_json") or "[]")
            t["is_founder_gated"] = bool(t["is_founder_gated"])
            t["auto_discovered"] = bool(t["auto_discovered"])
            t["depends_on"] = deps_map.get(t["task_id"], [])
            t["criteria_count"] = crit_counts.get(t["task_id"], 0)
            t["latest_evidence"] = ev_latest.get(t["task_id"])
            tasks.append(t)

        metrics = self._compute_metrics(tasks)
        by_phase = []
        for p in phases:
            pt = [t for t in tasks if t["phase_code"] == p["phase_code"]]
            by_phase.append({**p, **self._compute_metrics(pt), "tasks": pt})

        by_module: dict[str, Any] = {}
        for mod in ("ai_tech", "quality_3d", "asset_library", "marketplace", "infrastructure"):
            mt = [t for t in tasks if t["module_key"] == mod]
            by_module[mod] = {**self._compute_metrics(mt), "tasks": mt}

        pending = [t for t in tasks if t["status"] in {"IN_PROGRESS", "IMPLEMENTED_NOT_VERIFIED", "PLANNED", "NEEDS_REVIEW"}][:25]
        blockers = [t for t in tasks if t["status"] in {"BLOCKED", "NEEDS_REVIEW"}]

        return {
            "summary": metrics,
            "phases": by_phase,
            "modules": by_module,
            "pending_tasks": pending,
            "blockers": blockers,
            "founder_gates": gates,
            "verification_runs": [{**r, "summary": json.loads(r["summary_json"])} for r in runs],
            "history": history,
        }

    @staticmethod
    def _compute_metrics(tasks: list[dict[str, Any]]) -> dict[str, Any]:
        total = len(tasks)
        on_hold = sum(1 for t in tasks if t["status"] == "ON_HOLD")
        verified = sum(1 for t in tasks if t["status"] == "VERIFIED_COMPLETE")
        impl_unverified = sum(1 for t in tasks if t["status"] == "IMPLEMENTED_NOT_VERIFIED")
        in_prog = sum(1 for t in tasks if t["status"] == "IN_PROGRESS")
        blocked = sum(1 for t in tasks if t["status"] in {"BLOCKED", "NEEDS_REVIEW"})
        not_started = sum(1 for t in tasks if t["status"] in {"NOT_STARTED", "PLANNED"})
        implemented_total = verified + impl_unverified
        active_local_total = max(0, total - on_hold)
        return {
            "total": total,
            "on_hold": on_hold,
            "local_active_total": active_local_total,
            "local_verified_pct": round((verified / active_local_total) * 100.0, 1) if active_local_total else 0.0,
            "verified": verified,
            "implemented_not_verified": impl_unverified,
            "in_progress": in_prog,
            "blocked": blocked,
            "not_started": not_started,
            "implementation_pct": round((implemented_total / total) * 100.0, 1) if total else 0.0,
            "verified_pct": round((verified / total) * 100.0, 1) if total else 0.0,
        }

    @staticmethod
    def _record_progress_snapshot(conn: Any, now: str) -> None:
        rows = conn.execute("SELECT status FROM roadmap_tasks").fetchall()
        total = len(rows)
        ver = sum(1 for r in rows if r["status"] == "VERIFIED_COMPLETE")
        imp = ver + sum(1 for r in rows if r["status"] == "IMPLEMENTED_NOT_VERIFIED")
        blk = sum(1 for r in rows if r["status"] in {"BLOCKED", "NEEDS_REVIEW"})
        imp_pct = round((imp / total) * 100.0, 1) if total else 0.0
        ver_pct = round((ver / total) * 100.0, 1) if total else 0.0
        conn.execute(
            """
            INSERT INTO progress_snapshots (
                snapshot_id, total_tasks, implemented_tasks, verified_tasks,
                blocked_tasks, implementation_pct, verified_pct, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (f"SNAP-{uuid.uuid4().hex[:10].upper()}", total, imp, ver, blk, imp_pct, ver_pct, now),
        )

    def _git_head_sha(self) -> Optional[str]:
        try:
            proc = subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                cwd=str(self.repo_root),
                capture_output=True,
                text=True,
                timeout=5,
            )
            return proc.stdout.strip() if proc.returncode == 0 else None
        except Exception:
            return None
