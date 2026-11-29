"""Export the fine-tuned CPPP model to ONNX and update the ensemble config.

Run after fine-tuning:
    python export_cppp_model.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PT_PATH = os.path.join(HERE, "models", "rescrnn_cppp.pt")
ONNX_PATH = os.path.join(HERE, "models", "rescrnn_cppp.onnx")
ENSEMBLE_PATH = os.path.join(HERE, "models", "ensemble_fast.json")
CPPP_ONLY_PATH = os.path.join(HERE, "models", "ensemble_cppp.json")
MEMBER = "models/rescrnn_cppp.onnx"


def update_ensemble():
    """Add the new ONNX member to ensemble_fast.json, keeping the schema that
    onnx_ensemble.py / EnsembleSolver expect:
        {"members": ["models/a.onnx", ...], "params": {"w": [...], "alpha", "beta", "charvote"}}
    """
    if os.path.exists(ENSEMBLE_PATH):
        with open(ENSEMBLE_PATH) as f:
            ensemble = json.load(f)
    else:
        ensemble = {
            "members": ["models/crnn_v3.onnx", "models/rescrnn_v10.onnx", "models/rescrnn_v11.onnx"],
            "params": {"w": [1.0, 1.0, 1.0], "alpha": 1.0, "beta": 1.0, "charvote": True},
            "note": "lean 3-model ensemble (no PARSeq), ONNX members",
        }

    members = ensemble.setdefault("members", [])
    params = ensemble.setdefault("params", {})
    w = params.setdefault("w", [1.0] * len(members))
    params.setdefault("alpha", 1.0)
    params.setdefault("beta", 1.0)
    params.setdefault("charvote", True)

    if MEMBER in members:
        print(f"Ensemble already includes {MEMBER}")
    else:
        members.append(MEMBER)
        # Keep the DE-tuned weights of the existing members and give the new member the
        # mean weight, so it enters as an average voter. (Only relative weights matter:
        # voting.py normalises by the total score.)
        w.append(sum(w) / len(w) if w else 1.0)
        if "voters" in ensemble:  # explicit test-time-augmentation voter list, if present
            ensemble["voters"].append("rescrnn_cppp__orig")
        ensemble["note"] = (ensemble.get("note", "").rstrip(".")
                            + "; + rescrnn_cppp fine-tuned on CPPP-style data.")
    with open(ENSEMBLE_PATH, "w") as f:
        json.dump(ensemble, f, indent=1)
    print(f"Updated {ENSEMBLE_PATH}: {len(members)} members, w={params['w']}")

    # The cppp-only mode must keep serving exactly this model: CPPP scraping points at
    # /solve?mode=cppp because the general ensemble outvotes the specialist on cppp-style
    # CAPTCHAs (52.8% vs 88.2% held-out) while the specialist loses on general domains.
    with open(CPPP_ONLY_PATH, "w") as f:
        json.dump({"members": [MEMBER], "params": {"w": [1.0], "alpha": 1.0, "beta": 1.0, "charvote": True},
                   "note": "CPPP-portal specialist (see export_cppp_model.py); served via /solve?mode=cppp."},
                  f, indent=1)
    print(f"Updated {CPPP_ONLY_PATH}: cppp-only member")


def check_equivalence(n=50):
    """Sanity check: ONNX and PyTorch must give the same answers on real images."""
    import glob
    import torch
    import onnxruntime as ort
    from model import greedy_decode, load_image

    files = sorted(glob.glob(os.path.join(HERE, "data", "cppp_synth", "*.png")))[:n]
    if not files:
        print("No images found for the equivalence check, skipping")
        return
    x = torch.stack([load_image(f) for f in files])
    ckpt = torch.load(PT_PATH, map_location="cpu")
    from config import IMG_HEIGHT, IMG_WIDTH
    from model import build_model
    model = build_model(ckpt.get("arch", "rescrnn"), ckpt.get("hidden", 256))
    model.load_state_dict(ckpt["state_dict"])
    model.eval()
    sess = ort.InferenceSession(ONNX_PATH, providers=["CPUExecutionProvider"])
    with torch.no_grad():
        ref = greedy_decode(model(x))
    got = greedy_decode(torch.from_numpy(sess.run(None, {"image": x.numpy()})[0]))
    same = sum(a == b for a, b in zip(ref, got))
    print(f"ONNX vs PyTorch: identical answers {same}/{len(files)}")


def main():
    if not os.path.exists(PT_PATH):
        print(f"No checkpoint found at {PT_PATH}")
        return 1

    # 1. Export to ONNX
    print(f"Exporting {PT_PATH} to ONNX...")
    import torch
    from config import IMG_HEIGHT, IMG_WIDTH
    from model import build_model

    ckpt = torch.load(PT_PATH, map_location="cpu")
    if ckpt["charset"] != __import__("config").CHARSET:
        raise SystemExit("Checkpoint was trained with a different CHARSET.")
    arch = ckpt.get("arch", "rescrnn")
    hidden = ckpt.get("hidden", 256)
    model = build_model(arch, hidden)
    model.load_state_dict(ckpt["state_dict"])
    model.eval()

    dummy = torch.zeros(1, 1, IMG_HEIGHT, IMG_WIDTH)
    torch.onnx.export(
        model, dummy, ONNX_PATH,
        input_names=["image"],
        output_names=["logits"],
        dynamic_axes={"image": {0: "batch"}, "logits": {0: "batch"}},
        opset_version=17,
        dynamo=False,
    )
    print(f"Exported to {ONNX_PATH} ({os.path.getsize(ONNX_PATH) / 1e6:.1f} MB)")

    # 2. Update the ensemble config (correct schema, see update_ensemble)
    update_ensemble()

    # 3. Verify the exported model answers like the PyTorch one
    check_equivalence()

    print("\nDone! Restart the CAPTCHA solver server to use the updated model.")
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)