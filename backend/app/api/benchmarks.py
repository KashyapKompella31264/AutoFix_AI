"""Benchmark submission, real campaign progress and measured experiment results."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException

from app.benchmarks.bugsinpy import BugsInPyAdapter
from app.benchmarks.metrics import compute_metrics
from app.benchmarks.runner import run_benchmark_campaign
from app.db.repository import campaign_detail, create_campaign, get_campaigns
from app.domain.schemas import BenchmarkTaskSummary, CampaignCreate, CampaignSummary, JobStatus

router = APIRouter(prefix="/api/benchmarks", tags=["benchmarks"])


@router.get("/tasks", response_model=list[BenchmarkTaskSummary])
async def list_benchmark_tasks() -> list[BenchmarkTaskSummary]:
    return [BenchmarkTaskSummary(**asdict(task)) for task in BugsInPyAdapter().list_tasks()]


def submit_campaign(
    campaign: CampaignCreate, adapter: BugsInPyAdapter | None = None
) -> CampaignSummary:
    adapter = adapter or BugsInPyAdapter()
    try:
        tasks = [adapter.load_agent_task(task_id) for task_id in campaign.task_ids]
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    campaign_id = uuid4()
    manifest = {
        "dataset": "BugsInPy",
        "dataset_revision": adapter.manifest().get("dataset_revision"),
        "tasks": [asdict(task) for task in tasks],
    }
    create_campaign(campaign_id, manifest, [v.value for v in campaign.variants], {})
    run_benchmark_campaign(campaign_id, campaign.task_ids, campaign.variants, adapter)
    return CampaignSummary(
        id=campaign_id,
        task_count=len(tasks),
        variants=campaign.variants,
        status=JobStatus.QUEUED,
        created_at=datetime.utcnow(),
    )


@router.post("/runs", response_model=CampaignSummary, status_code=202)
async def start_benchmark_campaign(campaign: CampaignCreate) -> CampaignSummary:
    return submit_campaign(campaign)


@router.get("/runs", response_model=list[CampaignSummary])
async def list_campaigns() -> list[CampaignSummary]:
    return get_campaigns()


@router.get("/runs/{campaign_id}")
async def get_campaign(campaign_id: UUID) -> dict[str, Any]:
    detail = campaign_detail(campaign_id)
    if detail is None:
        raise HTTPException(404, "Campaign not found")
    detail["metrics"] = [
        {
            "variant": variant,
            **asdict(
                compute_metrics(
                    [
                        job
                        for job in detail["jobs"]
                        if job["variant"] == variant
                        and job["status"] in ("finished", "failed", "cancelled")
                    ]
                )
            ),
        }
        for variant in detail["variants"]
    ]
    return detail
