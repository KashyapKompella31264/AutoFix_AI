"""Lossless Gemini conversation regressions; external responses are faked only here."""

import base64
import json
import logging
import time
from types import SimpleNamespace
from typing import get_type_hints

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_google_genai.chat_models import (
    _FUNCTION_CALL_THOUGHT_SIGNATURES_MAP_KEY,
    _parse_chat_history,
)

from app.agent import nodes
from app.agent.gemini import GeminiClient
from app.agent.messages import append_tool_response, validate_history
from app.agent.state import AgentState


def call(i, name="list_files"):
    return {"id": i, "name": name, "args": {}, "type": "tool_call"}


class Boundary:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.requests = []
        self.bindings = []

    def bind_tools(self, schemas, **kwargs):
        self.bindings.append((schemas, kwargs))
        return self

    def invoke(self, messages, **kwargs):
        self.requests.append((messages, kwargs))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response


def client(*responses):
    value = object.__new__(GeminiClient)
    value.config = SimpleNamespace(
        gemini_model="gemini-flash-lite-latest",
        max_repair_attempts=3,
        max_tool_calls=30,
        max_llm_calls=20,
    )
    value.llm = Boundary(*responses)
    return value


def test_user_prompts_are_saved_and_no_assistant_duplication():
    c = client(AIMessage(content="plan"), AIMessage(content="investigate"))
    state = {"messages": [], "variant": "D"}
    c.call(state, "plan", "Plan the issue", tools=[])
    c.call(state, "investigate", "Investigate", tools=[])
    assert [m.type for m in state["messages"]] == ["human", "ai", "human", "ai"]
    request = c.llm.requests[-1][0]
    _, wire = _parse_chat_history(request, model=c.config.gemini_model)
    assert [m.role for m in wire] == ["user", "model", "user"]


def test_parallel_results_complete_before_next_request_and_metadata_preserved(caplog):
    signature = base64.b64encode(b"opaque-provider-signature").decode()
    original = AIMessage(
        content=[{"type": "text", "text": "PRIVATE_SOURCE"}],
        tool_calls=[call("a"), call("b")],
        id="original-ai",
        response_metadata={"finish_reason": "STOP", "private": "PRIVATE_METADATA"},
        usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
        additional_kwargs={_FUNCTION_CALL_THOUGHT_SIGNATURES_MAP_KEY: {"a": signature}},
    )
    c = client(original, AIMessage(content="done"))
    state = {"messages": [], "variant": "D"}
    with caplog.at_level(logging.INFO, logger="uvicorn.error.gemini"):
        result = c.call(state, "investigate", "PRIVATE_PROMPT", tools=[])
        assert result["message"] is original
        assert state["messages"][-1] is original
        append_tool_response(state, original.tool_calls[0], {"result": "PRIVATE_TOOL_OUTPUT"})
        with pytest.raises(ValueError, match="Missing"):
            c.call(state, "investigate", "Must not intervene", tools=[])
        assert len(c.llm.requests) == 1
        assert state["llm_call_count"] == 1
        append_tool_response(state, original.tool_calls[1], {"result": "second"})
        c.call(state, "investigate", "Not repeated", tools=[])
    sent = c.llm.requests[-1][0]
    assert sent[2] is original
    assert sent[2].additional_kwargs[_FUNCTION_CALL_THOUGHT_SIGNATURES_MAP_KEY]["a"] == signature
    assert sent[2].response_metadata == original.response_metadata
    assert sent[2].usage_metadata == original.usage_metadata
    assert sent[2].id == "original-ai"
    assert [m.type for m in sent] == ["system", "human", "ai", "tool", "tool"]
    _, wire = _parse_chat_history(sent, model=c.config.gemini_model)
    functions = [p for m in wire for p in (m.parts or []) if p.function_call]
    assert functions[0].thought_signature == b"opaque-provider-signature"
    for private in (
        "PRIVATE_SOURCE",
        "PRIVATE_METADATA",
        "PRIVATE_PROMPT",
        "PRIVATE_TOOL_OUTPUT",
        signature,
    ):
        assert private not in caplog.text
    assert '"phase": "investigate"' in caplog.text
    assert '"tool_response_id": "a"' in caplog.text


@pytest.mark.parametrize(
    "messages",
    [
        [AIMessage(content="orphan plan"), HumanMessage(content="investigate")],
        [HumanMessage(content="request"), AIMessage(content="one"), AIMessage(content="two")],
        [HumanMessage(content="request"), ToolMessage(content="orphan", tool_call_id="missing")],
        [
            HumanMessage(content="request"),
            AIMessage(content="", tool_calls=[call("a")]),
            HumanMessage(content="too soon"),
        ],
        [
            HumanMessage(content="request"),
            AIMessage(content="", tool_calls=[call("a")]),
            ToolMessage(content="one", tool_call_id="a"),
            ToolMessage(content="duplicate", tool_call_id="a"),
        ],
        [{"role": "assistant", "content": "lossy legacy dict"}],
    ],
)
def test_bad_history_is_rejected_before_any_network_call(messages):
    c = client()
    with pytest.raises(ValueError):
        c.call({"messages": messages, "variant": "D"}, "investigate", "next", tools=[])
    assert c.llm.requests == []


def test_old_bug_reproduces_adjacent_model_wire_turns():
    old = [
        AIMessage(content="plan"),
        AIMessage(content="", tool_calls=[call("a")]),
        ToolMessage(content="result", tool_call_id="a"),
        HumanMessage(content="investigate"),
    ]
    _, wire = _parse_chat_history(old, model="gemini-flash-lite-latest")
    assert [m.role for m in wire][:2] == ["model", "model"]
    with pytest.raises(ValueError, match="Assistant"):
        validate_history(old)


def test_new_phase_after_tool_results_keeps_responses_before_user_prompt():
    c = client(AIMessage(content="", tool_calls=[call("a")]), AIMessage(content="patch"))
    state = {"messages": [], "variant": "D"}
    c.call(state, "investigate", "look", tools=[])
    append_tool_response(state, call("a"), {"ok": True})
    c.call(state, "generate_patch", "submit candidate", tools=[])
    assert [m.type for m in c.llm.requests[-1][0]] == ["system", "human", "ai", "tool", "human"]


def test_http_400_has_exactly_one_attempt():
    c = client(RuntimeError("400 INVALID_ARGUMENT"))
    with pytest.raises(RuntimeError, match="400"):
        c.call({"messages": [], "variant": "D"}, "plan", "prompt", tools=[])
    assert len(c.llm.requests) == 1
    assert c.llm.requests[0][1]["http_options"]["retry_options"]["attempts"] == 1


def test_state_has_no_append_reducer():
    hints = get_type_hints(AgentState, include_extras=True)
    assert (
        hints["messages"]
        == list[__import__("langchain_core.messages", fromlist=["BaseMessage"]).BaseMessage]
    )


def test_node_dispatch_returns_every_parallel_tool_result(monkeypatch):
    original = AIMessage(
        content="",
        tool_calls=[
            {
                "id": "a",
                "name": "get_function",
                "args": {"path": "code.py", "symbol": "example"},
                "type": "tool_call",
            },
            {"id": "b", "name": "read_file", "args": {"path": "missing.py"}, "type": "tool_call"},
        ],
    )
    c = client(original, AIMessage(content="localized"))

    class Runner:
        def get_function(self, **kwargs):
            return SimpleNamespace(model_dump=lambda: {"source": "def example(): pass"})

        def read_file(self, **kwargs):
            raise FileNotFoundError("missing")

    state = {
        "job_id": "unit",
        "config": {"max_llm_calls": 20, "max_tool_calls": 30},
        "variant": "D",
        "messages": [],
        "token_usage": {},
        "_runtime": {"started": time.monotonic(), "client": c, "runner": Runner()},
        "baseline_result": {"targets": ["all"], "failure_snippets": ["AssertionError"]},
    }
    monkeypatch.setattr(nodes, "check_budget", lambda s: None)
    monkeypatch.setattr(nodes, "_emit", lambda *a: None)
    nodes.investigate_node(state)
    assert [m.tool_call_id for m in state["messages"] if isinstance(m, ToolMessage)] == ["a", "b"]
    assert json.loads(state["messages"][-1].content)["ok"] is False
    nodes.investigate_node(state)
    assert state["investigation_done"]
    assert len(c.llm.requests) == 2


def test_patch_tool_reply_is_actual_validation_result(monkeypatch):
    original = AIMessage(
        content="",
        tool_calls=[
            {
                "id": "p",
                "name": "apply_patch",
                "args": {"unified_diff": "bad", "rationale": "unit"},
                "type": "tool_call",
            },
            {
                "id": "p2",
                "name": "apply_patch",
                "args": {"unified_diff": "different", "rationale": "unit"},
                "type": "tool_call",
            },
        ],
    )
    c = client(original)
    state = {
        "job_id": "unit",
        "config": {},
        "variant": "D",
        "messages": [],
        "token_usage": {},
        "attempt_count": 0,
        "attempts": [],
        "issue": "unit",
        "root_cause_summary": "unit",
        "baseline_result": {"targets": ["all"]},
        "_runtime": {"started": time.monotonic(), "client": c},
    }
    monkeypatch.setattr(nodes, "check_budget", lambda s: None)
    monkeypatch.setattr(nodes, "_emit", lambda *a: None)

    class Runner:
        def revert_to_base(self):
            pass

        def apply_patch(self, diff):
            assert diff == "bad\n"
            return SimpleNamespace(ok=False, error_code="INVALID_PATCH", message="invalid")

    state["_runtime"]["runner"] = Runner()
    nodes.generate_patch_node(state)
    from app.config import config

    candidate = config.artifact_dir / "unit" / "attempt-1-candidate.diff"
    assert candidate.read_text(encoding="utf-8") == state["candidate_diff"]
    assert state["messages"][-1] is original
    nodes.apply_validate_node(state)
    assert state["messages"][-2].tool_call_id == "p"
    assert json.loads(state["messages"][-2].content)["error"] == "INVALID_PATCH"
    assert state["messages"][-1].tool_call_id == "p2"
    assert json.loads(state["messages"][-1].content)["ok"] is False
    validate_history(state["messages"])


def test_graph_does_not_retry_provider_400(monkeypatch):
    from app.agent import graph

    c = client(RuntimeError("400 INVALID_ARGUMENT"))
    monkeypatch.setattr(nodes, "GeminiClient", lambda config: c)
    monkeypatch.setattr(nodes, "check_budget", lambda state: None)
    monkeypatch.setattr(nodes, "prepare_node", lambda state: state)
    monkeypatch.setattr(
        nodes, "reproduce_node", lambda state: {**state, "baseline_result": {"targets": ["all"]}}
    )
    monkeypatch.setattr(graph, "emit_event", lambda *args: None)
    with pytest.raises(RuntimeError, match="400") as failure:
        graph.run_agent(
            "unit",
            "live",
            "",
            "issue",
            "expected",
            {"max_llm_calls": 20, "max_tool_calls": 30},
            "D",
        )
    assert len(c.llm.requests) == 1
    assert failure.value.repair_state["llm_call_count"] == 1


def test_budget_abort_still_closes_every_parallel_call(monkeypatch):
    original = AIMessage(content="", tool_calls=[call("a"), call("b")])
    c = client(original)
    state = {
        "job_id": "unit",
        "config": {"max_llm_calls": 20, "max_tool_calls": 1},
        "variant": "D",
        "messages": [],
        "token_usage": {},
        "baseline_result": {"targets": ["all"], "failure_snippets": ["AssertionError"]},
        "_runtime": {
            "started": time.monotonic(),
            "client": c,
            "runner": SimpleNamespace(list_files=lambda: {"files": []}),
        },
    }
    monkeypatch.setattr(nodes, "check_budget", lambda s: None)
    monkeypatch.setattr(nodes, "_emit", lambda *a: None)
    with pytest.raises(RuntimeError, match="budget"):
        nodes.investigate_node(state)
    replies = [m for m in state["messages"] if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in replies] == ["a", "b"]
    assert json.loads(replies[-1].content)["executed"] is False
    validate_history(state["messages"])


@pytest.mark.parametrize("phase,forced", [("generate_patch", True), ("investigate", False)])
def test_patch_tool_choice_is_forced_only_during_patching(phase, forced):
    c = client(AIMessage(content="", tool_calls=[call("patch", "apply_patch")]))
    schema = c._get_tool_schemas("D")
    schema = [s for s in schema if s["function"]["name"] == "apply_patch"]
    c.call({"messages": [], "variant": "D"}, phase, "submit", tools=schema)
    assert c.llm.bindings[-1][1] == ({"tool_choice": "apply_patch"} if forced else {})
    assert c.llm.requests[-1][1]["max_output_tokens"] == 4096


def test_forced_patch_choice_reaches_google_wire_configuration():
    from langchain_google_genai import ChatGoogleGenerativeAI

    c = client()
    schema = [s for s in c._get_tool_schemas("D") if s["function"]["name"] == "apply_patch"]
    llm = ChatGoogleGenerativeAI(model=c.config.gemini_model, google_api_key="unit-placeholder")
    request = llm._prepare_request(
        [HumanMessage(content="submit")], tools=schema, tool_choice="apply_patch"
    )
    choice = request["config"].tool_config.function_calling_config
    assert choice.mode.value == "ANY"
    assert choice.allowed_function_names == ["apply_patch"]


def test_low_remaining_allowance_blocks_before_provider_and_preserves_history():
    c = client()
    original = AIMessage(content="existing")
    prior = HumanMessage(content="start")
    state = {"messages": [prior, original], "variant": "D", "token_usage": {"total_tokens": 49000}}
    with pytest.raises(RuntimeError, match="Insufficient token allowance"):
        c.call(state, "generate_patch", "submit", tools=[])
    assert c.llm.requests == []
    assert not state.get("llm_call_count")
    assert state["messages"] == [prior, original] and state["messages"][-1] is original


def test_smaller_configured_output_cap_is_preserved():
    c = client(AIMessage(content="plan"))
    c.llm.max_output_tokens = 512
    c.call({"messages": [], "variant": "D"}, "plan", "plan", tools=[])
    assert c.llm.requests[-1][1]["max_output_tokens"] == 512
