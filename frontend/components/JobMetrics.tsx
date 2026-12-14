import { formatDuration } from '@/lib/utils';

export interface Observability {
  metrics: Record<string, number>;
  source: string;
  export_status: string;
  run_id?: string | null;
  experiment_id?: string | null;
  run_url?: string | null;
  notes?: string[];
}

const fields: [string, string, boolean?][] = [
  ['latency_ms','Job duration',true], ['attempts','Patch attempts'],
  ['llm_calls','Model requests'], ['tool_calls','Tool requests'],
  ['input_tokens','Reported input tokens'], ['output_tokens','Reported output tokens'],
  ['total_tokens','Reported total tokens'], ['baseline_tests_passed','Baseline passed'],
  ['baseline_tests_failed','Baseline failed'], ['baseline_tests_errors','Baseline errors'],
  ['final_tests_passed','Final regression passed'], ['final_tests_failed','Final regression failed'],
  ['final_tests_errors','Final regression errors'],
];

export function JobMetrics({data}: {data?: Observability}) {
  const metrics = data?.metrics || {};
  return <section className="card p-5 space-y-4" aria-label="Recorded repair metrics">
    <div className="flex flex-wrap justify-between gap-2">
      <h2 className="text-lg font-semibold">Recorded repair metrics</h2>
      <span>Cloud export: {data?.export_status || 'unavailable'}</span>
    </div>
    <p className="text-sm text-muted-foreground">Measurements recorded by the backend. Cloud export status is tracked separately.</p>
    {!Object.keys(metrics).length && <p>No measurements recorded yet.</p>}
    <dl className="grid grid-cols-2 md:grid-cols-3 gap-3">
      {fields.map(([key,label,duration]) => <div key={key} className="border rounded p-3">
        <dt className="text-sm text-muted-foreground">{label}</dt>
        <dd className="font-semibold">{metrics[key] == null ? 'Unavailable' : duration ? formatDuration(metrics[key]) : metrics[key].toLocaleString()}</dd>
      </div>)}
    </dl>
    {data?.run_url && <a href={data.run_url} target="_blank" rel="noopener noreferrer" className="text-primary underline">Open this run in Databricks MLflow</a>}
    {data?.run_id && <p className="text-xs break-all">Run: {data.run_id} · Experiment: {data.experiment_id || 'Unavailable'}</p>}
    {data?.notes?.map(note => <p key={note} className="text-xs text-muted-foreground">{note}</p>)}
  </section>;
}
