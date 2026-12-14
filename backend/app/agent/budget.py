"""Allocate the existing job token cap; forecasts are not reported as actual usage."""

from app.agent.state import AgentState

MAX_TOKEN_BUDGET = 50000
PATCH_TOKEN_RESERVE = 25000
DEFAULT_OUTPUT_CAP = 4096
INPUT_SAFETY_MARGIN = 2048
MINIMUM_OUTPUT_ALLOWANCE = 256


def spent_tokens(state: AgentState) -> int:
    return int(state.get("token_usage", {}).get("total_tokens", 0))


def preserve_patch_reserve(state: AgentState) -> bool:
    return _output_budget(state, "investigate")[2] < MINIMUM_OUTPUT_ALLOWANCE


def _output_budget(state: AgentState, phase: str) -> tuple[int, int, int]:
    recent = state.get("_runtime", {}).get("last_model_usage", {})
    # The last output is now part of the next input history too.
    input_forecast = max(int(recent.get("total_tokens", 0)), DEFAULT_OUTPUT_CAP)
    reserve = PATCH_TOKEN_RESERVE if phase in ("plan", "investigate") else 0
    remaining = MAX_TOKEN_BUDGET - spent_tokens(state)
    allowed = min(DEFAULT_OUTPUT_CAP, remaining - reserve - input_forecast - INPUT_SAFETY_MARGIN)
    return remaining, input_forecast, allowed


def output_allowance(state: AgentState, phase: str) -> int:
    remaining, input_forecast, allowed = _output_budget(state, phase)
    if allowed < MINIMUM_OUTPUT_ALLOWANCE:
        raise RuntimeError("Insufficient token allowance before model request; reserve preserved")
    state.setdefault("token_budget", {}).update(
        total_limit=MAX_TOKEN_BUDGET,
        patch_reserve=PATCH_TOKEN_RESERVE,
        last_request={
            "phase": phase,
            "spent": spent_tokens(state),
            "remaining": remaining,
            "input_forecast": input_forecast,
            "max_output_tokens": allowed,
        },
    )
    return allowed
