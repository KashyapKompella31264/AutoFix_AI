'use client';

import { useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import { ArrowLeft, Download, RotateCcw, X } from 'lucide-react';
import Link from 'next/link';
import { fetchJob, createEventSource, downloadPatch, fetchDeployment, cancelJob } from '@/lib/api';
import { mergeEvents, providerMessage } from '@/lib/progress';
import { JobMetrics } from '@/components/JobMetrics';
import { Timeline } from '@/components/Timeline';
import { DiffViewer } from '@/components/DiffViewer';
import { TestReport } from '@/components/TestReport';
import { StatusBadge, OutcomeBadge, VariantBadge } from '@/components/StatusBadge';
import { cn, formatDate, formatDuration } from '@/lib/utils';

export default function JobDetailPage() {
  const params = useParams();
  const jobId = params.id as string;
  const [job, setJob] = useState<any>(null);
  const [events, setEvents] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [connecting, setConnecting] = useState(false);

  const [connectionError, setConnectionError] = useState('');
  const [transport, setTransport] = useState('poll');
  useEffect(() => {
    let active = true, inFlight = false, startedSse = false;
    let es: EventSource | null = null;
    let poll: ReturnType<typeof setInterval> | undefined;
    setJob(null); setEvents([]); setLoading(true); setConnectionError('');
    const terminal = (value: string) => ['finished','failed','cancelled'].includes(value);
    async function refresh() {
      if (inFlight) return;
      inFlight = true;
      try {
        const [latest, settings] = await Promise.all([fetchJob(jobId), fetchDeployment()]);
        if (!active) return;
        setJob(latest); setEvents(prev => mergeEvents(prev, latest.progress?.events || []));
        setConnectionError(''); setTransport(settings.progress_transport); setConnecting(false);
        if (terminal(latest.status) && latest.result?.telemetry?.status !== 'pending') {
          es?.close(); if (poll) clearInterval(poll); return;
        }
        if (settings.progress_transport === 'sse' && !startedSse) {
          startedSse = true;
          const history = latest.progress?.events || [];
          es = createEventSource(jobId, Math.max(0, ...history.map((event: any) => event.id)));
          es.onerror = () => { es?.close(); if (active) setTransport('poll'); };
          const kinds = ['queued','started','phase_changed','tool_started','tool_finished','baseline_result','patch_proposed','patch_applied','test_result','retry','evaluation_result','telemetry_status','finished','failed','cancelled'];
          kinds.forEach(type => es?.addEventListener(type, event => {
            if (!active) return;
            try {
              const data = JSON.parse(event.data);
              setEvents(prev => mergeEvents(prev, [{id: Number(event.lastEventId), event:type, data, timestamp:data._timestamp}]));
            } catch { setTransport('poll'); es?.close(); }
          }));
        }
      } catch (error: any) { if (active) {setConnectionError(error.message); setConnecting(true);} }
      finally { inFlight = false; if (active) setLoading(false); }
    }
    // Poll from the first request, including recovery from an initial offline backend.
    poll = setInterval(() => { void refresh(); }, 3000);
    void refresh();
    return () => {active = false; es?.close(); if (poll) clearInterval(poll);};
  }, [jobId]);

  const handleCancel = async () => {
    if (confirm('Cancel this job?')) {
      try {
        await cancelJob(jobId);
        setJob(await fetchJob(jobId));
      } catch (e) {
        alert('Failed to cancel job');
      }
    }
  };

  const handleDownloadPatch = async () => {
    try {
      const content = await downloadPatch(jobId);
      const blob = new Blob([content], { type: 'text/plain' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `autofix-${jobId}.diff`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      alert('Failed to download patch');
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center h-[400px]">
        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary"></div>
      </div>
    );
  }

  if (!job) {
    return (
      <div className="text-center py-8">
        <h2 className="text-xl font-semibold">{connectionError || "Job not found"}</h2>
        <Link href="/jobs" className="text-primary hover:underline mt-4 inline-block">Back to jobs</Link>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {connectionError && <p role="alert" className="text-red-600">{connectionError}</p>}
      {providerMessage(job.error_code) && <p role="alert" className="text-amber-700">{providerMessage(job.error_code)}</p>}
      <p className="text-xs text-muted-foreground">Live progress: {transport === 'poll' ? 'polling every 3 seconds' : 'SSE with polling fallback'}</p>
      <div className="flex items-center gap-4">
        <Link href="/jobs" className="p-2 hover:bg-muted rounded-lg transition-colors">
          <ArrowLeft className="h-5 w-5" />
        </Link>
        <div className="flex-1">
          <h1 className="text-2xl font-bold">Job {job.id.slice(0, 8)}...</h1>
          <p className="text-muted-foreground text-sm">{job.mode} • {job.repo || 'N/A'}</p>
        </div>
        <div className="flex items-center gap-3">
          <StatusBadge status={job.status as any} />
          <OutcomeBadge outcome={job.outcome as any} />
          {job.config?.variant && <VariantBadge variant={job.config.variant as any} />}
          {['queued', 'running'].includes(job.status) && (
            <button onClick={handleCancel} className="px-3 py-1.5 text-sm border border-border rounded-lg hover:bg-muted transition-colors flex items-center gap-1">
              <X className="h-4 w-4" /> Cancel
            </button>
          )}
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Timeline */}
        <div className="lg:col-span-2 card p-6">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-lg font-semibold">Execution Timeline</h2>
            <div className="flex items-center gap-2">
              {connecting && <RotateCcw className="h-4 w-4 animate-spin text-primary" />}
              <span className="text-xs text-muted-foreground">{events.length} events</span>
            </div>
          </div>
          <Timeline events={events} />
        </div>

        {/* Details panel */}
        <div className="space-y-4">
          <div className="card p-4">
            <h3 className="font-semibold mb-3">Job Info</h3>
            <dl className="space-y-2 text-sm">
              <div className="flex justify-between">
                <dt className="text-muted-foreground">ID</dt>
                <dd className="font-mono">{job.id}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-muted-foreground">Mode</dt>
                <dd>{job.mode}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-muted-foreground">Repository</dt>
                <dd className="truncate max-w-[200px]">{job.repo || 'N/A'}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-muted-foreground">Base SHA</dt>
                <dd className="font-mono text-xs">{job.base_sha || 'N/A'}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-muted-foreground">Created</dt>
                <dd>{formatDate(job.created_at)}</dd>
              </div>
              {job.started_at && (
                <div className="flex justify-between">
                  <dt className="text-muted-foreground">Started</dt>
                  <dd>{formatDate(job.started_at)}</dd>
                </div>
              )}
              {job.finished_at && (
                <div className="flex justify-between">
                  <dt className="text-muted-foreground">Finished</dt>
                  <dd>{formatDate(job.finished_at)}</dd>
                </div>
              )}
              {job.result?.telemetry && <div className="space-y-1">
                <div className="flex justify-between"><dt className="text-muted-foreground">Telemetry</dt><dd>{job.result.telemetry.status}</dd></div>
                {job.result.telemetry.errors?.length > 0 && <dd className="text-red-600 text-xs break-words">{job.result.telemetry.errors.join('; ')}</dd>}
              </div>}
              {job.mlflow_run_id && (
                <div className="flex justify-between">
                  <dt className="text-muted-foreground">MLflow Run</dt>
                  <dd className="font-mono text-xs">{job.mlflow_run_id}</dd>
                </div>
              )}
            </dl>
          </div>

          {job.issue && (
            <div className="card p-4">
              <h3 className="font-semibold mb-2">Issue</h3>
              <p className="text-sm whitespace-pre-wrap">{job.issue}</p>
            </div>
          )}

          {job.expected_behavior && (
            <div className="card p-4">
              <h3 className="font-semibold mb-2">Expected Behavior</h3>
              <p className="text-sm whitespace-pre-wrap">{job.expected_behavior}</p>
            </div>
          )}

          {job.config && (
            <div className="card p-4">
              <h3 className="font-semibold mb-2">Configuration</h3>
              <dl className="space-y-1 text-sm">
                <div className="flex justify-between"><dt className="text-muted-foreground">Variant</dt><dd><VariantBadge variant={job.config.variant as any} /></dd></div>
                <div className="flex justify-between"><dt className="text-muted-foreground">Test Profile</dt><dd>{job.config.test_profile_id}</dd></div>
                <div className="flex justify-between"><dt className="text-muted-foreground">Max Attempts</dt><dd>{job.config.max_repair_attempts}</dd></div>
                <div className="flex justify-between"><dt className="text-muted-foreground">Max Tool Calls</dt><dd>{job.config.max_tool_calls}</dd></div>
                <div className="flex justify-between"><dt className="text-muted-foreground">Max LLM Calls</dt><dd>{job.config.max_llm_calls}</dd></div>
              </dl>
            </div>
          )}

          {job.result?.final_diff && (
            <div className="card p-4">
              <div className="flex items-center justify-between mb-3">
                <h3 className="font-semibold">Final Patch</h3>
                <button onClick={handleDownloadPatch} className="px-3 py-1.5 text-sm border border-border rounded-lg hover:bg-muted transition-colors flex items-center gap-1">
                  <Download className="h-4 w-4" /> Download
                </button>
              </div>
              <DiffViewer diff={job.result.final_diff} filename={`autofix-${job.id}.diff`} />
            </div>
          )}
        </div>
      </div>

      <JobMetrics data={job.observability} />

      {/* Attempts & Test Results */}
      {job.attempts && job.attempts.length > 0 && (
        <div className="card p-6">
          <h2 className="text-lg font-semibold mb-4">Attempts & Test Results</h2>
          <div className="space-y-4">
            {job.attempts.map((attempt: any, i: number) => (
              <div key={i} className="border border-border rounded-lg p-4">
                <div className="flex items-center justify-between mb-3">
                  <h3 className="font-medium">Attempt {attempt.number}</h3>
                  <div className="flex items-center gap-2">
                    <span className={cn('px-2 py-0.5 rounded text-xs font-medium',
                      attempt.status === 'tests_passed' ? 'bg-green-100 text-green-700' :
                      attempt.status === 'tests_failed' ? 'bg-red-100 text-red-700' :
                      attempt.status === 'applied' ? 'bg-blue-100 text-blue-700' :
                      'bg-gray-100 text-gray-700'
                    )}>{attempt.status.replace(/_/g, ' ')}</span>
                    <span className="text-sm text-muted-foreground">{formatDuration(attempt.latency_ms)}</span>
                    {attempt.tokens?.total_tokens && (
                      <span className="text-sm text-muted-foreground">{attempt.tokens.total_tokens} tokens</span>
                    )}
                  </div>
                </div>
                {attempt.development_test && (
                  <TestReport result={attempt.development_test} />
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {job.error_code && (
        <div className="card p-4 border-red-200 bg-red-50">
          <h3 className="font-semibold text-red-700 flex items-center gap-2">
            <X className="h-5 w-5" /> Error
          </h3>
          <p className="text-red-600 mt-1">{job.error_code}</p>
        </div>
      )}
    </div>
  );
}