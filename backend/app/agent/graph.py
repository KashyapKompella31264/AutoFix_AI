"""Bounded LangGraph repair controller with deterministic retry routing."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from contextlib import nullcontext
from typing import Any, cast
from uuid import UUID

from langgraph.graph import END, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agent import nodes
from app.agent.dispatch import audit, close_unanswered
from app.agent.state import AgentState, initial_state
from app.db.repository import emit_event
from app.domain.schemas import EventType


def build_graph() -> CompiledStateGraph[AgentState, None, AgentState, AgentState]:
    graph = StateGraph(AgentState)
    for name in (
        "prepare",
        "plan",
        "investigate",
        "reproduce",
        "generate_patch",
        "apply_validate",
        "execute_tests",
        "decide",
        "finalize",
    ):
        fn = getattr(nodes, name + "_node")

        def wrapped(
            state: AgentState, fn: Callable[[AgentState], AgentState] = fn, name: str = name
        ) -> AgentState:
            try:
                nodes.check_budget(state)
                emit_event(state["job_id"], EventType.PHASE_CHANGED, {"phase": name})
                telemetry = state["_runtime"].get("telemetry")
                with telemetry.span("phase." + name) if telemetry else nullcontext():
                    result = fn(state)
                audit(result, name, "node_completed")
                return result
            except Exception as error:
                try:
                    close_unanswered(state, name, error)
                except Exception:
                    # Preserve the original error; the strict validator remains active.

                    logging.getLogger("uvicorn.error.gemini").exception(
                        "Unable to close aborted tool batch"
                    )
                error.__dict__["repair_state"] = {
                    k: v for k, v in state.items() if k not in ("_runtime", "messages")
                }
                raise

        graph.add_node(name, wrapped)
    graph.set_entry_point("prepare")
    graph.add_edge("prepare", "reproduce")
    graph.add_edge("reproduce", "plan")
    graph.add_edge("plan", "investigate")
    graph.add_conditional_edges(
        "investigate",
        lambda s: "generate_patch" if s.get("investigation_done") else "investigate",
        {"generate_patch": "generate_patch", "investigate": "investigate"},
    )
    graph.add_conditional_edges(
        "generate_patch",
        lambda s: "apply_validate" if s.get("patch_ready") else "generate_patch",
        {"apply_validate": "apply_validate", "generate_patch": "generate_patch"},
    )
    graph.add_edge("apply_validate", "execute_tests")
    graph.add_edge("execute_tests", "decide")
    graph.add_conditional_edges(
        "decide",
        lambda s: s["decision"],
        {"success": "finalize", "retry": "generate_patch", "failed": "finalize"},
    )
    graph.add_edge("finalize", END)
    # Each job invokes once; SQLite stores observable state. Runtime Docker handles
    # must not be serialized into an in-memory checkpoint.
    return graph.compile()


# Stable controller/persistence interface.
def run_agent(  # noqa: PLR0913, PLR0917
    job_id: UUID | str,
    mode: str,
    base_sha: str,
    issue: str,
    expected_behavior: str,
    config: dict[str, Any],
    variant: str,
    stop: threading.Event | None = None,
    telemetry: Any = None,
) -> AgentState:
    state = initial_state(job_id, mode, base_sha, issue, expected_behavior, config, variant)
    runtime = {"started": time.monotonic(), "stop": stop, "telemetry": telemetry}
    state["_runtime"] = runtime
    try:
        return cast(AgentState, build_graph().invoke(state, config={"recursion_limit": 60}))
    finally:
        if runtime.get("runner"):
            runtime["runner"].stop()
