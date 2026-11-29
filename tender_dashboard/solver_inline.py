"""Inline captcha solver for serverless deploys (Vercel).

The local PC serves the fast 3-vote ensemble over HTTP (server.py on :8000).
A serverless function can't reach it, so the deployment bundles one int8
quantized specialist (models_quant/rescrnn_cppp_int8.onnx, 11.7 MB - the same
Kaggle-trained weights, compressed) and solves in-process. Loaded lazily on
first use so health checks stay fast.
"""
import os

_s = None
MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models_quant", "rescrnn_cppp_int8.onnx")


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
