'use client';

import { useEffect, useState } from 'react';
import { createJob, createFixtureJob, fetchDeployment } from '@/lib/api';
import { useRouter } from 'next/navigation';
import { Github, Loader2, AlertCircle, CheckCircle } from 'lucide-react';
import { cn } from '@/lib/utils';

type FormData = {
  mode: 'live' | 'benchmark';
  repo_url: string;
  ref: string;
  issue_text: string;
  issue_url: string;
  expected_behavior: string;
  test_profile_id: string;
  variant: 'A' | 'B' | 'C' | 'D';
};

const initialData: FormData = {
  mode: 'live',
  repo_url: '',
  ref: '',
  issue_text: '',
  issue_url: '',
  expected_behavior: '',
  test_profile_id: 'pytest',
  variant: 'D',
};

function RepositoryJobForm() {
  const router = useRouter();
  const [data, setData] = useState<FormData>(initialData);
  const [errors, setErrors] = useState<Partial<FormData>>({});
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState('');

  const validate = () => {
    const newErrors: Partial<FormData> = {};
    if (data.mode === 'live') {
      if (!data.repo_url.trim()) newErrors.repo_url = 'Repository URL is required';
      else if (!data.repo_url.startsWith('https://github.com/')) newErrors.repo_url = 'Must be a GitHub HTTPS URL';
      if (!data.issue_text.trim() && !data.issue_url.trim()) newErrors.issue_text = 'Issue description or URL is required';
    }
    setErrors(newErrors);
    return Object.keys(newErrors).length === 0;
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (data.mode !== 'live' || !validate()) return;

    setSubmitting(true);
    setSubmitError('');

    try {
      const { job_id } = await createJob({
        mode: data.mode,
        repo_url: data.repo_url || undefined,
        ref: data.ref || undefined,
        issue_text: data.issue_text || undefined,
        issue_url: data.issue_url || undefined,
        expected_behavior: data.expected_behavior || undefined,
        test_profile_id: data.test_profile_id,
        variant: data.variant,
      });
      router.push(`/jobs/${job_id}`);
    } catch (err: any) {
      setSubmitError(err.message || 'Failed to create job');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-6 max-w-2xl">
      <div>
        <label className="block text-sm font-medium mb-2">Mode</label>
        <div className="flex gap-4">
          {['live', 'benchmark'].map((mode) => (
            <label key={mode} className={cn(
              'flex items-center gap-2 px-4 py-2 rounded-lg border-2 cursor-pointer transition-colors',
              data.mode === mode
                ? 'border-primary bg-primary/5 text-primary'
                : 'border-border hover:border-primary/50'
            )}>
              <input
                type="radio"
                name="mode"
                value={mode}
                checked={data.mode === mode}
                onChange={() => setData({ ...data, mode: mode as 'live' | 'benchmark' })}
                className="sr-only"
              />
              <span className="font-medium capitalize">{mode}</span>
            </label>
          ))}
        </div>
      </div>

      {data.mode === 'live' && (
        <>
          <div>
            <label htmlFor="repo_url" className="block text-sm font-medium mb-1">
              GitHub Repository URL <span className="text-red-500">*</span>
            </label>
            <div className="relative">
              <Github className="absolute left-3 top-1/2 -translate-y-1/2 h-5 w-5 text-muted-foreground" />
              <input
                id="repo_url"
                type="url"
                value={data.repo_url}
                onChange={(e) => setData({ ...data, repo_url: e.target.value })}
                placeholder="https://github.com/owner/repo"
                className={cn(
                  'w-full pl-10 pr-4 py-2 rounded-lg border bg-background',
                  errors.repo_url ? 'border-red-500 focus:ring-red-500' : 'border-border focus:ring-primary'
                )}
                disabled={submitting}
              />
            </div>
            {errors.repo_url && <p className="mt-1 text-sm text-red-500 flex items-center gap-1"><AlertCircle className="h-3 w-3" />{errors.repo_url}</p>}
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            <div>
              <label htmlFor="ref" className="block text-sm font-medium mb-1">Branch / Tag / Commit (optional)</label>
              <input
                id="ref"
                type="text"
                value={data.ref}
                onChange={(e) => setData({ ...data, ref: e.target.value })}
                placeholder="main, v1.0, abc123..."
                className="w-full px-4 py-2 rounded-lg border border-border bg-background focus:ring-primary"
                disabled={submitting}
              />
            </div>
            <div>
              <label htmlFor="test_profile_id" className="block text-sm font-medium mb-1">Test Profile</label>
              <select
                id="test_profile_id"
                value={data.test_profile_id}
                onChange={(e) => setData({ ...data, test_profile_id: e.target.value })}
                className="w-full px-4 py-2 rounded-lg border border-border bg-background focus:ring-primary"
                disabled={submitting}
              >
                <option value="pytest">pytest</option>
                <option value="unittest" disabled>unittest</option>
                <option value="custom" disabled>Custom</option>
              </select>
            </div>
          </div>

          <div>
            <label className="block text-sm font-medium mb-1">
              Issue Description <span className="text-red-500">*</span>
            </label>
            <textarea
              value={data.issue_text}
              onChange={(e) => setData({ ...data, issue_text: e.target.value })}
              placeholder="Describe the bug: what happens, what should happen, steps to reproduce..."
              rows={4}
              className={cn(
                'w-full px-4 py-2 rounded-lg border bg-background',
                errors.issue_text ? 'border-red-500 focus:ring-red-500' : 'border-border focus:ring-primary'
              )}
              disabled={submitting}
            />
            {errors.issue_text && <p className="mt-1 text-sm text-red-500 flex items-center gap-1"><AlertCircle className="h-3 w-3" />{errors.issue_text}</p>}
          </div>

          <div>
            <label htmlFor="issue_url" className="block text-sm font-medium mb-1">Issue URL (alternative to description)</label>
            <input
              id="issue_url"
              type="url"
              value={data.issue_url}
              onChange={(e) => setData({ ...data, issue_url: e.target.value })}
              placeholder="https://github.com/owner/repo/issues/123"
              className="w-full px-4 py-2 rounded-lg border border-border bg-background focus:ring-primary"
              disabled={submitting}
            />
          </div>

          <div>
            <label htmlFor="expected_behavior" className="block text-sm font-medium mb-1">Expected Behavior (optional)</label>
            <textarea
              id="expected_behavior"
              value={data.expected_behavior}
              onChange={(e) => setData({ ...data, expected_behavior: e.target.value })}
              placeholder="What should the correct behavior be?"
              rows={3}
              className="w-full px-4 py-2 rounded-lg border border-border bg-background focus:ring-primary"
              disabled={submitting}
            />
          </div>
        </>
      )}

      {data.mode === 'benchmark' && (
        <div className="p-4 bg-yellow-50 border border-yellow-200 rounded-lg">
          <p className="text-sm text-yellow-800">
            Benchmark jobs are started from the <a href="/benchmarks" className="underline">Benchmark Lab</a>.
            Select tasks and variants there to run evaluation campaigns.
          </p>
        </div>
      )}

      <div>
        <label className="block text-sm font-medium mb-2">Variant Configuration</label>
        <div className="grid gap-2 sm:grid-cols-4">
          {['A', 'B', 'C', 'D'].map((v) => (
            <label key={v} className={cn(
              'px-4 py-2 rounded-lg border-2 text-center cursor-pointer transition-colors',
              data.variant === v
                ? 'border-primary bg-primary/5 text-primary'
                : 'border-border hover:border-primary/50'
            )}>
              <input
                type="radio"
                name="variant"
                value={v}
                checked={data.variant === v}
                onChange={() => setData({ ...data, variant: v as 'A' | 'B' | 'C' | 'D' })}
                className="sr-only"
              />
              <div>
                <div className="font-semibold">Variant {v}</div>
                <div className="text-xs text-muted-foreground">
                  {v === 'A' && 'Baseline (no tools)'}
                  {v === 'B' && 'Basic tools'}
                  {v === 'C' && 'AST-aware'}
                  {v === 'D' && 'Full + feedback'}
                </div>
              </div>
            </label>
          ))}
        </div>
      </div>

      {submitError && (
        <div className="p-4 bg-red-50 border border-red-200 rounded-lg text-red-700 flex items-center gap-2">
          <AlertCircle className="h-5 w-5 flex-shrink-0" />
          {submitError}
        </div>
      )}

      <div className="flex gap-4 pt-4 border-t border-border">
        <button
          type="submit"
          disabled={submitting || data.mode !== 'live'}
          className={cn(
            'flex-1 py-3 px-6 rounded-lg font-medium transition-colors',
            submitting
              ? 'bg-primary/50 text-primary-foreground cursor-not-allowed'
              : 'bg-primary text-primary-foreground hover:bg-primary/90'
          )}
        >
          {submitting ? (
            <>
              <Loader2 className="h-5 w-5 animate-spin mr-2" />
              Starting...
            </>
          ) : (
            <>
              <CheckCircle className="h-5 w-5 mr-2" />
              Start Repair Job
            </>
          )}
        </button>
      </div>
    </form>
  );
}

export function JobForm() {
  const [demo, setDemo] = useState<boolean | null>(null);
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const router = useRouter();
  useEffect(() => { let active = true; fetchDeployment().then(settings => active && setDemo(settings.demo_mode)).catch(e => active && setError(e.message)); return () => {active = false;}; }, []);
  if (demo === null) return <p role="status">{error || 'Loading deployment settings...'}</p>;
  if (!demo) return <RepositoryJobForm />;
  return <section className="card p-6 space-y-4 max-w-2xl">
    <h2 className="text-xl font-semibold">Trusted fixture demo</h2>
    <p>Run Variant D on the existing off-by-one Python fixture. Repository URLs, uploads, custom paths, commands and prompts are disabled.</p>
    <p>One repair at a time. Gemini availability and free-tier quotas may prevent completion.</p>
    {error && <p role="alert" className="text-red-600">{error}</p>}
    <button disabled={submitting} className="px-4 py-2 rounded bg-primary text-primary-foreground" onClick={async () => {
      setSubmitting(true); setError('');
      try { const result = await createFixtureJob(); router.push(`/jobs/${result.job_id}`); }
      catch (e: any) {setError(e.message);} finally {setSubmitting(false);}
    }}>{submitting ? 'Starting...' : 'Repair trusted off-by-one fixture'}</button>
  </section>;
}
