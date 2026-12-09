'use client';

import { cn } from '@/lib/utils';
import { formatDuration } from '@/lib/utils';
import { TestTube, CheckCircle, XCircle, AlertCircle, MinusCircle } from 'lucide-react';

interface TestResult {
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

export function TestReport({ result }: { result: TestResult | null }) {
  if (!result) {
    return (
      <div className="text-center py-8 text-muted-foreground">
        <TestTube className="h-8 w-8 mx-auto mb-2 opacity-50" />
        <p>No test results yet</p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Summary */}
      <div className="grid gap-4 sm:grid-cols-4">
        <StatCard label="Passed" value={result.passed} icon={<CheckCircle className="h-5 w-5 text-green-500" />} color="green" />
        <StatCard label="Failed" value={result.failed} icon={<XCircle className="h-5 w-5 text-red-500" />} color="red" />
        <StatCard label="Errors" value={result.errors} icon={<AlertCircle className="h-5 w-5 text-yellow-500" />} color="yellow" />
        <StatCard label="Skipped" value={result.skipped} icon={<MinusCircle className="h-5 w-5 text-gray-500" />} color="gray" />
      </div>

      {/* Overall status */}
      <div className={cn(
        'p-4 rounded-lg text-center font-medium',
        result.meaningful_pass ? 'bg-green-50 text-green-700 border border-green-200' : 'bg-red-50 text-red-700 border border-red-200'
      )}>
        {result.meaningful_pass ? (
          <>
            <CheckCircle className="h-6 w-6 inline mr-2" /> Tests Passed
          </>
        ) : (
          <>
            <XCircle className="h-6 w-6 inline mr-2" /> Tests Failed
          </>
        )}
        <span className="ml-4 text-sm text-muted-foreground">
          Exit code: {result.exit_code} • Duration: {formatDuration(result.duration_ms)} • Targets: {result.targets.join(', ') || 'none'}
        </span>
      </div>

      {/* Failure snippets */}
      {result.failure_snippets.length > 0 && (
        <details className="group">
          <summary className="flex items-center gap-2 cursor-pointer p-3 bg-muted/50 rounded-lg">
            <XCircle className="h-5 w-5 text-red-500" />
            <span className="font-medium">Failure Details ({result.failure_snippets.length})</span>
          </summary>
          <div className="mt-3 p-3 bg-muted/30 rounded-lg overflow-x-auto">
            <pre className="text-sm font-mono text-red-600">
              {result.failure_snippets.join('\n\n')}
            </pre>
          </div>
        </details>
      )}
    </div>
  );
}

function StatCard({ label, value, icon, color }: { label: string; value: number; icon: React.ReactNode; color: string }) {
  const colors: Record<string, string> = {
    green: 'bg-green-50 border-green-200 text-green-700',
    red: 'bg-red-50 border-red-200 text-red-700',
    yellow: 'bg-yellow-50 border-yellow-200 text-yellow-700',
    gray: 'bg-gray-50 border-gray-200 text-gray-700',
  };
  return (
    <div className={cn('p-4 rounded-lg border text-center', colors[color])}>
      <div className="flex items-center justify-center gap-2 mb-1">{icon}</div>
      <div className="text-2xl font-bold">{value}</div>
      <div className="text-xs font-medium">{label}</div>
    </div>
  );
}