"""Run an ensemble whose members are all ONNX models (e.g. models/ensemble_fast.json) - no PyTorch needed."""
import json
import os

from onnx_solver import OnnxSolver
from voting import combine_scored

ROOT = os.path.dirname(os.path.abspath(__file__))


def is_onnx_only(cfg_path):
    cfg = json.load(open(cfg_path))
    return all(m.endswith(".onnx") for m in cfg["members"])


class OnnxEnsemble:
    is_ensemble = True

    def __init__(self, path):
        cfg = json.load(open(path))
        self.params = cfg["params"]
        rel = [m.replace("\\", "/") for m in cfg["members"]]
        self.members = [OnnxSolver(os.path.join(ROOT, *m.split("/"))) for m in rel]
        names = [os.path.splitext(os.path.basename(m))[0] for m in rel]
        voters = cfg.get("voters") or [f"{n}__orig" for n in names]
        self.voters = [(names.index(v.split("__")[0]), v.split("__")[1]) for v in voters]

    def solve_scored(self, images):
        from tta import view
        cache = {}
        for _, vname in self.voters:  # each model reads each view it votes on
            if vname not in cache:
                cache[vname] = [view(im, vname) for im in images]
        per_voter = [self.members[mi].predict_chars(cache[vname]) for mi, vname in self.voters]
        return [combine_scored(list(p), self.params) for p in zip(*per_voter)]

    def solve(self, images):
        return [t for t, _ in self.solve_scored(images)]
