"""Pinned benchmark selection and failure evidence through production controllers."""

import hashlib
import json
import subprocess
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.benchmarks import bugsinpy
from app.benchmarks.bugsinpy import BugsInPyAdapter
from app.domain.schemas import TestResult
from app.sandbox import runner as sandbox
from app.sandbox.runner import SandboxCommandTimeoutError, SandboxRunner
from app.sandbox.validation import validate_pytest_targets

TARGET = "test/test_InfoExtractor.py::TestInfoExtractor::test_parse_mpd_formats"


@pytest.mark.parametrize("matching_hash", [True, False])
def test_development_uses_calibrated_upstream_tests_without_fixed_source(
    monkeypatch, tmp_path, matching_hash
):
    source, upstream = tmp_path / "source", tmp_path / "fixed"
    for root in (source, upstream):
        (root / "test").mkdir(parents=True)
    relative = "test/test_bug.py"
    original = b"def test_bug(): assert buggy() == 7\n"
    (upstream / relative).write_bytes(original)
    (upstream / "implementation.py").write_text("REFERENCE IMPLEMENTATION")
    (source / relative).write_text("Old test without reproducer")
    (source / "implementation.py").write_text("BUGGY IMPLEMENTATION")
    task = {
        "repo_url": "https://github.com/owner/repo",
        "fixed_sha": "b" * 40,
        "independent_test_files": [relative],
    }
    adapter = BugsInPyAdapter()
    monkeypatch.setattr(adapter, "metadata", lambda _: task)
    report = tmp_path / "calibration.json"
    digest = hashlib.sha256(original).hexdigest()
    report.write_text(
        json.dumps({"independent_test_hashes": {relative: digest if matching_hash else "stale"}})
    )
    monkeypatch.setattr(adapter, "calibration_path", lambda _: report)
    cleanups, git_calls = [], []

    class Manager:
        def __init__(self, _):
            pass

        def prepare_workspace(self, repo, ref):
            assert ref == "b" * 40
            return upstream

        def cleanup(self):
            cleanups.append(True)

    def git(argv, **kwargs):
        assert kwargs["cwd"] == source and kwargs["check"]
        git_calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout=(relative + "\n").encode())

    monkeypatch.setattr(bugsinpy, "RepositoryManager", Manager)
    monkeypatch.setattr(bugsinpy.subprocess, "run", git)
    if matching_hash:
        assert adapter.provision_development_tests("example:1", source) == {relative: digest}
        assert [call[3] for call in git_calls] == ["add", "diff", "commit"]
    else:
        with pytest.raises(ValueError, match="differs from successful calibration"):
            adapter.provision_development_tests("example:1", source)
        assert not git_calls
    assert (source / relative).read_bytes() == original
    assert (source / "implementation.py").read_text() == "BUGGY IMPLEMENTATION"
    assert cleanups == [True]


@pytest.mark.parametrize(
    "target",
    [
        "--collect-only",
        "../test_x.py",
        "/test_x.py",
        "test/test_x.py::test_a;rm",
        "test/test_x.py::-k",
        "test/test_x.py::",
        "C:/test_x.py",
        "test\\test_x.py",
        "module.py",
        ".git/test_x.py",
        "test/test_x.py::test_a[case]",
    ],
)
def test_untrusted_selectors_cannot_supply_flags_or_escapes(target):
    with pytest.raises(ValueError):
        validate_pytest_targets([target])


def test_manifest_uses_the_pinned_bugsinpy_selector():
    adapter = BugsInPyAdapter()
    task = adapter.metadata("youtube-dl:2")
    assert adapter.test_targets(task) == (TARGET,)
    assert adapter.test_targets(task, development=True) == ("test/test_InfoExtractor.py",)
    assert "11c5f1eea954a42132cfd06bf257766a7963e0fd" in task["test_selection_source"]


def test_configured_test_scope_does_not_collect_entire_repository(tmp_path, monkeypatch):
    calls = []
    xml = b'<testsuites><testsuite tests="1" failures="0" errors="0" skipped="0"/></testsuites>'

    from app.sandbox import reports
    from tests.integration.report_helpers import archive_client

    monkeypatch.setattr(reports.docker, "from_env", lambda **kwargs: archive_client(xml))

    class Container:
        id = "unit-container"

        def exec_run(self, argv, **kwargs):
            calls.append(argv)
            return SimpleNamespace(exit_code=0, output=b"1 passed")

    runner = SandboxRunner.__new__(SandboxRunner)
    runner.container = Container()
    runner.workspace_path = tmp_path
    runner.frozen_tests = {}
    runner.test_targets = (TARGET,)
    result = runner.run_tests()
    assert result.meaningful_pass and result.targets == [TARGET]
    assert TARGET in calls[0] and "." not in calls[0]
    assert "addopts=" in calls[0]
    assert "--showlocals" in calls[0]
    with pytest.raises(ValueError):
        runner.run_tests("test/test_download.py")


def test_unsafe_scope_is_rejected_before_docker_connection(monkeypatch, tmp_path):
    def forbidden(**kwargs):
        pytest.fail("Invalid configuration must be rejected before Docker I/O")

    monkeypatch.setattr(sandbox.docker, "from_env", forbidden)
    with pytest.raises(ValueError):
        SandboxRunner(uuid4(), tmp_path, test_targets=("--override-ini",))


def test_timeout_keeps_command_and_partial_output(monkeypatch):
    class Timer:
        def __init__(self, seconds, callback):
            self.callback = callback

        def start(self):
            self.callback()

        def cancel(self):
            pass

    class Container:
        killed = False

        def kill(self):
            self.killed = True

        def exec_run(self, argv, **kwargs):
            return SimpleNamespace(exit_code=137, output=b"collecting tests\nlast selected test")

    monkeypatch.setattr(sandbox.threading, "Timer", Timer)
    runner = SandboxRunner.__new__(SandboxRunner)
    runner.container = Container()
    with pytest.raises(SandboxCommandTimeoutError) as caught:
        runner._exec(["python", "-m", "pytest", TARGET], timeout=7)
    assert caught.value.timeout_seconds == 7 and TARGET in caught.value.command
    assert "last selected test" in caught.value.output_tail
    assert runner.container.killed


def configure_calibration(monkeypatch, tmp_path, outcomes, images=None):
    task = {
        "task_id": "example:1",
        "repo_url": "https://github.com/owner/repo",
        "buggy_sha": "a" * 40,
        "fixed_sha": "b" * 40,
        "test_targets": ["test/test_bug.py::TestBug::test_case"],
        "independent_test_files": ["test/test_bug.py"],
        "ready": False,
    }
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"dataset_revision": "c" * 40, "tasks": [task]}))
    adapter = BugsInPyAdapter(path)
    report_path = tmp_path / "calibration.json"
    monkeypatch.setattr(adapter, "calibration_path", lambda _: report_path)
    cleanups, observed = [], []

    def workspace(task, ref):
        manager = SimpleNamespace(cleanup=lambda: cleanups.append("workspace"))
        return manager, tmp_path, {"test/test_bug.py": "unchanged-test-hash"}

    monkeypatch.setattr(adapter, "_independent_workspace", workspace)

    class Runner:
        def __init__(self, job, path, test_targets=None):
            self.index = len(observed)
            observed.append(test_targets)
            image = (images or ["same-image", "same-image"])[self.index]
            self.client = SimpleNamespace(
                images=SimpleNamespace(get=lambda _: SimpleNamespace(id=image))
            )

        def start(self):
            return True

        def stop(self):
            cleanups.append("container")

        def _exec(self, argv, **kwargs):
            return 0, "Python 3.11.18"

        def run_tests(self):
            value = outcomes[self.index]
            if isinstance(value, Exception):
                raise value
            return value

    monkeypatch.setattr(bugsinpy, "SandboxRunner", Runner)
    return adapter, report_path, observed, cleanups


def result(passed=False, errors=0):
    return TestResult(
        exit_code=2 if errors else 0 if passed else 1,
        duration_ms=10,
        targets=["test/test_bug.py::TestBug::test_case"],
        passed=int(passed),
        failed=0 if passed or errors else 1,
        errors=errors,
        skipped=0,
        meaningful_pass=passed and not errors,
    )


def test_calibration_runs_both_snapshots_with_identical_pinned_scope(monkeypatch, tmp_path):
    adapter, path, observed, cleanups = configure_calibration(
        monkeypatch, tmp_path, [result(), result(passed=True)]
    )
    report = adapter.calibrate("example:1")
    assert report["status"] == "passed" and report["buggy_failed"] and report["fixed_passed"]
    assert observed == [("test/test_bug.py::TestBug::test_case",)] * 2
    assert report["image_id"] == "same-image"
    assert cleanups.count("container") == 2 and cleanups.count("workspace") == 2
    assert json.loads(path.read_text())["runs"][1]["result"]["meaningful_pass"]
    assert adapter.metadata("example:1")["ready"] is False


def test_calibration_timeout_persists_stage_without_success(monkeypatch, tmp_path):
    error = SandboxCommandTimeoutError(["python", "-m", "pytest", TARGET], 120, "partial log")
    adapter, path, observed, cleanups = configure_calibration(monkeypatch, tmp_path, [error])
    report = adapter.calibrate("example:1")
    assert (
        report["status"] == "failed" and not report["buggy_failed"] and not report["fixed_passed"]
    )
    run = json.loads(path.read_text())["runs"][0]
    assert run["stage"] == "execute_selected_tests" and run["status"] == "timed_out"
    assert run["timeout_seconds"] == 120 and run["output_tail"] == "partial log"
    assert len(observed) == 1 and len(cleanups) == 2


@pytest.mark.parametrize(
    "outcomes,images",
    [
        ([result(passed=True), result(passed=True)], None),
        ([result(), result(errors=1)], None),
        ([result(), result(passed=True)], ["image-one", "image-two"]),
    ],
)
def test_calibration_rejects_nonreproduction_errors_or_image_drift(
    monkeypatch, tmp_path, outcomes, images
):
    adapter, path, _observed, _cleanups = configure_calibration(
        monkeypatch, tmp_path, outcomes, images
    )
    report = adapter.calibrate("example:1")
    assert report["status"] == "failed"
    assert json.loads(path.read_text())["status"] == "failed"
