import urllib.request, json, time
print("triggering local refresh...", flush=True)
req = urllib.request.Request("http://127.0.0.1:8090/api/refresh", method="POST")
print(urllib.request.urlopen(req, timeout=30).read().decode()[:120], flush=True)
while True:
    time.sleep(120)
    try:
        p = json.load(urllib.request.urlopen("http://127.0.0.1:8090/api/progress", timeout=30))
        print(f"running={p['running']} frac={p.get('frac', 0)*100:.0f}% msg={p.get('msg','')[:90]}", flush=True)
        if not p["running"]:
            print("summary:", json.dumps(p.get("summary")), flush=True)
            print("errors:", json.dumps(p.get("errors"))[:800], flush=True)
            break
    except Exception as e:
        print("poll err:", e, flush=True)
