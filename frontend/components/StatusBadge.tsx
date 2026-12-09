'use client';

import { cn } from '@/lib/utils';

type Status = 'queued' | 'running' | 'finished' | 'failed' | 'cancelled';
type Outcome =
  | 'tests_passed'
  | 'unverified'
  | 'partial'
  | 'unresolved'
  | 'benchmark_resolved'
  | 'benchmark_unresolved'
  | 'infrastructure_error';

export function StatusBadge({ status }: { status: Status }) {
  const variants: Record<Status, string> = {
    queued: 'bg-gray-100 text-gray-700',
    running: 'bg-blue-100 text-blue-700',
    finished: 'bg-green-100 text-green-700',
    failed: 'bg-red-100 text-red-700',
    cancelled: 'bg-yellow-100 text-yellow-700',
  };

  return (
    <span className={cn('px-2 py-1 rounded-full text-xs font-medium', variants[status])}>
      {status.charAt(0).toUpperCase() + status.slice(1)}
    </span>
  );
}

export function OutcomeBadge({ outcome }: { outcome: Outcome | null }) {
  if (!outcome) return null;

  const variants: Record<Outcome, string> = {
    tests_passed: 'bg-green-100 text-green-700',
    unverified: 'bg-yellow-100 text-yellow-700',
    partial: 'bg-orange-100 text-orange-700',
    unresolved: 'bg-red-100 text-red-700',
    benchmark_resolved: 'bg-emerald-100 text-emerald-700',
    benchmark_unresolved: 'bg-red-100 text-red-700',
    infrastructure_error: 'bg-gray-100 text-gray-700',
  };

  return (
    <span className={cn('px-2 py-1 rounded-full text-xs font-medium', variants[outcome])}>
      {outcome.replace(/_/g, ' ')}
    </span>
  );
}

export function VariantBadge({ variant }: { variant: 'A' | 'B' | 'C' | 'D' }) {
  const colors: Record<string, string> = {
    A: 'bg-gray-100 text-gray-700',
    B: 'bg-blue-100 text-blue-700',
    C: 'bg-purple-100 text-purple-700',
    D: 'bg-green-100 text-green-700',
  };

  const labels: Record<string, string> = {
    A: 'Baseline',
    B: 'Basic Tools',
    C: 'AST-Aware',
    D: 'Full + Feedback',
  };

  return (
    <span className={cn('px-2 py-0.5 rounded text-xs font-medium', colors[variant])}>
      {variant} — {labels[variant]}
    </span>
  );
}