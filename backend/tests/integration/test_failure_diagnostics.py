"""Real pytest diagnostics for synthetic data, never host execution of target repositories."""

import copy
import os
import subprocess
import sys
from types import SimpleNamespace

from app.agent.nodes import compact_test_feedback
from app.sandbox import runner as sandbox
from app.sandbox.runner import SandboxRunner


def test_runner_retains_actual_expected_locals_without_changing_tests(tmp_path, monkeypatch):
    test = tmp_path / "test_diagnostic.py"
    original = (
        "def test_values():\n"
        "    actual_values = ['alpha', 'gamma']\n"
        "    expected_values = ['alpha', 'beta', 'gamma']\n"
        "    assert len(actual_values) == len(expected_values)\n"
    )
    test.write_text(original)
    report = tmp_path / "report.xml"
    runner = SandboxRunner.__new__(SandboxRunner)
    runner.workspace_path = tmp_path
    runner.container = SimpleNamespace(id="synthetic-pytest-boundary")
    runner.frozen_tests = {}

    def execute(argv, **kwargs):
        assert "--showlocals" in argv and "--tb=short" in argv
        command = [
            sys.executable,
            *[arg for arg in argv[1:] if not arg.startswith("--junitxml=")],
            "--junitxml=" + str(report),
        ]
        result = subprocess.run(
            command,
            cwd=tmp_path,
            env=dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1"),
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        return result.returncode, result.stdout + result.stderr

    monkeypatch.setattr(runner, "_exec", execute)
    monkeypatch.setattr(sandbox, "read_junit_report", lambda *a, **kw: report.read_bytes())
    result = runner.run_tests()
    assert result.failed == 1 and not result.meaningful_pass
    assert test.read_text() == original
    before = copy.deepcopy(result.model_dump())
    feedback = compact_test_feedback(before)
    text = "\n".join(feedback["failure_snippets"])
    assert "actual_values" in text and "expected_values" in text and "beta" in text
    assert "AssertionError" in text
    assert before == result.model_dump()
    assert len(text) <= 3000
