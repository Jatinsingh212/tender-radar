import urllib.request, json
secret = [l for l in open('tender_dashboard/.env.secrets', encoding='utf-8')
          if l.startswith('CRON_SECRET=')][0].split('=', 1)[1].strip()
print("triggering production cron refresh...", flush=True)
req = urllib.request.Request(
    "https://tender-radar-tau.vercel.app/api/cron",
    headers={"Authorization": f"Bearer {secret}"})
with urllib.request.urlopen(req, timeout=590) as r:
    body = json.load(r)
print("cron response:", json.dumps(body.get("summary"))[:300], flush=True)
for s in body.get("sources") or []:
    print(f"  src {s.get('name')}: ok={s.get('ok')} count={s.get('count')} new={s.get('new')} secs={s.get('secs')} err={(s.get('error') or '')[:90]}", flush=True)
