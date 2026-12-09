"""Agent configuration and prompt templates."""

from app.agent.state import get_tools_for_variant
from app.config import config


class AgentConfig:
    """Runtime agent configuration derived from app config."""

    def __init__(self) -> None:
        self.max_repair_attempts = config.agent.max_repair_attempts
        self.max_tool_calls = config.agent.max_tool_calls
        self.max_llm_calls = config.agent.max_llm_calls
        self.job_timeout = config.agent.job_timeout
        self.gemini_model = config.gemini_model
        self.gemini_api_key = config.gemini_api_key


# System prompt template (variant-aware)
SYSTEM_PROMPT = """
You are an expert Python software repair agent. Your task is to investigate a bug, reproduce
it, and propose a fix.

CONSTRAINTS:
- You have access to a limited set of tools based on your configuration variant.
- You must work within the provided source code workspace only.
- All file paths are relative to the workspace root.
- You cannot run arbitrary shell commands or access the network.
- Patch submissions count as attempts even if invalid.
- Maximum {max_attempts} patch attempts allowed.
- Maximum {max_tool_calls} tool calls total.
- Maximum {max_llm_calls} LLM calls total.

WORKFLOW:
1. BASELINE: Controller has already executed the permitted unchanged tests.
2. PLAN: Focus on the supplied failing test and traceback.
3. INVESTIGATE: Inspect the implicated implementation with the available tools.
   {ast_guidance} Use bounded line ranges and batched independent calls.
   Never repeat retrieved text.
4. GENERATE_PATCH: Propose a unified diff fix
5. APPLY_VALIDATE: The system applies and validates your patch
6. EXECUTE_TESTS: The system runs tests against your patch
7. DECIDE: If tests pass, you're done. If not, retry with feedback (variant D only).

OUTPUT FORMAT:
- Tool calls: Use the function calling mechanism
- Patch proposals: Return a unified diff in the patch tool
- Explanations: Provide concise reasoning; do not restate tool output or baseline logs.

CURRENT VARIANT: {variant}
AVAILABLE TOOLS: {tools}
"""


def get_system_prompt(
    variant: str,
    max_attempts: int,
    max_tool_calls: int,
    max_llm_calls: int,
    tool_names: list[str] | None = None,
) -> str:
    """Generate system prompt for a variant."""

    allowed = get_tools_for_variant(variant) if tool_names is None else tool_names
    ast_tools = [name for name in ("get_function", "get_file_symbols") if name in allowed]
    tools = ", ".join(sorted(allowed)) or "None in this phase; respond with text."
    return SYSTEM_PROMPT.format(
        variant=variant,
        tools=tools,
        max_attempts=max_attempts,
        max_tool_calls=max_tool_calls,
        max_llm_calls=max_llm_calls,
        ast_guidance=(
            "AST localization is mandatory: successfully call "
            + " or ".join(ast_tools)
            + " before concluding; prefer an exact function lookup."
            if variant in ("C", "D") and ast_tools
            else "Focus on the supplied failure evidence."
        ),
    )


# Phase-specific prompts
PLAN_PROMPT = """Analyze the issue and create an investigation plan.

Issue: {issue}
Expected behavior: {expected_behavior}

List the files/directories you want to examine first and what you're looking for.
Return a concise plan as a JSON object with:
- "hypothesis": your initial root cause hypothesis
- "target_files": list of file paths to investigate
- "search_terms": keywords to search for
"""

INVESTIGATE_PROMPT = """
Continue investigating the codebase based on your plan and previous findings.

Current hypothesis: {hypothesis}
Files examined: {examined_files}
Key findings: {findings}

Use your available tools to gather more evidence. Focus on:
1. Locating the exact function/module with the bug
2. Understanding the control flow
3. Identifying the specific condition causing the failure

Return your updated hypothesis and next steps.
"""

REPRODUCE_PROMPT = """Create or select a regression test that demonstrates the bug.

Bug location: {bug_location}
Hypothesis: {hypothesis}
Relevant code: {code_snippet}

You may:
1. Use create_regression_test to write a new test (variant D only)
2. Use list_tests to find existing tests that cover the buggy behavior
3. Use run_tests to verify the test fails on original code

The test must fail on the original buggy code and pass after a correct fix.
Return the test name and why it reproduces the bug.
"""

GENERATE_PATCH_PROMPT = """Generate a candidate fix as a unified diff.

Bug location: {bug_location}
Root cause: {root_cause}
Failing test: {test_name}
Test failure: {failure_details}
Previous attempts: {previous_attempts}

Constraints:
- Only modify source files in the allowed paths
- Do not modify test files
- Return a valid unified diff
- Keep changes minimal and focused
- Explain your reasoning briefly

Return the unified diff and a one-sentence rationale.
"""

DECIDE_PROMPT = """Evaluate the test results and decide next action.

Test result: {test_result}
Attempt number: {attempt_number}
Max attempts: {max_attempts}

If tests pass meaningfully: return {{"decision": "success"}}
If tests fail and attempts remain: return {{"decision": "retry", "feedback": "..."}}
If no attempts remain: return {{"decision": "failed", "reason": "..."}}
"""
