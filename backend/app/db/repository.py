"""Database repository layer for jobs, events, attempts, evaluations, campaigns."""

from __future__ import annotations

import json
from contextlib import closing
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from app.db.connection import get_connection, transaction
from app.domain.schemas import (
    CampaignSummary,
    EventType,
    JobDetail,
    JobOutcome,
    JobStatus,
    JobSummary,
    PatchAttempt,
    TestResult,
)
from app.observability.redaction import redact_payload


def _row_to_job_summary(row: Any) -> JobSummary:
    return JobSummary(
        id=UUID(row["id"]),
        mode=row["mode"],
        repo=row["repo"],
        base_sha=row["base_sha"],
        config=json.loads(row["config_json"]),
        status=JobStatus(row["status"]),
        outcome=JobOutcome(row["outcome"]) if row["outcome"] else None,
        created_at=datetime.fromisoformat(row["created_at"]),
        started_at=datetime.fromisoformat(row["started_at"]) if row["started_at"] else None,
        finished_at=datetime.fromisoformat(row["finished_at"]) if row["finished_at"] else None,
    )


def _row_to_job_detail(row: Any) -> JobDetail:
    attempts = get_attempts(UUID(row["id"]))
    return JobDetail(
        id=UUID(row["id"]),
        mode=row["mode"],
        repo=row["repo"],
        base_sha=row["base_sha"],
        issue=row["issue"],
        expected_behavior=json.loads(row["config_json"]).get("expected_behavior")
        if row["config_json"]
        else None,
        config=json.loads(row["config_json"]) if row["config_json"] else {},
        status=JobStatus(row["status"]),
        outcome=JobOutcome(row["outcome"]) if row["outcome"] else None,
        attempts=attempts,
        progress={"events": get_events(UUID(row["id"]))},
        result=json.loads(row["result_json"]) if row["result_json"] else None,
        error_code=row["error_code"],
        created_at=datetime.fromisoformat(row["created_at"]),
        started_at=datetime.fromisoformat(row["started_at"]) if row["started_at"] else None,
        finished_at=datetime.fromisoformat(row["finished_at"]) if row["finished_at"] else None,
        cancel_requested=bool(row["cancel_requested"]),
        mlflow_run_id=row["mlflow_run_id"],
    )


def create_job(
    mode: str,
    repo: str | None,
    base_sha: str | None,
    issue: str | None,
    config: dict[str, Any],
) -> UUID:
    """Create a new job and return its ID."""
    job_id = uuid4()
    now = datetime.utcnow().isoformat()
    with transaction() as conn:
        conn.execute(
            """
            INSERT INTO jobs (id, mode, repo, base_sha, issue, config_json, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'queued', ?)
            """,
            (str(job_id), mode, repo, base_sha, issue, json.dumps(config), now),
        )
    return job_id


def get_job(job_id: UUID | str) -> JobDetail | None:
    """Get full job details."""
    with closing(get_connection()) as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (str(job_id),)).fetchone()
    return _row_to_job_detail(row) if row else None


def get_jobs(
    limit: int = 50, offset: int = 0, query: str = "", status: str = ""
) -> list[JobSummary]:
    """List jobs with pagination."""
    with closing(get_connection()) as conn:
        rows = conn.execute(
            (
                "SELECT * FROM jobs WHERE (?='' OR status=?) AND (?='' OR "
                "instr(lower(COALESCE(repo,'') || ' ' || COALESCE(issue,'') || ' ' || "
                "id),lower(?))>0) ORDER BY created_at DESC LIMIT ? OFFSET ?"
            ),
            (status, status, query, query, limit, offset),
        ).fetchall()
    return [_row_to_job_summary(r) for r in rows]


# Stable controller/persistence interface.
def update_job_status(  # noqa: PLR0913, PLR0917
    job_id: UUID | str,
    status: JobStatus,
    outcome: JobOutcome | None = None,
    error_code: str | None = None,
    result: dict[str, Any] | None = None,
    mlflow_run_id: str | None = None,
) -> None:
    """Update job status and optional outcome/result."""
    now = datetime.utcnow().isoformat()
    with transaction() as conn:
        if status == JobStatus.RUNNING:
            conn.execute(
                "UPDATE jobs SET status = ?, started_at = ? WHERE id = ?",
                (status.value, now, str(job_id)),
            )
        elif status in (JobStatus.FINISHED, JobStatus.FAILED, JobStatus.CANCELLED):
            conn.execute(
                """
                UPDATE jobs SET status = ?, outcome = ?, finished_at = ?,
                    error_code = ?, result_json = ?, mlflow_run_id = COALESCE(?, mlflow_run_id)
                WHERE id = ?
                """,
                (
                    status.value,
                    outcome.value if outcome else None,
                    now,
                    error_code,
                    json.dumps(result) if result else None,
                    mlflow_run_id,
                    str(job_id),
                ),
            )
        else:
            conn.execute(
                "UPDATE jobs SET status = ? WHERE id = ?",
                (status.value, str(job_id)),
            )


def request_cancel(job_id: UUID | str) -> bool:
    """Mark job as cancel requested. Returns True if job was running."""
    with transaction() as conn:
        cursor = conn.execute(
            (
                "UPDATE jobs SET cancel_requested = 1, finished_at = CASE WHEN "
                "status='queued' THEN datetime('now') ELSE finished_at END, status = CASE"
                " WHEN status='queued' THEN 'cancelled' ELSE status END WHERE id = ? AND "
                "status IN ('queued','running')"
            ),
            (str(job_id),),
        )
    return cursor.rowcount > 0


def claim_job(job_id: UUID | str) -> bool:
    """A single atomic transition prevents duplicate execution across workers."""
    with transaction() as conn:
        result = conn.execute(
            (
                "UPDATE jobs SET status='running', started_at=? WHERE id=? AND "
                "status='queued' AND cancel_requested=0"
            ),
            (datetime.utcnow().isoformat(), str(job_id)),
        )
        return result.rowcount == 1


def emit_event(job_id: UUID | str, event_type: EventType, payload: dict[str, Any]) -> int:
    """Allocate and persist a per-job sequence in one write transaction."""
    with transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        seq = conn.execute(
            "SELECT COALESCE(MAX(seq),0)+1 FROM events WHERE job_id=?", (str(job_id),)
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO events(job_id,seq,ts,type,sanitized_payload_json) VALUES (?,?,?,?,?)",
            (
                str(job_id),
                seq,
                datetime.utcnow().isoformat(),
                event_type.value,
                json.dumps(_sanitize_payload(payload)),
            ),
        )
    return int(seq)


def add_event(job_id: UUID | str, seq: int, event_type: EventType, payload: dict[str, Any]) -> None:
    """Persist an event for SSE replay."""
    now = datetime.utcnow().isoformat()
    # Sanitize: remove absolute paths, tokens, large objects
    sanitized = _sanitize_payload(payload)
    with transaction() as conn:
        conn.execute(
            """
            INSERT INTO events (job_id, seq, ts, type, sanitized_payload_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (str(job_id), seq, now, event_type.value, json.dumps(sanitized)),
        )


def get_events(job_id: UUID | str, after_seq: int = 0) -> list[dict[str, Any]]:
    """Get events for SSE replay."""
    with closing(get_connection()) as conn:
        rows = conn.execute(
            (
                "SELECT seq, ts, type, sanitized_payload_json FROM events WHERE job_id = "
                "? AND seq > ? ORDER BY seq"
            ),
            (str(job_id), after_seq),
        ).fetchall()
    return [
        {
            "id": r["seq"],
            "event": r["type"],
            "timestamp": r["ts"] + "Z",
            "data": json.loads(r["sanitized_payload_json"]),
        }
        for r in rows
    ]


def get_latest_event_seq(job_id: UUID | str) -> int:
    """Get the latest event sequence number."""
    with closing(get_connection()) as conn:
        row = conn.execute(
            "SELECT MAX(seq) as max_seq FROM events WHERE job_id = ?",
            (str(job_id),),
        ).fetchone()
    return row["max_seq"] or 0


def _sanitize_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove sensitive data from event payloads."""

    return redact_payload(payload)


# Stable controller/persistence interface.
def add_attempt(  # noqa: PLR0913, PLR0917
    job_id: UUID | str,
    number: int,
    diff_hash: str,
    patch_path: str | None = None,
    development_test: TestResult | None = None,
    latency_ms: int = 0,
    tokens: dict[str, Any] | None = None,
    status: str = "pending",
) -> None:
    """Record a patch attempt."""
    with transaction() as conn:
        conn.execute(
            """
            INSERT INTO attempts (job_id, number, diff_hash, patch_path, development_test_json,
latency_ms, tokens_json, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(job_id),
                number,
                diff_hash,
                patch_path,
                json.dumps(development_test.model_dump()) if development_test else None,
                latency_ms,
                json.dumps(tokens) if tokens else None,
                status,
            ),
        )


def get_attempts(job_id: UUID | str) -> list[PatchAttempt]:
    """Get all attempts for a job."""
    with closing(get_connection()) as conn:
        rows = conn.execute(
            "SELECT * FROM attempts WHERE job_id = ? ORDER BY number",
            (str(job_id),),
        ).fetchall()
    return [
        PatchAttempt(
            number=r["number"],
            diff_hash=r["diff_hash"],
            patch_path=r["patch_path"],
            development_test=TestResult(**json.loads(r["development_test_json"]))
            if r["development_test_json"]
            else None,
            latency_ms=r["latency_ms"],
            tokens=json.loads(r["tokens_json"]) if r["tokens_json"] else {},
            status=r["status"],
        )
        for r in rows
    ]


# Stable controller/persistence interface.
def create_evaluation(  # noqa: PLR0913, PLR0917
    evaluation_id: UUID,
    job_id: UUID | str,
    task_id: str,
    frozen_hash: str,
    outcome: str,
    bug_tests: dict[str, Any] | None,
    regression: dict[str, Any] | None,
    reference_path: str | None,
    evaluator_version: str,
) -> None:
    """Record benchmark evaluation result."""
    with transaction() as conn:
        conn.execute(
            """
            INSERT INTO evaluations (id, job_id, task_id, frozen_hash, outcome, bug_tests_json,
regression_json, reference_path, evaluator_version)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(evaluation_id),
                str(job_id),
                task_id,
                frozen_hash,
                outcome,
                json.dumps(bug_tests) if bug_tests else None,
                json.dumps(regression) if regression else None,
                reference_path,
                evaluator_version,
            ),
        )


def get_evaluation(evaluation_id: UUID) -> dict[str, Any] | None:
    """Get evaluation by ID."""
    with closing(get_connection()) as conn:
        row = conn.execute(
            "SELECT * FROM evaluations WHERE id = ?", (str(evaluation_id),)
        ).fetchone()
    return dict(row) if row else None


def create_campaign(
    campaign_id: UUID,
    task_manifest: dict[str, Any],
    variants: list[str],
    config: dict[str, Any],
) -> None:
    """Create a benchmark campaign."""
    now = datetime.utcnow().isoformat()
    with transaction() as conn:
        conn.execute(
            """
            INSERT INTO campaigns (id, task_manifest_json, variants_json, config_json, status,
created_at)
            VALUES (?, ?, ?, ?, 'queued', ?)
            """,
            (
                str(campaign_id),
                json.dumps(task_manifest),
                json.dumps(variants),
                json.dumps(config),
                now,
            ),
        )


def get_campaigns(limit: int = 20) -> list[CampaignSummary]:
    """List campaigns."""
    with closing(get_connection()) as conn:
        rows = conn.execute(
            "SELECT * FROM campaigns ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    for row in rows:
        campaign_detail(UUID(row["id"]))
    with closing(get_connection()) as conn:
        rows = conn.execute(
            "SELECT * FROM campaigns ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [
        CampaignSummary(
            id=UUID(r["id"]),
            task_count=len(json.loads(r["task_manifest_json"]).get("tasks", [])),
            variants=json.loads(r["variants_json"]),
            status=JobStatus(r["status"]),
            created_at=datetime.fromisoformat(r["created_at"]),
        )
        for r in rows
    ]


def add_campaign_job(campaign_id: UUID, job_id: UUID | str, task_id: str, variant: str) -> None:
    """Link a job to a campaign."""
    with transaction() as conn:
        conn.execute(
            """
            INSERT INTO campaign_jobs (campaign_id, job_id, task_id, variant)
            VALUES (?, ?, ?, ?)
            """,
            (str(campaign_id), str(job_id), task_id, variant),
        )


def campaign_detail(campaign_id: UUID) -> dict[str, Any] | None:
    """Compute campaign state and measured results from persisted child jobs."""
    with closing(get_connection()) as conn:
        row = conn.execute("SELECT * FROM campaigns WHERE id=?", (str(campaign_id),)).fetchone()
        if row is None:
            return None
        children = conn.execute(
            (
                "SELECT j.*,c.task_id,c.variant FROM campaign_jobs c JOIN jobs j ON "
                "j.id=c.job_id WHERE c.campaign_id=? ORDER BY j.created_at"
            ),
            (str(campaign_id),),
        ).fetchall()
    variants = json.loads(row["variants_json"])
    tasks = json.loads(row["task_manifest_json"])["tasks"]
    jobs = []
    for child in children:
        result = json.loads(child["result_json"] or "{}")
        elapsed = None
        if child["started_at"] and child["finished_at"]:
            elapsed = (
                datetime.fromisoformat(child["finished_at"])
                - datetime.fromisoformat(child["started_at"])
            ).total_seconds() * 1000
        jobs.append(
            {
                "id": child["id"],
                "task_id": child["task_id"],
                "variant": child["variant"],
                "status": child["status"],
                "outcome": child["outcome"],
                "error_code": child["error_code"],
                "mlflow_run_id": child["mlflow_run_id"],
                "latency_ms": elapsed,
                "patch_applied": bool(result.get("final_diff")),
                "tool_calls": result.get("tool_call_count"),
                "total_tokens": (result.get("token_usage") or {}).get("total_tokens"),
                "regression_failed": result.get("evaluation", {}).get("regression_failed"),
            }
        )
    statuses = [child["status"] for child in children]
    terminal = {"finished", "failed", "cancelled"}
    complete = len(children) == len(tasks) * len(variants) and all(
        status in terminal for status in statuses
    )
    status = (
        (
            "failed"
            if "failed" in statuses
            else "cancelled"
            if all(s == "cancelled" for s in statuses)
            else "finished"
        )
        if complete
        else "running"
        if any(s != "queued" for s in statuses)
        else "queued"
    )
    with transaction() as conn:
        conn.execute("UPDATE campaigns SET status=? WHERE id=?", (status, str(campaign_id)))
    return {
        "id": str(campaign_id),
        "task_count": len(tasks),
        "variants": variants,
        "status": status,
        "created_at": row["created_at"],
        "jobs": jobs,
    }


def add_telemetry_outbox(job_id: UUID | str, payload: dict[str, Any]) -> None:
    """Queue telemetry for async upload."""
    with transaction() as conn:
        conn.execute(
            """
            INSERT INTO telemetry_outbox (job_id, payload_json, status)
            VALUES (?, ?, 'pending')
            """,
            (str(job_id), json.dumps(payload)),
        )


def get_pending_telemetry(limit: int = 10) -> list[dict[str, Any]]:
    """Get pending telemetry entries for retry."""
    with closing(get_connection()) as conn:
        rows = conn.execute(
            "SELECT * FROM telemetry_outbox WHERE status = 'pending' ORDER BY created_at LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def update_telemetry_status(outbox_id: int, status: str, remote_id: str | None = None) -> None:
    """Update telemetry outbox entry status."""
    with transaction() as conn:
        conn.execute(
            (
                "UPDATE telemetry_outbox SET status = ?, remote_id = ?, retry_count = "
                "retry_count + 1 WHERE id = ?"
            ),
            (status, remote_id, outbox_id),
        )
