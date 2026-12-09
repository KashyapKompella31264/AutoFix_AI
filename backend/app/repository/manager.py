"""Repository manager for cloning and preparing workspaces."""

import os
import re
import shutil
import subprocess
from pathlib import Path
from uuid import UUID

from app.config import config


def git_environment() -> dict[str, str]:
    """Public source preparation must not execute machine/user Git customizations."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_CONFIG_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    return env


class RepositoryManager:
    """Manages GitHub repository cloning and workspace preparation."""

    def __init__(self, job_id: UUID | str) -> None:
        self.job_id = UUID(str(job_id))
        self.workspace_root = config.workspace_dir / str(self.job_id)
        self.workspace_root.mkdir(parents=True, exist_ok=True)

    def prepare_workspace(self, repo_url: str, ref: str | None = None) -> Path:
        """Clone repository and checkout specific ref."""
        if config.demo_mode:
            raise ValueError("Demo mode disables arbitrary repositories")
        # Validate URL
        if not self._is_valid_github_url(repo_url):
            raise ValueError(f"Invalid GitHub URL: {repo_url}")

        if ref and (
            ref.startswith("-")
            or ".." in ref
            or not __import__("re").fullmatch(r"[A-Za-z0-9_./-]{1,128}", ref)
        ):
            raise ValueError("Invalid repository ref")

        # Create staging directory
        staging = self.workspace_root / "staging"
        if staging.exists():
            shutil.rmtree(staging)

        # Clone with depth=1 for speed, then fetch specific ref
        try:
            subprocess.run(
                ["git", "clone", "--depth", "1", repo_url, str(staging)],
                env=git_environment(),
                check=True,
                capture_output=True,
                timeout=120,
            )
        except subprocess.CalledProcessError as e:
            raise RuntimeError(f"Git clone failed: {e.stderr.decode()}") from e

        # If ref specified, fetch and checkout
        if ref:
            try:
                subprocess.run(
                    ["git", "fetch", "origin", ref],
                    env=git_environment(),
                    cwd=staging,
                    check=True,
                    capture_output=True,
                    timeout=60,
                )
                subprocess.run(
                    ["git", "checkout", "--detach", "FETCH_HEAD"],
                    env=git_environment(),
                    cwd=staging,
                    check=True,
                    capture_output=True,
                    timeout=30,
                )
            except subprocess.CalledProcessError:
                # Fallback: try as branch/tag
                try:
                    subprocess.run(
                        ["git", "checkout", ref],
                        env=git_environment(),
                        cwd=staging,
                        check=True,
                        capture_output=True,
                        timeout=30,
                    )
                except subprocess.CalledProcessError as e:
                    raise RuntimeError(f"Failed to checkout {ref}: {e.stderr.decode()}") from e

        # Get the actual SHA
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            env=git_environment(),
            cwd=staging,
            capture_output=True,
            text=True,
            check=True,
        )
        sha = result.stdout.strip()

        # Create source-only snapshot (no .git, no history)
        snapshot = self.workspace_root / "source"
        if snapshot.exists():
            shutil.rmtree(snapshot)

        # Copy only source files
        shutil.copytree(
            staging,
            snapshot,
            symlinks=True,
            ignore=shutil.ignore_patterns(
                ".git",
                "__pycache__",
                "*.pyc",
                ".pytest_cache",
                "node_modules",
                ".venv",
                "venv",
                "*.egg-info",
                "dist",
                "build",
            ),
        )

        # Initialize fresh git repo in snapshot for patch operations
        subprocess.run(
            ["git", "init"], env=git_environment(), cwd=snapshot, check=True, capture_output=True
        )
        subprocess.run(
            ["git", "config", "user.email", "autofix@local"],
            env=git_environment(),
            cwd=snapshot,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "config", "user.name", "AutoFix AI"],
            env=git_environment(),
            cwd=snapshot,
            check=True,
            capture_output=True,
        )
        # Original tracked files may also match the repository's ignore patterns.
        # The new source snapshot must retain them when retry cleanup runs.
        subprocess.run(
            ["git", "add", "--force", "--all", "--", "."],
            env=git_environment(),
            cwd=snapshot,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "commit", "-m", "Base snapshot"],
            env=git_environment(),
            cwd=snapshot,
            check=True,
            capture_output=True,
        )

        # Store SHA
        (self.workspace_root / "base_sha.txt").write_text(sha)

        return snapshot

    def prepare_fixture(self, fixture_id: str) -> Path:
        """Only built-in fixtures; never accept a user-controlled local path."""
        if fixture_id != "off-by-one":
            raise ValueError("Unknown built-in fixture")
        hooks = self.workspace_root / "empty-hooks"
        hooks.mkdir(exist_ok=True)
        fixture = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "buggy_python"
        staging = self.workspace_root / "fixture-origin"
        staging.mkdir(parents=True, exist_ok=False)
        for name in ("off_by_one.py", "test_off_by_one.py"):
            target = fixture / name
            if target.is_symlink():
                raise ValueError("Fixture symlinks are not permitted")
            shutil.copyfile(target, staging / name)

        def git(args: list[str], cwd: Path) -> str:
            result = subprocess.run(
                ["git", "-c", "core.hooksPath=" + str(hooks.resolve()), *args],
                env=git_environment(),
                check=False,
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=30,
            )
            if result.returncode:
                raise RuntimeError(
                    f"Fixture Git {args[0]} exited {result.returncode}: "
                    + (result.stderr or result.stdout)[:1800]
                )
            return result.stdout.strip()

        git(["init"], staging)
        git(["add", "--", "off_by_one.py", "test_off_by_one.py"], staging)
        git(
            [
                "-c",
                "user.name=AutoFix",
                "-c",
                "user.email=autofix@local",
                "commit",
                "-m",
                "Unmodified fixture",
            ],
            staging,
        )
        snapshot = self.workspace_root / "source"
        git(
            ["clone", "--local", "--no-hardlinks", str(staging.resolve()), str(snapshot.resolve())],
            self.workspace_root,
        )
        # Agent must not see origin history or remotes.
        shutil.rmtree(snapshot / ".git")
        git(["init"], snapshot)
        git(["add", "."], snapshot)
        git(
            [
                "-c",
                "user.name=AutoFix",
                "-c",
                "user.email=autofix@local",
                "commit",
                "-m",
                "Source baseline",
            ],
            snapshot,
        )
        sha = git(["rev-parse", "HEAD"], snapshot)
        (self.workspace_root / "base_sha.txt").write_text(sha)
        return snapshot

    def get_base_sha(self) -> str:
        """Get the base commit SHA."""
        sha_file = self.workspace_root / "base_sha.txt"
        if sha_file.exists():
            return sha_file.read_text().strip()
        return ""

    def get_workspace_path(self) -> Path:
        """Get the source workspace path."""
        return self.workspace_root / "source"

    @staticmethod
    def _is_valid_github_url(url: str) -> bool:

        return isinstance(url, str) and bool(
            re.fullmatch(r"https://github\.com/[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+(?:\.git)?/?", url)
        )

    def cleanup(self) -> None:
        """Clean up workspace after job."""
        if self.workspace_root.exists():
            shutil.rmtree(self.workspace_root, ignore_errors=True)
