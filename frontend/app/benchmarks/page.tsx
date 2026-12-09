'use client';

import { useEffect, useState } from 'react';
import { fetchBenchmarkTasks, startBenchmarkCampaign, fetchCampaigns } from '@/lib/api';
import { StatusBadge, VariantBadge } from '@/components/StatusBadge';
import { formatDate } from '@/lib/utils';
import { FlaskConical, Play, RefreshCw, BarChart2, Check, X } from 'lucide-react';

export default function BenchmarksPage() {
  const [tasks, setTasks] = useState<any[]>([]);
  const [campaigns, setCampaigns] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [selectedTasks, setSelectedTasks] = useState<string[]>([]);
  const [selectedVariants, setSelectedVariants] = useState<string[]>(['D']);

  useEffect(() => {
    async function loadData() {
      try {
        const [tasksData, campaignsData] = await Promise.all([
          fetchBenchmarkTasks(),
          fetchCampaigns(),
        ]);
        setTasks(tasksData);
        setCampaigns(campaignsData);
      } catch (e) {
        console.error('Failed to load benchmarks:', e);
      } finally {
        setLoading(false);
      }
    }
    loadData();
  }, []);

  const handleStartCampaign = async () => {
    if (selectedTasks.length === 0) return;
    setStarting(true);
    try {
      await startBenchmarkCampaign({
        task_ids: selectedTasks,
        variants: selectedVariants as any,
      });
      // Refresh campaigns
      const campaignsData = await fetchCampaigns();
      setCampaigns(campaignsData);
      setSelectedTasks([]);
    } catch (e) {
      alert('Failed to start campaign: ' + (e as Error).message);
    } finally {
      setStarting(false);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center h-[400px]">
        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary"></div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2">
            <FlaskConical className="h-6 w-6" />
            Benchmark Lab
          </h1>
          <p className="text-muted-foreground">Run BugsInPy evaluation campaigns across A–D variants</p>
        </div>
      </div>

      {/* Task Selection */}
      <div className="card p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-semibold">Select Tasks</h2>
          <span className="text-sm text-muted-foreground">{selectedTasks.length} selected</span>
        </div>

        {tasks.length === 0 ? (
          <div className="text-center py-8 text-muted-foreground">
            <FlaskConical className="h-8 w-8 mx-auto mb-2 opacity-50" />
            <p>No curated tasks available. Calibrate tasks first.</p>
          </div>
        ) : (
          <div className="space-y-2 max-h-96 overflow-y-auto">
            {tasks.map((task) => (
              <label
                key={task.task_id}
                className="flex items-center gap-4 p-4 border border-border rounded-lg hover:bg-muted/50 transition-colors cursor-pointer"
              >
                <input
                  type="checkbox"
                  disabled={!task.ready}
                  checked={selectedTasks.includes(task.task_id)}
                  onChange={(e) => setSelectedTasks(e.target.checked
                    ? [...selectedTasks, task.task_id]
                    : selectedTasks.filter(t => t !== task.task_id)
                  )}
                  className="h-4 w-4 rounded border-border text-primary focus:ring-primary"
                />
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="font-mono font-medium">{task.task_id}</span>
                    {task.ready && <Check className="h-4 w-4 text-green-500" aria-label="Calibrated" />}
                    {!task.ready && <X className="h-4 w-4 text-red-500" aria-label="Not calibrated" />}
                  </div>
                  <p className="text-sm text-muted-foreground truncate">{task.issue_text}</p>
                  <div className="flex items-center gap-2 mt-1 text-xs text-muted-foreground">
                    <span className="px-2 py-0.5 rounded bg-secondary text-secondary-foreground">{task.profile_id}</span>
                    <span className="font-mono">{task.repo_url}</span>
                  </div>
                </div>
              </label>
            ))}
          </div>
        )}
      </div>

      {/* Variant Selection */}
      <div className="card p-6">
        <h2 className="text-lg font-semibold mb-4">Select Variants</h2>
        <div className="grid gap-2 sm:grid-cols-4">
          {['A', 'B', 'C', 'D'].map((v) => (
            <label key={v} className={`
              px-4 py-3 rounded-lg border-2 text-center cursor-pointer transition-colors
              ${selectedVariants.includes(v)
                ? 'border-primary bg-primary/5 text-primary'
                : 'border-border hover:border-primary/50'
              }
            `}>
              <input
                type="checkbox"
                checked={selectedVariants.includes(v)}
                onChange={(e) => setSelectedVariants(e.target.checked
                  ? [...selectedVariants, v]
                  : selectedVariants.filter(x => x !== v)
                )}
                className="sr-only"
              />
              <div>
                <div className="font-semibold">Variant {v}</div>
                <div className="text-xs text-muted-foreground">
                  {v === 'A' && 'Baseline (no tools)'}
                  {v === 'B' && 'Basic tools (list/read/rg)'}
                  {v === 'C' && 'AST-aware (tools + AST)'}
                  {v === 'D' && 'Full + test feedback'}
                </div>
              </div>
            </label>
          ))}
        </div>
      </div>

      {/* Start Campaign Button */}
      <div className="flex justify-end">
        <button
          onClick={handleStartCampaign}
          disabled={selectedTasks.length === 0 || selectedVariants.length === 0 || starting}
          className="px-6 py-3 bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
        >
          {starting ? (
            <>
              <RefreshCw className="h-5 w-5 animate-spin" />
              Starting...
            </>
          ) : (
            <>
              <Play className="h-5 w-5" />
              Start Campaign ({selectedTasks.length} tasks × {selectedVariants.length} variants)
            </>
          )}
        </button>
      </div>

      {/* Campaigns */}
      <div className="card">
        <div className="p-4 border-b border-border flex items-center justify-between">
          <h2 className="text-lg font-semibold">Campaigns</h2>
        </div>
        {campaigns.length === 0 ? (
          <div className="p-8 text-center text-muted-foreground">
            <BarChart2 className="h-8 w-8 mx-auto mb-2 opacity-50" />
            <p>No campaigns yet. Start one above!</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr className="border-b border-border bg-muted/50">
                  <th className="text-left p-4 font-medium text-sm text-muted-foreground">Campaign ID</th>
                  <th className="text-left p-4 font-medium text-sm text-muted-foreground">Tasks</th>
                  <th className="text-left p-4 font-medium text-sm text-muted-foreground">Variants</th>
                  <th className="text-left p-4 font-medium text-sm text-muted-foreground">Status</th>
                  <th className="text-left p-4 font-medium text-sm text-muted-foreground">Created</th>
                </tr>
              </thead>
              <tbody>
                {campaigns.map((campaign) => (
                  <tr key={campaign.id} className="border-b border-border/50 hover:bg-muted/50">
                    <td className="p-4">
                      <span className="font-mono text-sm">{campaign.id.slice(0, 8)}...</span>
                    </td>
                    <td className="p-4">{campaign.task_count}</td>
                    <td className="p-4">
                      <div className="flex flex-wrap gap-1">
                        {campaign.variants.map((v: string) => (
                          <VariantBadge key={v} variant={v as any} />
                        ))}
                      </div>
                    </td>
                    <td className="p-4"><StatusBadge status={campaign.status as any} /></td>
                    <td className="p-4 text-sm text-muted-foreground">{formatDate(campaign.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}