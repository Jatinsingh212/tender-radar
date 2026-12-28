// Offline tests for tender_dashboard/cloudflare/worker.js (SEC-1, D27). Run: node --test tests/worker/worker.test.mjs
// fetch and the ASSETS binding are stubbed: any outbound request to a host other than the app origin fails the test.
import test from 'node:test';
import assert from 'node:assert/strict';
import worker from '../../tender_dashboard/cloudflare/worker.js';

const ORIGIN = 'https://tender-radar-tau.vercel.app';
const SITE = 'https://tender-radar-india.pages.dev';
let calls = [];
let nextUpstream = null;

globalThis.fetch = async (target, init) => {
  const url = String(target);
  calls.push({ url, init });
  if (!url.startsWith(ORIGIN + '/')) throw new Error('outbound fetch left the app origin: ' + url);
  if (nextUpstream) { const r = nextUpstream; nextUpstream = null; return r; }
  return new Response('{"ok":true}', { status: 200, headers: { 'content-type': 'application/json', 'service-worker-allowed': '/' } });
};

const env = {
  APP_ORIGIN: ORIGIN,
  ASSETS: { fetch: async req => new Response('static ' + new URL(req.url).pathname, { status: 200 }) },
};
const run = (path, init = {}) => { calls = []; return worker.fetch(new Request(SITE + path, init), env); };

test('a //host path is refused and nothing is fetched', async () => {
  const r = await run('//evil.example/steal?x=1', { headers: { cookie: 'tr_session=abc' } });
  assert.ok(r.status === 400 || r.status === 404, `status ${r.status}`);
  assert.equal(calls.length, 0);
});

test('backslash and dot-segment tricks are refused', async () => {
  for (const p of ['/\\evil.example/x', '/api/..//evil.example/x', '/api/../..//evil.example/x', '/%2F/evil.example/x']) {
    const r = await run(p);
    assert.ok(r.status === 400 || r.status === 404, `${p}: status ${r.status}`);
    assert.equal(calls.length, 0, p);
  }
});

test('a host-looking segment after /api/ stays on the app origin', async () => {
  const r = await run('/api//evil.example/x');
  assert.equal(calls.length, 1);
  assert.equal(new URL(calls[0].url).origin, ORIGIN);
  assert.equal(calls[0].url, ORIGIN + '/api//evil.example/x');
  assert.equal(r.status, 200);
});

test('API calls are forwarded to the app origin with cookies, path and query intact', async () => {
  const r = await run('/api/data?scope=rel', { headers: { cookie: 'tr_session=abc', host: 'tender-radar-india.pages.dev' } });
  assert.equal(r.status, 200);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, ORIGIN + '/api/data?scope=rel');
  const h = calls[0].init.headers;
  assert.equal(h.get('cookie'), 'tr_session=abc');
  assert.equal(h.get('host'), null);
  assert.equal(h.get('x-forwarded-host'), 'tender-radar-india.pages.dev');
  assert.equal(r.headers.get('service-worker-allowed'), null, 'forwarded responses must not widen a service worker scope');
});

test('POST bodies are forwarded', async () => {
  const r = await run('/api/login', { method: 'POST', body: '{"username":"u"}', headers: { 'content-type': 'application/json' } });
  assert.equal(r.status, 200);
  assert.equal(calls[0].init.method, 'POST');
  assert.ok(calls[0].init.body);
});

test('only /api/* and /favicon.ico are forwarded; other paths are 404 with no fetch', async () => {
  for (const p of ['/docs', '/openapi.json', '/redoc', '/random/page', '/x.php']) {
    const r = await run(p);
    assert.equal(r.status, 404, p);
    assert.equal(calls.length, 0, p);
  }
  const fav = await run('/favicon.ico');
  assert.equal(fav.status, 200);
  assert.equal(calls[0].url, ORIGIN + '/favicon.ico');
});

test('static files come from the Pages build, with security headers', async () => {
  const r = await run('/');
  assert.equal(await r.text(), 'static /');
  assert.equal(r.headers.get('x-content-type-options'), 'nosniff');
  assert.equal(calls.length, 0);
  const sw = await run('/sw.js');
  assert.equal(sw.headers.get('service-worker-allowed'), '/');
  const icon = await run('/icons/icon-192.png');
  assert.equal(icon.status, 200);
  assert.equal(calls.length, 0);
});

test('same-origin redirects from the app stay on this site', async () => {
  nextUpstream = new Response(null, { status: 302, headers: { location: ORIGIN + '/api/me?x=1' } });
  const r = await run('/api/login');
  assert.equal(r.status, 302);
  assert.equal(r.headers.get('location'), SITE + '/api/me?x=1');
});

test('the removed NIC showcase files are not served and nothing is fetched for them', async () => {
  for (const p of ['/NIC_2025_Final.pdf', '/nic_2025_banner.png']) {
    const r = await run(p);
    assert.equal(r.status, 404, p);
    assert.equal(calls.length, 0, p);
  }
});

test('the old NIC download address is an ordinary API call now: forwarded, not answered here', async () => {
  nextUpstream = new Response('{"detail":"Not Found"}', { status: 404, headers: { 'content-type': 'application/json' } });
  const r = await run('/api/nic-pdf?download=1');
  assert.equal(r.status, 404);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, ORIGIN + '/api/nic-pdf?download=1');
});
