#!/usr/bin/env python
"""One real calibrated repository repair, isolated from the deployed demo database.

Uses the unchanged production queue, graph, Gemini, sandbox and evaluator. No
HTTP listener is exposed and no deployment settings or credentials are rewritten.
"""
# Application imports must follow main()'s isolated path environment setup.
# ruff: noqa: PLC0415

import argparse
import asyncio
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from uuid import uuid4

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))


async def verify(task_id: str, directory: Path) -> int:  # noqa: PLR0915
    from app.api.benchmarks import submit_campaign
    from app.benchmarks.bugsinpy import BugsInPyAdapter
    from app.config import config
    from app.db.repository import campaign_detail, get_evaluation, get_events, get_job
    from app.domain.schemas import CampaignCreate, Variant
    from app.main import app, lifespan
    from app.observability.metrics import job_observability, repair_metrics
    from app.observability.mlflow_client import MLflowTracker

    if config.demo_mode or config.deployment_mode:
        raise RuntimeError("Use a local non-deployment shell; protected demo remains fixture-only")
    import docker

    client = docker.from_env(timeout=10)
    try:
        if not client.ping():
            raise RuntimeError("Docker engine did not answer ping")
    finally:
        client.close()
    adapter = BugsInPyAdapter()
    task = adapter.load_agent_task(task_id)
    result = {"task_id": task_id, "verification_directory": str(directory), "passed": False}
    sequence = 0
    async with lifespan(app):
        campaign = submit_campaign(
            CampaignCreate(task_ids=[task_id], variants=[Variant.D]), adapter
        )
        detail = campaign_detail(campaign.id)
        job_id = detail["jobs"][0]["id"]
        result.update(campaign_id=str(campaign.id), job_id=job_id)
        print(json.dumps(result), flush=True)
        # Observation does not extend the controller's existing wall-time budget.
        while True:
            events = get_events(job_id, sequence)
            for event in events:
                print(json.dumps(event), flush=True)
                sequence = event["id"]
            job = get_job(job_id)
            (directory / "job.json").write_text(job.model_dump_json(indent=2), encoding="utf-8")
            if job.status.value in ("finished", "failed", "cancelled"):
                break
            await asyncio.sleep(1)
        result.update(status=job.status.value, outcome=job.outcome, error=job.error_code)
        (directory / "events.json").write_text(json.dumps(get_events(job_id), indent=2))
        report_dir = config.artifact_dir / job_id
        report_path = report_dir / "test-report.json"
        report = json.loads(report_path.read_text()) if report_path.exists() else {}
        saved_result = job.result or {}
        patch = saved_result.get("final_diff") or ""
        evaluation_id = (saved_result.get("evaluation") or {}).get("id")
        result["independent_evaluation"] = get_evaluation(evaluation_id) if evaluation_id else None
        result.update(
            baseline=report.get("baseline_result"),
            final_regression=report.get("final_test_result"),
            metrics=repair_metrics(report),
            ast_localized=report.get("ast_localized"),
            limits=config.agent.model_dump(),
            sandbox=config.sandbox.model_dump(),
            patch_sha256=hashlib.sha256(patch.encode()).hexdigest(),
        )
        hashes = {}
        for name, expected in json.loads(adapter.calibration_path(task_id).read_text())[
            "independent_test_hashes"
        ].items():
            paths = [
                config.workspace_dir / job_id / part / name for part in ("source", "frozen-tests")
            ]
            hashes[name] = all(
                p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() == expected
                for p in paths
            )
        result["calibrated_tests_unchanged"] = hashes
        result["tool_calls"] = saved_result.get("tool_lifecycle", [])
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            status_path = report_dir / "telemetry-status.json"
            status = json.loads(status_path.read_text()) if status_path.exists() else {}
            if status.get("status") in ("synced", "failed", "disabled", "unavailable"):
                break
            await asyncio.sleep(2)
        result["telemetry"] = status
        if status.get("status") == "synced":
            try:
                tracker = MLflowTracker()
                if not tracker.initialize():
                    raise RuntimeError(tracker.last_error or "MLflow unavailable")
                run = tracker.client.get_run(status["run_id"])
                result["remote_metrics"] = run.data.metrics
                result["remote_metrics_match"] = all(
                    run.data.metrics.get(k) == v for k, v in repair_metrics(report).items()
                )
                result["remote_trace_spans"] = {
                    trace_id: len(tracker.client.get_trace(trace_id).data.spans)
                    for trace_id in status.get("trace_ids", [])
                }
                result["remote_patch_artifacts"] = [
                    item.path for item in tracker.client.list_artifacts(status["run_id"], "patches")
                ]
            except Exception as error:
                result["mlflow_verification_error"] = config.mlflow.safe_error(error)
        refreshed = get_job(job_id)
        result["observability"] = job_observability(refreshed)
        baseline = result["baseline"] or {}
        final = result["final_regression"] or {}
        result["passed"] = bool(
            job.outcome == "benchmark_resolved"
            and baseline.get("failed", 0) > 0
            and final.get("meaningful_pass")
            and patch
            and hashes
            and all(hashes.values())
        )
        result["repo_url"] = task.repo_url
        result["base_sha"] = task.buggy_sha
        (directory / "verification.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2), flush=True)
        print("Evidence: " + str(directory / "verification.json"), flush=True)
        return 0 if result["passed"] else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-id", default="youtube-dl:2")
    args = parser.parse_args()
    directory = BACKEND / "data" / "repository-verification" / str(uuid4())
    directory.mkdir(parents=True)
    for key, relative in (
        ("APP_DB_PATH", "jobs.db"),
        ("APP_ARTIFACT_DIR", "artifacts"),
        ("APP_WORKSPACE_DIR", "workspaces"),
    ):
        os.environ[key] = str(directory / relative)
    print("Verification directory: " + str(directory), flush=True)
    try:
        return asyncio.run(verify(args.task_id, directory))
    except Exception as error:
        from app.config import config

        result = {
            "passed": False,
            "stage": "verification",
            "error": config.mlflow.safe_error(error),
        }
        (directory / "verification.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2), flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
