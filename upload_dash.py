"""Upload progress dashboard: python upload_dash.py [port] -> http://localhost:8768

Tails the Kaggle dataset-upload log (tqdm lines) and serves live progress
bars with speed + ETA. Auto-refreshes every 2 s. Mobile-friendly dark UI.
"""
import json
import os
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8768
LOG = sys.argv[2] if len(sys.argv) > 2 else None  # shell output file to tail

TQDM = re.compile(r"(\d+)%\|[^|]*\|\s*([\d.]+)([kMG])/([\d.]+)([kMG])\s*\[([^<\]]+)<([^,\]]+),\s*([^\]]+)\]")


def _mb(v, u):
    v = float(v)
    return v / 1024 if u == "k" else v if u == "M" else v * 1024


def status():
    text = ""
    if LOG and os.path.exists(LOG):
        try:
            with open(LOG, encoding="utf-8", errors="replace") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(max(0, size - 200000))
                text = f.read()
        except OSError:
            pass
    files, cur = [], None
    for line in text.replace("\r", "\n").split("\n"):
        m = re.search(r"Starting upload for file (\S+)", line)
        if m:
            cur = {"name": m.group(1), "pct": 0.0, "done": 0.0, "total": 0.0,
                   "speed": "", "eta": "", "done_flag": False}
            files.append(cur)
            continue
        if "Upload successful" in line and cur is not None:
            cur.update(pct=100.0, done_flag=True, speed="", eta="done")
            continue
        if cur is not None and not cur["done_flag"]:
            for tm in TQDM.finditer(line):
                pct, dv, du, tv, tu, _el, eta, spd = tm.groups()
                cur.update(pct=float(pct), done=_mb(dv, du), total=_mb(tv, tu),
                           speed=spd.strip(), eta=eta.strip())
    finished = [f for f in files if f["done_flag"]]
    overall = (sum(f["pct"] for f in files) / len(files)) if files else 0.0
    return {"files": files, "finished": len(finished), "total_files": len(files),
            "overall": overall, "now": time.time(),
            "complete": bool(files) and len(finished) == len(files)}


PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#0a0c10">
<title>Dataset upload · live</title>
<style>
:root{--bg:#0a0c10;--card:#131821;--line:#222a37;--text:#e8ecf2;--muted:#8792a5;
--accent:#6d8cff;--accent2:#9b6dff;--good:#34d399;--track:#1d2430}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);
font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;min-height:100vh}
main{max-width:720px;margin:0 auto;padding:28px 16px 48px}
h1{font-size:21px;margin:0 0 2px}.sub{color:var(--muted);font-size:13px;margin-bottom:20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:20px 22px;margin-bottom:14px}
.big{font-size:38px;font-weight:700}.mono{font-variant-numeric:tabular-nums}
.track{height:22px;background:var(--track);border-radius:12px;overflow:hidden;margin:10px 0 6px}
.fill{height:100%;border-radius:inherit;background:linear-gradient(90deg,var(--accent),var(--accent2));transition:width .4s linear}
.fill.done{background:var(--good)}
.row{display:flex;justify-content:space-between;gap:10px;font-size:13px;color:var(--muted);flex-wrap:wrap}
.row b{color:var(--text)}
.frow{border-top:1px solid var(--line);padding:12px 0 2px;margin-top:12px}
.frow:first-child{border-top:none;margin-top:0;padding-top:0}
.fname{font-weight:600;font-size:14px;word-break:break-all}
.fbar{height:10px;background:var(--track);border-radius:99px;overflow:hidden;margin:8px 0 4px}
.pill{display:inline-block;padding:2px 10px;border-radius:99px;font-size:12px;font-weight:700}
.live{background:rgba(52,211,153,.12);color:var(--good)}
.wait{background:rgba(251,191,36,.12);color:#fbbf24}
.fin{background:rgba(109,140,255,.14);color:#9fb4ff}
@media (max-width:560px){.big{font-size:30px}main{padding:20px 12px 40px}}
</style></head><body><main>
<h1>Dataset upload <span id="pill" class="pill wait">…</span></h1>
<div class="sub" id="sub">kaggle/stategep_dataset → flummox/stategep-data</div>
<div class="card">
  <div class="row"><span>OVERALL</span><span><b class="mono" id="ovPct">–</b></span></div>
  <div class="big mono" id="ovBig">–</div>
  <div class="track"><div class="fill" id="ovBar" style="width:0"></div></div>
  <div class="row"><span id="ovFiles">–</span><span id="ovEta">–</span></div>
  <div id="files"></div>
</div>
<div class="card"><div class="row"><span>Next: push training kernel v4, then watch it train on the <a href="http://127.0.0.1:8767" style="color:var(--accent)">training dashboard</a>.</span></div></div>
</main><script>
const $=id=>document.getElementById(id);
async function tick(){
  let d;try{d=await (await fetch('/status',{cache:'no-store'})).json()}
  catch(e){$('pill').textContent='dashboard offline';$('pill').className='pill wait';return}
  const done=d.total_files>0&&d.finished===d.total_files;
  $('pill').textContent=done?'complete':(d.total_files?`uploading ${d.finished+1}/${d.total_files}`:'waiting to start');
  $('pill').className='pill '+(done?'fin':(d.total_files?'live':'wait'));
  $('ovPct').textContent=d.overall.toFixed(1)+'%';
  $('ovBig').textContent=d.overall.toFixed(1)+'%';
  $('ovBar').style.width=d.overall.toFixed(2)+'%';
  $('ovBar').className='fill'+(done?' done':'');
  $('ovFiles').innerHTML=d.total_files?`Files <b>${d.finished} / ${d.total_files}</b> done`:'No upload detected yet';
  const cur=(d.files||[]).find(f=>!f.done_flag);
  $('ovEta').innerHTML=done?'done':(cur&&cur.eta?`ETA <b>${cur.eta}</b> · <b>${cur.speed}</b>`:'…');
  $('files').innerHTML=(d.files||[]).map(f=>`<div class="frow"><div class="fname">${f.name}</div>
    <div class="fbar"><div class="fill${f.done_flag?' done':''}" style="width:${f.pct}%"></div></div>
    <div class="row"><span>${f.done_flag?'done':f.pct.toFixed(0)+'%'}</span><span>${f.total?f.done.toFixed(1)+' / '+f.total.toFixed(1)+' MB':''} ${f.done_flag?'':(f.speed||'')}</span></div></div>`).join('');
}
tick();setInterval(tick,2000);
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/status"):
            body, ctype = json.dumps(status()).encode(), "application/json"
        elif self.path in ("/", "/index.html"):
            body, ctype = PAGE.encode(), "text/html; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print(f"Upload dashboard on http://localhost:{PORT}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
