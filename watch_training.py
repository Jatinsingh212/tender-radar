"""Live progress bar + ETA for a running train.py (reads train.log).

    python watch_training.py [--log train.log] [--epochs 25]
"""
import argparse
import os
import re
import sys
import time
from datetime import datetime, timedelta

EPOCH_RE = re.compile(r"epoch\s+(\d+)\s+loss\s+([\d.]+)\s+val_acc\s+([\d.]+)%")


def fmt(sec):
    return str(timedelta(seconds=int(max(sec, 0))))


def bar(frac, width=40):
    filled = int(frac * width)
    return "#" * filled + "-" * (width - filled)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--log", default="train.log")
    p.add_argument("--epochs", type=int, default=25)
    args = p.parse_args()
    os.system("")  # enable ANSI escapes on Windows consoles

    start = os.path.getctime(args.log)  # log is created when training starts
    epoch_times = {}  # epoch -> time it was first seen in the log
    while True:
        with open(args.log, encoding="utf-8", errors="replace") as f:
            text = f.read()
        rows = [(int(e), float(l), float(a)) for e, l, a in EPOCH_RE.findall(text)]
        mtime = os.path.getmtime(args.log)
        for e, _, _ in rows:
            epoch_times.setdefault(e, mtime)

        now = time.time()
        done = rows[-1][0] if rows else 0
        # average epoch time measured from start to the last completed epoch
        per_epoch = (max(epoch_times.values()) - start) / done if done else None
        # fraction of the current epoch elapsed, estimated from the average
        cur = min((now - (max(epoch_times.values()) if done else start)) / per_epoch, 0.99) if per_epoch else 0
        frac = min((done + cur) / args.epochs, 1.0)
        eta = per_epoch * (args.epochs - done - cur) if per_epoch else None

        lines = ["", "  CAPTCHA model training", ""]
        lines.append(f"  [{bar(frac)}] {frac:6.1%}")
        lines.append(f"  epoch {done}/{args.epochs}   elapsed {fmt(now - start)}   "
                     f"ETA {fmt(eta) if eta is not None else 'measuring...'}"
                     + (f"   (done ~{(datetime.now() + timedelta(seconds=eta)):%H:%M})" if eta else ""))
        if per_epoch:
            lines.append(f"  ~{fmt(per_epoch)} per epoch")
        lines.append("")
        lines.append("  epoch   loss      val_acc")
        for e, l, a in rows[-12:]:
            lines.append(f"  {e:5d}   {l:7.4f}   {a:6.2f}%  {bar(a / 100, 20)}")
        if "Best val" in text or "Traceback" in text:
            lines.append("")
            lines.append("  " + text.strip().splitlines()[-1])
        sys.stdout.write("\x1b[2J\x1b[H" + "\n".join(lines) + "\n")
        sys.stdout.flush()
        if "Best val" in text or "Traceback" in text:
            return
        time.sleep(2)


if __name__ == "__main__":
    main()
