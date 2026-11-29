# Part 4a of 8: HTTP status payload + handler + CSS head.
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
END_P4 = True
