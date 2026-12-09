'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import {
  Bug,
  Play,
  FlaskConical,
  BarChart2,
  History,
  Settings,
  CheckCircle,
  XCircle,
  AlertCircle,
  Clock,
  Zap,
  GitBranch,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { healthStatus, healthDetail } from '@/lib/health';

interface HealthData {
  python: boolean;
  git: boolean;
  docker: boolean;
  gemini: boolean;
  mlflow: boolean;
  sandbox_image: boolean;
  config: Record<string, any>;
  details?: Record<string, any>;
}

interface JobSummary {
  id: string;
  mode: string;
  repo: string | null;
  base_sha: string | null;
  status: string;
  outcome: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export default function Dashboard() {
  const [health, setHealth] = useState<HealthData | null>(null);
  const [recentJobs, setRecentJobs] = useState<JobSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [healthError, setHealthError] = useState<string | null>(null);

  useEffect(() => {
    async function fetchData() {
      try {
        await Promise.all([
          fetch('/api/health').then(async res => {
            if (!res.ok) throw new Error(`Health endpoint returned HTTP ${res.status}`);
            const data = await res.json();
            if (typeof data.docker !== 'boolean' || typeof data.mlflow !== 'boolean') throw new Error('Invalid health response');
            setHealth(data);
          }).catch(error => setHealthError(error.message)),
          fetch('/api/jobs?limit=5').then(async res => {
            if (res.ok) setRecentJobs(await res.json());
          }).catch(error => console.error('Failed to fetch jobs:', error)),
        ]);
      } catch (e) {
        console.error('Failed to fetch dashboard data:', e);
      } finally {
        setLoading(false);
      }
    }
    fetchData();
  }, []);

  const statusIcon = (ok: boolean) => ok ? (
    <CheckCircle className="h-5 w-5 text-green-500" />
  ) : (
    <XCircle className="h-5 w-5 text-red-500" />
  );

  const statusBadge = (status: string) => {
    const variants: Record<string, string> = {
      queued: 'bg-gray-100 text-gray-700',
      running: 'bg-blue-100 text-blue-700',
      finished: 'bg-green-100 text-green-700',
      failed: 'bg-red-100 text-red-700',
      cancelled: 'bg-yellow-100 text-yellow-700',
    };
    return <span className={cn('px-2 py-1 rounded-full text-xs font-medium', variants[status] || 'bg-gray-100 text-gray-700')}>{status}</span>;
  };

  const outcomeBadge = (outcome: string | null) => {
    if (!outcome) return null;
    const variants: Record<string, string> = {
      tests_passed: 'bg-green-100 text-green-700',
      unverified: 'bg-yellow-100 text-yellow-700',
      partial: 'bg-orange-100 text-orange-700',
      unresolved: 'bg-red-100 text-red-700',
      benchmark_resolved: 'bg-emerald-100 text-emerald-700',
      benchmark_unresolved: 'bg-red-100 text-red-700',
      infrastructure_error: 'bg-gray-100 text-gray-700',
    };
    return <span className={cn('px-2 py-1 rounded-full text-xs font-medium', variants[outcome] || 'bg-gray-100 text-gray-700')}>{outcome.replace(/_/g, ' ')}</span>;
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center h-full">
        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary"></div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold tracking-tight">AutoFix AI</h1>
        <p className="text-muted-foreground mt-1">Autonomous Python software repair agent</p>
      </div>

      {healthError && <p role="alert" className="text-red-600">System health unavailable: {healthError}</p>}
      {/* System Health */}
      <section className="grid gap-4 md:grid-cols-2 lg:grid-cols-6">
        {health && [
          { key: 'python', label: 'Python', icon: <Zap className="h-4 w-4" />, ok: health.python },
          { key: 'git', label: 'Git', icon: <GitBranch className="h-4 w-4" />, ok: health.git },
          { key: 'docker', label: 'Docker', icon: <Box className="h-4 w-4" />, ok: health.docker },
          { key: 'gemini', label: 'Gemini API', icon: <Bug className="h-4 w-4" />, ok: health.gemini },
          { key: 'mlflow', label: 'MLflow', icon: <BarChart2 className="h-4 w-4" />, ok: health.mlflow },
          { key: 'sandbox_image', label: 'Sandbox Image', icon: <FlaskConical className="h-4 w-4" />, ok: health.sandbox_image },
        ].map((item, i) => (
          <div key={i} className="card p-4">
            <div className="flex items-center gap-2">
              <div className="p-2 bg-primary/10 rounded-lg text-primary">{item.icon}</div>
              <div>
                <p className="font-medium">{item.label}</p>
                <p className="text-xs text-muted-foreground">{healthStatus(health, item.key)}</p>
              </div>
            </div>
            <p className="mt-2 text-xs text-muted-foreground break-words">{healthDetail(health, item.key)}</p>
            <div className="mt-3 flex justify-end">{statusIcon(item.ok)}</div>
          </div>
        ))}
      </section>

      {/* Quick Actions */}
      <section>
        <h2 className="text-xl font-semibold mb-4">Quick Actions</h2>
        <div className="grid gap-4 md:grid-cols-3">
          <Link href="/repair/new" className="card p-6 hover:shadow-lg transition-shadow">
            <div className="flex items-center gap-4">
              <div className="p-3 bg-primary/10 rounded-xl text-primary">
                <Play className="h-6 w-6" />
              </div>
              <div>
                <h3 className="font-semibold text-lg">New Repair</h3>
                <p className="text-sm text-muted-foreground">Submit a GitHub repo and bug description</p>
              </div>
            </div>
          </Link>

          <Link href="/benchmarks" className="card p-6 hover:shadow-lg transition-shadow">
            <div className="flex items-center gap-4">
              <div className="p-3 bg-green-100 rounded-xl text-green-600">
                <FlaskConical className="h-6 w-6" />
              </div>
              <div>
                <h3 className="font-semibold text-lg">Benchmark Lab</h3>
                <p className="text-sm text-muted-foreground">Run BugsInPy evaluation campaigns</p>
              </div>
            </div>
          </Link>

          <Link href="/experiments" className="card p-6 hover:shadow-lg transition-shadow">
            <div className="flex items-center gap-4">
              <div className="p-3 bg-purple-100 rounded-xl text-purple-600">
                <BarChart2 className="h-6 w-6" />
              </div>
              <div>
                <h3 className="font-semibold text-lg">Experiments</h3>
                <p className="text-sm text-muted-foreground">Compare A–D variant results</p>
              </div>
            </div>
          </Link>
        </div>
      </section>

      {/* Recent Jobs */}
      <section>
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-xl font-semibold">Recent Jobs</h2>
          <Link href="/jobs" className="text-sm text-primary hover:underline">View all</Link>
        </div>
        <div className="card overflow-hidden">
          <table className="w-full">
            <thead>
              <tr className="border-b border-border">
                <th className="text-left p-4 font-medium text-sm text-muted-foreground">Job</th>
                <th className="text-left p-4 font-medium text-sm text-muted-foreground">Mode</th>
                <th className="text-left p-4 font-medium text-sm text-muted-foreground">Repository</th>
                <th className="text-left p-4 font-medium text-sm text-muted-foreground">Status</th>
                <th className="text-left p-4 font-medium text-sm text-muted-foreground">Outcome</th>
                <th className="text-left p-4 font-medium text-sm text-muted-foreground">Created</th>
              </tr>
            </thead>
            <tbody>
              {recentJobs.length === 0 ? (
                <tr>
                  <td colSpan={6} className="p-8 text-center text-muted-foreground">No jobs yet. Start a new repair!</td>
                </tr>
              ) : (
                recentJobs.map((job) => (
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
                    <td className="p-4">{statusBadge(job.status)}</td>
                    <td className="p-4">{outcomeBadge(job.outcome)}</td>
                    <td className="p-4 text-sm text-muted-foreground">
                      {new Date(job.created_at).toLocaleString()}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

// Missing import
import { Box } from 'lucide-react';