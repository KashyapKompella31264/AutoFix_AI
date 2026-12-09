import { proxyBackend } from '@/lib/backend-proxy';
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';
export const maxDuration = 60;
export async function GET(request: Request, {params}: {params: Promise<{path: string[]}>}) {
  return proxyBackend(request, (await params).path);
}
export async function POST(request: Request, {params}: {params: Promise<{path: string[]}>}) {
  return proxyBackend(request, (await params).path);
}
