"""Inline captcha solver for serverless deploys (Vercel).

The local PC serves the fast 3-vote ensemble over HTTP (server.py on :8000).
A serverless function can't reach it, so the deployment bundles one int8
quantized specialist (models_quant/rescrnn_cppp_int8.onnx, 11.7 MB - the same
Kaggle-trained weights, compressed) and solves in-process. Loaded lazily on
first use so health checks stay fast.
"""
import io
import os

_s = None
MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models_quant", "rescrnn_cppp_int8.onnx")


def available():
    return os.path.exists(MODEL)


def solve_png(image_bytes):
    """Image bytes -> predicted text, using the bundled int8 specialist."""
    global _s
    if _s is None:
        from onnx_solver import OnnxSolver
        _s = OnnxSolver(MODEL)
    from PIL import Image
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    return _s.solve([img])[0]
