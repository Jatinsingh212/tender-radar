// Published as _worker.js on Cloudflare Pages (build.mjs copies it).
// The page and its files (dashboard.html, sw.js, manifest, icons, NIC 2025 banner and PDF) are served by Cloudflare
// from this folder's build, so a Cloudflare deploy ships the current dashboard. The API (sign-in, data, exports,
// tender documents) and /favicon.ico are forwarded to the app on Vercel (APP_ORIGIN), so data and alerts match
// Vercel. Every other path is a 404: the worker never forwards anything else.
const DEFAULT_APP_ORIGIN = 'https://tender-radar-tau.vercel.app';
const STATIC = new Set(['/', '/sw.js', '/manifest.json', '/nic_2025_banner.png', '/NIC_2025_Final.pdf']);
const isStatic = path => STATIC.has(path) || /^\/icons\/[\w.-]+\.png$/.test(path);
const isForwarded = path => path.startsWith('/api/') || path === '/favicon.ico';
const SECURITY_HEADERS = { 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'same-origin', 'X-Frame-Options': 'DENY' };
// The page's Content-Security-Policy, written in by build.mjs from the page's inline-script hashes (the same policy
// as app.page_csp on Vercel). Report-Only first: a wrong policy would blank the single-file page (plan Phase 12).
const PAGE_CSP = '';

function withHeaders(res, extra) {
  const out = new Response(res.body, res);
  for (const [k, v] of Object.entries(extra)) out.headers.set(k, v);
  return out;
}

const bad = status => new Response(status === 404 ? 'Not found' : 'Bad request',
  { status, headers: { 'Content-Type': 'text/plain; charset=utf-8', ...SECURITY_HEADERS } });

async function serveStatic(request, env, url) {
  const path = url.pathname;
  const res = await env.ASSETS.fetch(request);   // "/" is dist/index.html (the dashboard)
  if (!res.ok) return res;
  if (path === '/') return withHeaders(res, { 'Cache-Control': 'no-cache', ...SECURITY_HEADERS,
    ...(PAGE_CSP ? { 'Content-Security-Policy-Report-Only': PAGE_CSP } : {}) });
  if (path === '/sw.js') return withHeaders(res, { 'Cache-Control': 'no-cache', 'Service-Worker-Allowed': '/', ...SECURITY_HEADERS });
  if (path === '/manifest.json') return withHeaders(res, { 'Content-Type': 'application/manifest+json', ...SECURITY_HEADERS });
  return withHeaders(res, { 'Cache-Control': 'public, max-age=604800', ...SECURITY_HEADERS });
}

// The target is built from the app origin, and only the path and query are copied onto it. The old code passed
// the incoming path to new URL(path, origin), so a path like //evil.example/x resolved to https://evil.example/x
// and the request, cookies included, went to that host (SEC-1).
function targetFor(url, originText) {
  const origin = new URL(originText);
  if (url.pathname.startsWith('//') || url.pathname.includes('\\')) return null;
  const target = new URL(origin.href);
  target.pathname = url.pathname;
  target.search = url.search;
  return target.origin === origin.origin ? target : null;
}

async function forward(request, env, url) {
  const target = targetFor(url, env.APP_ORIGIN || DEFAULT_APP_ORIGIN);
  if (!target) return bad(400);
  const headers = new Headers(request.headers);
  headers.delete('host');
  headers.set('X-Forwarded-Host', url.host);
  headers.set('X-Forwarded-Proto', url.protocol.replace(':', ''));

  const init = { method: request.method, headers, redirect: 'manual' };
  if (request.method !== 'GET' && request.method !== 'HEAD') init.body = request.body;

  let upstream;
  try {
    upstream = await fetch(target, init);
  } catch (err) {
    return Response.json({ detail: 'Tender Radar could not be reached. Try again in a minute.' }, { status: 502 });
  }
  const out = new Response(upstream.body, upstream);
  out.headers.delete('Service-Worker-Allowed');  // only this site's own /sw.js may widen a service worker's scope
  // Keep redirects on this site rather than sending the browser to the Vercel address.
  const location = upstream.headers.get('location');
  if (location) {
    const loc = new URL(location, target);
    if (loc.origin === target.origin) out.headers.set('location', url.origin + loc.pathname + loc.search + loc.hash);
  }
  return out;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const read = request.method === 'GET' || request.method === 'HEAD';
    if (read && url.pathname === '/api/nic-pdf') {
      // The NIC 2025 PDF is public and bundled here; Vercel's build may not have it yet.
      const res = await env.ASSETS.fetch(new Request(new URL('/NIC_2025_Final.pdf', url), request));
      if (!res.ok) return res;
      return withHeaders(res, {
        'Content-Type': 'application/pdf',
        'Cache-Control': 'public, max-age=604800',
        ...(url.searchParams.has('download') ? { 'Content-Disposition': 'attachment; filename="NIC_2025_Final.pdf"' } : {}),
        ...SECURITY_HEADERS,
      });
    }
    if (read && isStatic(url.pathname)) return serveStatic(request, env, url);
    if (isForwarded(url.pathname)) return forward(request, env, url);
    return bad(404);
  },
};
