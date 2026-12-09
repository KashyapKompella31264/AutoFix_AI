export function experimentCsv(rows: Record<string, unknown>[]): string {
  const fields = ['variant', 'total_tasks', 'resolved', 'unresolved', 'infrastructure_errors', 'mean_latency_ms', 'mean_tokens', 'mean_tool_calls'];
  const cell = (value: unknown) => '"' + String(value ?? '').replace(/"/g, '""') + '"';
  return [fields.map(cell).join(','), ...rows.map(row => fields.map(field => cell(row[field])).join(','))].join('\r\n');
}
