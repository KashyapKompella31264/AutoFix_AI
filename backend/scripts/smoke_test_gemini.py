#!/usr/bin/env python
"""Live text plus complete multi-turn function calling through the production adapter."""

import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.agent.config import AgentConfig
from app.agent.gemini import GeminiClient
from app.agent.messages import append_tool_response, validate_history
from app.config import config


def main():
    logging.basicConfig(level=logging.INFO)
    client = GeminiClient(AgentConfig())
    state = {"variant": "D", "messages": []}
    print("Model: " + config.gemini_model, flush=True)
    first = client.call(
        state, "text_smoke", "Reply briefly to confirm you can read this.", tools=[]
    )
    assert first["content"], "No text response"
    schema = {
        "type": "function",
        "function": {
            "name": "add_numbers",
            "description": "Add two integers.",
            "parameters": {
                "type": "object",
                "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
                "required": ["a", "b"],
            },
        },
    }
    prompt = (
        "Use add_numbers to compute 3+4 and 8+5. Use the tool for BOTH "
        "calculations, then state the sum of their results."
    )
    total_calls = 0
    response_rounds = 0
    parallel = False
    for _ in range(6):
        response = client.call(state, "tool_smoke", prompt, tools=[schema])
        calls = response["message"].tool_calls
        if not calls:
            assert total_calls >= len([(3, 4), (7, 8)]), (
                "Model did not execute both requested tool calculations"
            )
            break
        parallel = parallel or len(calls) > 1
        for call in calls:
            assert call["name"] == "add_numbers", "Unexpected smoke-test tool"
            args = call["args"]
            assert type(args["a"]) is int and type(args["b"]) is int
            result = args["a"] + args["b"]  # Actual tool execution, not a mocked response.
            append_tool_response(state, call, {"result": result})
            total_calls += 1
        validate_history(state["messages"])
        response_rounds += 1
    else:
        raise AssertionError("Multi-turn tool loop did not terminate")
    assert response_rounds > 0, "No function response was returned to Gemini"
    followup = client.call(
        state,
        "followup_smoke",
        "State only the final combined total from the tool results above.",
        tools=[],
    )
    assert "20" in followup["content"], "Follow-up did not use the returned tool results"
    validate_history(state["messages"])
    summary = {
        "model": config.gemini_model,
        "text": "passed",
        "tool_calls": total_calls,
        "completed_tool_batches": response_rounds,
        "parallel_batch_observed": parallel,
        "tool_result_followup": "passed",
        "additional_user_turn": "passed",
    }
    print("PASS: " + json.dumps(summary), flush=True)
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except Exception as error:
        print("FAIL: " + config.mlflow.safe_error(error), flush=True)
        sys.exit(1)
