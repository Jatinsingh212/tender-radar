"""Live training dashboard: python training_dashboard.py  ->  http://localhost:8765

Reads train.log (+ train_progress.json when train.py writes it) and finds the running
train.py process to learn its start time and --epochs.
"""
import json
import os
import re
import subprocess
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "train.log")
PROGRESS = os.path.join(HERE, "train_progress.json")
EPOCH_RE = re.compile(r"epoch\s+(\d+)\s+loss\s+([\d.]+)\s+val_acc\s+([\d.]+)%")
PORT = 8765

_proc_cache = {"t": 0, "info": None}


def find_training_process():
    """(start_timestamp, epochs, cmdline) of a running train.py, cached for 30 s."""
    if time.time() - _proc_cache["t"] < 30:
        return _proc_cache["info"]
    info = None
    try:
        ps = ("Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
              "Where-Object { $_.CommandLine -like '*train.py*' } | "
              "Sort-Object CreationDate | Select-Object -First 1 | "
              "ForEach-Object { $_.CreationDate.ToString('o') + '|' + $_.CommandLine }")
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True,
                             text=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
        if out:
            created, cmd = out.split("|", 1)
            m = re.search(r"--epochs\s+(\d+)", cmd)
            info = (datetime.fromisoformat(created[:26]).timestamp(), int(m.group(1)) if m else 30, cmd)
    except Exception:
        pass
    _proc_cache.update(t=time.time(), info=info)
    return info


def status():
    try:
        with open(LOG, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        text = ""
    rows = [{"epoch": int(e), "loss": float(l), "acc": float(a)} for e, l, a in EPOCH_RE.findall(text)]
    finished = "Best val" in text
    failed = "Traceback" in text
    proc = find_training_process()
    now = time.time()
    log_mtime = os.path.getmtime(LOG) if os.path.exists(LOG) else now

    prog = None
    try:
        with open(PROGRESS, encoding="utf-8") as f:
            prog = json.load(f)
        if prog.get("run_start", 0) < (proc[0] - 5 if proc else 0) or now - prog.get("time", 0) > 600:
            prog = None  # stale file from an older run
    except (OSError, ValueError):
        pass

    start = prog["run_start"] if prog else (proc[0] if proc else None)
    epochs = prog["epochs"] if prog else (proc[1] if proc else max([r["epoch"] for r in rows], default=1))
    done = rows[-1]["epoch"] if rows else 0

    if prog:  # exact per-batch progress
        cur = prog["step"] / prog["steps"]
    elif start and done:  # estimate position in current epoch from average epoch time
        per = (log_mtime - start) / done
        cur = min((now - log_mtime) / per, 0.99)
    else:
        cur = 0.0
    if finished or failed:
        cur = 0.0

    overall = min((done + cur) / epochs, 1.0) if not finished else 1.0
    elapsed = (now if not finished else log_mtime) - start if start else None
    eta = elapsed / overall * (1 - overall) if elapsed and overall > 0.01 and not finished else None
    per_epoch = elapsed / (done + cur) if elapsed and (done + cur) > 0 else None
    return {
        "running": bool(proc) and not finished and not failed, "finished": finished, "failed": failed,
        "last_line": text.strip().splitlines()[-1] if text.strip() else "",
        "header": [l for l in text.splitlines() if not EPOCH_RE.search(l)][:3],
        "epochs": epochs, "done": done, "epoch_frac": cur, "overall": overall,
        "elapsed": elapsed, "eta": eta, "per_epoch": per_epoch,
        "finish_at": datetime.fromtimestamp(now + eta).strftime("%H:%M") if eta else None,
        "exact": bool(prog), "batch_loss": prog.get("loss") if prog else None,
        "rows": rows,
    }


PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Training Dashboard</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--text:#1b1f24;--muted:#667085;--line:#e4e7ec;--track:#eaecf0;
--accent:#2f6fec;--good:#12a150;--warn:#d97706;--bad:#d92d20}
@media (prefers-color-scheme:dark){:root{--bg:#0f1115;--card:#171a21;--text:#e6e8eb;--muted:#98a2b3;
--line:#272b35;--track:#252a34;--accent:#6b9bff;--good:#3ccf7d;--warn:#f5a524;--bad:#ff6b5e}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);
font:15px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
main{max-width:980px;margin:0 auto;padding:24px 16px}
h1{font-size:22px;margin:0 0 4px}.sub{color:var(--muted);font-size:13px;margin-bottom:18px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px;margin-bottom:16px}
.pill{display:inline-block;padding:2px 10px;border-radius:99px;font-size:12px;font-weight:600;margin-left:8px;vertical-align:middle}
.run{background:color-mix(in srgb,var(--accent) 15%,transparent);color:var(--accent)}
.ok{background:color-mix(in srgb,var(--good) 15%,transparent);color:var(--good)}
.err{background:color-mix(in srgb,var(--bad) 15%,transparent);color:var(--bad)}
.lbl{display:flex;justify-content:space-between;font-size:13px;color:var(--muted);margin:10px 0 6px}
.lbl b{color:var(--text);font-size:15px}
.track{height:16px;background:var(--track);border-radius:99px;overflow:hidden}
.fill{height:100%;border-radius:99px;background:var(--accent);transition:width .8s ease}
.fill.ep{background:var(--good)}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-top:18px}
.stat{border:1px solid var(--line);border-radius:10px;padding:10px 12px}
.stat .k{font-size:12px;color:var(--muted)}.stat .v{font-size:20px;font-weight:650;font-variant-numeric:tabular-nums}
.charts{display:grid;grid-template-columns:1fr 1fr;gap:16px}
h2{font-size:15px;margin:0 0 10px}svg{width:100%;height:auto;display:block}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;font-size:14px}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line)}th{color:var(--muted);font-weight:600;font-size:12px}
.mini{height:8px;background:var(--track);border-radius:99px;overflow:hidden;min-width:120px}
.mini>div{height:100%;background:var(--good)}
.note{color:var(--muted);font-size:12px;margin-top:8px}
img.samples{width:100%;border-radius:8px;border:1px solid var(--line)}
@media (max-width:700px){.stats{grid-template-columns:1fr 1fr}.charts{grid-template-columns:1fr}}
</style></head><body><main>
<h1>CAPTCHA model training <span id="state" class="pill run">connecting…</span></h1>
<div class="sub" id="sub"></div>
<div class="card">
  <div class="lbl"><span>Overall</span><b id="ovPct">–</b></div>
  <div class="track"><div class="fill" id="ov" style="width:0"></div></div>
  <div class="lbl"><span id="epLbl">Current epoch</span><b id="epPct">–</b></div>
  <div class="track"><div class="fill ep" id="ep" style="width:0"></div></div>
  <div class="stats">
    <div class="stat"><div class="k">Epoch</div><div class="v" id="sEp">–</div></div>
    <div class="stat"><div class="k">Elapsed</div><div class="v" id="sEl">–</div></div>
    <div class="stat"><div class="k">ETA</div><div class="v" id="sEta">–</div></div>
    <div class="stat"><div class="k">Best val accuracy</div><div class="v" id="sBest">–</div></div>
  </div>
  <div class="note" id="note"></div>
</div>
<div class="charts">
  <div class="card"><h2>Validation accuracy (%)</h2><svg id="cAcc" viewBox="0 0 440 220"></svg></div>
  <div class="card"><h2>Training loss (log scale)</h2><svg id="cLoss" viewBox="0 0 440 220"></svg></div>
</div>
<div class="card"><h2>Epochs</h2><table><thead><tr><th>Epoch</th><th>Loss</th><th>Val accuracy</th><th></th></tr></thead>
<tbody id="rows"></tbody></table></div>
<div class="card"><h2>What it is learning from</h2><img class="samples" src="/samples.png" alt="Sample hard CAPTCHAs"
onerror="this.parentElement.style.display='none'"></div>
</main><script>
const $=id=>document.getElementById(id);
const fmt=s=>{if(s==null)return'–';s=Math.max(0,Math.round(s));const h=Math.floor(s/3600),m=Math.floor(s%3600/60),x=s%60;
return h?`${h}h ${String(m).padStart(2,'0')}m`:`${m}m ${String(x).padStart(2,'0')}s`};
function chart(svg,pts,{log=false,min,max,color}){
  const W=440,H=220,L=44,R=10,T=10,B=28;const css=getComputedStyle(document.documentElement);
  const c=css.getPropertyValue(color).trim(),g=css.getPropertyValue('--line').trim(),m=css.getPropertyValue('--muted').trim();
  if(!pts.length){svg.innerHTML=`<text x="${W/2}" y="${H/2}" fill="${m}" text-anchor="middle" font-size="13">waiting for first epoch…</text>`;return}
  const tf=v=>log?Math.log10(Math.max(v,1e-5)):v;const ys=pts.map(p=>tf(p[1]));
  let lo=min!=null?min:Math.min(...ys),hi=max!=null?max:Math.max(...ys);if(hi-lo<1e-9){hi+=1;lo-=1}
  const n=Math.max(pts[pts.length-1][0],2);const X=e=>L+(e-1)/(n-1)*(W-L-R),Y=v=>T+(1-(tf(v)-lo)/(hi-lo))*(H-T-B);
  let s='';for(let i=0;i<=4;i++){const v=lo+(hi-lo)*i/4,y=T+(1-i/4)*(H-T-B);
    const lab=log?(10**v).toPrecision(2):v.toFixed(0);
    s+=`<line x1="${L}" x2="${W-R}" y1="${y}" y2="${y}" stroke="${g}"/><text x="${L-6}" y="${y+4}" fill="${m}" font-size="11" text-anchor="end">${lab}</text>`}
  const step=Math.max(1,Math.ceil(n/8));for(let e=1;e<=n;e+=step)s+=`<text x="${X(e)}" y="${H-8}" fill="${m}" font-size="11" text-anchor="middle">${e}</text>`;
  s+=`<polyline fill="none" stroke="${c}" stroke-width="2.5" stroke-linejoin="round" points="${pts.map(p=>X(p[0])+','+Y(p[1])).join(' ')}"/>`;
  pts.forEach(p=>s+=`<circle cx="${X(p[0])}" cy="${Y(p[1])}" r="3.5" fill="${c}"><title>epoch ${p[0]}: ${p[1]}</title></circle>`);
  svg.innerHTML=s}
async function tick(){
  let d;try{d=await (await fetch('/status',{cache:'no-store'})).json()}catch(e){$('state').textContent='dashboard offline';$('state').className='pill err';return}
  const st=$('state');
  if(d.failed){st.textContent='failed';st.className='pill err'}
  else if(d.finished){st.textContent='finished';st.className='pill ok'}
  else if(d.running){st.textContent='training';st.className='pill run'}
  else{st.textContent='not running';st.className='pill err'}
  $('sub').textContent=d.header.join(' · ');
  $('ov').style.width=(d.overall*100).toFixed(1)+'%';$('ovPct').textContent=(d.overall*100).toFixed(1)+'%';
  const ep=d.finished?1:d.epoch_frac;$('ep').style.width=(ep*100).toFixed(1)+'%';
  $('epPct').textContent=d.finished?'done':(ep*100).toFixed(0)+'%'+(d.exact?'':' (est.)');
  $('epLbl').textContent=d.finished?'Current epoch':`Epoch ${Math.min(d.done+1,d.epochs)} of ${d.epochs}`;
  $('sEp').textContent=`${d.done} / ${d.epochs}`;$('sEl').textContent=fmt(d.elapsed);
  $('sEta').textContent=d.finished?'done':(d.eta!=null?fmt(d.eta):'measuring…');
  const best=d.rows.length?Math.max(...d.rows.map(r=>r.acc)):null;$('sBest').textContent=best!=null?best.toFixed(2)+'%':'–';
  $('note').textContent=(d.finished||d.failed)?d.last_line:
    (d.finish_at?`Expected to finish around ${d.finish_at} · ~${fmt(d.per_epoch)} per epoch`:'')+
    (d.exact?'':' · current-epoch bar is estimated from average epoch time');
  chart($('cAcc'),d.rows.map(r=>[r.epoch,r.acc]),{min:0,max:100,color:'--good'});
  chart($('cLoss'),d.rows.map(r=>[r.epoch,r.loss]),{log:true,color:'--accent'});
  $('rows').innerHTML=d.rows.slice().reverse().map(r=>`<tr><td>${r.epoch}</td><td>${r.loss.toFixed(4)}</td><td>${r.acc.toFixed(2)}%</td><td><div class="mini"><div style="width:${r.acc}%"></div></div></td></tr>`).join('');
}
tick();setInterval(tick,2000);
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/status"):
            body, ctype = json.dumps(status()).encode(), "application/json"
        elif self.path.startswith("/samples.png") and os.path.exists(os.path.join(HERE, "hard_samples.png")):
            with open(os.path.join(HERE, "hard_samples.png"), "rb") as f:
                body, ctype = f.read(), "image/png"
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
    print(f"Training dashboard on http://localhost:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
