"""Run an exported CTC model (models/*.onnx) with onnxruntime: no PyTorch needed, faster on CPU."""
import numpy as np
from PIL import Image

from config import BLANK, IDX_TO_CHAR, IMG_HEIGHT, IMG_WIDTH


def _prep(img):
    img = img if isinstance(img, Image.Image) else Image.open(img)
    try:
        img.load()  # force pixel read: compositing a lazily-opened RGBA loses the glyphs
    except Exception:
        pass
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in getattr(img, "info", {})):
        try:
            rgba = img.convert("RGBA")  # transparent captcha PNGs: composite on white or glyphs vanish
            img = Image.alpha_composite(Image.new("RGBA", rgba.size, (255, 255, 255, 255)), rgba)
        except Exception:
            pass
    img = img.convert("L").resize((IMG_WIDTH, IMG_HEIGHT), Image.BILINEAR)
    return np.asarray(img, dtype=np.float32)[None] / 255.0  # 1, H, W


class OnnxSolver:
    is_onnx = True

    def __init__(self, path, threads=0):
        import onnxruntime as ort
        opts = ort.SessionOptions()
        if threads:
            opts.intra_op_num_threads = threads
        self.sess = ort.InferenceSession(path, opts, providers=["CPUExecutionProvider"])

    def solve_scored(self, images):
        return [(t, float(np.prod(c)) if t else 0.0) for t, c in self.predict_chars(images)]

    def predict_chars(self, images):
        """[(text, [confidence per character])] - the format the ensemble votes with."""
        out = []
        for i in range(0, len(images), 64):
            x = np.stack([_prep(im) for im in images[i:i + 64]])
            logits = self.sess.run(None, {"image": x})[0]
            probs = np.exp(logits - logits.max(-1, keepdims=True))
            probs /= probs.sum(-1, keepdims=True)
            for row in probs:
                idx, conf = row.argmax(-1), row.max(-1)
                text, confs, prev = [], [], BLANK
                for k, c in zip(idx.tolist(), conf.tolist()):
                    if k != BLANK and k != prev:
                        text.append(IDX_TO_CHAR[k])
                        confs.append(c)
                    elif k != BLANK:
                        confs[-1] = max(confs[-1], c)
                    prev = k
                out.append(("".join(text), confs))
        return out

    def solve(self, images):
        return [t for t, _ in self.solve_scored(images)]
