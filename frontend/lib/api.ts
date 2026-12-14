const API_BASE = '/api';

async function apiRequest(input: string, init?: RequestInit): Promise<Response> {
  let response: Response;
  try { response = await fetch(input, {...init, cache: 'no-store'}); }
  catch { throw new Error('Backend offline or tunnel unavailable. Retry when the laptop backend is running.'); }
  if (!response.ok) {
    let detail = '';
    try { detail = (await response.clone().json()).detail || ''; } catch {}
    if (response.status === 401) throw new Error('Authentication required. Reload and sign in to the private demo.');
    if (response.status === 429) throw new Error(detail || 'Rate limit reached. Try again later.');
    if (response.status >= 500) throw new Error(detail || 'Backend or AI provider unavailable. Retry later.');
    throw new Error(detail || `Request failed (HTTP ${response.status})`);
  }
  return response;
}

export async function fetchDeployment(): Promise<{demo_mode: boolean; progress_transport: 'sse' | 'poll'}> {
  return (await apiRequest(`${API_BASE}/deployment`)).json();
}

export async function createFixtureJob(): Promise<{job_id: string}> {
  return (await apiRequest(`${API_BASE}/jobs/fixtures/off-by-one`, {method: 'POST'})).json();
}


export interface JobSummary {
  id: string;
  mode: string;
  config: Record<string, any>;
  repo: string | null;
  base_sha: string | null;
  status: string;
  outcome: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface JobDetail {
  observability?: import("@/components/JobMetrics").Observability;
  id: string;
  mode: string;
  repo: string | null;
  base_sha: string | null;
  issue: string | null;
  expected_behavior: string | null;
  config: Record<string, any>;
  status: string;
  outcome: string | null;
  progress: Record<string, any>;
  attempts: PatchAttempt[];
  result: Record<string, any> | null;
  error_code: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  cancel_requested: boolean;
  mlflow_run_id: string | null;
}

export interface PatchAttempt {
  number: number;
  diff_hash: string;
  patch_path: string | null;
  development_test: TestResult | null;
  latency_ms: number;
  tokens: Record<string, number>;
  status: string;
}

export interface TestResult {
  exit_code: number;
  duration_ms: number;
  targets: string[];
  passed: number;
  failed: number;
  errors: number;
  skipped: number;
  failure_snippets: string[];
  meaningful_pass: boolean;
}

export interface SSEEvent {
  id: number;
  event: string;
  data: Record<string, any>;
  timestamp: string;
}

export interface BenchmarkTask {
  task_id: string;
  repo_url: string;
  buggy_sha: string;
  issue_text: string;
  issue_source: string;
  profile_id: string;
  ready: boolean;
}

export interface CampaignSummary {
  id: string;
  task_count: number;
  variants: string[];
  status: string;
  created_at: string;
}

export interface HealthResponse {
  details?: Record<string, import("./health").ComponentHealth>;
  python: boolean;
  git: boolean;
  docker: boolean;
  gemini: boolean;
  mlflow: boolean;
  sandbox_image: boolean;
  config: Record<string, any>;
}

export async function fetchHealth(): Promise<HealthResponse> {
  const res = await apiRequest(`${API_BASE}/health`);
  if (!res.ok) throw new Error('Failed to fetch health');
  return res.json();
}

export async function fetchJobs(limit = 50, offset = 0, query = "", status = ""): Promise<JobSummary[]> {
  const res = await apiRequest(`${API_BASE}/jobs?limit=${limit}&offset=${offset}&q=${encodeURIComponent(query)}&status=${encodeURIComponent(status)}`);
  if (!res.ok) throw new Error('Failed to fetch jobs');
  return res.json();
}

export async function fetchJob(id: string): Promise<JobDetail> {
  const res = await apiRequest(`${API_BASE}/jobs/${id}`);
  if (!res.ok) throw new Error('Failed to fetch job');
  return res.json();
}

export async function createJob(data: {
  mode: string;
  repo_url?: string;
  ref?: string;
  issue_text?: string;
  issue_url?: string;
  expected_behavior?: string;
  test_profile_id: string;
  variant: string;
}): Promise<{ job_id: string }> {
  const res = await apiRequest(`${API_BASE}/jobs`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = await res.json();
    throw new Error(err.detail || 'Failed to create job');
  }
  return res.json();
}

export async function cancelJob(id: string): Promise<{ cancelled: boolean }> {
  const res = await apiRequest(`${API_BASE}/jobs/${id}/cancel`, { method: 'POST' });
  if (!res.ok) throw new Error('Failed to cancel job');
  return res.json();
}

export async function downloadPatch(id: string): Promise<string> {
  const res = await apiRequest(`${API_BASE}/jobs/${id}/patch`);
  if (!res.ok) throw new Error('Failed to download patch');
  return res.text();
}

export async function fetchBenchmarkTasks(): Promise<BenchmarkTask[]> {
  const res = await apiRequest(`${API_BASE}/benchmarks/tasks`);
  if (!res.ok) throw new Error('Failed to fetch tasks');
  return res.json();
}

export async function startBenchmarkCampaign(data: {
  task_ids: string[];
  variants: string[];
}): Promise<CampaignSummary> {
  const res = await apiRequest(`${API_BASE}/benchmarks/runs`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  if (!res.ok) { const error = await res.json(); throw new Error(error.detail || 'Failed to start campaign'); }
  return res.json();
}

export async function fetchCampaigns(): Promise<CampaignSummary[]> {
  const res = await apiRequest(`${API_BASE}/benchmarks/runs`);
  if (!res.ok) throw new Error('Failed to fetch campaigns');
  return res.json();
}

export async function fetchCampaign(id: string): Promise<CampaignSummary & {jobs: Record<string, any>[]; metrics: Record<string, any>[]}> {
  const res = await apiRequest(`${API_BASE}/benchmarks/runs/${id}`);
  if (!res.ok) throw new Error('Failed to fetch campaign results');
  return res.json();
}

export function createEventSource(jobId: string, lastEventId = 0): EventSource {
  const url = `${API_BASE}/jobs/${jobId}/events${lastEventId > 0 ? `?lastEventId=${lastEventId}` : ''}`;
  return new EventSource(url);
}
