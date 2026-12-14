"""One definition of measured repair metrics for local UI and MLflow export."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from app.config import config
from app.domain.schemas import JobDetail


def repair_metrics(report: Mapping[str, Any]) -> dict[str, float]:
    values: dict[str, float] = {}

    def add(name: str, value: Any) -> None:
        if (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
            and value >= 0
        ):
            values[name] = float(value)

    for name, field in (
        ("latency_ms", "elapsed_ms"),
        ("attempts", "attempt_count"),
        ("tool_calls", "tool_call_count"),
        ("llm_calls", "llm_call_count"),
    ):
        add(name, report.get(field))
    usage = report.get("token_usage")
    usage = usage if isinstance(usage, Mapping) else {}
    for name in ("input_tokens", "output_tokens", "total_tokens"):
        add(name, usage.get(name))
    for prefix, field in (("baseline", "baseline_result"), ("final", "final_test_result")):
        test = report.get(field)
        if isinstance(test, dict) and test:
            for name in ("passed", "failed", "errors", "skipped"):
                add(prefix + "_tests_" + name, test.get(name))
            add(prefix + "_test_duration_ms", test.get("duration_ms"))
    final = report.get("final_test_result")
    if isinstance(final, dict) and isinstance(final.get("meaningful_pass"), bool):
        values["development_tests_passed"] = float(final["meaningful_pass"])
    if report.get("outcome") is not None:
        values["repair_verified"] = float(
            report["outcome"] in ("tests_passed", "benchmark_resolved")
        )
    return values


def job_observability(job: JobDetail) -> dict[str, Any]:
    report = dict(job.result or {})
    source = "job_state"
    path = config.artifact_dir / str(job.id) / "test-report.json"
    try:
        if (
            path.resolve().is_relative_to(config.artifact_dir.resolve())
            and path.stat().st_size <= 2 * 1024 * 1024
        ):
            recorded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(recorded, dict) and recorded.get("job_id") == str(job.id):
                report = recorded
                source = "recorded_report"
    except (OSError, ValueError):
        pass
    telemetry = (job.result or {}).get("telemetry") or {}
    run_id = job.mlflow_run_id or telemetry.get("run_id")
    experiment = report.get("experiment_id")
    if not experiment:
        experiment = (
            config.mlflow.live_experiment_id if job.mode.value == "live" else None
        ) or config.mlflow.experiment_id
    host = urlsplit(config.mlflow.databricks_host or "")
    link = None
    if (
        host.scheme == "https"
        and host.hostname
        and not host.username
        and not host.password
        and host.path in ("", "/")
        and not host.query
        and not host.fragment
        and re.fullmatch(r"[0-9a-f]{32}", str(run_id))
        and str(experiment).isdigit()
    ):
        link = f"https://{host.netloc}/ml/experiments/{experiment}/runs/{run_id}"
    notes = ["Tokens are provider-reported usage; requests without returned usage are excluded."]
    if source != "recorded_report":
        notes.append("Metrics use persisted job state; the detailed local report is unavailable.")
    return {
        "metrics": repair_metrics(report),
        "source": source,
        "export_status": telemetry.get("status", "unavailable"),
        "run_id": run_id,
        "experiment_id": experiment,
        "run_url": link,
        "notes": notes,
    }
