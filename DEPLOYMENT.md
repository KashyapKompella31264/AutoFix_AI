# Private zero-cost MVP deployment

This prepares a private demo; it does not publish a tunnel automatically. Keep the
backend private until the production build, tests, dependency audit and local
pre-tunnel gate below pass. No automated deployment or tunnel was started by Codex.

Architecture: browser -> HTTPS Vercel Next.js app -> server-only API proxy -> HTTPS
Cloudflare Quick Tunnel -> loopback FastAPI on this laptop -> existing local Docker.
Gemini and Databricks credentials stay in the existing project-root `.env` on the
laptop. Do not upload that file or the backend directory to Vercel.

The Vercel server holds only a separate backend access token and demo login. No
`NEXT_PUBLIC_` credential variables are used. Every sensitive backend route requires
Bearer auth in deployment mode, and every Vercel API handler independently checks
Basic auth even if middleware is bypassed. Basic auth is a shared private pilot
login, not per-user accounts; authorized visitors can see trusted demo jobs.

## 1. Local prerequisites and verification

Use normal Windows PowerShell, not an elevated shell unless an installer requires it.
Keep Docker Desktop running with Linux containers. Existing images/volumes and the
root `.env` must remain intact. Use a maintained Node.js LTS release; Node 22 LTS is suitable for this
pinned frontend and the Vercel configuration below. Use the checked-in lockfile and installed backend venv.

```powershell
Set-Location 'D:\AutoFix_AI Project\backend'
.\.venv\Scripts\python.exe -m pytest tests/unit tests/integration
if ($LASTEXITCODE -ne 0) { throw 'Backend tests failed; do not expose a tunnel' }
.\.venv\Scripts\python.exe -m ruff check app scripts tests
if ($LASTEXITCODE -ne 0) { throw 'Backend lint failed' }
.\.venv\Scripts\python.exe -m mypy app
if ($LASTEXITCODE -ne 0) { throw 'Backend types failed' }
docker version
docker image inspect autofix-tools:latest --format '{{.Id}}'

Set-Location 'D:\AutoFix_AI Project\frontend'
npm.cmd ci
if ($LASTEXITCODE -ne 0) { throw 'Frontend installation failed' }
npm.cmd test
if ($LASTEXITCODE -ne 0) { throw 'Frontend tests failed' }
npm.cmd run typecheck
if ($LASTEXITCODE -ne 0) { throw 'Frontend types failed' }
npm.cmd run build
if ($LASTEXITCODE -ne 0) { throw 'Production build failed; do not expose a tunnel' }
npm.cmd audit --omit=dev
if ($LASTEXITCODE -ne 0) { throw 'Production dependencies failed audit; do not expose a tunnel' }
```

The original application tests remain; deliberately failing fixture tests are not
part of the application suite. Deployment tests add auth, CORS, body-size limits,
durable job quota, concurrent admission, private job access, worker recovery,
resource limits, safe mounts, server proxy, polling, and secret-handling checks.
The Node test runner uses one process to work around restricted Windows child spawn.
If `npm run build` raises `spawn EPERM`, rerun it in a normal PowerShell window; this
is an execution-permission blocker, not a passing build. Do not skip this gate.

Next.js was upgraded from 14.2.0 to 15.5.29 because current advisories also affect
14.2.35. React 18 and the application UI are retained. PostCSS is pinned via the
lockfile with a compatible patched transitive override. Check the current audit,
not the version number alone. Development-only ESLint advisories, if still reported
by `npm audit`, do not belong to the deployed runtime; see the verification report.

## 2. Choose a Vercel project and create separate demo settings

Create/configure a Vercel project with **Root Directory = frontend**, framework
**Next.js**, install **npm ci**, build **npm run build**, output **.next**, Node 22.
Do not enable public preview sharing. Use the actual final HTTPS domain below,
without a trailing slash. Configure both Production and any Preview deployment you
will use; every Vercel runtime fails closed if demo login settings are absent.

This creates a NEW ignored `.env.deployment.local`; it never rewrites your `.env`.
Do not overwrite an existing demo settings file: reuse its secrets or rotate them
intentionally in both systems. Store the generated values in your password manager.

```powershell
Set-Location 'D:\AutoFix_AI Project'
$demoOrigin = 'https://REPLACE-WITH-YOUR-PROJECT.vercel.app'
if ($demoOrigin -match 'REPLACE' -or $demoOrigin.EndsWith('/')) { throw 'Set the exact HTTPS Vercel origin first' }
$demoFile = Join-Path (Get-Location) '.env.deployment.local'
if (Test-Path -LiteralPath $demoFile) { throw 'Demo settings exist; do not overwrite or rotate them accidentally' }
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$tokenBytes = New-Object byte[] 32
$passwordBytes = New-Object byte[] 32
$rng.GetBytes($tokenBytes)
$rng.GetBytes($passwordBytes)
$backendToken = [Convert]::ToBase64String($tokenBytes)
$demoPassword = [Convert]::ToBase64String($passwordBytes)
$rng.Dispose()
@"
DEPLOYMENT_MODE=true
DEMO_MODE=true
API_AUTH_TOKEN=$backendToken
CORS_ORIGINS=["$demoOrigin"]
APP_DB_PATH=./data/demo/autofix.db
APP_ARTIFACT_DIR=./data/demo/artifacts
APP_WORKSPACE_DIR=./data/demo/workspaces
MAX_CONCURRENT_JOBS=1
MAX_REPAIR_ATTEMPTS=3
MAX_TOOL_CALLS=30
MAX_LLM_CALLS=20
JOB_TIMEOUT_SECONDS=600
TEST_TIMEOUT_SECONDS=120
SANDBOX_MEMORY=2g
SANDBOX_CPUS=2
SANDBOX_PIDS=128
REQUEST_LIMIT_PER_MINUTE=120
DEMO_JOBS_PER_HOUR=3
"@ | Set-Content -LiteralPath $demoFile -Encoding utf8
# Restrict the new secret file to the current Windows identity.
$demoIdentity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
icacls.exe $demoFile /inheritance:r /grant:r "${demoIdentity}:(F)"
if ($LASTEXITCODE -ne 0) { throw 'Could not protect demo settings' }
# Copy these separately to Vercel settings/password manager, never to chat or source:
# Set-Clipboard -Value $backendToken
# Set-Clipboard -Value $demoPassword
```

Python dotenv reads the UTF-8 file with BOM support through the startup helper below.
Use a new demo database so existing benchmark jobs, paths and logs are not exposed.
On restart the backend refuses pending non-fixture work instead of replaying it.

Backend environment variables:

| Variable | Value / location |
|---|---|
| `DEPLOYMENT_MODE` | `true`; enables fail-closed startup validation |
| `DEMO_MODE` | `true`; only existing `off-by-one` fixture, fixed Variant D |
| `API_AUTH_TOKEN` | New random 32+ character token, laptop only + Vercel server counterpart |
| `CORS_ORIGINS` | JSON array of exact HTTPS Vercel origins; no wildcard or preview regex |
| `APP_DB_PATH`, `APP_ARTIFACT_DIR`, `APP_WORKSPACE_DIR` | Separate `data/demo/...` paths above |
| `MAX_CONCURRENT_JOBS` | Exactly `1` (one uvicorn process / one coordinator) |
| `DEMO_JOBS_PER_HOUR` | `3` by default, persistent aggregate creation quota |
| `REQUEST_LIMIT_PER_MINUTE` | `120`, aggregate API requests, including auth failures; not client-IP based |
| `MAX_REPAIR_ATTEMPTS`, `MAX_TOOL_CALLS`, `MAX_LLM_CALLS` | At most `3`, `30`, `20` |
| `JOB_TIMEOUT_SECONDS`, `TEST_TIMEOUT_SECONDS` | At most `600`, `120` |
| `SANDBOX_MEMORY`, `SANDBOX_CPUS`, `SANDBOX_PIDS`, `SANDBOX_IMAGE` | `2g`, `2`, `128`, existing `autofix-tools:latest` |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Existing laptop `.env`; keep `gemini-flash-lite-latest` |
| `DATABRICKS_HOST`, `DATABRICKS_TOKEN`, `MLFLOW_*` | Existing laptop `.env`; unchanged |

## 3. Start the protected local demo backend

Stop the old local backend with Ctrl+C after any active work finishes. Do not run
the local repair worker and demo worker concurrently. This demo uses port **8001**
to avoid accidentally tunneling the old unauthenticated listener.
Open a dedicated normal PowerShell window:

```powershell
Set-Location 'D:\AutoFix_AI Project\backend'
.\.venv\Scripts\python.exe -X utf8 scripts/start_demo.py
```

The helper loads the new demo settings before importing the app, preserves existing
provider credentials, binds only `127.0.0.1:8001`, uses one worker, and ignores
forwarded client-IP headers. Do not use `--reload`, `0.0.0.0`, multiple workers or
router port forwarding. Keep the laptop awake; closing this window stops repairs.

In a SECOND normal PowerShell window, run the read-only pre-tunnel gate:

```powershell
Set-Location 'D:\AutoFix_AI Project\backend'
.\.venv\Scripts\python.exe -X utf8 scripts/check_deployment.py --settings ..\.env.deployment.local
if ($LASTEXITCODE -ne 0) { throw 'Security/runtime checks failed; DO NOT start Cloudflare Tunnel' }
```

It checks the actually running listener: anonymous access denied, bearer access
accepted, demo restrictions active, arbitrary execution blocked, CORS rejects
unknown origins, Docker CLI + SDK reachable, and sandbox image present. It never
creates a job. `/healthz` is public liveness only; authenticated `/api/health`
retains the real component checks and reports Gemini credential presence rather
than promising API availability.

## 4. Start a Quick Tunnel ONLY after the gates above pass

Install Cloudflare's official Windows package once if needed:

```powershell
winget install --id Cloudflare.cloudflared --exact
```

Open a new normal PowerShell window so PATH is refreshed. Recheck the local gate
in step 3 first. Only after it prints PASS:

```powershell
cloudflared tunnel --url http://127.0.0.1:8001
```

Keep this window open. Copy the printed `https://...trycloudflare.com` base URL.
Do not use a tunnel to the old unauthenticated port 8000. Do not change or delete
an existing `.cloudflared` configuration if Quick Tunnel reports a configuration
conflict; stop and resolve that explicitly. No inbound router/firewall rule or
Docker TCP exposure is required.

Quick Tunnels have no uptime guarantee, change hostname on restart, and do not
support SSE. This is a private MVP/testing setup, not an always-on production SLA.
Official reference: [Cloudflare Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/).

## 5. Set Vercel server environment and deploy the frontend

Set these in the Vercel project environment UI. Use Secret/sensitive storage for
`BACKEND_API_TOKEN` and `DEMO_PASSWORD`. None should be prefixed `NEXT_PUBLIC_`.

| Variable | Value |
|---|---|
| `DEPLOYMENT_MODE` | `true` (Vercel also enables protection automatically) |
| `BACKEND_URL` | HTTPS Quick Tunnel base URL; no `/api`, credentials, query or trailing path |
| `BACKEND_API_TOKEN` | Exactly the laptop's new `API_AUTH_TOKEN` |
| `DEMO_USERNAME` | `demo`, or your chosen username |
| `DEMO_PASSWORD` | The DIFFERENT random 32+ character password generated above |
| `PUBLIC_APP_ORIGIN` | Exact HTTPS production/selected-preview origin in backend CORS |
| `PROGRESS_TRANSPORT` | `poll` (required for Quick Tunnel); `sse` remains available locally |

Never set Gemini/Databricks credentials in Vercel. Never commit `.env` files. Only
the frontend root is built/traced. The proxy forwards a limited API path set to a
fixed configured host, rejects redirects, caps bodies at 16 KiB, forwards no browser
cookies/login to the backend, adds its own bearer token, rejects cross-origin
mutations, disables caching, and bounds ordinary upstream requests to 20 seconds.
Jobs return 202 quickly and execute on the laptop; Vercel does not host the worker.

In normal PowerShell, install/use the official Vercel CLI (or deploy through the
Vercel project UI/Git integration if this directory has no Git remote):

```powershell
Set-Location 'D:\AutoFix_AI Project\frontend'
npx.cmd vercel@latest login
npx.cmd vercel@latest link
# Confirm Root Directory is frontend when linking from the repository root;
# when linking from this frontend directory, use '.' as the CLI project root.
# Ensure all required Production environment variables are set before publishing.
npx.cmd vercel@latest --prod
```

Redeploy after any Vercel environment change, including each new Quick Tunnel URL.
Do not enable a wildcard CORS origin to work around a changing preview hostname.
Add only the exact preview origin if that preview really needs backend access.
Vercel env reference: [Environment variables](https://vercel.com/docs/environment-variables).
Browser env warning: [Next.js environment variables](https://nextjs.org/docs/app/guides/environment-variables).

## 6. Verify the deployed private demo

1. Open the Vercel URL in a private browser window. It must challenge for the demo
   login. Wrong/missing credentials must not reveal jobs or create work.
2. Log in. The New Repair page must show only **Repair trusted off-by-one fixture**;
   custom repositories, prompts, files, paths, uploads and commands are rejected
   by the backend even if someone bypasses the form. Benchmark APIs are disabled.
3. Check Settings/Overview for actual Docker/MLflow status. The laptop must remain
   running with Docker Desktop and its prepared sandbox image.
4. Start one fixture repair only when ready to spend free-tier quota. A second
   active submission must return 409; creation quota returns 429. Closing/reopening
   the browser or changing forwarded IP cannot reset the persistent hourly quota.
5. Job progress must say polling and populate the timeline, attempts and late
   telemetry updates without EventSource. Local `PROGRESS_TRANSPORT=sse` preserves
   SSE plus polling recovery. Failed jobs keep their actual status and error.
6. If Gemini returns 503/429, the UI reports provider unavailability; no success is
   fabricated. The existing youtube-dl benchmark remains unresolved and is not a
   trusted public demo fixture. A completed repair is not guaranteed by deployment.
7. Stop the backend/tunnel temporarily and confirm the offline banner. Restart
   the tunnel, update `BACKEND_URL`, and redeploy to recover its changed hostname.

Sandbox limits remain: network none, unprivileged UID 1000, no added capabilities,
no-new-privileges, read-only rootfs, bounded tmpfs/CPU/memory/PIDs, fixed test command,
and only the job source plus read-only frozen-test mounts. No Docker socket, host
home directory, project root, `.env`, Gemini or Databricks credentials are mounted
or injected. Demo startup rejects images with known provider credential env names.
Only containers created by individual jobs are cleaned up; images/volumes/user
containers are not reset or deleted. Keep demo data local and never publish it.

## 7. Local development and shutdown

For your original unrestricted LOCAL workflow, do not load `.env.deployment.local`.
Keep root `.env` unchanged and use the original loopback backend command on 8000.
Set `frontend/.env.local` to the non-secret local settings in `frontend/.env.example`
(`DEPLOYMENT_MODE=false`, local `BACKEND_URL`, `PROGRESS_TRANSPORT=sse`). Never use
that configuration with a public tunnel. Existing agent/MLflow tests remain valid.

Ctrl+C in the tunnel window removes public reachability immediately. Ctrl+C in the
demo backend window requests graceful worker shutdown. Do not reset Docker or remove
images/volumes. Do not expose Docker's daemon on TCP. Free-tier provider quotas and
laptop availability remain external limits; this setup does not add a paid service.


## Development origins and optional short demo login

The allowlist can contain BOTH `https://auto-fix-ai-mocha.vercel.app` and
`http://localhost:3000`. Root trailing slashes are normalized automatically; other
paths, wildcards and external HTTP origins remain rejected. HTTP is permitted
only for explicit localhost/127.0.0.1/::1 development origins, not general hosts.
The existing deployment settings file can retain its localhost root slash.

The login is server-configured, not hardcoded. To deliberately use a short demo
password, set `DEMO_ALLOW_SHORT_PASSWORD=true` alongside `DEMO_USERNAME` and
`DEMO_PASSWORD` in the Vercel server environment, then redeploy the frontend.
Without that opt-in, the existing 32-character minimum remains enforced.
The separate backend API token always retains its strong-token requirement.
Local login values are stored only in ignored `frontend/.env.local`; they do not
update Vercel's environment automatically. Do not commit that file or use
NEXT_PUBLIC_ for credentials. Local authentication remains opt-in through the
existing DEPLOYMENT_MODE flag; Vercel always requires authentication.
