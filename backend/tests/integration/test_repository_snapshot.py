"""A real Git index must retain original tracked files also named by .gitignore."""

import subprocess
from pathlib import Path
from uuid import uuid4

from app.repository import manager as repository
from app.repository.manager import RepositoryManager, git_environment
from app.sandbox.runner import SandboxRunner


def test_snapshot_and_cleanup_keep_original_ignored_files(monkeypatch, tmp_path):
    native_run = subprocess.run

    def git_boundary(argv, **kwargs):
        if argv[:2] == ["git", "clone"]:
            staging = Path(argv[-1])
            staging.mkdir(parents=True)
            (staging / ".gitignore").write_text("ignored.py\n")
            (staging / "ignored.py").write_text("ORIGINAL = True\n")
            (staging / "module.py").write_text("VALUE = 1\n")
            return subprocess.CompletedProcess(argv, 0)
        if argv[:2] == ["git", "rev-parse"] and Path(kwargs["cwd"]).name == "staging":
            return subprocess.CompletedProcess(argv, 0, stdout="a" * 40)
        return native_run(argv, **kwargs)

    # Only the network clone boundary is synthetic; initialization, indexing,
    # commit and cleanup below use the actual local Git executable.
    monkeypatch.setattr(repository.subprocess, "run", git_boundary)
    manager = RepositoryManager(uuid4())
    source = manager.prepare_workspace("https://github.com/owner/repo")
    assert source.is_relative_to(tmp_path)
    tracked = native_run(
        ["git", "ls-files"],
        cwd=source,
        env=git_environment(),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert "ignored.py" in tracked
    runner = SandboxRunner.__new__(SandboxRunner)
    runner.workspace_path = source
    runner.frozen_tests = {}
    runner.source_baseline = runner._source_hashes()

    def execute(*args):
        assert source.is_relative_to(tmp_path)
        result = native_run(
            ["git", *args],
            cwd=source,
            env=git_environment(),
            capture_output=True,
            text=True,
            check=True,
        )
        return result.returncode, result.stdout

    runner._git = execute
    assert runner.revert_to_base()
    assert (source / "ignored.py").read_text() == "ORIGINAL = True\n"
