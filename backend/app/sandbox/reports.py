"""Bounded, read-only JUnit retrieval. Retries never execute tests or kill containers."""

from __future__ import annotations

import contextlib
import io
import logging
import math
import re
import tarfile
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import PurePosixPath
from queue import Empty, Queue

import docker
from docker.errors import APIError, NotFound
from requests.exceptions import ConnectionError as TransportConnectionError
from requests.exceptions import Timeout as TransportTimeout

MAX_REPORT_BYTES = 8 * 1024 * 1024
MAX_ARCHIVE_BYTES = MAX_REPORT_BYTES + 65536
CHUNK_SIZE = 65536
TRANSIENT_HTTP_CODES = {408, 429, 500, 502, 503, 504}
logger = logging.getLogger("uvicorn.error.sandbox")


class TestReportError(RuntimeError):
    """Unverified test results are infrastructure errors, never test feedback."""


def parse_junit(xml: bytes) -> tuple[int, int, int, int]:
    try:
        text = xml.decode("utf-8-sig")
        if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
            raise ValueError("DTD/entity declarations are forbidden")
        root = ET.fromstring(text)
        if root.tag not in ("testsuite", "testsuites"):
            raise ValueError("Expected a JUnit root")
        # Leaf suites avoid double-counting counters in nested aggregate suites.
        suites = [
            s
            for s in root.iter("testsuite")
            if not any(child.tag in ("testsuite", "testsuites") for child in s)
        ]
        if not suites:
            raise ValueError("No test suites")
        counts = [0, 0, 0, 0]
        for suite in suites:
            values = [int(suite.get(k, "0")) for k in ("tests", "failures", "errors", "skipped")]
            if min(values) < 0 or sum(values[1:]) > values[0]:
                raise ValueError("Inconsistent counters")
            for i, value in enumerate(values):
                counts[i] += value
        return counts[0], counts[1], counts[2], counts[3]
    except (UnicodeError, ET.ParseError, ValueError) as error:
        raise TestReportError(
            "Malformed or unsafe JUnit XML; test results are unverified"
        ) from error


def _unpack_report(archive: bytes, name: str) -> bytes:
    try:
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as tar:
            result = None
            for member in tar:
                path = PurePosixPath(member.name)
                if (
                    result is not None
                    or path.is_absolute()
                    or ".." in path.parts
                    or path.as_posix() != name
                    or not member.isfile()
                    or member.issparse()
                    or not 0 <= member.size <= MAX_REPORT_BYTES
                ):
                    raise TestReportError("Unsafe or oversized JUnit archive member")
                file = tar.extractfile(member)
                if file is None:
                    raise TestReportError("JUnit archive contains no regular report file")
                with file:
                    result = file.read(MAX_REPORT_BYTES + 1)
                if len(result) != member.size or len(result) > MAX_REPORT_BYTES:
                    raise TestReportError("Incomplete or oversized JUnit report")
            if result is None:
                raise TestReportError("JUnit archive is empty")
            return result
    except (tarfile.TarError, EOFError, OSError) as error:
        raise TestReportError("Malformed JUnit archive") from error


# Fixed read-only controller code: no shell, caller-supplied script or writable files.
REPORT_READER = """
import os, stat, sys
try:
    fd = os.open(sys.argv[1], os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as report:
        if not stat.S_ISREG(os.fstat(report.fileno()).st_mode):
            sys.exit(65)
        data = report.read(8388609)
    if len(data) > 8388608:
        sys.exit(65)
    sys.stdout.buffer.write(data)
except OSError:
    sys.exit(66)
"""


def _exec_report(
    client: docker.DockerClient, container_id: str, report: str, deadline: float
) -> bytes:
    if time.monotonic() >= deadline:
        raise TimeoutError("Report retrieval deadline exhausted")
    logger.info(
        "JUnit archive unavailable; using fixed read-only exec container=%s", container_id[:12]
    )
    execution = client.api.exec_create(
        container_id,
        cmd=["python", "-c", REPORT_READER, report],
        user="1000:1000",
        workdir="/workspace",
        environment={"PYTHONDONTWRITEBYTECODE": "1"},
    )
    stream = client.api.exec_start(execution["Id"], stream=True)
    try:
        data = bytearray()
        for chunk in stream:
            if time.monotonic() >= deadline:
                raise TimeoutError("Report retrieval deadline exhausted")
            if len(data) + len(chunk) > MAX_REPORT_BYTES:
                raise TestReportError("JUnit report exceeds its bounded size limit")
            data.extend(chunk)
        status = client.api.exec_inspect(execution["Id"])
        if status.get("Running") or status.get("ExitCode") is None:
            raise TransportConnectionError("Incomplete read-only report execution")
        if status["ExitCode"] != 0:
            raise TestReportError("JUnit report missing, unsafe or unreadable")
        return bytes(data)
    finally:
        with contextlib.suppress(Exception):
            stream.close()


def _archive_once(container_id: str, report: str, deadline: float) -> bytes:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Report retrieval deadline exhausted")
    # A dedicated SDK session keeps the report timeout separate from command I/O.
    # This session is owned and closed by its reader, never shared across threads.
    client = docker.from_env(timeout=max(1, math.ceil(remaining)))
    stream = None
    try:
        try:
            stream, stat = client.api.get_archive(container_id, report, chunk_size=CHUNK_SIZE)
        except APIError as error:
            if not isinstance(error, NotFound) and error.status_code not in {400, 404, 501}:
                raise
            # Docker cp/archive cannot see some tmpfs mounts. Keep existing mounts;
            # only the fixed controller-generated path is read through exec instead.
            return _exec_report(client, container_id, report, deadline)
        if stat and (stat.get("linkTarget") or not 0 <= stat.get("size", -1) <= MAX_REPORT_BYTES):
            raise TestReportError("Unsafe or oversized JUnit report metadata")
        data = bytearray()
        for chunk in stream:
            if time.monotonic() >= deadline:
                raise TimeoutError("Report retrieval deadline exhausted")
            if len(data) + len(chunk) > MAX_ARCHIVE_BYTES:
                raise TestReportError("JUnit archive exceeds its bounded size limit")
            data.extend(chunk)
        return _unpack_report(bytes(data), PurePosixPath(report).name)
    finally:
        if stream is not None:
            with contextlib.suppress(Exception):
                stream.close()
        client.close()


def _bounded_archive(container_id: str, report: str, deadline: float) -> bytes:
    result: Queue[tuple[bytes | None, Exception | None]] = Queue(maxsize=1)

    def read() -> None:
        try:
            result.put((_archive_once(container_id, report, deadline), None))
        except Exception as error:
            result.put((None, error))

    # A socket timeout alone is per-read, so a dribbling stream can exceed it.
    # Bound the controller's entire wait too. There is no retry after this deadline;
    # at most one read-only daemon reader can remain until its SDK timeout/cleanup.
    threading.Thread(target=read, name="junit-archive-reader", daemon=True).start()
    try:
        data, error = result.get(timeout=max(0, deadline - time.monotonic()))
    except Empty as error:
        raise TimeoutError("JUnit archive retrieval wall-time exhausted") from error
    if error is not None:
        raise error
    assert data is not None
    return data


def _transient(error: Exception) -> bool:
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, (TransportTimeout, TransportConnectionError, TimeoutError)):
            return True
        if isinstance(current, APIError) and current.status_code in TRANSIENT_HTTP_CODES:
            return True
        current = current.__cause__ or current.__context__
    return False


def read_junit_report(
    container_id: str, report: str, timeout: float, attempts: int, job_deadline: float | None = None
) -> bytes:
    if not re.fullmatch(r"/tmp/autofix-[0-9a-f]{32}\.xml", report):
        raise TestReportError("Only a controller-generated JUnit report path is allowed")
    deadline = time.monotonic() + timeout
    if job_deadline is not None:
        deadline = min(deadline, job_deadline)
    last: Exception | None = None
    for attempt in range(1, attempts + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        started = time.monotonic()
        try:
            xml = _bounded_archive(container_id, report, deadline)
            # Parse before accepting retrieval; malformed XML is not transient.
            parse_junit(xml)
            if time.monotonic() >= deadline:
                raise TimeoutError("Report retrieval deadline exhausted")
            logger.info(
                "JUnit archive retrieved container=%s attempt=%s bytes=%s duration_ms=%s",
                container_id[:12],
                attempt,
                len(xml),
                int((time.monotonic() - started) * 1000),
            )
            return xml
        except Exception as error:
            last = error
            logger.warning(
                "JUnit retrieval failed container=%s attempt=%s error_type=%s duration_ms=%s",
                container_id[:12],
                attempt,
                type(error).__name__,
                int((time.monotonic() - started) * 1000),
            )
            if not _transient(error) or attempt == attempts:
                break
            delay = min(0.25 * attempt, max(0, deadline - time.monotonic()))
            time.sleep(delay)
    detail = type(last).__name__ if last else "deadline exhausted before retrieval"
    raise TestReportError(
        f"JUnit report retrieval failed ({detail}); test results are unverified"
    ) from last
