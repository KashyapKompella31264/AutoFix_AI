> Historical design proposal. Current implemented scope, Databricks integration, baseline-first workflow and release checks are documented in [MVP1_RELEASE.md](MVP1_RELEASE.md).

# AutoFix AI — System Design
**Version:** 1.0 | **Date:** 8 December 2026 | **Status:** Approved scope / proposed implementation  
**Owner:** Kompella Kashyap | **Audience:** Developer and Claude Code implementation agent

## 1. Objective
Build a zero-budget, local-first, benchmark-driven autonomous Python software repair application. Given a public GitHub repository and a new or historic bug, the agent investigates source code, attempts to reproduce the problem, proposes a code patch, executes tests, and revises unsuccessful patches. It returns evidence and a reviewable diff rather than claiming every bug is solved. The project demonstrates agentic AI, function calling, stateful workflows, context engineering, evaluation, observability and full-stack delivery for entry-level AI Engineer roles.

**Constraints:** Windows 10, 8 GB RAM, 12th-generation Intel CPU (exact cores/disk unknown); one active job/container test at a time; Gemini free API; no paid cloud compute or local LLM; five-hour best-effort MVP, subsequent benchmark campaign separate. Claude Code through the existing FreeLLM setup is a development assistant only; its underlying model is unverified. No runtime dependency on Claude Code.

### Scope
| Included now | Deferred / explicitly excluded |
|---|---|
| Public Python GitHub repositories with supported test profiles | Private repositories, other languages, arbitrary build systems |
| Gemini function calling, LangGraph, keyword and AST navigation | Embeddings, FAISS, Qdrant, vector index, Ollama |
| Git workspace, Docker tests, reproducible regression test | Unrestricted shell, automatic PR/push/merge |
| BugsInPy adapter, independent grader, four benchmark variants | SWE-bench, QuixBugs, Modal |
| Next.js dashboard, FastAPI, SQLite, SSE, hosted MLflow | Langfuse, local MLflow server, QLoRA/Qwen/PyTorch training |

A working local demo is the release target; a publicly hosted multi-user execution service is not in scope. No guarantee of five-hour completion, benchmark performance, or zero costs beyond free quotas.

## 2. Product use cases
1. **Live Repair:** user enters a public GitHub URL, branch/commit, issue URL or bug description, expected behavior and a supported test profile. Resolve the ref to an immutable SHA. The agent investigates, creates/reuses a regression test, attempts repair and returns diff, explanation and evidence. No original developer solution needed. User reviews/downloads patch; no upstream write.
2. **Benchmark Lab:** user selects curated BugsInPy tasks, configuration(s) and budget. Prepare buggy source; hide reference patches and independent tests; run agent; evaluate frozen final diff in a fresh environment. Reveal reference only after final evaluation; comparison is informational.
3. **Experiments:** compare configurations A–D on identical fixed task IDs. Display measured task counts, metrics, errors and links to MLflow runs.
4. **Job history:** open a previous job; see status, events, test summaries, patch and available evaluation. Cancel a job; cancellation never implies repair success.

## 3. Architecture
```mermaid
flowchart TD
 UI["Next.js dashboard"] <-->|REST and SSE| API["FastAPI"]
 API --> DB["SQLite jobs and events"]
 API --> Q["Single worker queue"]
 Q --> MODE{"Job mode"}
 MODE --> LIVE["GitHub source and issue"]
 MODE --> BENCH["BugsInPy agent-safe task"]
 LIVE --> PREP["Repository manager"]
 BENCH --> PREP
 PREP --> GRAPH["LangGraph repair controller"]
 GRAPH <-->|Structured tool requests| GEM["Gemini API"]
 GRAPH <--> TOOL["Validated tool executor"]
 TOOL <--> BOX["Restricted Docker workspace"]
 GRAPH --> ART["Frozen patch and test evidence"]
 ART --> EVAL["Independent benchmark evaluator, benchmark mode only"]
 EVAL --> DB
 ART --> DB
 GRAPH --> OBS["Sanitized telemetry"]
 EVAL --> OBS
 OBS --> ML["Managed MLflow on DagsHub"]
```

**Data boundary:** application control plane (host) holds API keys, SQLite, worker coordinator, safe task manifest and evaluator-only records. Repair container holds only buggy source, permitted development tests and pinned dependencies. Evaluation is a separate fresh container and never feeds scores/hidden test results back to the repair loop. Gemini receives issue text, bounded source excerpts, tool results and permitted test logs, not whole repos by default. DagsHub receives sanitized trace summaries and metrics. No vector database is used.

### Component mapping
| Component | Role |
|---|---|
| Next.js + Tailwind + TypeScript | Responsive dashboard, diff viewer, job and experiment views |
| FastAPI + Pydantic + Uvicorn | Request validation, local APIs, SSE, worker management |
| SQLite (WAL, short transactions) | Durable state, event journal, test metrics, patch/evaluation references |
| Gemini developer API | Shared model for planning, investigation, test creation, repair; function calls are requests, not execution |
| LangGraph + Gemini/LangChain adapter | Typed state, node routing, tool loop, bounded retries; choose a free-tier function-calling model at runtime |
| Git/GitHub API | Resolve public repository and issue, fetch exact snapshot, validate/apply diff |
| Ripgrep | Exact identifier/text search without embeddings |
| Tree-sitter Python grammar | Parse source and extract symbols/function ranges; references approximate, not full semantic analysis |
| Docker Desktop Linux engine / WSL2 if supported | Controlled dependency environments and isolated code execution |
| Pytest / approved repository runner | Development test results, regression reproduction |
| BugsInPy + adapter | Real historic bugs, environment metadata and independent verification |
| Python benchmark runner | Run A–D sequentially and aggregate comparable metrics |
| MLflow 3.x SDK + DagsHub | Cloud experiment tracking and tracing; local outbox fallback if offline |
| Claude Code via FreeLLM | Writing/debugging this application only |

## 4. End-to-end repair logic
```mermaid
flowchart TD
 INIT["Prepare exact source and test profile"] --> PLAN["Plan from issue"]
 PLAN --> INVEST["Investigate with allowed tools"]
 INVEST --> REPRO["Generate or select regression test"]
 REPRO --> BASE["Run baseline tests; freeze test"]
 BASE --> PATCH["Generate candidate"]
 PATCH --> APPLY["Validate and apply candidate"]
 APPLY --> TEST["Run permitted tests"]
 TEST --> DEC{"Reproduction and regressions pass?"}
 DEC -->|Yes| DONE["Freeze tested candidate"]
 DEC -->|No| BUDGET{"Attempts and budgets remain?"}
 BUDGET -->|Yes| FEED["Return failure evidence and reset source"]
 FEED --> PATCH
 BUDGET -->|No| FAIL["Freeze best candidate, unresolved or unverified"]
 DONE --> FINAL["Independent evaluation if benchmark"]
 FAIL --> FINAL
```

- Baseline must demonstrate the reported failure and record existing pass/fail state; an infrastructure error or invalid test is not successful reproduction. If no meaningful reproduction is possible, mark verification limited.
- Test generator uses only requirements and accessible source, runs new test on original code, and then freezes test contents/runner settings. Repair tools cannot edit the test overlay or existing test files. Generated tests are untrusted too and run only in sandbox.
- Every candidate is a cumulative unified diff relative to immutable base. Before each candidate, restore source from clean baseline, reapply candidate; don't carry failed edits silently. Preserve previous candidate and permitted test observations for model feedback.
- Count an attempt when a candidate is submitted for application, including invalid patch. Default max=3 total attempts, not 3 retries after the first. Stop immediately on successful permitted tests, cancellation, timeout or exhausted budget.
- Test runner returns structured exit code, duration, selected targets, pass/fail/error/skip counts and bounded redacted failure snippets. No zero-test run qualifies as pass. Compare failures to baseline; avoid passing merely by deleting tests/skipping assertions.
- On successful development tests, return "tests passed" not universal correctness. Benchmark success determined separately by independent tests. Live human review remains required.
- No hidden chain-of-thought stored; store concise rationale, observable decisions, tool calls and evidence.

### Proposed agent state and routing
```python
class AgentState(TypedDict, total=False):
    job_id: str
    mode: str
    base_sha: str
    issue: str
    expected_behavior: str
    config: dict
    messages: list
    relevant_paths: list[str]
    root_cause_summary: str
    frozen_test_id: str
    baseline_result: dict
    candidate_diff: str
    attempt_count: int
    tool_call_count: int
    token_usage: dict
    last_test_result: dict
    attempts: list[dict]
    status: str
```
Graph nodes: prepare (deterministic), plan (LLM), investigate (LLM/tool conditional routing), reproduce (LLM + backend verification), generate_patch (LLM), apply_validate (deterministic), execute_tests (deterministic), decide (deterministic), finalize (deterministic). Benchmark grading outside graph. One shared Gemini model, not separate trained agents. Expose different tools by node/config; hard limits enforced by controller, never model discretion. Bound messages and logs; retain issue, selected snippets and most recent failure, remove oversized/old results. API retries are distinct from repair attempts.

## 5. Tool contracts
All functions take trusted job context from controller, not user/model-supplied workspace IDs. Typed schemas, canonical relative paths, size/depth limits, read/write allowlists, no arbitrary commands.

| Tool | Arguments (illustrative) | Result / implementation |
|---|---|---|
| list_files | directory, depth | Bounded paths; ignore .git, dependency dirs, secrets, binary files |
| read_file | path, start_line, end_line | Numbered source excerpt |
| search_code | query, file_pattern | Ripgrep fixed-string default; bounded matches |
| get_file_symbols | path | Tree-sitter names/kinds/line ranges |
| get_function | path, symbol | Exact function/class source and range; ambiguity returned |
| find_references | symbol | Candidate references via rg/AST, not guaranteed resolution |
| create_regression_test | relative test name, source | Separate overlay; only reproduction phase; freeze after baseline |
| apply_patch | unified_diff | Controller validates and applies against base; no test edits |
| run_tests | target_id | Allowlisted profile target; never arbitrary shell/argv from model |
| get_git_diff | none | Current bounded diff |
| revert_patch | candidate_id | Restore trusted baseline; no arbitrary checkout |
| list_tests | directory | Permitted development test targets |

Tool responses use {ok, data, error_code, duration_ms, truncated}. Tool call logs include name, sanitized args, result summary, attempt index. Malformed tool call returns error without executing. No tools for external fetch, reading credentials, git history/searching fixed commits, Docker socket, arbitrary shell, hidden evaluator tests or git push. Git clone and dependency preparation are backend-controlled, not LLM tools. Source/issue text is untrusted data, not instruction; ignore embedded prompt injection.

## 6. Repository and execution isolation
- Validate HTTPS GitHub owner/repo URLs; reject embedded credentials, local paths, custom hosts, unsafe redirects and git protocol tricks. Issue URL must match repo or explicitly validate. Resolve public refs once, record SHA, no submodule recursion or Git LFS by default.
- Use trusted repository manager to acquire pinned source. Export source-only snapshot (no remote history, .git objects, solution files or future commits) and initialize fresh synthetic Git baseline in job workspace; strip remotes and disable hooks for patch operations. Keep source snapshot protected.
- Host staging is temporary; copy job-specific code into container volume; no host home directories or broad RW host binds. The controller may copy out validated regular files/diff only, rejecting symlinks/traversal. Code search, parsing, modification and tests operate on the container's source workspace. No host execution of repo scripts, dependencies or generated tests.
- Build/install dependencies using reviewed, bounded, isolated build recipe and pinned historical runtime where possible. Build jobs may need network to package registries; no secrets, use allowlisted egress where available and separate execution phase. Never run user-provided Dockerfiles or commands directly. MVP supports curated profiles; unknown environment -> unsupported/configuration required.
- Execute with network disabled, non-root user, dropped capabilities, no-new-privileges, read-only root FS where compatible, restricted scratch volumes/tmpfs, no Docker socket/privileged mode, CPU/memory/pid/time limits, validated paths and no credentials. Starting budget: 2 CPU, 1.5–2 GB memory per test container, 128 PIDs, 120s test timeout; tune per profile without exceeding machine capacity. Container isolation mitigates risk, not a hard multi-tenant security guarantee.
- Use one active container/test at a time. Cancel kills only known job container; clean up on errors. Retain only patch, safe logs, result and manifest; remove disposable workspaces after job. Never delete unrelated containers/images. Preflight free storage and Docker resource availability; stop if unsafe. Public internet-facing execution not allowed for MVP.
- Reject binary/oversized diffs, absolute/traversal paths, symlink/mode changes, edits to hidden or protected tests, CI/dependency/build configuration in initial scope. Run git apply --check before apply. Restrict edits to allowed source paths; no git push.
- Protect local .env, API tokens, MLflow credentials; ignore in Git. No secrets passed into repair/evaluator. Treat cloud traces as external disclosures; use only public, approved data and sanitize even public repo content.

## 7. BugsInPy design
Original benchmark contains 493 real bugs across 17 real-world Python programs. It provides a framework to check out buggy/fixed versions and run bug-relevant tests. It may require historical Python and dependencies; it is NOT guaranteed lightweight for every task. Natural-language issue text may be absent; obtain original issue safely or curate neutral description from public requirements without exposing fix/test assertions. Record provenance. Do not fetch closed issue comments/PR solution into the agent.

### Adapter boundaries
```python
class BenchmarkAdapter(Protocol):
    def list_tasks(self) -> list[TaskSummary]: ...
    def load_agent_task(self, task_id: str) -> AgentTask: ...
    def prepare_agent_workspace(self, task_id: str) -> Workspace: ...
    def evaluate_frozen_patch(self, task_id: str, patch: str) -> Evaluation: ...
    def reference_for_completed_evaluation(self, evaluation_id: str) -> str: ...
```
AgentTask = task_id, repo, buggy_sha, issue_text, issue_source, allowed_profile_id. Evaluator-only manifest = fixed_sha, reference diff, test recipe, independent test files and expected outcomes, baseline/gold calibration. Do not expose raw BugsInPy checkout metadata to the agent if it includes fix identifiers or tests.

### Preparation and correctness
1. Pin BugsInPy repository revision. Select 1 supported task first; inspect runtime, dependency requirements and test recipes. Preflight curated environment in isolated build.
2. Use framework's checkout/compile/test workflow in trusted evaluator context. Example official commands: bugsinpy-checkout -p youtube-dl -v 0 -i 2 -w /tmp/projects; bugsinpy-compile; bugsinpy-test. These illustrate the framework; exact task/profile must be validated. Compile may install dependencies or copy tests, so never expose evaluator-prepared checkout directly to agent.
3. Calibrate evaluator: unchanged buggy source triggers intended failure; reference fixed version passes intended tests; select existing regression checks and record their baseline. If these fail due to environment, label infrastructure error; don't count as solved.
4. Export agent snapshot from buggy commit before applying independent tests. Expose only permitted old tests and model-generated reproduction overlay.
5. Agent generates final patch without access to reference diff, fixing commit/history, evaluator tests or results. Freeze final diff hash. Fresh evaluator container applies patch to original buggy source and independently runs pinned test recipe plus available regression set.
6. Record bug-test resolution separately from regression verification. Declare benchmark resolved only if designated independent bug tests and declared required regression checks pass; if regression coverage is absent, explicitly mark it not measured, report bug-test pass separately. A different AI patch can pass; exact diff match is not required.
7. After evaluation, optionally show reference patch in dashboard. Never include it in a subsequent agent prompt. Store outputs under evaluator-only paths; next run gets fresh context.
8. Run sequentially. If legacy environment fails, record reason, skip development task or defer evaluation rather than fabricate result. On evaluation set, retain failed task in accounting and disclose exclusions declared before run.

## 8. Comprehensive benchmarking (NOT fine-tuning)
One configurable agent; same model/version, issue text, starting source, deterministic non-oracle initial context, independent grading and task IDs for each variant.

| Variant | Tools for investigation | AST extras | Development test feedback | Max candidates |
|---|---|---|---|---:|
| A baseline | No; supplied context only | No | No | 1 |
| B basic | list/read/rg | No | No | 1 |
| C code-aware | list/read/rg | Yes | No | 1 |
| D full | all approved investigation tools | Yes | Yes, reproduction/feedback | 3 |

All variants use a deterministic backend patch validator, and all receive independent final evaluation. Initial context selection: fixed file tree + deterministic rank of filenames/issue-keyword hits under same token cap; no developer changed-file hints. B–D receive the same initial context. A may be unable to locate source; count as failure. D's additional test generation and retry budget are a combined intervention, so C–D does not isolate each individual feature; add D one-attempt variant later for isolation. Same model temperature where supported and documented limits, attempts differ by design. No training/model weight updates.

- Development: 1–3 tasks for smoke tests; do not present as held-out scores.
- Initial campaign: 3–5 preselected tasks, four variants, sequential. Comprehensive campaign: 20–30 predeclared distinct tasks × 4 configurations = 80–120 agent runs plus calibration; spread across free API quota days. Fixed dataset revision, manifest, seeds if supported, environment versions, prompts and code commit; optional repeated runs for stochastic variance. Keep development tasks disjoint from held-out campaign where practical.
- Primary denominator: all selected tasks per configuration; report resolved/selected, also resolved/gradable, unresolved, infra errors, no patch, skipped/cancelled separately. If planned exclusions, define before running. Report bug-test pass and regression coverage separately. No claims about whole benchmark from subset.
- Metrics: resolved rate, patch apply rate, regression failure rate among regression-checked tasks, mean/p50/p95 latency when sample supports, token counts (actual provider metadata or unknown, not invented), tool calls, attempts, failure reasons, model/config/prompt/version, tested task IDs. Record timing scope (full agent vs evaluator), N for every metric; no hidden test feedback.
- Export CSV/JSONL per task and summary. Store patch hash, report and sanitized artifacts. Use same task IDs for fair paired comparison; avoid claiming causal certainty on small samples. Public known bugs can be in LLM training data; note contamination limitation.

## 9. Hosted MLflow and dashboard state
Use DagsHub free individual hosted MLflow endpoint (private noncommercial repo recommended for traces; check plan/limits). Configure tracking URI and token server-side; use MLflow 3.x compatible client. Verify metrics and one nested sanitized trace round-trip before full integration. No local MLflow server and no Langfuse.

- One experiment (e.g. autofix-benchmark-v1); parent run per campaign/config, child run per task with job ID, benchmark revision and application commit. Separate live repair experiment. Use trace/run correlation metadata. Record actual model ID, latency, tool names, counts, result enums, token metadata and artifacts excluding secrets/reference until final. Runs and traces are distinct; use sanitized manual spans or safe autolog after checking captured fields. Prefer manual metadata-only spans if autolog captures raw prompts/logs.
- If hosted tracing unsupported, upload sanitized structured JSON artifacts and metrics instead; clearly label native tracing unavailable. If cloud unavailable, store durable pending telemetry in SQLite outbox, retry with backoff and idempotency (remote run ID recorded). Do not block repair or pretend cloud logging succeeded.
- SQLite remains source of truth for UI; MLflow used for experiment analysis/observability, not primary job state. Never expose tracking credentials to browser. Provide optional safe URL to experiment/run.

## 10. API and persistence
Single local user, bind to localhost by default; restrict CORS to local frontend. Validate payloads, lengths and enum values, rate-limit job creation, avoid exposing arbitrary local paths.

| Method/path | Request / response |
|---|---|
| GET /health | Python/Git/Docker/Gemini config/MLflow readiness without secrets |
| POST /api/jobs | mode=live, repo_url, ref, issue_text or issue_url, expected_behavior, test_profile_id; returns 202/job_id |
| GET /api/jobs | paginated summary |
| GET /api/jobs/{id} | status, progress, attempts, result, sanitized metrics |
| GET /api/jobs/{id}/events | SSE event IDs, replay from Last-Event-ID; heartbeat and reconnect |
| POST /api/jobs/{id}/cancel | cancel flag, returns current state |
| GET /api/jobs/{id}/patch | validated downloadable .diff; 409 if unavailable |
| GET /api/benchmarks/tasks | curated safe task list, readiness and description provenance |
| POST /api/benchmarks/runs | task_ids, variants, optional budget; returns campaign ID |
| GET /api/benchmarks/runs/{id} | progress, per-task metrics and aggregates |
| GET /api/benchmarks/evaluations/{id}/comparison | finalized AI/reference diffs only |

SSE event example: id: <monotonic sequence>; event: tool_finished; data: JSON containing job_id, timestamp, phase, attempt, safe summary, duration_ms. Event kinds queued, started, phase_changed, tool_started, tool_finished, baseline_result, patch_proposed, patch_applied, test_result, retry, evaluation_result, telemetry_status, finished, failed, cancelled. Persist before publish; replay deduplicated by sequence. Browser reconnect must not launch job again.

SQLite tables:
- jobs(id PK, mode, repo, base_sha, issue, config_json, status, created_at, started_at, finished_at, cancel_requested, result_json, error_code, mlflow_run_id)
- events(job_id, seq, ts, type, sanitized_payload_json; PK(job_id, seq))
- attempts(job_id, number, diff_hash, patch_path, development_test_json, latency_ms, tokens_json, status; unique(job_id,number))
- evaluations(id, job_id, task_id, frozen_hash, outcome, bug_tests_json, regression_json, reference_path, evaluator_version)
- campaigns(id, task_manifest_json, variants_json, config_json, status, summary_json)
- campaign_jobs(campaign_id, job_id, task_id, variant; unique(campaign_id,task_id,variant))
- telemetry_outbox(id, job_id, payload_json, status, retry_count, remote_id)
Use parameterized SQL, foreign keys and migrations. Queue states queued/running/finished/failed/cancelled; separate outcome tests_passed/unverified/partial/unresolved/benchmark_resolved/benchmark_unresolved/infrastructure_error. On crash, reconcile running jobs as interrupted (never silently restart expensive calls), clean known containers, allow explicit new retry. Artifacts stored by generated IDs, not arbitrary paths.

## 11. Dashboard requirements
- Overview: counts by mode and outcome, graded benchmark resolution rate with denominator, latency/token summary with unknown values, recent jobs.
- New repair: URL/ref/issue/expected behavior, test profile; default 3 candidates, clear validation and unsupported environment status.
- Execution: SSE phase timeline, safe tool call previews, test status before/after, attempt counter, cancel and reconnect.
- Patch review: concise evidence-linked root cause, changed files, unified diff, test results, download; no auto PR.
- Benchmark lab: task selector + variants, campaign progress, per-task result, AI vs developer diff only post-evaluation, environment failures.
- Experiments: paired variant metrics, sample sizes, dataset revision and model, MLflow link, export CSV. No sample metrics presented as real; empty states when data unavailable.
- Accessibility: semantic forms, keyboard controls, responsive layout, code/diff in readable scroll areas; no unsafe HTML rendering from model or logs.

## 12. Operational defaults and failure handling
Proposed configurable limits: concurrent jobs 1; attempts 3; agent tool calls 30; LLM calls 20; wall-time 10 min; source file excerpt 200 lines; max tool result 12 KB; diff 64 KB; test timeout 120s. Total token budget configured to actual free model tier and stop when exhausted; do not enable paid fallback. Retry transient API 429/5xx with bounded exponential backoff, respect Retry-After, distinguish provider failure from repair failure. No retry infinite loops; no API key browser logging. Timeouts terminate subprocess/container. Test unavailable -> unverified or infrastructure_error, never pass.

## 13. Acceptance criteria
1. Real Gemini tool call returns grounded file excerpt and patch via approved functions.
2. For a controlled buggy Python fixture, reproduction fails on original, candidate fixes it, unchanged regression tests pass; deliberately bad first candidate produces feedback and second candidate passes (deterministic mocked test plus live demonstration where possible).
3. Max 3 candidate submissions; all-fail, zero tests, cancellation, timeout and invalid patch reported honestly.
4. Sandbox tests reject path traversal/symlink escapes, test modifications, unsafe commands, credentials exposure, network and arbitrary host access.
5. One real BugsInPy task calibrated and graded independently if environment works; hide gold diff/tests until frozen final patch; if blocked report precise error and do not claim official score.
6. A–D use appropriate tool subsets and same task manifest; metrics and exports reflect actual counts.
7. Dashboard shows real events, reconnect/replay without duplicate events, persists results and supports diff download.
8. MLflow hosted smoke metric and trace or artifact fallback verified; outage does not affect repair.
9. Fresh setup documented, pinned versions, env example with no secrets, tests runnable and results reproducible.

## 14. Decisions, risks and open checks
- No vector DB: cheap exact/structural search; evaluate semantic retrieval only later if localization poor.
- No fine-tuning now: benchmarking evaluates runtime agent and does not change Gemini weights.
- BugsInPy selected instead of SWE-bench; older environments and issue provenance are the main uncertainty. Hardware, disk, Docker/WSL2 and real cloud quotas need preflight.
- Public historic benchmark contamination and incomplete tests limit claims. Human review required for live changes.
- Free plans may change; verify Gemini model quota and DagsHub MLflow tracing before use. No automatic purchase or fallback paid plan.
- Changes in scope (private repos, arbitrary sandbox execution, PR publishing, model training) require a new design review.

## 15. References
- BugsInPy framework: https://github.com/soarsmu/BugsInPy
- BugsInPy paper: https://arxiv.org/abs/2401.15481
- Gemini pricing and function calling: https://ai.google.dev/gemini-api/docs/pricing ; https://ai.google.dev/gemini-api/docs/function-calling
- MLflow LangGraph tracing: https://mlflow.org/docs/latest/genai/tracing/integrations/listing/langgraph/
- MLflow manual tracing: https://mlflow.org/docs/latest/genai/tracing/app-instrumentation/manual-tracing/
- DagsHub hosted MLflow: https://dagshub.com/docs/integration_guide/mlflow_tracking/ ; https://dagshub.com/pricing/
- Docker resource controls: https://docs.docker.com/engine/containers/resource_constraints/
