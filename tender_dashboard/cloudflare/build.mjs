// Build step for Cloudflare Pages: copy the dashboard and its public files into dist/, plus _worker.js
// (serves those files, forwards the API to Vercel). Only public files are copied - never the databases or .env files.
import { copyFileSync, mkdirSync, readdirSync, rmSync } from 'node:fs';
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
copyFileSync(join(here, 'worker.js'), join(dist, '_worker.js'));

console.log('dist/ ready:', readdirSync(dist).join(', '));
