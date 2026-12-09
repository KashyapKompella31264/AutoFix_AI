import { authorized, protectedDeployment } from './server-auth';

const allowed = /^(health|deployment|jobs|jobs\/fixtures\/off-by-one|jobs\/[0-9a-f-]{36}(?:\/(?:events|patch|cancel))?|benchmarks\/(?:tasks|runs)(?:\/[0-9a-f-]{36})?)$/;

function json(status: number, detail: string, headers = {}) {
  return Response.json({detail}, {status, headers: {'Cache-Control': 'no-store', ...headers}});
}

export async function proxyBackend(request: Request, segments: string[]): Promise<Response> {
  // Repeat auth in the handler: middleware is not the API's trust boundary.
  if (!await authorized(request.headers.get('authorization'))) {
    return json(401, 'Authentication required', {'WWW-Authenticate': 'Basic realm="AutoFix demo"'});
  }
  const deployed = protectedDeployment();
  const token = process.env.BACKEND_API_TOKEN || '';
  let backend: URL;
  try {
    backend = new URL(process.env.BACKEND_URL || (deployed ? '' : 'http://127.0.0.1:8000'));
    if (backend.username || backend.password || backend.search || backend.hash || backend.pathname !== '/' ||
        !['http:', 'https:'].includes(backend.protocol) || (deployed && backend.protocol !== 'https:')) throw new Error();
    if (deployed && (token.length < 32 || !process.env.PUBLIC_APP_ORIGIN)) throw new Error();
  } catch { return json(503, 'Deployment configuration is incomplete. Contact the demo operator.'); }
  if (!segments.length || segments.some(s => !/^[a-zA-Z0-9-]+$/.test(s))) return json(404, 'Unknown API endpoint');
  const path = segments.join('/');
  if (!allowed.test(path)) return json(404, 'Unknown API endpoint');
  const poll = process.env.PROGRESS_TRANSPORT === 'poll' || (deployed && process.env.PROGRESS_TRANSPORT !== 'sse');
  if (poll && path.endsWith('/events')) return json(409, 'Use polling for this deployment');
  if (!['GET', 'POST'].includes(request.method)) return json(405, 'Method not allowed');
  const appOrigin = process.env.PUBLIC_APP_ORIGIN || new URL(request.url).origin;
  if (request.method === 'POST' && request.headers.get('origin') !== appOrigin) return json(403, 'Origin is not allowed');
  const headers: Record<string,string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  headers.Origin = appOrigin;
  const lastId = request.headers.get('last-event-id');
  if (lastId && /^\d+$/.test(lastId)) headers['Last-Event-ID'] = lastId;
  let body: string | undefined;
  if (request.method === 'POST') {
    if (Number(request.headers.get('content-length') || 0) > 16384) return json(413, 'Request body too large');
    const reader = request.body?.getReader();
    const chunks: Uint8Array[] = [];
    let size = 0;
    if (reader) {
      while (true) {
        const {value, done} = await reader.read();
        if (done) break;
        size += value.length;
        if (size > 16384) { await reader.cancel(); return json(413, 'Request body too large'); }
        chunks.push(value);
      }
    }
    body = new TextDecoder().decode(Buffer.concat(chunks));
    headers['Content-Type'] = 'application/json';
  }
  const incoming = new URL(request.url);
  const target = new URL(`/api/${path}`, backend);
  target.search = incoming.search;
  try {
    const upstream = await fetch(target, {method: request.method, headers, body,
      cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(path.endsWith('/events') ? 600000 : 20000)});
    if (upstream.status >= 500) return json(upstream.status, 'Backend or provider unavailable. The laptop may be offline; retry later.');
    const responseHeaders: Record<string,string> = {'Cache-Control': 'no-store, no-transform', 'X-Content-Type-Options': 'nosniff'};
    for (const name of ['content-type', 'content-disposition', 'retry-after']) {
      const value = upstream.headers.get(name);
      if (value) responseHeaders[name] = value;
    }
    if (path === 'deployment' && upstream.ok) {
      const settings = await upstream.json();
      return Response.json({...settings, progress_transport: poll ? 'poll' : 'sse'}, {headers: responseHeaders});
    }
    return new Response(upstream.body, {status: upstream.status, headers: responseHeaders});
  } catch { return json(503, 'Backend offline or tunnel unavailable. Keep the laptop, Docker, backend and tunnel running.'); }
}
