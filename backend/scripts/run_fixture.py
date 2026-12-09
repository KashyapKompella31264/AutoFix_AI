#!/usr/bin/env python
"""Run the fixed fixture through the production API worker, with real Gemini and Docker."""

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--output", type=Path, default=Path("data/fixture-evidence.json"))
    parser.add_argument("--job-id", help="Observe an existing job without submitting another")
    args = parser.parse_args()
    fixture = Path(__file__).resolve().parents[1] / "tests/fixtures/buggy_python"
    files = [fixture / "off_by_one.py", fixture / "test_off_by_one.py"]
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}

    def request(path, method="GET"):
        with urlopen(Request(args.api + path, method=method), timeout=60) as r:
            return json.load(r)

    job_id = args.job_id or request("/api/jobs/fixtures/off-by-one", "POST")["job_id"]
    print("job_id=" + job_id, flush=True)
    print("Dashboard: http://localhost:3000/jobs/" + job_id, flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + args.timeout
    last = 0
    while time.monotonic() < deadline:
        try:
            job = request("/api/jobs/" + job_id)
        except (TimeoutError, OSError) as error:
            print(
                f"Observer request failed: {type(error).__name__}; "
                "retrying existing job, never resubmitting",
                flush=True,
            )
            time.sleep(2)
            continue
        for event in job.get("progress", {}).get("events", []):
            if event["id"] > last:
                print(
                    f"{event['id']} {event['event']} " + json.dumps(event["data"])[:1500],
                    flush=True,
                )
                last = event["id"]
        evidence = {
            "job_id": job_id,
            "job": job,
            "original_fixture_sha256": before,
            "original_fixture_unchanged": all(
                hashlib.sha256(p.read_bytes()).hexdigest() == before[p.name] for p in files
            ),
        }
        args.output.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
        if job["status"] in ("finished", "failed", "cancelled"):
            result = job.get("result") or {}
            if result.get("telemetry", {}).get("status") == "pending":
                time.sleep(2)
                continue
            success = (
                job["outcome"] == "tests_passed"
                and result.get("baseline_result", {}).get("failed", 0) > 0
                and result.get("final_test_result", {}).get("meaningful_pass")
                and bool(result.get("final_diff"))
                and result.get("ast_localized")
                and result.get("tool_call_count", 0) > 0
                and result.get("llm_call_count", 0) > 0
                and evidence["original_fixture_unchanged"]
            )
            print("VERIFIED_REPAIR_SUCCESS" if success else "REPAIR_NOT_VERIFIED", flush=True)
            print("Evidence: " + str(args.output.resolve()), flush=True)
            return 0 if success else 1
        time.sleep(2)
    print("Observation timed out; job may still be running. Resume with --job-id " + job_id)
    return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
