# Part 1 of 4: backend (log parsing + Kaggle status + API threads).
import csv as _csv
import json as _json
import os as _os
import re as _re
import sys as _sys
import threading as _threading
import time as _time
import urllib.request as _urlreq
from http.server import BaseHTTPRequestHandler as _H, ThreadingHTTPServer as _S

ROOT = _os.path.dirname(_os.path.abspath(__file__))
PORT = int(_sys.argv[1]) if len(_sys.argv) > 1 else int(_os.environ.get("CPPP_PORT", "8770"))
KERNEL = _os.environ.get("CPPP_KERNEL", "flummox/cppp-finetune")
LIVE_LOG = _os.path.join(ROOT, "kaggle_live.log")
PLAN_CSV = _os.path.join(ROOT, "CPPP_Integration_Plan.csv")
ENSEMBLE = _os.path.join(ROOT, "models", "ensemble_fast.json")
VERIFY = _os.path.join(ROOT, "cppp_verify.json")
FINISHED = ("COMPLETE", "ERROR", "CANCEL_ACKNOWLEDGED", "CANCEL_REQUESTED")
BOOT = _time.time()

PROG_RE = _re.compile(r"^PROG epoch (\d+)/(\d+) step (\d+)/(\d+) [\d.]+% loss ([\d.]+) speed (\d+) img/s "
                      r"epoch_eta (\d+):(\d+):(\d+) total ([\d.]+)% total_eta (\d+):(\d+):(\d+)", _re.M)
EPOCH_RE = _re.compile(r"^epoch\s+(\d+)\s+loss\s+([\d.]+)\s+val_acc\s+([\d.]+)%.*?(\d+)/(\d+)\s+epoch (\d+)s", _re.M)
TRAIN_RE = _re.compile(r"^(\d+) train / (\d+) val images on (\w+)(.*?), (\w+) model ([\d.]+)M params", _re.M)
RESULT_RE = _re.compile(r"^RESULT (\S+) Accuracy: (\d+)/(\d+) = ([\d.]+)%", _re.M)
SERR_RE = _re.compile(r"^##STREAM_ERROR (.*)$", _re.M)
NOISE_RE = _re.compile(r"^(PROG |##STREAM|\s*warnings\.warn|.*UserWarning|total \[|\s*$)")

END_P1 = True
