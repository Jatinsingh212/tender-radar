"""Inline captcha solver for serverless deploys (Vercel).

The local PC serves the fast 3-vote ensemble over HTTP (server.py on :8000).
A serverless function can't reach it, so the deployment bundles one int8
quantized specialist and solves in-process. Loaded lazily on first use so health checks stay fast.

Since 2026-11-29 (owner-approved, plan Phase 4 item 6, CML-4) that is models_quant/rescrnn_cppp_int8_noconv.onnx
(37 MB): the same Kaggle-trained weights with Conv kept in fp32 and only LSTM/MatMul/Gemm in int8. It gave the same
answers as fp32 on 120 CPPP images and takes about 0.1 s per image instead of 2 s (engineering/captcha_evaluation.md).
The previous file, rescrnn_cppp_int8.onnx, stays in the repository (not deployed) and is used if the new one is
missing.
"""
import os

_s = None
_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models_quant")
MODEL = next((p for p in (os.path.join(_DIR, "rescrnn_cppp_int8_noconv.onnx"), os.path.join(_DIR, "rescrnn_cppp_int8.onnx"))
              if os.path.exists(p)), os.path.join(_DIR, "rescrnn_cppp_int8_noconv.onnx"))


def available():
    return os.path.exists(MODEL)


def solve_png_scored(image_bytes):
    """Image bytes -> (predicted text, confidence), using the bundled int8 specialist. Transparency is composited on
    white first (captcha_image.load_captcha): a plain RGB conversion blacks out a transparent image (CPPP-11). The
    confidence is the product of the per-character confidences (plan Phase 4 item 7; CPPP-6)."""
    global _s
    if _s is None:
        from onnx_solver import OnnxSolver
        _s = OnnxSolver(MODEL)
    from captcha_image import load_captcha
    return _s.solve_scored([load_captcha(image_bytes)])[0]


def solve_png(image_bytes):
    """Image bytes -> predicted text (solve_png_scored without the confidence)."""
    return solve_png_scored(image_bytes)[0]
