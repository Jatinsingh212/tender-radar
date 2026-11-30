// Build step for Cloudflare Pages: copy the dashboard and its public files into dist/, plus _worker.js
// (serves those files, forwards the API to Vercel). Only public files are copied - never the databases or .env files.
import { copyFileSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const app = join(here, '..');
const dist = join(here, 'dist');

rmSync(dist, { recursive: true, force: true });
mkdirSync(join(dist, 'icons'), { recursive: true });

copyFileSync(join(app, 'dashboard.html'), join(dist, 'index.html'));
for (const f of ['sw.js', 'manifest.json', 'nic_2025_banner.png', 'NIC_2025_Final.pdf']) copyFileSync(join(app, f), join(dist, f));
for (const f of readdirSync(join(app, 'icons')).filter(f => f.endsWith('.png'))) copyFileSync(join(app, 'icons', f), join(dist, 'icons', f));
// the page's CSP (same as app.page_csp): its inline scripts by hash, written into the worker
const page = readFileSync(join(app, 'dashboard.html'), 'utf8');
const hashes = [...page.matchAll(/<script(?![^>]*src=)[^>]*>([\s\S]*?)<\/script>/g)]
  .map(m => `'sha256-${createHash('sha256').update(m[1], 'utf8').digest('base64')}'`).join(' ');
const csp = `default-src 'self'; script-src 'self' ${hashes}; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; `
  + "font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: blob:; connect-src 'self'; "
  + "frame-src 'self'; object-src 'self'; worker-src 'self'; manifest-src 'self'; base-uri 'self'; "
  + "form-action 'self'; frame-ancestors 'none'";
const worker = readFileSync(join(here, 'worker.js'), 'utf8');
if (!worker.includes("const PAGE_CSP = '';")) throw new Error('worker.js: PAGE_CSP placeholder missing');
writeFileSync(join(dist, '_worker.js'), worker.replace("const PAGE_CSP = '';", `const PAGE_CSP = ${JSON.stringify(csp)};`));

console.log('dist/ ready:', readdirSync(dist).join(', '));
