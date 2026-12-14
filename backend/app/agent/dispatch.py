"""One lifecycle for original AI tool requests, including node-boundary failures."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import PurePosixPath
from typing import Any
from uuid import UUID

from langchain_core.messages import AIMessage, ToolMessage

from app.agent.messages import append_tool_response, validate_history
from app.agent.state import AgentState
from app.config import config
from app.domain.schemas import EventType

logger = logging.getLogger("uvicorn.error.gemini")


def compact_repeated_excerpt(state: AgentState, call: dict[str, Any], value: Any) -> Any:
    """A new real response may reference identical source already in the unchanged history."""
    field = {"get_function": "source", "read_file": "content"}.get(call["name"])
    if not field or not isinstance(value, dict) or not isinstance(value.get(field), str):
        return value
    digest = hashlib.sha256(value[field].encode()).hexdigest()
    key = (
        field,
        value.get("path", call["args"].get("path")),
        value.get("start_line"),
        value.get("end_line"),
        digest,
    )
    seen = state["_runtime"].setdefault("source_excerpts", {})
    original_id = seen.get(key)
    if original_id is None:
        seen[key] = call["id"]
        return value
    compact = {name: item for name, item in value.items() if name != field}
    compact[field + "_ref"] = {"tool_call_id": original_id, "sha256": digest}
    compact["repeated_excerpt"] = True
    return compact


def pending_calls(state: AgentState) -> list[dict[str, Any]]:
    validate_history(state.get("messages", []), complete=False)
    pending: dict[str, dict[str, Any]] = {}
    for message in state.get("messages", []):
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                pending[str(call["id"])] = dict(call)
        elif isinstance(message, ToolMessage):
            pending.pop(message.tool_call_id)
    return list(pending.values())


def audit(
    state: AgentState,
    node: str,
    event: str,
    call: dict[str, Any] | None = None,
    reply: dict[str, Any] | None = None,
) -> None:
    def identifier(value: Any) -> str:
        value = str(value)
        return value[:128] if re.fullmatch(r"[A-Za-z0-9_.:/-]+", value) else "[invalid-id]"

    entry: dict[str, Any] = {
        "node": node,
        "event": event,
        "pending": [
            {"id": identifier(c["id"]), "name": identifier(c["name"])} for c in pending_calls(state)
        ],
        "response_ids": [
            identifier(m.tool_call_id)
            for m in state.get("messages", [])
            if isinstance(m, ToolMessage)
        ],
    }
    if call:
        entry["call"] = {"id": identifier(call["id"]), "name": identifier(call["name"])}
    if reply is not None:
        entry["ok"] = bool(reply.get("ok"))
        entry["error_code"] = reply.get("error_code")
        entry["executed"] = bool(reply.get("executed"))
    state.setdefault("tool_lifecycle", []).append(entry)
    logger.info("tool_lifecycle %s", json.dumps(entry))
    try:
        job_id = str(UUID(str(state.get("job_id"))))
        directory = config.artifact_dir / job_id
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / "tool-lifecycle.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(entry) + "\n")
    except (ValueError, TypeError):
        pass  # Unit/non-job contexts still retain their in-memory audit.
    except OSError:
        logger.warning("Could not persist tool lifecycle audit")


def respond(state: AgentState, node: str, call: dict[str, Any], reply: dict[str, Any]) -> None:
    append_tool_response(state, call, reply)
    audit(state, node, "tool_response", call, reply)


def close_unanswered(state: AgentState, node: str, error: Exception) -> None:
    calls = pending_calls(state)
    for call in calls:
        respond(
            state,
            node,
            call,
            {
                "ok": False,
                "executed": False,
                "error_code": "NODE_ABORTED",
                "error": config.mlflow.safe_error(error),
            },
        )
    audit(state, node, "node_aborted")


# Stable controller/persistence interface.
def dispatch_navigation(  # noqa: PLR0913, PLR0917
    state: AgentState,
    node: str,
    names: list[str],
    check_budget: Callable[[AgentState], None],
    span: Callable[[AgentState, str], AbstractContextManager[Any]],
    emit: Callable[[AgentState, EventType, dict[str, Any]], None],
) -> list[dict[str, Any]]:
    """Drain the original message's batch before any subsequent provider call."""
    calls = pending_calls(state)
    abort = None
    for call in calls:
        started = time.monotonic()
        audit(state, node, "dispatch", call)
        try:
            if abort:
                raise abort
            check_budget(state)
            if state.get("tool_call_count", 0) >= state["config"].get(
                "max_tool_calls", config.agent.max_tool_calls
            ):
                raise RuntimeError("Tool budget exhausted")
        except Exception as error:
            abort = error
            reply = {
                "ok": False,
                "executed": False,
                "error_code": "EXECUTION_STOPPED",
                "error": config.mlflow.safe_error(error),
            }
        else:
            state["tool_call_count"] = state.get("tool_call_count", 0) + 1
            executed = False
            try:
                if call["name"] not in names:
                    raise LookupError("Tool unavailable in this phase")
                args = call["args"]
                if not isinstance(args, dict):
                    raise TypeError("Tool arguments must be an object")
                runner = state["_runtime"]["runner"]
                method = getattr(runner, call["name"])
                # Binding arguments before execution makes invalid inputs explicit.
                # Deferred SDK, platform or service import avoids eager cycles.
                import inspect  # noqa: PLC0415

                inspect.signature(method).bind(**args)
                emit(
                    state,
                    EventType.TOOL_STARTED,
                    {"name": call["name"], "tool_call_id": call["id"], "phase": node},
                )
                with span(state, "tool." + call["name"]):
                    executed = True
                    data = method(**args)
                value = data.model_dump() if hasattr(data, "model_dump") else data
                reply = {
                    "ok": True,
                    "executed": True,
                    "data": compact_repeated_excerpt(state, call, value),
                }
                if (
                    call["name"] in ("get_file_symbols", "get_function")
                    and isinstance(value, dict)
                    and (value.get("symbols") or value.get("source"))
                ):
                    path = PurePosixPath(value.get("path") or args.get("path", ""))
                    is_test = (
                        any(part in ("test", "tests") for part in path.parts)
                        or path.name.startswith("test_")
                        or path.name.endswith("_test.py")
                        or path.name == "conftest.py"
                    )
                    if path.suffix == ".py" and not is_test:
                        state["ast_localized"] = True
            except Exception as error:
                reply = {
                    "ok": False,
                    "executed": executed,
                    "error_code": type(error).__name__,
                    "error": config.mlflow.safe_error(error),
                }
                if isinstance(error, TimeoutError):
                    abort = error
        respond(state, node, call, reply)
        emit(
            state,
            EventType.TOOL_FINISHED,
            {
                "name": call["name"],
                "tool_call_id": call["id"],
                "phase": node,
                "ok": reply["ok"],
                "duration_ms": int((time.monotonic() - started) * 1000),
            },
        )
    validate_history(state["messages"])
    if abort:
        raise abort
    return calls
