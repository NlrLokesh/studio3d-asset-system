"""Persistent SQLite-backed job queue and execution runner."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from studio3d.core.exceptions import JobExecutionError
from studio3d.core.logging_setup import get_logger
from studio3d.core.models import JobRecord, JobStatus, utc_now_iso
from studio3d.registry.database import DatabaseManager

logger = get_logger("jobs")


class JobManager:
    """Creates, tracks, and executes tracked pipeline jobs in SQLite."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def create_job(
        self,
        job_type: str,
        payload: Optional[dict[str, Any]] = None,
        asset_uuid: Optional[str] = None,
        version_tag: Optional[str] = None,
    ) -> JobRecord:
        """Create and persist a new QUEUED job with a sequential daily ID."""
        now = utc_now_iso()
        date_key = datetime.now(timezone.utc).strftime("%Y%m%d")
        prefix = f"JOB-{date_key}-"
        payload_dict = payload or {}

        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT job_id FROM jobs WHERE job_id LIKE ? ORDER BY job_id DESC LIMIT 1",
                (f"{prefix}%",),
            ).fetchone()
            next_seq = 1
            if row is not None:
                try:
                    next_seq = int(str(row["job_id"]).split("-")[-1]) + 1
                except ValueError:
                    next_seq = 1
            job_id = f"{prefix}{next_seq:04d}"

            conn.execute(
                """
                INSERT INTO jobs (
                    job_id, asset_uuid, version_tag, job_type, status,
                    payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    asset_uuid,
                    version_tag,
                    job_type,
                    JobStatus.QUEUED.value,
                    json.dumps(payload_dict),
                    now,
                ),
            )

        logger.info("Created job %s (type=%s)", job_id, job_type)
        return JobRecord(
            job_id=job_id,
            asset_uuid=asset_uuid,
            version_tag=version_tag,
            job_type=job_type,
            status=JobStatus.QUEUED,
            payload_json=payload_dict,
            created_at=now,
        )

    def start_job(self, job_id: str) -> JobRecord:
        """Transition a QUEUED job to RUNNING."""
        now = utc_now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE jobs
                SET status = ?, started_at = ?
                WHERE job_id = ? AND status = ?
                """,
                (JobStatus.RUNNING.value, now, job_id, JobStatus.QUEUED.value),
            )
            if cur.rowcount == 0:
                raise JobExecutionError(f"Job {job_id} cannot be started (missing or not QUEUED)")
        logger.info("Started job %s", job_id)
        return self.get_job(job_id)

    def complete_job(self, job_id: str, result: Optional[dict[str, Any]] = None) -> JobRecord:
        """Transition a RUNNING job to SUCCEEDED."""
        now = utc_now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE jobs
                SET status = ?, result_json = ?, finished_at = ?
                WHERE job_id = ? AND status = ?
                """,
                (
                    JobStatus.SUCCEEDED.value,
                    json.dumps(result or {}),
                    now,
                    job_id,
                    JobStatus.RUNNING.value,
                ),
            )
            if cur.rowcount == 0:
                raise JobExecutionError(f"Job {job_id} cannot be completed (missing or not RUNNING)")
        logger.info("Completed job %s", job_id)
        return self.get_job(job_id)

    def fail_job(self, job_id: str, error_message: str) -> JobRecord:
        """Transition a QUEUED or RUNNING job to FAILED and record the error."""
        now = utc_now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE jobs
                SET status = ?, error_message = ?, finished_at = ?
                WHERE job_id = ? AND status IN (?, ?)
                """,
                (
                    JobStatus.FAILED.value,
                    error_message,
                    now,
                    job_id,
                    JobStatus.QUEUED.value,
                    JobStatus.RUNNING.value,
                ),
            )
            if cur.rowcount == 0:
                raise JobExecutionError(f"Job {job_id} cannot be marked FAILED")
        logger.error("Job %s failed: %s", job_id, error_message)
        return self.get_job(job_id)

    def cancel_job(self, job_id: str) -> JobRecord:
        """Cancel a QUEUED job."""
        now = utc_now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE jobs
                SET status = ?, finished_at = ?
                WHERE job_id = ? AND status = ?
                """,
                (JobStatus.CANCELLED.value, now, job_id, JobStatus.QUEUED.value),
            )
            if cur.rowcount == 0:
                raise JobExecutionError(f"Only QUEUED jobs can be cancelled ({job_id})")
        logger.info("Cancelled job %s", job_id)
        return self.get_job(job_id)

    def recover_stale_running_jobs(self, reason: str = "Interrupted by server restart") -> int:
        """Transition any orphaned RUNNING jobs after process restart to FAILED cleanly."""
        now = utc_now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE jobs
                SET status = ?, error_message = ?, finished_at = ?
                WHERE status = ?
                """,
                (JobStatus.FAILED.value, reason, now, JobStatus.RUNNING.value),
            )
            recovered = int(cur.rowcount or 0)
        if recovered:
            logger.warning("Recovered %d stale RUNNING job(s) to FAILED", recovered)
        return recovered

    def run_job(self, job_id: str, handler: Callable[[JobRecord], dict[str, Any]]) -> JobRecord:
        """Execute a handler callable for job_id, capturing errors into SQLite."""
        job = self.start_job(job_id)
        try:
            result = handler(job)
            return self.complete_job(job_id, result)
        except Exception as exc:
            self.fail_job(job_id, f"{type(exc).__name__}: {exc}")
            raise

    def get_job(self, job_id: str) -> JobRecord:
        """Fetch a single job by ID."""
        conn = self.db.connect()
        try:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None:
                raise JobExecutionError(f"Job not found: {job_id}")
            return self._row_to_model(row)
        finally:
            conn.close()

    def list_jobs(self, limit: int = 50, status: Optional[JobStatus] = None) -> list[JobRecord]:
        """List recent jobs, optionally filtered by status."""
        conn = self.db.connect()
        try:
            if status is not None:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE status = ? ORDER BY created_at DESC, job_id DESC LIMIT ?",
                    (status.value, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM jobs ORDER BY created_at DESC, job_id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [self._row_to_model(row) for row in rows]
        finally:
            conn.close()

    @staticmethod
    def _row_to_model(row: Any) -> JobRecord:
        return JobRecord(
            job_id=row["job_id"],
            asset_uuid=row["asset_uuid"],
            version_tag=row["version_tag"],
            job_type=row["job_type"],
            status=JobStatus(row["status"]),
            payload_json=json.loads(row["payload_json"]) if row["payload_json"] else {},
            result_json=json.loads(row["result_json"]) if row["result_json"] else None,
            error_message=row["error_message"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            created_at=row["created_at"],
        )
