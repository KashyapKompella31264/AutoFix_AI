"""Tool function definitions for the agent (reference - actual execution in sandbox)."""

from typing import Any

from pydantic import BaseModel


class ListFilesResult(BaseModel):
    files: list[str]
    directories: list[str]
    truncated: bool = False


class ReadFileResult(BaseModel):
    path: str
    content: str
    start_line: int
    end_line: int
    total_lines: int
    truncated: bool = False
    next_line: int | None = None


class SearchCodeResult(BaseModel):
    matches: list[dict[str, Any]]
    truncated: bool


class SymbolInfo(BaseModel):
    name: str
    kind: str  # function, class, method
    start_line: int
    end_line: int
    qualified_name: str = ""


class GetFileSymbolsResult(BaseModel):
    path: str
    symbols: list[SymbolInfo]
    total: int = 0
    truncated: bool = False
    next_offset: int | None = None


class GetFunctionResult(BaseModel):
    path: str
    symbol: str
    source: str
    start_line: int
    end_line: int
    symbol_end_line: int | None = None
    truncated: bool = False


class FindReferencesResult(BaseModel):
    symbol: str
    references: list[dict[str, Any]]
    truncated: bool = False


class CreateRegressionTestResult(BaseModel):
    test_name: str
    path: str


class ListTestsResult(BaseModel):
    tests: list[str]


class RunTestsResult(BaseModel):
    exit_code: int
    duration_ms: int
    targets: list[str]
    passed: int
    failed: int
    errors: int
    skipped: int
    failure_snippets: list[str]
    meaningful_pass: bool


class ApplyPatchResult(BaseModel):
    ok: bool
    error_code: str | None = None
    message: str = ""


# Tool schemas for Gemini function calling
TOOL_SCHEMAS = {
    "list_files": {
        "name": "list_files",
        "description": "List files in a directory",
        "parameters": {
            "type": "object",
            "properties": {
                "directory": {
                    "type": "string",
                    "description": "Directory path relative to workspace",
                },
                "depth": {"type": "integer", "default": 2, "description": "Max recursion depth"},
            },
            "required": ["directory"],
        },
    },
    "read_file": {
        "name": "read_file",
        "description": "Read a file with optional line range",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path relative to workspace"},
                "start_line": {"type": "integer", "description": "Start line (1-indexed)"},
                "end_line": {"type": "integer", "description": "End line (inclusive)"},
            },
            "required": ["path"],
        },
    },
    "search_code": {
        "name": "search_code",
        "description": "Search code with ripgrep",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query (fixed string by default)",
                },
                "file_pattern": {"type": "string", "description": "Glob pattern for files"},
            },
            "required": ["query"],
        },
    },
    "get_file_symbols": {
        "name": "get_file_symbols",
        "description": "Tree-sitter symbols, 30 per page; filter by prefix or follow next_offset",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Python file path"},
                "prefix": {"type": "string", "description": "Optional symbol name prefix"},
                "offset": {"type": "integer", "description": "Page offset; default 0"},
            },
            "required": ["path"],
        },
    },
    "get_function": {
        "name": "get_function",
        "description": "Get a specific function/class source code",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Python file path"},
                "symbol": {"type": "string", "description": "Name or qualified Class.method"},
            },
            "required": ["path", "symbol"],
        },
    },
    "find_references": {
        "name": "find_references",
        "description": "Find references to a symbol",
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Symbol name to search for"},
            },
            "required": ["symbol"],
        },
    },
    "create_regression_test": {
        "name": "create_regression_test",
        "description": "Create a new regression test file",
        "parameters": {
            "type": "object",
            "properties": {
                "test_name": {"type": "string", "description": "Test file name"},
                "source": {"type": "string", "description": "Test source code"},
            },
            "required": ["test_name", "source"],
        },
    },
    "list_tests": {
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
    "run_tests": {
        "name": "run_tests",
        "description": "Run tests in the sandbox",
        "parameters": {
            "type": "object",
            "properties": {
                "target_id": {"type": "string", "description": "Test target identifier"},
            },
            "required": ["target_id"],
        },
    },
    "apply_patch": {
        "name": "apply_patch",
        "description": "Submit a candidate patch",
        "parameters": {
            "type": "object",
            "properties": {
                "unified_diff": {"type": "string", "description": "Unified diff format patch"},
                "rationale": {"type": "string", "description": "One-sentence explanation"},
            },
            "required": ["unified_diff", "rationale"],
        },
    },
}
