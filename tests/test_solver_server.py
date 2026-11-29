"""The CAPTCHA solver server (server.py) after Phase 4: /feedback needs the API key and a verdict and writes a
provenance sidecar; /recent is guarded; oversized images are refused. Models are not loaded (CAPTCHA_LAZY_LOAD)."""
import io
import json
import os
import sys

import pytest

from conftest import PROJECT

pytestmark = pytest.mark.skipif(not (PROJECT / "models" / "ensemble_fast.json").exists(),
                                reason="the solver's model files are not on this machine")


@pytest.fixture
def solver(monkeypatch, tmp_path):
    pytest.importorskip("fastapi")
    monkeypatch.setenv("CAPTCHA_LAZY_LOAD", "1")
    monkeypatch.setattr(sys, "path", sys.path + [str(PROJECT)])  # after tender_dashboard: its config.py is the same
    monkeypatch.delitem(sys.modules, "server", raising=False)
    import server
    from fastapi.testclient import TestClient
    monkeypatch.setattr(server, "FEEDBACK_DIR", str(tmp_path / "feedback"))
    monkeypatch.setattr(server, "_member_hashes", lambda mode: {"models/x.onnx": "abc"})
    monkeypatch.setattr(server, "run", lambda mode, imgs: ([{"text": "abc123", "confidence": 0.9, "accepted": True}], 1))
    return TestClient(server.app), server, tmp_path / "feedback"


def _png(size=(190, 45)):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", size, (255, 255, 255)).save(b, "PNG")
    return b.getvalue()


def test_feedback_is_off_without_an_api_key(solver, monkeypatch):
    c, server, folder = solver
    monkeypatch.setattr(server, "API_KEY", "")
    r = c.post("/feedback", files={"image": ("a.png", _png())},
               data={"text": "ABC123", "meta": json.dumps({"verdict": "portal_accepted"})})
    assert r.status_code == 403 and not folder.exists()


def test_feedback_needs_the_key_and_a_verdict(solver, monkeypatch):
    c, server, folder = solver
    monkeypatch.setattr(server, "API_KEY", "k" * 20)
    files = {"image": ("a.png", _png())}
    assert c.post("/feedback", files=files, data={"text": "abc123", "meta": "{}"}).status_code == 401
    h = {"X-API-Key": "k" * 20}
    assert c.post("/feedback", files=files, data={"text": "abc123"}, headers=h).status_code == 400
    bad = json.dumps({"verdict": "model_agreed"})  # agreement between models is never a label
    assert c.post("/feedback", files=files, data={"text": "abc123", "meta": bad}, headers=h).status_code == 400
    assert not folder.exists()


def test_feedback_writes_labels_with_provenance(solver, monkeypatch):
    c, server, folder = solver
    monkeypatch.setattr(server, "API_KEY", "k" * 20)
    h = {"X-API-Key": "k" * 20}
    meta = {"verdict": "portal_accepted", "source": "cppp", "mode": "cppp", "confidence": 0.93, "keyword": "study",
            "at": 1.0, "secret": "not copied"}
    r = c.post("/feedback", files={"image": ("a.png", _png())}, data={"text": "ABC123", "meta": json.dumps(meta)}, headers=h)
    assert r.status_code == 200 and r.json()["verdict"] == "portal_accepted"
    name = r.json()["saved"]
    side = json.loads((folder / (name[:-4] + ".json")).read_text(encoding="utf-8"))
    assert (folder / name).exists() and side["text"] == "abc123" and side["verdict"] == "portal_accepted"
    assert side["models"] == {"models/x.onnx": "abc"} and "secret" not in side
    meta["verdict"] = "portal_rejected"
    r = c.post("/feedback", files={"image": ("b.png", _png())}, data={"text": "zzz999", "meta": json.dumps(meta)}, headers=h)
    assert (folder / "rejected" / r.json()["saved"]).exists()  # negatives are kept apart


def test_recent_needs_the_key_and_huge_images_are_refused(solver, monkeypatch):
    c, server, _ = solver
    monkeypatch.setattr(server, "API_KEY", "k" * 20)
    assert c.get("/recent").status_code == 401 and c.get("/recent", headers={"X-API-Key": "k" * 20}).status_code == 200
    h = {"X-API-Key": "k" * 20}
    r = c.post("/solve?mode=cppp", files={"image": ("big.png", _png((2001, 2001)))}, headers=h)
    assert r.status_code == 413
    r = c.post("/solve?mode=cppp", files={"image": ("ok.png", _png())}, headers=h)
    assert r.status_code == 200 and r.json()["text"] == "abc123"
    assert c.get("/health").status_code == 200  # still public: it says which modes exist, nothing else
