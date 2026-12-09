"""JUnit retrieval regressions exercise actual retries, tar parsing and run_tests."""

import io
import tarfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from docker.errors import NotFound
from requests.exceptions import ReadTimeout

from app.config import SandboxConfig
from app.sandbox import reports
from app.sandbox.reports import TestReportError as ReportError
from app.sandbox.runner import SandboxRunner
from tests.integration.report_helpers import archive_client

PATH = "/tmp/autofix-" + "a" * 32 + ".xml"
XML = b'<testsuites><testsuite tests="5" failures="0" errors="0" skipped="0"/></testsuites>'


def runner_at(tmp_path):
    runner = SandboxRunner.__new__(SandboxRunner)
    runner.job_id = str(uuid4())
    runner.container = MagicMock(id="unit-container")
    runner.container.exec_run.return_value = SimpleNamespace(exit_code=0, output=b"5 passed")
    runner.workspace_path = tmp_path
    runner.frozen_tests = {}
    runner.job_deadline = time.monotonic() + 600
    return runner


def test_slow_archive_outlives_old_watchdog_without_cat_or_killing_container(monkeypatch, tmp_path):
    timeouts = []

    def factory(**kwargs):
        timeouts.append(kwargs["timeout"])
        client = archive_client(XML)
        original = client.api.get_archive

        def slow(*args, **kwargs):
            # Advance a virtual clock past the old 5-second watchdog.
            clock[0] += 6
            return original(*args, **kwargs)

        client.api.get_archive = slow
        return client

    clock = [1000.0]
    monkeypatch.setattr(reports.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(reports.docker, "from_env", factory)
    runner = runner_at(tmp_path)
    result = runner.run_tests()
    assert result.meaningful_pass and result.passed == 5
    assert 29 <= timeouts[0] <= 30
    assert runner.container.exec_run.call_count == 1
    assert runner.container.exec_run.call_args.args[0][:3] == ["python", "-m", "pytest"]
    runner.container.kill.assert_not_called()


def test_transient_timeout_retrieves_same_report_without_rerunning_pytest(monkeypatch, tmp_path):
    clients = []
    paths = []

    def factory(**kwargs):
        client = archive_client(XML, ReadTimeout("transient") if not clients else None)
        original = client.api.get_archive

        def record(container, path, chunk_size):
            paths.append(path)
            return original(container, path, chunk_size)

        client.api.get_archive = record
        clients.append(client)
        return client

    monkeypatch.setattr(reports.docker, "from_env", factory)
    monkeypatch.setattr(reports.time, "sleep", lambda seconds: None)
    runner = runner_at(tmp_path)
    assert runner.run_tests().meaningful_pass
    assert len(clients) == 2 and paths[0] == paths[1]
    assert runner.container.exec_run.call_count == 1
    runner.container.kill.assert_not_called()


def test_exhausted_retrieval_never_turns_exit_zero_into_success(monkeypatch, tmp_path):
    factory = MagicMock(side_effect=lambda **kwargs: archive_client(XML, ReadTimeout("busy")))
    monkeypatch.setattr(reports.docker, "from_env", factory)
    monkeypatch.setattr(reports.time, "sleep", lambda seconds: None)
    runner = runner_at(tmp_path)
    with pytest.raises(ReportError, match="unverified"):
        runner.run_tests()
    assert factory.call_count == 3 and runner.container.exec_run.call_count == 1
    runner.container.kill.assert_not_called()


def test_missing_report_is_permanent_and_cannot_pass(monkeypatch, tmp_path):
    factory = MagicMock(side_effect=lambda **kwargs: archive_client(XML, NotFound("missing")))
    monkeypatch.setattr(reports.docker, "from_env", factory)
    with pytest.raises(ReportError):
        runner_at(tmp_path).run_tests()
    assert factory.call_count == 1


@pytest.mark.parametrize(
    "xml",
    [
        b"broken",
        b"<html/>",
        b"<testsuites/>",
        b'<testsuite tests="-1"/>',
        b'<testsuite tests="1" failures="2"/>',
        b'<!DOCTYPE testsuite [<!ENTITY x "payload">]><testsuite tests="1"/>',
    ],
)
def test_malformed_or_unsafe_xml_is_not_retried_or_reported_as_success(monkeypatch, tmp_path, xml):
    factory = MagicMock(side_effect=lambda **kwargs: archive_client(xml))
    monkeypatch.setattr(reports.docker, "from_env", factory)
    with pytest.raises(ReportError):
        runner_at(tmp_path).run_tests()
    assert factory.call_count == 1


@pytest.mark.parametrize(
    "name,kind",
    [
        ("../escape.xml", tarfile.REGTYPE),
        ("/tmp/escape.xml", tarfile.REGTYPE),
        ("other.xml", tarfile.REGTYPE),
        (PATH.rsplit("/", 1)[1], tarfile.SYMTYPE),
        (PATH.rsplit("/", 1)[1], tarfile.LNKTYPE),
    ],
)
def test_archive_rejects_paths_and_links_without_extracting(tmp_path, name, kind):
    before = set(tmp_path.rglob("*"))
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        member = tarfile.TarInfo(name)
        member.type = kind
        member.linkname = "/etc/passwd"
        member.size = len(XML) if kind == tarfile.REGTYPE else 0
        tar.addfile(member, io.BytesIO(XML) if member.size else None)
    with pytest.raises(ReportError):
        reports._unpack_report(buf.getvalue(), PATH.rsplit("/", 1)[1])
    assert set(tmp_path.rglob("*")) == before


def test_archive_payload_size_is_bounded(monkeypatch):
    client = SimpleNamespace(
        api=SimpleNamespace(
            get_archive=lambda *a, **k: (iter([b"x" * (reports.MAX_ARCHIVE_BYTES + 1)]), None)
        ),
        close=lambda: None,
    )
    monkeypatch.setattr(reports.docker, "from_env", lambda **kwargs: client)
    with pytest.raises(ReportError, match="bounded size"):
        reports._archive_once("unit", PATH, time.monotonic() + 30)


def test_total_wait_is_bounded_even_if_sdk_does_not_return(monkeypatch):
    release = threading.Event()

    def delayed(*args):
        release.wait(1)
        return XML

    monkeypatch.setattr(reports, "_archive_once", delayed)
    started = time.monotonic()
    try:
        with pytest.raises(ReportError):
            reports.read_junit_report("unit", PATH, timeout=0.04, attempts=3)
        assert time.monotonic() - started < 0.5
    finally:
        release.set()


def test_job_deadline_caps_retrieval_and_prevents_new_sdk_calls(monkeypatch):
    factory = MagicMock()
    monkeypatch.setattr(reports.docker, "from_env", factory)
    with pytest.raises(ReportError):
        reports.read_junit_report("unit", PATH, 30, 3, job_deadline=time.monotonic() - 1)
    factory.assert_not_called()


def test_report_settings_use_explicit_env_aliases(monkeypatch):
    monkeypatch.setenv("REPORT_RETRIEVAL_TIMEOUT_SECONDS", "45")
    monkeypatch.setenv("REPORT_RETRIEVAL_MAX_ATTEMPTS", "2")
    settings = SandboxConfig()
    assert settings.report_retrieval_timeout == 45 and settings.report_retrieval_max_attempts == 2


@pytest.mark.parametrize("terminal_failure", [False, True])
def test_real_graph_retrieval_retry_does_not_regenerate_patch_or_spend_attempt(
    monkeypatch, tmp_path, terminal_failure
):
    from app.agent import nodes
    from app.db.repository import create_job, get_job
    from app.jobs import worker

    runner = runner_at(tmp_path)
    runner.client = MagicMock()
    executions = []
    generations = []
    downloads = []

    def execute(argv, **kwargs):
        executions.append(argv)
        return SimpleNamespace(
            exit_code=1 if len(executions) == 1 else 0, output=b"actual transport boundary"
        )

    runner.container.exec_run.side_effect = execute

    def factory(**kwargs):
        phase = len(executions)
        downloads.append(phase)
        transient = phase == 2 and (terminal_failure or downloads.count(2) == 1)
        xml = XML if phase != 1 else XML.replace(b'failures="0"', b'failures="2"')
        return archive_client(xml, ReadTimeout("transport timeout") if transient else None)

    monkeypatch.setattr(reports.docker, "from_env", factory)
    monkeypatch.setattr(reports.time, "sleep", lambda seconds: None)

    def prepare(state):
        state["_runtime"]["runner"] = runner
        return state

    def investigate(state):
        state.update(investigation_done=True, ast_localized=True, root_cause_summary="unit")
        return state

    def generate(state):
        generations.append(True)
        state.update(
            attempt_count=state["attempt_count"] + 1, patch_ready=True, candidate_diff="unit"
        )
        return state

    def apply(state):
        state["patch_applied"] = True
        state["_runtime"]["attempt_started"] = time.monotonic()
        state["attempts"].append(
            {
                "number": 1,
                "diff_hash": "unit",
                "patch_path": None,
                "tokens": {},
                "status": "applied",
            }
        )
        return state

    monkeypatch.setattr(nodes, "prepare_node", prepare)
    monkeypatch.setattr(nodes, "plan_node", lambda state: state)
    monkeypatch.setattr(nodes, "investigate_node", investigate)
    monkeypatch.setattr(nodes, "generate_patch_node", generate)
    monkeypatch.setattr(nodes, "apply_validate_node", apply)
    monkeypatch.setattr(worker, "RepairTelemetry", lambda job: None)
    monkeypatch.setattr(worker, "finish_telemetry", lambda *a, **kw: {"status": "disabled"})
    job = create_job(
        "live", "builtin:off-by-one", None, "unit", {"fixture_id": "off-by-one", "variant": "D"}
    )
    worker.run_job_worker(job)
    saved = get_job(job)
    assert len(generations) == 1 and saved.result["attempt_count"] == 1
    assert all(argv[:3] == ["python", "-m", "pytest"] for argv in executions)
    if terminal_failure:
        assert saved.status.value == "failed" and saved.outcome.value == "infrastructure_error"
        assert "unverified" in saved.error_code
        assert len(executions) == 2 and downloads.count(2) == 3
        assert saved.result["final_test_result"] is None
    else:
        assert saved.status.value == "finished" and saved.outcome.value == "tests_passed"
        assert len(executions) == 3 and downloads.count(2) == 2
        assert saved.result["final_test_result"]["passed"] == 5


def test_transient_sdk_wrapped_timeout_is_retryable():
    from docker.errors import DockerException

    error = DockerException("API version lookup failed")
    error.__cause__ = ReadTimeout("transport")
    assert reports._transient(error)


def test_tmpfs_archive_limit_uses_bounded_read_only_fallback(monkeypatch, tmp_path):
    reader = MagicMock()
    reader.get_archive.side_effect = NotFound("tmpfs archive unavailable")
    reader.exec_create.return_value = {"Id": "read-only"}
    reader.exec_start.return_value = iter([XML])
    reader.exec_inspect.return_value = {"Running": False, "ExitCode": 0}
    client = SimpleNamespace(api=reader, close=MagicMock())
    monkeypatch.setattr(reports.docker, "from_env", lambda **kwargs: client)
    runner = runner_at(tmp_path)
    assert runner.run_tests().meaningful_pass
    assert runner.container.exec_run.call_count == 1
    kwargs = reader.exec_create.call_args.kwargs
    assert kwargs["user"] == "1000:1000" and kwargs["cmd"][:2] == ["python", "-c"]
    assert "O_NOFOLLOW" in kwargs["cmd"][2] and kwargs["cmd"][3].startswith("/tmp/autofix-")
    client.close.assert_called_once()
    runner.container.kill.assert_not_called()


def test_missing_tmpfs_report_is_not_retried_as_a_new_test(monkeypatch, tmp_path):
    reader = MagicMock()
    reader.get_archive.side_effect = NotFound("tmpfs archive unavailable")
    reader.exec_create.return_value = {"Id": "missing"}
    reader.exec_start.return_value = iter([])
    reader.exec_inspect.return_value = {"Running": False, "ExitCode": 66}
    factory = MagicMock(return_value=SimpleNamespace(api=reader, close=lambda: None))
    monkeypatch.setattr(reports.docker, "from_env", factory)
    runner = runner_at(tmp_path)
    with pytest.raises(ReportError):
        runner.run_tests()
    assert factory.call_count == 1 and runner.container.exec_run.call_count == 1


def test_nested_junit_aggregates_are_not_double_counted():
    xml = (
        b'<testsuites><testsuite tests="2" failures="1">'
        b'<testsuite tests="1" failures="1"/><testsuite tests="1"/>'
        b"</testsuite></testsuites>"
    )
    assert reports.parse_junit(xml) == (2, 1, 0, 0)
