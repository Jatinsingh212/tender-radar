import urllib.request, json, sys
sys.path.insert(0, 'tender_dashboard')
import requests
import tenders as T
import fetch_static as F
portals = sys.argv[1:]
s = requests.Session()
s.verify = False
cfg = T.load_config()
con = T.db()
live = cfg["push"]["live_url"].rstrip("/")
key = cfg["push"]["push_key"]
for portal in portals:
    items = F._fetchers()[portal](s, cfg)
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
