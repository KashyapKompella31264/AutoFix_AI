"""Gemini LLM client with function calling support."""

from __future__ import annotations

import time
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_google_genai import ChatGoogleGenerativeAI

from app.agent.budget import output_allowance
from app.agent.config import AgentConfig, get_system_prompt
from app.agent.messages import log_sequence, validate_history
from app.agent.state import AgentState, get_tools_for_variant


class GeminiClient:
    """Wrapper for Gemini API with tool calling and budget tracking."""

    def __init__(self, agent_config: AgentConfig) -> None:
        self.config = agent_config
        self.llm: ChatGoogleGenerativeAI | None = None
        self._init_llm()

    def _init_llm(self) -> None:
        """Initialize the LangChain Gemini client."""
        if not self.config.gemini_api_key:
            raise ValueError("GEMINI_API_KEY not configured")
        self.llm = ChatGoogleGenerativeAI(
            model=self.config.gemini_model,
            google_api_key=self.config.gemini_api_key,
            temperature=0.1,
            max_retries=1,  # google-genai: one total attempt; never retry HTTP 400
            timeout=30,
        )

    def _get_tool_schemas(self, variant: str) -> list[dict[str, Any]]:
        """Get OpenAI-format tool schemas for the variant."""
        # Only include tools available to this variant
        allowed = get_tools_for_variant(variant)
        all_tools = {
            "list_files": {
                "type": "function",
                "function": {
                    "name": "list_files",
                    "description": "List files in a directory",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "directory": {
                                "type": "string",
                                "description": "Directory path relative to workspace",
                            },
                            "depth": {
                                "type": "integer",
                                "default": 2,
                                "description": "Max recursion depth",
                            },
                        },
                        "required": ["directory"],
                    },
                },
            },
            "read_file": {
                "type": "function",
                "function": {
                    "name": "read_file",
                    "description": (
                        "Read a bounded excerpt (default 60 lines). Specify line ranges; prefer "
                        "get_function for source. Follow next_line when truncated."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {
                                "type": "string",
                                "description": "File path relative to workspace",
                            },
                            "start_line": {
                                "type": "integer",
                                "description": "Start line (1-indexed)",
                            },
                            "end_line": {"type": "integer", "description": "End line (inclusive)"},
                        },
                        "required": ["path"],
                    },
                },
            },
            "search_code": {
                "type": "function",
                "function": {
                    "name": "search_code",
                    "description": "Search code with ripgrep",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "Search query (fixed string by default)",
                            },
                            "file_pattern": {
                                "type": "string",
                                "description": "Glob pattern for files",
                            },
                        },
                        "required": ["query"],
                    },
                },
            },
            "get_file_symbols": {
                "type": "function",
                "function": {
                    "name": "get_file_symbols",
                    "description": (
                        "Tree-sitter symbol locations, 30 per page. Use prefix to filter by name "
                        "and next_offset to continue. Prefer get_function for a known symbol."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "Python file path"},
                            "prefix": {
                                "type": "string",
                                "description": "Optional symbol name prefix",
                            },
                            "offset": {"type": "integer", "description": "Page offset; default 0"},
                        },
                        "required": ["path"],
                    },
                },
            },
            "get_function": {
                "type": "function",
                "function": {
                    "name": "get_function",
                    "description": (
                        "Tree-sitter lookup of an exact function/class name, returning bounded "
                        "numbered source. If truncated, read_file from end_line+1 through "
                        "symbol_end_line."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "Python file path"},
                            "symbol": {
                                "type": "string",
                                "description": "Name or qualified Class.method",
                            },
                        },
                        "required": ["path", "symbol"],
                    },
                },
            },
            "find_references": {
                "type": "function",
                "function": {
                    "name": "find_references",
                    "description": "Find references to a symbol",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "symbol": {
                                "type": "string",
                                "description": "Symbol name to search for",
                            },
                        },
                        "required": ["symbol"],
                    },
                },
            },
            "create_regression_test": {
                "type": "function",
                "function": {
                    "name": "create_regression_test",
                    "description": "Create a new regression test file",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "test_name": {
                                "type": "string",
                                "description": "Test file name (e.g., test_bug_123.py)",
                            },
                            "source": {"type": "string", "description": "Test source code"},
                        },
                        "required": ["test_name", "source"],
                    },
                },
            },
            "list_tests": {
                "type": "function",
                "function": {
                    "name": "list_tests",
                    "description": "List available development tests",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "directory": {"type": "string", "description": "Test directory"},
                        },
                        "required": ["directory"],
                    },
                },
            },
            "run_tests": {
                "type": "function",
                "function": {
                    "name": "run_tests",
                    "description": "Run tests in the sandbox",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "target_id": {
                                "type": "string",
                                "description": "Test target identifier",
                            },
                        },
                        "required": ["target_id"],
                    },
                },
            },
            "apply_patch": {
                "type": "function",
                "function": {
                    "name": "apply_patch",
                    "description": "Submit a candidate patch (unified diff)",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "unified_diff": {
                                "type": "string",
                                "description": "Unified diff format patch",
                            },
                            "rationale": {
                                "type": "string",
                                "description": "One-sentence explanation of the fix",
                            },
                        },
                        "required": ["unified_diff", "rationale"],
                    },
                },
            },
        }
        return [all_tools[name] for name in allowed if name in all_tools]

    def call(
        self,
        state: AgentState,
        phase: str,
        prompt: str,
        tools: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Call Gemini with the current state and prompt."""
        if not self.llm:
            self._init_llm()

        variant = state.get("variant", "A")
        tool_schemas = tools if tools is not None else self._get_tool_schemas(variant)

        # State holds complete original BaseMessage objects, not lossy role/content dicts.
        history = list(state.get("messages", []))
        validate_history(history)
        # Continue a function-response turn directly. A new phase gets a new user
        # instruction, while repeated investigation rounds consume completed tools.
        continuing = bool(
            history
            and isinstance(history[-1], ToolMessage)
            and state.get("message_phase") == phase
            and phase != "generate_patch"
        )
        if not continuing:
            history.append(HumanMessage(content=prompt))
        messages = [
            SystemMessage(
                content=get_system_prompt(
                    variant,
                    self.config.max_repair_attempts,
                    self.config.max_tool_calls,
                    self.config.max_llm_calls,
                    [schema["function"]["name"] for schema in tool_schemas],
                )
            ),
            *history,
        ]
        validate_history(messages)
        log_sequence(phase, self.config.gemini_model, messages)

        assert self.llm is not None
        # Bind tools if available
        forced_patch = phase == "generate_patch" and any(
            schema["function"]["name"] == "apply_patch" for schema in tool_schemas
        )
        llm_with_tools = (
            self.llm.bind_tools(tool_schemas, tool_choice="apply_patch")
            if forced_patch
            else self.llm.bind_tools(tool_schemas)
            if tool_schemas
            else self.llm
        )
        max_output = output_allowance(state, phase)
        configured_output = getattr(self.llm, "max_output_tokens", None)
        if isinstance(configured_output, int) and configured_output > 0:
            max_output = min(max_output, configured_output)

        # Call with retry logic
        start = time.time()
        # Installed google-genai retry options count TOTAL attempts. A single
        # attempt prevents retrying INVALID_ARGUMENT/HTTP 400 (and any other error).
        state["llm_call_count"] = state.get("llm_call_count", 0) + 1
        response = llm_with_tools.invoke(
            messages, http_options={"retry_options": {"attempts": 1}}, max_output_tokens=max_output
        )
        if not isinstance(response, AIMessage):
            raise TypeError("Gemini must return an AIMessage")
        validate_history([*history, response], complete=False)
        state["messages"] = [*history, response]
        state["message_phase"] = phase
        duration_ms = int((time.time() - start) * 1000)

        # Track token usage
        token_usage = {}
        if hasattr(response, "usage_metadata") and response.usage_metadata:
            token_usage = {
                "input_tokens": response.usage_metadata.get("input_tokens", 0),
                "output_tokens": response.usage_metadata.get("output_tokens", 0),
                "total_tokens": response.usage_metadata.get("total_tokens", 0),
            }

        # Parse response
        result: dict[str, Any] = {
            "content": response.content
            if isinstance(response.content, str)
            else "\n".join(
                x.get("text", "") if isinstance(x, dict) else str(x) for x in response.content
            ),
            "message": response,
            "tool_calls": [],
            "token_usage": token_usage,
            "duration_ms": duration_ms,
        }

        if hasattr(response, "tool_calls") and response.tool_calls:
            for tc in response.tool_calls:
                result["tool_calls"].append(
                    {
                        "name": tc["name"],
                        "args": tc["args"],
                        "id": tc["id"],
                    }
                )

        return result


# Singleton instance
_gemini_client: GeminiClient | None = None


def get_gemini_client() -> GeminiClient:
    # Module owns a single lazily initialized service instance.
    global _gemini_client  # noqa: PLW0603
    if _gemini_client is None:
        _gemini_client = GeminiClient(AgentConfig())
    return _gemini_client
