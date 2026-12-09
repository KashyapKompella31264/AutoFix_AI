"""Fail-closed deployment perimeter; never trust client IP or forwarded headers."""

from __future__ import annotations

import hmac
import json
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from fastapi import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import config
from app.db.connection import transaction
from app.db.repository import get_job

_admission_lock = threading.RLock()
MAX_BODY = 16384


@contextmanager
def demo_admission() -> Iterator[None]:
    """Single coordinator admits one job and enforces a persistent aggregate quota."""
    with _admission_lock:
        if config.demo_mode:
            with transaction() as conn:
                active = conn.execute(
                    "SELECT count(*) FROM jobs WHERE status IN ('queued','running')"
                ).fetchone()[0]
                recent = conn.execute(
                    "SELECT count(*) FROM jobs "
                    "WHERE datetime(created_at)>=datetime('now','-1 hour')"
                ).fetchone()[0]
            if active:
                raise HTTPException(
                    409, "A repair is already queued or running. Try again after it finishes."
                )
            if recent >= config.demo_jobs_per_hour:
                raise HTTPException(
                    429,
                    "Demo job quota reached. Try again in one hour.",
                    headers={"Retry-After": "3600"},
                )
        yield


class DeploymentGuard:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.window = 0
        self.count = 0
        self.lock = threading.Lock()

    # Explicit returns make each fail-closed perimeter rejection independently testable.
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:  # noqa: PLR0911, PLR0912, PLR0915
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        path = scope["path"].rstrip("/") or "/"
        secure = bool(config.api_auth_token) or config.deployment_mode

        if secure:
            original_send = send

            async def private_send(message: Message) -> None:
                if message["type"] == "http.response.start":
                    headers = [
                        (k, v)
                        for k, v in message.get("headers", [])
                        if k.lower() not in {b"cache-control", b"x-content-type-options"}
                    ]
                    message["headers"] = [
                        *headers,
                        (b"cache-control", b"no-store, no-transform"),
                        (b"x-content-type-options", b"nosniff"),
                    ]
                await original_send(message)

            send = private_send

        async def reject(code: int, detail: str, headers: dict[str, str] | None = None) -> None:
            await JSONResponse({"detail": detail}, code, headers=headers)(scope, receive, send)

        if scope["method"] == "OPTIONS":
            await self.app(scope, receive, send)
            return
        # Only liveness is public. It does not probe providers or disclose config.
        if path == "/healthz" and scope["method"] == "GET":
            await self.app(scope, receive, send)
            return
        if secure:
            with self.lock:
                window = int(time.monotonic() // 60)
                if window != self.window:
                    self.window, self.count = window, 0
                self.count += 1
                limited = self.count > config.request_limit_per_minute
            if limited:
                await reject(
                    429, "Request rate limit reached. Retry shortly.", {"Retry-After": "60"}
                )
                return
            supplied = request.headers.get("authorization", "")
            expected = "Bearer " + config.api_auth_token
            if not config.api_auth_token or not hmac.compare_digest(
                supplied.encode(), expected.encode()
            ):
                await reject(401, "Authentication required", {"WWW-Authenticate": "Bearer"})
                return
            origin = request.headers.get("origin")
            if origin and origin not in config.allowed_origins():
                await reject(403, "Origin is not allowed")
                return
        if config.demo_mode:
            if path.startswith("/api/benchmarks") or (
                scope["method"] not in ("GET", "HEAD")
                and path != "/api/jobs/fixtures/off-by-one"
                and not (path.startswith("/api/jobs/") and path.endswith("/cancel"))
            ):
                await reject(403, "Demo mode permits only the predefined off-by-one fixture")
                return
            if path.startswith("/api/jobs/") and not path.startswith("/api/jobs/fixtures/"):
                try:
                    job = get_job(UUID(path.split("/")[3]))
                except ValueError:
                    job = None
                if job is None or job.repo != "builtin:off-by-one":
                    await reject(404, "Demo job not found")
                    return
        if scope["method"] in ("POST", "PUT", "PATCH"):
            body = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                body.extend(message.get("body", b""))
                if len(body) > MAX_BODY:
                    await reject(413, "Request body exceeds 16 KiB")
                    return
                if not message.get("more_body", False):
                    break
            if config.demo_mode and path == "/api/jobs/fixtures/off-by-one":
                try:
                    valid = not body or json.loads(body) == {}
                except (ValueError, UnicodeDecodeError):
                    valid = False
                if not valid or request.query_params:
                    await reject(400, "Fixture execution accepts no custom inputs")
                    return
            delivered = False

            async def replay() -> Message:
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {"type": "http.request", "body": bytes(body), "more_body": False}
                return await receive()

            await self.app(scope, replay, send)
        else:
            await self.app(scope, receive, send)
