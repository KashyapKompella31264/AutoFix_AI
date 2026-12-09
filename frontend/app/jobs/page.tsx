'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { fetchJobs } from '@/lib/api';
import { StatusBadge, OutcomeBadge, VariantBadge } from '@/components/StatusBadge';
import { formatDate } from '@/lib/utils';
import { Plus, Filter, Search } from 'lucide-react';

export default function JobsPage() {
  const [jobs, setJobs] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [page, setPage] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const PAGE_SIZE = 20;

  useEffect(() => {
    async function loadJobs() {
      setLoading(true);
      try {
        const data = await fetchJobs(PAGE_SIZE + 1, page * PAGE_SIZE, query, status);
        setJobs(data.slice(0, PAGE_SIZE));
        setHasMore(data.length > PAGE_SIZE);
        setError('');

      } catch (e) {
        setError((e as Error).message);
      } finally {
        setLoading(false);
      }
    }
    loadJobs();
  }, [page, query, status]);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold">Jobs</h1>
          <p className="text-muted-foreground">All repair and benchmark jobs</p>
        </div>
        <Link href="/repair/new" className="px-4 py-2 bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 transition-colors flex items-center gap-2">
          <Plus className="h-4 w-4" />
          New Repair
        </Link>
      </div>

      {/* Filters */}
      <div className="card p-4 flex flex-wrap gap-4">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
          <input type="text" value={query} onChange={e => { setQuery(e.target.value); setPage(0); }} placeholder="Search jobs..." className="w-full pl-10 pr-4 py-2 rounded-lg border border-border bg-background focus:ring-primary" />
        </div>
        <select aria-label="Job status" value={status} onChange={e => { setStatus(e.target.value); setPage(0); }} className="border rounded p-2 bg-background">
          <option value="">All statuses</option>
          {['queued','running','finished','failed','cancelled'].map(value => <option key={value} value={value}>{value}</option>)}
        </select>
      </div>

      {error && <p role="alert" className="text-red-600">{error}</p>}
      {/* Jobs Table */}
      <div className="card overflow-hidden">
        {loading ? (
          <div className="p-8 text-center">
            <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary mx-auto"></div>
          </div>
        ) : jobs.length === 0 ? (
          <div className="p-8 text-center text-muted-foreground">
            <p>No jobs found. <Link href="/repair/new" className="text-primary hover:underline">Create your first job</Link></p>
          </div>
        ) : (
          <>
            <table className="w-full">
              <thead>
                <tr className="border-b border-border bg-muted/50">
                  <th className="text-left p-4 font-medium text-sm text-muted-foreground">Job ID</th>
                  <th className="text-left p-4 font-medium text-sm text-muted-foreground">Mode</th>
                  <th className="text-left p-4 font-medium text-sm text-muted-foreground">Repository</th>
                  <th className="text-left p-4 font-medium text-sm text-muted-foreground">Variant</th>
                  <th className="text-left p-4 font-medium text-sm text-muted-foreground">Status</th>
                  <th className="text-left p-4 font-medium text-sm text-muted-foreground">Outcome</th>
                  <th className="text-left p-4 font-medium text-sm text-muted-foreground">Created</th>
                  <th className="text-left p-4 font-medium text-sm text-muted-foreground">Actions</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((job) => (
                  <tr key={job.id} className="border-b border-border/50 hover:bg-muted/50">
                    <td className="p-4">
                      <Link href={`/jobs/${job.id}`} className="font-mono text-sm text-primary hover:underline">
                        {job.id.slice(0, 8)}...
                      </Link>
                    </td>
                    <td className="p-4">
                      <span className="px-2 py-0.5 rounded text-xs font-medium bg-secondary text-secondary-foreground">
                        {job.mode}
                      </span>
                    </td>
                    <td className="p-4 text-sm truncate max-w-xs">{job.repo || 'N/A'}</td>
                    <td className="p-4">
                      {job.config?.variant && <VariantBadge variant={job.config.variant as any} />}
                    </td>
                    <td className="p-4"><StatusBadge status={job.status as any} /></td>
                    <td className="p-4"><OutcomeBadge outcome={job.outcome as any} /></td>
                    <td className="p-4 text-sm text-muted-foreground">{formatDate(job.created_at)}</td>
                    <td className="p-4">
                      <Link href={`/jobs/${job.id}`} className="text-sm text-primary hover:underline">View</Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            {/* Pagination */}
            {(page > 0 || hasMore) && (
              <div className="p-4 border-t border-border flex items-center justify-between">
                <span className="text-sm text-muted-foreground">
                  Page {page + 1}
                </span>
                <div className="flex gap-2">
                  <button
                    onClick={() => setPage(p => Math.max(0, p - 1))}
                    disabled={page === 0}
                    className="px-3 py-1.5 border border-border rounded-lg hover:bg-muted disabled:opacity-50 disabled:cursor-not-allowed text-sm"
                  >
                    Previous
                  </button>
                  <button
                    onClick={() => setPage(p => p + 1)}
                    disabled={!hasMore}
                    className="px-3 py-1.5 border border-border rounded-lg hover:bg-muted disabled:opacity-50 disabled:cursor-not-allowed text-sm"
                  >
                    Next
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}