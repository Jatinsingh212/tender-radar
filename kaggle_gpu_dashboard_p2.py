# Part 2 of 4: parse helpers + background threads + status payload.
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
END_P2 = True
