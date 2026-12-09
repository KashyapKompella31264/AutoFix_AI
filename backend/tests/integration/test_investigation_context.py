"""Bounded real parser/tool execution and compact failure evidence, without provider calls."""

import copy
import json
import os
import subprocess
import sys

import pytest

from app.agent.dispatch import compact_repeated_excerpt
from app.agent.nodes import baseline_context
from app.sandbox.runner import SandboxRunner


def runner_for_synthetic_source(tmp_path, monkeypatch):
    runner = SandboxRunner.__new__(SandboxRunner)
    runner.workspace_path = tmp_path
    commands = []

    def execute(argv, **kwargs):
        # Only fixed controller parser/read code against generated test data;
        # the generated source itself is never imported or executed.
        commands.append(argv)
        result = subprocess.run(
            [sys.executable, *argv[1:]], cwd=tmp_path, capture_output=True, timeout=10, check=True
        )
        text = result.stdout.decode()
        assert len(text) < 12000, "Controller must serialize bounded results before transport"
        return result.returncode, text

    monkeypatch.setattr(runner, "_exec", execute)
    return runner, commands


def test_exact_ast_lookup_works_after_hundreds_of_symbols(tmp_path, monkeypatch):
    (tmp_path / "large.py").write_text(
        "\n".join(f"def function_{i}():\n    return {i}\n" for i in range(600))
    )
    runner, commands = runner_for_synthetic_source(tmp_path, monkeypatch)
    result = runner.get_function("large.py", "function_599")
    assert "return 599" in result.source
    assert result.symbol == "function_599" and result.start_line > 1700
    assert not result.truncated and result.end_line == result.symbol_end_line
    assert len(commands) == 2
    assert commands[0][-3:-1] == ["function_599", "exact"]
    with pytest.raises(ValueError, match="missing or ambiguous"):
        runner.get_function("large.py", "absent")


def test_ast_pagination_and_prefix_recover_all_symbols(tmp_path, monkeypatch):
    (tmp_path / "many.py").write_text("\n".join(f"def item_{i}():\n    pass\n" for i in range(75)))
    runner, _ = runner_for_synthetic_source(tmp_path, monkeypatch)
    first = runner.get_file_symbols("many.py")
    assert first.total == 75 and first.truncated and first.next_offset == 30
    second = runner.get_file_symbols("many.py", offset=first.next_offset)
    third = runner.get_file_symbols("many.py", offset=second.next_offset)
    assert len(first.symbols + second.symbols + third.symbols) == 75
    assert not third.truncated and third.next_offset is None
    filtered = runner.get_file_symbols("many.py", prefix="item_74")
    assert [s.name for s in filtered.symbols] == ["item_74"]


def test_qualified_ast_lookup_disambiguates_methods(tmp_path, monkeypatch):
    (tmp_path / "methods.py").write_text(
        "class A:\n    def item(self):\n        return 1\n"
        "class B:\n    def item(self):\n        return 2\n"
    )
    runner, _ = runner_for_synthetic_source(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="ambiguous"):
        runner.get_function("methods.py", "item")
    assert "return 1" in runner.get_function("methods.py", "A.item").source
    assert "return 2" in runner.get_function("methods.py", "methods.B.item").source
    symbols = runner.get_file_symbols("methods.py", prefix="A.")
    assert [s.qualified_name for s in symbols.symbols] == ["A.item"]


def test_changed_source_never_reuses_an_old_excerpt(tmp_path, monkeypatch):
    file = tmp_path / "example.py"
    file.write_text("def example():\n    return 1\n")
    runner, _ = runner_for_synthetic_source(tmp_path, monkeypatch)
    call = {"id": "first", "name": "get_function", "args": {"path": "example.py"}}
    state = {"_runtime": {}}
    first = runner.get_function("example.py", "example").model_dump()
    assert compact_repeated_excerpt(state, call, first) is first
    duplicate = compact_repeated_excerpt(state, {**call, "id": "repeat"}, first)
    assert duplicate["source_ref"]["tool_call_id"] == "first"
    assert "source_ref" not in first  # Existing source/message data was not rewritten.
    file.write_text("def example():\n    return 2\n")
    changed = runner.get_function("example.py", "example").model_dump()
    actual = compact_repeated_excerpt(state, {**call, "id": "changed"}, changed)
    assert "return 2" in actual["source"] and "source_ref" not in actual


def test_source_excerpts_report_true_continuations(tmp_path, monkeypatch):
    (tmp_path / "long.py").write_text(
        "def long_function():\n" + "".join(f"    v_{i} = {i}\n" for i in range(250))
    )
    runner, _ = runner_for_synthetic_source(tmp_path, monkeypatch)
    first = runner.read_file("long.py")
    assert first.end_line == 60 and first.truncated and first.next_line == 61
    following = runner.read_file("long.py", first.next_line, 70)
    assert following.start_line == 61 and following.end_line == 70
    assert not following.truncated and following.next_line is None
    function = runner.get_function("long.py", "long_function")
    assert function.truncated and function.end_line == 200 and function.symbol_end_line == 251


def test_long_lines_are_bounded_without_false_line_metadata(tmp_path, monkeypatch):
    (tmp_path / "wide.py").write_text("".join("#" * 300 + "\n" for _ in range(100)))
    runner, _ = runner_for_synthetic_source(tmp_path, monkeypatch)
    result = runner.read_file("wide.py", 1, 100)
    assert len(result.content) <= 5001
    assert result.end_line == len(result.content.splitlines()) < 100
    assert result.truncated and result.next_line == result.end_line + 1


def test_compact_baseline_preserves_failure_and_full_stored_report():
    output = (
        "\n".join(f"test/test_example.py::test_pass_{i} PASSED" for i in range(100))
        + "\n================ FAILURES ================\n"
        + "___ TestExample.test_failure ___\n"
        + "test/test_example.py:42: in test_failure\n"
        + "E   AssertionError: expected 7, got 6\n"
        + "================ warnings summary ================\nWarning: unrelated"
    )
    baseline = {
        "targets": ["test/test_example.py"],
        "failed": 1,
        "passed": 100,
        "errors": 0,
        "exit_code": 1,
        "failure_snippets": [output],
    }
    original = copy.deepcopy(baseline)
    compact = baseline_context({"baseline_result": baseline})
    assert "AssertionError: expected 7, got 6" in compact
    assert "test/test_example.py:42" in compact
    assert "PASSED" not in compact and "unrelated" not in compact
    assert len(compact) < len(json.dumps(baseline)) / 3
    assert baseline == original


def test_restore_hashes_detect_same_size_same_timestamp_edits(tmp_path):
    source = tmp_path / "module.py"
    source.write_text("VALUE = 1\n")
    metadata = source.stat()
    runner = SandboxRunner.__new__(SandboxRunner)
    runner.workspace_path = tmp_path
    runner.frozen_tests = {}
    runner.base_reference = "original"
    runner.source_baseline = runner._source_hashes()
    source.write_text("VALUE = 2\n")
    os.utime(source, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))
    calls = []

    def git(*args):
        calls.append(args)
        if args[0] == "checkout":
            source.write_text("VALUE = 1\n")
        return 0, ""

    runner._git = git
    assert runner.revert_to_base()
    assert calls == [("checkout", "original", "--", "module.py"), ("clean", "-fdx", "-e", ".git")]


def test_pristine_restore_avoids_full_bind_mount_git_diff(tmp_path):
    (tmp_path / "module.py").write_text("VALUE = 1\n")
    runner = SandboxRunner.__new__(SandboxRunner)
    runner.workspace_path = tmp_path
    runner.frozen_tests = {}
    runner.source_baseline = runner._source_hashes()
    calls = []
    runner._git = lambda *args: (calls.append(args) or 0, "")
    assert runner.revert_to_base()
    assert calls == [("clean", "-fdx", "-e", ".git")]


def test_restore_refuses_changed_tests_before_git_writes(tmp_path):
    test = tmp_path / "test_original.py"
    test.write_text("assert False\n")
    runner = SandboxRunner.__new__(SandboxRunner)
    runner.workspace_path = tmp_path
    runner.frozen_tests = {}
    runner.source_baseline = runner._source_hashes()
    test.write_text("assert True\n")
    runner._git = lambda *args: pytest.fail("Changed tests must not be restored or accepted")
    with pytest.raises(RuntimeError, match="Test modification"):
        runner.revert_to_base()
