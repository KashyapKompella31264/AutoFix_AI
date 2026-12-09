const {test, afterEach} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const Module = require('node:module');
const ts = require('typescript');
const {webcrypto} = require('node:crypto');
if (!global.crypto) global.crypto = webcrypto;
function load(relative, aliases = {}) {
  const filename = path.resolve(__dirname, '..', relative);
  const mod = new Module(filename, module); mod.filename = filename;
  mod.paths = Module._nodeModulePaths(path.dirname(filename));
  const original = mod.require.bind(mod);
  mod.require = name => Object.hasOwn(aliases, name) ? aliases[name] : original(name);
  mod._compile(ts.transpileModule(fs.readFileSync(filename, 'utf8'), {compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020,
  }}).outputText, filename);
  return mod.exports;
}
const auth = load('lib/server-auth.ts');
const {proxyBackend} = load('lib/backend-proxy.ts', {'./server-auth': auth});
const {mergeEvents, providerMessage} = load('lib/progress.ts');
const originalEnv = {...process.env}, originalFetch = global.fetch;
afterEach(() => { process.env = {...originalEnv}; global.fetch = originalFetch; });
const password = 'unit-password-' + 'p'.repeat(32);
const token = 'unit-backend-' + 't'.repeat(32);
const origin = 'https://autofix-unit.vercel.app';
const basic = () => 'Basic ' + Buffer.from('demo:' + password).toString('base64');
function configure() {
  Object.assign(process.env, {DEPLOYMENT_MODE:'true', DEMO_USERNAME:'demo', DEMO_PASSWORD:password,
    BACKEND_URL:'https://unit.trycloudflare.com', BACKEND_API_TOKEN:token, PUBLIC_APP_ORIGIN:origin,
    PROGRESS_TRANSPORT:'poll'});
}
function request(path, options = {}) {
  return new Request(origin + '/api/' + path, {...options,
    headers: {'Authorization':basic(), Origin:origin, ...(options.headers || {})}});
}
test('deployed authentication fails closed without secrets', async () => {
  process.env.DEPLOYMENT_MODE = 'true'; delete process.env.DEMO_PASSWORD;
  assert.equal(await auth.authorized(basic()), false);
  assert.equal((await proxyBackend(request('jobs'), ['jobs'])).status, 401);
});
test('Vercel automatically requires auth even if deployment flag was omitted', async () => {
  delete process.env.DEPLOYMENT_MODE; process.env.VERCEL = '1'; delete process.env.DEMO_PASSWORD;
  assert.equal(await auth.authorized(null), false);
});
test('API handler enforces auth independently of middleware', async () => {
  configure();
  const response = await proxyBackend(new Request(origin + '/api/jobs', {headers:{'x-middleware-subrequest':'middleware:middleware:middleware:middleware:middleware'}}), ['jobs']);
  assert.equal(response.status, 401);
  assert.equal(await auth.authorized('Basic invalid'), false);
  assert.equal(await auth.authorized(basic()), true);
});
test('proxy keeps service token server-side and forwards no browser credentials', async () => {
  configure(); let call;
  global.fetch = async (url, options) => {call = {url:String(url), ...options}; return Response.json([]);};
  const response = await proxyBackend(request('jobs?limit=5'), ['jobs']);
  assert.equal(response.status, 200);
  assert.equal(call.url, 'https://unit.trycloudflare.com/api/jobs?limit=5');
  assert.equal(call.headers.Authorization, 'Bearer ' + token);
  assert.equal(call.headers.Origin, origin);
  assert.equal(call.redirect, 'error'); assert.equal(call.cache, 'no-store');
  assert.equal(call.headers.Cookie, undefined);
  assert.ok(!await response.text().then(text => text.includes(token) || text.includes(password)));
});
test('mutations reject cross-origin requests before reaching backend', async () => {
  configure(); global.fetch = () => assert.fail('Must not forward');
  assert.equal((await proxyBackend(request('jobs/fixtures/off-by-one', {method:'POST', headers:{Origin:'https://evil.example'}}), ['jobs','fixtures','off-by-one'])).status, 403);
});
test('proxy rejects traversal, arbitrary paths and insecure deployment targets', async () => {
  configure(); global.fetch = () => assert.fail('Must not forward');
  for (const segments of [['..','healthz'], ['uploads'], ['jobs%2Ffixtures'], ['shell']])
    assert.equal((await proxyBackend(request('jobs'), segments)).status, 404);
  for (const target of ['http://unit.trycloudflare.com', 'https://user:pass@example.com', 'https://example.com/unsafe']) {
    process.env.BACKEND_URL = target;
    assert.equal((await proxyBackend(request('jobs'), ['jobs'])).status, 503);
  }
});
test('Quick Tunnel mode never starts an SSE upstream request', async () => {
  configure(); global.fetch = () => assert.fail('SSE unsupported');
  assert.equal((await proxyBackend(request('jobs/id/events'), ['jobs','11111111-1111-1111-1111-111111111111','events'])).status, 409);
});
test('local SSE transport remains available', async () => {
  configure(); process.env.PROGRESS_TRANSPORT = 'sse';
  global.fetch = async () => new Response('event: started\ndata: {}\n\n', {headers:{'Content-Type':'text/event-stream'}});
  const response = await proxyBackend(request('jobs/id/events'), ['jobs','11111111-1111-1111-1111-111111111111','events']);
  assert.equal(response.headers.get('content-type'), 'text/event-stream');
  assert.match(response.headers.get('cache-control'), /no-transform/);
  assert.match(await response.text(), /event: started/);
});
test('runtime deployment settings expose no server secrets', async () => {
  configure(); global.fetch = async () => Response.json({demo_mode:true});
  const response = await proxyBackend(request('deployment'), ['deployment']);
  assert.deepEqual(await response.json(), {demo_mode:true, progress_transport:'poll'});
});
test('offline and provider failures are human-readable and redact internal details', async () => {
  configure(); global.fetch = async () => {throw new Error(token);};
  const offline = await proxyBackend(request('jobs'), ['jobs']);
  assert.equal(offline.status, 503); assert.match(await offline.text(), /Backend offline/);
  global.fetch = async () => new Response(token, {status:503});
  const provider = await proxyBackend(request('jobs'), ['jobs']);
  assert.equal(provider.status, 503); assert.ok(!(await provider.text()).includes(token));
  assert.match(providerMessage('GoogleAPIError: 503 UNAVAILABLE'), /did not complete/);
});
test('polling merges late terminal and telemetry events without duplication', () => {
  const first = [{id:1,event:'started'}, {id:2,event:'phase_changed'}];
  const next = [{id:1,event:'started'}, {id:2,event:'phase_changed'}, {id:3,event:'finished'}, {id:4,event:'telemetry_status'}];
  assert.deepEqual(mergeEvents(first,next), next);
  assert.deepEqual(mergeEvents(next,first), next);
});
test('oversized body cannot reach the laptop', async () => {
  configure(); global.fetch = () => assert.fail('Too large');
  const response = await proxyBackend(request('jobs/fixtures/off-by-one', {method:'POST', body:'x'.repeat(16385)}), ['jobs','fixtures','off-by-one']);
  assert.equal(response.status, 413);
});


test('short demo password requires explicit opt-in and never permits empty password', async () => {
  configure(); process.env.DEMO_PASSWORD = 'unit123';
  delete process.env.DEMO_ALLOW_SHORT_PASSWORD;
  assert.equal(auth.authConfigured(), false);
  process.env.DEMO_ALLOW_SHORT_PASSWORD = 'true';
  assert.equal(await auth.authorized('Basic ' + Buffer.from('demo:unit123').toString('base64')), true);
  assert.equal(await auth.authorized('Basic ' + Buffer.from('demo:wrong').toString('base64')), false);
  process.env.DEMO_PASSWORD = '';
  assert.equal(auth.authConfigured(), false);
});
