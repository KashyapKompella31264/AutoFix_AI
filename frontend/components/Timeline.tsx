'use client';

import { cn } from '@/lib/utils';
import { formatDuration, formatDate } from '@/lib/utils';
import {
  Clock,
  Zap,
  Search,
  Code,
  TestTube,
  GitBranch,
  CheckCircle,
  XCircle,
  AlertCircle,
  RotateCcw,
  MessageSquare,
} from 'lucide-react';

interface TimelineEvent {
  id: number;
  event: string;
  data: Record<string, any>;
  timestamp: string;
}

const phaseIcons: Record<string, React.ReactNode> = {
  prepare: <GitBranch className="h-4 w-4" />,
  plan: <MessageSquare className="h-4 w-4" />,
  investigate: <Search className="h-4 w-4" />,
  reproduce: <TestTube className="h-4 w-4" />,
  generate_patch: <Code className="h-4 w-4" />,
  apply_validate: <GitBranch className="h-4 w-4" />,
  execute_tests: <TestTube className="h-4 w-4" />,
  decide: <Zap className="h-4 w-4" />,
  finalize: <CheckCircle className="h-4 w-4" />,
};

const eventIcons: Record<string, React.ReactNode> = {
  started: <Zap className="h-4 w-4 text-green-500" />,
  phase_changed: <Clock className="h-4 w-4 text-blue-500" />,
  tool_started: <Search className="h-4 w-4 text-yellow-500" />,
  tool_finished: <CheckCircle className="h-4 w-4 text-green-500" />,
  baseline_result: <TestTube className="h-4 w-4 text-blue-500" />,
  patch_proposed: <Code className="h-4 w-4 text-purple-500" />,
  patch_applied: <GitBranch className="h-4 w-4 text-green-500" />,
  test_result: <TestTube className="h-4 w-4 text-blue-500" />,
  retry: <RotateCcw className="h-4 w-4 text-orange-500" />,
  finished: <CheckCircle className="h-4 w-4 text-green-500" />,
  failed: <XCircle className="h-4 w-4 text-red-500" />,
  cancelled: <AlertCircle className="h-4 w-4 text-yellow-500" />,
};

export function Timeline({ events }: { events: TimelineEvent[] }) {
  if (events.length === 0) {
    return (
      <div className="text-center py-8 text-muted-foreground">
        <Clock className="h-8 w-8 mx-auto mb-2 opacity-50" />
        <p>Waiting for events...</p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {events.map((event, index) => {
        const isLast = index === events.length - 1;
        const phase = event.data.phase;
        const status = event.event === 'patch_applied' ? (event.data.ok ? 'applied' : 'rejected') : event.data.status;

        return (
          <div key={event.id} className="relative flex gap-4">
            {/* Timeline line */}
            <div className="relative flex-shrink-0 w-8">
              <div className={cn(
                'absolute left-1/2 -translate-x-1/2 w-3 h-3 rounded-full border-2',
                event.event === 'failed' ? 'bg-red-500 border-red-500' :
                event.event === 'finished' ? 'bg-green-500 border-green-500' :
                event.event === 'patch_applied' && status === 'rejected' ? 'bg-red-500 border-red-500' :
                'bg-primary border-primary'
              )} />
              {!isLast && (
                <div className="absolute left-1/2 top-3 w-0.5 h-full bg-border" />
              )}
            </div>

            {/* Event content */}
            <div className="flex-1 min-w-0">
              <div className="flex items-start gap-3">
                <div className="p-1.5 bg-muted rounded-lg">
                  {event.event === 'tool_finished' && event.data.ok === false ? <XCircle className="h-4 w-4 text-red-500" /> : eventIcons[event.event] || <Clock className="h-4 w-4" />}
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="font-medium text-sm">
                      {event.event.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase())}
                    </span>
                    <span className="text-xs text-muted-foreground font-mono">
                      {formatDate(event.timestamp)}
                    </span>
                    {event.data.attempt && (
                      <span className="px-2 py-0.5 text-xs bg-secondary rounded text-secondary-foreground">
                        Attempt {event.data.attempt}
                      </span>
                    )}
                  </div>

                  {phase && (
                    <div className="mt-1 flex items-center gap-1 text-sm text-muted-foreground">
                      {phaseIcons[phase]}
                      <span className="capitalize">{phase.replace(/_/g, ' ')}</span>
                    </div>
                  )}

                  {/* Event-specific details */}
                  {event.event === 'tool_finished' && event.data.name && (
                    <div className="mt-2 text-sm font-mono text-muted-foreground">
                      Tool: {event.data.name} - {event.data.ok ? 'OK' : 'Failed'}
                      {event.data.duration_ms && <span> ({formatDuration(event.data.duration_ms)})</span>}
                    </div>
                  )}

                  {event.event === 'patch_proposed' && (
                    <div className="mt-2 text-sm">
                      <span className="font-medium">Diff hash: </span>
                      <code className="font-mono text-muted-foreground">{event.data.diff_hash}</code>
                    </div>
                  )}

                  {event.event === 'patch_applied' && (
                    <div className="mt-2 flex items-center gap-2 text-sm">
                      <span className={cn(
                        'px-2 py-0.5 rounded text-xs font-medium',
                        status === 'applied' ? 'bg-green-100 text-green-700' : 'bg-red-100 text-red-700'
                      )}>
                        {status}
                      </span>
                      {event.data.error && <span className="text-red-500">{event.data.error}</span>}
                    </div>
                  )}

                  {event.event === 'test_result' && (
                    <div className="mt-2 flex flex-wrap gap-2 text-sm">
                      <span className={cn('px-2 py-0.5 rounded text-xs font-medium',
                        event.data.meaningful_pass ? 'bg-green-100 text-green-700' : 'bg-red-100 text-red-700'
                      )}>
                        {event.data.meaningful_pass ? 'Passed' : 'Failed'}
                      </span>
                      <span className="text-muted-foreground">{event.data.passed} passed</span>
                      <span className="text-red-500">{event.data.failed} failed</span>
                      <span className="text-yellow-500">{event.data.errors} errors</span>
                      {event.data.failure_snippets && event.data.failure_snippets.length > 0 && (
                        <details className="mt-2">
                          <summary className="text-xs text-muted-foreground cursor-pointer">Failure details</summary>
                          <pre className="mt-1 text-xs bg-muted p-2 rounded overflow-x-auto">
                            {event.data.failure_snippets.join('\n')}
                          </pre>
                        </details>
                      )}
                    </div>
                  )}

                  {event.event === 'retry' && (
                    <div className="mt-2 text-sm text-orange-600">
                      Retrying... <pre className="whitespace-pre-wrap">{typeof event.data.feedback === "string" ? event.data.feedback : JSON.stringify(event.data.feedback, null, 2)}</pre>
                    </div>
                  )}

                  {event.event === 'finished' && (
                    <div className="mt-2 flex items-center gap-2 text-sm">
                      <span className={cn('px-2 py-0.5 rounded text-xs font-medium',
                        event.data.outcome === 'tests_passed' ? 'bg-green-100 text-green-700' :
                        event.data.outcome === 'unresolved' ? 'bg-red-100 text-red-700' :
                        'bg-yellow-100 text-yellow-700'
                      )}>
                        {event.data.outcome?.replace(/_/g, ' ')}
                      </span>
                      <span className="text-muted-foreground">{event.data.attempts} attempts</span>
                    </div>
                  )}
                </div>
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}