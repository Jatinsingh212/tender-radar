"""CPPP CAPTCHA pipeline - one simple live status page.

    python cppp_dashboard.py [port]   ->   http://localhost:8768

Layout (top to bottom):
  HERO       what is happening right now: training bar + ETA, or live tender
             refresh progress, or a plain "all good" summary (never a fake bar)
  SOLVES     live strip of the last captchas the solver actually read
             (image + predicted text + confidence) - proof it is working
  DETAILS    training KPIs + per-epoch numbers
  FOOTER     serving modes, service health, retrain hint

The hero parses the training log's progress lines (tqdm `total [####] 40.0%
ETA 00:01:18 | epoch 2/5 ... | loss 0.14` or `PROG epoch .. total_eta ..`),
the solve strip comes from the solver's /recent feed, and page follows
whichever run log is newest, so after a retrain it switches on its own.
"""
import json
import os
import re
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("CPPP_PORT", "8768"))
KERNEL = os.environ.get("CPPP_KERNEL", "flummox/cppp-finetune")
LOG_CANDIDATES = [os.path.join(ROOT, "kaggle_live.log"),  # what stream_logs.py writes during a run
                  os.path.join(ROOT, "kaggle_out_cppp", "cppp-finetune-success.log"),
                  os.path.join(ROOT, "kaggle_out_cppp", "cppp-finetune.log")]
SOLVER = "http://127.0.0.1:8000"
DASHBOARD = "http://127.0.0.1:8090"

# measured offline on held-out synthetic sets; this is why the scraper uses
# mode=cppp instead of the general ensemble (the ensemble number is the old
# model measured the same way)
HOLDOUT_SPECIALIST = 95.1  # v2 model, rotated holdout (1000 imgs, seed 555)
HOLDOUT_VIA_GENERAL_ENSEMBLE = 52.8

EPOCH_RE = re.compile(r"epoch\s+(\d+)\s+loss\s+([\d.]+)\s+val_acc\s+([\d.]+)%.*?(\d+)/(\d+)\s+epoch\s+(\d+)s")
RESULT_RE = re.compile(r"RESULT\s+\S+\s+Accuracy:\s+(\d+)/(\d+)\s+=\s+([\d.]+)%")
BEST_RE = re.compile(r"Best val accuracy\s+([\d.]+)%")
GPU_RE = re.compile(r"GPU:\s+(.+)")
IMAGES_RE = re.compile(r"(\d+) train / (\d+) val images on (\S+)")
ERROR_RE = re.compile(r"SystemExit|PapermillExecutionError|FileNotFoundError")
# live progress: tqdm bar written by train.py --bar, and the PROG line written without it
TQDM_RE = re.compile(r"total \[[#-]+\]\s+([\d.]+)% ETA (\d+):(\d+):(\d+)\s+\|\s+epoch (\d+)/(\d+)"
                     r"\s+\[[#-]+\]\s+[\d.]+% ETA (\d+):(\d+):(\d+)\s+\|\s+loss ([\d.]+)")
PROG_RE = re.compile(r"^PROG epoch (\d+)/(\d+) step \d+/\d+ [\d.]+% loss ([\d.]+) speed (\d+) img/s "
                     r"epoch_eta (\d+):(\d+):(\d+) total ([\d.]+)% total_eta (\d+):(\d+):(\d+)", re.M)

STATE = {"services": {}, "kaggle": {"status": None}, "recent": [], "solve_total": 0}
LOCK = threading.Lock()


# ---------------------------------------------------------------- live checks (background thread)
def _get_json(url, timeout=2.5):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        return {"_error": f"{type(e).__name__}: {e}"[:120]}


def check_services():
    health = _get_json(f"{SOLVER}/health")
    solver_ok = "modes" in health
    metrics = _get_json(f"{SOLVER}/metrics") if solver_ok else {}
    tender = _get_json(f"{DASHBOARD}/api/health")
    progress = _get_json(f"{DASHBOARD}/api/progress")
    recent = _get_json(f"{SOLVER}/recent") if solver_ok else {}
    modes = metrics.get("modes") or {}
    cppp_mode = modes.get("cppp", {})
    return {
        "solver": {"ok": solver_ok,
                   "modes": health.get("modes", {}), "thresholds": health.get("thresholds", {}),
                   "solve_total": sum(m.get("images", 0) for m in modes.values()),
                   "cppp_stats": {"requests": cppp_mode.get("requests", 0),
                                  "accept_rate": cppp_mode.get("accept_rate"),
                                  "avg_ms": cppp_mode.get("avg_ms")}},
        "dashboard": {"ok": "opportunities" in tender, "opportunities": tender.get("opportunities"),
                      "last_refresh": (tender.get("last_refresh") or {}).get("at"),
                      "refresh": {"running": bool(progress.get("running")),
                                  "msg": progress.get("msg") or "",
                                  "frac": float(progress.get("frac") or 0),
                                  "started": progress.get("started")}},
    }, recent.get("recent") or []


def check_kaggle():
    try:
        for var in ("CURL_CA_BUNDLE", "REQUESTS_CA_BUNDLE"):
            if os.environ.get(var) and not os.path.exists(os.environ[var]):
                del os.environ[var]
        from kaggle.api.kaggle_api_extended import KaggleApi
        api = KaggleApi()
        api.authenticate()
        s = api.kernels_status(KERNEL)
        return {"status": str(s.status).split(".")[-1], "checked": time.time()}
    except Exception as e:
        return {"status": None, "error": f"{type(e).__name__}: {e}"[:100], "checked": time.time()}


def watcher():
    n = 0
    while True:
        try:
            services, recent = check_services()
            with LOCK:
                STATE["services"] = services
                if recent:
                    STATE["recent"] = recent
                STATE["solve_total"] = services.get("solver", {}).get("solve_total", 0)
            if n % 30 == 0:  # Kaggle API every ~90 s: slow and rate-limited
                k = check_kaggle()
                with LOCK:
                    STATE["kaggle"] = k
        except Exception:
            pass
        n += 1
        time.sleep(3)


# ---------------------------------------------------------------- files -> state
def _read_tail(path, nbytes=400_000):
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - nbytes))
            return f.read().decode("utf-8", errors="replace").replace("\r", "\n")
    except OSError:
        return None


def _effective_mtime(path, text):
    """When this log's run actually happened.

    Streamed logs (kaggle_live.log) carry their own ##STREAM_START epoch, so a
    file that was merely copied/touched later does not look fresher than a real
    newer run. A stream that is still open (no ##STREAM_END after the last
    START) is being written right now -> file mtime.
    """
    mtime = os.path.getmtime(path)
    i = text.rfind("##STREAM_START")
    if i == -1:
        return mtime
    m = re.search(r"##STREAM_START ([\d.]+)", text[i:])
    if not m:
        return mtime
    if "##STREAM_END" not in text[i:]:
        return mtime  # open stream: live
    return min(mtime, float(m.group(1)))  # closed stream: the run's own time


def load_log():
    """Newest run log by effective time: (eff_time, path, text) or None."""
    best = None
    for p in LOG_CANDIDATES:
        if not os.path.exists(p):
            continue
        text = _read_tail(p)
        if text is None:
            continue
        eff = _effective_mtime(p, text)
        if best is None or eff > best[0]:
            best = (eff, p, text)
    return best


def _last_progress(text):
    """(pct, eta_secs, epoch, epochs, loss, speed) from the newest progress line, or None."""
    best = None
    m = None
    for m in TQDM_RE.finditer(text):
        pass
    if m:
        epoch, epochs = int(m[5]), int(m[6])
        best = {"pct": float(m[1]), "eta": int(m[2]) * 3600 + int(m[3]) * 60 + int(m[4]),
                "epoch": epoch, "epochs": epochs, "loss": float(m[10]), "speed": None}
    p = None
    for p in PROG_RE.finditer(text):
        pass
    if p and (not best or float(p[8]) >= best["pct"]):
        best = {"pct": float(p[8]), "eta": int(p[9]) * 3600 + int(p[10]) * 60 + int(p[11]),
                "epoch": int(p[1]), "epochs": int(p[2]), "loss": float(p[3]), "speed": int(p[4])}
    return best


def parse_training():
    found = load_log()
    if not found:
        return {"status": "missing", "note": "no training log found"}
    eff, path, text = found

    epochs = [{"epoch": int(e[0]), "loss": float(e[1]), "val_acc": float(e[2]), "secs": int(e[5]),
               "epochs": int(e[4])} for e in EPOCH_RE.findall(text)]
    epochs = list({e["epoch"]: e for e in epochs}.values())
    epochs.sort(key=lambda e: e["epoch"])
    result = RESULT_RE.search(text)
    best = BEST_RE.search(text)
    gpu = GPU_RE.search(text)
    imgs = IMAGES_RE.findall(text)
    progress = _last_progress(text)

    info = {
        "source": os.path.relpath(path, ROOT).replace(os.sep, "/"),
        "mtime": eff,
        "epochs": epochs,
        "best_val": float(best.group(1)) if best else max((e["val_acc"] for e in epochs), default=None),
        "result": {"ok": int(result.group(1)), "total": int(result.group(2)),
                   "pct": float(result.group(3))} if result else None,
        "gpu": gpu.group(1).strip() if gpu else None,
        "images": int(imgs[-1][0]) + int(imgs[-1][1]) if imgs else None,
        "progress": progress,
    }
    if result:
        info["status"] = "complete"
    elif progress and time.time() - eff < 600:
        info["status"] = "running"
    elif ERROR_RE.search(text) and not epochs:
        info["status"] = "error"
    else:
        info["status"] = "unknown"
    return info


def _refresh_hours():
    """Fallback refresh interval from the tender dashboard's config (for the next-refresh estimate)."""
    try:
        import tomllib
        with open(os.path.join(ROOT, "tender_dashboard", "config.toml"), "rb") as f:
            return float(tomllib.load(f).get("refresh_hours", 6))
    except Exception:
        return 6.0


def build_state():
    with LOCK:
        services = dict(STATE["services"])
        kaggle = dict(STATE["kaggle"])
        recent = list(STATE["recent"])
        solve_total = STATE["solve_total"]
    training = parse_training()
    solver_ok = services.get("solver", {}).get("ok", False)
    dash_ok = services.get("dashboard", {}).get("ok", False)
    overall = ("ok" if solver_ok and dash_ok and training["status"] in ("complete", "running")
               else "down" if not solver_ok else "warn")
    return {"overall": overall, "services": services, "kaggle": kaggle,
            "training": training, "recent": recent, "solve_total": solve_total,
            "refresh_hours": _refresh_hours(),
            "holdout": {"specialist": HOLDOUT_SPECIALIST, "via_general_ensemble": HOLDOUT_VIA_GENERAL_ENSEMBLE},
            "generated": time.time()}


# ---------------------------------------------------------------- page
PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CPPP CAPTCHA - status</title>
<style>
:root{
  --bg:#0a0d12;--card:#131922;--card2:#0d1117;--line:#1f2937;--line2:#2b3648;
  --txt:#eef2f7;--dim:#8b99ab;--ok:#34d399;--bad:#f87171;--warn:#fbbf24;
  --blue:#60a5fa;--violet:#a78bfa;
}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(1200px 500px at 50% -200px,#131b29 0%,var(--bg) 60%);color:var(--txt);
     font:15px/1.55 system-ui,"Segoe UI",Roboto,sans-serif;-webkit-font-smoothing:antialiased}
.wrap{max-width:1000px;margin:0 auto;padding:30px 20px 60px}
a{color:var(--blue);text-decoration:none}
code{background:var(--card2);border:1px solid var(--line);border-radius:6px;padding:1px 7px;font-size:12.5px}
header{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap;margin-bottom:18px}
h1{font-size:24px;margin:0;letter-spacing:-.02em}
h1 em{font-style:normal;background:linear-gradient(90deg,var(--blue),var(--violet));
      -webkit-background-clip:text;background-clip:text;-webkit-text-fill-color:transparent}
.sub{color:var(--dim);font-size:13px;margin-top:3px}
.pill{display:inline-flex;align-items:center;gap:9px;background:var(--card);border:1px solid var(--line2);
      border-radius:999px;padding:8px 16px;font-size:13px;font-weight:600;white-space:nowrap;box-shadow:0 4px 16px rgba(0,0,0,.35)}
.dot{width:9px;height:9px;border-radius:50%;background:var(--dim);flex:none;display:inline-block;vertical-align:middle}
.dot.ok{background:var(--ok);box-shadow:0 0 10px var(--ok)}
.dot.live{background:var(--blue);box-shadow:0 0 10px var(--blue);animation:pulse 1.4s ease-in-out infinite}
.dot.bad{background:var(--bad);box-shadow:0 0 10px var(--bad)}
.dot.warn{background:var(--warn)}
@keyframes pulse{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.45;transform:scale(.82)}}

section{background:linear-gradient(180deg,var(--card),#11161f);border:1px solid var(--line);
        border-radius:16px;padding:20px 22px;margin-top:16px;box-shadow:0 6px 24px rgba(0,0,0,.25)}
h2{font-size:11px;letter-spacing:.16em;text-transform:uppercase;color:var(--dim);margin:0 0 14px;
   display:flex;align-items:center;gap:8px}
h2::before{content:"";width:14px;height:2px;border-radius:2px;background:linear-gradient(90deg,var(--blue),var(--violet))}
.count-chip{margin-left:auto;font:600 12px/1 Consolas,Menlo,monospace;color:var(--ok);background:rgba(52,211,153,.1);
            border:1px solid rgba(52,211,153,.25);border-radius:99px;padding:5px 11px;letter-spacing:.03em}

/* ---- hero progress ---- */
.hero-row{display:flex;align-items:center;gap:16px;margin:14px 0 10px}
.track{flex:1;height:18px;background:var(--card2);border:1px solid var(--line);border-radius:99px;overflow:hidden;position:relative}
.fill{height:100%;width:0%;border-radius:99px;transition:width .9s cubic-bezier(.22,1,.36,1);position:relative;overflow:hidden}
.fill.run{background:linear-gradient(90deg,#3b82f6,#8b5cf6)}
.fill.rf{background:linear-gradient(90deg,#8b5cf6,#ec4899)}
.fill.run::after,.fill.rf::after{content:"";position:absolute;inset:0;
  background:linear-gradient(100deg,transparent 30%,rgba(255,255,255,.35) 50%,transparent 70%);
  animation:shimmer 1.5s linear infinite}
.fill.done{background:linear-gradient(90deg,#10b981,#34d399)}
.fill.err{background:linear-gradient(90deg,#ef4444,#f87171)}
.fill.idle{background:var(--line2)}
.fill.indet{width:100%!important;background:repeating-linear-gradient(45deg,#1e293b 0 14px,#334155 14px 28px);
  animation:slide 1.2s linear infinite}
@keyframes shimmer{0%{transform:translateX(-120%)}100%{transform:translateX(320%)}}
@keyframes slide{0%{background-position:0 0}100%{background-position:28px 0}}
.pct{font-size:30px;font-weight:800;min-width:96px;text-align:right;letter-spacing:-.03em;font-variant-numeric:tabular-nums}
.eta{font:600 13px/1 Consolas,Menlo,monospace;color:var(--dim);background:var(--card2);border:1px solid var(--line);
     border-radius:9px;padding:8px 12px;white-space:nowrap}
.hero-sub{color:var(--dim);font-size:13.5px;display:flex;gap:14px;flex-wrap:wrap}
.hero-sub b{color:var(--txt);font-weight:600}
.badge{font-size:11px;font-weight:700;color:var(--ok);background:rgba(52,211,153,.12);border:1px solid rgba(52,211,153,.25);
       border-radius:7px;padding:3px 10px;letter-spacing:.07em}
.badge.warn{color:var(--warn);background:rgba(251,191,36,.09);border-color:rgba(251,191,36,.25)}
.badge.bad{color:var(--bad);background:rgba(248,113,113,.09);border-color:rgba(248,113,113,.3)}
.badge.blue{color:var(--blue);background:rgba(96,165,250,.1);border-color:rgba(96,165,250,.3)}
.done-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:9px 22px;font-size:14px}
.done-grid .mark{display:inline-block;width:18px;font-weight:700}
.done-grid b{font-weight:700}

/* ---- live solve strip ---- */
.sstrip{display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:10px}
.scard{background:var(--card2);border:1px solid var(--line);border-radius:11px;overflow:hidden;animation:pop .3s ease}
@keyframes pop{from{opacity:0;transform:scale(.94)}to{opacity:1;transform:scale(1)}}
.scard img{display:block;width:100%;height:62px;object-fit:contain;background:#fff}
.scard .srow{display:flex;justify-content:space-between;align-items:center;padding:6px 9px 0;font:700 14px/1.2 Consolas,Menlo,monospace}
.scard .srow .acc{color:var(--ok);font-size:11.5px;font-weight:700;white-space:nowrap}
.scard .srow .rej{color:var(--bad);font-size:11.5px;font-weight:700;white-space:nowrap}
.scard .smode{padding:2px 9px 8px;color:var(--dim);font-size:10.5px;letter-spacing:.08em;text-transform:uppercase}

/* ---- KPIs & tables ---- */
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px}
.kpi{background:var(--card2);border:1px solid var(--line);border-radius:12px;padding:13px 15px;position:relative;overflow:hidden}
.kpi::before{content:"";position:absolute;top:0;left:0;right:0;height:2px;background:linear-gradient(90deg,var(--blue),var(--violet));opacity:.7}
.kpi b{display:block;font-size:25px;font-weight:800;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.kpi span{color:var(--dim);font-size:12px}
table{width:100%;border-collapse:collapse;font-size:14px;margin-top:12px}
th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--line)}
tr:last-child td{border-bottom:0}
th{color:var(--dim);font-size:10.5px;letter-spacing:.1em;text-transform:uppercase}
th:nth-child(n+2),td:nth-child(n+2){text-align:right}
td.num{font-variant-numeric:tabular-nums}
tr.best td{color:var(--ok);font-weight:600}
.minibar{height:4px;border-radius:99px;background:var(--card2);overflow:hidden;min-width:70px}
.minibar i{display:block;height:100%;background:linear-gradient(90deg,var(--blue),var(--violet))}

/* ---- footer ---- */
.footrow{display:flex;align-items:center;gap:14px;padding:7px 0;font-size:13.5px;flex-wrap:wrap;border-bottom:1px solid var(--line)}
.footrow:last-child{border-bottom:0}
.footrow .sep{color:var(--line2)}
.footrow b{font-weight:600}
.hint{color:var(--dim);font-size:12px;margin-top:14px;text-align:center}
.note{color:var(--dim);font-size:13.5px}
.mode .desc{color:var(--dim);font-size:13px;margin-top:2px}
.mode{padding:9px 0;border-bottom:1px solid var(--line)}
.mode:last-of-type{border-bottom:0}
</style></head><body><div class="wrap">
<header>
  <div><h1>CPPP <em>CAPTCHA</em> &mdash; pipeline status</h1>
  <div class="sub">Kaggle GPU fine-tune &rarr; ONNX &rarr; solver :8000 &rarr; tender scraper &middot; refreshes every 3 s</div></div>
  <div class="pill"><span id="pdot" class="dot"></span><span id="ptext">loading&hellip;</span></div>
</header>

<section>
  <h2>Live now</h2>
  <div id="hero"></div>
</section>

<section id="solvesSec" style="display:none">
  <h2><span>Live captcha solves</span><span class="count-chip" id="solveCount"></span></h2>
  <div id="solveStrip" class="sstrip"></div>
  <div class="note" style="margin-top:12px">Every captcha the solver reads, as it is read &mdash; image, predicted text, confidence. <b style="color:var(--ok)">&#10003;</b> = accepted above the calibrated threshold.</div>
</section>

<section><h2>Training details</h2><div id="train" class="note">loading&hellip;</div></section>

<section><h2>System</h2><div id="foot" class="note">loading&hellip;</div></section>
<div class="hint">Retrain: <code>kaggle kernels push -p kaggle/cppp_kernel</code>, then <code>python kaggle/stream_logs.py flummox/cppp-finetune</code> &mdash; this page follows the newest log automatically.</div>
</div>
<script>
const $=id=>document.getElementById(id);
const esc=s=>String(s).replace(/[&<>]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;"}[c]));
const pct=v=>v==null?"-":(+v).toFixed(1)+"%";
const when=s=>{if(!s)return"-";const d=new Date(s*1000);return d.toLocaleDateString(undefined,{month:"short",day:"numeric"})+" "+d.toLocaleTimeString(undefined,{hour:"2-digit",minute:"2-digit"});};
const eta=secs=>{if(secs==null)return"--:--";secs=Math.max(0,Math.round(secs));const h=Math.floor(secs/3600),m=Math.floor(secs%3600/60),s=secs%60,p=n=>String(n).padStart(2,"0");return(h?h+":":"")+p(m)+":"+p(s);};
const elapsedm=secs=>{const m=Math.floor(secs/60),s=Math.round(secs%60);return m+":"+String(s).padStart(2,"0");};
const badge=(txt,cls)=>'<span class="badge '+(cls||"")+'">'+esc(txt)+"</span>";
let heroMode=null;

function renderHero(d){
  // The hero shows whatever is happening RIGHT NOW: a training run, a live
  // tender refresh, or (when nothing runs) a plain summary - never a fake bar.
  const t=d.training,k=d.kaggle||{},rf=((d.services.dashboard||{}).refresh)||{};
  let mode;
  if(t.status=="running") mode="training";
  else if(rf.running) mode="refresh";
  else if(t.status=="complete") mode="done";
  else if(t.status=="error") mode="error";
  else if(k.status=="RUNNING") mode="queued";
  else mode="idle";
  const isBar=mode!="done";
  if(mode!=heroMode){
    heroMode=mode;
    $("hero").innerHTML=isBar
      ?'<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:4px" id="hhead"></div>'
      +'<div class="hero-row"><div class="track"><div id="hbar" class="fill"></div></div>'
      +'<div class="pct" id="hpct">0%</div><div class="eta" id="heta">&nbsp;</div></div>'
      +'<div class="hero-sub" id="hsub"></div>'
      :'<div id="hsum"></div>';
  }
  if(!isBar){ renderSummary(d); return; }

  const bar=$("hbar"),head=$("hhead");
  bar.className="fill";
  let p=0,etaTxt="&nbsp;",sub="",hhead="";
  if(mode=="training"){
    const pr=t.progress||{};
    p=pr.pct||0;etaTxt="ETA "+eta(pr.eta);bar.classList.add("run");
    hhead=badge("TRAINING","blue")+'<span class="sub">'+esc([t.gpu,t.source].filter(Boolean).join(" \u00b7 "))+"</span>";
    sub='<span>epoch <b>'+pr.epoch+"/"+pr.epochs+"</b></span><span>loss <b>"+(pr.loss!=null?pr.loss.toFixed(4):"-")+"</b></span>"
       +(pr.speed?"<span>speed <b>"+pr.speed+" img/s</b></span>":"")+'<span class="sub">updating live from '+esc(t.source)+"</span>";
  }else if(mode=="refresh"){
    p=Math.round((rf.frac||0)*100);bar.classList.add("rf");
    const elapsed=rf.started?Math.round(Date.now()/1000-rf.started):null;
    etaTxt=elapsed!=null?esc(elapsedm(elapsed))+" elapsed":"running";
    hhead=badge("TENDER REFRESH","blue")+'<span class="sub">live from tender dashboard :8090</span>';
    sub='<span>'+esc(rf.msg||"refreshing sources")+"</span><span>solver "+((d.services.solver||{}).ok?'<b style="color:var(--ok)">up</b>':'<b style="color:var(--bad)">down</b>')+"</span>";
  }else if(mode=="queued"){
    bar.classList.add("indet");p=100;etaTxt="queued";
    hhead=badge("QUEUED ON KAGGLE","warn")+'<span class="sub">flummox/cppp-finetune &middot; kaggle.com</span>';
    sub="<span>the kernel is starting on Kaggle &mdash; the bar moves once the run log starts streaming</span>";
  }else if(mode=="error"){
    bar.classList.add("err");p=100;etaTxt="failed";
    hhead=badge("LAST RUN FAILED","bad")+'<span class="sub">'+esc(t.source)+"</span>";
    sub="<span>the newest training log shows an error &mdash; usually the dataset was not attached to the kernel</span>";
  }else{
    bar.classList.add("idle");etaTxt="&mdash;";
    hhead=badge("NO ACTIVE RUN","warn")+'<span class="sub">'+esc(t.source||"")+"</span>";
    sub="<span>no training or refresh is running right now</span>";
  }
  head.innerHTML=hhead;
  bar.style.width=p+"%";
  $("hpct").textContent=Math.round(p)+"%";
  $("heta").innerHTML=etaTxt;
  $("hsub").innerHTML=sub;
}

function renderSummary(d){
  const t=d.training,dash=(d.services.dashboard)||{},s=(d.services.solver)||{};
  const nxt=(dash.last_refresh&&d.refresh_hours)?dash.last_refresh+d.refresh_hours*3600:null;
  const row=(mark,color,html)=>'<div><span class="mark" style="color:'+color+'">'+mark+"</span>"+html+"</div>";
  $("hsum").innerHTML=
    '<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:14px">'+badge("ALL GOOD \u2014 NOTHING RUNNING")
    +'<span class="sub">'+esc([t.gpu,t.source].filter(Boolean).join(" \u00b7 "))+"</span></div>"
    +'<div class="done-grid">'
    +row("\u2713","var(--ok)","<b>"+pct(t.result?t.result.pct:null)+"</b> final check ("+(t.result?t.result.ok+"/"+t.result.total:"-")+") &middot; best val <b>"+pct(t.best_val)+"</b> &middot; "+(t.epochs.length)+" epochs "+(t.gpu?"on "+esc(t.gpu):""))
    +row("\u25cf","var(--ok)",(s.ok?"<b>model live</b> on :8000 &mdash; the scraper serves from mode=cppp":"<b style='color:var(--bad)'>solver down</b> on :8000"))
    +row("\u25cf","var(--ok)",dash.ok?"tender dashboard up &mdash; <b>"+dash.opportunities+" opportunities</b>":"tender dashboard down")
    +row("\u23f7","var(--blue)","last tender refresh <b>"+when(dash.last_refresh)+"</b>"+(nxt?" &middot; next \u2248 <b>"+when(nxt)+"</b> (every "+d.refresh_hours+" h)":""))
    +"</div>"
    +'<div class="note" style="margin-top:12px">This card goes live automatically: a training run or a tender refresh takes it over with a real progress bar and ETA.</div>';
}

function renderSolves(d){
  const rec=d.recent||[],sec=$("solvesSec");
  if(!rec.length){sec.style.display="none";return;}
  sec.style.display="";
  $("solveCount").textContent=d.solve_total+" solved \u00b7 counting";
  $("solveStrip").innerHTML=rec.map(r=>'<div class="scard">'
    +'<img src="data:image/jpeg;base64,'+r.image+'" alt="captcha">'
    +'<div class="srow"><b>'+esc(r.text||"\u2014")+"</b>"
    +'<span class="'+(r.accepted?"acc":"rej")+'">'+(r.accepted?"\u2713":"\u2717")+" "+Math.round(r.confidence*100)+"%</span></div>"
    +'<div class="smode">'+esc(r.mode)+"</div></div>").join("");
}

function renderDetails(d){
  const t=d.training;
  if(t.status=="missing"){$("train").innerHTML="No training log found.";return;}
  let html='<div class="kpis">'
    +'<div class="kpi"><b>'+pct(t.result?t.result.pct:null)+"</b><span>final check "+(t.result?t.result.ok+"/"+t.result.total+" images":"-")+"</span></div>"
    +'<div class="kpi"><b>'+pct(t.best_val)+"</b><span>best validation accuracy</span></div>"
    +'<div class="kpi"><b>'+(t.epochs.length||"-")+"</b><span>epochs &middot; "+(t.images?t.images+" images":"-")+"</span></div>"
    +'<div class="kpi"><b>'+esc(t.gpu||"-")+"</b><span>hardware</span></div></div>";
  if(t.epochs.length){
    const bestAcc=Math.max(...t.epochs.map(e=>e.val_acc));
    html+='<table><tr><th>epoch</th><th>loss</th><th>val acc</th><th style="text-align:left">progress</th><th>time</th></tr>'
      +t.epochs.map(e=>'<tr'+(e.val_acc==bestAcc?' class="best"':'')+"><td>"+e.epoch+"/"+e.epochs+"</td>"
        +'<td class="num">'+e.loss.toFixed(4)+"</td><td>"+e.val_acc.toFixed(1)+"%</td>"
        +'<td><div class="minibar"><i style="width:'+Math.round(100*e.val_acc/bestAcc)+'%"></i></div></td>'
        +"<td>"+e.secs+"s</td></tr>").join("")+"</table>";
  }
  $("train").innerHTML=html;
}

function renderFoot(d){
  const s=(d.services.solver)||{},dash=(d.services.dashboard)||{},k=d.kaggle||{},th=s.thresholds||{};
  const names={cppp:"CPPP specialist",fast:"4-model ensemble",best:"full ensemble"};
  const modes=s.ok
    ?Object.keys(s.modes||{}).map(m=>"<code>mode="+m+"</code> "+names[m]+" &middot; thr "+pct(th[m]*100)).join(' <span class="sep">\u00b7</span> ')
    :'<span class="dot bad"></span> solver :8000 down &mdash; <code>python -m uvicorn server:app --host 127.0.0.1 --port 8000</code>';
  $("foot").innerHTML='<div class="footrow">'+modes+"</div>"
    +'<div class="footrow">'
    +'<span class="dot '+(s.ok?"ok":"bad")+'"></span>solver :8000'
    +'<span class="dot '+(dash.ok?"ok":"bad")+'"></span>tender dashboard :8090'+(dash.ok?" \u00b7 <b>"+dash.opportunities+" opportunities</b>":"")
    +'<span class="dot '+(k.status=="COMPLETE"?"ok":k.status=="RUNNING"?"live":"warn")+'"></span>kaggle kernel '+esc((k.status||"?").toLowerCase())
    +((d.services.solver||{}).cppp_stats&&d.services.solver.cppp_stats.requests?" \u00b7 "+d.services.solver.cppp_stats.requests+" CPPP solves \u00b7 "+Math.round((d.services.solver.cppp_stats.accept_rate||0)*100)+"% accepted":"")
    +"</div>";
}

function render(d){
  const o=d.overall,k=d.kaggle||{};
  const rf=((d.services.dashboard||{}).refresh)||{};
  const live=d.training.status=="running"||rf.running||k.status=="RUNNING";
  $("pdot").className="dot "+(live?"live":o=="ok"?"ok":o=="down"?"bad":"warn");
  $("ptext").textContent=rf.running?"refresh live":d.training.status=="running"?"training live":k.status=="RUNNING"?"kaggle starting":o=="ok"?"all good \u2014 idle":o=="down"?"solver down":"partial";
  renderHero(d);
  renderSolves(d);
  renderDetails(d);
  renderFoot(d);
}

async function tick(){
  try{
    const r=await fetch("/api/state");
    render(await r.json());
  }catch(e){$("ptext").textContent="dashboard error";}
}
tick();
setInterval(tick,3000);
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api/state":
            body = json.dumps(build_state()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
        else:
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    threading.Thread(target=watcher, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"CPPP dashboard -> http://localhost:{PORT}")
    server.serve_forever()
