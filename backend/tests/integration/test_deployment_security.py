"""Deployment checks use isolated storage and never start a tunnel or a real repair."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import config
from app.db.connection import transaction
from app.db.repository import create_job, get_job
from app.main import app, lifespan

TOKEN = "unit-backend-token-" + "x" * 32
ORIGIN = "https://autofix-demo.vercel.app"


@pytest.fixture
def guarded(monkeypatch):
    monkeypatch.setattr(config, "api_auth_token", TOKEN)
    monkeypatch.setattr(config, "demo_mode", True)
    monkeypatch.setattr(config, "cors_origins", [ORIGIN])
    monkeypatch.setattr(config, "request_limit_per_minute", 120)
    for middleware in app.user_middleware:
        if middleware.cls.__name__ == "CORSMiddleware":
            monkeypatch.setitem(middleware.kwargs, "allow_origins", [ORIGIN])
    app.middleware_stack = None
    client = TestClient(app)
    client.headers["Authorization"] = "Bearer " + TOKEN
    yield client
    app.middleware_stack = None


@pytest.mark.parametrize(
    "path,method",
    [
        ("/api/jobs", "get"),
        ("/api/jobs/fixtures/off-by-one", "post"),
        ("/api/health", "get"),
        ("/api/deployment", "get"),
        ("/api/benchmarks/runs", "post"),
        ("/openapi.json", "get"),
    ],
)
def test_all_sensitive_routes_require_authentication(guarded, path, method):
    response = getattr(TestClient(app), method)(path)
    assert response.status_code == 401
    assert TOKEN not in response.text
    assert "no-store" in response.headers["cache-control"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert TestClient(app).get("/healthz").json() == {"status": "alive"}


def test_cors_is_an_explicit_allowlist_and_auth_is_still_required(guarded):
    accepted = guarded.options(
        "/api/jobs",
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert accepted.status_code == 200
    assert accepted.headers["access-control-allow-origin"] == ORIGIN
    rejected = guarded.options(
        "/api/jobs",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert rejected.status_code == 400
    assert "access-control-allow-origin" not in rejected.headers
    assert guarded.get("/api/jobs", headers={"Origin": "https://evil.example"}).status_code == 403
    assert (
        TestClient(app)
        .post("/api/jobs/fixtures/off-by-one", headers={"Origin": ORIGIN})
        .status_code
        == 401
    )


@pytest.mark.parametrize(
    "path,body",
    [
        ("/api/jobs", {"repo_url": "https://github.com/owner/repo"}),
        ("/api/benchmarks/runs", {"task_ids": ["youtube-dl:2"], "variants": ["D"]}),
        ("/api/upload", {}),
        ("/api/shell", {"command": "whoami"}),
        ("/api/jobs/fixtures/other", {}),
    ],
)
def test_demo_disables_alternate_execution_inputs(guarded, path, body):
    assert guarded.post(path, json=body).status_code == 403


@pytest.mark.parametrize(
    "body",
    [
        {"path": "D:/secret"},
        {"repo_url": "https://evil.example"},
        {"command": "dir"},
        {"issue_text": "custom instructions"},
        ["off-by-one"],
    ],
)
def test_fixture_endpoint_accepts_no_custom_body(guarded, body):
    assert guarded.post("/api/jobs/fixtures/off-by-one", json=body).status_code == 400
    assert guarded.post("/api/jobs/fixtures/off-by-one?path=secret").status_code == 400


def test_fixture_creation_queues_production_worker_once_and_limits_admission(guarded, monkeypatch):
    calls = []
    from app.api import jobs

    monkeypatch.setattr(
        jobs,
        "get_job_queue",
        lambda: SimpleNamespace(enqueue=lambda job: calls.append(job) or True),
    )
    response = guarded.post("/api/jobs/fixtures/off-by-one", json={})
    assert response.status_code == 202
    job = get_job(response.json()["job_id"])
    assert job.repo == "builtin:off-by-one" and job.config["fixture_id"] == "off-by-one"
    assert job.config["variant"] == "D" and len(calls) == 1
    assert guarded.post("/api/jobs/fixtures/off-by-one").status_code == 409
    with transaction() as conn:
        conn.execute("UPDATE jobs SET status='finished'")
    monkeypatch.setattr(config, "demo_jobs_per_hour", 1)
    quota = guarded.post("/api/jobs/fixtures/off-by-one")
    assert quota.status_code == 429 and quota.headers["retry-after"] == "3600"
    # New middleware/client cannot reset the durable creation quota.
    app.middleware_stack = None
    assert guarded.post("/api/jobs/fixtures/off-by-one").status_code == 429


def test_concurrent_demo_submissions_admit_only_one(guarded, monkeypatch):
    from app.api import jobs

    monkeypatch.setattr(jobs, "get_job_queue", lambda: SimpleNamespace(enqueue=lambda job: True))
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(
            pool.map(lambda _: guarded.post("/api/jobs/fixtures/off-by-one").status_code, range(2))
        )
    assert sorted(codes) == [202, 409]


def test_private_historical_jobs_are_not_exposed(guarded):
    job = create_job("live", "https://github.com/private/history", None, "sensitive", {})
    assert guarded.get("/api/jobs").json() == []
    for suffix in ["", "/events", "/patch", "/cancel"]:
        response = (
            guarded.post(f"/api/jobs/{job}{suffix}")
            if suffix == "/cancel"
            else guarded.get(f"/api/jobs/{job}{suffix}")
        )
        assert response.status_code == 404


def test_rate_limit_ignores_spoofed_client_ip(guarded, monkeypatch):
    monkeypatch.setattr(config, "request_limit_per_minute", 2)
    assert guarded.get("/api/deployment").status_code == 200
    assert guarded.get("/api/deployment").status_code == 200
    limited = guarded.get("/api/deployment", headers={"X-Forwarded-For": "new-address"})
    assert limited.status_code == 429 and limited.headers["retry-after"] == "60"


def test_body_limit_applies_to_streams_without_content_length(guarded):
    response = guarded.post(
        "/api/jobs/fixtures/off-by-one", content=iter([b"x" * 9000, b"y" * 9000])
    )
    assert response.status_code == 413


def test_demo_startup_refuses_existing_non_fixture_work(guarded):
    create_job("live", "https://github.com/owner/repo", None, "existing", {})

    async def start():
        async with lifespan(app):
            pytest.fail("Unsafe queued work must not be recovered in demo mode")

    with pytest.raises(RuntimeError, match="pending non-fixture"):
        asyncio.run(start())


def test_demo_worker_refuses_tampered_durable_job(guarded, monkeypatch):
    from app.jobs import worker

    job = create_job("live", "builtin:off-by-one", None, "x", {"fixture_id": "D:/untrusted"})
    monkeypatch.setattr(worker, "run_agent", lambda **kwargs: pytest.fail("Agent must not run"))
    worker.run_job_worker(job)
    assert get_job(job).status.value == "failed"


def test_demo_repository_manager_blocks_cloning(guarded):
    from app.repository.manager import RepositoryManager

    with pytest.raises(ValueError, match="disables arbitrary"):
        RepositoryManager(uuid4()).prepare_workspace("https://github.com/owner/repo")


@pytest.mark.parametrize(
    "change",
    [
        "demo",
        "token",
        "cors",
        "wildcard",
        "concurrency",
        "timeout",
        "memory",
        "cpu",
        "pids",
        "test_timeout",
    ],
)
def test_deployment_configuration_fails_closed(change):
    settings = config.model_copy(deep=True)
    settings.deployment_mode = True
    settings.demo_mode = True
    settings.api_auth_token = TOKEN
    settings.cors_origins = [ORIGIN]
    settings.validate_deployment()
    if change == "demo":
        settings.demo_mode = False
    if change == "token":
        settings.api_auth_token = "short"
    if change == "cors":
        settings.cors_origins = []
    if change == "wildcard":
        settings.cors_origins = ["https://*.vercel.app"]
    if change == "concurrency":
        settings.agent.max_concurrent_jobs = 2
    if change == "timeout":
        settings.agent.job_timeout = 601
    if change == "memory":
        settings.sandbox.memory = "64g"
    if change == "cpu":
        settings.sandbox.cpus = 32
    if change == "pids":
        settings.sandbox.pids = 999
    if change == "test_timeout":
        settings.sandbox.test_timeout = 0
    with pytest.raises(ValueError):
        settings.validate_deployment()


def test_demo_sandbox_has_only_job_mounts_and_no_credentials(guarded, monkeypatch):
    from unittest.mock import MagicMock

    import app.sandbox.runner as module
    from app.sandbox.runner import SandboxRunner

    workspace = config.workspace_dir / str(uuid4()) / "source"
    workspace.mkdir(parents=True)
    (workspace / "example.py").write_text("def example(): return 0")
    (workspace / "test_example.py").write_text("def test_example(): assert True")
    client = MagicMock()
    client.images.get.return_value.attrs = {"Config": {"Env": ["PATH=/usr/local/bin:/usr/bin"]}}
    monkeypatch.setattr(module.docker, "from_env", lambda **kwargs: client)
    monkeypatch.setattr(SandboxRunner, "_git", lambda *args, **kwargs: (0, "unit-base"))
    monkeypatch.setattr(SandboxRunner, "prepare_environment", lambda self: None)
    runner = SandboxRunner(uuid4(), workspace)
    assert runner.start()
    kwargs = client.containers.create.call_args.kwargs
    assert kwargs["network_mode"] == "none" and not kwargs["privileged"]
    assert kwargs["read_only"] and kwargs["cap_drop"] == ["ALL"]
    assert kwargs["user"] == "1000:1000" and kwargs["pids_limit"] == 128
    assert kwargs["mem_limit"] == "2g" and kwargs["nano_cpus"] == 2000000000
    assert "environment" not in kwargs
    from pathlib import Path

    assert all(Path(path).resolve().is_relative_to(workspace.parent) for path in kwargs["volumes"])
    assert all(
        "docker.sock" not in str(path) and ".env" not in str(path) for path in kwargs["volumes"]
    )
    runner.stop()
    client.images.get.return_value.attrs = {"Config": {"Env": ["GEMINI_API_KEY=unit-image-secret"]}}
    with pytest.raises(ValueError, match="credential environment"):
        SandboxRunner(uuid4(), workspace).start()


def test_gitignore_excludes_deployment_secrets_and_runtime_outputs(tmp_path):
    import subprocess
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    ignored = [
        ".env",
        ".env.production",
        "frontend/.env.production",
        "frontend/.env.local",
        "backend/.venv/secret",
        "frontend/node_modules/test",
        "backend/data/autofix.db",
        "backend/data/artifacts/private.diff",
        "private.key",
        ".vercel/project.json",
        "mlartifacts/private",
        "backend/data/autofix.db-wal",
    ]
    (tmp_path / ".gitignore").write_bytes((root / ".gitignore").read_bytes())
    subprocess.run(["git", "init", str(tmp_path)], check=True, capture_output=True)
    result = subprocess.run(
        ["git", "check-ignore", "--no-index", *ignored],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert set(result.stdout.splitlines()) == set(ignored)
    example = subprocess.run(
        ["git", "check-ignore", "--no-index", ".env.example"],
        check=False,
        cwd=tmp_path,
        capture_output=True,
    )
    assert example.returncode == 1


@pytest.mark.parametrize(
    "local", ["http://localhost:3000/", "http://127.0.0.1:3000", "http://[::1]:3000"]
)
def test_deployment_keeps_vercel_and_explicit_loopback_origins(local):
    settings = config.model_copy(deep=True)
    settings.deployment_mode = settings.demo_mode = True
    settings.api_auth_token = TOKEN
    settings.cors_origins = [ORIGIN, local]
    settings.validate_deployment()
    assert settings.allowed_origins() == [ORIGIN, local.rstrip("/")]


@pytest.mark.parametrize(
    "origin",
    [
        "http://example.com",
        "http://localhost.evil.example:3000",
        "http://localhost:3000/path",
        "https://*.vercel.app",
    ],
)
def test_deployment_still_rejects_external_http_paths_and_wildcards(origin):
    settings = config.model_copy(deep=True)
    settings.deployment_mode = settings.demo_mode = True
    settings.api_auth_token = TOKEN
    settings.cors_origins = [ORIGIN, origin]
    with pytest.raises(ValueError):
        settings.validate_deployment()
