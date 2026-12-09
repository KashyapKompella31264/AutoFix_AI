"""Atomic job execution; application errors and telemetry errors are independent."""

from __future__ import annotations

import time
from collections.abc import Mapping
from contextlib import nullcontext
from pathlib import Path
from typing import Any
from uuid import UUID

from app.agent.graph import run_agent
from app.agent.nodes import RepairCancelled
from app.agent.state import AgentState
from app.benchmarks.bugsinpy import BugsInPyAdapter
from app.config import config
from app.db.repository import claim_job, create_evaluation, emit_event, get_job, update_job_status
from app.domain.schemas import EventType, JobOutcome, JobStatus
from app.observability.repair import RepairTelemetry, persist_status


def fail_job(job_id: UUID | str, error: Exception, result: dict[str, Any] | None = None) -> None:
    job = get_job(job_id)
    if job and job.status in (JobStatus.QUEUED, JobStatus.RUNNING):
        cancelled = job.cancel_requested or isinstance(error, RepairCancelled)
        message = config.mlflow.safe_error(error)
        update_job_status(
            job_id,
            JobStatus.CANCELLED if cancelled else JobStatus.FAILED,
            None if cancelled else JobOutcome.INFRASTRUCTURE_ERROR,
            error_code=message,
            result=result,
        )
        emit_event(
            job_id, EventType.CANCELLED if cancelled else EventType.FAILED, {"error": message}
        )


def run_job_worker(job_id: UUID | str) -> None:
    if not claim_job(job_id):
        return
    telemetry = None
    state: AgentState = {}
    started = time.monotonic()
    emit_event(job_id, EventType.STARTED, {"job_id": str(job_id)})
    job = get_job(job_id)
    if job is None:
        return
    try:
        if config.demo_mode and (
            job.repo != "builtin:off-by-one"
            or job.config.get("fixture_id") != "off-by-one"
            or job.mode.value != "live"
        ):
            raise RuntimeError("Demo worker refused non-fixture execution")
        # The telemetry facade never lets backend/auth/trace errors interrupt repair.
        try:
            telemetry = RepairTelemetry(job_id)
            telemetry.start(job)
        except Exception:
            telemetry = None
        with telemetry.span("repair") if telemetry else nullcontext():
            state = run_agent(
                job_id=str(job_id),
                mode=job.mode.value,
                base_sha=job.base_sha or "",
                issue=job.issue or "",
                expected_behavior=job.expected_behavior or "",
                config=job.config,
                variant=job.config.get("variant", "D"),
                telemetry=telemetry,
            )
        latest = get_job(job_id)
        if latest is None or latest.cancel_requested:
            raise RepairCancelled("Cancellation requested")
        outcome = JobOutcome(state.get("outcome", "unresolved"))
        if job.mode.value == "benchmark":
            adapter = BugsInPyAdapter(Path(job.config["benchmark_manifest"]))
            evaluation = adapter.evaluate_frozen_patch(
                job.config["task_id"], state.get("final_diff", "")
            )
            create_evaluation(
                evaluation.evaluation_id,
                job_id,
                evaluation.task_id,
                evaluation.frozen_hash,
                evaluation.outcome,
                evaluation.bug_tests,
                evaluation.regression_tests,
                None,
                "docker-independent-v1",
            )
            state["evaluation"] = {
                "id": str(evaluation.evaluation_id),
                "frozen_hash": evaluation.frozen_hash,
                "outcome": evaluation.outcome,
                "regression_failed": not bool(
                    (evaluation.regression_tests or {}).get("meaningful_pass")
                ),
            }
            outcome = JobOutcome(evaluation.outcome)
            emit_event(job_id, EventType.EVALUATION_RESULT, state["evaluation"])
        result = {
            key: state.get(key)
            for key in (
                "final_diff",
                "root_cause_summary",
                "baseline_result",
                "final_test_result",
                "attempt_count",
                "token_usage",
                "llm_usage",
                "token_budget",
                "tool_call_count",
                "llm_call_count",
                "ast_localized",
                "tool_lifecycle",
                "evaluation",
            )
        }
        result["telemetry"] = {"status": "pending" if config.mlflow.enabled else "disabled"}
        update_job_status(
            job_id,
            JobStatus.FINISHED,
            outcome,
            result=result,
            mlflow_run_id=telemetry.run_id if telemetry else None,
        )
        completion = finish_telemetry(telemetry, state, int((time.monotonic() - started) * 1000))
        if telemetry is None or completion.get("status") in ("unavailable", "failed"):
            directory = config.artifact_dir / str(job_id)
            directory.mkdir(parents=True, exist_ok=True)
            persist_status(str(job_id), directory, completion)
        emit_event(
            job_id,
            EventType.FINISHED,
            {"outcome": outcome.value, "attempts": state.get("attempt_count", 0)},
        )
    except Exception as error:
        state = getattr(error, "repair_state", state)
        evidence = {
            k: state.get(k)
            for k in (
                "baseline_result",
                "final_test_result",
                "attempt_count",
                "token_usage",
                "llm_usage",
                "token_budget",
                "tool_call_count",
                "llm_call_count",
                "ast_localized",
                "tool_lifecycle",
            )
        }
        fail_job(job_id, error, result=evidence)
        finish_telemetry(telemetry, state, int((time.monotonic() - started) * 1000), failed=True)


def finish_telemetry(
    telemetry: RepairTelemetry | None, state: Mapping[str, Any], elapsed: int, failed: bool = False
) -> dict[str, Any]:
    if telemetry is None:
        return {"status": "unavailable"}
    try:
        return telemetry.finish(state, elapsed, failed=failed)
    except Exception as error:
        return {"status": "failed", "errors": [config.mlflow.safe_error(error)]}
