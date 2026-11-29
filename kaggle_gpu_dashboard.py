import csv as _csv
import json as _json
import os as _os
import re as _re
import sys as _sys
import threading as _threading
import time as _time
import urllib.request as _urlreq
from http.server import BaseHTTPRequestHandler as _H, ThreadingHTTPServer as _S

ROOT = _os.path.dirname(_os.path.abspath(__file__))
PORT = int(_sys.argv[1]) if len(_sys.argv) > 1 else int(_os.environ.get("CPPP_PORT", "8770"))
KERNEL = _os.environ.get("CPPP_KERNEL", "flummox/cppp-finetune")
LIVE_LOG = _os.path.join(ROOT, "kaggle_live.log")
PLAN_CSV = _os.path.join(ROOT, "CPPP_Integration_Plan.csv")
ENSEMBLE = _os.path.join(ROOT, "models", "ensemble_fast.json")
VERIFY = _os.path.join(ROOT, "cppp_verify.json")
FINISHED = ("COMPLETE", "ERROR", "CANCEL_ACKNOWLEDGED", "CANCEL_REQUESTED")
BOOT = _time.time()

PROG_RE = _re.compile(r"^PROG epoch (\d+)/(\d+) step (\d+)/(\d+) [\d.]+% loss ([\d.]+) speed (\d+) img/s "
                      r"epoch_eta (\d+):(\d+):(\d+) total ([\d.]+)% total_eta (\d+):(\d+):(\d+)", _re.M)
EPOCH_RE = _re.compile(r"^epoch\s+(\d+)\s+loss\s+([\d.]+)\s+val_acc\s+([\d.]+)%.*?(\d+)/(\d+)\s+epoch (\d+)s", _re.M)
TRAIN_RE = _re.compile(r"^(\d+) train / (\d+) val images on (\w+)(.*?), (\w+) model ([\d.]+)M params", _re.M)
RESULT_RE = _re.compile(r"^RESULT (\S+) Accuracy: (\d+)/(\d+) = ([\d.]+)%", _re.M)
SERR_RE = _re.compile(r"^##STREAM_ERROR (.*)$", _re.M)
NOISE_RE = _re.compile(r"^(PROG |##STREAM|\s*warnings\.warn|.*UserWarning|total \[|\s*$)")

def _secs(h, m, s):
    return int(h) * 3600 + int(m) * 60 + int(s)


def _hms(s):
    s = int(max(s or 0, 0))
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return ("%02d:" % h if h else "") + "%02d:%02d" % (m, s)


def _parse_log(path):
    try:
        fp = open(path, "rb")
    except OSError:
        return {}
    with fp:
        fp.seek(0, _os.SEEK_END)
        fp.seek(max(0, fp.tell() - 2000000))
        text = fp.read().decode("utf-8", errors="replace").replace("\r", "\n")
    info = {"file": _os.path.basename(path)}
    p = max(PROG_RE.finditer(text), key=lambda m: (int(m[1]), int(m[3])), default=None)
    if p:
        info["prog"] = {"epoch": int(p[1]), "epochs": int(p[2]), "step": int(p[3]),
                        "steps": int(p[4]), "loss": float(p[5]), "speed": int(p[6]),
                        "epoch_eta": _secs(*p.group(7, 8, 9)), "total": float(p[10]) / 100,
                        "total_eta": _secs(*p.group(11, 12, 13))}
    rows = {}
    for m in EPOCH_RE.findall(text):
        rows[int(m[0])] = {"epoch": int(m[0]), "loss": float(m[1]), "acc": float(m[2]),
                           "secs": int(m[5]), "epochs": int(m[4])}
    info["rows"] = [rows[e] for e in sorted(rows)]
    t = TRAIN_RE.findall(text)
    if t:
        n, v, dev, extra, arch, params = t[-1]
        info["train"] = {"images": int(n), "val": int(v), "device": (dev + extra).strip(),
                         "arch": arch, "params": float(params)}
    info["results"] = [{"set": m[0], "ok": int(m[1]), "n": int(m[2]), "acc": float(m[3])}
                       for m in RESULT_RE.findall(text)]
    best = _re.findall(r"^Best val accuracy ([\d.]+)%", text, _re.M)
    if best:
        info["finished"] = True
        info["best"] = float(best[-1])
    errs = SERR_RE.findall(text)
    info["stream_errors"] = len(errs)
    lines = [l.rstrip() for l in text.split("\n") if not NOISE_RE.match(l)]
    feed, seen = [], set()
    for l in reversed(lines):
        if l not in seen:
            seen.add(l)
            feed.append(l[:170])
        if len(feed) >= 14:
            break
    info["feed"] = feed[::-1]
    try:
        info["mtime"] = _os.path.getmtime(path)
    except OSError:
        pass
    return info


_state = {"kaggle": {"status": "unknown", "checked": 0, "error": None, "fails": 0,
                    "failure_message": None},
          "servers": {"captcha": {"up": False}, "dashboard": {"up": False}}}
_lock = _threading.Lock()
_parsed = {"kaggle": {}}
def _poll_kaggle():
    api = None
    while True:
        try:
            if api is None:
                from kaggle.api.kaggle_api_extended import KaggleApi
                api = KaggleApi()
                api.authenticate()
            res = api.kernels_status(KERNEL)
            st = str(res.status).split(".")[-1]
            fail_msg = getattr(res, "failureMessage", None) or getattr(res, "failure_message", None)
            with _lock:
                _state["kaggle"].update(status=st, checked=_time.time(), error=None, fails=0,
                                        failure_message=fail_msg)
        except Exception as e:
            api = None
            with _lock:
                s = _state["kaggle"]
                s["fails"] = s.get("fails", 0) + 1
                s["error"] = "%s: %s" % (type(e).__name__, e)
        with _lock:
            f = _state["kaggle"].get("fails", 0)
        _time.sleep(90 if f >= 4 else 30)


def _poll_servers():
    while True:
        out = {}
        for name, url in (("captcha", "http://127.0.0.1:8000/health"),
                          ("dashboard", "http://127.0.0.1:8090/")):
            try:
                with _urlreq.urlopen(url, timeout=3) as r:
                    body = r.read(8192).decode("utf-8", "replace")
                    info = {"up": True, "code": r.status}
                    if url.endswith("/health"):
                        try:
                            info["health"] = _json.loads(body)
                        except ValueError:
                            pass
                    out[name] = info
            except Exception as e:
                out[name] = {"up": False, "error": "%s: %s" % (type(e).__name__, e)}
        with _lock:
            _state["servers"] = out
        _time.sleep(5)


def _parse_loop():
    last = None
    while True:
        try:
            key = ((_os.path.getsize(LIVE_LOG), _os.path.getmtime(LIVE_LOG))
                   if _os.path.exists(LIVE_LOG) else None)
            if key != last:
                _parsed["kaggle"] = _parse_log(LIVE_LOG) if _os.path.exists(LIVE_LOG) else {}
                last = key
        except Exception as e:
            print("parse error:", e, flush=True)
        _time.sleep(3)


def _read_phases():
    try:
        with open(PLAN_CSV, newline="", encoding="utf-8") as f:
            return list(_csv.DictReader(f))
    except OSError:
        return []


def _export_info():
    pt = _os.path.join(ROOT, "models", "rescrnn_cppp.pt")
    onnx = _os.path.join(ROOT, "models", "rescrnn_cppp.onnx")

    def size(p):
        return round(_os.path.getsize(p) / 1e6, 1) if _os.path.exists(p) else None

    info = {"pt": _os.path.exists(pt), "pt_mb": size(pt), "onnx": _os.path.exists(onnx),
            "onnx_mb": size(onnx), "members": [], "weights": [], "cppp_in_ensemble": False}
    if _os.path.exists(ENSEMBLE):
        try:
            cfg = _json.load(open(ENSEMBLE))
            members = cfg.get("members", [])
            info.update(members=members, weights=cfg.get("params", {}).get("w", []),
                        acc=cfg.get("final_macro_accuracy"),
                        cppp_in_ensemble="models/rescrnn_cppp.onnx" in members)
        except ValueError:
            info["error"] = "ensemble_fast.json is not valid JSON"
    return info


def _view(log):
    prog = log.get("prog") or {}
    rows = log.get("rows") or []
    tot = prog.get("epochs") or (rows[-1].get("epochs") if rows else 0) or 5
    frac = None
    if prog.get("total") is not None:
        frac = max(0.0, min(prog["total"], 1.0))
    elif rows and tot:
        frac = min(len(rows) / tot, 1.0)
    cur = prog.get("epoch") or (min(len(rows) + 1, tot) if tot else None)
    best = max([r["acc"] for r in rows], default=(log.get("best") if log.get("best") is not None else None))
    return {"frac": frac, "cur_epoch": cur, "total_epochs": tot, "done": len(rows),
            "best": best, "prog": prog, "rows": rows}


def _stream(log, kaggle):
    errs = log.get("stream_errors", 0) or 0
    mt = log.get("mtime")
    age = (_time.time() - mt) if mt else None
    if log.get("finished") or kaggle.get("status") == "COMPLETE":
        return {"level": "ok", "label": "stream complete",
                "detail": "Final weights are in the kernel Output tab."}
    if not mt:
        return {"level": "warn", "label": "waiting for first log line",
                "detail": "Run: python kaggle/stream_logs.py " + KERNEL}
    if errs >= 8 and (age is None or age > 300):
        return {"level": "bad", "label": "log-stream endpoint failing",
                "detail": "Kaggle HTTP 500 x%d. Status chip still tracks queued/running." % errs}
    if age is not None and age > 300:
        return {"level": "warn", "label": "log quiet " + _hms(age), "detail": "Kernel may be queued."}
    if errs:
        return {"level": "warn", "label": "streaming with retries",
                "detail": "%d hiccup(s); latest lines shown below." % errs}
    return {"level": "ok", "label": "streaming live", "detail": "Receiving PROG lines."}
def _status():
    with _lock:
        kaggle, servers = dict(_state["kaggle"]), _state["servers"]
    kl = _parsed["kaggle"]
    phases = _read_phases()
    done = sum(1 for r in phases if (r.get("Status") or "").strip().lower() == "completed")
    verify = None
    if _os.path.exists(VERIFY):
        try:
            verify = _json.load(open(VERIFY))
        except ValueError:
            verify = {"error": "bad verify json"}
    return {"now": _time.time(), "boot": BOOT, "kernel": KERNEL, "gpu_only": True,
            "phases": phases, "phases_done": done, "phases_total": len(phases),
            "kaggle": kaggle, "kaggle_log": kl, "view": _view(kl),
            "stream": _stream(kl, kaggle), "servers": servers,
            "export": _export_info(), "verify": verify}


H_A = "<!doctype html><html lang=en><head><meta charset=utf-8>"
H_B = "<meta name=viewport content='width=device-width,initial-scale=1'>"
H_C = "<title>Kaggle GPU Training - Live</title>"
H_D = "<style>:root{--bg:#07090d;--card:#111722;--card2:#161e2b;--line:#232c3d;"
H_E = "--text:#eef1f6;--muted:#8b96ab;--ac:#5b8cff;--ac2:#9b6dff;--teal:#2dd4bf;"
H_F = "--good:#34d399;--warn:#fbbf24;--bad:#f87171;--track:#1c2431}"
H_G = "*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);"
H_H = "font:14.5px/1.55 Inter,system-ui,sans-serif;min-height:100vh}"
H_I = ".mono{font-family:Consolas,monospace}header{display:flex;align-items:center;gap:14px;"
H_J = "padding:15px 24px;border-bottom:1px solid var(--line);background:#0d1117;position:sticky;top:0}"
H_K = ".logo{width:38px;height:38px;border-radius:11px;background:linear-gradient(135deg,var(--ac),var(--ac2));"
H_L = "display:flex;align-items:center;justify-content:center;font-weight:800}"
H_M = "h1{font-size:17px;margin:0}.sub{color:var(--muted);font-size:12px}"
H_N = ".gpubadge{font-size:10.5px;font-weight:700;color:#0b0f16;background:linear-gradient(90deg,#5eead4,#34d399);"
H_O = "border-radius:6px;padding:2px 8px;margin-left:8px}"
H_P = ".pill{margin-left:auto;display:inline-flex;align-items:center;gap:8px;padding:6px 14px;"
H_Q = "border-radius:999px;background:var(--card2);border:1px solid var(--line);font-size:12.5px;font-weight:600}"
H_R = ".dot{width:9px;height:9px;border-radius:50%;background:var(--muted)}"
H_S = ".pill.ok .dot{background:var(--good)}.pill.warn .dot{background:var(--warn)}.pill.err .dot{background:var(--bad)}"
H_T = "main{padding:20px 24px 60px;max-width:1240px;margin:0 auto;display:grid;gap:16px}"
C_A = ".card{background:linear-gradient(180deg,var(--card2),var(--card));border:1px solid var(--line);"
C_B = "border-radius:16px;padding:18px 20px}"
C_C = ".sh{display:flex;gap:10px;margin-bottom:12px;flex-wrap:wrap;align-items:baseline}"
C_D = "h2{font-size:12.5px;margin:0;letter-spacing:.8px;text-transform:uppercase;color:var(--muted)}"
C_E = ".hint{font-size:12px;color:var(--muted);margin-left:auto}"
C_F = ".hero{display:grid;grid-template-columns:1.35fr 1fr;gap:16px}"
C_G = ".bigpct{font-size:52px;font-weight:800;line-height:1;font-family:Consolas,monospace}"
C_H = ".bigpct small{font-size:22px;color:var(--muted)}"
C_I = ".eta{color:var(--muted);margin-top:6px}.eta b{color:var(--text);font-family:Consolas,monospace;font-size:19px}"
C_J = ".track{height:20px;background:var(--track);border-radius:999px;overflow:hidden;position:relative;margin-top:14px}"
C_K = ".fill{height:100%;width:0%;background:linear-gradient(90deg,#3b82f6,var(--ac2),var(--teal));transition:width .6s}"
C_L = ".kpis{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}"
C_M = ".kpi{background:#0d1320;border:1px solid var(--line);border-radius:12px;padding:10px 12px}"
C_N = ".k{font-size:10px;color:var(--muted);text-transform:uppercase;letter-spacing:.7px}"
C_O = ".v{font-size:19px;font-weight:700;font-family:Consolas,monospace}.v small{font-size:12px;color:var(--muted)}"
C_P = ".v.good{color:var(--good)}.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px}"
C_Q = "table{width:100%;border-collapse:collapse;font-size:13px}"
C_R = "th{text-align:left;color:var(--muted);font-size:10.5px;text-transform:uppercase;padding:6px 8px;border-bottom:1px solid var(--line)}"
C_S = "td{padding:6px 8px;border-bottom:1px solid #1a2231}"
C_T = ".chip{display:inline-block;padding:2px 10px;border-radius:999px;font-size:11px;font-weight:700}"
D_A = ".chip.ok{background:rgba(52,211,153,.14);color:var(--good)}"
D_B = ".chip.wait{background:rgba(251,191,36,.13);color:var(--warn)}"
D_C = ".chip.bad{background:rgba(248,113,113,.14);color:var(--bad)}"
D_D = ".chip.mut{background:#1c2330;color:var(--muted)}"
D_E = ".minibar{height:6px;background:var(--track);border-radius:4px;overflow:hidden;min-width:90px}"
D_F = ".minibar i{display:block;height:100%;background:linear-gradient(90deg,var(--ac),var(--teal))}"
D_G = ".feed{background:#090d13;border:1px solid var(--line);border-radius:12px;padding:12px 14px;"
D_H = "font-family:Consolas,monospace;font-size:11.8px;height:220px;overflow-y:auto;line-height:1.7}"
D_I = ".tag{color:var(--ac);font-weight:700}.mut{color:var(--muted)}.good{color:var(--good)}"
D_J = ".stat3{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}"
D_K = ".stat{background:#0d1320;border:1px solid var(--line);border-radius:10px;padding:9px 12px}"
D_L = "#verifyCard{display:none}svg.chart{width:100%;height:180px;display:block}"
D_M = "</style></head><body><header><div class=logo>GPU</div>"
D_N = "<div><h1>CPPP Training<span class=gpubadge>KAGGLE GPU ONLY</span></h1>"
D_O = "<div class=sub id=kernelLine>flummox/cppp-finetune</div></div>"
D_P = "<span class='pill warn' id=pill><span class=dot></span><span id=pillTxt>connecting...</span></span></header><main>"
D_Q = "<section class=card><div class=sh><h2>Training progress</h2><span class=hint id=progHint></span></div>"
D_R = "<div class=hero><div><div class=bigpct><span id=pct>--</span><small>%</small></div>"
D_S = "<div class=eta>ETA <b id=eta>--</b> <span id=etaAbs class=mut></span></div>"
D_T = "<div class=track><div class=fill id=bar></div></div>"
E_A = "<div id=hBox style='margin-top:12px;font-size:12.5px'><b id=hLabel>waiting</b> "
E_B = "<span class=mut id=hDetail></span></div></div>"
E_C = "<div class=kpis>"
E_D = "<div class=kpi><div class=k>Epoch</div><div class=v id=kEpoch>--</div></div>"
E_E = "<div class=kpi><div class=k>Step</div><div class=v id=kStep>--</div></div>"
E_F = "<div class=kpi><div class=k>Speed</div><div class=v id=kSpeed>--</div></div>"
E_G = "<div class=kpi><div class=k>Loss live</div><div class=v id=kLoss>--</div></div>"
E_H = "<div class=kpi><div class=k>Best val</div><div class='v good' id=kBest>--</div></div>"
E_I = "<div class=kpi><div class=k>Epoch ETA</div><div class=v id=kEpochEta>--</div></div>"
E_J = "</div></div><div id=timeline style='margin-top:10px;color:var(--muted);font-size:12px'></div></section>"
E_K = "<div class=grid2>"
E_L = "<section class=card><div class=sh><h2>Val accuracy</h2><span class=hint id=accHint></span></div>"
E_M = "<svg class=chart id=cAcc></svg>"
E_N = "<table id=epRows><thead><tr><th>epoch</th><th>loss</th><th>val acc</th><th>accuracy</th><th>took</th></tr></thead><tbody></tbody></table></section>"
E_O = "<section class=card><div class=sh><h2>Loss curve</h2><span class=hint id=lossHint></span></div>"
E_P = "<svg class=chart id=cLoss></svg>"
E_Q = "<div class=sh style='margin-top:14px'><h2>Run facts</h2></div><div class=stat3>"
E_R = "<div class=stat><div class=k>dataset</div><div class=v id=fData>--</div></div>"
E_S = "<div class=stat><div class=k>model</div><div class=v id=fModel>--</div></div>"
E_T = "<div class=stat><div class=k>device</div><div class=v id=fDev>--</div></div></div>"
F_A = "<div class=sh style='margin-top:14px'><h2>Live activity</h2><span class=hint id=feedHint></span></div>"
F_B = "<div class=feed id=feed>waiting for the Kaggle log...</div></section></div>"
F_C = "<div class=grid2>"
F_D = "<section class=card><div class=sh><h2>Implementation sheet</h2><span class=hint id=phHint></span></div>"
F_E = "<table id=phases><thead><tr><th>Phase</th><th>Task</th><th>Env</th><th>Est.</th><th>Status</th></tr></thead><tbody></tbody></table></section>"
F_F = "<section class=card><div class=sh><h2>Export and ensemble</h2><span class=hint id=exHint></span></div>"
F_G = "<div class=stat3>"
F_H = "<div class=stat><div class=k>checkpoint .pt</div><div class=v id=exPt>--</div></div>"
F_I = "<div class=stat><div class=k>onnx</div><div class=v id=exOnnx>--</div></div>"
F_J = "<div class=stat><div class=k>cppp in ensemble</div><div class=v id=exIn>--</div></div></div>"
F_K = "<table id=exRows><thead><tr><th>member</th><th>weight</th></tr></thead><tbody></tbody></table>"
F_L = "<div class=sh style='margin-top:14px'><h2>Servers</h2><span class=hint id=svHint></span></div>"
F_M = "<table id=svRows><thead><tr><th>service</th><th>state</th><th>detail</th></tr></thead><tbody></tbody></table></section></div>"
F_N = "<section class=card id=verifyCard><div class=sh><h2>Verification</h2><span class=hint id=vfHint></span></div>"
F_O = "<table id=vfRows><tbody></tbody></table></section>"
F_P = "<footer style='color:var(--muted);font-size:11.5px;text-align:center'>Kaggle GPU only - no local CPU training - refreshes every 3 s</footer>"
F_Q = "</main>"
J_A = "<script>var $=function(id){return document.getElementById(id)};"
J_B = "var FIN=['COMPLETE','ERROR','CANCEL_ACKNOWLEDGED','CANCEL_REQUESTED'];"
J_C = "function esc(s){return String(s).replace(/[&<>]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;'}[c]})}"
J_D = "function hms(s){s=Math.max(0,Math.round(s||0));var h=Math.floor(s/3600),m=Math.floor(s%3600/60),x=s%60;"
J_E = "var t=String(m);if(t.length<2)t='0'+t;var u=String(x);if(u.length<2)u='0'+u;"
J_F = "return (h?String(h)+':':'')+t+':'+u}"
J_G = "function chart(svg,pts,opt){opt=opt||{};if(!pts.length){svg.innerHTML='';return}"
J_H = "var W=560,H=180,L=44,R=10,T=10,B=24;"
J_I = "var lo=pts[0][1],hi=pts[0][1],i;for(i=1;i<pts.length;i++){lo=Math.min(lo,pts[i][1]);hi=Math.max(hi,pts[i][1])}"
J_J = "if(opt.min!=null)lo=Math.min(lo,opt.min);if(opt.max!=null)hi=Math.max(hi,opt.max);"
J_K = "if(opt.log){var q=[];for(i=0;i<pts.length;i++){q.push([pts[i][0],Math.log(Math.max(pts[i][1],0.0001))/Math.LN10])}pts=q;"
J_L = "lo=Math.log(Math.max(lo,0.0001))/Math.LN10;hi=Math.log(Math.max(hi,0.0001))/Math.LN10}"
J_M = "if(hi-lo<0.000001){hi+=1;lo-=1}"
J_N = "var n=pts[pts.length-1][0]||1,c=opt.color||'#5b8cff';"
J_O = "function X(e){return L+(e-1)/Math.max(n-1,1)*(W-L-R)}"
J_P = "function Y(v){return T+(1-(v-lo)/(hi-lo))*(H-T-B)}"
K_A = "var s='',k,v,y;for(k=0;k<=4;k++){v=lo+(hi-lo)*k/4;y=T+(1-k/4)*(H-T-B);"
K_B = "var lab=opt.log?Math.pow(10,v).toPrecision(2):v.toFixed(1);"
K_C = "s+='<line x1='+L+' x2='+(W-R)+' y1='+y+' y2='+y+' stroke=#232c3d />';"
K_D = "s+='<text x='+(L-6)+' y='+(y+4)+' fill=#8b96ab font-size=11 text-anchor=end>'+lab+'</text>'}"
K_E = "var step=Math.max(1,Math.ceil(n/6)),e;for(e=1;e<=n;e+=step){s+='<text x='+X(e)+' y='+(H-8)+' fill=#8b96ab font-size=11 text-anchor=middle>e'+e+'</text>'}"
K_F = "var pts2=[];for(k=0;k<pts.length;k++){pts2.push(X(pts[k][0])+','+Y(pts[k][1]))}"
K_G = "s+='<polyline fill=none stroke='+c+' stroke-width=2.5 points=\"'+pts2.join(' ')+'\"/>';"
K_H = "for(k=0;k<pts.length;k++){s+='<circle cx='+X(pts[k][0])+' cy='+Y(pts[k][1])+' r=3.5 fill='+c+'/>'}"
K_I = "svg.setAttribute('viewBox','0 0 '+W+' '+H);svg.innerHTML=s}"
L_A = "function render(d){var kd=d.kaggle||{},kl=d.kaggle_log||{},vw=d.view||{},P=vw.prog||{},R=vw.rows||[];"
L_B = "var ex=d.export||{},sv=d.servers||{},st=d.stream||{},now=d.now;"
L_C = "$('kernelLine').textContent=d.kernel+' - rescrnn fine-tune - Kaggle GPU only';"
L_D = "var frac=vw.frac,finished=!!kl.finished||kd.status==='COMPLETE';"
L_E = "var pct=finished?100:(frac!=null?frac*100:0);"
L_F = "$('pct').textContent=pct.toFixed(1);$('bar').style.width=pct+'%';"
L_G = "var eta=P.total_eta;"
L_H = "$('eta').textContent=finished?'done':(eta!=null?hms(eta):'--');"
L_I = "$('etaAbs').textContent=(!finished&&eta!=null)?('~ '+new Date((now+eta)*1000).toLocaleTimeString()):'';"
L_J = "$('progHint').textContent=kl.train?(kl.train.images+' train - '+kl.train.val+' val - '+kl.train.arch+' '+kl.train.params+'M'):(d.kernel||'');"
L_K = "$('kEpoch').textContent=vw.cur_epoch?(vw.cur_epoch+' / '+vw.total_epochs):'--';"
L_L = "$('kStep').textContent=P.step?(P.step+' / '+P.steps):'--';"
L_M = "$('kSpeed').textContent=P.speed?(P.speed+' img/s'):'--';"
L_N = "$('kLoss').textContent=P.loss!=null?P.loss.toFixed(4):(R.length?R[R.length-1].loss.toFixed(4):'--');"
L_O = "$('kBest').textContent=vw.best!=null?vw.best.toFixed(2)+'%':'--';"
L_P = "$('kEpochEta').textContent=P.epoch_eta!=null?hms(P.epoch_eta):'--';"
L_Q = "var pill='preparing',cls='warn';"
L_R = "if(kd.status==='COMPLETE'||finished){pill='complete - weights ready';cls='ok'}"
L_S = "else if(kd.status==='ERROR'){pill='kernel error - see detail below';cls='err'}"
L_T = "else if(kd.status&&kd.status!=='unknown'&&FIN.indexOf(kd.status)<0){pill='kaggle: '+kd.status.toLowerCase()}"
L_U = "if(kd.status==='ERROR'&&kd.failure_message){pill+=': '+kd.failure_message}"
M_A = "else if(P.step){pill='training - epoch '+P.epoch+'/'+P.epochs}"
M_B = "else if(kd.error){pill='api unreachable - retrying';cls='err'}"
M_C = "$('pillTxt').textContent=pill;$('pill').className='pill '+cls;"
M_D = "var det=(st.detail||'');if(kd.status==='ERROR'&&kd.failure_message){det=(det?det+' | ':'')+kd.failure_message}"
M_D2 = "$('hLabel').textContent=(kd.status==='ERROR'?'kernel ERROR - '+((kd.failure_message)||'no failure message from Kaggle'):(st.label||''));"
M_D3 = "$('hDetail').textContent=det;"
M_E = "chart($('cAcc'),R.map(function(r){return [r.epoch,r.acc]}),{min:0,max:100,color:'#34d399'});"
M_F = "chart($('cLoss'),R.map(function(r){return [r.epoch,r.loss]}),{log:true,color:'#f59e0b'});"
M_G = "$('accHint').textContent=R.length?(R.length+' epochs'):'no completed epochs yet';"
M_H = "$('lossHint').textContent=R.length?('latest '+R[R.length-1].loss.toFixed(4)):'log scale';"
M_I = "var h='',i;for(i=0;i<R.length;i++){var r=R[i];"
M_J = "h+='<tr><td class=mono>e'+r.epoch+'</td><td class=mono>'+r.loss.toFixed(4)+'</td>';"
M_K = "h+='<td class=mono>'+r.acc.toFixed(2)+'%</td>';"
M_L = "h+='<td><div class=minibar><i style=\"width:'+r.acc+'%\"></i></div></td>';"
M_M = "h+='<td class=\"mono mut\">'+hms(r.secs)+'</td></tr>'}"
M_N = "if(!h){h='<tr><td colspan=5 class=mut>no completed epochs yet</td></tr>'}"
M_O = "$('epRows').querySelector('tbody').innerHTML=h;"
M_P = "$('fData').textContent=kl.train?(kl.train.images+' / '+kl.train.val):'--';"
M_Q = "$('fModel').textContent=kl.train?(kl.train.arch+' '+kl.train.params+'M'):'rescrnn';"
M_R = "$('fDev').textContent=kl.train?(kl.train.device||'cuda'):'GPU (Kaggle)';"
M_S = "$('feedHint').textContent='kaggle log '+(kl.mtime?Math.round(now-kl.mtime)+'s ago':'missing');"
M_T = "var fl='';for(i=0;i<(kl.feed||[]).length;i++){fl+='<span class=tag>gpu</span>  '+esc(kl.feed[i])+'<br>'}"
N_A = "$('feed').innerHTML=fl||'waiting for the Kaggle log...';$('feed').scrollTop=1e9;"
N_B = "var ph=d.phases||{},g='';for(i=0;i<ph.length;i++){var q=ph[i];"
N_C = "var w=(q.Status||'').trim(),c=w==='Completed'?'ok':(w==='Pending'?'wait':'mut');"
N_D = "g+='<tr><td class=mut>'+esc(q.Phase)+'</td><td>'+esc(q.Task||'')+'</td>';"
N_E = "g+='<td class=mut>'+esc(q.Environment||'')+'</td><td class=mut>'+esc(q['Estimated Time']||'')+'</td>';"
N_F = "g+='<td><span class=\"chip '+c+'\">'+esc(w||'--')+'</span></td></tr>'}"
N_G = "$('phases').querySelector('tbody').innerHTML=g;"
N_H = "$('phHint').textContent=(d.phases_done||0)+'/'+(d.phases_total||0)+' completed';"
N_I = "$('exPt').textContent=ex.pt?ex.pt_mb+' MB':'--';"
N_J = "$('exOnnx').textContent=ex.onnx?ex.onnx_mb+' MB':'--';"
N_K = "$('exIn').textContent=ex.cppp_in_ensemble?'yes':'no';"
N_L = "var em='',mm=ex.members||[],ww=ex.weights||[];for(i=0;i<mm.length;i++){"
N_M = "em+='<tr><td class=mono>'+esc(mm[i])+'</td><td class=mono>'+(ww[i]!=null?ww[i].toFixed(3):'--')+'</td></tr>'}"
N_N = "$('exRows').querySelector('tbody').innerHTML=em;"
N_O = "function svc(s){if(s.up){return ['<span class=\"chip ok\">up</span>',s.health?('loaded '+((s.health.loaded||[]).join('+')||'--')):'HTTP '+s.code]}"
N_P = "return ['<span class=\"chip bad\">down</span>',s.error||'down']}"
N_Q = "var a=svc(sv.captcha||{}),b=svc(sv.dashboard||{});"
N_R = "var upc=(sv.captcha&&sv.captcha.up?1:0)+(sv.dashboard&&sv.dashboard.up?1:0);"
N_S = "var svh='<tr><td>CAPTCHA API :8000</td><td>'+a[0]+'</td><td class=mono>'+esc(a[1])+'</td></tr>';"
N_T = "svh+='<tr><td>Tender dashboard :8090</td><td>'+b[0]+'</td><td class=mono>'+esc(b[1])+'</td></tr>';"
O_A = "$('svRows').querySelector('tbody').innerHTML=svh;"
O_B = "$('svHint').textContent=upc+'/2 services up';"
O_C = "if(d.verify){$('verifyCard').style.display='block';"
O_D = "var vh='';for(var k in d.verify){if(k==='when')continue;"
O_E = "var vv=d.verify[k];vh+='<tr><td class=mut>'+esc(k)+'</td><td class=mono>'+esc(typeof vv==='object'?JSON.stringify(vv):String(vv))+'</td></tr>'}"
O_F = "$('vfRows').querySelector('tbody').innerHTML=vh}}"
O_G = "function poll(){fetch('/data',{cache:'no-store'}).then(function(r){return r.json()}).then(function(d){render(d)}).catch("
O_H = "function(e){$('pillTxt').textContent='dashboard offline';$('pill').className='pill err'})}"
O_I = "poll();setInterval(poll,3000);"
O_J = "</scr"
O_K = "ipt></body></html>"
O_L = "MAIN_OK = True"

PAGE = H_A + H_B + H_C + H_D + H_E + H_F + H_G + H_H + H_I + H_J + H_K + H_L + H_M + H_N + H_O + H_P + H_Q + H_R + H_S + H_T + C_A + C_B + C_C + C_D + C_E + C_F + C_G + C_H + C_I + C_J + C_K + C_L + C_M + C_N + C_O + C_P + C_Q + C_R + C_S + C_T + D_A + D_B + D_C + D_D + D_E + D_F + D_G + D_H + D_I + D_J + D_K + D_L + D_M + D_N + D_O + D_P + D_Q + D_R + D_S + D_T + E_A + E_B + E_C + E_D + E_E + E_F + E_G + E_H + E_I + E_J + E_K + E_L + E_M + E_N + E_O + E_P + E_Q + E_R + E_S + E_T + F_A + F_B + F_C + F_D + F_E + F_F + F_G + F_H + F_I + F_J + F_K + F_L + F_M + F_N + F_O + F_P + F_Q + J_A + J_B + J_C + J_D + J_E + J_F + J_G + J_H + J_I + J_J + J_K + J_L + J_M + J_N + J_O + J_P + K_A + K_B + K_C + K_D + K_E + K_F + K_G + K_H + K_I + L_A + L_B + L_C + L_D + L_E + L_F + L_G + L_H + L_I + L_J + L_K + L_L + L_M + L_N + L_O + L_P + L_Q + L_R + L_S + L_T + L_U + M_A + M_B + M_C + M_D + M_D2 + M_D3 + M_E + M_F + M_G + M_H + M_I + M_J + M_K + M_L + M_M + M_N + M_O + M_P + M_Q + M_R + M_S + M_T + N_A + N_B + N_C + N_D + N_E + N_F + N_G + N_H + N_I + N_J + N_K + N_L + N_M + N_N + N_O + N_P + N_Q + N_R + N_S + N_T + O_A + O_B + O_C + O_D + O_E + O_F + O_G + O_H + O_I + O_J + O_K + O_L
# Tail: handler + main (kept separate so the builder stays small).
class Handler(_H):
    def do_GET(self):
        if self.path.startswith("/data"):
            body, ctype = _json.dumps(_status()).encode(), "application/json"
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
    _threading.Thread(target=_parse_loop, daemon=True).start()
    _threading.Thread(target=_poll_kaggle, daemon=True).start()
    _threading.Thread(target=_poll_servers, daemon=True).start()
    print("Kaggle-GPU training dashboard on http://localhost:%d" % PORT, flush=True)
    print("Kernel: %s | log: %s" % (KERNEL, LIVE_LOG), flush=True)
    print("Stream with: python kaggle/stream_logs.py %s" % KERNEL, flush=True)
    _S(("127.0.0.1", PORT), Handler).serve_forever()
