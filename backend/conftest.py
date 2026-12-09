"""Pytest configuration and fixtures."""

import sys
from pathlib import Path

import pytest

# Add backend to path
sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture
def sample_diff():
    """Sample unified diff for testing."""
    return """--- a/src/main.py
+++ b/src/main.py
@@ -1,5 +1,5 @@
 def hello():
-    print("world")
+    print("hello world")

 def main():
     hello()
"""


@pytest.fixture
def sample_test_result():
    """Sample test result for testing."""
    from app.domain.schemas import TestResult

    return TestResult(
        exit_code=0,
        duration_ms=5000,
        targets=["test_example.py"],
        passed=5,
        failed=0,
        errors=0,
        skipped=1,
        failure_snippets=[],
        meaningful_pass=True,
    )


@pytest.fixture
def mock_job_id():
    """Mock job ID for testing."""
    from uuid import uuid4

    return uuid4()


@pytest.fixture(autouse=True)
def isolated_app_storage(tmp_path, monkeypatch):
    """Application tests never touch real jobs, credentials, or repair artifacts."""
    from app.config import config
    from app.db.connection import init_db

    monkeypatch.setattr(config, "db_path", tmp_path / "test.db")
    monkeypatch.setattr(config, "artifact_dir", tmp_path / "artifacts")
    monkeypatch.setattr(config, "workspace_dir", tmp_path / "workspaces")
    config.artifact_dir.mkdir()
    config.workspace_dir.mkdir()
    init_db()
