"""Export the CTC models (CRNN / ResCRNN) to ONNX for faster CPU inference without PyTorch.

    python export_onnx.py                # every CTC model in models/ -> models/<name>.onnx
Input: float32 [batch, 1, 64, 192], grayscale scaled to 0..1.  Output: [batch, 48, 37] logits
(index 0 = CTC blank, then config.CHARSET).  PARSeq is not exported (autoregressive decoder).
"""
import glob
import os
import time

import numpy as np
import torch

from config import CHARSET, IMG_HEIGHT, IMG_WIDTH
from model import build_model, greedy_decode, load_image

ROOT = os.path.dirname(os.path.abspath(__file__))


def export(pt_path):
    ckpt = torch.load(pt_path, map_location="cpu")
    if ckpt.get("arch") == "parseq":
        return None
    model = build_model(ckpt.get("arch", "crnn"), ckpt.get("hidden", 128))
    model.load_state_dict(ckpt["state_dict"])
    model.eval()
    out = os.path.splitext(pt_path)[0] + ".onnx"
    dummy = torch.zeros(1, 1, IMG_HEIGHT, IMG_WIDTH)
    torch.onnx.export(model, dummy, out, input_names=["image"], output_names=["logits"],
                      dynamic_axes={"image": {0: "batch"}, "logits": {0: "batch"}}, opset_version=17, dynamo=False)
    return model, out


def check(model, onnx_path, n=200):
    import onnxruntime as ort
    files = sorted(glob.glob(os.path.join(ROOT, "data", "test_hard", "*.png")))[:n]
    x = torch.stack([load_image(f) for f in files])
    sess = ort.InferenceSession(onnx_path, providers=["CPUExecutionProvider"])
    t = time.time()
    with torch.no_grad():
        ref = model(x)
    t_pt = time.time() - t
    t = time.time()
    got = sess.run(None, {"image": x.numpy()})[0]
    t_ort = time.time() - t
    same = sum(a == b for a, b in zip(greedy_decode(ref), greedy_decode(torch.from_numpy(got))))
    return same, len(files), float(np.abs(ref.numpy() - got).max()), t_pt, t_ort


if __name__ == "__main__":
    assert len(CHARSET) == 36
    for pt in sorted(glob.glob(os.path.join(ROOT, "models", "*.pt"))):
        r = export(pt)
        if r is None:
            print(f"{os.path.basename(pt):18s} skipped (PARSeq)")
            continue
        model, onnx_path = r
        same, n, diff, t_pt, t_ort = check(model, onnx_path)
        print(f"{os.path.basename(onnx_path):18s} {os.path.getsize(onnx_path) / 1e6:5.1f} MB  identical answers {same}/{n}  "
              f"max logit diff {diff:.1e}  PyTorch {t_pt:.2f}s vs ONNX {t_ort:.2f}s for {n} images")
