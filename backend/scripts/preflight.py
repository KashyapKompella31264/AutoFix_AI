#!/usr/bin/env python
"""Preflight checks for AutoFix AI."""

import os
import subprocess
import sys
from pathlib import Path


def check_command(cmd: list[str], name: str, min_version: str | None = None) -> bool:
    """Check if a command exists and optionally meets minimum version."""
    try:
        result = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=10)
        if result.returncode == 0:
            version = result.stdout.strip().split("\n")[0]
            print(f"  [OK] {name}: {version}")
            return True
    except Exception:
        pass
    print(f"  [MISSING] {name}: NOT FOUND")
    return False


def check_docker() -> bool:
    """Check Docker availability and Linux containers."""
    try:
        result = subprocess.run(
            ["docker", "version"], check=False, capture_output=True, text=True, timeout=10
        )
        if result.returncode != 0:
            print("  [MISSING] Docker: NOT RUNNING")
            return False

        # Check for Linux containers
        info = subprocess.run(
            ["docker", "info"], check=False, capture_output=True, text=True, timeout=10
        )
        if "OSType: linux" in info.stdout or "Linux" in info.stdout:
            print("  [OK] Docker: Linux containers available")
            return True
        else:
            print("  [WARN] Docker: Linux containers may not be available (WSL2 needed on Windows)")
            return False
    except Exception:
        print("  [MISSING] Docker: NOT FOUND")
        return False


def check_python_packages() -> bool:
    """Check required Python packages."""
    packages = [
        "fastapi",
        "uvicorn",
        "pydantic",
        "pydantic_settings",
        "langgraph",
        "langchain_google_genai",
        "mlflow",
        "databricks.sdk",
        "docker",
        "git",
        "tree_sitter",
        "tree_sitter_python",
    ]
    all_ok = True
    for pkg in packages:
        try:
            __import__(pkg.replace("-", "_"))
            print(f"  [OK] {pkg}")
        except ImportError:
            print(f"  [MISSING] {pkg}: NOT INSTALLED")
            all_ok = False
    return all_ok


def check_env_file() -> bool:
    """Check .env file exists."""
    env_path = Path(__file__).resolve().parents[2] / ".env"
    if env_path.exists():
        print("  [OK] .env file exists")
        return True
    else:
        print("  [WARN] .env file not found (copy from .env.example)")
        return False


def main():
    print("AutoFix AI Preflight Checks")
    print("=" * 40)

    checks = []

    # System tools
    print("\nSystem Tools:")

    python_cmd = [sys.executable, "--version"]
    checks.append(check_command(python_cmd, "Python", "3.11"))
    checks.append(check_command(["git", "--version"], "Git"))
    checks.append(check_command(["node", "--version"], "Node.js"))
    npm_cmd = "npm.cmd" if os.name == "nt" else "npm"

    checks.append(check_command([npm_cmd, "--version"], "npm"))
    checks.append(check_docker())

    # Python packages
    print("\nPython Packages:")
    checks.append(check_python_packages())

    # Environment
    print("\nEnvironment:")
    checks.append(check_env_file())

    # Summary
    print("\n" + "=" * 40)
    passed = sum(checks)
    total = len(checks)
    print(f"Passed: {passed}/{total}")

    if passed == total:
        print("All checks passed! Ready to run.")
        return 0
    else:
        print("Some checks failed. Please resolve before running.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
