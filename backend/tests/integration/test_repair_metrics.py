"""Measured metrics retain zero, omit unknown, and are visible without cloud access."""

import json

from fastapi.testclient import TestClient

from app.config import config
from app.db.repository import create_job, get_job, update_job_status
from app.domain.schemas import JobStatus
from app.main import app
from app.observability.metrics import job_observability, repair_metrics


def test_measured_zero_is_retained_and_missing_is_not_invented():
    assert repair_metrics({}) == {}
    assert repair_metrics({"attempt_count": 0, "token_usage": {"total_tokens": 0}}) == {
        "attempts": 0.0,
        "total_tokens": 0.0,
    }


def test_full_report_matches_recorded_counts_and_units():
    metrics = repair_metrics(
        {
            "elapsed_ms": 32328,
            "attempt_count": 1,
            "llm_call_count": 6,
            "tool_call_count": 4,
            "token_usage": {"input_tokens": 12652, "output_tokens": 1193, "total_tokens": 13845},
            "baseline_result": {"passed": 3, "failed": 2, "errors": 0},
            "final_test_result": {"passed": 5, "failed": 0, "errors": 0, "meaningful_pass": True},
            "outcome": "tests_passed",
        }
    )
    assert metrics["latency_ms"] == 32328 and metrics["total_tokens"] == 13845
    assert metrics["baseline_tests_failed"] == 2 and metrics["final_tests_passed"] == 5
    assert metrics["final_tests_failed"] == 0 and metrics["development_tests_passed"] == 1


def test_failed_or_unverified_tests_never_become_success():
    assert "final_tests_passed" not in repair_metrics({"outcome": "unresolved"})
    metrics = repair_metrics(
        {"outcome": "unverified", "final_test_result": {"meaningful_pass": True, "passed": 5}}
    )
    assert metrics["development_tests_passed"] == 1 and metrics["repair_verified"] == 0


def test_nonfinite_and_negative_metrics_are_omitted():
    assert (
        repair_metrics(
            {
                "attempt_count": -1,
                "elapsed_ms": float("nan"),
                "token_usage": {"total_tokens": float("inf")},
            }
        )
        == {}
    )


def test_job_endpoint_exposes_local_metrics_and_live_experiment_link(monkeypatch):
    monkeypatch.setattr(config.mlflow, "databricks_host", "https://workspace.example")
    monkeypatch.setattr(config.mlflow, "live_experiment_id", "456")
    job = create_job("live", "builtin:off-by-one", None, "unit", {})
    update_job_status(
        job,
        JobStatus.FINISHED,
        result={"attempt_count": 0, "telemetry": {"status": "failed"}},
        mlflow_run_id="a" * 32,
    )
    folder = config.artifact_dir / str(job)
    folder.mkdir()
    (folder / "test-report.json").write_text(
        json.dumps(
            {
                "job_id": str(job),
                "experiment_id": "789",
                "token_usage": {"total_tokens": 42},
                "attempt_count": 0,
            }
        )
    )
    response = TestClient(app).get(f"/api/jobs/{job}")
    assert response.status_code == 200
    observed = response.json()["observability"]
    assert observed["metrics"] == {"attempts": 0, "total_tokens": 42}
    assert observed["export_status"] == "failed"
    assert observed["run_url"] == "https://workspace.example/ml/experiments/789/runs/" + "a" * 32


def test_unavailable_report_falls_back_without_fabricated_metrics():
    job = create_job("live", "builtin:off-by-one", None, "unit", {})
    assert job_observability(get_job(job))["metrics"] == {}


def test_cross_job_report_is_ignored():
    job = create_job("live", "builtin:off-by-one", None, "unit", {})
    folder = config.artifact_dir / str(job)
    folder.mkdir()
    (folder / "test-report.json").write_text(
        json.dumps({"job_id": "other", "token_usage": {"total_tokens": 999}})
    )
    assert job_observability(get_job(job))["metrics"] == {}


def test_invalid_cloud_link_is_not_returned(monkeypatch):
    monkeypatch.setattr(config.mlflow, "databricks_host", "https://user:password@workspace.example")
    job = create_job("live", "builtin:off-by-one", None, "unit", {})
    assert job_observability(get_job(job))["run_url"] is None


def test_malformed_usage_is_unavailable():
    assert repair_metrics({"token_usage": "unavailable"}) == {}


def test_remote_mismatched_metric_is_not_marked_synced(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    import mlflow

    from app.observability import mlflow_client, repair

    job = create_job("live", "builtin:off-by-one", None, "readback", {})
    folder = config.artifact_dir / str(job)
    folder.mkdir()
    (folder / "test-report.json").write_text(
        json.dumps({"job_id": str(job), "elapsed_ms": 10, "experiment_id": "123"})
    )
    (folder / "telemetry-status.json").write_text(json.dumps({"run_id": "existing-run"}))
    client = MagicMock()
    client.get_run.return_value.data.metrics = {"latency_ms": 999}
    monkeypatch.setattr(
        mlflow_client,
        "MLflowTracker",
        lambda: SimpleNamespace(initialize=lambda: True, client=client),
    )
    monkeypatch.setattr(mlflow, "set_experiment", lambda **_: None)
    monkeypatch.delenv("AUTOFIX_TELEMETRY_MANAGED", raising=False)
    assert repair.upload(folder) == 1
    status = json.loads((folder / "telemetry-status.json").read_text())
    assert status["status"] == "failed" and status.get("metrics") != "synced"
    client.set_terminated.assert_not_called()
