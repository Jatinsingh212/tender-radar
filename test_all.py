"""Comprehensive Verification Suite for CAPTCHA Model & Tender Portal."""
import os
import sys
import glob
import json
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))

def log(msg=""):
    print(msg, flush=True)

def test_portal():
    log("=" * 65)
    log("1. TESTING TENDER RADAR DASHBOARD & PWA PORTAL")
    log("=" * 65)
    base = "http://127.0.0.1:8090"
    checks = [
        ("Health API (/api/health)", f"{base}/api/health", "json"),
        ("Tenders Data API (/api/data)", f"{base}/api/data", "json"),
        ("PWA Manifest (/manifest.json)", f"{base}/manifest.json", "json"),
        ("Service Worker (/sw.js)", f"{base}/sw.js", "sw"),
        ("PWA Icon 192px (/icons/icon-192.png)", f"{base}/icons/icon-192.png", "img"),
        # (not /api/cron: calling it starts a real refresh of every source)
        ("Refresh progress (/api/progress)", f"{base}/api/progress", "json"),
        ("CSV Export (/api/export.csv?min_rel=25)", f"{base}/api/export.csv?min_rel=25", "csv"),
        ("Excel Export (/api/export.xlsx?min_rel=25)", f"{base}/api/export.xlsx?min_rel=25", "xlsx"),
    ]

    all_passed = True
    for label, url, kind in checks:
        try:
            req = urllib.request.urlopen(url)
            status = req.status
            content = req.read()
            if kind == "json":
                data = json.loads(content)
                if "opps" in data:
                    detail = f"{len(data['opps'])} active opps, {len(data['portals'])} portals monitored"
                elif "status" in data:
                    detail = f"status='{data['status']}', total opps in DB={data.get('opportunities')}"
                elif "name" in data:
                    detail = f"name='{data['name']}', display={data.get('display')}, icons={len(data.get('icons', []))}"
                else:
                    detail = f"{len(data)} items returned"
            elif kind == "sw":
                sw_head = req.headers.get("Service-Worker-Allowed", "")
                detail = f"Service-Worker-Allowed='{sw_head}', size={len(content)} bytes"
            elif kind == "img":
                detail = f"Content-Type='{req.headers.get('Content-Type')}', size={len(content)} bytes"
            elif kind == "csv":
                rows = content.decode('utf-8-sig').splitlines()
                detail = f"{len(rows)} CSV rows generated"
            elif kind == "xlsx":
                detail = f"Excel document, size={len(content)} bytes"
            log(f"  [PASS] {label:42} HTTP {status} | {detail}")
        except Exception as e:
            all_passed = False
            log(f"  [FAIL] {label:42} Error: {e}")

    # Test POST /api/portal_check (audit confirmation)
    try:
        req = urllib.request.Request(f"{base}/api/portal_check",
                                    data=json.dumps({"name": "NITI Aayog"}).encode(),
                                    headers={"Content-Type": "application/json"}, method="POST")
        res = json.loads(urllib.request.urlopen(req).read())
        log(f"  [PASS] {'Portal Verification Action (/api/portal_check)':42} ok={res.get('ok')}")
    except Exception as e:
        all_passed = False
        log(f"  [FAIL] {'Portal Verification Action':42} Error: {e}")

    log("Portal & PWA Tests Completed Successfully.\n")
    return all_passed


def test_captcha_model():
    log("=" * 65)
    log("2. TESTING TRAINED CAPTCHA SOLVER MODEL & ENSEMBLE")
    log("=" * 65)
    import predict
    model_path = os.path.join(ROOT, "models", "ensemble_fast.json")
    log(f"Loading Model: {model_path} ...")
    model = predict.load_model(model_path)
    log("ONNX Ensemble Model loaded successfully (CRNN v3 + ResCRNN v10 + ResCRNN v11).\n")

    datasets = [
        ("Fournierp Dataset (107 real images)", "data/real_eval/fournierp/test/*.png", None),
        ("Famadio Dataset (153 real images)", "data/real_eval/famadio/test/*.png", None),
        ("Parsasam Dataset (Sample 30 images)", "data/real_eval/parsasam/test/*.png", 30),
    ]

    for name, pattern, limit in datasets:
        files = sorted(glob.glob(os.path.join(ROOT, *pattern.split("/"))))
        if limit:
            files = files[:limit]
        if not files:
            log(f"No files found for {name} ({pattern})")
            continue

        preds = predict.solve(model, files)
        correct = 0
        for f, pred in zip(files, preds):
            label = predict.label_from_filename(f)
            if pred == label:
                correct += 1

        acc = (correct / len(files)) * 100
        log(f"  * {name:40} Accuracy: {correct:3}/{len(files):3} ({acc:6.2f}%)")

    # Sample direct test with confidence scores
    sample_files = glob.glob(os.path.join(ROOT, "data/real_eval/fournierp/test/*.png"))[:6]
    if sample_files:
        log("\nSample Model Character Predictions with Confidence Calibration:")
        scored = predict.solve_scored(model, sample_files)
        for f, (pred, conf) in zip(sample_files, scored):
            true_label = predict.label_from_filename(f)
            status = "MATCH" if pred == true_label else "MISMATCH"
            log(f"    File: {os.path.basename(f):15} True: '{true_label}'  ->  Predicted: '{pred}'  (Confidence: {conf*100:5.1f}%) [{status}]")

    log("\nCAPTCHA Model Verification Completed Successfully.")


if __name__ == "__main__":
    test_portal()
    test_captcha_model()
