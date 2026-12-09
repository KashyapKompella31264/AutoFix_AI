"""Unit tests for sandbox validation."""

from pathlib import Path

from app.sandbox.validation import sanitize_output, validate_diff, validate_path


def test_validate_path_within_workspace():
    base = Path("/workspace")
    result = validate_path("src/main.py", base)
    assert result == (base / "src/main.py").resolve()


def test_validate_path_outside_workspace():
    base = Path("/workspace")
    result = validate_path("../../etc/passwd", base)
    assert result is None


def test_validate_path_absolute():
    base = Path("/workspace")
    result = validate_path("/etc/passwd", base)
    assert result is None


def test_validate_diff_valid():
    diff = """--- a/src/main.py
+++ b/src/main.py
@@ -1,3 +1,3 @@
 def hello():
-    print("world")
+    print("hello world")
"""
    ok, error = validate_diff(diff)
    assert ok is True
    assert error is None


def test_validate_diff_empty():
    ok, error = validate_diff("")
    assert ok is False
    assert "Empty" in error


def test_validate_diff_test_file():
    diff = """--- a/tests/test_main.py
+++ b/tests/test_main.py
@@ -1,3 +1,3 @@
 def test_hello():
-    assert False
+    assert True
"""
    ok, error = validate_diff(diff)
    assert ok is False
    assert "Test file modification" in error


def test_validate_diff_absolute_path():
    diff = """--- a//etc/passwd
+++ b//etc/passwd
@@ -1,3 +1,3 @@
-root:x:0:0:root:/root:/bin/bash
+root:x:0:0:root:/root:/bin/zsh
"""
    ok, error = validate_diff(diff)
    assert ok is False
    assert "Absolute path" in error


def test_validate_diff_too_large():
    diff = (
        "--- a/src/main.py\n+++ b/src/main.py\n@@ -1 +1 @@\n-" + "x" * 70000 + "\n+" + "y" * 70000
    )
    ok, error = validate_diff(diff)
    assert ok is False
    assert "DIFF_TOO_LARGE" in error or "too large" in error.lower()


def test_sanitize_output_truncation():
    long_output = "line\n" * 200
    sanitized = sanitize_output(long_output, max_lines=50)
    assert "truncated" in sanitized
    assert sanitized.count("\n") <= 51


def test_sanitize_output_char_limit():
    long_output = "x" * 15000
    sanitized = sanitize_output(long_output, max_chars=5000)
    assert "truncated" in sanitized
    assert len(sanitized) <= 5050
