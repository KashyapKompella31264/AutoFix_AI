'use client';

import { cn } from '@/lib/utils';
import { Download, Copy, ChevronDown, ChevronUp, X } from 'lucide-react';
import { useState } from 'react';

interface DiffLine {
  type: 'add' | 'remove' | 'context' | 'header';
  content: string;
  oldLine?: number;
  newLine?: number;
}

export function DiffViewer({ diff, filename = 'patch.diff' }: { diff: string; filename?: string }) {
  const [collapsed, setCollapsed] = useState(false);
  const [copied, setCopied] = useState(false);

  const parseDiff = (diff: string): DiffLine[] => {
    const lines: DiffLine[] = [];
    let oldLine = 0;
    let newLine = 0;

    for (const line of diff.split('\n')) {
      if (line.startsWith('@@')) {
        // Parse hunk header: @@ -oldStart,oldCount +newStart,newCount @@
        const match = line.match(/@@ -(\d+),?\d* \+(\d+),?\d* @@/);
        if (match) {
          oldLine = parseInt(match[1], 10) - 1;
          newLine = parseInt(match[2], 10) - 1;
        }
        lines.push({ type: 'header', content: line });
      } else if (line.startsWith('+') && !line.startsWith('+++')) {
        newLine++;
        lines.push({ type: 'add', content: line.slice(1), newLine });
      } else if (line.startsWith('-') && !line.startsWith('---')) {
        oldLine++;
        lines.push({ type: 'remove', content: line.slice(1), oldLine });
      } else if (line.startsWith(' ') || line === '') {
        oldLine++;
        newLine++;
        lines.push({ type: 'context', content: line.slice(1) || ' ', oldLine, newLine });
      } else {
        // File headers (--- +++)
        lines.push({ type: 'header', content: line });
      }
    }
    return lines;
  };

  const lines = parseDiff(diff);

  const handleCopy = async () => {
    await navigator.clipboard.writeText(diff);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const handleDownload = () => {
    const blob = new Blob([diff], { type: 'text/plain' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  };

  if (!diff.trim()) {
    return (
      <div className="text-center py-8 text-muted-foreground">
        <p>No diff available</p>
      </div>
    );
  }

  return (
    <div className="border border-border rounded-lg overflow-hidden bg-background">
      <div className="flex items-center justify-between p-3 border-b border-border bg-muted/50">
        <div className="flex items-center gap-2">
          <span className="font-mono text-sm text-muted-foreground">{filename}</span>
          <span className="px-2 py-0.5 text-xs bg-secondary rounded text-secondary-foreground">
            {lines.filter(l => l.type === 'add').length} added, {lines.filter(l => l.type === 'remove').length} removed
          </span>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={handleCopy} className="p-2 hover:bg-muted rounded transition-colors" title="Copy diff">
            {copied ? <CheckCircle className="h-4 w-4 text-green-500" /> : <Copy className="h-4 w-4" />}
          </button>
          <button onClick={handleDownload} className="p-2 hover:bg-muted rounded transition-colors" title="Download diff">
            <Download className="h-4 w-4" />
          </button>
          <button onClick={() => setCollapsed(!collapsed)} className="p-2 hover:bg-muted rounded transition-colors">
            {collapsed ? <ChevronDown className="h-4 w-4" /> : <ChevronUp className="h-4 w-4" />}
          </button>
        </div>
      </div>

      {!collapsed && (
        <div className="max-h-[500px] overflow-auto font-mono text-sm">
          <table className="w-full border-collapse">
            <tbody>
              {lines.map((line, i) => (
                <tr key={i} className={cn(
                  line.type === 'add' && 'bg-green-500/10',
                  line.type === 'remove' && 'bg-red-500/10',
                  line.type === 'header' && 'bg-muted/50'
                )}>
                  <td className={cn('w-12 text-right pr-3 text-muted-foreground border-r border-border/50 select-none',
                    line.type === 'add' && 'invisible',
                    line.type === 'remove' && 'visible',
                    line.type === 'context' && 'visible',
                    line.type === 'header' && 'invisible'
                  )}>
                    {line.oldLine !== undefined ? line.oldLine : ''}
                  </td>
                  <td className={cn('w-12 text-right pr-3 text-muted-foreground border-r border-border/50 select-none',
                    line.type === 'remove' && 'invisible',
                    line.type === 'add' && 'visible',
                    line.type === 'context' && 'visible',
                    line.type === 'header' && 'invisible'
                  )}>
                    {line.newLine !== undefined ? line.newLine : ''}
                  </td>
                  <td className={cn('pl-3 whitespace-pre',
                    line.type === 'add' && 'text-green-700 dark:text-green-400',
                    line.type === 'remove' && 'text-red-700 dark:text-red-400',
                    line.type === 'context' && 'text-foreground',
                    line.type === 'header' && 'text-blue-600 dark:text-blue-400 font-medium'
                  )}>
                    {line.type === 'add' && '+'}
                    {line.type === 'remove' && '-'}
                    {line.type === 'context' && ' '}
                    {line.type === 'header' && ''}
                    {line.content}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// Need to import CheckCircle
import { CheckCircle } from 'lucide-react';