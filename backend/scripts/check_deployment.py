"""Read-only pre-tunnel gate. Never creates jobs, starts tunnels, or changes data."""

from __future__ import annotations

import argparse
import json
import sys
from http import HTTPStatus
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8001")
    parser.add_argument("--settings", type=Path)
    args = parser.parse_args()
    if args.settings:
        from dotenv import load_dotenv  # noqa: PLC0415 -- load before SDK imports

        if not args.settings.is_file():
            parser.error("Demo settings file does not exist")
        load_dotenv(args.settings, override=True, encoding="utf-8-sig")
    from app.config import MIN_AUTH_TOKEN_LENGTH, config  # noqa: PLC0415
    from app.sandbox.health import check_docker  # noqa: PLC0415

    parsed = urlsplit(args.url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}:
        parser.error("Pre-tunnel verification accepts only a local HTTP backend")
    checks: dict[str, bool] = {}
    try:
        config.validate_deployment()
        checks["deployment_mode"] = config.deployment_mode and config.demo_mode
        checks["backend_token"] = len(config.api_auth_token) >= MIN_AUTH_TOKEN_LENGTH
        with httpx.Client(base_url=args.url, timeout=30) as client:
            checks["liveness"] = client.get("/healthz").status_code == HTTPStatus.OK
            checks["anonymous_jobs_denied"] = (
                client.get("/api/jobs").status_code == HTTPStatus.UNAUTHORIZED
            )
            checks["anonymous_creation_denied"] = (
                client.post("/api/jobs/fixtures/off-by-one").status_code == HTTPStatus.UNAUTHORIZED
            )
            client.headers["Authorization"] = "Bearer " + config.api_auth_token
            settings = client.get("/api/deployment")
            checks["running_backend_demo_mode"] = (
                settings.status_code == HTTPStatus.OK and settings.json().get("demo_mode") is True
            )
            checks["arbitrary_jobs_denied"] = (
                client.post(
                    "/api/jobs", json={"repo_url": "https://github.com/owner/repo"}
                ).status_code
                == HTTPStatus.FORBIDDEN
            )
            checks["benchmarks_denied"] = (
                client.post("/api/benchmarks/runs", json={}).status_code == HTTPStatus.FORBIDDEN
            )
            checks["custom_fixture_input_denied"] = (
                client.post("/api/jobs/fixtures/off-by-one", json={"path": "untrusted"}).status_code
                == HTTPStatus.BAD_REQUEST
            )
            rejected = client.options(
                "/api/jobs",
                headers={
                    "Origin": "https://untrusted.example",
                    "Access-Control-Request-Method": "POST",
                },
            )
            checks["cors_rejects_unknown_origin"] = (
                rejected.status_code == HTTPStatus.BAD_REQUEST
                and "access-control-allow-origin" not in rejected.headers
            )
        docker = check_docker()
        checks["docker_cli_and_sdk"] = docker["docker"]["ok"]
        checks["sandbox_image_cli_and_sdk"] = docker["sandbox_image"]["ok"]
    except Exception as error:
        print(config.mlflow.safe_error(error))
        checks["runtime_checks"] = False
    print(json.dumps(checks, indent=2))
    passed = bool(checks) and all(checks.values())
    print("PASS: pre-tunnel checks passed" if passed else "BLOCKED: do not expose the backend")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
