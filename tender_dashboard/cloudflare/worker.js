// Published as _worker.js on Cloudflare Pages (build.mjs copies it).
// The page and its files (dashboard.html, sw.js, manifest, icons, NIC 2025 banner and PDF) are served by Cloudflare
// from this folder's build, so a Cloudflare deploy ships the current dashboard. Everything else - the API, sign-in,
// data, exports, tender documents - is forwarded to the app on Vercel (APP_ORIGIN), so data and alerts match Vercel.
const DEFAULT_APP_ORIGIN = 'https://tender-radar-tau.vercel.app';
const STATIC = new Set(['/', '/sw.js', '/manifest.json', '/nic_2025_banner.png', '/NIC_2025_Final.pdf']);
const isStatic = path => STATIC.has(path) || /^\/icons\/[\w.-]+\.png$/.test(path);

function withHeaders(res, extra) {
  const out = new Response(res.body, res);
  for (const [k, v] of Object.entries(extra)) out.headers.set(k, v);
  return out;
}

async function serveStatic(request, env, url) {
  const path = url.pathname;
  const res = await env.ASSETS.fetch(request);   // "/" is dist/index.html (the dashboard)
  if (!res.ok) return res;
  if (path === '/') return withHeaders(res, { 'Cache-Control': 'no-cache' });
  if (path === '/sw.js') return withHeaders(res, { 'Cache-Control': 'no-cache', 'Service-Worker-Allowed': '/' });
  if (path === '/manifest.json') return withHeaders(res, { 'Content-Type': 'application/manifest+json' });
  return withHeaders(res, { 'Cache-Control': 'public, max-age=604800' });
}

async function forward(request, env, url) {
  const target = new URL(url.pathname + url.search, env.APP_ORIGIN || DEFAULT_APP_ORIGIN);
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
  // Keep redirects on this site rather than sending the browser to the Vercel address.
  const location = upstream.headers.get('location');
  if (location) {
    const loc = new URL(location, target);
    if (loc.origin === target.origin) return withHeaders(upstream, { location: url.origin + loc.pathname + loc.search + loc.hash });
  }
  return upstream;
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
      });
    }
    if (read && isStatic(url.pathname)) return serveStatic(request, env, url);
    return forward(request, env, url);
  },
};
