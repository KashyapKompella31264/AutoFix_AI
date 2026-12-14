# MVP1 release scope and acceptance

This document describes the implemented application. The original design and
implementation plan remain historical proposals; Databricks replaced the proposed
DagsHub tracking host and the controller now reproduces baseline before planning.

## Supported release scope

Private, single-worker Python repair demo on Vercel + a Windows laptop backend +
Cloudflare Quick Tunnel + local Docker. DEMO_MODE accepts only the existing
trusted off-by-one fixture, fixed Variant D. General public multi-user repository
execution is not the deployed release scope. Local non-demo APIs retain supported
public GitHub repair and calibrated benchmark paths.

Only controlled pytest execution is supported. Arbitrary custom commands and
unittest profiles are not accepted by the API. Dependencies must already exist in
the prepared offline image or its approved wheel cache; there is no network in
repair containers. New regression-test generation is not wired into the active
controller and is not claimed for this release. The existing tests remain frozen.

Repair order: prepare exact source -> baseline -> plan -> investigate (AST for
C/D) -> propose cumulative diff -> validate/apply -> tests -> bounded feedback
retry -> final regression. A passing test suite is reported as tests_passed, not
universal correctness. Historical benchmark outcomes are kept honestly; the
held-out manifest is empty and no benchmark resolution rate is claimed.

## Metric definitions and where to find them

Job details expose recorded local measurements, independently from cloud export.
Demo Experiments shows repair jobs; non-demo Experiments retains benchmark views.
The API includes an observability object on GET /api/jobs/{id}. It makes no cloud
call on each poll. The Databricks link uses the job's recorded experiment, including
MLFLOW_LIVE_EXPERIMENT_ID when used, rather than assuming the default experiment.

| Metric | Measurement |
|---|---|
| latency_ms | Recorded worker job wall time, milliseconds, including grading when applicable |
| attempts | Submitted patch candidates; invalid candidates count |
| llm_calls | Model requests, including requests that failed |
| tool_calls | Requested tool calls; not a claim every request executed successfully |
| input/output/total_tokens | Provider-returned usage summed across responses; missing usage omitted |
| baseline_tests_* | Recorded baseline pass/fail/error/skip counts |
| final_tests_* | Recorded final regression counts, absent when no final tests ran |
| development_tests_passed | Binary final meaningful_pass result; not the number of passing tests |
| repair_verified | Outcome-based verification flag; unverified is not verified repair |

Known zeros remain zero. Unknown counts/durations remain unavailable rather than
being synthesized as zero. Local display uses the same metric extraction function
as the cloud exporter. Export status does not change repair outcome. Metrics are
checked against remote readback; exporter failures remain isolated and retried by
the existing outbox. Existing runs can be checked and missing recorded measurements
backfilled without replaying the agent using scripts/verify_repair_metrics.py.

## Version-pinned setup

Use Python 3.11 on Windows. Do not overwrite an active working venv.

```powershell
Set-Location 'D:\AutoFix_AI Project\backend'
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock-windows-py311.txt
.\.venv\Scripts\python.exe -m pip install -e . --no-deps
.\.venv\Scripts\python.exe -m pip check
Set-Location '..\frontend'
npm.cmd ci
```

The Python file snapshots exact versions from the passing environment, including
development tools, and avoids editable paths/index credentials. It is version
pinned, not wheel-hash locked. A separate clean-machine install has not been
performed over the user's existing environment. Docker tool dependencies remain
pinned by sandbox/Dockerfile.tools. The checked-in npm lockfile governs the frontend.

## Local checks before the user's eventual redeploy

```powershell
Set-Location 'D:\AutoFix_AI Project\backend'
.\.venv\Scripts\python.exe -m pytest tests/unit tests/integration
.\.venv\Scripts\python.exe -m ruff check app scripts tests
.\.venv\Scripts\python.exe -m mypy app
.\.venv\Scripts\python.exe -m pip check
Set-Location '..\frontend'
npm.cmd test
npm.cmd run typecheck
npm.cmd run lint
npm.cmd run build
```

Next worker spawning is denied in the assistant's restricted shell. A failed
spawn is an execution blocker, not a passing build. Build in normal PowerShell.

## Browser acceptance checklist

Use the isolated local verification process first; the user handles final
redeployment and Vercel/tunnel configuration separately in DEPLOYMENT.md.

1. Anonymous deployed page/API access is denied; configured login succeeds.
2. New Repair in demo mode shows only the trusted fixture. Direct arbitrary input
   is denied even if the form is bypassed. A second active repair is rejected.
3. Job history/detail load actual persisted events, attempts, diff and test counts.
4. Polling merges replay/late terminal/telemetry events without duplicates and
   recovers from an initially offline backend. Local SSE retains its fallback.
5. Recorded metrics show the known successful job's real values, measured zeros,
   unavailable data and the correct cloud export status. Databricks link uses
   the actual recorded run and experiment. No cloud secret is exposed.
6. Final patch download returns the recorded validated diff; rejected patches
   cannot be downloaded as a successful final patch.
7. Cancellation and test/report timeouts preserve accurate status; malformed or
   missing JUnit results cannot produce repair success. Cloud outages do not kill jobs.
8. Backend/tunnel offline and Gemini quota/unavailable failures have clear messages.

Unit/integration and server-rendered component tests cover those transitions.
Actual browser checks and cloud readback results belong in the accompanying
verification report; this checklist itself is not proof of execution.

## Known limits

One shared private demo login, not multi-tenant accounts. Keep credentials on the
backend or Vercel server, never NEXT_PUBLIC_. The explicitly opted-in short demo
password is weak; strong passwords remain the default policy. API quotas, laptop
sleep, tunnel URL rotation and Docker daemon delays remain external failure modes.
No automatic PR/merge, embeddings, fine-tuning, paid fallback or claim of general
repository repair reliability. Patch-header stripping now uses one validated,
explicit Git strip level for prefixed or plain paths; a real repository repair
must still pass final tests and independent evaluation. Git recounts hunk lengths
without changing edits, and still checks the original source context. Invalid model
proposals and broad benchmark reliability remain follow-up work.
