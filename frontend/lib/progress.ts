export function mergeEvents(current: any[], incoming: any[]): any[] {
  const merged = new Map(current.map(event => [event.id, event]));
  for (const event of incoming) merged.set(event.id, event);
  return Array.from(merged.values()).sort((a,b) => a.id - b.id);
}

export function providerMessage(error: string | null | undefined): string | null {
  if (!error) return null;
  return /503|UNAVAILABLE|RESOURCE_EXHAUSTED|429|quota/i.test(error)
    ? 'AI provider unavailable or quota reached. This repair did not complete; retry later.' : null;
}
