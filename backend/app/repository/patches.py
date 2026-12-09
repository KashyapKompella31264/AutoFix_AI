"""Patch utilities."""

import subprocess
from pathlib import Path


def apply_patch(workspace: Path, diff: str) -> tuple[bool, str]:
    """Apply a unified diff to workspace using git apply."""
    # Write diff to temp file
    patch_file = workspace / "patch.diff"
    patch_file.write_text(diff)

    try:
        # Check first
        result = subprocess.run(
            ["git", "apply", "--check", "patch.diff"],
            check=False,
            cwd=workspace,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            return False, result.stderr

        # Apply
        result = subprocess.run(
            ["git", "apply", "patch.diff"],
            check=False,
            cwd=workspace,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            return False, result.stderr

        return True, "Patch applied"
    finally:
        patch_file.unlink(missing_ok=True)


def get_diff(workspace: Path) -> str:
    """Get current diff from HEAD."""
    result = subprocess.run(
        ["git", "diff", "HEAD"],
        check=False,
        cwd=workspace,
        capture_output=True,
        text=True,
    )
    return result.stdout


def revert_changes(workspace: Path) -> bool:
    """Revert all changes to HEAD."""
    result = subprocess.run(
        ["git", "checkout", "--", "."],
        check=False,
        cwd=workspace,
        capture_output=True,
    )
    if result.returncode != 0:
        return False
    # Clean untracked
    subprocess.run(
        ["git", "clean", "-fd"],
        check=False,
        cwd=workspace,
        capture_output=True,
    )
    return True
