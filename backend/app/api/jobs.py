"""Jobs API endpoints: create, list, get, cancel, SSE, patch download."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.config import config
from app.db.repository import (
    create_job,
    emit_event,
    get_events,
    get_job,
    get_jobs,
    request_cancel,
    update_job_status,
)
from app.domain.schemas import EventType, JobCreate, JobDetail, JobOutcome, JobStatus, JobSummary
from app.jobs.queue import get_job_queue
from app.observability.metrics import job_observability
from app.repository.github import resolve_issue
from app.repository.manager import RepositoryManager
from app.security import demo_admission

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


def encode_sse(event: dict[str, Any]) -> str:
    payload = {**event["data"], "_timestamp": event["timestamp"]}
    return f"id: {event['id']}\nevent: {event['event']}\ndata: {json.dumps(payload)}\n\n"


class JobCreateResponse(BaseModel):
    job_id: UUID


@router.post("", response_model=JobCreateResponse, status_code=202)
async def create_job_endpoint(job: JobCreate) -> JobCreateResponse:
    """Create a new repair job."""
    # Validate mode-specific fields
    if job.mode == "live":
        if not job.repo_url:
            raise HTTPException(400, "repo_url required for live mode")
        if not RepositoryManager._is_valid_github_url(job.repo_url):
            raise HTTPException(400, "Public HTTPS GitHub repository URL required")
        if not job.issue_text and not job.issue_url:
            raise HTTPException(400, "issue_text or issue_url required for live mode")
    elif job.mode == "benchmark":
        # Benchmark jobs are created via campaign endpoint
        raise HTTPException(400, "Use /api/benchmarks/runs for benchmark jobs")

    if job.test_profile_id != "pytest":
        raise HTTPException(400, "Only the controlled pytest profile is currently supported")
    config_dict = {
        "repo_url": job.repo_url,
        "ref": job.ref,
        "test_profile_id": job.test_profile_id,
        "variant": job.variant.value,
        "expected_behavior": job.expected_behavior,
        "max_repair_attempts": config.agent.max_repair_attempts,
        "max_tool_calls": config.agent.max_tool_calls,
        "max_llm_calls": config.agent.max_llm_calls,
    }

    issue = job.issue_text or ""
    if job.issue_url:
        issue += "\n" + await resolve_issue(job.repo_url or "", job.issue_url)
    job_id = create_job(
        mode=job.mode.value,
        repo=job.repo_url,
        base_sha=None,  # Filled by worker after repo preparation
        issue=issue.strip(),
        config=config_dict,
    )

    emit_event(job_id, EventType.QUEUED, {"variant": job.variant.value})
    if not get_job_queue().enqueue(job_id):
        update_job_status(
            job_id,
            JobStatus.FAILED,
            JobOutcome.INFRASTRUCTURE_ERROR,
            error_code="WORKER_UNAVAILABLE",
        )
        raise HTTPException(503, "Worker unavailable or queue full")
    return JobCreateResponse(job_id=job_id)


@router.get("", response_model=list[JobSummary])
async def list_jobs(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    q: str = Query("", max_length=200),
    status: str = "",
) -> list[JobSummary]:
    """List jobs with pagination."""
    if status and status not in {s.value for s in JobStatus}:
        raise HTTPException(422, "Unknown job status")
    rows = get_jobs(limit=limit, offset=offset, query=q, status=status)
    return [row for row in rows if row.repo == "builtin:off-by-one"] if config.demo_mode else rows


@router.post("/fixtures/off-by-one", response_model=JobCreateResponse, status_code=202)
async def create_fixture_job() -> JobCreateResponse:
    """Fixed local fixture ID; no paths, commands, or model responses supplied by clients."""
    fixture_config = {
        "fixture_id": "off-by-one",
        "variant": "D",
        "test_profile_id": "pytest",
        "max_repair_attempts": config.agent.max_repair_attempts,
        "max_tool_calls": config.agent.max_tool_calls,
        "max_llm_calls": config.agent.max_llm_calls,
        "expected_behavior": (
            "Sum the first n positive integers correctly; preserve all existing tests."
        ),
    }
    with demo_admission():
        job_id = create_job(
            mode="live",
            repo="builtin:off-by-one",
            base_sha=None,
            issue=(
                "sum_first_n returns incorrect totals for positive inputs. Investigate "
                "and repair the source using existing tests."
            ),
            config=fixture_config,
        )
        emit_event(job_id, EventType.QUEUED, {"variant": "D", "fixture": "off-by-one"})
        if not get_job_queue().enqueue(job_id):
            update_job_status(
                job_id,
                JobStatus.FAILED,
                JobOutcome.INFRASTRUCTURE_ERROR,
                error_code="WORKER_UNAVAILABLE",
            )
            raise HTTPException(503, "Worker unavailable or queue full")
        return JobCreateResponse(job_id=job_id)


@router.get("/{job_id}", response_model=JobDetail)
async def get_job_endpoint(job_id: UUID) -> JobDetail:
    """Get full job details."""
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    job.observability = job_observability(job)
    return job


@router.post("/{job_id}/cancel")
async def cancel_job(job_id: UUID) -> dict[str, Any]:
    """Request job cancellation."""
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")

    if job.status not in (JobStatus.QUEUED, JobStatus.RUNNING):
        raise HTTPException(409, f"Cannot cancel job in status {job.status}")

    cancelled = request_cancel(job_id)
    if cancelled:
        emit_event(
            job_id,
            EventType.CANCELLED if job.status == JobStatus.QUEUED else EventType.PHASE_CHANGED,
            {"reason": "cancel_requested"},
        )

    latest = get_job(job_id)
    return {"cancelled": cancelled, "status": latest.status if latest else job.status}


@router.get("/{job_id}/events")
async def job_events(
    job_id: UUID, request: Request, last_event_id: int = Query(0, alias="lastEventId")
) -> StreamingResponse:
    """Server-Sent Events stream for job progress."""
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    try:
        last_event_id = max(last_event_id, int(request.headers.get("last-event-id", "0")))
    except ValueError:
        raise HTTPException(400, "Invalid Last-Event-ID") from None

    async def event_generator() -> AsyncIterator[str]:
        # Send initial replay events
        events = get_events(job_id, after_seq=last_event_id)
        for event in events:
            yield encode_sse(event)

        # Then stream new events
        last_seq = events[-1]["id"] if events else last_event_id
        while True:
            # Check if client disconnected
            if await request.is_disconnected():
                break

            # Check for new events
            new_events = get_events(job_id, after_seq=last_seq)
            for event in new_events:
                yield encode_sse(event)
                last_seq = event["id"]

            # Heartbeat every 15 seconds
            yield ": heartbeat\n\n"

            # Wait before polling again

            await asyncio.sleep(1.0)

            # Stop if job finished
            current_job = get_job(job_id)
            if current_job and current_job.status in (
                JobStatus.FINISHED,
                JobStatus.FAILED,
                JobStatus.CANCELLED,
            ):
                # Send final events if any
                final_events = get_events(job_id, after_seq=last_seq)
                for event in final_events:
                    yield encode_sse(event)
                telemetry = (current_job.result or {}).get("telemetry", {})
                if telemetry.get("status") != "pending":
                    break

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/{job_id}/patch")
async def download_patch(job_id: UUID) -> Response:
    """Download the final validated patch as .diff file."""
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")

    if not job.attempts:
        raise HTTPException(409, "No patch attempts recorded")

    # Find the last successful or final attempt
    final_attempt = None
    for attempt in reversed(job.attempts):
        if attempt.status in ("success", "tests_passed", "unverified", "partial"):
            final_attempt = attempt
            break
    if not final_attempt:
        final_attempt = job.attempts[-1]

    if not final_attempt.patch_path:
        raise HTTPException(409, "Patch file not available")

    patch_file = Path(final_attempt.patch_path)
    if not patch_file.resolve().is_relative_to(config.artifact_dir.resolve()):
        raise HTTPException(409, "Patch path is outside the artifact directory")
    if not patch_file.exists():
        raise HTTPException(409, "Patch file not found on disk")

    content = patch_file.read_text()
    return Response(
        content=content,
        media_type="text/plain",
        headers={"Content-Disposition": f'attachment; filename="autofix-{job_id}.diff"'},
    )
