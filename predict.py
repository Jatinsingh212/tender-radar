"""Read text CAPTCHAs: python predict.py img1.png img2.png ...  (or a folder)

PyTorch is imported only when a PyTorch model is loaded, so ONNX models and all-ONNX ensembles
(models/ensemble_fast.json) run with just onnxruntime installed.
"""
import argparse
import glob
import os


def _default_model():
    here = os.path.dirname(os.path.abspath(__file__))
    for p in ("models/ensemble.json", "models/ensemble_fast.json"):  # the lean package ships only the fast one
        if os.path.exists(os.path.join(here, p)):
            return p
    return "models/ensemble.json"


def label_from_filename(path):
    return os.path.splitext(os.path.basename(path))[0].split("_")[0]


def load_model(path=None, device=None):
    path = path or _default_model()
    if not os.path.exists(path):  # relative paths also work from any working directory
        here = os.path.join(os.path.dirname(os.path.abspath(__file__)), path)
        if os.path.exists(here):
            path = here
    if path.endswith(".onnx"):  # exported CTC model, runs on onnxruntime
        from onnx_solver import OnnxSolver
        return OnnxSolver(path)
    if path.endswith(".json"):  # tuned ensemble of several models (see ensemble.py)
        from onnx_ensemble import OnnxEnsemble, is_onnx_only
        if is_onnx_only(path):
            return OnnxEnsemble(path)
        import torch
        from ensemble import EnsembleSolver
        return EnsembleSolver(path, device or ("cuda" if torch.cuda.is_available() else "cpu"))
    import torch
    from config import CHARSET
    from model import build_model
    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    ckpt = torch.load(path, map_location="cpu")
    if ckpt["charset"] != CHARSET:
        raise SystemExit("Model was trained with a different CHARSET than config.py.")
    if ckpt.get("arch") == "parseq":
        import parseq_model
        return parseq_model.load(path, ckpt).to(device)
    model = build_model(ckpt.get("arch", "crnn"), ckpt.get("hidden", 128))
    model.load_state_dict(ckpt["state_dict"])
    return model.eval().to(device)


def solve(model, images):
    if getattr(model, "is_ensemble", False) or getattr(model, "is_onnx", False):
        return model.solve(images)
    import torch
    from model import greedy_decode, load_image
    device = next(model.parameters()).device
    if getattr(model, "is_parseq", False):
        import parseq_model
        return parseq_model.decode(model, torch.stack([parseq_model.preprocess(i) for i in images]).to(device))
    with torch.no_grad():
        return greedy_decode(model(torch.stack([load_image(i) for i in images]).to(device)))


def solve_scored(model, images):
    """[(text, confidence)] - confidence in [0, 1]; low values mean the reading is unreliable."""
    if getattr(model, "is_ensemble", False) or getattr(model, "is_onnx", False):
        return model.solve_scored(images)
    from ensemble import member_predict
    device = next(model.parameters()).device
    kind = "parseq" if getattr(model, "is_parseq", False) else "ctc"
    out = []
    for text, confs in member_predict(kind, model, images, device):
        conf = 1.0
        for c in confs:
            conf *= c
        out.append((text, conf if text else 0.0))
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("inputs", nargs="+")
    p.add_argument("--model", default=None, help="a .pt / .onnx model or an ensemble .json (default: best available)")
    p.add_argument("--score", action="store_true", help="compare against labels in filenames")
    args = p.parse_args()

    paths = []
    for x in args.inputs:
        paths += sorted(p for e in ("png", "jpg", "jpeg") for p in glob.glob(os.path.join(x, "*." + e))) if os.path.isdir(x) else [x]

    model = load_model(args.model)
    correct = 0
    for i in range(0, len(paths), 256):
        chunk = paths[i:i + 256]
        for path, pred in zip(chunk, solve(model, chunk)):
            if args.score:
                ok = pred == label_from_filename(path)
                correct += ok
                print(f"{'OK ' if ok else 'BAD'} {os.path.basename(path)} -> {pred}")
            else:
                print(f"{path}\t{pred}")
    if args.score:
        print(f"Accuracy: {correct}/{len(paths)} = {correct / len(paths):.2%}")


if __name__ == "__main__":
    main()
