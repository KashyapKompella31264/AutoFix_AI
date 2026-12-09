// Shared type definitions

export type JobMode = 'live' | 'benchmark';
export type JobStatus = 'queued' | 'running' | 'finished' | 'failed' | 'cancelled';
export type JobOutcome =
  | 'tests_passed'
  | 'unverified'
  | 'partial'
  | 'unresolved'
  | 'benchmark_resolved'
  | 'benchmark_unresolved'
  | 'infrastructure_error';
export type Variant = 'A' | 'B' | 'C' | 'D';
export type AgentPhase =
  | 'prepare'
  | 'plan'
  | 'investigate'
  | 'reproduce'
  | 'generate_patch'
  | 'apply_validate'
  | 'execute_tests'
  | 'decide'
  | 'finalize';

export interface JobConfig {
  test_profile_id: string;
  variant: Variant;
  expected_behavior?: string;
  max_repair_attempts: number;
  max_tool_calls: number;
  max_llm_calls: number;
}

export interface ToolCall {
  name: string;
  args: Record<string, any>;
  result: ToolResult;
  attempt: number;
  timestamp: string;
}

export interface ToolResult {
  ok: boolean;
  data: any;
  error_code: string | null;
  duration_ms: number;
  truncated: boolean;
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

export type EventType =
  | 'queued'
  | 'started'
  | 'phase_changed'
  | 'tool_started'
  | 'tool_finished'
  | 'baseline_result'
  | 'patch_proposed'
  | 'patch_applied'
  | 'test_result'
  | 'retry'
  | 'evaluation_result'
  | 'telemetry_status'
  | 'finished'
  | 'failed'
  | 'cancelled';