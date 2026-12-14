# AutoFix AI

**Zero-budget, local-first, benchmark-driven autonomous Python software repair.**

Given a public GitHub repository and a bug description, the agent investigates source code, reproduces the problem, proposes a patch, executes tests, and revises unsuccessful patches. Returns evidence and a reviewable diff — not a claim that every bug is solved.

## Architecture

```
Next.js Dashboard ←→ FastAPI (REST + SSE) ←→ SQLite
                            ↓
                     LangGraph Repair Agent
                            ↓
                     Gemini API (function calling)
                            ↓
                     Docker Sandbox (tools + tests)
                            ↓
                     Databricks MLflow (observability)
```

## Quick Start

### Prerequisites

| Tool | Version | Check |
|------|---------|-------|
| Python | 3.11+ | `python --version` |
| Node.js | 18+ | `node --version` |
| Docker | Linux containers | `docker version` |
| Git | any | `git --version` |

### 1. Configure Environment

```bash
cd backend
if (!(Test-Path ../.env)) { Copy-Item ../.env.example ../.env }
# Edit .env with your values:
# - GEMINI_API_KEY (required)
# - DATABRICKS_HOST, DATABRICKS_TOKEN, MLFLOW_EXPERIMENT_ID (optional)
```

### 2. Start Backend

```bash
cd backend
python -m pip install -e .
uvicorn app.main:app --reload --port 8000
```

### 3. Start Frontend

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:3000

### 4. Run Smoke Tests

```bash
# Test MLflow connectivity (requires .env populated)
cd backend
python scripts/test_mlflow.py

# Test Gemini API
python scripts/smoke_test_gemini.py
```

## Project Structure

```
autofix-ai/
├── backend/                 # FastAPI + LangGraph agent
│   ├── app/
│   │   ├── api/            # REST endpoints + SSE
│   │   ├── agent/          # LangGraph repair controller
│   │   ├── sandbox/        # Docker tool executor
│   │   ├── repository/     # GitHub source manager
│   │   ├── benchmarks/     # BugsInPy adapter
│   │   ├── observability/  # MLflow client + outbox
│   │   ├── db/             # SQLite schema + migrations
│   │   ├── jobs/           # Worker queue + events
│   │   └── domain/         # Schemas + status enums
│   ├── tests/
│   ├── scripts/
│   └── pyproject.toml
├── frontend/                # Next.js + Tailwind dashboard
│   ├── app/
│   ├── components/
│   └── lib/
├── sandbox/
│   ├── Dockerfile.tools    # Tool execution image
│   └── profiles/           # Test profiles (pytest, unittest)
├── benchmarks/
│   └── manifests/          # Task manifests (dev.json, eval.json)
└── data/                   # Ignored - SQLite, artifacts, workspaces
```

## Supported Test Profiles

| Profile ID | Framework | Use Case |
|------------|-----------|----------|
| `pytest` | pytest | Most Python projects |
| `unittest` | — | Deferred; not accepted by the current API |
| `custom` | — | Unsupported; arbitrary commands are disabled |

## Benchmark Variants (A–D)

| Variant | Tools | AST | Test Feedback | Max Attempts |
|---------|-------|-----|---------------|--------------|
| A (Baseline) | None | No | No | 1 |
| B (Basic) | list/read/rg | No | No | 1 |
| C (Code-aware) | list/read/rg | Yes | No | 1 |
| D (Full) | All | Yes | Yes | 3 |

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/healthz` | Public liveness only |
| GET | `/api/health` | Authenticated component readiness |
| POST | `/api/jobs` | Create repair job |
| GET | `/api/jobs` | List jobs |
| GET | `/api/jobs/{id}` | Job details |
| GET | `/api/jobs/{id}/events` | SSE event stream |
| POST | `/api/jobs/{id}/cancel` | Cancel job |
| GET | `/api/jobs/{id}/patch` | Download final diff |
| GET | `/api/benchmarks/tasks` | Curated task list |
| POST | `/api/benchmarks/runs` | Start benchmark campaign |
| GET | `/api/benchmarks/runs/{id}` | Campaign progress |

## Dashboard Pages

- **Overview** — Live infrastructure health and recent jobs
- **New Repair** — Trusted fixture in demo mode; supported public GitHub input in local live mode
- **Job Detail** — Live SSE timeline, tool calls, test results, diff viewer
- **Benchmark Lab** — Select tasks + variants, run campaigns
- **Experiments** — Repair metrics and Databricks links in demo mode; recorded benchmark comparisons in local mode

## Safety & Isolation

- **No host execution** — All repo code runs in Docker containers
- **Network disabled** — Test containers have no internet access
- **Non-root user** — Containers run as unprivileged user
- **Resource limits** — CPU, memory, PIDs, time enforced
- **Path validation** — All file ops bounded to workspace
- **No secrets in containers** — API keys stay on host
- **Patch validation** — `git apply --check` before apply, no test edits

## BugsInPy Integration

1. Pin BugsInPy revision in `benchmarks/manifests/`
2. Calibrate: buggy fails, fixed passes
3. Export source-only buggy snapshot (no history, no fix)
4. Agent repairs with only permitted dev tests
5. Independent evaluation in fresh container with hidden tests
6. Reveal reference patch only after evaluation complete

## MLflow Tracking (Databricks Free Edition)

- Metrics: latency, tokens, tool calls, attempts, resolution
- Parameters: model and variant; the recorded report also includes job ID, experiment ID and token allocation decisions
- Artifacts: sanitized patches, evaluation reports
- Traces: controller phases, LLM calls, tool calls, test phases
- **SQLite outbox** — durable local queue, retries on network errors
- **Never blocks repair** — tracking is best-effort async

## Development

```bash
# Backend tests
cd backend && pytest

# Frontend typecheck + build
cd frontend && npm run typecheck && npm run build

# Lint
cd backend && ruff check .
cd frontend && npm run lint
```

## Limitations (Honest)

- **No vector search** — keyword/AST only; semantic retrieval deferred
- **No fine-tuning** — benchmarking evaluates runtime agent only
- **BugsInPy env issues** — historical Python/deps may not work on 3.11+
- **Free API quotas** — Gemini/Databricks limits may pause runs
- **No PR automation** — human review required for all patches
- **Single job** — 8 GB RAM limits to 1 concurrent container
- **Python only** — no Java/JS/TS support

## Release notes

See [MVP1 release and acceptance checklist](MVP1_RELEASE.md) for verified scope, pinned Windows dependencies and remaining limitations.

## Verified implementation status (9 December 2026)

The first genuine Variant D repair is verified: baseline 3 passed/2 failed,
AI-generated candidate repaired on attempt 2, and all five tests passed again
in final regression. Original fixture/tests and `.env` credentials are unchanged.
Metrics, native MLflow traces and the generated patch artifact were verified
remotely. See [backend verification and operating notes](backend/README.md).

Benchmark execution is implemented for calibrated tasks. The pinned development
task `youtube-dl:2` is calibrated and ready: its buggy revision failed the selected
canonical test and its fixed revision passed using identical test content and
Docker image. The held-out task set is not populated. Experiments display recorded results, never demo metrics. Settings
are read only. Only the controlled pytest profile is supported currently.


For the private Vercel + Windows laptop MVP, follow [DEPLOYMENT.md](DEPLOYMENT.md).
It uses authenticated fixture-only demo mode, server-only backend credentials,
polling for Cloudflare Quick Tunnel, and a mandatory pre-tunnel security gate.


## Finding repair metrics

Open a job to see recorded token counts, duration, attempts, model/tool requests,
baseline and final test counts, export status, and a direct Databricks run link.
The Experiments route displays fixture repair metrics in demo mode instead of
calling disabled benchmark APIs. Local measurements remain visible if cloud
export fails; unavailable values are never displayed as measured zeros.
