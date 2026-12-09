// Server/edge code only. Never import this module from a client component.
export function protectedDeployment(): boolean {
  return process.env.DEPLOYMENT_MODE === 'true' || process.env.VERCEL === '1';
}

export function authConfigured(): boolean {
  const minimum = process.env.DEMO_ALLOW_SHORT_PASSWORD === 'true' ? 1 : 32;
  return !!process.env.DEMO_USERNAME && !!process.env.DEMO_PASSWORD?.trim() && (process.env.DEMO_PASSWORD?.length || 0) >= minimum;
}

export async function authorized(header: string | null): Promise<boolean> {
  if (!protectedDeployment()) return true;
  if (!authConfigured() || !header?.startsWith('Basic ')) return false;
  try {
    const supplied = Uint8Array.from(atob(header.slice(6)), c => c.charCodeAt(0));
    const expected = new TextEncoder().encode(`${process.env.DEMO_USERNAME}:${process.env.DEMO_PASSWORD}`);
    const digest = async (data: Uint8Array) => new Uint8Array(await crypto.subtle.digest('SHA-256', new Uint8Array(data).buffer));
    const [a,b] = await Promise.all([digest(supplied), digest(expected)]);
    return a.reduce((difference, value, i) => difference | (value ^ b[i]), 0) === 0;
  } catch { return false; }
}
