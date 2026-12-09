"""Record real spans locally; upload in a bounded process so cloud outages cannot block repair."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from app.config import config
from app.db.connection import transaction
from app.db.repository import emit_event
from app.domain.schemas import EventType, JobDetail
from app.observability.redaction import redact_patch


def persist_status(job_id: UUID | str, directory: Path, status: dict[str, Any]) -> None:
    (directory / "telemetry-status.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
    with transaction() as conn:
        row = conn.execute("SELECT result_json FROM jobs WHERE id=?", (job_id,)).fetchone()
        if row and row["result_json"]:
            result = json.loads(row["result_json"])
            result["telemetry"] = status
            conn.execute(
                "UPDATE jobs SET result_json=?,mlflow_run_id=COALESCE(?,mlflow_run_id) WHERE id=?",
                (json.dumps(result), status.get("run_id"), job_id),
            )
    emit_event(job_id, EventType.TELEMETRY_STATUS, status)


class RepairTelemetry:
    def __init__(self, job_id: UUID | str) -> None:
        self.job_id = str(job_id)
        self.run_id = None
        self.directory = config.artifact_dir / self.job_id
        self.directory.mkdir(parents=True, exist_ok=True)
        self.spans: list[dict[str, Any]] = []
        self.parent: str | None = None
        self.metadata: dict[str, Any] = {}

    def start(self, job: JobDetail) -> None:
        self.metadata = {
            "model": config.gemini_model,
            "variant": job.config.get("variant", "D"),
            "job_id": self.job_id,
            "experiment_id": (
                config.mlflow.live_experiment_id if job.mode.value == "live" else None
            )
            or config.mlflow.experiment_id,
        }

    @contextmanager
    def span(self, name: str) -> Iterator[None]:
        event: dict[str, Any] = {
            "id": uuid4().hex,
            "parent": self.parent,
            "name": name,
            "start_ns": time.time_ns(),
            "status": "OK",
        }
        self.spans.append(event)
        previous = self.parent
        self.parent = event["id"]
        try:
            yield
        except BaseException:
            event["status"] = "ERROR"
            raise
        finally:
            event["end_ns"] = time.time_ns()
            self.parent = previous

    def _launch(self) -> None:
        # Deferred SDK, platform or service import avoids eager cycles.
        from app.observability.outbox import queue_telemetry  # noqa: PLC0415

        queue_telemetry(self.job_id, {"type": "repair_export", "job_id": self.job_id})

    def finish(
        self, state: Mapping[str, Any], elapsed: int, failed: bool = False
    ) -> dict[str, Any]:
        report = {
            k: state.get(k)
            for k in (
                "baseline_result",
                "final_test_result",
                "attempt_count",
                "tool_call_count",
                "llm_call_count",
                "token_usage",
                "llm_usage",
                "token_budget",
                "outcome",
                "ast_localized",
            )
        }
        report.update(self.metadata)
        report.update(
            {"job_id": self.job_id, "elapsed_ms": elapsed, "failed": failed, "spans": self.spans}
        )
        status: dict[str, Any] = {
            "status": "pending" if config.mlflow.enabled else "disabled",
            "run_id": None,
            "trace_ids": [],
        }
        try:
            (self.directory / "test-report.json").write_text(
                json.dumps(report, indent=2), encoding="utf-8"
            )
            if state.get("final_diff"):
                (self.directory / "final.diff").write_text(
                    redact_patch(state["final_diff"]), encoding="utf-8"
                )
            persist_status(self.job_id, self.directory, status)
            if config.mlflow.enabled:
                self._launch()
        except Exception as error:
            status = {
                "status": "failed",
                "errors": [config.mlflow.safe_error(error)],
            }
        if status["status"] == "failed":
            persist_status(self.job_id, self.directory, status)
        return status


# Bounded controller cases are covered by integration tests.
def upload(directory: Path) -> int:  # noqa: PLR0912, PLR0915
    # This is an exporter of recorded real operations, never an agent replay.
    # Deferred SDK, platform or service import avoids eager cycles.
    from app.observability.mlflow_client import MLflowTracker  # noqa: PLC0415

    directory = Path(directory).resolve()
    report = json.loads((directory / "test-report.json").read_text(encoding="utf-8"))
    job_id = report["job_id"]
    try:
        previous = json.loads((directory / "telemetry-status.json").read_text())
    except (OSError, ValueError):
        previous = {}
    status = {
        "status": "pending",
        "run_id": previous.get("run_id"),
        "trace_ids": previous.get("trace_ids", []),
    }
    tracker = MLflowTracker()
    try:
        if not tracker.initialize():
            raise RuntimeError(tracker.last_error or "Tracking disabled")
        # Deferred SDK, platform or service import avoids eager cycles.
        import mlflow  # noqa: PLC0415
        from mlflow.entities import Metric, Param  # noqa: PLC0415

        experiment_id = report.get("experiment_id") or config.mlflow.experiment_id
        mlflow.set_experiment(experiment_id=experiment_id)
        client = tracker.client
        assert client is not None
        assert experiment_id is not None
        run_id = status.get("run_id")
        if not run_id:
            run = client.create_run(
                experiment_id,
                tags={
                    "mlflow.runName": "repair-" + job_id[:8],
                    "job_id": job_id,
                    "variant": report.get("variant", "D"),
                },
            )
            run_id = run.info.run_id
        status["run_id"] = run_id
        persist_status(job_id, directory, status)
        with transaction() as conn:
            conn.execute("UPDATE jobs SET mlflow_run_id=? WHERE id=?", (run_id, job_id))
        metrics = {
            "latency_ms": report["elapsed_ms"],
            "attempts": report.get("attempt_count") or 0,
            "tool_calls": report.get("tool_call_count") or 0,
            "llm_calls": report.get("llm_call_count") or 0,
            "development_tests_passed": int(report.get("outcome") == "tests_passed"),
        }
        metrics.update(report.get("token_usage") or {})
        client.log_batch(
            run_id,
            metrics=[
                Metric(key, float(value), int(time.time() * 1000), 0)
                for key, value in metrics.items()
            ],
            params=[Param(key, str(report.get(key, "unknown"))) for key in ("model", "variant")],
            synchronous=True,
        )
        assert client.get_run(run_id).data.metrics["attempts"] == metrics["attempts"]
        status["metrics"] = "synced"
        client.log_artifact(run_id, str(directory / "test-report.json"), "reports")
        for candidate in directory.glob("attempt-*-candidate.diff"):
            redacted = directory / "export-candidates" / candidate.name
            redacted.parent.mkdir(exist_ok=True)
            redacted.write_text(
                redact_patch(candidate.read_text(encoding="utf-8")), encoding="utf-8"
            )
            client.log_artifact(run_id, str(redacted), "patches/candidates")
        if (directory / "final.diff").exists():
            client.log_artifact(run_id, str(directory / "final.diff"), "patches")
            assert any(
                f.path == "patches/final.diff" for f in client.list_artifacts(run_id, "patches")
            )
        status["artifacts"] = "synced"
        # Repair outcome is finalized independently of trace-export availability.
        client.set_terminated(run_id, "FAILED" if report["failed"] else "FINISHED")
        if not status["trace_ids"]:
            spans = report["spans"]
            mapping: dict[str, Any] = {}
            roots = []
            for item in spans:
                parent = mapping.get(item["parent"])
                if parent is None:
                    span = client.start_trace(
                        item["name"],
                        experiment_id=experiment_id,
                        start_time_ns=item["start_ns"],
                        tags={"job_id": job_id},
                        run_id=run_id,
                    )
                    roots.append((span, item))
                else:
                    span = client.start_span(
                        item["name"],
                        trace_id=parent.trace_id,
                        parent_id=parent.span_id,
                        start_time_ns=item["start_ns"],
                        span_type="TOOL" if item["name"].startswith("tool.") else "UNKNOWN",
                    )
                mapping[item["id"]] = span
            for item in reversed(spans):
                span = mapping[item["id"]]
                if item["parent"] is not None:
                    client.end_span(
                        span.trace_id,
                        span.span_id,
                        status=item["status"],
                        end_time_ns=item["end_ns"],
                    )
            for span, item in roots:
                client.end_trace(span.trace_id, status=item["status"], end_time_ns=item["end_ns"])
            mlflow.flush_trace_async_logging()
            # A provisional in-memory span ID is not proof of a persisted trace.
            # Only checkpoint completed, flushed roots for retry reuse.
            status["trace_ids"] = [span.trace_id for span, _ in roots]
            persist_status(job_id, directory, status)
        for trace_id in status["trace_ids"]:
            trace = client.get_trace(trace_id)
            if not trace.data.spans:
                raise RuntimeError("No persisted trace spans")
        status["traces"] = "synced"
        status["status"] = "synced"
    except Exception as error:
        status["status"] = (
            "pending" if os.environ.get("AUTOFIX_TELEMETRY_MANAGED") == "1" else "failed"
        )
        status["errors"] = [config.mlflow.safe_error(error)]
    persist_status(job_id, directory, status)
    return 0 if status["status"] == "synced" else 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--upload", required=True)
    sys.exit(upload(parser.parse_args().upload))
