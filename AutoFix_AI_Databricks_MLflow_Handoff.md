# AutoFix AI — Databricks MLflow Implementation Handoff

**Date:** 8 December 2026
**Audience:** Claude Code implementation agent
**Scope:** Steps 4–6 of the Databricks setup, followed by integration into the agreed AutoFix AI architecture.

## 1. Decision and precedence

Read this addendum alongside `AutoFix_AI_Design.md` and `AutoFix_AI_Implementation_Plan.md`. Wherever those documents mention DagsHub, replace that hosting provider with Databricks Free Edition. Keep the existing MLflow 3.x SDK, SQLite telemetry outbox, benchmark strategy and observability design. Do not change the repair agent, BugsInPy, Gemini, FastAPI, Next.js, Docker or other approved components.

The user has created a Databricks Free Edition workspace and will supply credentials and experiment details manually. Do not create paid resources, request secrets in chat, create a cluster, start a Databricks notebook or deploy a model for this integration. No local MLflow server or Langfuse. Databricks only receives tracking data from the host-side application.

Remote logging is not yet verified. Treat successful metrics, traces and artifact uploads as separate capabilities, not assumptions.

## 2. Step 4 — Environment and dependencies

Inspect the project structure first. Use its existing dependency manager, virtual environment, settings module and environment loading conventions. Add compatible, pinned/resolved versions of:

- `mlflow>=3,<4`
- `databricks-sdk`
- `python-dotenv` (if not already present; use existing settings loader if equivalent)

For a standalone Windows PowerShell smoke-test environment:

```powershell
python -m pip install "mlflow>=3,<4" databricks-sdk python-dotenv
```

Add these entries to the existing backend `.env.example` (never overwrite an existing real `.env`):

```dotenv
# User supplies these values locally.
GEMINI_API_KEY=
DATABRICKS_HOST=
DATABRICKS_TOKEN=
MLFLOW_TRACKING_URI=databricks
MLFLOW_EXPERIMENT_ID=
MLFLOW_ENABLED=true
# Optional: separate experiment ID for live repairs.
MLFLOW_LIVE_EXPERIMENT_ID=
```

- DATABRICKS_HOST is the HTTPS workspace origin only; omit paths and query parameters.
- DATABRICKS_TOKEN is the user-generated Databricks personal access token; start with the scoped `mlflow` permission, valid for the selected lifetime.
- MLFLOW_EXPERIMENT_ID is the numeric workspace experiment ID shown in the experiment URL or UI. Use the experiment ID rather than assuming a /Shared path.
- Use the existing Gemini API variable if the main project already defines a different canonical name.
- User will fill the actual values later. Do not ask for them before implementing.
- Ensure `.env`, local credential files, temporary workspaces and secrets are ignored by Git. Never expose tokens in logs, API output, traces, browser code, container environment, test output or subprocess commands.
- Credential absence means cloud tracking is unconfigured, not a failure of the repair system. Respect `MLFLOW_ENABLED=false`.

## 3. Step 5 — Standalone smoke test

Implement a callable script using the actual repository layout (suggested: `scripts/test_mlflow.py`). Run only after the user has populated their environment. The following is a reference implementation; adapt imports/path resolution to existing project settings, pin versions and verify supported API signatures.

```python
import os
from pathlib import Path
import tempfile

import mlflow
from dotenv import load_dotenv

load_dotenv()

required = ("DATABRICKS_HOST", "DATABRICKS_TOKEN", "MLFLOW_EXPERIMENT_ID")
missing = [name for name in required if not os.getenv(name, "").strip()]
if missing:
    raise SystemExit("Missing environment variables: " + ", ".join(missing))

if os.getenv("MLFLOW_ENABLED", "true").lower() != "true":
    raise SystemExit("MLflow tracking disabled")

mlflow.set_tracking_uri("databricks")
experiment_id = os.environ["MLFLOW_EXPERIMENT_ID"].strip()
mlflow.set_experiment(experiment_id=experiment_id)

# Check 1: remote metrics and parameters
with mlflow.start_run(run_name="autofix-connection-test") as run:
    mlflow.log_param("smoke_test", "true")
    mlflow.log_param("provider", "Gemini")
    mlflow.log_metric("test_success", 1)
    run_id = run.info.run_id

client = mlflow.tracking.MlflowClient()
assert client.get_run(run_id).data.metrics["test_success"] == 1
print("PASS: remote metrics round-trip; run_id=" + run_id)

# Check 2: manual trace (only synthetic, non-sensitive inputs)
@mlflow.trace
def synthetic_tool():
    return "synthetic tool result"

@mlflow.trace
def synthetic_agent():
    return synthetic_tool()

synthetic_agent()
# This flushes queued exports; verify actual delivery in the UI.
mlflow.flush_trace_async_logging()
print("Trace submitted; verify both spans in the Traces tab.")

# Check 3: artifact upload/read-back
with tempfile.TemporaryDirectory() as directory:
    path = Path(directory) / "smoke-test.txt"
    path.write_text("autofix synthetic artifact", encoding="utf-8")
    client.log_artifact(run_id, str(path), artifact_path="smoke")
    files = client.list_artifacts(run_id, "smoke")
    assert any(item.path == "smoke/smoke-test.txt" for item in files)
    download_dir = Path(directory) / "download"
    download_dir.mkdir()
    downloaded = client.download_artifacts(
        run_id, "smoke/smoke-test.txt", str(download_dir)
    )
    assert Path(downloaded).read_text(encoding="utf-8") == "autofix synthetic artifact"
print("PASS: artifact round-trip")
```

Run from the backend/project environment:

```powershell
python scripts/test_mlflow.py
```

The script uses synthetic data and makes zero Gemini calls. In the final implementation, isolate the three checks so an artifact or trace exception does not hide a successful metrics result. Report pass/fail/pending individually; print only sanitized exception categories and troubleshooting hints. Trace delivery must be confirmed from the Traces UI (or explicitly queried via a compatible API), not merely inferred from decorator success.

## 4. Step 6 — Verify in Databricks

Open the configured experiment in the Databricks UI:

- Runs: find `autofix-connection-test`, confirm provider=Gemini and test_success=1.
- Traces: confirm synthetic_agent and its nested synthetic_tool span.
- Artifacts: confirm smoke/smoke-test.txt exists and contains only synthetic content.

Record the actual verification result. No paid compute or model serving required for ordinary remote tracking. Free Edition limits and scoped token permissions can vary; a failure is not evidence of successful logging.

## 5. Production integration in AutoFix AI

Suggested structure (adapt to existing design rather than duplicating modules):
- Backend config: typed settings, provider-independent tracking interface.
- Observability service: initializes MLflow once on the host, sanitized trace/metric construction, artifact export, safe remote run URL.
- SQLite outbox: durable pending telemetry, attempt counter, retry time, remote IDs and error category.
- Agent and benchmark hooks: call observability service at node, tool, attempt and job/campaign boundaries.
- Dashboard: existing SQLite API/SSE data plus best-effort remote tracking status and link.

### Experiment and run hierarchy

Use MLFLOW_EXPERIMENT_ID for benchmark runs. If MLFLOW_LIVE_EXPERIMENT_ID is set, use it for live repairs; otherwise use the primary experiment and tag mode=live. Avoid creating additional cloud experiments implicitly.

Use one parent run per campaign/configuration and child runs for individual BugsInPy tasks. Create explicit parent/child relationships and IDs; avoid relying on a shared global active run across threads. Individual live jobs have their own runs. Tag local job ID, campaign ID, task ID and configuration; make correlation with traces explicit through supported trace metadata/tags. Store run IDs in SQLite. Do not expose hidden evaluator information before the final patch is frozen.

### Metrics and parameters

| Type | Fields |
|---|---|
| Parameters/tags | actual Gemini model ID, mode, variant A–D, base SHA, benchmark revision, prompt/code version, attempt/tool budget |
| Numeric metrics | elapsed time, tool calls, candidate count, token counts if provided, patch application, test counts, independent resolution, regression results |
| Campaign summary | selected, graded, resolved, unresolved, infrastructure errors, cancelled, per-variant resolution rate and latency |
| Artifacts | sanitized patch, structured test summaries and CSV/JSON evaluation reports when safe |
| Traces | controller phases, LLM call duration/outcome/token usage, tool name/outcome/elapsed time, candidate attempt, development test phase, final status |

Use actual model usage from provider metadata; missing is unknown, not fabricated zero. Independent evaluator outcomes at completion only. Never claim repair success solely based on telemetry or a nonzero number of tests. Separate live verification from independently graded benchmark resolution.

### Manual tracing, privacy and security

Prefer explicit sanitized spans over blanket auto-instrumentation that may capture prompts/source/test output. Never attach raw LangGraph state, arbitrary tool arguments, full repository contents, request headers, secrets, hidden tests, developer reference patches or private reasoning. Log only bounded allowlisted fields. For permitted patches/log excerpts, redact and size-limit before upload; if a redaction check fails, keep the artifact local and record the reason. No tracking credentials in Docker repair/evaluator containers.

Do not hardcode secrets, log full exceptions containing request headers, or expose tokens to Next.js. Do not change the benchmark agent's inputs or tool capabilities to support observability. The hosted service must not become a hidden test oracle.

## 6. Reliability and troubleshooting

- SQLite remains the authoritative application store. Telemetry runs asynchronously/best-effort and must not block repair, cancellation or dashboard access. If cloud configuration is missing, store locally and mark status unconfigured or disabled as appropriate.
- Persist pending telemetry in existing outbox; bounded backoff for transient errors, no infinite retry. Preserve remote run IDs and correlation keys; reconcile uncertain creates before retrying and prevent duplicate runs/artifacts where possible. Stop retrying authorization errors until configuration changes. Do not replay raw sensitive content.
- Use separate status for metrics/traces/artifacts: pending, synced, unavailable, failed, disabled. If native trace upload fails, store sanitized structured trace events locally and upload a permitted JSON artifact when supported; clearly identify fallback, not native tracing.
- For HTTP 401 check workspace host/token validity and expiry. For 403 check the precise denied endpoint's documented API scope and experiment permission. Ask the user to add only the narrowly required scope; do not grant all-apis by default. For 404 validate experiment ID/workspace. For 429/5xx respect rate limits and backoff. Do not switch to paid services.
- Provide a readiness summary from /health without exposing tokens. Only return experiment/run links after verifying their workspace origin and ID.

## 7. Acceptance criteria / implementation sequence

1. Add dependencies, settings, .env.example and ignores without modifying actual credentials.
2. Create standalone smoke script and mocked unit tests; incomplete credentials must not prevent local app start.
3. Implement remote client/outbox interface and sanitized event/metric construction.
4. Wire the service into agent, benchmark evaluator and dashboard using existing architectural boundaries.
5. Test simulated missing config, 401/403, provider downtime, retry/idempotency and sanitizer behavior; tests should require no Databricks account or Gemini quota.
6. Once user fills .env, run the smoke script with their permission and confirm remote metrics, traces and artifact independently. Do not mark remote integration verified before that.
7. Run one supported local repair, then a curated BugsInPy task if available; verify cloud tracking corresponds to actual persisted results, and verify that disabling tracking does not change behavior.
8. Update setup README and DagsHub references to Databricks Free Edition. Document verified SDK versions, actual smoke outcomes, limitations and remaining blockers. Keep the five-hour MVP scope; defer comprehensive evaluation campaign and fine-tuning.

## Official references

- Remote MLflow configuration: https://docs.databricks.com/aws/en/mlflow/tracking-server-configuration
- Workspace experiments: https://docs.databricks.com/aws/en/mlflow/experiments
- API scopes: https://docs.databricks.com/api/workspace/scopes
- Free Edition limitations: https://docs.databricks.com/aws/en/getting-started/free-edition-limitations
- Trace UI: https://docs.databricks.com/gcp/en/mlflow3/genai/tracing/observe-with-traces/ui-traces

**Instruction to Claude Code:** Implement the configuration, smoke test and tracking integration without real credentials. Leave empty placeholders for Kashyap to populate manually. Report which tests are completed and which require live credentials. Prioritize a functioning agent over optional cloud telemetry, and do not alter unrelated project decisions.
