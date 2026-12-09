"""Workspace utilities."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any


def compute_workspace_hash(workspace: Path) -> str:
    """Compute hash of workspace source files."""
    hasher = hashlib.sha256()
    for file in sorted(workspace.rglob("*")):
        if file.is_file() and not file.name.startswith("."):
            try:
                rel = file.relative_to(workspace)
                hasher.update(str(rel).encode())
                hasher.update(file.read_bytes())
            except Exception:
                pass
    return hasher.hexdigest()


def list_source_files(workspace: Path, extensions: tuple[Any, ...] = (".py",)) -> list[Path]:
    """List source files in workspace."""
    files: list[Path] = []
    for ext in extensions:
        files.extend(workspace.rglob(f"*{ext}"))
    return sorted(f for f in files if not f.name.startswith("."))
