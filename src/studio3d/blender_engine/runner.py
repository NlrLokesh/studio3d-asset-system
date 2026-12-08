"""Host-side headless Blender 5.3 subprocess runner and batch processor."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from studio3d.blender_engine.textures import pack_urp_mask_map
from studio3d.core.exceptions import JobExecutionError
from studio3d.core.logging_setup import get_logger
from studio3d.core.models import StudioConfig

logger = get_logger("blender_engine")

WORKER_SCRIPT = Path(__file__).resolve().parent / "scripts" / "pipeline_worker.py"


class BlenderRunner:
    """Executes headless Blender 5.3 production jobs cleanly and parses structured reports."""

    def __init__(self, config: StudioConfig) -> None:
        self.config = config
        self.blender_exe = Path(config.blender_exe)

    def ensure_available(self) -> None:
        if not self.blender_exe.is_file():
            raise JobExecutionError(f"Blender executable not found: {self.blender_exe}")
        if not WORKER_SCRIPT.is_file():
            raise JobExecutionError(f"Blender worker script missing: {WORKER_SCRIPT}")

    def run_job(self, spec: dict[str, Any], timeout_sec: int = 300) -> dict[str, Any]:
        """Run one Blender production pipeline job and pack URP textures."""
        self.ensure_available()
        out_dir = Path(spec["output_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        spec_path = out_dir / "job_spec.json"
        spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")

        cmd = [
            str(self.blender_exe),
            "--background",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "1",
            "--python",
            str(WORKER_SCRIPT),
            "--",
            str(spec_path),
        ]
        logger.info("Launching Blender 5.3 job -> %s", out_dir)
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        if proc.returncode != 0:
            logger.error("Blender stderr: %s", proc.stderr[-2000:])
            raise JobExecutionError(
                f"Blender exited with code {proc.returncode}:\nSTDERR: {proc.stderr.strip()[-800:]}\nSTDOUT: {proc.stdout.strip()[-400:]}"
            )

        report_path = out_dir / "blender_report.json"
        if not report_path.is_file():
            raise JobExecutionError(
                f"Blender finished but did not emit {report_path}. Stdout tail: {proc.stdout[-400:]}"
            )
        report = json.loads(report_path.read_text(encoding="utf-8"))

        # Post-process baked PBR textures into Unity 6 URP MaskMap (R=Metallic, G=AO, A=Smoothness).
        textures = report.get("files", {}).get("textures", {})
        if {"metallic", "ao", "roughness"}.issubset(textures.keys()):
            from studio3d.qa.validators import CATEGORY_TO_BUDGET_KEY

            cat = str(spec.get("category", "PROP")).upper()
            budget_key = CATEGORY_TO_BUDGET_KEY.get(cat, "prop")
            budget = self.config.android_budgets.get(budget_key)
            max_tex = budget.max_texture_size if budget else 1024
            mask_out = out_dir / "textures" / "urp_mask_map.png"
            pack_urp_mask_map(
                metallic_path=Path(textures["metallic"]),
                ao_path=Path(textures["ao"]),
                roughness_path=Path(textures["roughness"]),
                output_path=mask_out,
                max_size=max_tex,
            )
            textures["urp_mask_map"] = str(mask_out.resolve())
            report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

        logger.info(
            "Blender job succeeded: %s (LOD0=%s tris)",
            report.get("asset_name"),
            report.get("polycount", {}).get("lod0"),
        )
        return report

    def run_batch(self, specs: list[dict[str, Any]], timeout_sec: int = 300) -> list[dict[str, Any]]:
        """Execute a batch of Blender jobs sequentially to stay within 16 GB RAM."""
        results: list[dict[str, Any]] = []
        for idx, spec in enumerate(specs, start=1):
            logger.info("Batch item %d/%d", idx, len(specs))
            try:
                rep = self.run_job(spec, timeout_sec=timeout_sec)
                results.append({"status": "ok", "report": rep})
            except Exception as exc:
                results.append({"status": "error", "error": str(exc), "spec": spec})
        return results
