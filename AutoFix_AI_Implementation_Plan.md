> Historical design proposal. Current implemented scope, Databricks integration, baseline-first workflow and release checks are documented in [MVP1_RELEASE.md](MVP1_RELEASE.md).

# AutoFix AI — Implementation Plan
**Version:** 1.0 | **Date:** 8 December 2026 | **Companion:** AutoFix_AI_Design.md  
**Audience:** Kashyap and Claude Code | **Status:** Implementation-ready proposal

## 1. Target and rules for implementation
Implement the design in one repository from scratch. Build a working vertical slice first, then extend it. Target five hours of active coding using the existing Claude Code/FreeLLM setup, but allow more time for Docker, legacy dependencies, API quota or cloud tracking issues. Do not claim functionality before running it. No paid APIs, local LLM, vector database, SWE-bench, Langfuse, Modal, Django backend or fine-tuning. Use Gemini developer API, LangGraph, Git, Ripgrep, Tree-sitter, Docker, FastAPI, SQLite, Next.js/Tailwind, BugsInPy and hosted MLflow (DagsHub).

**Critical path:** real Gemini call → restricted tool exploration → failing reproduction → candidate patch → sandbox tests → retry or final status → persistent REST/SSE dashboard → BugsInPy independent grading → cloud MLflow.

Build locally on Windows with WSL2/Docker Linux containers if your Windows edition/build supports them; run Python backend in WSL or Windows, choose one consistent path convention. Do not install unrequested software or upgrade system packages automatically. Verify prerequisites and ask user only for credentials or decisions that genuinely block progress. Never put credentials in Claude prompts, tracked files or logs.

## 2. Preflight and accounts (0–30 min)
| Requirement | Check / action |
|---|---|
| Python | python --version; choose compatible 3.11+ host interpreter based on pinned SDKs |
| Git | git --version |
| Node | node --version; npm --version |
| Docker | docker version; docker info; check Linux engine and available RAM/storage |
| WSL (Windows) | wsl --status; wsl -l -v; confirm compatible environment |
| Ripgrep | rg --version (in repair tool image) |
| Gemini | Create/use free project key; check current API quota/model supports tool calling; run tiny request |
| DagsHub | Free individual account, create private noncommercial project, get token/tracking URI; verify remote metric + trace/artifact |
| Claude Code | Existing FreeLLM configuration; no runtime connection |

Don't assume free API quotas or underlying Claude model identity. 8 GB RAM: one active job/test container; close unused applications if necessary. Check storage; don't assume every BugsInPy task runs. Use approved lightweight fixture and only then curated benchmark task. No paid fallback.

### Environment template (never commit actual .env)
```dotenv
GEMINI_API_KEY=
GEMINI_MODEL=
MLFLOW_TRACKING_URI=
MLFLOW_TRACKING_USERNAME=
MLFLOW_TRACKING_PASSWORD=
MLFLOW_EXPERIMENT_NAME=autofix-benchmark-v1
MLFLOW_ENABLED=true
APP_DB_PATH=./data/autofix.db
APP_ARTIFACT_DIR=./data/artifacts
APP_WORKSPACE_DIR=./data/workspaces
FRONTEND_ORIGIN=http://localhost:3000
MAX_CONCURRENT_JOBS=1
MAX_REPAIR_ATTEMPTS=3
MAX_TOOL_CALLS=30
MAX_LLM_CALLS=20
JOB_TIMEOUT_SECONDS=600
TEST_TIMEOUT_SECONDS=120
SANDBOX_MEMORY=2g
SANDBOX_CPUS=2
SANDBOX_PIDS=128
```
Use environment-specific secret loading and validate required config. The browser must not receive the Gemini key or MLflow credentials. Keep .env, data/, node_modules, .venv and generated artifacts in .gitignore.

## 3. Repository layout
```text
autofix-ai/
  README.md
  docs/
    design.md
    implementation-plan.md
    benchmark-protocol.md
  .env.example
  .gitignore
  backend/
    pyproject.toml
    app/
      main.py
      config.py
      api/{jobs,benchmarks,health}.py
      domain/{schemas,status}.py
      db/{connection,repository,migrations}.py
      jobs/{queue,worker,events}.py
      agent/{state,config,graph,nodes,prompts,gemini,tools}.py
      repository/{github,manager,workspace,patches}.py
      sandbox/{runner,profiles,validation}.py
      benchmarks/{base,bugsinpy,runner,metrics}.py
      observability/{mlflow_client,outbox,redaction}.py
    tests/
      fixtures/buggy_python/
      unit/
      integration/
  sandbox/
    Dockerfile.tools
    profiles/
  benchmarks/
    manifests/dev.json
    manifests/eval.json
  frontend/
    app/{page,repair,jobs,benchmarks,experiments}/
    components/{JobForm,Timeline,DiffViewer,TestReport,Metrics,StatusBadge}.tsx
    lib/{api,sse,types}.ts
  scripts/
    preflight.*
    smoke_test.*
    run_benchmark.py
  data/  # ignored
```
Paths illustrative; use idiomatic package names and flatten files if it helps MVP. Do not substitute framework-only stubs for real functionality.

### Dependencies
Backend: fastapi, uvicorn, pydantic/settings, httpx, langgraph, langchain-google-genai (or verified Gemini adapter), mlflow 3.x, optionally dagshub SDK, pytest, pytest-asyncio, tree-sitter and tree-sitter-python where tools execute. Prefer standard sqlite3 and subprocess argv-based calls; choose compatible versions, pin lockfile after smoke tests. Ripgrep/Git/Python tool runtime in controlled container image; do not execute repository code on host. Frontend: Next.js, React, TypeScript, Tailwind, optionally a lightweight diff/chart component. Use npm lockfile. No heavy model dependencies.

## 4. Phase schedule (first five hours)
| Clock | Deliverables | Completion gate |
|---|---|---|
| 00:00–00:30 | Preflight, project scaffolding, env/config, Gemini request, MLflow connectivity check | Backend health and real API test |
| 00:30–01:30 | Repository manager, safe Docker tools, LangGraph plan/investigate/patch | Model finds code and proposes real diff |
| 01:30–02:30 | Reproduction, patch validation, tests, retry loop | Fixture repaired; fail → retry proven |
| 02:30–03:15 | SQLite, one-job worker, REST, SSE, MLflow adapter | Persisted job and events, safe telemetry |
| 03:15–04:15 | Next.js dashboard, live run, diff and test viewer | End-to-end browser flow |
| 04:15–05:00 | BugsInPy adapter first task, evaluation export, README/demo | Official task attempt with honest outcome; runnable docs |

If a timebox runs long, prioritize core tested repair and safety. Benchmark compatibility, comprehensive campaigns and refined experiments UI continue after MVP. Do not reduce isolation to meet time.

## 5. Phase A — Repository and tool foundation
1. Implement safe URL validation (public HTTPS GitHub only), resolve SHA, fetch exact source in trusted staging. Export source-only snapshot; no history or future fixes. Create synthetic Git baseline in volume.
2. Develop sandbox image and runner: controlled profiles, no arbitrary Dockerfiles or shell execution from model, non-root, no network at execution, no credentials or broad host bind mounts, limits and cleanup. Build dependencies separately with approved recipe.
3. Implement validated tool functions:
   - list_files, read_file, search_code via rg;
   - get_file_symbols, get_function, find_references via Tree-sitter and rg;
   - list_tests, create_regression_test (separate overlay before freeze);
   - apply_patch, get_git_diff, revert_patch, run_tests (trusted target IDs).
4. Validate file path before every operation, including symlink targets; bound outputs and command runtimes. For patch apply, check allowed source paths, size, no binary/symlink/test edits; use git apply --check, then apply.
5. Unit tests: malformed paths/URLs/args; oversized reads; exact vs ambiguous AST names; patch rejection; allowlisted target; no shell interpolation.
6. Gate: controller can list/read/search and extract function from fixture, apply a safe patch and execute tests in container, cannot escape workspace.

## 6. Phase B — Agent and repair loop
1. Create AgentConfig with variants A/B/C/D, limits, model ID and prompt version. Default live D.
2. Implement typed LangGraph state and deterministic routing. One Gemini model for plan/investigate/reproduce/patch; use explicit typed tool schemas. Return tool outputs back to Gemini. Reject unknown tools and malformed args. Store observable tool actions, not hidden reasoning.
3. Plan/investigate: begin with non-oracle initial context; model selects tools until enough evidence/budget.
4. Reproduce: generate or select regression test from behavior, run against original source, freeze test overlay. Record existing test baseline.
5. Generate candidate diff; count attempt at submission (even invalid patch); restore source to base, validate/apply, run permitted tests. Success only if meaningful tests pass. Failure feedback includes previous diff, bounded test failures and relevant code; no independent grading results.
6. Stop on success, three total candidates, cancellation, API/tool/token/wall-time budget. Test feedback enabled only in D; A–C produce one candidate.
7. Export final diff, test records, concise root-cause rationale, stats, status. If tests cannot run return unverified or infra error; no fake score.

### Minimal illustrative loop
```python
while state.attempt_count < config.max_repair_attempts:
    check_cancel_and_budget(state)
    diff = propose_candidate(state)  # Gemini
    state.attempt_count += 1
    restore_clean_source()
    result = validate_and_apply(diff)
    if result.ok and config.enable_test_feedback:
        result = run_frozen_development_tests()
        if result.meaningful_pass:
            break
    elif result.ok:
        break  # non-feedback benchmark variants
    state.last_test_result = sanitize(result)
    if not config.enable_test_feedback:
        break
freeze_final_candidate_and_evidence()
```
Implement as LangGraph conditional edges, not just a prompt. Keep invalid patch as failed attempt. Independent evaluation occurs outside this loop. For D, if reproduction was impossible, tests passing cannot guarantee bug resolution; label limited verification.

**Tests:** scripted mock model returns bad candidate then good candidate (expected two attempts); all candidates fail (expected exactly three); rate-limit/cancel/timeout/invalid patch; ensure disabled tool calls blocked; tests unchanged. Add real Gemini smoke run to distinguish mocked tests from live evidence.

## 7. Phase C — API, persistence and streaming
- SQLite migration for jobs, events, attempts, evaluations, campaigns, campaign_jobs, telemetry_outbox; WAL, foreign keys, short transactions.
- Single bounded worker queue with enqueue/cancel, timeouts and shutdown cleanup. Store state before publishing SSE. On restart mark interrupted jobs; no duplicate model calls.
- Implement endpoints from design: health, create/list/get/cancel job, SSE, patch download, benchmark tasks/run/results/comparison.
- SSE uses monotonic per-job event IDs, heartbeat, Last-Event-ID replay; reconnect does not spawn another job. Logs truncated/redacted; no absolute paths or tokens.
- Unit/integration tests for schema, DB state transitions, idempotent reconnect, cancel, artifact authorization/path validation.
- Bind FastAPI to localhost, configure explicit CORS. Keep API and MLflow keys on host.

## 8. Phase D — Cloud MLflow
Use DagsHub free hosting; no local server. Configure remote URI with env and test with MLflow 3.x client. Prefer private repo for logs, not public traces by default. Verify actual hosted trace support/version; otherwise store sanitized structured trace JSON as artifact. Never send raw secrets, full prompts/tool results or hidden test material by default.

1. Write telemetry interface with log_job, log_attempt, log_evaluation, log_campaign and trace span summary.
2. Log model, code/prompt revision, benchmark task ID/config, token metadata (unknown if absent), attempt counts, latency, results. Correlate job ID/remote run ID. Runs and traces are separate APIs. Manual sanitized spans or verified safe autolog; do not blindly enable full input capture.
3. Persist outbox for network errors, retry bounded with remote ID, surface integration status. Repair continues offline; no fake upload.
4. Gate: one metric and artifact visible remotely; confirm nested trace if supported. Test disabled/offline behavior and secret redaction.
5. Add link to remote experiment/run in dashboard. No credentials in URL.

## 9. Phase E — UI
1. Next.js/Tailwind shell with Overview, New Repair, Benchmark Lab, Experiments and job details.
2. New Repair form accepts HTTPS GitHub repo, ref, bug issue text/URL, expected behavior, supported profile. Submit real POST and navigate to job; no fake completion.
3. Job view subscribes to SSE and renders actual phase timeline, tool summaries, retry count and tests. Reconnect/replay; cancel; final patch review with downloadable diff. Distinguish no reproduction, unresolved, infrastructure error and tests passed.
4. Benchmark Lab selects curated ready task IDs and variants; show progress and honest errors. Comparison only available after independent evaluation.
5. Experiments renders measured counts, denominator, resolution rate, latency/tokens, per-task outcomes and MLflow link. Show unsupported/empty states instead of mock metrics.
6. Check responsive layout, contrast, keyboard form/error feedback, safe code rendering, long diff scrolling, API unavailable state.
7. Gate: run fixture from browser or controlled live public profile; refresh during execution without duplicate job; final patch downloadable.

## 10. Phase F — BugsInPy integration
BugsInPy is primary real-world benchmark. It has historical dependencies; one task at a time.

### Prepare curated task
- Clone/pin BugsInPy repo in trusted location. Inspect available projects/bug IDs and setup scripts; never run repository scripts on host. Start with one short test recipe compatible with 8 GB. The official example youtube-dl bug 2 is a candidate, not a guaranteed working task.
- Build isolated historical Python profile; use official framework checkout/compile/test within trusted evaluator environment. Record versions and failure logs.
- Obtain neutral natural-language issue description and expected behavior without developer fix or independent test details. Record issue URL/provenance; if unavailable, label curated descriptions transparently.
- Calibrate intended bug failure on buggy and success on fixed version; capture existing regression baseline. If calibration fails due to environment, task not ready.
- Export source-only buggy snapshot independent of evaluator checkout. Hide fix commit, reference diff and independent tests from tool context, repository history and trace.
- Evaluate frozen agent patch in new container with official bug tests and designated regression tests; report bug-test status separately if regression coverage is missing. Never feed independent failures to agent retries.
- Release reference diff to dashboard only after final evaluator result; no reuse in agent context.

### Manifest schema
```json
{
  "dataset": "BugsInPy",
  "dataset_revision": "<pinned commit>",
  "tasks": [
    {
      "task_id": "<project:bug_id>",
      "repo_url": "<public repo>",
      "buggy_sha": "<immutable sha>",
      "issue_text": "<neutral bug description>",
      "issue_source": "<public issue or curated provenance>",
      "profile_id": "<validated environment>",
      "ready": false
    }
  ]
}
```
Store evaluator-only metadata separately; never expose its filesystem to agent. Replace placeholders with real verified data, don't mark ready until calibrated.

### Benchmark runner interface
```text
python scripts/run_benchmark.py --manifest benchmarks/manifests/dev.json --variants D
python scripts/run_benchmark.py --manifest benchmarks/manifests/eval.json --variants A B C D
```
These are proposed CLI contracts to implement. Runner queues sequential jobs, freezes patch hashes, calls evaluator, persists report and MLflow telemetry; supports resume by task+variant with distinct run IDs for new experiments. Export JSONL, CSV and summary. Record infra errors; do not silently drop tasks.

### A–D configuration matrix
| Variant | Investigation tools | AST | Feedback | Attempts |
|---|---|---|---|---:|
| A | none; fixed deterministic context | no | no | 1 |
| B | list/read/rg | no | no | 1 |
| C | B + AST tools | yes | no | 1 |
| D | C + reproduction and test feedback | yes | yes | 3 |

Use same initial context, Gemini model, issue, source, test evaluator and task set. All variants receive independent evaluation; only D gets permitted development test feedback. C vs D combines two interventions (feedback and extra attempts). Keep evaluation set separate from development tasks where practical.

## 11. After MVP — comprehensive benchmark campaign
This is evaluation, not fine-tuning. No weight changes or GPU required.
- Smoke: 1–3 development tasks.
- Initial: 3–5 predetermined evaluation tasks × 4 configs = 12–20 runs.
- Comprehensive: 20–30 preselected tasks × 4 configs = 80–120 runs, plus environment calibration. Choose supported tasks before evaluating, disclose exclusions, repeat where feasible. Spread API calls over free quota days; no paid fallback. Run one job at a time.
- Track resolved/selected and resolved/gradable, regression failures among regression-tested tasks, patch apply rate, actual tokens, latency (agent and evaluator separately), tool calls, attempts, unknown values, infrastructure failures. Include sample size and task list. Report per-task paired results; no full BugsInPy claim from subset, no cherry-picking, acknowledge historical contamination risk.
- Publish a measured experiment table/plot and limitations in README. Compare B vs A (tools), C vs B (AST) and D vs C (feedback+budget). Optional later D with one attempt to isolate effect.
- Cost check: Gemini free model limits, DagsHub storage/experiment/tracing quotas. Stop at quota. Fine-tuning, semantic code search and Java support remain later.

## 12. Verification checklist and definition of done
| Test | Expected result |
|---|---|
| Gemini authentication/function call | Live request returns valid schema/tool result |
| Fixture original bug | Reproduction fails for intended reason |
| Fixture patched | Reproduction and regression pass, nonzero tests |
| Mock candidate retry | First fails, second succeeds, max three candidates |
| Malformed patch/path escape | Rejected without modifying outside job |
| Test tampering and shell injection | Rejected; frozen tests unchanged |
| Sandbox | No credentials, network or host filesystem; limits enforced |
| Failed environment | Infra error/unverified, never pass |
| Cancellation and timeout | Process/container stopped; state persisted |
| SSE reconnect | No duplicate job or events |
| MLflow offline | Local evidence persists; pending telemetry shown |
| BugsInPy calibration | Buggy fails, reference passes; record actual report |
| Evaluation isolation | No reference/hidden tests visible during agent repair |
| Benchmark comparison | Same manifest, actual denominators, no fabricated numbers |
| UI | Real job, timeline, final diff, test report and download |
| README | Clean setup commands, prerequisites, sample workflow, known limitations |

## 13. Release and handoff
Commit in logical phases (scaffold, sandbox/tools, graph, API/telemetry, frontend, benchmark adapter, docs/tests); never commit .env or raw job workspaces. Run backend tests, frontend typecheck/build, smoke real Gemini, Docker isolation checks and benchmark trial. Save dataset manifest and code revision necessary for reproducibility.

Suggested README: problem statement, architecture diagram, supported environment, setup/commands, demo, tools, test-driven loop, benchmark methodology, measured results, failures/limitations, security, roadmap. Record a short local screen capture showing actual issue, tools, test failure/retry, final diff and MLflow if available.

Resume bullets only after evidence exists:
- Developed a Gemini-powered LangGraph repair agent with repository exploration and sandboxed test-driven self-correction.
- Implemented repeatable BugsInPy evaluation across [actual task count] and compared tool calling, AST localization and test feedback configurations using hosted MLflow.
- Built a FastAPI/Next.js dashboard with SSE, persistent job history and patch review.
Replace placeholders with measured numbers; don't claim unsolved or infrastructure failures as successes.

## 14. Copy-ready Claude Code kickoff instruction
Read both design and implementation plan completely before modifying files. Treat them as the approved scope. Start with preflight and a small Python fixture; use the exact finalized stack. Implement incrementally, run tests at each phase, update checklist with actual results. Use Gemini only at runtime. Do not ask for paid services, adopt a vector database, introduce SWE-bench/Langfuse/Ollama/Modal or fine-tune models. Keep all repository execution inside restricted containers, separate BugsInPy evaluator from the agent, and never leak answer/test patch. Use one job at a time. If a legacy dependency or free API quota blocks a task, report the exact failure and progress on independent work. Do not fake any benchmark results. Produce runnable setup docs, tests, dashboard and a clear final report of completed, deferred and blocked items.

## 15. Primary references
- https://github.com/soarsmu/BugsInPy
- https://arxiv.org/abs/2401.15481
- https://ai.google.dev/gemini-api/docs/function-calling
- https://ai.google.dev/gemini-api/docs/pricing
- https://dagshub.com/docs/integration_guide/mlflow_tracking/
- https://dagshub.com/pricing/
- https://mlflow.org/docs/latest/genai/tracing/integrations/listing/langgraph/
- https://docs.docker.com/engine/containers/resource_constraints/
