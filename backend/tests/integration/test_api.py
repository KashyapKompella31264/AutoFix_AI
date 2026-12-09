"""Integration tests for API endpoints."""

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_endpoint():
    """Test health check endpoint."""
    with (
        patch("app.api.health.subprocess.run") as mock_run,
        patch(
            "app.api.health.check_docker",
            return_value={
                "docker": {"ok": False, "status": "Unavailable"},
                "sandbox_image": {"ok": False, "status": "Engine unavailable"},
            },
        ),
        patch("app.api.health.MLflowTracker") as tracker,
    ):
        tracker.return_value.initialize.return_value = False
        tracker.return_value.last_error = "Mocked offline check"
        mock_run.return_value = MagicMock(returncode=0, stdout="Git 2.40.0")
        response = client.get("/api/health")
        assert response.status_code == 200
        data = response.json()
        assert "python" in data
        assert "git" in data
        assert "docker" in data
        assert "gemini" in data
        assert "mlflow" in data
        assert "sandbox_image" in data
        assert "config" in data


def test_create_job_missing_repo():
    """Test creating job without repo_url fails."""
    response = client.post(
        "/api/jobs",
        json={
            "mode": "live",
            "issue_text": "Test issue",
            "test_profile_id": "pytest",
        },
    )
    assert response.status_code == 422
    assert "repo_url" in response.text


def test_create_job_missing_issue():
    """Test creating job without issue fails."""
    response = client.post(
        "/api/jobs",
        json={
            "mode": "live",
            "repo_url": "https://github.com/owner/repo",
            "test_profile_id": "pytest",
        },
    )
    assert response.status_code == 422
    assert "issue_text or issue_url" in response.text


def test_create_job_valid():
    """Test creating a valid job."""
    with (
        patch("app.api.jobs.create_job") as mock_create,
        patch("app.api.jobs.get_job_queue") as queue,
        patch("app.api.jobs.emit_event"),
    ):
        queue.return_value.enqueue.return_value = True
        mock_create.return_value = "12345678-1234-5678-1234-567812345678"
        response = client.post(
            "/api/jobs",
            json={
                "mode": "live",
                "repo_url": "https://github.com/owner/repo",
                "issue_text": "Test issue",
                "test_profile_id": "pytest",
                "variant": "D",
            },
        )
        assert response.status_code == 202
        assert "job_id" in response.json()


def test_list_jobs():
    """Test listing jobs."""
    response = client.get("/api/jobs")
    assert response.status_code == 200
    assert isinstance(response.json(), list)


def test_get_nonexistent_job():
    """Test getting a non-existent job."""
    response = client.get("/api/jobs/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404


def test_benchmark_tasks():
    """Test listing benchmark tasks."""
    response = client.get("/api/benchmarks/tasks")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    if len(data) > 0:
        assert "task_id" in data[0]
        assert "repo_url" in data[0]
        assert "ready" in data[0]


def test_start_benchmark_campaign_rejects_uncalibrated_tasks(tmp_path, monkeypatch):
    import json

    from app.api import benchmarks
    from app.benchmarks.bugsinpy import BugsInPyAdapter

    manifest = BugsInPyAdapter().manifest()
    for task in manifest["tasks"]:
        task["ready"] = False
    path = tmp_path / "uncalibrated.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(benchmarks, "BugsInPyAdapter", lambda: BugsInPyAdapter(path))
    response = client.post(
        "/api/benchmarks/runs",
        json={
            "task_ids": ["youtube-dl:2"],
            "variants": ["A", "B", "C", "D"],
        },
    )
    assert response.status_code == 409
    assert "calibrated" in response.json()["detail"]
