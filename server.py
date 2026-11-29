"""HTTP API for the text-CAPTCHA solver, for use from a frontend.

    pip install -r requirements.txt
    uvicorn server:app --host 0.0.0.0 --port 8000

Endpoints
    GET  /health                                   -> {"status": "ok", "modes": {...}}
    POST /solve?mode=best|fast|cppp  form field "image"  -> {"text", "confidence", "accepted", "mode", "ms"}
    POST /solve/batch?mode=...   form field "images" -> {"results": [{"file", "text", "confidence", "accepted"}], "ms"}
    POST /feedback   form fields "image", "text", "meta" (JSON with a "verdict")
                                                   -> saves a labelled CAPTCHA with its provenance (needs API_KEY)
    GET  /metrics, /recent                         -> request counts and recent solves (need the key when it is set)

"accepted" is false when confidence is below the mode's calibrated threshold: treat such answers as
unsure (ask the user, or fetch a new CAPTCHA) instead of trusting them.

Environment variables
    CAPTCHA_MODEL       "best" mode model (default models/ensemble.json)
    CAPTCHA_FAST_MODEL  "fast" mode model (default models/ensemble_fast.json: lean 3-model ONNX ensemble)
    CAPTCHA_CPPP_MODEL  "cppp" mode model (default models/ensemble_cppp.json: single CPPP-fine-tuned ONNX
                        model; the general ensemble outvotes it on cppp-style CAPTCHAs, so CPPP scraping
                        must use this mode)
    API_KEY             if set, every request must send header  X-API-Key: <key>. /feedback works only when it is set,
                        so no label is written by an unknown caller (SEC-12, CML-6). The Tender Radar clients send
                        CAPTCHA_API_KEY (or [captcha] api_key in config.local.toml) as this header.
    CAPTCHA_FEEDBACK_DIR  where labelled CAPTCHAs go (default feedback/; rejected answers in its rejected/ folder)
    CAPTCHA_LAZY_LOAD   "1": load models on first use instead of at startup (tests, quick checks)
    RATE_LIMIT          requests per minute per client IP (default 120, 0 = off)
    CORS_ORIGINS        comma-separated origins allowed to call the API (default "*")
"""
import base64
import io
import json
import os
import re
import threading
import time
from collections import defaultdict, deque

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from PIL import Image, UnidentifiedImageError

from config import CHARSET
from predict import load_model, solve_scored

ROOT = os.path.dirname(os.path.abspath(__file__))
MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 4_000_000  # a CAPTCHA is a few thousand pixels; anything near this is a decompression bomb (SEC-12)
MAX_BATCH = 64
FEEDBACK_DIR = os.environ.get("CAPTCHA_FEEDBACK_DIR", "feedback")
VERDICTS = {"portal_accepted", "portal_rejected", "human_label"}  # model agreement is never a verdict (plan 4A.2)
API_KEY = os.environ.get("API_KEY", "")
RATE_LIMIT = int(os.environ.get("RATE_LIMIT", "120"))


def _path(p):
    return p if os.path.isabs(p) else os.path.join(ROOT, p)


def _fast_default():
    # lean 3-model ONNX ensemble (crnn_v3 + rescrnn_v10 + rescrnn_v11): ~1.8x faster than "best", no PyTorch models
    for p in ("models/ensemble_fast.json", "models/rescrnn_v10.onnx", "models/rescrnn_v10.pt"):
        if os.path.exists(_path(p)):
            return p


MODE_PATHS = {m: p for m, p in (("best", os.environ.get("CAPTCHA_MODEL", "models/ensemble.json")),
                                ("fast", os.environ.get("CAPTCHA_FAST_MODEL", _fast_default())),
                                ("cppp", os.environ.get("CAPTCHA_CPPP_MODEL", "models/ensemble_cppp.json")),
                                ("stategep", os.environ.get("CAPTCHA_STATEGEP_MODEL",
                                                            "models/ensemble_gep.json"
                                                            if os.path.exists(_path("models/ensemble_gep.json")) else None)))
              if p and os.path.exists(_path(p))}  # the lean package ships only "fast"
# stategep has no specialist model yet: alias it to the general fast ensemble so
# NIC-GeP workers (fetch_stategep.py) get a working ?mode=stategep endpoint today.
# When models/ensemble_gep.json is trained, it is picked up automatically above.
if "stategep" not in MODE_PATHS and "fast" in MODE_PATHS:
    MODE_PATHS["stategep"] = MODE_PATHS["fast"]
if not MODE_PATHS:
    raise SystemExit("no model found: expected models/ensemble.json and/or models/ensemble_fast.json")
DEFAULT_MODE = "best" if "best" in MODE_PATHS else "fast"
try:  # thresholds chosen by calibrate.py so that accepted answers hit a target accuracy
    THRESHOLDS = json.load(open(_path("models/thresholds.json")))
except (OSError, ValueError):
    THRESHOLDS = {}
# fail-closed defaults: never accept everything when thresholds.json is missing.
# (server previously defaulted to 0.0 -> accepted every guess.)
for _m, _dflt in (("best", 0.788), ("fast", 0.882), ("cppp", 0.715), ("stategep", 0.80)):
    THRESHOLDS.setdefault(_m, _dflt)

app = FastAPI(title="Text CAPTCHA solver", version="2.0")
app.add_middleware(CORSMiddleware, allow_origins=os.environ.get("CORS_ORIGINS", "http://localhost:8090,http://127.0.0.1:8090").split(","),
                   allow_methods=["GET", "POST"], allow_headers=["*"])

models, model_lock, infer_lock = {}, threading.Lock(), threading.Lock()
hits = defaultdict(deque)
stats = defaultdict(lambda: {"requests": 0, "images": 0, "accepted": 0, "ms_total": 0.0})
errors = {"count": 0}
RECENT = deque(maxlen=12)  # rolling strip of recent solves for the live dashboard
RECENT_LOCK = threading.Lock()


def record_recent(imgs, outs, mode):
    """Keep a small thumbnail + answer for each solved captcha (best effort)."""
    try:
        now = time.time()
        items = []
        for img, o in zip(imgs, outs):
            buf = io.BytesIO()
            th = img.copy()
            th.thumbnail((200, 100))
            th.save(buf, "JPEG", quality=70)
            items.append({"ts": now, "mode": mode, "text": o["text"],
                          "confidence": o["confidence"], "accepted": o["accepted"],
                          "image": base64.b64encode(buf.getvalue()).decode()})
        with RECENT_LOCK:
            RECENT.extendleft(reversed(items))
    except Exception:
        pass


def get_model(mode):
    mode = mode or DEFAULT_MODE
    if mode not in MODE_PATHS:
        raise HTTPException(400, f"mode '{mode}' is not available here; available: {sorted(MODE_PATHS)}")
    with model_lock:  # load each mode once, on first use
        if mode not in models:
            models[mode] = load_model(_path(MODE_PATHS[mode]))
        return models[mode]


if os.environ.get("CAPTCHA_LAZY_LOAD") != "1":
    get_model(DEFAULT_MODE)  # load the default mode at startup
if not API_KEY:
    print("captcha solver: API_KEY is not set: /solve is open to anyone who can reach this port and /feedback is off;"
          " bind to 127.0.0.1 only")


def guard(request: Request):
    if API_KEY and request.headers.get("x-api-key") != API_KEY:
        raise HTTPException(401, "missing or wrong X-API-Key")
    if RATE_LIMIT:
        q, now = hits[request.client.host if request.client else "?"], time.time()
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= RATE_LIMIT:
            raise HTTPException(429, f"rate limit: {RATE_LIMIT} requests per minute")
        q.append(now)


async def read_image(upload: UploadFile) -> Image.Image:
    data = await upload.read()
    if not data:
        raise HTTPException(400, f"{upload.filename}: empty file")
    if len(data) > MAX_BYTES:
        raise HTTPException(413, f"{upload.filename}: larger than {MAX_BYTES // (1024 * 1024)} MB")
    try:
        img = Image.open(io.BytesIO(data))
        if img.size[0] * img.size[1] > MAX_PIXELS:  # checked from the header, before the pixels are decoded
            raise HTTPException(413, f"{upload.filename}: more than {MAX_PIXELS} pixels")
        img.load()
        if img.mode == "RGBA":  # transparent captcha PNGs: composite on white or glyphs vanish
            img = Image.alpha_composite(Image.new("RGBA", img.size, (255, 255, 255, 255)), img)
        return img.convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        errors["count"] += 1
        raise HTTPException(400, f"{upload.filename}: not a readable image")


def run(mode, imgs):
    t0 = time.time()
    with infer_lock:  # one inference at a time keeps memory predictable
        res = solve_scored(get_model(mode), imgs)
    ms = (time.time() - t0) * 1000
    thr = THRESHOLDS.get(mode, 0.0)
    out = [{"text": t, "confidence": round(c, 4), "accepted": bool(t) and c >= thr} for t, c in res]
    s = stats[mode]
    s["requests"] += 1
    s["images"] += len(out)
    s["accepted"] += sum(o["accepted"] for o in out)
    s["ms_total"] += ms
    record_recent(imgs, out, mode)
    return out, round(ms)


@app.get("/health")
def health():
    return {"status": "ok", "default_mode": DEFAULT_MODE, "modes": MODE_PATHS, "thresholds": THRESHOLDS, "loaded": sorted(models)}


@app.get("/recent", dependencies=[Depends(guard)])
def recent():
    """Rolling strip of the last solves (thumbnail + answer) for the live dashboard."""
    with RECENT_LOCK:
        return {"recent": sorted(RECENT, key=lambda r: -r["ts"])}


@app.post("/solve", dependencies=[Depends(guard)])
async def solve_one(image: UploadFile = File(...), mode: str = Query(None, pattern="^(best|fast|cppp|stategep)$")):
    mode = mode or DEFAULT_MODE
    if mode == "stategep" and mode not in models and mode not in MODE_PATHS:
        mode = DEFAULT_MODE
    out, ms = run(mode, [await read_image(image)])
    return {**out[0], "mode": mode, "ms": ms}


@app.post("/solve/batch", dependencies=[Depends(guard)])
async def solve_batch(images: list[UploadFile] = File(...), mode: str = Query(None, pattern="^(best|fast|cppp|stategep)$")):
    if len(images) > MAX_BATCH:
        raise HTTPException(413, f"at most {MAX_BATCH} images per request")
    mode = mode or DEFAULT_MODE
    imgs = [await read_image(u) for u in images]
    out, ms = run(mode, imgs)
    return {"results": [{"file": u.filename, **o} for u, o in zip(images, out)], "mode": mode, "ms": ms}


_HASHES = {}


def _member_hashes(mode):
    """sha256 (first 16 hex) of the files a mode's model uses, computed once per process, for label provenance."""
    if mode not in _HASHES:
        import hashlib
        out = {}
        path = MODE_PATHS.get(mode)
        files = [path] if path else []
        if path and path.endswith(".json"):
            try:
                files += json.load(open(_path(path))).get("members", [])
            except (OSError, ValueError):
                pass
        for f in files:
            try:
                with open(_path(f), "rb") as fh:
                    out[f] = hashlib.sha256(fh.read()).hexdigest()[:16]
            except OSError:
                out[f] = "missing"
        _HASHES[mode] = out
    return _HASHES[mode]


@app.post("/feedback", dependencies=[Depends(guard)])
async def feedback(image: UploadFile = File(...), text: str = Form(...), meta: str = Form("")):
    """Save a CAPTCHA with the answer a portal (or a person) judged, and a JSON sidecar with its provenance.

    Needs API_KEY (SEC-12). meta must carry a verdict: "portal_accepted" (the portal showed a results page),
    "portal_rejected" (kept as a negative example, in rejected/) or "human_label". The solver's own answer is never a
    label by itself (CML-6, plan Phase 4 item 2)."""
    if not API_KEY:
        raise HTTPException(403, "feedback is off: set API_KEY on the solver, and the same key in the clients")
    # portals render uppercase; the model charset is lowercase (case-insensitive).
    # Accept either case and normalise, so CPPP/GeP workers can POST .upper() text.
    text = text.strip().lower()
    if not re.fullmatch(f"[{re.escape(CHARSET)}]{{1,12}}", text):
        raise HTTPException(400, f"text must be 1-12 characters from: {CHARSET} (case-insensitive)")
    try:
        info = json.loads(meta) if meta and len(meta) <= 4096 else None
    except ValueError:
        info = None
    if not isinstance(info, dict) or info.get("verdict") not in VERDICTS:
        raise HTTPException(400, f"meta must be JSON (at most 4 KB) with a verdict: {sorted(VERDICTS)}")
    img = await read_image(image)
    folder = _path(FEEDBACK_DIR)
    if info["verdict"] == "portal_rejected":
        folder = os.path.join(folder, "rejected")
    os.makedirs(folder, exist_ok=True)
    name = f"{text}_{int(time.time() * 1000)}.png"
    img.save(os.path.join(folder, name))
    mode = str(info.get("mode") or "")
    sidecar = {k: info[k] for k in ("source", "portal", "keyword", "verdict", "mode", "confidence", "at") if k in info}
    sidecar.update(text=text, saved_at=time.time(), models=_member_hashes(mode) if mode in MODE_PATHS else {})
    with open(os.path.join(folder, name[:-4] + ".json"), "w", encoding="utf-8") as f:
        json.dump(sidecar, f, indent=1)
    return {"saved": name, "verdict": info["verdict"]}


@app.get("/metrics", dependencies=[Depends(guard)])
def metrics():
    return {"bad_images": errors["count"], "modes": {
        m: {**s, "avg_ms": round(s["ms_total"] / s["images"], 1) if s["images"] else None,
            "accept_rate": round(s["accepted"] / s["images"], 4) if s["images"] else None}
        for m, s in stats.items()}}
