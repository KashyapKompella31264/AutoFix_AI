'use client';

import { cn } from '@/lib/utils';
import { BarChart2, TrendingUp, TrendingDown, Clock, Zap, Target } from 'lucide-react';

interface MetricCardProps {
  label: string;
  value: string | number;
  icon: React.ReactNode;
  trend?: 'up' | 'down' | 'neutral';
  trendValue?: string;
  color?: 'primary' | 'green' | 'red' | 'yellow' | 'blue';
}

export function MetricCard({ label, value, icon, trend, trendValue, color = 'primary' }: MetricCardProps) {
  const colors: Record<string, string> = {
    primary: 'bg-primary/10 text-primary border-primary/20',
    green: 'bg-green-500/10 text-green-600 border-green-500/20',
    red: 'bg-red-500/10 text-red-600 border-red-500/20',
    yellow: 'bg-yellow-500/10 text-yellow-600 border-yellow-500/20',
    blue: 'bg-blue-500/10 text-blue-600 border-blue-500/20',
  };

  return (
    <div className={cn('p-4 rounded-xl border', colors[color])}>
      <div className="flex items-start justify-between">
        <div>
          <p className="text-sm font-medium text-muted-foreground">{label}</p>
          <p className="text-2xl font-bold mt-1">{value}</p>
          {trend && trendValue && (
            <div className="flex items-center gap-1 mt-1 text-xs">
              {trend === 'up' && <TrendingUp className="h-3 w-3 text-green-500" />}
              {trend === 'down' && <TrendingDown className="h-3 w-3 text-red-500" />}
              {trend === 'neutral' && <span className="h-3 w-3" />}
              <span className={cn(
                trend === 'up' ? 'text-green-500' :
                trend === 'down' ? 'text-red-500' :
                'text-muted-foreground'
              )}>
                {trendValue}
              </span>
            </div>
          )}
        </div>
        <div className="p-2 rounded-lg">{icon}</div>
      </div>
    </div>
  );
}

export function ExperimentComparison({ data }: { data: Record<string, any>[] }) {
  if (!data.length) {
    return (
      <div className="text-center py-8 text-muted-foreground">
        <BarChart2 className="h-8 w-8 mx-auto mb-2 opacity-50" />
        <p>No experiment data available</p>
      </div>
    );
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full">
        <thead>
          <tr className="border-b border-border text-left text-sm text-muted-foreground">
            <th className="p-3 font-medium">Variant</th>
            <th className="p-3 font-medium">Tasks</th>
            <th className="p-3 font-medium">Resolved</th>
            <th className="p-3 font-medium">Rate</th>
            <th className="p-3 font-medium">Avg Latency</th>
            <th className="p-3 font-medium">Avg Tokens</th>
            <th className="p-3 font-medium">Avg Tool Calls</th>
          </tr>
        </thead>
        <tbody>
          {data.map((row, i) => (
            <tr key={i} className="border-b border-border/50">
              <td className="p-3 font-mono font-medium">{row.variant}</td>
              <td className="p-3">{row.total_tasks}</td>
              <td className="p-3 text-green-600">{row.resolved}</td>
              <td className="p-3 font-medium">
                {row.total_tasks > 0 ? ((row.resolved / row.total_tasks) * 100).toFixed(1) : 0}%
              </td>
              <td className="p-3">{row.mean_latency_ms != null ? `${(row.mean_latency_ms / 1000).toFixed(1)}s` : 'N/A'}</td>
              <td className="p-3">{row.mean_tokens != null ? row.mean_tokens.toLocaleString() : 'N/A'}</td>
              <td className="p-3">{row.mean_tool_calls != null ? row.mean_tool_calls.toFixed(1) : 'N/A'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}