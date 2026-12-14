"use client";

import { useCallback, useEffect, useState } from 'react';

import { fetchCampaigns, fetchCampaign, CampaignSummary, fetchDeployment, fetchJobs, fetchJob, JobDetail, JobSummary } from '@/lib/api';

import { JobMetrics } from '@/components/JobMetrics';
import { ExperimentComparison } from '@/components/Metrics';

import { experimentCsv } from '@/lib/experiments';

import Link from 'next/link';



function BenchmarkExperimentsPage() {

  const [campaigns, setCampaigns] = useState<CampaignSummary[]>([]);

  const [selected, setSelected] = useState('');

  const [detail, setDetail] = useState<Awaited<ReturnType<typeof fetchCampaign>> | null>(null);

  const [error, setError] = useState('');

  const [loading, setLoading] = useState(false);

  const refresh = useCallback(async () => {

    setLoading(true);

    try {

      setCampaigns(await fetchCampaigns());

      setDetail(selected ? await fetchCampaign(selected) : null);

      setError('');

    } catch (failure) { setError((failure as Error).message); }

    finally { setLoading(false); }

  }, [selected]);

  useEffect(() => { void refresh(); const timer=setInterval(() => void refresh(),5000); return () => clearInterval(timer); }, [refresh]);

  const exportCsv = () => {

    if (!detail) return;

    const url=URL.createObjectURL(new Blob([experimentCsv(detail.metrics)], {type:'text/csv;charset=utf-8'}));

    const anchor=document.createElement('a'); anchor.href=url; anchor.download=`campaign-${selected}.csv`; anchor.click(); URL.revokeObjectURL(url);

  };

  return <div className="space-y-6">

    <h1 className="text-2xl font-bold">Experiments</h1>

    <p className="text-muted-foreground">Measured results from completed benchmark jobs. Pending jobs do not count as evaluated tasks.</p>

    {error && <p role="alert" className="text-red-600">{error}</p>}

    <div className="card p-4 flex gap-4">

      <select aria-label="Campaign" value={selected} onChange={event => {setSelected(event.target.value); setDetail(null);}} className="border rounded p-2 bg-background">

        <option value="">Select a campaign</option>

        {campaigns.map(campaign => <option key={campaign.id} value={campaign.id}>{campaign.id.slice(0,8)} — {campaign.status}</option>)}

      </select>

      <button onClick={() => void refresh()} disabled={loading}>Refresh</button>

      <button onClick={exportCsv} disabled={!detail || loading}>Export CSV</button>

    </div>

    {detail ? <>

      <p>Campaign status: {detail.status}</p>

      <ExperimentComparison data={detail.metrics} />

      <div className="card p-4 space-y-3">{detail.jobs.map(job => <div key={job.id} className="flex gap-4 flex-wrap">

        <Link href={`/jobs/${job.id}`} className="text-primary underline">{job.task_id} · Variant {job.variant}</Link>

        <span>{job.status}: {job.outcome || 'Awaiting result'}</span>

        {job.error_code && <span className="text-red-600">{job.error_code}</span>}

        {job.mlflow_run_id && <span className="font-mono">MLflow: {job.mlflow_run_id}</span>}

      </div>)}</div>

    </> : <p>{loading ? 'Loading campaign results...' : 'Select a campaign to see its recorded results.'}</p>}

  </div>;

}



function DemoRepairMetrics() {
  const [jobs, setJobs] = useState<JobSummary[]>([]);
  const [selected, setSelected] = useState('');
  const [job, setJob] = useState<JobDetail | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true, busy = false;
    const refresh = async () => {
      if (busy) return; busy = true;
      try {
        const [rows, detail] = await Promise.all([fetchJobs(), selected ? fetchJob(selected) : Promise.resolve(null)]);
        if (active) {setJobs(rows); setJob(detail); setError('');}
      } catch (e: any) {if (active) setError(e.message);}
      finally {busy = false;}
    };
    void refresh(); const timer = setInterval(() => {void refresh();}, 5000);
    return () => {active = false; clearInterval(timer);};
  }, [selected]);
  return <div className="space-y-5">
    <h1 className="text-2xl font-bold">Repair metrics</h1>
    <p>Demo fixture jobs and their recorded measurements. Benchmark campaigns are disabled in demo mode.</p>
    {error && <p role="alert" className="text-red-600">{error}</p>}
    <label className="block">Repair job
      <select aria-label="Repair job" value={selected} className="border rounded p-2 ml-3 bg-background" onChange={e => {setSelected(e.target.value); setJob(null);}}>
        <option value="">Select a repair job</option>
        {jobs.map(row => <option key={row.id} value={row.id}>{row.id.slice(0,8)} · {row.status} · {row.outcome || 'Awaiting result'}</option>)}
      </select>
    </label>
    {job ? <><Link href={`/jobs/${job.id}`} className="text-primary underline">View repair and test evidence</Link><JobMetrics data={job.observability} /></> : <p>Select a repair job to inspect its metrics.</p>}
  </div>;
}

export default function ExperimentsPage() {
  const [demo, setDemo] = useState<boolean | null>(null);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let active = true;
    fetchDeployment().then(value => {if (active) {setDemo(value.demo_mode); setError('');}}).catch(e => active && setError(e.message));
    return () => {active = false;};
  }, [retry]);
  if (demo === null) return <div><p role="status">{error || 'Loading metrics configuration...'}</p>{error && <button onClick={() => setRetry(value => value+1)}>Retry</button>}</div>;
  return demo ? <DemoRepairMetrics /> : <BenchmarkExperimentsPage />;
}
