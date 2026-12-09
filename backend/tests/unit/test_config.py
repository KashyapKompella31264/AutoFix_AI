"""Unit tests for configuration."""

import os

from app.config import AgentConfig, AppConfig, MLflowConfig, SandboxConfig


def test_sandbox_config_defaults():
    """Test sandbox config default values."""
    config = SandboxConfig()
    assert config.memory == "2g"
    assert config.cpus == 2.0
    assert config.pids == 128
    assert config.test_timeout == 120


def test_agent_config_defaults():
    """Test agent config default values."""
    config = AgentConfig()
    assert config.max_concurrent_jobs == 1
    assert config.max_repair_attempts == 3
    assert config.max_tool_calls == 30
    assert config.max_llm_calls == 20
    assert config.job_timeout == 600


def test_mlflow_config_defaults(monkeypatch):
    """Test MLflow config default values."""
    for key in list(os.environ):
        if key.startswith(("MLFLOW_", "DATABRICKS_")):
            monkeypatch.delenv(key)
    config = MLflowConfig()
    assert config.enabled is True
    assert config.tracking_uri == "databricks"
    assert config.experiment_id is None


def test_app_config_creates_directories(tmp_path):
    """Test that AppConfig creates data directories."""
    # Change to temp directory
    old_cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        config = AppConfig()
        assert config.db_path.parent.exists()
        assert config.artifact_dir.exists()
        assert config.workspace_dir.exists()
    finally:
        os.chdir(old_cwd)


def test_config_from_env(monkeypatch):
    """Test config loading from environment variables."""
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-1.5-pro")
    monkeypatch.setenv("SANDBOX_MEMORY", "4g")
    monkeypatch.setenv("MAX_REPAIR_ATTEMPTS", "5")

    config = AppConfig()
    assert config.gemini_api_key == "test-key"
    assert config.gemini_model == "gemini-1.5-pro"
    assert config.sandbox.memory == "4g"
    assert config.agent.max_repair_attempts == 5
