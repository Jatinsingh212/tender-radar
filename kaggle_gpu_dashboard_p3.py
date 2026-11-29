# Part 3 of 4: threads + status view.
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
END_P3 = True
