# AutoFix AI Backend

FastAPI + LangGraph autonomous Python repair agent.

## Quick Start

```bash
cd backend
if (!(Test-Path ../.env)) { Copy-Item ../.env.example ../.env }
# Edit .env with your API keys

# Install dependencies
pip install -e .[dev]

# Build sandbox image
docker build -t autofix-tools:latest -f ../sandbox/Dockerfile.tools ../sandbox

# Run preflight checks
python scripts/preflight.py

# Start server
uvicorn app.main:app --reload --port 8000
```

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/health` | Authenticated component readiness |
| POST | `/api/jobs` | Create repair job |
| GET | `/api/jobs` | List jobs |
| GET | `/api/jobs/{id}` | Get job details |
| GET | `/api/jobs/{id}/events` | SSE event stream |
| POST | `/api/jobs/{id}/cancel` | Cancel job |
| GET | `/api/jobs/{id}/patch` | Download patch |
| GET | `/api/benchmarks/tasks` | List benchmark tasks |
| POST | `/api/benchmarks/runs` | Start benchmark campaign |

## Scripts

- `scripts/preflight.py` - System checks
- `scripts/test_mlflow.py` - Databricks MLflow connectivity
- `scripts/smoke_test_gemini.py` - Gemini API test
- `scripts/run_benchmark.py` - Run benchmark campaign

## Testing

```bash
pytest
pytest tests/unit/
pytest tests/integration/
```

## Environment Variables

See `.env.example` for all options.

Key variables:
- `GEMINI_API_KEY` - Required for agent
- `GEMINI_MODEL` - Use the existing configured model; verified deployment uses gemini-flash-lite-latest
- `DATABRICKS_HOST` - Databricks workspace URL
- `DATABRICKS_TOKEN` - PAT with mlflow scope
- `MLFLOW_EXPERIMENT_ID` - Numeric experiment ID

## Shared configuration and readiness

All backend entry points load the repository-root `.env` through `app.config`
before constructing MLflow/Databricks clients. Existing process environment
variables take precedence. Credentials use **DATABRICKS_HOST** and
**DATABRICKS_TOKEN**, including inside the MLFLOW-prefixed settings class.
Do not rename them to MLFLOW_DATABRICKS_HOST/TOKEN. No script rewrites `.env`.

From `backend/`, use the same virtual environment as the API:

```powershell
.\.venv\Scripts\python.exe scripts/test_mlflow.py
```

The smoke test returns nonzero if metrics, persisted traces, or artifact content
read-back fails. Trace verification runs in a child process with a 60-second
deadline. A local trace ID alone does not count as a successful upload. To resume
only artifact verification on a known smoke run (without another trace):

```powershell
.\.venv\Scripts\python.exe scripts/test_mlflow.py --artifact-run-id <run-id>
```

`GET /api/health` includes boolean checks plus `details` with measured statuses
and diagnostics. MLflow "Connected" means the remote experiment was read; it
does not assert trace/artifact permissions. Gemini "Configured" checks key
presence only. Disabled tracking is labeled "Disabled", not a successful check.
Docker readiness requires both the real CLI and Python SDK to reach a Linux
engine. If the engine cannot be reached, sandbox image presence is unknown;
"Engine unavailable" must not be interpreted as "image missing".

### Verified environment results (8 December 2026)

- Canonical root credentials loaded; remote metric and parameter read-back passed.
- Artifact upload, listing, download, and content comparison passed.
- Unity Catalog trace export returned HTTP 403: the existing token lacks the
  endpoint-required `all-apis` scope. No persisted trace was found. Token scopes
  were not changed; tracing remains blocked pending an explicit credential/access
  decision for that endpoint.
- Docker CLI and Python SDK were denied engine-pipe access in the Codex process.
  The running API independently reported HTTP 500 from the Docker Linux engine.
  Image presence could not be verified. No images or volumes were deleted.


## Production fixture repair and worker lifecycle

The backend starts one worker in its FastAPI lifespan. Job IDs are deduplicated
in the queue and claimed with an atomic queued-to-running SQLite update. Restart
marks interrupted running jobs failed rather than replaying model calls. Use one
Uvicorn process; stop it with Ctrl+C before starting another against the same DB.
Shutdown cancels the active job, stops only that job's sandbox, cancels queued
work, and waits for bounded provider calls to return.

Normal POST /api/jobs requests still require public HTTPS GitHub URLs.
POST /api/jobs/fixtures/off-by-one is a fixed diagnostic entry point: it accepts
no filesystem path or execution command and always submits Variant D. It copies
the built-in fixture unchanged, clones a disposable local Git repository, then
uses the production graph, Gemini adapter, Docker runner, worker, persistence,
SSE, and telemetry path. Original fixture/test files are never patched.

Existing tests are frozen and mounted read-only in each job container. Tool and
patch paths reject traversal, symlinks, test edits, and unsupported files.
The controller runs the full pytest suite before patching, resets source before
each cumulative candidate, counts rejected candidates, retries only within its
configured budget, and reruns regression tests before declaring tests_passed.
No reproduction failure means limited verification (unverified), even if tests
pass. Only the controlled pytest profile is currently enabled.

Start the backend in a regular PowerShell window:

```powershell
Set-Location 'D:\AutoFix_AI Project\backend'
$env:PYTHONIOENCODING = 'utf-8'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

In another PowerShell window:

```powershell
Set-Location 'D:\AutoFix_AI Project\backend'
.\.venv\Scripts\python.exe scripts/run_fixture.py --output data\fixture-evidence.json
```

The command prints a job ID and dashboard URL, observes that exact job without
mocking model responses, and writes JSON evidence. Success requires an original
failing baseline, real model/tool calls, AST localization, a nonempty generated
patch, meaningful final passing tests, and unchanged original fixture hashes.
A timeout can be resumed using --job-id; it never silently submits another job.

Application verification (deliberately buggy fixture tests are excluded):

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit tests/integration
Set-Location ..\frontend
npm.cmd run typecheck
```

Unit/controller tests replace external boundaries for deterministic branch
coverage. The run_fixture command does not replace Gemini or Docker.

Repair spans record actual local start/end times and parent relationships.
After repair, an isolated exporter uploads native MLflow spans with those
timestamps, metrics, test-report JSON, and sanitized patch artifacts. The export
and persisted-trace read-back share a 60-second process deadline. Export failure
does not change the repair outcome. Evidence and telemetry-status.json stay in
data/artifacts/<job-id>/, with error status instead of an invented cloud success.

### Windows execution permissions

A working Docker service in the normal backend process does not guarantee that
an assistant's restricted shell can open the same named pipe. Similarly, Git
initialization can work while clone fails when Git launches git-upload-pack via
its MSYS shell. Win32 error 5 creating a signal pipe is an execution-permission
failure; changing slash conventions alone did not resolve it in this session.
Check these in the same regular PowerShell window used to start the backend:

```powershell
docker version
docker image inspect autofix-tools:latest
.\.venv\Scripts\python.exe -c "import docker; c=docker.from_env(timeout=10); print(c.ping()); print(c.images.get('autofix-tools:latest').id); c.close()"
```

No Docker reset, image/volume pruning, or global permission changes are required
by this diagnostic workflow. If these fail in regular PowerShell too, retain
the exact error as a host prerequisite blocker.

### Verified autonomous fixture repair

Job `9b8c628f-aafc-4201-a96d-cc507745a9ca` completed with real
`gemini-flash-lite-latest` calls and Docker execution. Baseline: 3 passed,
2 failed. The first generated diff was rejected; model feedback produced an
applied second candidate. Development tests and the separate final regression
both passed all five unchanged tests. MLflow metrics, native traces and the
AI-generated patch artifact were uploaded and read back successfully.

The project-root `.env`, original deliberately buggy fixture and its expected
tests remain unchanged. Application controller tests use external doubles only
for deterministic branch coverage; the fixture runner uses actual providers.

### Runtime and dashboard behavior

The controller now runs `prepare -> reproduce (baseline) -> plan -> investigate`
before patch generation. Planning and the first investigation prompt receive the
actual development test targets and bounded failure output from that baseline.
Test output is labeled untrusted repository evidence. Independent grading
evidence is never supplied to the agent. AST localization remains mandatory for
Variants C/D, with the existing eight investigation rounds and job/tool/model/
repair limits unchanged. Baseline collection errors or empty runs stop before
any model request.

- Queued jobs recover on startup; interrupted running jobs fail explicitly.
  A per-database operating-system lease prevents two coordinators from sharing
  a live queue. Run one Uvicorn worker.
- Docker execution keeps its non-root user, read-only root filesystem,
  network isolation and existing resource limits. Patch bytes are transferred
  by a fixed container command into writable `/tmp`, not Docker archive upload.
- Original tool-call messages and metadata survive every phase. All calls
  receive one matched response before another provider invocation.
- Test XML is read completely up to an explicit 8 MiB report limit. Human/tool
  output remains bounded separately. Every retry restores tracked source and
  cleans untracked files inside the disposable job container.
- Settings are read only. Job search, status filtering, pagination, real
  experiment refresh/CSV, accurate retry/tool/patch events and late telemetry
  updates are connected. Unsupported test profiles are disabled in the form.
- `APP_DB_PATH`, `APP_ARTIFACT_DIR` and `APP_WORKSPACE_DIR` are explicit aliases;
  relative values resolve from `backend/`, independently of the launch directory.
- Same-repository GitHub issue URLs are fetched before queue submission.
- A durable outbox exports recorded operations in a bounded child process,
  retries at most three times, and preserves actual remote run/trace identifiers.
  Recorded metrics and parameters are sent in one synchronous batch. Trace IDs
  are checkpointed after root completion and flushing. A pending retry remains pending in the dashboard. Failed delivery never
  becomes a fake synced record or changes the repair outcome.

### Investigation context limits

The baseline report stays complete in job evidence. The planning prompt carries
one compact traceback/assertion excerpt; investigation references that original
turn instead of repeating the pytest session log. The system instructions follow
the baseline-first graph and require real AST localization for C/D.

Source reads default to 60 lines and at most 5,000 characters; explicit ranges
remain bounded to 200 lines. Truncation and continuation fields identify what was
actually returned. Searches expose at most 12 matches and directory listings 60
files. Tree-sitter symbol lookup filters and paginates inside Docker before JSON
serialization; exact function lookup no longer serializes the entire module's
symbol list. Numbered function excerpts report both their returned end and full
AST symbol end. No AIMessage or thought signature is rewritten or dropped.
Request debug logs include content lengths, roles and tool IDs, never source text.
Qualified AST names such as `Class.method` resolve precisely; ambiguous bare names
still fail. Identical source excerpts from completed real reads reference the
original matched tool response instead of repeating its body. Every requested
read still executes and receives a response; original messages remain intact.
At the eighth completed investigation round, a satisfied AST gate can proceed to
patching using the recorded source evidence, without spending a separate prose
turn. No conclusion is fabricated; absent AST evidence still terminates in failure.
The 50,000-token gate and all existing attempt/call/time/isolation limits remain.
Investigation reserves 25,000 of that existing cap for patching. Before another
request, a conservative forecast based on the previous request plus a safety
margin decides whether investigation must stop. It proceeds only with valid AST
evidence; missing localization still fails. Output allowance is capped at 4,096
(and honors smaller configured caps). Forecasts are estimates, not reported usage;
actual provider usage and the existing total-token guard remain authoritative.
Per-request actual usage and reservation decisions are saved in the job and
MLflow test report. Patch generation binds `tool_choice="apply_patch"` (Gemini
`ANY` with only that allowed function). New candidate test feedback is delivered
once in a fresh patch instruction; baseline, prior diffs, and application errors
are referenced in existing history rather than copied. Original AI messages,
metadata, signatures and matched tool responses remain unchanged.


Before patch application, content hashes cover the complete disposable source
snapshot outside `.git`, without following repository symlinks. Restore compares
all baseline files, rejects changed tests, checks out changed paths against the
pinned Git reference, cleans only the job workspace inside Docker, and verifies
the complete restored snapshot. This avoids a full container Git stat scan over
a Windows bind mount without disabling content checks or raising its deadline.
Candidate diffs are persisted before application and exported separately from
validated final patches, so an infrastructure failure cannot erase the proposal.
Snapshot initialization force-indexes the original copied files, including tracked
upstream files that also match `.gitignore`, so cleanup cannot erase baseline files.
Patch-phase navigation requests receive explicit unavailable-tool responses and
explanatory text does not consume a repair attempt. The patch-request loop remains
bounded by the existing model/tool/token/time budgets and preserves original turns.
SSE responses set `no-transform` to prevent proxy compression from buffering
small live progress events.

### Supported dependency environments

The default image supports the built-in Python 3.11 pytest fixture. Static
`requirements.txt`/`pyproject.toml` requirements are inspected inside Docker.
Already-installed packages are reused; missing packages can use trusted offline
wheels in `/opt/wheels`. Dynamic/URL requirements and unavailable wheels produce
an explicit environment error. Prepare a pinned `SANDBOX_IMAGE` for projects
requiring native dependencies or additional setup; `/tmp` remains `noexec`.
No repository setup or BugsInPy test commands execute on the host.

### Benchmark calibration

The development manifest pins upstream BugsInPy revision and real buggy/fixed
commits. On 9 December 2026, `youtube-dl:2` passed actual Docker calibration and
was marked ready: buggy revision 1 failed (24.186 s), fixed revision 1 passed
(17.061 s), identical test-file hashes and Docker image. The configured image
ran Python 3.11.18; the historical metadata specifies Python 3.7.0. This verifies
compatibility for the recorded image, rather than reproducing that historical
environment. Readiness requires a matching successful schema-2 calibration
report bound to task metadata and Docker image ID.
The held-out manifest is intentionally empty until separately curated; development
tasks are not presented as an independent evaluation set.

Run from a normal PowerShell window with Docker running:

```powershell
Set-Location 'D:\AutoFix_AI Project\backend'
.\.venv\Scripts\python.exe -X utf8 scripts/run_benchmark.py --manifest ../benchmarks/manifests/dev.json --calibrate youtube-dl:2
```

Calibration follows the pinned BugsInPy `run_test.sh` selection, represented as
`test/test_InfoExtractor.py::TestInfoExtractor::test_parse_mpd_formats`.
The previous whole-repository pytest invocation collected unrelated tests and
hit the sandbox deadline. Trusted manifest selectors now constrain calibration
and independent grading; benchmark repair uses the complete InfoExtractor test
file for development feedback. Live repair retains its full-suite default.
Sandbox network restrictions and the command deadline are unchanged. Reports
persist each stage and retain timeout command summaries and partial output.

After updating the backend source, stop its existing process with Ctrl+C and
restart before launching a benchmark campaign so it loads the new test scope:

```powershell
Set-Location 'D:\AutoFix_AI Project\backend'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

The calibration CLI loads source afresh and does not require a backend restart.

Development workspaces provision the same pinned upstream public regression test
bytes used in calibration, verify their hashes against the successful report,
and commit that test set into the disposable baseline before read-only sandbox
freezing. The fixed implementation is never copied into agent source. The old
buggy-revision test file alone passes without reproducing bug 2; a calibrated
benchmark now stops before model calls if its baseline has no failing tests.
Neither the agent nor a generated patch can change the provisioned assertions.

Review actual calibration results and environment compatibility before setting
that curated task's `ready` field to true. Submission rejects uncalibrated tasks
with an explanatory HTTP 409. Calibrated campaigns use the production queue;
after repair, a fresh Docker workspace grades the frozen patch against independent
test files. Grader results never feed back to Gemini. Only real persisted child
results populate experiment metrics and CSV output.

### Checks

```powershell
Set-Location 'D:\AutoFix_AI Project\backend'
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check app scripts tests/unit tests/integration conftest.py
.\.venv\Scripts\python.exe -m mypy app
.\.venv\Scripts\python.exe -m pip check
Set-Location ../frontend
npm.cmd test
npm.cmd run typecheck
npm.cmd run lint
```

Ruff excludes generated data and protected target fixtures. CLI printing and
numeric test expectations have scoped exceptions; deliberate lazy imports,
stable persistence signatures and bounded state machines have local documented
exceptions. Strict mypy remains enabled. Run the production frontend build from
normal PowerShell; the restricted assistant shell denies Next worker spawning
with `spawn EPERM`.


JUnit XML uses Docker get_archive with a fixed read-only Python exec fallback for
archive-inaccessible tmpfs mounts, never the general command-killing watchdog.
REPORT_RETRIEVAL_TIMEOUT_SECONDS (default 30, maximum 120) is one shared retrieval
budget across REPORT_RETRIEVAL_MAX_ATTEMPTS (default/maximum 3), capped by the
remaining job deadline. Only transient transport/daemon failures are retried.
Missing, malformed or unsafe reports fail as infrastructure errors; pytest and
patch generation are never repeated to retrieve a report. Tar/XML are parsed in
memory with an 8 MiB report cap; links, other paths, DTDs and entities are rejected.
Restart the backend to load changes. Existing environment files need no edits.


## Reproduce the tested Windows backend environment

Use Python 3.11 in a fresh venv. From backend/: 
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock-windows-py311.txt
.\.venv\Scripts\python.exe -m pip install -e . --no-deps
.\.venv\Scripts\python.exe -m pip check
```
Do not overwrite an existing active venv. This lock records tested runtime and
development packages; Docker tool dependencies remain pinned in its Dockerfile.
A fresh installation has not been performed over the user's working environment.

## Read back recorded MLflow metrics without another repair

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/verify_repair_metrics.py --settings ..\.env.deployment.local --job-id <existing-job-uuid>
```
The default is cloud read-only. `--backfill` adds only missing metrics derived
from that job's existing report to its existing run. It refuses mismatched values;
it does not create runs, call Gemini, replay tools or change repair outcomes.
Job API observability exposes local measurements and the correct live/main
experiment link without making a cloud request on every dashboard poll.
# Real GitHub repair verification

Run a single calibrated Variant D repair from a normal local PowerShell shell:

```powershell
Set-Location 'D:\AutoFix_AI Project\backend'
.\.venv\Scripts\python.exe -X utf8 scripts/verify_github_repair.py --task-id youtube-dl:2
```

Docker Desktop must be running. This operator-only CLI uses the production queue,
agent, real Gemini, Docker and independent evaluator, with unchanged budgets.
Each invocation creates a separate `data/repository-verification/<uuid>` database
and artifact/workspace directories; it exposes no HTTP listener and refuses demo
or deployment mode. It does not change the deployed fixture-only policy. The
printed evidence includes baseline/final tests, frozen test hashes, actual tool
calls and remote MLflow readback. A finished unresolved benchmark exits nonzero.
Only a verified patch passing both regression and independent evaluation is a
successful repair. The target source and tests must never be manually patched.

