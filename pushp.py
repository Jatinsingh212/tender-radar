"""Manual helper: fetch the named static portals on this PC and push them to production.

    python pushp.py <portal> [<portal> ...]

TLS follows tls.verify_for() for every host, redirects included: verification is on unless config.toml
[tls].insecure_hosts lists the host. The push key comes from T.push_settings(): TENDER_PUSH_KEY, else
config.local.toml, else config.toml. The key is never printed.
"""
import json
import sys
import urllib.request

sys.path.insert(0, 'tender_dashboard')
import tenders as T  # noqa: E402
import fetch_static as F  # noqa: E402
import tls  # noqa: E402

portals = sys.argv[1:]
cfg = T.load_config()
tls.configure(cfg)
s = F.RecordingSession()
con = T.db()
live, key = T.push_settings(cfg)
if not live or not key:
    sys.exit("pushp: [push] live_url or the push key is not configured")
live = live.rstrip("/")
for portal in portals:
    s.portal = portal
    items = F._fetchers()[portal](s, cfg)
    if not items:
        outcome, reason, error = F.classify_portal(0, s.events.get(portal, []))
        print(f"{portal}: fetched=0 outcome={outcome} reason={reason} {error}".rstrip(), flush=True)
        continue
    counts = {"new": 0, "updated": 0, "unchanged": 0}
    for it in items:
        counts[T.upsert(con, it)] += 1
    con.commit()
    total = {"new": 0, "updated": 0, "unchanged": 0}
    for i in range(0, len(items), 200):
        req = urllib.request.Request(
            live + "/api/push_tenders",
            data=json.dumps({"items": items[i:i + 200]}).encode(),
            headers={"Content-Type": "application/json", "X-Push-Key": key})
        with urllib.request.urlopen(req, timeout=120) as r:
            res = json.load(r)
        for k in total:
            total[k] += res.get(k, 0)
    print(f"{portal}: fetched={len(items)} local={counts} PUSH={total}", flush=True)
