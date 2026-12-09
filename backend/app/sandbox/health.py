"""Read-only Docker checks against the CLI context and Python SDK."""

from __future__ import annotations

import subprocess
from typing import Any

import docker

from app.config import config


def check_docker() -> dict[str, Any]:
    image_name = config.sandbox.image
    details = {}
    cli_ok = sdk_ok = cli_image = sdk_image = False
    try:
        result = subprocess.run(
            ["docker", "version", "--format", "{{.Server.Os}}"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        cli_ok = result.returncode == 0 and result.stdout.strip() == "linux"
        details["cli"] = (
            "Linux engine reachable"
            if cli_ok
            else (result.stderr.strip() or "Linux container engine required")[:600]
        )
        if cli_ok:
            image = subprocess.run(
                ["docker", "image", "inspect", image_name, "--format", "{{.Os}}"],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
            cli_image = image.returncode == 0 and image.stdout.strip() == "linux"
    except Exception as error:
        details["cli"] = f"{type(error).__name__}: {error}"[:600]

    client = None
    try:
        client = docker.from_env(timeout=10)
        sdk_ok = client.ping() and client.info().get("OSType") == "linux"
        details["sdk"] = "Linux engine reachable" if sdk_ok else "Linux container engine required"
        if sdk_ok:
            try:
                sdk_image = client.images.get(image_name).attrs.get("Os") == "linux"
            except docker.errors.ImageNotFound:
                details["image"] = f"Image {image_name} is missing"
    except Exception as error:
        details["sdk"] = f"{type(error).__name__}: {error}"[:600]
    finally:
        if client is not None:
            client.close()

    ready = cli_ok and sdk_ok
    return {
        "docker": {"ok": ready, "status": "Ready" if ready else "Unavailable", **details},
        "sandbox_image": {
            "ok": ready and cli_image and sdk_image,
            "status": (
                "Ready"
                if cli_image and sdk_image and ready
                else "Missing or incompatible image"
                if ready
                else "Engine unavailable"
            ),
            "detail": (
                f"{image_name}: CLI={cli_image}, SDK={sdk_image}"
                if ready
                else "Image presence cannot be verified until both Docker connections work"
            ),
        },
    }
