"""Phase 4 (CAPTCHA integration quality, offline part): answers that cannot be right are not submitted, labels carry
their provenance and need the solver's key, the feedback manifest, the evaluation tool and the quantisation
experiment's safety rules."""
import json
import sys
import types

import pytest

import captcha_image as C
import fetch_stategep as G
import outcomes as O
import tenders as T
from conftest import FIX, PROJECT, read_fixture


# ------------------------------------------------------------------ the answer check (item 7)
@pytest.mark.parametrize("text,conf,min_conf,problem", [
    ("ABC12Z", 0.9, 0.0, ""), ("abc12z", None, 0.0, ""), ("", 0.9, 0.0, "no answer"),
    ("KPBZP", 0.89, 0.0, "5 characters, expected 6"), ("ABC 2Z", 0.9, 0.0, "characters a CAPTCHA does not use"),
    ("ABC12Z", 0.5, 0.7, "confidence 0.50 is below 0.70"), ("ABC12Z", 0.75, 0.7, ""), ("ABCDÉ1", 0.9, 0.0,
                                                                                         "characters a CAPTCHA does not use"),
])
def test_answer_problem(text, conf, min_conf, problem):
    assert C.answer_problem(text, 6, conf, min_conf) == problem


# ------------------------------------------------------------------ CPPP
class FakeResp:
    def __init__(self, status=200, text="", data=None):
        self.status_code, self.text, self.content, self._data = status, text, text.encode(), data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise T.requests.HTTPError(f"HTTP {self.status_code}", response=self)

    def json(self):
        return self._data


FORM = ("<form><input name=form_build_id value=F1><input name=captcha_sid value=S1><input name=captcha_token value=T1>"
        "<img src='/cppp/image-captcha-generate/1/2'></form>")


@pytest.fixture
def cppp(monkeypatch):
    state = {"answers": [("kpbzp", 0.99), ("abc12z", 0.9)], "posts": [], "labels": [], "page": "<div>No Records Found</div>"}

    class Session:
        verify = True

        def get(self, url, **k):
            return FakeResp(200, FORM)

        def post(self, url, data=None, **k):
            state["posts"].append(data["captcha_response"])
            return FakeResp(200, state["page"])

    def post(url, **k):
        if url.endswith("/feedback"):
            state["labels"].append((k["data"]["text"], json.loads(k["data"]["meta"]), k["headers"]))
            return FakeResp(200, "", {})
        text, conf = state["answers"].pop(0) if state["answers"] else ("abc12z", 0.9)
        return FakeResp(200, "", {"text": text, "confidence": conf})
    monkeypatch.setattr(T.requests, "Session", Session)
    monkeypatch.setattr(T.requests, "post", post)
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    monkeypatch.delenv("CAPTCHA_API_KEY", raising=False)
    monkeypatch.setattr(T, "HERE", str(PROJECT / "tests"))  # no config.local.toml there: no key from a file
    return state


def test_cppp_wrong_length_answer_is_not_submitted(cppp):
    assert T.fetch_cppp(lambda m, f: None, {"cppp": {"keywords": ["study"]}}) == []
    assert cppp["posts"] == ["ABC12Z"]  # the 5-character answer never reached the portal
    assert cppp["labels"] == []  # no key: no label is sent


def test_cppp_low_confidence_gate_when_configured(cppp):
    cppp["answers"] = [("abc12z", 0.4)] * 8
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_cppp(lambda m, f: None, {"cppp": {"keywords": ["study"], "min_confidence": 0.7}})
    assert (e.value.outcome, e.value.reason) == ("CAPTCHA_UNAVAILABLE", "low_confidence") and cppp["posts"] == []
    assert "below 0.70" in str(e.value)


def test_cppp_labels_carry_provenance_with_the_key(cppp, monkeypatch):
    monkeypatch.setenv("CAPTCHA_API_KEY", "solver-key-for-tests")
    cppp["answers"] = [("abc12z", 0.93)]
    cppp["page"] = "<div>No Records Found</div>"
    T.fetch_cppp(lambda m, f: None, {"cppp": {"keywords": ["study"]}})
    (text, meta, headers), = cppp["labels"]
    assert text == "ABC12Z" and headers == {"X-API-Key": "solver-key-for-tests"}
    assert meta["verdict"] == "portal_accepted" and meta["source"] == "cppp" and meta["confidence"] == 0.93
    assert meta["keyword"] == "study" and meta["mode"] == "cppp"


def test_cppp_rejected_answer_is_a_negative_label(cppp, monkeypatch):
    monkeypatch.setenv("CAPTCHA_API_KEY", "solver-key-for-tests")
    cppp["page"] = "The answer you entered for the CAPTCHA was not correct."
    with pytest.raises(O.OutcomeError):
        T.fetch_cppp(lambda m, f: None, {"cppp": {"keywords": ["study"], "max_retries": 2}})
    assert [m["verdict"] for _, m, _ in cppp["labels"]] == ["portal_rejected"]  # the 5-char answer was not sent


def test_captcha_api_key_order(monkeypatch, tmp_path):
    monkeypatch.setattr(T, "HERE", str(tmp_path))
    monkeypatch.delenv("CAPTCHA_API_KEY", raising=False)
    assert T.captcha_api_key({}) == "" and T.captcha_api_headers({}) == {}
    assert T.captcha_api_key({"captcha": {"api_key": "from-config"}}) == "from-config"
    (tmp_path / "config.local.toml").write_text('[captcha]\napi_key = "from-local"\n', encoding="utf-8")
    assert T.captcha_api_key({"captcha": {"api_key": "from-config"}}) == "from-local"
    monkeypatch.setenv("CAPTCHA_API_KEY", "from-env")
    assert T.captcha_api_headers({}) == {"X-API-Key": "from-env"}


# ------------------------------------------------------------------ GeP
def test_gep_serverless_wrong_length_is_not_submitted(monkeypatch):
    posts = []

    class S:
        headers = {}

        def get(self, url, **k):
            return types.SimpleNamespace(text=read_fixture("stategep_probe.html"))

        def post(self, url, data=None, **k):
            posts.append(data["captchaText"])
            return types.SimpleNamespace(text=read_fixture("stategep_listing.html"))
    mod = types.ModuleType("curl_cffi")
    mod.requests = types.SimpleNamespace(Session=lambda **k: S())
    monkeypatch.setitem(sys.modules, "curl_cffi", mod)
    monkeypatch.setattr(G, "_inline_gep_solver", lambda: object())
    answers = iter([("kpbzp", 0.89), ("vk2vu", 0.55), ("hyxhc6", 1.0)])
    monkeypatch.setattr(G, "_solve_inline", lambda png: next(answers))
    monkeypatch.setattr(G.time, "sleep", lambda s: None)
    visit = G._Visit()
    items = G.fetch_portal_serverless({"name": "TN GeP", "base": "https://tntenders.gov.in"}, visit=visit)
    assert posts == ["HYXHC6"] and len(items) == 10
    assert [f[1] for f in visit.fails] == ["low_confidence", "low_confidence"]


def test_gep_labels_need_the_server_and_its_key(monkeypatch):
    sent = []
    monkeypatch.setattr(G.requests, "post", lambda url, **k: sent.append((url, k)))
    monkeypatch.setattr(G, "_solver_modes", lambda url: [])
    G._GepSolver("http://127.0.0.1:8000").label(b"png", "ABC12Z", 0.9, "portal_accepted", "TN GeP")
    assert sent == []  # no key
    G._GepSolver("http://127.0.0.1:8000", "k" * 20).label(b"png", "ABC12Z", 0.9, "portal_accepted", "TN GeP")
    (url, k), = sent
    meta = json.loads(k["data"]["meta"])
    assert url.endswith("/feedback") and k["headers"] == {"X-API-Key": "k" * 20}
    assert (meta["source"], meta["portal"], meta["verdict"], meta["mode"]) == ("stategep", "TN GeP", "portal_accepted", "inline")


@pytest.mark.model
def test_inline_solvers_return_a_confidence():
    pytest.importorskip("onnxruntime")
    import solver_inline
    png = (FIX / "stategep" / "captchas" / "tn_cap3.png").read_bytes()
    text, conf = solver_inline.solve_png_scored(png)
    assert isinstance(text, str) and 0.0 <= conf <= 1.0 and solver_inline.solve_png(png) == text
    text, conf = G._solve_inline(png)
    assert isinstance(text, str) and 0.0 <= conf <= 1.0


# ------------------------------------------------------------------ tools (items 2, 3, 6)
def test_feedback_manifest_statuses(tmp_path):
    import feedback_manifest as FM
    (tmp_path / "abc123_1791458206580.png").write_bytes(b"png1")
    (tmp_path / "zzz999_1791458206581.png").write_bytes(b"png2")
    (tmp_path / "zzz999_1791458206581.json").write_text(json.dumps({"verdict": "portal_accepted", "source": "cppp"}))
    (tmp_path / "rejected").mkdir()
    (tmp_path / "rejected" / "bad111_1791458206582.png").write_bytes(b"png3")
    (tmp_path / "rejected" / "bad111_1791458206582.json").write_text(json.dumps({"verdict": "portal_rejected"}))
    e1 = FM.entry(str(tmp_path), "abc123_1791458206580.png")
    e2 = FM.entry(str(tmp_path), "zzz999_1791458206581.png")
    e3 = FM.entry(str(tmp_path / "rejected"), "bad111_1791458206582.png", negative=True)
    assert (e1["status"], e1["label"], e1["sidecar"]) == ("unverified_self_label", "abc123", False)
    assert e2["status"] == "verified_portal_accepted" and e3["status"] == "verified_portal_rejected"


def test_committed_feedback_manifest_marks_every_old_label_unverified():
    doc = json.loads((PROJECT / "engineering" / "feedback_manifest.json").read_text(encoding="utf-8"))
    assert doc["counts"] == {"unverified_self_label": 210} and len(doc["files"]) == 210


def test_captcha_eval_metrics_and_labels(tmp_path):
    import captcha_eval as E
    from PIL import Image
    for name in ("abc123_1", "xyz789_2", "unlabelled"):
        Image.new("RGB", (190, 45), (255, 255, 255)).save(tmp_path / f"{name}.png")
    assert [l for _, l in E.load_set(str(tmp_path))] == ["abc123", "unlabelled", "xyz789"]
    (tmp_path / "labels.json").write_text(json.dumps({"abc123_1": "ABC123"}))
    assert [l for _, l in E.load_set(str(tmp_path))] == ["abc123"]  # only the images labels.json names

    class Model:
        def solve_scored(self, imgs):
            return [("abc12x", 0.9)]
    rep = E.evaluate(Model(), E.load_set(str(tmp_path)), threshold=0.8)
    assert rep["n"] == 1 and rep["exact"] == 0 and rep["cer"] == round(1 / 6, 4)
    assert rep["accept_rate"] == 1.0 and rep["accepted_wrong"] == 1
    assert E.cer("abc", "abc") == 0 and E.cer("", "abc") == 1


def test_quantize_experiment_quantises_a_copy_only(monkeypatch, tmp_path):
    import quantize_experiment as Q
    calls = []
    q = types.ModuleType("onnxruntime.quantization")
    q.QuantType = types.SimpleNamespace(QInt8="QInt8")
    q.quantize_dynamic = lambda src, dst, **k: calls.append((src, dst, k["op_types_to_quantize"])) or open(dst, "wb").close()
    monkeypatch.setitem(sys.modules, "onnxruntime.quantization", q)
    monkeypatch.setattr(Q.shutil, "copyfile", lambda a, b: open(b, "wb").close())
    monkeypatch.setattr(Q, "images", lambda kind, limit: [])
    monkeypatch.setattr(Q, "run", lambda path, imgs: ([], 1.0))
    monkeypatch.setattr(Q.os.path, "getsize", lambda p: 1)
    Q.main(["--out", str(tmp_path / "exp")])
    for src, dst, ops in calls:
        assert src.startswith(str(tmp_path / "exp")) and dst.startswith(str(tmp_path / "exp"))  # never models/
        assert "Conv" not in ops


# ------------------------------------------------------------------ the faster models (owner-approved 2026-11-29)
def test_inline_solvers_use_the_faster_models():
    import solver_inline
    assert solver_inline.MODEL.endswith("rescrnn_cppp_int8_noconv.onnx")
    assert G.GEP_MODEL.endswith("rescrnn_gep_int8_noconv.onnx")
    vercelignore = (PROJECT / "tender_dashboard" / ".vercelignore").read_text(encoding="utf-8").split()
    assert "models_quant/rescrnn_cppp_int8.onnx" in vercelignore and "models_quant/rescrnn_cppp_int8_noconv.onnx" not in vercelignore


@pytest.mark.model
@pytest.mark.parametrize("kind", ["cppp", "gep"])
def test_faster_models_give_the_same_answers(kind):
    """Parity with the previous all-int8 model on the real NIC images in the fixtures (plan Phase 4 item 6)."""
    pytest.importorskip("onnxruntime")
    from onnx_solver import OnnxSolver
    q = PROJECT / "tender_dashboard" / "models_quant"
    pngs = [p.read_bytes() for p in sorted((FIX / "stategep" / "captchas").glob("*.png"))]
    pngs += [G._parse_captcha_png(read_fixture(n)) for n in ("stategep_listing.html", "stategep_probe.html",
                                                              "stategep_results.html", "manual_result.html")]
    imgs = [C.load_captcha(b) for b in pngs]
    new = OnnxSolver(str(q / f"rescrnn_{kind}_int8_noconv.onnx"), threads=1).solve(imgs)
    old = OnnxSolver(str(q / f"rescrnn_{kind}_int8.onnx"), threads=1).solve(imgs)
    assert new == old
