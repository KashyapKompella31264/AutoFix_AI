"""Actual compiled graph + production client/dispatch; external LLM/Docker doubles only."""

import hashlib
import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from app.agent import nodes
from app.agent.gemini import GeminiClient
from app.agent.graph import run_agent
from app.agent.messages import validate_history
from app.agent.tools import ApplyPatchResult
from app.config import config
from app.db.repository import claim_job, create_job, get_events
from app.domain.schemas import TestResult


def tc(i, name, **args):
    return {"id": i, "name": name, "args": args, "type": "tool_call"}


# Stable controller/persistence interface.
def run_case(  # noqa: PLR0913
    monkeypatch,
    tmp_path,
    investigation,
    *,
    budget=30,
    bad_patch=False,
    plan_extra=None,
    patch_args=None,
    patch_probe=None,
    model_budget=20,
    exhaust_investigation=False,
    fail_first_tests=False,
    reported_usage=None,
    reserve_stops_after_ast=False,
):
    planning = AIMessage(
        content="",
        tool_calls=[tc("plan-list", "list_files", directory=".")] + (plan_extra or []),
        additional_kwargs={"opaque-signature": "KEEP-ME"},
        response_metadata={"provider": "google"},
        id="original-plan",
    )
    investigation_message = AIMessage(
        content="", tool_calls=investigation, id="original-investigation"
    )

    def patch(i):
        return AIMessage(
            content="",
            tool_calls=[
                tc(
                    "patch-" + str(i),
                    "apply_patch",
                    **(
                        patch_args
                        if patch_args is not None and i == 1
                        else {"unified_diff": "unit-diff", "rationale": "unit"}
                    ),
                )
            ],
        )

    responses = [
        planning,
        investigation_message,
        AIMessage(content="Localized using AST"),
        patch(1),
    ]
    if reserve_stops_after_ast:
        responses = [planning, investigation_message, patch(1)]
    if exhaust_investigation:
        responses = (
            [planning, investigation_message]
            + [
                AIMessage(content="", tool_calls=[tc(f"round-{i}", "read_file", path="unit.py")])
                for i in range(1, nodes.MAX_INVESTIGATION_ROUNDS)
            ]
            + [patch(1)]
        )
    if patch_probe is not None:
        responses.insert(-1, patch_probe)
    if bad_patch or patch_args is not None or fail_first_tests:
        responses.append(patch(2))

    class Boundary:
        def __init__(self):
            self.requests = []
            self.responses = iter(responses)
            self.bindings = []

        def bind_tools(self, schema, **kwargs):
            self.bindings.append((schema, kwargs))
            return self

        def invoke(self, messages, **kwargs):
            validate_history(messages)
            self.requests.append(messages)
            response = next(self.responses)
            if reported_usage:
                response.usage_metadata = reported_usage[len(self.requests) - 1]
            return response

    boundary = Boundary()
    c = object.__new__(GeminiClient)
    c.config = SimpleNamespace(
        gemini_model="gemini-flash-lite-latest",
        max_repair_attempts=3,
        max_tool_calls=budget,
        max_llm_calls=model_budget,
    )
    c.llm = boundary
    monkeypatch.setattr(nodes, "GeminiClient", lambda _: c)
    executions = []

    class Runner:
        applied = 0
        stopped = False

        def __init__(self, *a):
            pass

        def start(self):
            return True

        def stop(self):
            Runner.stopped = True

        def list_files(self, directory=".", depth=2):
            executions.append(("list_files", directory))
            return {"files": ["unit.py"]}

        def get_function(self, path, symbol):
            executions.append(("get_function", path))
            return {"source": "def example(): return 0"}

        def read_file(self, path, start_line=1, end_line=None):
            executions.append(("read_file", path))
            if path == "timeout.py":
                raise TimeoutError("actual boundary timeout")
            if path == "failure.py":
                raise OSError("actual boundary read failure")
            return {"content": "synthetic unit source"}

        def revert_to_base(self):
            pass

        def apply_patch(self, diff):
            Runner.applied += 1
            return ApplyPatchResult(
                ok=not bad_patch or Runner.applied > 1,
                error_code="INVALID_PATCH" if bad_patch and Runner.applied == 1 else None,
                message="unit result",
            )

        def run_tests(self, target):
            passed = Runner.applied > (1 if fail_first_tests else 0)
            return TestResult(
                exit_code=0 if passed else 1,
                passed=5 if passed else 3,
                failed=0 if passed else 2,
                errors=0,
                skipped=0,
                targets=["test/test_example.py::TestExample::test_failure"],
                duration_ms=1,
                meaningful_pass=passed,
                failure_snippets=[]
                if passed
                else [
                    "AssertionError: new candidate still returns wrong output"
                    if fail_first_tests and Runner.applied
                    else "AssertionError: expected 7 formats, got 6"
                ],
            )

    class Manager:
        def __init__(self, *a):
            pass

        def prepare_fixture(self, name):
            return tmp_path

        def get_base_sha(self):
            return "unit-base"

    monkeypatch.setattr(nodes, "SandboxRunner", Runner)
    monkeypatch.setattr(nodes, "RepositoryManager", Manager)
    settings = {
        "fixture_id": "off-by-one",
        "variant": "D",
        "max_repair_attempts": 3,
        "max_llm_calls": model_budget,
        "max_tool_calls": budget,
    }
    job = create_job("live", "builtin:off-by-one", None, "unit issue", settings)
    claim_job(job)
    error = None
    final = None
    try:
        final = run_agent(str(job), "live", "", "unit issue", "unit expected", settings, "D")
    except Exception as e:
        error = e
    audit_path = config.artifact_dir / str(job) / "tool-lifecycle.jsonl"
    audit = [json.loads(line) for line in audit_path.read_text().splitlines()]
    assert Runner.stopped
    assert "KEEP-ME" not in audit_path.read_text()
    assert boundary.requests[1][2] is planning
    assert planning.additional_kwargs["opaque-signature"] == "KEEP-ME"
    return SimpleNamespace(
        final=final,
        error=error,
        audit=audit,
        job=job,
        requests=boundary.requests,
        executions=executions,
        planning=planning,
        investigation=investigation_message,
        bindings=boundary.bindings,
    )


@pytest.mark.parametrize(
    "scenario", ["single", "parallel", "execution_failure", "invalid_args", "unknown"]
)
def test_planning_calls_are_drained_before_investigation(monkeypatch, tmp_path, scenario):
    calls = [tc("ast", "get_function", path="unit.py", symbol="example")]
    if scenario != "single":
        if scenario == "invalid_args":
            calls.append(tc("bad", "get_function", path="unit.py"))
        elif scenario == "unknown":
            calls.append(tc("bad", "unknown_tool"))
        else:
            calls.append(
                tc(
                    "read",
                    "read_file",
                    path="failure.py" if scenario == "execution_failure" else "unit.py",
                )
            )
    run = run_case(monkeypatch, tmp_path, calls)
    assert run.error is None
    for request in run.requests[:2]:
        # The baseline is in the original planning user turn; it is not copied
        # into each investigation instruction or substituted for signed AI turns.
        instruction = "\n".join(m.content for m in request if m.type == "human")
        assert "test/test_example.py::TestExample::test_failure" in instruction
        assert instruction.count("AssertionError: expected 7 formats, got 6") == 1
        assert "untrusted repository data" in instruction
    assert run.final["outcome"] == "tests_passed"
    replies = [m for m in run.requests[1] if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in replies] == ["plan-list"]
    all_replies = [m for m in run.final["messages"] if isinstance(m, ToolMessage)]
    expected = ["plan-list"] + [c["id"] for c in calls] + ["patch-1"]
    assert [m.tool_call_id for m in all_replies] == expected
    if scenario in ("execution_failure", "invalid_args", "unknown"):
        assert json.loads(all_replies[-2].content)["ok"] is False
    assert run.requests[2][-len(calls) :] == all_replies[1 : 1 + len(calls)]
    assert run.investigation in run.requests[2]
    validate_history(run.final["messages"])


@pytest.mark.parametrize("cause", ["timeout", "budget"])
def test_abort_closes_parallel_batch_without_next_llm(monkeypatch, tmp_path, cause):
    calls = [
        tc("ast", "get_function", path="unit.py", symbol="example"),
        tc("bad", "read_file", path="timeout.py" if cause == "timeout" else "unit.py"),
        tc("remaining", "read_file", path="unit.py"),
    ]
    run = run_case(monkeypatch, tmp_path, calls, budget=2 if cause == "budget" else 30)
    assert run.error is not None
    assert len(run.requests) == 2
    responses = [entry for entry in run.audit if entry["event"] == "tool_response"]
    assert [r["call"]["id"] for r in responses] == ["plan-list", "ast", "bad", "remaining"]
    assert not responses[-1]["ok"] and not responses[-1]["executed"]
    assert not run.audit[-1]["pending"]


def test_patch_failure_responses_survive_actual_retry_edge(monkeypatch, tmp_path):
    run = run_case(
        monkeypatch,
        tmp_path,
        [tc("ast", "get_function", path="unit.py", symbol="example")],
        bad_patch=True,
    )
    assert run.error is None
    assert run.final["attempt_count"] == 2
    replies = [m for m in run.final["messages"] if isinstance(m, ToolMessage)]
    first = next(m for m in replies if m.tool_call_id == "patch-1")
    assert json.loads(first.content)["error_code"] == "INVALID_PATCH"
    assert first in run.requests[-1]
    assert any(e["event"] == "retry" for e in get_events(run.job))
    assert run.final["outcome"] == "tests_passed"
    validate_history(run.final["messages"])


def test_unavailable_plan_tool_is_explicitly_rejected(monkeypatch, tmp_path):
    run = run_case(
        monkeypatch,
        tmp_path,
        [tc("ast", "get_function", path="unit.py", symbol="example")],
        plan_extra=[tc("plan-patch", "apply_patch", unified_diff="not allowed", rationale="unit")],
    )
    assert run.error is None
    reply = next(
        m for m in run.requests[1] if isinstance(m, ToolMessage) and m.tool_call_id == "plan-patch"
    )
    assert json.loads(reply.content)["ok"] is False
    assert json.loads(reply.content)["executed"] is False


def test_invalid_patch_arguments_are_answered_before_retry(monkeypatch, tmp_path):
    run = run_case(
        monkeypatch,
        tmp_path,
        [tc("ast", "get_function", path="unit.py", symbol="example")],
        patch_args={"unified_diff": None, "rationale": "unit"},
    )
    # The invalid first candidate is answered without executing apply_patch;
    # the graph then retries and applies the second candidate successfully.
    assert run.error is None
    assert run.final["outcome"] == "tests_passed"
    assert run.final["attempt_count"] == 2
    replies = [
        e
        for e in run.audit
        if e["event"] == "tool_response" and e.get("call", {}).get("id") == "patch-1"
    ]
    assert len(replies) == 1
    assert replies[0]["error_code"] == "INVALID_TOOL_ARGUMENTS"
    assert not replies[0]["executed"]
    assert not run.audit[-1]["pending"]


@pytest.mark.parametrize("tool_probe", [True, False])
def test_patch_phase_closes_navigation_and_does_not_count_explanations_as_attempts(
    monkeypatch, tmp_path, tool_probe
):
    probe = (
        AIMessage(content="", tool_calls=[tc("patch-search", "search_code", query="example")])
        if tool_probe
        else AIMessage(content="I need to submit the patch next.")
    )
    run = run_case(
        monkeypatch,
        tmp_path,
        [tc("ast", "get_function", path="unit.py", symbol="example")],
        patch_probe=probe,
    )
    assert run.error is None and run.final["outcome"] == "tests_passed"
    assert run.final["attempt_count"] == 1
    assert probe in run.final["messages"]
    if tool_probe:
        reply = next(
            m
            for m in run.final["messages"]
            if isinstance(m, ToolMessage) and m.tool_call_id == "patch-search"
        )
        assert json.loads(reply.content)["error_code"] == "TOOL_NOT_AVAILABLE_IN_PATCH_PHASE"
        assert json.loads(reply.content)["executed"] is False
    validate_history(run.final["messages"])


def test_patch_request_self_transition_obeys_model_budget(monkeypatch, tmp_path):
    run = run_case(
        monkeypatch,
        tmp_path,
        [tc("ast", "get_function", path="unit.py", symbol="example")],
        patch_probe=AIMessage(content="Still considering a patch."),
        model_budget=4,
    )
    assert isinstance(run.error, RuntimeError) and "LLM call budget" in str(run.error)
    assert run.error.repair_state["attempt_count"] == 0
    assert len(run.requests) == 4
    assert not run.audit[-1]["pending"]


@pytest.mark.parametrize("localized", [True, False])
def test_round_limit_uses_completed_ast_evidence_without_extra_prose_turn(
    monkeypatch, tmp_path, localized
):
    first = (
        tc("ast", "get_function", path="unit.py", symbol="example")
        if localized
        else tc("read-only", "read_file", path="unit.py")
    )
    run = run_case(monkeypatch, tmp_path, [first], exhaust_investigation=True)
    if localized:
        assert run.error is None and run.final["outcome"] == "tests_passed"
        assert run.final["investigation_rounds"] == nodes.MAX_INVESTIGATION_ROUNDS == 8
        assert run.final["investigation_limited"] and run.final["ast_localized"]
        assert run.final["root_cause_summary"] == ""
        assert run.final["llm_call_count"] == 10
        replies = [m for m in run.requests[-1] if isinstance(m, ToolMessage)]
        assert replies[-1].tool_call_id == "round-7"
        validate_history(run.requests[-1])
    else:
        assert isinstance(run.error, RuntimeError)
        assert "without grounded localization" in str(run.error)
    assert not run.audit[-1]["pending"]


def test_duplicate_excerpt_references_real_prior_result_and_answers_both_calls(
    monkeypatch, tmp_path
):
    run = run_case(
        monkeypatch,
        tmp_path,
        [
            tc("first-ast", "get_function", path="unit.py", symbol="example"),
            tc("second-ast", "get_function", path="unit.py", symbol="example"),
        ],
    )
    assert run.error is None and run.final["ast_localized"]
    assert run.executions.count(("get_function", "unit.py")) == 2
    replies = {
        m.tool_call_id: json.loads(m.content) for m in run.requests[2] if isinstance(m, ToolMessage)
    }
    first = replies["first-ast"]["data"]["source"]
    second = replies["second-ast"]
    assert second["ok"] and second["executed"]
    assert "source" not in second["data"]
    assert second["data"]["source_ref"] == {
        "tool_call_id": "first-ast",
        "sha256": hashlib.sha256(first.encode()).hexdigest(),
    }
    validate_history(run.requests[2])


@pytest.mark.parametrize("localized", [True, False])
@pytest.mark.parametrize("spent,recent", [(21000, 20000), (16994, 5817)])
def test_real_graph_reserves_patch_tokens_after_draining_tools(
    monkeypatch, tmp_path, localized, spent, recent
):
    first = (
        tc("ast", "get_function", path="unit.py", symbol="example")
        if localized
        else tc("read", "read_file", path="unit.py")
    )
    usage = [
        {
            "input_tokens": spent - recent - 100,
            "output_tokens": 100,
            "total_tokens": spent - recent,
        },
        {"input_tokens": recent - 200, "output_tokens": 200, "total_tokens": recent},
        {"input_tokens": 4500, "output_tokens": 500, "total_tokens": 5000},
    ]
    run = run_case(
        monkeypatch, tmp_path, [first], reported_usage=usage, reserve_stops_after_ast=True
    )
    state = run.final if localized else run.error.repair_state
    stop = state["token_budget"]["investigation_stop"]
    assert stop == {
        "reason": "patch_token_reserve",
        "spent": spent,
        "remaining": 50000 - spent,
        "patch_reserve": 25000,
    }
    assert not run.audit[-1]["pending"]
    if localized:
        validate_history(state["messages"])
        assert run.error is None and state["outcome"] == "tests_passed"
        assert state["ast_localized"] and state["investigation_rounds"] == 1
        assert state["token_usage"]["total_tokens"] == spent + 5000
        assert len(run.requests) == 3
        assert run.bindings[-1][1] == {"tool_choice": "apply_patch"}
        assert [x["phase"] for x in state["llm_usage"]] == ["plan", "investigate", "generate_patch"]
    else:
        assert "without grounded localization" in str(run.error)
        assert state["attempt_count"] == 0 and len(run.requests) == 2


def test_real_graph_delivers_new_feedback_once_without_baseline_or_patch_copy(
    monkeypatch, tmp_path
):
    run = run_case(
        monkeypatch,
        tmp_path,
        [tc("ast", "get_function", path="unit.py", symbol="example")],
        fail_first_tests=True,
    )
    assert run.error is None and run.final["outcome"] == "tests_passed"
    assert run.final["attempt_count"] == 2
    initial, retry = run.requests[-2:]
    assert initial[-1].type == retry[-1].type == "human"
    assert "New test feedback" not in initial[-1].content
    assert "expected 7 formats" not in initial[-1].content
    assert "new candidate still returns wrong output" in retry[-1].content
    assert "expected 7 formats" not in retry[-1].content
    assert "unit-diff" not in retry[-1].content
    prompts = [m.content for m in retry if m.type == "human"]
    assert sum("expected 7 formats" in text for text in prompts) == 1
    assert sum("new candidate still returns wrong output" in text for text in prompts) == 1
    assert any(
        m.type == "ai"
        and m.tool_calls
        and m.tool_calls[0]["args"].get("unified_diff") == "unit-diff"
        for m in retry
    )
    validate_history(retry)


@pytest.mark.parametrize("path", ["test/example.py", "pkg/tests/helper.py", "test_unit.py"])
def test_real_graph_test_ast_does_not_satisfy_source_localization(monkeypatch, tmp_path, path):
    run = run_case(
        monkeypatch,
        tmp_path,
        [tc("test-ast", "get_function", path=path, symbol="example")],
        exhaust_investigation=True,
    )
    assert "without grounded localization" in str(run.error)
    state = run.error.repair_state
    assert not state.get("ast_localized") and state["attempt_count"] == 0
    assert not run.audit[-1]["pending"]


def test_real_graph_test_and_implementation_ast_batch_is_drained(monkeypatch, tmp_path):
    run = run_case(
        monkeypatch,
        tmp_path,
        [
            tc("test-ast", "get_function", path="test_unit.py", symbol="example"),
            tc("source-ast", "get_function", path="unit.py", symbol="example"),
        ],
    )
    assert run.error is None and run.final["ast_localized"]
    assert run.final["outcome"] == "tests_passed"
    assert not run.audit[-1]["pending"]
