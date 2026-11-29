"""Live dashboard for improve.py:  python improve_dashboard.py  ->  http://localhost:8767"""
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
PROGRESS = os.path.join(ROOT, "improve_progress.json")
PORT = 8767
BOOT = time.time()

PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Ensemble Improvement</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700&family=JetBrains+Mono:wght@500;700&display=swap" rel="stylesheet">
<style>
:root{--bg:#0a0c10;--bg2:#0f131a;--card:#131821;--card2:#171d28;--line:#222a37;--text:#e8ecf2;--muted:#8792a5;
--accent:#6d8cff;--accent2:#9b6dff;--good:#34d399;--warn:#fbbf24;--bad:#f87171;--track:#1d2430}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(1100px 560px at 10% -10%,#1b2340 0%,transparent 60%),var(--bg);
color:var(--text);font:15px/1.5 Inter,system-ui,Segoe UI,sans-serif;min-height:100vh}
main{max-width:1080px;margin:0 auto;padding:26px 16px 48px}.mono{font-family:"JetBrains Mono",Consolas,monospace;font-variant-numeric:tabular-nums}
header{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:18px}
h1{font-size:22px;margin:0}.sub{color:var(--muted);font-size:13px}
.pill{display:inline-flex;align-items:center;gap:7px;padding:5px 12px;border-radius:99px;font-size:12px;font-weight:600;border:1px solid var(--line);background:var(--card)}
.dot{width:8px;height:8px;border-radius:50%;background:var(--good);animation:p 1.6s infinite}.pill.ok .dot{animation:none}.pill.stale .dot{background:var(--warn)}
@keyframes p{0%{box-shadow:0 0 0 0 rgba(52,211,153,.5)}70%{box-shadow:0 0 0 9px rgba(52,211,153,0)}100%{box-shadow:0 0 0 0 rgba(52,211,153,0)}}
.card{background:linear-gradient(180deg,var(--card2),var(--card));border:1px solid var(--line);border-radius:16px;padding:20px;margin-bottom:16px}
.k{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.08em}.big{font-size:28px;font-weight:700}.big small{font-size:16px;color:var(--muted)}
.row{display:flex;justify-content:space-between;align-items:flex-end;gap:12px;flex-wrap:wrap;margin-bottom:10px}
.track{height:10px;background:var(--track);border-radius:99px;overflow:hidden}.track.big{height:22px}
.fill{height:100%;background:linear-gradient(90deg,var(--accent),var(--accent2));border-radius:inherit;transition:width .4s}.fill.done{background:var(--good)}
.facts{display:flex;gap:8px 24px;flex-wrap:wrap;color:var(--muted);font-size:13px;margin-top:12px}.facts b{color:var(--text)}
.grid{display:grid;grid-template-columns:150px repeat(5,1fr);gap:6px;align-items:center;font-size:12.5px}
.grid .h{color:var(--muted);font-size:11.5px;text-transform:uppercase;letter-spacing:.05em}
.cell{height:30px;border-radius:7px;background:var(--track);position:relative;overflow:hidden}
.cell .f{position:absolute;inset:0 auto 0 0;background:linear-gradient(90deg,var(--accent),var(--accent2))}
.cell.done .f{background:rgba(52,211,153,.35)}.cell span{position:relative;display:flex;height:100%;align-items:center;justify-content:center;font:600 11.5px "JetBrains Mono",monospace}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{padding:7px 8px;border-bottom:1px solid var(--line);text-align:right}
th:first-child,td:first-child{text-align:left}th{color:var(--muted);font-size:12px;font-weight:600}
tr.baseline td{background:rgba(109,140,255,.08)}tr.best td{background:rgba(52,211,153,.12);font-weight:700}tr.oracle td{color:var(--muted);font-style:italic}
.delta{font-size:11px;margin-left:6px}.up{color:var(--good)}.down{color:var(--bad)}
.feed{font:12.5px/1.7 "JetBrains Mono",monospace;color:var(--muted);max-height:220px;overflow:auto}.feed div:last-child{color:var(--good)}
@media(max-width:720px){.grid{grid-template-columns:110px repeat(5,1fr)}}
</style></head><body><main>
<header><div><h1>Ensemble improvement experiments</h1><div class="sub">test-time augmentation + differential evolution · local CPU</div></div>
<span class="pill" id="pill"><span class="dot"></span><span id="pillT">connecting…</span></span></header>
<section class="card"><div class="row"><div><div class="k">Now</div><div class="big" id="now">–</div></div>
<div style="text-align:right"><div class="k" id="pctL">overall</div><div class="big mono" id="pct">–</div></div></div>
<div class="track big"><div class="fill" id="bar" style="width:0"></div></div><div class="facts" id="facts"></div></section>
<section class="card"><div class="row"><div class="k">Predictions: model × view</div><div class="sub" id="gridHint"></div></div><div class="grid" id="grid"></div></section>
<section class="card" id="deCard" style="display:none"><div class="row"><div><div class="k">Differential evolution</div><div class="big" id="deName" style="font-size:18px">–</div></div>
<div style="text-align:right"><div class="k">best on tune half</div><div class="big mono" id="deBest">–</div></div></div>
<div class="track"><div class="fill" id="deBar" style="width:0"></div></div><div class="facts" id="deFacts"></div></section>
<section class="card" id="resCard" style="display:none"><div class="row"><div class="k">Results on the untouched final half</div><div class="sub">deltas vs the deployed ensemble</div></div>
<table><thead id="resH"></thead><tbody id="resB"></tbody></table><div class="facts" id="wts"></div></section>
<section class="card"><div class="k" style="margin-bottom:8px">Activity</div><div class="feed" id="feed"></div></section>
</main><script>
const $=id=>document.getElementById(id),ms=s=>{s=Math.max(0,Math.round(s));return s>=3600?`${Math.floor(s/3600)}h ${Math.floor(s%3600/60)}m`:`${Math.floor(s/60)}m ${String(s%60).padStart(2,'0')}s`};
const pc=x=>(x*100).toFixed(2)+'%',clock=t=>new Date(t*1000).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit',second:'2-digit'});
let boot=null;
async function tick(){let r;try{r=await (await fetch('/status',{cache:'no-store'})).json()}catch(e){$('pillT').textContent='dashboard offline';return}
 if(boot===null)boot=r.boot;else if(r.boot!==boot){location.reload();return}
 const s=r.s||{},now=r.now,jobs=Object.values(s.jobs||{}),age=now-(s.updated||0);
 $('pillT').textContent=s.stage==='done'?'finished':(age<30?'running · live':`no update for ${ms(age)}`);$('pill').className='pill'+(s.stage==='done'?' ok':age<30?'':' stale');
 // overall: predictions 85%, analysis 15%
 const run=jobs.filter(j=>!(j.status==='done'&&!j.secs)),cachedN=jobs.length-run.length;  // cached passes = reused from earlier runs
 const tot=run.reduce((a,j)=>a+j.total,0)||1,done=run.reduce((a,j)=>a+j.done,0),pf=run.length?done/tot:1;
 const t0=Math.min(...run.map(j=>j.started||Infinity),s.de?s.de.t0:Infinity,(s.events||[]).length?s.events[s.events.length-1][0]:Infinity);
 const de=s.de,nRows=(s.rows||[]).length,af=s.stage==='done'?1:(s.stage==='analyzing'?Math.min(.1+(de?(de.name.includes('TTA')?.5:0)+.45*de.gen/de.gens:(nRows>9?.95:.05)),.99):0);
 const overall=s.stage==='done'?1:.85*pf+.15*af;$('pct').textContent=(overall*100).toFixed(1)+'%';$('bar').style.width=(overall*100)+'%';$('bar').className='fill'+(s.stage==='done'?' done':'');
 const cur=s.current&&s.jobs[s.current];let facts=[];
 if(s.stage==='predicting'&&cur){const el=now-cur.started,rate=cur.done/Math.max(el,1),left=(cur.total-cur.done)/Math.max(rate,1e-6);
  const doneJobs=jobs.filter(j=>j.status==='done'&&j.secs),avgImg=doneJobs.length?doneJobs.reduce((a,j)=>a+j.secs/j.total,0)/doneJobs.length:1/Math.max(rate,1e-6);
  const remaining=jobs.filter(j=>j.status!=='done').reduce((a,j)=>a+(j.total-j.done),0)*avgImg;
  $('now').innerHTML=`Predicting <small>${cur.model} · ${cur.view}</small>`;
  facts=[`Images <b class="mono">${cur.done} / ${cur.total}</b>`,`Speed <b class="mono">${rate.toFixed(1)} img/s</b>`,`This pass left <b class="mono">${ms(left)}</b>`,
   `Passes done <b class="mono">${run.filter(j=>j.status==='done').length} / ${run.length}</b>${cachedN?` <span style="opacity:.7">(+${cachedN} reused)</span>`:''}`,`Predictions left ≈ <b class="mono">${ms(remaining)}</b>`,`Finish ≈ <b class="mono">${clock(now+remaining+240)}</b>`]}
 else if(s.stage==='analyzing'){$('now').innerHTML=de?`Tuning <small>${de.name}</small>`:'Scoring <small>combinations</small>'}
 else if(s.stage==='done'){$('now').innerHTML='Finished';facts=[`Total time <b class="mono">${ms((s.updated||now)-s.started)}</b>`]}
 else $('now').textContent='Starting…';
 if(isFinite(t0))facts.push(`Elapsed <b class="mono">${ms(now-t0)}</b>`);$('facts').innerHTML=facts.map(f=>`<span>${f}</span>`).join('');
 // grid
 const views=s.views||[],models=s.models||[];
 $('grid').style.gridTemplateColumns=`150px repeat(${Math.max(views.length,1)},minmax(80px,1fr))`;
 $('grid').innerHTML=`<div></div>`+views.map(v=>`<div class="h">${v}</div>`).join('')+models.map(m=>`<div class="mono">${m}</div>`+views.map(v=>{const j=(s.jobs||{})[m+'__'+v]||{done:0,total:1,status:'waiting'};
  const f=j.done/j.total;return `<div class="cell ${j.status}"><div class="f" style="width:${f*100}%"></div><span>${j.status==='done'?'✓ '+(j.secs?Math.round(j.secs)+'s':''):j.status==='running'?(f*100).toFixed(0)+'%':''}</span></div>`}).join('')).join('');
 $('gridHint').textContent=`${s.images||0} images per pass · ${jobs.filter(j=>j.status==='done').length}/${jobs.length} passes`;
 // DE
 if(de){$('deCard').style.display='';$('deName').textContent=de.name;$('deBest').textContent=pc(de.best);$('deBar').style.width=(de.gen/de.gens*100)+'%';
  const el=now-de.t0,left=de.gen?el/de.gen*(de.gens-de.gen):null;$('deFacts').innerHTML=`<span>Generation <b class="mono">${de.gen} / ${de.gens}</b></span><span>Population <b class="mono">30</b></span><span>Time left <b class="mono">${left!=null?ms(left):'–'}</b></span>`}
 else $('deCard').style.display='none';
 // results
 const rows=s.rows||[];if(rows.length){$('resCard').style.display='';const g=s.groups||[],base=rows.find(x=>x.kind==='baseline');
  const cand=rows.filter(x=>x.kind!=='oracle'),bestF=Math.max(...cand.map(x=>x.final));
  $('resH').innerHTML=`<tr><th>Method</th><th>Average</th>${g.map(x=>`<th>${x.replace(/_/g,' ')}</th>`).join('')}<th>Tune half</th></tr>`;
  const d=(v,b)=>b==null?'':`<span class="delta ${v>=b?'up':'down'}">${v>=b?'+':''}${((v-b)*100).toFixed(2)}</span>`;
  $('resB').innerHTML=rows.map(x=>`<tr class="${x.kind==='oracle'?'oracle':x.final===bestF&&x.kind!=='oracle'?'best':x.kind==='baseline'?'baseline':''}"><td>${x.name}</td>
   <td class="mono">${pc(x.final)}${x.kind!=='baseline'&&x.kind!=='oracle'&&base?d(x.final,base.final):''}</td>
   ${g.map(k=>{const [o,n]=x.groups[k];return `<td class="mono">${(o/n*100).toFixed(1)}%</td>`}).join('')}<td class="mono">${x.tune!=null?pc(x.tune):'–'}</td></tr>`).join('');
  if(s.tta_weights)$('wts').innerHTML='<span>Chosen weights: '+Object.entries(s.tta_weights).sort((a,b)=>b[1]-a[1]).map(([k,v])=>`<b class="mono">${k.replace('__',' · ')} ${v}</b>`).join(', ')+'</span>'}
 $('feed').innerHTML=(s.events||[]).map(([t,e])=>`<div>${clock(t)}  ${e}</div>`).join('');$('feed').scrollTop=1e9}
tick();setInterval(tick,1000);
</script></body></html>"""


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/status"):
            try:
                with open(PROGRESS, "rb") as f:  # read and close at once: Windows can't swap a file that is open
                    s = json.loads(f.read())
            except (OSError, ValueError):
                s = {}
            body, ct = json.dumps({"s": s, "now": time.time(), "boot": BOOT}).encode(), "application/json"
        elif self.path in ("/", "/index.html"):
            body, ct = PAGE.encode(), "text/html; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ct)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print(f"improvement dashboard on http://localhost:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
