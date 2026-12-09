"""Lossless message history and strict Gemini tool-turn validation."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage

from app.agent.state import AgentState

logger = logging.getLogger("uvicorn.error.gemini")


# Bounded controller cases are covered by integration tests.
def validate_history(messages: list[BaseMessage], *, complete: bool = True) -> None:  # noqa: PLR0912
    """Reject malformed history locally; never repair it by dropping signed turns."""
    pending: set[str] = set()
    seen = set()
    previous = None
    started = False
    for index, message in enumerate(messages):
        if isinstance(message, SystemMessage):
            if index != 0:
                raise ValueError("System instruction must precede conversation")
            continue
        if not isinstance(message, (HumanMessage, AIMessage, ToolMessage)):
            raise ValueError("History requires original LangChain message objects")
        if pending and not isinstance(message, ToolMessage):
            raise ValueError("Missing tool responses before next conversation turn")
        if isinstance(message, HumanMessage):
            if previous == "human":
                raise ValueError("Duplicated/consecutive user turns")
            started = True
            previous = "human"
        elif isinstance(message, AIMessage):
            if not started or previous == "ai":
                raise ValueError("Assistant turn must follow a user or complete tool-response turn")
            if message.invalid_tool_calls:
                raise ValueError("Provider returned malformed tool calls")
            for call in message.tool_calls:
                call_id = call.get("id")
                if not call_id or call_id in seen or call_id in pending:
                    raise ValueError("Missing or duplicate tool call ID")
                pending.add(call_id)
                seen.add(call_id)
            previous = "ai"
        else:
            if message.tool_call_id not in pending:
                raise ValueError("Orphaned or duplicate tool response")
            pending.remove(message.tool_call_id)
            previous = "tool"
    if complete and pending:
        raise ValueError("Missing responses for pending tool calls")


def append_tool_response(
    state: AgentState, call: dict[str, Any], reply: dict[str, Any]
) -> ToolMessage:
    # Keep IDs/names paired; no model content or thought signatures are reconstructed.
    message = ToolMessage(content=json.dumps(reply), tool_call_id=call["id"], name=call["name"])
    candidate = [*state["messages"], message]
    validate_history(candidate, complete=False)
    state["messages"] = candidate
    return message


def sequence_summary(phase: str, model: str, messages: list[BaseMessage]) -> dict[str, Any]:
    def safe_id(value: Any) -> str:
        value = str(value)
        return value[:128] if re.fullmatch(r"[A-Za-z0-9_.:/-]+", value) else "[invalid-id]"

    return {
        "phase": phase,
        "model": model,
        "messages": [
            {
                "index": i,
                "role": m.type,
                "content_chars": len(m.content)
                if isinstance(m.content, str)
                else len(json.dumps(m.content, default=str)),
                "tool_call_ids": [safe_id(c["id"]) for c in m.tool_calls]
                if isinstance(m, AIMessage)
                else [],
                "tool_response_id": safe_id(m.tool_call_id) if isinstance(m, ToolMessage) else None,
            }
            for i, m in enumerate(messages)
        ],
    }


def log_sequence(phase: str, model: str, messages: list[BaseMessage]) -> dict[str, Any]:
    summary = sequence_summary(phase, model, messages)
    logger.info("gemini_request %s", json.dumps(summary))
    return summary
