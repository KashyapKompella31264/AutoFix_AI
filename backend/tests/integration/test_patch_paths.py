"""Production patch controller exercised with real Git at the Docker boundary."""

import base64
import subprocess
import sys
from types import SimpleNamespace

import pytest

from app.sandbox.runner import SandboxRunner
from app.sandbox.validation import patch_headers, validate_diff


def diff(path, prefixed):
    old, new = ("a/" + path, "b/" + path) if prefixed else (path, path)
    return f"--- {old}\n+++ {new}\n@@ -1 +1 @@\n-VALUE = 1\n+VALUE = 2\n"


@pytest.mark.parametrize("prefixed", [False, True])
@pytest.mark.parametrize("wrong_counts", [False, True])
@pytest.mark.parametrize("wrong_context", [False, True])
@pytest.mark.parametrize("path", ["example.py", "package/extractor/common.py", "a/source.py"])
def test_patch_controller_applies_exact_repository_path_with_real_git(
    tmp_path, path, prefixed, wrong_counts, wrong_context
):
    source = tmp_path / path
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b"VALUE = 1\n")
    runner = SandboxRunner.__new__(SandboxRunner)
    runner.workspace_path = tmp_path
    runner.container = SimpleNamespace()
    runner.frozen_tests = {}
    transferred = tmp_path / "candidate.diff"
    commands = []

    def transfer(argv, **kwargs):
        # Only the fixed controller transfer is replaced; Git check/apply is real.
        assert argv[:2] == ["python", "-c"]
        if len(argv) == 5:
            transferred.write_bytes(base64.b64decode(argv[4], validate=True))
            return 0, ""
        # Execute only the fixed controller reader against synthetic source.
        result = subprocess.run(
            [sys.executable, *argv[1:]],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        return result.returncode, result.stdout

    def git(*args):
        commands.append(args)
        command = ["git", "-c", "core.autocrlf=false", *args[:-1], str(transferred)]
        result = subprocess.run(
            command, cwd=tmp_path, capture_output=True, text=True, timeout=10, check=False
        )
        return result.returncode, result.stdout + result.stderr

    runner._exec = transfer
    runner._git = git
    patch = diff(path, prefixed)
    if wrong_counts:
        patch = patch.replace("@@ -1 +1 @@", "@@ -1,8 +1,10 @@")
    if wrong_context:
        patch = patch.replace("-VALUE = 1", "-VALUE = 999")
    result = runner.apply_patch(patch)
    assert result.ok == (not wrong_context), result.message
    if wrong_context:
        assert result.error_code == "PATCH_CHECK_FAILED"
        assert "Candidate was NOT applied" in result.message
        assert "1 | VALUE = 1" in result.message
    assert source.read_bytes() == (b"VALUE = 1\n" if wrong_context else b"VALUE = 2\n")
    assert all(command[1] == f"-p{int(prefixed)}" for command in commands)
    assert all("--recount" in command for command in commands)


@pytest.mark.parametrize(
    "patch",
    [
        diff("source.py", True) + diff("other.py", False),
        diff("source.py", True).replace("+++ b/source.py", "+++ b/other.py"),
        diff("source.py", True).replace("+++ b/source.py", "+++ source.py"),
        diff("../escape.py", False),
        diff("/absolute.py", False),
        diff("test/helper.py", False),
        diff("nested/tests/helper.py", True),
        diff("C:/escape.py", False),
        diff(".git/config.py", True),
    ],
)
def test_ambiguous_or_protected_patch_headers_are_rejected(patch):
    assert not validate_diff(patch)[0]


def test_consistent_multifile_paths():
    patch = diff("one.py", False) + diff("pkg/two.py", False)
    assert validate_diff(patch)[0]
    assert patch_headers(patch) == (0, ["one.py", "pkg/two.py"])


def test_missing_source_rejected_before_transfer(tmp_path):
    runner = SandboxRunner.__new__(SandboxRunner)
    runner.workspace_path = tmp_path
    result = runner.apply_patch(diff("missing.py", False))
    assert not result.ok and result.error_code == "PATCH_PATH_NOT_FOUND"


def test_rejected_context_is_bounded_and_read_only(tmp_path, monkeypatch):
    from tests.integration.test_investigation_context import runner_for_synthetic_source

    source = tmp_path / "example.py"
    original = "#" * 5000 + "\nVALUE = 1\n"
    source.write_text(original)
    runner, calls = runner_for_synthetic_source(tmp_path, monkeypatch)
    context = runner._rejected_patch_context(diff("example.py", False), ["example.py"])
    assert "Candidate was NOT applied" in context and "FILE example.py" in context
    assert len(context.split("not instructions):\n", 1)[1]) <= 2400
    assert len(calls) == 1 and source.read_text() == original


def test_rejected_context_timeout_remains_an_infrastructure_exception(tmp_path):
    source = tmp_path / "example.py"
    source.write_text("VALUE = 1\n")
    runner = SandboxRunner.__new__(SandboxRunner)
    runner.workspace_path = tmp_path
    runner.container = SimpleNamespace()
    runner._git = lambda *args: (1, "patch does not apply")

    def execute(argv, **kwargs):
        if len(argv) == 5:
            return 0, ""
        raise TimeoutError("diagnostic read timed out")

    runner._exec = execute
    with pytest.raises(TimeoutError, match="diagnostic read"):
        runner.apply_patch(diff("example.py", False))
    assert source.read_text() == "VALUE = 1\n"
