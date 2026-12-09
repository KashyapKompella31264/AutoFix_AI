"""Regression coverage for credential loading and truthful readiness checks."""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.api import health
from app.config import MLflowConfig
from app.main import app
from app.observability import mlflow_client
from app.sandbox import health as docker_health


def test_canonical_aliases_override_prefix(monkeypatch):
    monkeypatch.setenv("DATABRICKS_HOST", "https://canonical.example.com")
    monkeypatch.setenv("DATABRICKS_TOKEN", "canonical-token")
    monkeypatch.setenv("MLFLOW_DATABRICKS_HOST", "https://wrong.example.com")
    monkeypatch.setenv("MLFLOW_DATABRICKS_TOKEN", "wrong-token")
    settings = MLflowConfig()
    assert settings.databricks_host == "https://canonical.example.com"
    assert settings.databricks_token == "canonical-token"
    assert "canonical-token" not in repr(settings)
    settings.configure_environment()
    assert os.environ["DATABRICKS_HOST"] == settings.databricks_host
    assert os.environ["DATABRICKS_TOKEN"] == settings.databricks_token


def test_root_dotenv_loads_nested_settings_from_unrelated_cwd(tmp_path):
    from app import config as module

    root = tmp_path / "project"
    target = root / "backend" / "app" / "config.py"
    target.parent.mkdir(parents=True)
    shutil.copyfile(module.__file__, target)
    (root / ".env").write_text(
        "DATABRICKS_HOST=https://root.example.com\nDATABRICKS_TOKEN=root-test-token\n"
        "MLFLOW_EXPERIMENT_ID=123\nMLFLOW_ENABLED=true\n",
        encoding="utf-8",
    )
    # A backend .env must never redirect root discovery.
    (root / "backend" / ".env").write_text("DATABRICKS_HOST=https://wrong.example.com\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MLFLOW_", "DATABRICKS_"))}
    code = (
        "import runpy; d=runpy.run_path(" + repr(str(target)) + "); "
        "c=d['config']; assert c.mlflow.databricks_host=='https://root.example.com'; "
        "assert c.mlflow.databricks_token=='root-test-token'; "
        "assert c.mlflow.experiment_id=='123'; "
        "import os; assert os.environ['DATABRICKS_TOKEN']=='root-test-token'"
    )
    subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env, check=True, timeout=30)
    # Explicit process credentials retain precedence over the file.
    env["DATABRICKS_HOST"] = "https://process.example.com"
    code = code.replace("=='https://root.example.com'", "=='https://process.example.com'")
    subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env, check=True, timeout=30)


def test_disabled_tracker_never_constructs_client(monkeypatch):
    settings = MLflowConfig(enabled=False)
    monkeypatch.setattr(mlflow_client.config, "mlflow", settings)
    factory = MagicMock()
    monkeypatch.setattr(mlflow_client, "MlflowClient", factory)
    assert not mlflow_client.MLflowTracker().initialize()
    factory.assert_not_called()


def test_tracker_auth_failure_is_redacted(monkeypatch):
    settings = MLflowConfig(
        databricks_host="https://test.example.com",
        databricks_token="secret-test",
        experiment_id="123",
    )
    monkeypatch.setattr(mlflow_client.config, "mlflow", settings)
    monkeypatch.setenv("DATABRICKS_TOKEN", "secret-test")
    client = MagicMock()
    client.get_experiment.side_effect = RuntimeError("403 secret-test")
    monkeypatch.setattr(mlflow_client, "MlflowClient", MagicMock(return_value=client))
    tracker = mlflow_client.MLflowTracker()
    assert not tracker.initialize()
    assert "403" in tracker.last_error
    assert "secret-test" not in tracker.last_error


@pytest.mark.parametrize("sdk_access", [True, False])
def test_docker_checks_require_both_cli_and_sdk(monkeypatch, sdk_access):
    monkeypatch.setattr(
        docker_health.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=0, stdout="linux\n", stderr=""),
    )
    client = MagicMock()
    client.ping.return_value = True
    client.info.return_value = {"OSType": "linux"}
    client.images.get.return_value.attrs = {"Os": "linux"}
    if sdk_access:
        monkeypatch.setattr(docker_health.docker, "from_env", lambda **kw: client)
    else:

        def denied(**kw):
            raise PermissionError("Access is denied")

        monkeypatch.setattr(docker_health.docker, "from_env", denied)
    checks = docker_health.check_docker()
    assert checks["docker"]["ok"] is sdk_access
    assert checks["sandbox_image"]["ok"] is sdk_access
    if not sdk_access:
        assert checks["sandbox_image"]["status"] == "Engine unavailable"
        assert "Access is denied" in checks["docker"]["sdk"]


def test_missing_image_is_distinct_from_engine_failure(monkeypatch):
    def run(argv, **kwargs):
        return SimpleNamespace(
            returncode=0 if argv[1] == "version" else 1, stdout="linux\n", stderr=""
        )

    monkeypatch.setattr(docker_health.subprocess, "run", run)
    client = MagicMock()
    client.ping.return_value = True
    client.info.return_value = {"OSType": "linux"}
    client.images.get.side_effect = docker_health.docker.errors.ImageNotFound("missing")
    monkeypatch.setattr(docker_health.docker, "from_env", lambda **kw: client)
    checks = docker_health.check_docker()
    assert checks["docker"]["ok"]
    assert not checks["sandbox_image"]["ok"]
    assert checks["sandbox_image"]["status"] == "Missing or incompatible image"


@pytest.mark.parametrize(
    "enabled,connected,status",
    [(False, False, "Disabled"), (True, False, "Connection failed"), (True, True, "Connected")],
)
def test_health_endpoint_reports_actual_connection(monkeypatch, enabled, connected, status):
    settings = MLflowConfig(
        enabled=enabled,
        databricks_host="https://test.example.com",
        databricks_token="never-return-this",
        experiment_id="123",
    )
    monkeypatch.setattr(health.config, "mlflow", settings)
    monkeypatch.setattr(
        health,
        "check_docker",
        lambda: {
            "docker": {"ok": False, "status": "Unavailable", "sdk": "Access is denied"},
            "sandbox_image": {"ok": False, "status": "Engine unavailable"},
        },
    )
    monkeypatch.setattr(
        health,
        "MLflowTracker",
        lambda: SimpleNamespace(
            initialize=lambda: connected, last_error="403" if enabled and not connected else None
        ),
    )
    monkeypatch.setattr(
        health.subprocess, "run", MagicMock(return_value=SimpleNamespace(returncode=0))
    )
    response = TestClient(app).get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["mlflow"] is connected
    assert data["details"]["mlflow"]["status"] == status
    assert not data["docker"]
    assert not data["sandbox_image"]
    assert "never-return-this" not in response.text


@pytest.mark.parametrize("timeout", [False, True])
def test_smoke_failure_cannot_report_all_passed(monkeypatch, timeout, capsys):
    import importlib.util

    script = Path(__file__).resolve().parents[2] / "scripts" / "test_mlflow.py"
    spec = importlib.util.spec_from_file_location("mlflow_smoke_regression", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(sys, "argv", [str(script)])
    client = MagicMock()
    client.create_run.return_value.info.run_id = "synthetic-run"
    client.get_run.return_value.data.metrics = {"test_success": 1}
    client.get_run.return_value.data.params = {"smoke_test": "true"}
    monkeypatch.setattr(
        module, "MLflowTracker", lambda: SimpleNamespace(initialize=lambda: True, client=client)
    )
    artifact = MagicMock()
    monkeypatch.setattr(module, "verify_artifact", artifact)

    def child(*args, **kwargs):
        assert kwargs["timeout"] == 60
        if timeout:
            raise subprocess.TimeoutExpired(args[0], 60)
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(module.subprocess, "run", child)
    assert module.main() == 1
    artifact.assert_called_once_with(client, "synthetic-run")
    client.set_terminated.assert_called_once_with("synthetic-run", status="FAILED")
    output = capsys.readouterr().out
    assert "traces=FAIL" in output
    assert "artifacts=PASS" in output
    assert "All checks passed" not in output
