"""Train the CRNN on folders of images named <label>_anything.png (or just <label>.png).

    python train.py --data data/train data/real*20 --epochs 40 --bar
A folder written as DIR*N is repeated N times per epoch (oversampling small real datasets).
"""
import argparse
import glob
import os
import random
import sys
import time

import torch
import torch.nn as nn
from torch.utils.data import DataLoader, Dataset

from config import BLANK, CHARSET
from model import ARCHS, build_model, encode, greedy_decode, label_from_filename, load_image


class CaptchaDataset(Dataset):
    def __init__(self, paths):
        self.paths = paths

    def __len__(self):
        return len(self.paths)

    def __getitem__(self, i):
        path = self.paths[i]
        return load_image(path), label_from_filename(path)


def collate(batch):
    imgs, labels = zip(*batch)
    targets = torch.tensor([i for l in labels for i in encode(l)], dtype=torch.long)
    lengths = torch.tensor([len(l) for l in labels], dtype=torch.long)
    return torch.stack(imgs), targets, lengths, list(labels)


def list_images(folder):
    return sorted(p for ext in ("png", "jpg", "jpeg") for p in glob.glob(os.path.join(folder, "*." + ext)))


def fmt_time(s):
    s = int(max(s, 0))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"  # hours keep counting past 24


def ram_percent():
    """System RAM in use (%), to spot a slow memory build-up during long runs."""
    try:
        with open("/proc/meminfo") as f:
            info = {line.split(":")[0]: int(line.split()[1]) for line in f}
        return 100 * (1 - info["MemAvailable"] / info["MemTotal"])
    except (OSError, KeyError, ValueError):
        try:
            import psutil
            return psutil.virtual_memory().percent
        except ImportError:
            return -1.0


def sacrifice_on_oom():
    """If the machine runs out of RAM, make Linux kill this training process rather than the notebook
    kernel, so the notebook keeps going, evaluates the best checkpoint and keeps its output."""
    try:
        with open("/proc/self/oom_score_adj", "w") as f:
            f.write("1000")
    except OSError:
        pass


def start_watchdog(minutes=15):
    """Ends the process if no training step completes for `minutes` (a hung run), so the notebook
    moves on and evaluates the best checkpoint instead of hanging until Kaggle's 12 h limit.
    Returns a function to call after every step. Touches neither the data loader nor the GPU."""
    import threading
    last = [time.time()]

    def watch():
        while True:
            time.sleep(30)
            if time.time() - last[0] > minutes * 60:
                print(f"\nno training progress for {minutes} min: stopping (best checkpoint is kept)", flush=True)
                os._exit(3)

    threading.Thread(target=watch, daemon=True).start()
    return lambda: last.__setitem__(0, time.time())


class Progress:
    """Progress with ETA. In a terminal: a one-line bar redrawn every second. Elsewhere with force=True
    (Jupyter/Kaggle): a complete "PROG ..." line every `every` seconds, because Kaggle's live log only
    forwards finished lines (an in-place bar would only show up at the end of each epoch)."""

    def __init__(self, epochs, steps, force=False, batch=1, every=15.0):
        self.epochs, self.steps, self.batch, self.run_t0 = epochs, steps, batch, time.time()
        self.tty = sys.stderr.isatty()
        self.lines = force and not self.tty
        self.interval = 1.0 if self.tty else every
        self.last = 0.0

    def update(self, epoch, step, loss, t0):
        now = time.time()
        if not (self.tty or self.lines) or (now - self.last < self.interval and step != self.steps):
            return
        self.last = now
        frac = step / self.steps
        overall = (epoch - 1 + frac) / self.epochs
        ep_eta = (now - t0) / frac * (1 - frac)
        total_eta = (now - self.run_t0) / overall * (1 - overall)
        if self.lines:
            speed = step * self.batch / max(now - t0, 1e-6)
            print(f"PROG epoch {epoch}/{self.epochs} step {step}/{self.steps} {frac:.2%} loss {loss:.4f} "
                  f"speed {speed:.0f} img/s epoch_eta {fmt_time(ep_eta)} total {overall:.2%} "
                  f"total_eta {fmt_time(total_eta)} ram {ram_percent():.0f}%", flush=True)
            return
        bar = lambda f, w: "#" * int(f * w) + "-" * (w - int(f * w))
        sys.stderr.write(f"\rtotal [{bar(overall, 20)}] {overall:5.1%} ETA {fmt_time(total_eta)} | "
                         f"epoch {epoch}/{self.epochs} [{bar(frac, 20)}] {frac:5.1%} ETA {fmt_time(ep_eta)} | "
                         f"loss {loss:.4f} ")
        sys.stderr.flush()

    def clear(self):
        if self.tty:
            sys.stderr.write("\r" + " " * 130 + "\r")
            sys.stderr.flush()


def evaluate(model, loader, device):
    model.eval()
    correct = total = 0
    with torch.no_grad():
        for imgs, _, _, labels in loader:
            preds = greedy_decode(model(imgs.to(device)).float())
            correct += sum(p == t for p, t in zip(preds, labels))
            total += len(labels)
    return correct / max(total, 1)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data", nargs="+", default=["data/train"], help="folders; DIR*N repeats a folder N times")
    p.add_argument("--epochs", type=int, default=30)
    p.add_argument("--batch", type=int, default=64)
    p.add_argument("--lr", type=float, default=1e-3)
    p.add_argument("--val-split", type=float, default=0.05)
    p.add_argument("--hidden", type=int, default=128, help="LSTM size (256 = bigger, more accurate model)")
    p.add_argument("--arch", choices=list(ARCHS), default="crnn", help="crnn (small) or rescrnn (bigger ResNet-style)")
    p.add_argument("--out", default="captcha_model.pt")
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--init", help="continue training from this checkpoint (fine-tuning)")
    p.add_argument("--bar", action="store_true", help="always draw the progress bar (Jupyter/Kaggle)")
    p.add_argument("--amp", action="store_true", help="mixed precision on GPU (faster)")
    p.add_argument("--seed", type=int, default=None, help="weight-init / shuffling seed (a different seed = a different model)")
    args = p.parse_args()
    if args.seed is not None:
        torch.manual_seed(args.seed)

    # Validation images come only from the first folder's own images (never from oversampled copies).
    groups = []
    for spec in args.data:
        folder, _, rep = spec.partition("*")
        paths = list_images(folder)
        if not paths:
            raise SystemExit(f"No images in {folder}.")
        bad = [x for x in paths if any(c not in CHARSET for c in label_from_filename(x))]
        if bad:
            raise SystemExit(f"{len(bad)} labels in {folder} have characters not in CHARSET (e.g. {bad[0]}). Edit config.py.")
        groups.append((folder, paths, int(rep or 1)))

    rng = random.Random(0)
    train_paths, val_paths = [], []
    for i, (folder, paths, rep) in enumerate(groups):
        paths = paths[:]
        rng.shuffle(paths)
        if i == 0:
            n_val = max(1, int(len(paths) * args.val_split))
            val_paths, paths = paths[:n_val], paths[n_val:]
        train_paths += paths * rep
        print(f"  {folder}: {len(paths)} images x{rep}")

    sacrifice_on_oom()
    # workers are recreated every epoch (not persistent): any memory they accumulate is released each epoch
    loader_kw = dict(collate_fn=collate, num_workers=args.workers, persistent_workers=False,
                     pin_memory=torch.cuda.is_available())
    train_dl = DataLoader(CaptchaDataset(train_paths), args.batch, shuffle=True, drop_last=True, **loader_kw)
    val_dl = DataLoader(CaptchaDataset(val_paths), args.batch * 2, **loader_kw)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    use_amp = args.amp and device == "cuda"
    hidden, arch = args.hidden, args.arch
    init = None
    if args.init:
        init = torch.load(args.init, map_location=device)
        if init["charset"] != CHARSET:
            raise SystemExit("--init checkpoint was trained with a different CHARSET.")
        hidden, arch = init.get("hidden", 128), init.get("arch", "crnn")
    model = build_model(arch, hidden).to(device)
    if init:
        model.load_state_dict(init["state_dict"])
        print(f"Fine-tuning from {args.init}")
    base = model  # unwrapped module: this is what gets saved
    if device == "cuda" and torch.cuda.device_count() > 1:
        model = nn.DataParallel(model)  # use every GPU (Kaggle: T4 x2)

    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, args.lr, total_steps=args.epochs * len(train_dl))
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)
    ctc = nn.CTCLoss(blank=BLANK, zero_infinity=True)
    params = sum(x.numel() for x in base.parameters())
    gpus = torch.cuda.device_count() if device == "cuda" else 0
    print(f"{len(train_paths)} train / {len(val_paths)} val images on {device}"
          f"{' (AMP)' if use_amp else ''}{f' x{gpus} GPUs' if gpus > 1 else ''}, {arch} model {params / 1e6:.1f}M params, hidden {hidden}", flush=True)

    best = -1.0
    prog = Progress(args.epochs, len(train_dl), force=args.bar, batch=args.batch)
    alive = start_watchdog(minutes=15)
    for epoch in range(1, args.epochs + 1):
        model.train()
        total_loss = 0.0
        t0 = time.time()
        for step, (imgs, targets, lengths, _) in enumerate(train_dl, 1):
            with torch.autocast(device_type="cuda", enabled=use_amp):
                logits = model(imgs.to(device, non_blocking=True))  # B, T, C
            log_probs = logits.float().log_softmax(2).permute(1, 0, 2)  # T, B, C for CTCLoss (fp32)
            input_lengths = torch.full((imgs.size(0),), log_probs.size(0), dtype=torch.long)
            loss = ctc(log_probs, targets, input_lengths, lengths)
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            nn.utils.clip_grad_norm_(base.parameters(), 5.0)
            scaler.step(opt)
            scaler.update()
            sched.step()
            total_loss += loss.item()
            prog.update(epoch, step, total_loss / step, t0)
            alive()

        acc = evaluate(model, val_dl, device)
        alive()
        prog.clear()
        eta = fmt_time((time.time() - prog.run_t0) / epoch * (args.epochs - epoch))
        print(f"epoch {epoch:3d}  loss {total_loss / len(train_dl):.4f}  val_acc {acc:.2%}  "
              f"[{'#' * (20 * epoch // args.epochs):<20}] {epoch}/{args.epochs}  "
              f"epoch {time.time() - t0:.0f}s  ETA {eta}", flush=True)
        if acc > best:
            best = acc
            torch.save({"state_dict": base.state_dict(), "charset": CHARSET, "hidden": hidden, "arch": arch}, args.out)
    print(f"Best val accuracy {best:.2%}, saved to {args.out}")


if __name__ == "__main__":
    main()
