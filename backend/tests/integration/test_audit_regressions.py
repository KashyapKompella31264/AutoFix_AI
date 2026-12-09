"""Audit regressions using real storage, routes, controllers and dispatch boundaries."""

import json
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import AppConfig, config
from app.db.repository import (
    create_job,
    get_events,
    get_job,
    transaction,
    update_job_status,
)
from app.domain.schemas import JobStatus
from app.main import app
from app.sandbox.runner import SandboxRunner


def test_documented_paths_are_aliased_and_cwd_independent(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_DB_PATH", str(tmp_path / "configured.db"))
    monkeypatch.setenv("APP_WORKSPACE_DIR", str(tmp_path / "workspace"))
    loaded = AppConfig()
    assert loaded.db_path == tmp_path / "configured.db"
    assert loaded.workspace_dir == tmp_path / "workspace"
    assert loaded.artifact_dir.is_absolute()


def test_lifespan_recovers_durable_queued_job(monkeypatch):
    from app import main
    from app.jobs.queue import JobQueue

    recovered = threading.Event()
    job_id = create_job("live", "builtin:off-by-one", None, "recover", {})

    def execute(queued):
        assert str(queued) == str(job_id)
        update_job_status(job_id, JobStatus.FINISHED)
        recovered.set()

    queue = JobQueue(execute)
    monkeypatch.setattr(main, "get_job_queue", lambda: queue)
    with TestClient(app):
        assert recovered.wait(3)
    assert get_job(job_id).status == JobStatus.FINISHED
    assert not queue.worker_thread.is_alive()


def test_cancel_returns_persisted_status_and_timestamp():
    job_id = create_job("live", None, None, "cancel", {"variant": "D"})
    response = TestClient(app).post(f"/api/jobs/{job_id}/cancel")
    assert response.json()["status"] == "cancelled"
    event = get_events(job_id)[0]
    assert event["timestamp"].endswith("Z")


def test_real_list_filters_pagination_and_variant():
    for index in range(24):
        create_job("live", "repo-alpha", None, f"bug {index}", {"variant": "C"})
    create_job("live", "repo-beta", None, "other", {})
    client = TestClient(app)
    first = client.get("/api/jobs?limit=21&q=alpha&status=queued").json()
    second = client.get("/api/jobs?limit=21&offset=20&q=alpha").json()
    assert len(first) == 21 and len(second) == 4
    assert first[0]["config"]["variant"] == "C"
    assert not ({j["id"] for j in first[:20]} & {j["id"] for j in second})
    assert client.get("/api/jobs?status=invalid").status_code == 422


def test_large_junit_uses_complete_bounded_report(tmp_path, monkeypatch):
    report = (
        '<testsuites><testsuite tests="1" failures="1" errors="0" skipped="0">'
        '<testcase name="bug"><failure>'
        + "x" * 20000
        + "</failure></testcase></testsuite></testsuites>"
    )

    from app.sandbox import reports
    from tests.integration.report_helpers import archive_client

    monkeypatch.setattr(
        reports.docker, "from_env", lambda **kwargs: archive_client(report.encode())
    )

    class Container:
        id = "unit-container"

        def exec_run(self, argv, **kwargs):
            return SimpleNamespace(
                exit_code=1,
                output=b"AssertionError",
            )

    runner = SandboxRunner.__new__(SandboxRunner)
    runner.container = Container()
    runner.workspace_path = tmp_path
    runner.frozen_tests = {}
    result = runner.run_tests()
    assert result.failed == 1 and result.errors == 0
    assert not result.meaningful_pass


def test_revert_uses_immutable_reference_and_cleans_only_job_container(tmp_path):
    runner = SandboxRunner.__new__(SandboxRunner)
    runner.workspace_path = tmp_path
    runner.frozen_tests = {}
    runner.base_reference = "original-sha"
    (tmp_path / "module.py").write_text("original")
    runner.source_baseline = runner._source_hashes()
    (tmp_path / "module.py").write_text("modified")
    calls = []

    def git(*args):
        calls.append(args)
        if args[0] == "checkout":
            (tmp_path / "module.py").write_text("original")
        return (0, "module.py\n") if args[0] == "diff" else (0, "")

    runner._git = git
    assert runner.revert_to_base()
    assert ("checkout", "original-sha", "--", "module.py") in calls
    assert ("clean", "-fdx", "-e", ".git") in calls


def test_prompt_advertises_only_phase_schemas():
    from app.agent.config import get_system_prompt

    prompt = get_system_prompt("D", 3, 30, 20, ["read_file"])
    assert "AVAILABLE TOOLS: read_file" in prompt
    assert "get_file_symbols" not in prompt and "run_tests" not in prompt


def test_issue_url_fetch_and_repository_validation(monkeypatch):
    from app.api import jobs
    from app.repository import github

    async def issue(*args):
        return {"title": "Failure title", "body": "Actual issue body"}

    monkeypatch.setattr(github, "get_issue", issue)
    monkeypatch.setattr(jobs, "get_job_queue", lambda: SimpleNamespace(enqueue=lambda _: True))
    client = TestClient(app)
    payload = {
        "mode": "live",
        "repo_url": "https://github.com/owner/repo",
        "issue_url": "https://github.com/owner/repo/issues/2",
    }
    response = client.post("/api/jobs", json=payload)
    assert response.status_code == 202
    assert get_job(response.json()["job_id"]).issue == "Failure title\nActual issue body"
    payload["issue_url"] = "https://github.com/other/repo/issues/2"
    assert client.post("/api/jobs", json=payload).status_code == 422


def test_campaign_persists_and_queues_actual_job_rows(monkeypatch, tmp_path):
    import app.api.benchmarks as api
    from app.benchmarks import runner
    from app.benchmarks.bugsinpy import BugsInPyAdapter
    from app.db.repository import campaign_detail

    manifest = tmp_path / "tasks.json"
    task = {
        "task_id": "example:1",
        "repo_url": "https://github.com/owner/repo",
        "buggy_sha": "a" * 40,
        "fixed_sha": "b" * 40,
        "issue_text": "Broken sum",
        "issue_source": "Curated issue",
        "profile_id": "pytest",
        "ready": True,
        "independent_test_files": ["tests/test_bug.py"],
    }
    manifest.write_text(json.dumps({"dataset_revision": "c" * 40, "tasks": [task]}))
    adapter = BugsInPyAdapter(manifest)
    monkeypatch.setattr(adapter, "current_image_id", lambda: "sha256:controlled-image")
    calibration = tmp_path / "calibration.json"
    calibration.write_text(
        json.dumps(
            {
                "fingerprint": adapter.fingerprint(task),
                "schema_version": 2,
                "status": "passed",
                "buggy_failed": True,
                "fixed_passed": True,
                "image_id": "sha256:controlled-image",
            }
        )
    )
    monkeypatch.setattr(adapter, "calibration_path", lambda _: calibration)
    monkeypatch.setattr(api, "BugsInPyAdapter", lambda: adapter)
    queue = MagicMock()
    queue.enqueue.return_value = True
    monkeypatch.setattr(runner, "get_job_queue", lambda: queue)
    response = TestClient(app).post(
        "/api/benchmarks/runs", json={"task_ids": ["example:1"], "variants": ["C", "D"]}
    )
    assert response.status_code == 202
    detail = campaign_detail(response.json()["id"])
    assert len(detail["jobs"]) == 2 and queue.enqueue.call_count == 2
    for child in detail["jobs"]:
        job = get_job(child["id"])
        assert job.config["repo_url"] == task["repo_url"] and job.config["ref"] == "a" * 40
        update_job_status(
            job.id,
            JobStatus.FINISHED,
            result={"token_usage": {"total_tokens": 0}, "tool_call_count": 0},
        )
    measured = TestClient(app).get(f"/api/benchmarks/runs/{detail['id']}").json()
    assert measured["status"] == "finished"
    assert measured["metrics"][0]["total_tasks"] == 1
    assert measured["metrics"][0]["mean_tokens"] == 0


def test_stale_calibration_rejected(tmp_path, monkeypatch):
    from app.benchmarks.bugsinpy import BugsInPyAdapter

    manifest = BugsInPyAdapter().manifest()
    for task in manifest["tasks"]:
        task["ready"] = False
    path = tmp_path / "uncalibrated.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    adapter = BugsInPyAdapter(path)
    assert adapter.manifest_path.is_absolute()
    assert adapter.list_tasks()[0].ready is False
    with pytest.raises(ValueError, match="calibrated"):
        adapter.load_agent_task("youtube-dl:2")


def test_metrics_include_zero_and_regression_denominator():
    from app.benchmarks.metrics import compute_metrics

    metrics = compute_metrics(
        [
            {"outcome": "benchmark_resolved", "total_tokens": 0, "regression_failed": False},
            {"outcome": "infrastructure_error", "total_tokens": 10, "regression_failed": None},
        ]
    )
    assert metrics.resolved == 1 and metrics.mean_tokens == 5
    assert metrics.regression_failure_rate == 0


def test_remote_run_id_not_overwritten_by_parent_terminal_update():
    job_id = create_job("live", None, None, "race", {})
    with transaction() as conn:
        conn.execute("UPDATE jobs SET mlflow_run_id='actual-id' WHERE id=?", (str(job_id),))
    update_job_status(job_id, JobStatus.FINISHED, result={})
    assert get_job(job_id).mlflow_run_id == "actual-id"


def test_outbox_does_not_mark_failed_upload_as_synced(monkeypatch):
    from app.db.repository import add_telemetry_outbox, get_pending_telemetry
    from app.observability import outbox as module
    from app.observability.outbox import TelemetryOutbox

    job_id = create_job("live", None, None, "telemetry", {})
    add_telemetry_outbox(
        job_id,
        {
            "type": "attempt",
            "mlflow_run_id": "real-id",
            "attempt": 1,
            "diff_hash": "hash",
            "test_result": {},
            "tokens": {},
            "latency_ms": 10,
        },
    )
    tracker = MagicMock()
    tracker.is_ready.return_value = True
    tracker.log_attempt.return_value = False
    monkeypatch.setattr(module, "get_mlflow_tracker", lambda: tracker)
    monkeypatch.setattr(config.mlflow, "enabled", True)
    worker = TelemetryOutbox()
    worker.running = True
    worker._process_batch()
    assert len(get_pending_telemetry()) == 1


def test_recorded_export_is_durable_without_upload_in_repair_thread(monkeypatch):
    from app.db.repository import get_pending_telemetry
    from app.observability.repair import RepairTelemetry

    job_id = create_job("live", None, None, "export", {})
    update_job_status(job_id, JobStatus.FINISHED, result={"telemetry": {"status": "pending"}})
    monkeypatch.setattr(config.mlflow, "enabled", True)
    telemetry = RepairTelemetry(job_id)
    telemetry.start(get_job(job_id))
    telemetry.finish({}, 10)
    pending = get_pending_telemetry()
    assert json.loads(pending[0]["payload_json"])["type"] == "repair_export"
    assert get_job(job_id).result["telemetry"]["status"] == "pending"


def test_dependency_inspection_is_valid_and_stays_inside_container():
    import ast

    from app.sandbox.dependencies import DEPENDENCY_INSPECTION

    ast.parse(DEPENDENCY_INSPECTION)
    runner = SandboxRunner.__new__(SandboxRunner)
    calls = []

    def execute(argv, **kwargs):
        calls.append(argv)
        if argv[:2] == ["python", "-c"]:
            return 0, '["some-package==1.2"]'
        return 1, "No offline wheel available"

    runner._exec = execute
    with pytest.raises(RuntimeError, match="Offline sandbox dependencies unavailable"):
        runner.prepare_environment()
    assert "--no-index" in calls[1] and "--only-binary=:all:" in calls[1]


def test_single_coordinator_lease_rejects_second_owner():
    from app.db.connection import worker_lease

    with (
        worker_lease(),
        pytest.raises(RuntimeError, match="Another AutoFix coordinator"),
        worker_lease(),
    ):
        pytest.fail("A second coordinator acquired the live database")


def test_exhausted_telemetry_never_becomes_fake_success(monkeypatch):
    from app.db.repository import add_telemetry_outbox, get_pending_telemetry
    from app.observability import outbox as module
    from app.observability.outbox import TelemetryOutbox

    job_id = create_job("live", None, None, "delivery", {})
    add_telemetry_outbox(
        job_id,
        {
            "type": "attempt",
            "mlflow_run_id": "real-id",
            "attempt": 1,
            "diff_hash": "hash",
            "test_result": {},
            "tokens": {},
            "latency_ms": 10,
        },
    )
    tracker = MagicMock()
    tracker.is_ready.return_value = True
    tracker.log_attempt.return_value = False
    monkeypatch.setattr(module, "get_mlflow_tracker", lambda: tracker)
    monkeypatch.setattr(config.mlflow, "enabled", True)
    outbox = TelemetryOutbox()
    outbox.running = True
    for _ in range(3):
        outbox._process_batch()
    assert not get_pending_telemetry()
    with transaction() as conn:
        row = conn.execute("SELECT status,retry_count,remote_id FROM telemetry_outbox").fetchone()
    assert row["status"] == "failed" and row["retry_count"] == 3
    assert row["remote_id"] is None


def test_benchmark_worker_evaluates_only_after_agent_completion(monkeypatch, tmp_path):
    import hashlib

    from app.benchmarks.base import Evaluation
    from app.jobs import worker

    observed = []
    job_id = create_job(
        "benchmark",
        "https://github.com/owner/repo",
        "a" * 40,
        "Bug",
        {
            "variant": "D",
            "task_id": "example:1",
            "benchmark_manifest": str(tmp_path / "manifest.json"),
        },
    )
    patch = "--- a/module.py\n+++ b/module.py\n@@ -1 +1 @@\n-old\n+new\n"

    def agent(**kwargs):
        observed.append("agent-finished")
        return {"outcome": "tests_passed", "final_diff": patch, "baseline_result": {"failed": 1}}

    class Evaluator:
        def __init__(self, *args):
            pass

        def evaluate_frozen_patch(self, task, diff):
            assert observed == ["agent-finished"] and diff == patch
            observed.append("independent-evaluation")
            return Evaluation(
                uuid4(),
                task,
                hashlib.sha256(diff.encode()).hexdigest(),
                "benchmark_unresolved",
                {"failed": 1},
                {"meaningful_pass": False},
            )

    monkeypatch.setattr(worker, "run_agent", agent)
    monkeypatch.setattr(worker, "BugsInPyAdapter", Evaluator)
    monkeypatch.setattr(config.mlflow, "enabled", False)
    worker.run_job_worker(job_id)
    detail = get_job(job_id)
    assert detail.outcome.value == "benchmark_unresolved"
    assert detail.result["evaluation"]["frozen_hash"] == hashlib.sha256(patch.encode()).hexdigest()
    assert observed == ["agent-finished", "independent-evaluation"]


def test_export_retry_reuses_remote_run_and_recorded_trace(monkeypatch):
    import mlflow

    from app.observability import mlflow_client, repair

    job_id = create_job("live", None, None, "retry exporter", {})
    update_job_status(job_id, JobStatus.FINISHED, result={})
    directory = config.artifact_dir / str(job_id)
    directory.mkdir()
    (directory / "test-report.json").write_text(
        json.dumps(
            {
                "job_id": str(job_id),
                "elapsed_ms": 10,
                "failed": False,
                "spans": [],
                "experiment_id": "123",
            }
        )
    )
    (directory / "telemetry-status.json").write_text(
        json.dumps({"run_id": "existing-run", "trace_ids": ["existing-trace"]})
    )
    client = MagicMock()
    client.get_run.return_value.data.metrics = {"attempts": 0}
    client.get_trace.return_value.data.spans = ["recorded span"]
    tracker = SimpleNamespace(initialize=lambda: True, client=client)
    monkeypatch.setattr(mlflow_client, "MLflowTracker", lambda: tracker)
    monkeypatch.setattr(mlflow, "set_experiment", lambda **_: None)
    assert repair.upload(directory) == 0
    client.create_run.assert_not_called()
    client.start_trace.assert_not_called()
    client.get_trace.assert_called_once_with("existing-trace")
    client.log_batch.assert_called_once()
    assert client.log_batch.call_args.kwargs["synchronous"] is True
    assert {m.key: m.value for m in client.log_batch.call_args.kwargs["metrics"]} == {
        "latency_ms": 10.0,
        "attempts": 0.0,
        "tool_calls": 0.0,
        "llm_calls": 0.0,
        "development_tests_passed": 0.0,
    }
    client.log_metric.assert_not_called()


def test_retry_managed_cloud_failure_stays_pending(monkeypatch):
    from app.observability import mlflow_client, repair

    job_id = create_job("live", None, None, "retry exporter", {})
    update_job_status(job_id, JobStatus.FINISHED, result={})
    directory = config.artifact_dir / str(job_id)
    directory.mkdir()
    (directory / "test-report.json").write_text(json.dumps({"job_id": str(job_id)}))
    tracker = SimpleNamespace(initialize=lambda: False, last_error="External cloud unavailable")
    monkeypatch.setattr(mlflow_client, "MLflowTracker", lambda: tracker)
    monkeypatch.setenv("AUTOFIX_TELEMETRY_MANAGED", "1")
    assert repair.upload(directory) == 1
    status = json.loads((directory / "telemetry-status.json").read_text())
    assert status["status"] == "pending" and "unavailable" in status["errors"][0]


def test_patch_transfer_uses_tmpfs_exec_instead_of_docker_archive(tmp_path):
    import base64

    runner = SandboxRunner.__new__(SandboxRunner)
    runner.workspace_path = tmp_path
    runner.frozen_tests = {}
    archive = MagicMock(side_effect=AssertionError("Archive API cannot write read-only rootfs"))
    runner.container = SimpleNamespace(put_archive=archive)
    patch = "--- a/example.py\n+++ b/example.py\n@@ -1 +1 @@\n-VALUE = 1\n+VALUE = 2\n"
    transferred = []

    def execute(argv, **kwargs):
        assert argv[:2] == ["python", "-c"]
        assert argv[3].startswith("/tmp/autofix-")
        transferred.append(base64.b64decode(argv[4], validate=True))
        return 0, ""

    runner._exec = execute
    runner._git = lambda *args: (0, "")
    result = runner.apply_patch(patch)
    assert result.ok and transferred == [patch.encode()]
    archive.assert_not_called()
