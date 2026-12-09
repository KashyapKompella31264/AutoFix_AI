"""Create and enqueue every validated benchmark job through the production worker."""

from uuid import UUID

from app.benchmarks.bugsinpy import BugsInPyAdapter
from app.config import config
from app.db.repository import add_campaign_job, create_job
from app.domain.schemas import Variant
from app.jobs.queue import get_job_queue
from app.jobs.worker import fail_job


def run_benchmark_campaign(
    campaign_id: UUID,
    task_ids: list[str],
    variants: list[Variant],
    adapter: BugsInPyAdapter | None = None,
) -> None:
    adapter = adapter or BugsInPyAdapter()
    tasks = [adapter.load_agent_task(task_id) for task_id in task_ids]
    for task in tasks:
        for variant in variants:
            job_id = create_job(
                "benchmark",
                task.repo_url,
                task.buggy_sha,
                task.issue_text,
                {
                    "repo_url": task.repo_url,
                    "ref": task.buggy_sha,
                    "task_id": task.task_id,
                    "variant": variant.value,
                    "benchmark_manifest": str(adapter.manifest_path.resolve()),
                    "test_profile_id": task.profile_id,
                    "development_test_targets": list(
                        adapter.test_targets(adapter.metadata(task.task_id), development=True)
                    ),
                    "max_repair_attempts": config.agent.max_repair_attempts,
                    "max_tool_calls": config.agent.max_tool_calls,
                    "max_llm_calls": config.agent.max_llm_calls,
                },
            )
            add_campaign_job(campaign_id, job_id, task.task_id, variant.value)
            if not get_job_queue().enqueue(job_id):
                fail_job(job_id, RuntimeError("Benchmark queue unavailable or full"))


def run_single_benchmark(task_id: str, variant: Variant) -> UUID:
    # Deferred SDK, platform or service import avoids eager cycles.
    from app.api.benchmarks import submit_campaign  # noqa: PLC0415

    # Deferred SDK, platform or service import avoids eager cycles.
    from app.domain.schemas import CampaignCreate  # noqa: PLC0415

    return submit_campaign(CampaignCreate(task_ids=[task_id], variants=[variant])).id
