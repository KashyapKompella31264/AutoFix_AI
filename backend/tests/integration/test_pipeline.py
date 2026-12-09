"""Controller/queue integration tests; fake boundaries here only, never in live fixture runs."""

import threading
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.agent import nodes
from app.agent.graph import build_graph, run_agent
from app.db.repository import claim_job, create_job, emit_event, get_events, get_job, request_cancel
from app.domain.schemas import EventType, JobStatus, TestResult
from app.jobs import worker
from app.jobs.queue import JobQueue
from app.main import app


def job():
    return create_job(
        "live",
        "builtin:off-by-one",
        None,
        "Synthetic controller test",
        {
            "fixture_id": "off-by-one",
            "variant": "D",
            "max_repair_attempts": 3,
            "max_llm_calls": 20,
            "max_tool_calls": 30,
        },
    )


def result(passed=False):
    return TestResult(
        exit_code=0 if passed else 1,
        duration_ms=1,
        targets=["all"],
        passed=5 if passed else 3,
        failed=0 if passed else 2,
        errors=0,
        skipped=0,
        meaningful_pass=passed,
        failure_snippets=[] if passed else ["AssertionError"],
    )


def test_import_and_graph_compilation():
    graph = build_graph().get_graph()
    edges = {(e.source, e.target) for e in graph.edges}
    assert {("prepare", "reproduce"), ("reproduce", "plan"), ("plan", "investigate")} <= edges
    assert ("investigate", "generate_patch") in edges
    assert ("investigate", "reproduce") not in edges
    assert any(e.source == "execute_tests" and e.target == "decide" for e in graph.edges)


@pytest.mark.parametrize(
    "success_at,expected_count,outcome",
    [(1, 1, "tests_passed"), (2, 2, "tests_passed"), (99, 3, "unresolved")],
)
def test_real_graph_retry_termination(monkeypatch, tmp_path, success_at, expected_count, outcome):
    job_id = job()
    claim_job(job_id)
    feedback = []
    execution_order = []

    class Runner:
        applications = 0
        stopped = False
        frozen_tests: ClassVar[dict[str, str]] = {"test_example.py": "hash"}

        def __init__(self, *args):
            pass

        def start(self):
            return True

        def stop(self):
            Runner.stopped = True

        def revert_to_base(self):
            return True

        def get_function(self, **kw):
            return SimpleNamespace(model_dump=lambda: {"source": "def example(): return 0"})

        def apply_patch(self, diff):
            Runner.applications += 1
            return __import__("app.agent.tools", fromlist=["ApplyPatchResult"]).ApplyPatchResult(
                ok=True, message=""
            )

        def run_tests(self, target):
            execution_order.append("test")
            return result(Runner.applications >= success_at)

    class Manager:
        def __init__(self, *args):
            pass

        def prepare_fixture(self, *args):
            return tmp_path

        def get_base_sha(self):
            return "base"

    rounds = 0

    def model(state, phase, prompt, names):
        nonlocal rounds
        execution_order.append(phase)
        if phase in ("plan", "investigate"):
            assert state["baseline_result"]["failed"] == 2
        if phase == "plan":
            assert "AssertionError" in prompt
            assert 'baseline test targets: ["all"]' in prompt
        if phase == "investigate":
            assert 'Baseline test targets: ["all"]' in prompt
            assert "AST" in prompt and "get_function" in prompt
        state["llm_call_count"] = state.get("llm_call_count", 0) + 1
        calls = []
        content = "Localized example"
        if phase == "investigate":
            rounds += 1
            if rounds == 1:
                calls = [
                    {
                        "name": "get_function",
                        "args": {"path": "example.py", "symbol": "example"},
                        "id": "tool-1",
                        "type": "tool_call",
                    }
                ]
        if phase == "generate_patch":
            feedback.append(dict(state.get("last_test_result", {})))
            calls = [
                {
                    "name": "apply_patch",
                    "args": {
                        "unified_diff": (
                            "--- a/example.py\n+++ b/example.py\n@@ -1 +1 @@\n-old\n+new\n"
                        )
                    },
                    "id": f"patch-{state['attempt_count']}",
                    "type": "tool_call",
                }
            ]
        from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

        if not state["messages"] or not isinstance(state["messages"][-1], ToolMessage):
            state["messages"].append(HumanMessage(content=prompt))
        message = AIMessage(content=content, tool_calls=calls)
        state["messages"].append(message)
        return {"content": content, "tool_calls": calls, "message": message}

    monkeypatch.setattr(nodes, "SandboxRunner", Runner)
    monkeypatch.setattr(nodes, "RepositoryManager", Manager)
    monkeypatch.setattr(nodes, "call_model", model)
    final = run_agent(str(job_id), "live", "", "Issue", "Expected", get_job(job_id).config, "D")
    assert final["attempt_count"] == expected_count
    assert final["outcome"] == outcome
    assert len(get_job(job_id).attempts) == expected_count
    assert Runner.stopped
    assert execution_order[:3] == ["test", "plan", "investigate"]
    events = get_events(job_id)
    baseline = [e for e in events if e["event"] == "baseline_result"]
    assert len(baseline) == 1
    assert baseline[0]["id"] < next(e["id"] for e in events if e["data"].get("phase") == "plan")
    if success_at == 2:
        assert feedback[1]["failed"] == 2
        assert any(e["event"] == "retry" for e in get_events(job_id))


def test_atomic_claim_and_cancellation():
    j = job()
    assert claim_job(j)
    assert not claim_job(j)
    assert request_cancel(j)
    assert get_job(j).cancel_requested
    queued = job()
    assert request_cancel(queued)
    assert get_job(queued).status == JobStatus.CANCELLED
    assert not claim_job(queued)


@pytest.mark.parametrize(
    "baseline_kind", ["collection_error", "no_tests", "failure", "benchmark_pass"]
)
def test_baseline_blocks_environment_errors_and_ast_gate_still_limits_investigation(
    monkeypatch, baseline_kind
):
    job_id = job()
    claim_job(job_id)
    baseline = result()
    if baseline_kind == "collection_error":
        baseline.errors = 1
    elif baseline_kind == "no_tests":
        baseline.passed = baseline.failed = 0
    elif baseline_kind == "benchmark_pass":
        baseline = result(passed=True)
    runner = SimpleNamespace(run_tests=MagicMock(return_value=baseline), stop=MagicMock())

    def prepare(state):
        state["_runtime"]["runner"] = runner
        return state

    model_calls = []

    def model(state, phase, prompt, names):
        model_calls.append(phase)
        return {"content": "No grounded AST evidence", "tool_calls": []}

    monkeypatch.setattr(nodes, "prepare_node", prepare)
    monkeypatch.setattr(nodes, "call_model", model)
    expected = "Investigation budget exhausted" if baseline_kind == "failure" else "Baseline"
    if baseline_kind == "benchmark_pass":
        expected = "did not reproduce"
    mode = "benchmark" if baseline_kind == "benchmark_pass" else "live"
    with pytest.raises(RuntimeError, match=expected):
        run_agent(str(job_id), mode, "", "Issue", "Expected", get_job(job_id).config, "D")
    runner.run_tests.assert_called_once_with("all")
    runner.stop.assert_called_once()
    if baseline_kind == "failure":
        assert model_calls == ["plan"] + ["investigate"] * nodes.MAX_INVESTIGATION_ROUNDS
        assert nodes.MAX_INVESTIGATION_ROUNDS == 8
    else:
        assert model_calls == []


def test_queue_deduplicates_and_stops():
    j = job()
    entered = threading.Event()
    release = threading.Event()
    calls = []

    def execute(job_id):
        calls.append(job_id)
        entered.set()
        release.wait(2)

    q = JobQueue(execute)
    q.start()
    try:
        assert q.enqueue(j)
        assert entered.wait(2)
        assert not q.enqueue(j)
        release.set()
        q.queue.join()
    finally:
        release.set()
        q.stop()
    assert calls == [j]
    assert not q.worker_thread.is_alive()


def test_worker_failure_persisted(monkeypatch):
    j = job()
    telemetry = MagicMock()
    telemetry.span.return_value.__enter__.return_value = None
    monkeypatch.setattr(worker, "RepairTelemetry", lambda *_: telemetry)

    def fail(**kwargs):
        raise RuntimeError("sandbox unavailable")

    monkeypatch.setattr(worker, "run_agent", fail)
    worker.run_job_worker(j)
    assert get_job(j).status == JobStatus.FAILED
    assert "sandbox unavailable" in get_job(j).error_code
    assert get_events(j)[-1]["event"] == "failed"
    worker.run_job_worker(j)
    assert get_job(j).status == JobStatus.FAILED


def test_mlflow_failure_does_not_fail_repair(monkeypatch):
    from app.observability.repair import RepairTelemetry

    monkeypatch.setattr(
        RepairTelemetry, "_launch", MagicMock(side_effect=RuntimeError("cloud offline"))
    )
    monkeypatch.setattr(
        worker,
        "run_agent",
        lambda **kw: {
            "outcome": "tests_passed",
            "attempt_count": 1,
            "baseline_result": {"failed": 2},
            "final_test_result": {"meaningful_pass": True},
            "final_diff": "synthetic unit-test diff",
        },
    )
    j = job()
    worker.run_job_worker(j)
    detail = get_job(j)
    assert detail.status == JobStatus.FINISHED
    assert detail.outcome.value == "tests_passed"
    assert detail.result["telemetry"]["status"] == "failed"


def test_api_queue_submission_and_fixture_security(monkeypatch):
    import app.api.jobs as api

    q = MagicMock()
    q.enqueue.return_value = True
    monkeypatch.setattr(api, "get_job_queue", lambda: q)
    c = TestClient(app)
    response = c.post("/api/jobs/fixtures/off-by-one")
    assert response.status_code == 202
    fixture_job = get_job(response.json()["job_id"])
    assert fixture_job.config["fixture_id"] == "off-by-one"
    q.enqueue.assert_called_once()
    for url in [
        "file:///tmp/project",
        "D:/private",
        "https://evil.example/owner/repo",
        "https://github.com/owner/repo/../../secret",
    ]:
        assert (
            c.post(
                "/api/jobs", json={"mode": "live", "repo_url": url, "issue_text": "Issue"}
            ).status_code
            == 422
        )
    assert c.post("/api/jobs/fixtures/arbitrary").status_code == 404


def test_lifespan_starts_and_stops_worker(monkeypatch):
    from app import main

    q = MagicMock()
    monkeypatch.setattr(main, "get_job_queue", lambda: q)
    with TestClient(app):
        q.start.assert_called_once()
        q.stop.assert_not_called()
    q.stop.assert_called_once()


def test_sse_replay_last_event_id(monkeypatch):
    from app.db.repository import update_job_status

    j = job()
    for phase in ("one", "two", "three"):
        emit_event(j, EventType.PHASE_CHANGED, {"phase": phase})
    update_job_status(j, JobStatus.FINISHED)
    response = TestClient(app).get(f"/api/jobs/{j}/events", headers={"Last-Event-ID": "2"})
    assert response.status_code == 200
    assert "no-transform" in response.headers["cache-control"]
    assert "id: 3" in response.text
    assert "id: 1" not in response.text and "id: 2" not in response.text


def test_fixture_id_cannot_escape_workspace():
    from app.repository.manager import RepositoryManager

    with pytest.raises(ValueError, match="Unknown"):
        RepositoryManager(uuid4()).prepare_fixture("../private")


@pytest.mark.parametrize("failure", ["constructor", "finish"])
def test_all_telemetry_errors_are_isolated(monkeypatch, failure):
    monkeypatch.setattr(
        worker, "run_agent", lambda **kw: {"outcome": "tests_passed", "attempt_count": 1}
    )
    if failure == "constructor":
        monkeypatch.setattr(
            worker, "RepairTelemetry", MagicMock(side_effect=RuntimeError("telemetry failed"))
        )
    else:
        telemetry = MagicMock()
        telemetry.run_id = None
        telemetry.finish.side_effect = RuntimeError("telemetry failed")
        monkeypatch.setattr(worker, "RepairTelemetry", lambda *_: telemetry)
    j = job()
    worker.run_job_worker(j)
    assert get_job(j).status == JobStatus.FINISHED
    assert get_job(j).outcome.value == "tests_passed"
