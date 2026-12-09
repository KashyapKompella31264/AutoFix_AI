"""Telemetry redaction for privacy."""

from __future__ import annotations

import os
from typing import Any

MAX_TELEMETRY_STRING = 5000


def redact_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove sensitive data from telemetry payload."""
    if not isinstance(payload, dict):
        return payload

    result: dict[str, Any] = {}
    sensitive_keys = {
        "api_key",
        "token",
        "password",
        "secret",
        "authorization",
        "access_token",
        "refresh_token",
        "private_key",
        "credential",
    }

    for key, value in payload.items():
        if key.lower() in sensitive_keys:
            result[key] = "***REDACTED***"
        elif isinstance(value, dict):
            result[key] = redact_payload(value)
        elif isinstance(value, list):
            result[key] = [redact_payload(v) if isinstance(v, dict) else v for v in value]
        elif isinstance(value, str) and len(value) > MAX_TELEMETRY_STRING:
            result[key] = value[:5000] + "...[truncated]"
        else:
            result[key] = value

    return result


def redact_patch(patch: str) -> str:
    """Redact potentially sensitive info from patch."""

    # Preserve every diff prefix/hunk and line count; keywords alone are not secrets.
    for key in ("GEMINI_API_KEY", "DATABRICKS_TOKEN"):
        value = os.environ.get(key)
        if value:
            patch = patch.replace(value, "[REDACTED]")
    return patch


def sanitize_for_trace(data: Any, max_depth: int = 3, max_str_len: int = 1000) -> Any:
    """Sanitize data for MLflow trace logging."""
    if max_depth <= 0:
        return "[max_depth_reached]"

    if isinstance(data, dict):
        return {k: sanitize_for_trace(v, max_depth - 1, max_str_len) for k, v in data.items()}
    elif isinstance(data, list):
        return [sanitize_for_trace(v, max_depth - 1, max_str_len) for v in data[:10]]
    elif isinstance(data, str):
        if len(data) > max_str_len:
            return data[:max_str_len] + "...[truncated]"
        return data
    else:
        return data
