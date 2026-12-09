"""Sandbox validation and safety checks."""

import re
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

MAX_PATCH_BYTES = 65536
MIN_DIFF_LINES = 4
MAX_TEST_TARGETS = 32


def validate_pytest_targets(targets: Sequence[str]) -> tuple[str, ...]:
    """Validate trusted task selectors without accepting pytest options or escapes."""
    if isinstance(targets, str) or not targets or len(targets) > MAX_TEST_TARGETS:
        raise ValueError("Configure a bounded nonempty list of test selectors")
    result = []
    for target in targets:
        if not isinstance(target, str):
            raise ValueError("Test selectors must be strings")
        filename, *selectors = target.split("::")
        path = PurePosixPath(filename)
        if (
            not re.fullmatch(r"[A-Za-z0-9_./-]+\.py", filename)
            or path.is_absolute()
            or filename.startswith("-")
            or any(part.startswith(".") for part in path.parts)
            or not (
                any(part in ("test", "tests") for part in path.parts)
                or path.name.startswith("test_")
                or path.name.endswith("_test.py")
            )
            or any(not selector.isidentifier() for selector in selectors)
        ):
            raise ValueError(f"Unsafe or unsupported test selector: {target}")
        result.append(target)
    if len(set(result)) != len(result):
        raise ValueError("Duplicate test selectors")
    return tuple(result)


def validate_path(path: str, base: Path) -> Path | None:
    """Validate and resolve a path within the workspace."""
    try:
        # Resolve relative to base
        target = (base / path).resolve()
        base_resolved = base.resolve()

        # Check it's within base
        if not target.is_relative_to(base_resolved):
            return None

        # Check for symlinks that escape
        for part in target.parts:
            part_path = Path(part)
            if part_path.is_symlink():
                real = part_path.resolve()
                if not real.is_relative_to(base_resolved):
                    return None

        return target
    except Exception:
        return None


# Bounded controller cases are covered by integration tests.
def validate_diff(diff: str) -> tuple[bool, str | None]:  # noqa: PLR0911, PLR0912
    """Validate a unified diff for safety."""
    if not diff or not diff.strip():
        return False, "Empty diff"

    if len(diff.encode("utf-8")) > MAX_PATCH_BYTES:
        return False, "DIFF_TOO_LARGE"
    if any(
        x in diff
        for x in (
            "GIT binary patch",
            "new file mode",
            "deleted file mode",
            "old mode",
            "new mode",
            "rename from",
            "rename to",
        )
    ):
        return False, "Unsupported patch type"
    lines = diff.split("\n")
    if len(lines) < MIN_DIFF_LINES:
        return False, "Diff too short"

    # Check for unified diff header
    if not (lines[0].startswith("--- ") and lines[1].startswith("+++ ")):
        return False, "Missing diff header"

    # Check each file header
    for line in lines:
        if line.startswith("--- ") or line.startswith("+++ "):
            path = line[4:].split("\t")[0].strip()
            # Remove a/ b/ prefixes
            if path.startswith(("a/", "b/")):
                path = path[2:]

            # Reject absolute paths
            if path.startswith("/"):
                return False, f"Absolute path in diff: {path}"

            # Reject test file modifications
            if (
                path.startswith("tests/")
                or "/tests/" in path
                or Path(path).name.startswith("test_")
                or Path(path).name.endswith("_test.py")
                or Path(path).name == "conftest.py"
            ):
                return False, f"Test file modification not allowed: {path}"

            if (
                ".." in path.split("/")
                or "\\" in path
                or ":" in path
                or any(x.startswith(".") for x in path.split("/"))
                or not path.endswith(".py")
            ):
                return False, "Unsafe or protected source path"

            # Reject binary files (no newline at end)
            # This is a heuristic - real check would need file inspection

    # Check for suspicious patterns
    suspicious = [
        r"subprocess\.",
        r"os\.system",
        r"eval\(",
        r"exec\(",
        r"__import__",
        r"open\(.*[\"']w[\"']",
        r"write\(",
    ]
    for pattern in suspicious:
        if re.search(pattern, diff):
            return False, f"Suspicious pattern in diff: {pattern}"

    return True, None


def sanitize_output(output: str, max_lines: int = 100, max_chars: int = 10000) -> str:
    """Sanitize and truncate command output."""
    if not output:
        return ""

    lines = output.split("\n")
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines.append(f"... [{len(output.split(chr(10))) - max_lines} lines truncated]")

    result = "\n".join(lines)
    if len(result) > max_chars:
        result = result[:max_chars] + f"... [{len(output) - max_chars} chars truncated]"

    return result
