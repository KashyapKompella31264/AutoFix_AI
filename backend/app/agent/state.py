"""LangGraph agent state definition."""

from __future__ import annotations

from typing import Any, NotRequired, TypedDict
from uuid import UUID

from langchain_core.messages import BaseMessage


class AgentState(TypedDict, total=False):
    """Typed state for the repair agent graph."""

    _runtime: dict[str, Any]
    decision: str
    outcome: str
    evaluation: dict[str, Any]
    final_diff: str
    final_test_result: dict[str, Any]
    investigation_done: bool
    investigation_rounds: int
    investigation_limited: bool
    investigation_stop_reason: str
    ast_localized: bool
    patch_applied: bool
    patch_ready: bool
    llm_call_count: int

    # Job identification
    job_id: UUID | str
    mode: str  # "live" | "benchmark"
    base_sha: str
    issue: str
    expected_behavior: str

    # Configuration
    config: dict[str, Any]
    variant: str  # "A" | "B" | "C" | "D"

    # LLM conversation
    # Nodes return full state snapshots: no add_messages reducer (which would
    # append those snapshots again). The adapter replaces this list exactly once.
    messages: list[BaseMessage]
    message_phase: str
    pending_patch_calls: list[dict[str, Any]]
    candidate_tool_call_id: str | None
    candidate_argument_error: str | None
    tool_lifecycle: list[dict[str, Any]]

    # Investigation
    relevant_paths: list[str]
    root_cause_summary: str

    # Reproduction
    frozen_test_id: str
    baseline_result: dict[str, Any]

    # Patch generation
    candidate_diff: str
    attempt_count: int

    # Budgets
    tool_call_count: int
    token_usage: dict[str, int]
    llm_usage: list[dict[str, Any]]
    token_budget: dict[str, Any]

    # Feedback
    last_test_result: dict[str, Any]
    attempts: list[dict[str, Any]]

    # Status
    status: str
    cancel_requested: NotRequired[bool]


# Variant tool permissions
VARIANT_TOOLS = {
    "A": [],  # No tools, fixed context only
    "B": ["list_files", "read_file", "search_code"],
    "C": [
        "list_files",
        "read_file",
        "search_code",
        "get_file_symbols",
        "get_function",
        "find_references",
    ],
    "D": [
        "list_files",
        "read_file",
        "search_code",
        "get_file_symbols",
        "get_function",
        "find_references",
        "list_tests",
        "run_tests",
        "apply_patch",
    ],
}


def get_tools_for_variant(variant: str) -> list[str]:
    """Get allowed tool names for a variant."""
    return VARIANT_TOOLS.get(variant, VARIANT_TOOLS["A"])


# Stable controller/persistence interface.
def initial_state(  # noqa: PLR0913, PLR0917
    job_id: UUID | str,
    mode: str,
    base_sha: str,
    issue: str,
    expected_behavior: str,
    config: dict[str, Any],
    variant: str,
) -> AgentState:
    """Create initial agent state."""
    return AgentState(
        job_id=job_id,
        mode=mode,
        base_sha=base_sha,
        issue=issue,
        expected_behavior=expected_behavior,
        config=config,
        variant=variant,
        messages=[],
        relevant_paths=[],
        root_cause_summary="",
        frozen_test_id="",
        baseline_result={},
        candidate_diff="",
        attempt_count=0,
        tool_call_count=0,
        token_usage={},
        last_test_result={},
        attempts=[],
        status="started",
    )
