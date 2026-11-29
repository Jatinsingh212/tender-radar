"""Fine-tune pretrained PARSeq on folders of images named <label>_anything.png.

    python parseq_train.py --data data/train 'data/real/x/train*3' --epochs 12 --bar --amp
A folder written as DIR*N is repeated N times per epoch. Validation uses the first folder only.
"""
import argparse
import random
import time

import torch
import torch.nn as nn
from torch.utils.data import DataLoader, Dataset

import parseq_model as P
from config import CHARSET
from model import label_from_filename
from train import Progress, fmt_time, list_images


class PARSeqDataset(Dataset):
    def __init__(self, paths):
        self.paths = paths

    def __len__(self):
        return len(self.paths)

    def __getitem__(self, i):
        return P.preprocess(self.paths[i]), label_from_filename(self.paths[i])


def make_collate(tokenizer):
    def collate(batch):
        imgs, labels = zip(*batch)
        return torch.stack(imgs), tokenizer.encode(list(labels)), list(labels)
    return collate


@torch.no_grad()
def evaluate(system, loader, device):
    system.eval()
    ok = n = 0
    for imgs, _, labels in loader:
        with torch.autocast(device_type="cuda", enabled=device == "cuda"):
            preds = P.decode(system, imgs.to(device))
        ok += sum(p == t for p, t in zip(preds, labels))
        n += len(labels)
    return ok / max(n, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", nargs="+", default=["data/train"])
    ap.add_argument("--epochs", type=int, default=12)
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--val-size", type=int, default=5000)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default="captcha_model.pt")
    ap.add_argument("--bar", action="store_true")
    ap.add_argument("--amp", action="store_true")
    ap.add_argument("--max-steps", type=int, default=0, help="stop each epoch after N steps (smoke tests)")
    args = ap.parse_args()

    rng = random.Random(0)
    train_paths, val_paths = [], []
    for i, spec in enumerate(args.data):
        folder, _, rep = spec.partition("*")
        paths = list_images(folder)
        if not paths:
            raise SystemExit(f"No images in {folder}.")
        paths = [p for p in paths if all(c in CHARSET for c in label_from_filename(p))]
        rng.shuffle(paths)
        if i == 0:
            val_paths, paths = paths[:args.val_size], paths[args.val_size:]
        train_paths += paths * int(rep or 1)
        print(f"  {folder}: {len(paths)} images x{rep or 1}")

    device = "cuda" if torch.cuda.is_available() else "cpu"
    system = P.load_parseq(pretrained=True).to(device)
    collate = make_collate(system.tokenizer)
    kw = dict(collate_fn=collate, num_workers=args.workers, persistent_workers=args.workers > 0,
              pin_memory=device == "cuda")
    train_dl = DataLoader(PARSeqDataset(train_paths), args.batch, shuffle=True, drop_last=True, **kw)
    val_dl = DataLoader(PARSeqDataset(val_paths), args.batch, **kw)

    loss_fn = PARSeqLoss = P.PARSeqLoss(system)
    gpus = torch.cuda.device_count() if device == "cuda" else 0
    if gpus > 1:
        loss_fn = nn.DataParallel(PARSeqLoss)
    use_amp = args.amp and device == "cuda"
    steps = min(len(train_dl), args.max_steps) if args.max_steps else len(train_dl)
    opt = torch.optim.AdamW(system.parameters(), lr=args.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, args.lr, total_steps=args.epochs * steps, pct_start=0.1)
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)
    params = sum(p.numel() for p in system.parameters())
    print(f"{len(train_paths)} train / {len(val_paths)} val images on {device}{' (AMP)' if use_amp else ''}"
          f"{f' x{gpus} GPUs' if gpus > 1 else ''}, parseq model {params / 1e6:.1f}M params (pretrained)", flush=True)
    base_acc = evaluate(system, val_dl, device)
    print(f"pretrained (zero-shot) val_acc {base_acc:.2%}", flush=True)

    best, prog = -1.0, Progress(args.epochs, steps, force=args.bar)
    for epoch in range(1, args.epochs + 1):
        system.train()
        total, t0 = 0.0, time.time()
        for step, (imgs, tgt, _) in enumerate(train_dl, 1):
            with torch.autocast(device_type="cuda", enabled=use_amp):
                loss = loss_fn(imgs.to(device, non_blocking=True), tgt.to(device, non_blocking=True)).mean()
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            nn.utils.clip_grad_norm_(system.parameters(), 20.0)
            scaler.step(opt)
            scaler.update()
            sched.step()
            total += loss.item()
            prog.update(epoch, step, total / step, t0)
            if step >= steps:
                break
        acc = evaluate(system, val_dl, device)
        prog.clear()
        eta = fmt_time((time.time() - prog.run_t0) / epoch * (args.epochs - epoch))
        print(f"epoch {epoch:3d}  loss {total / steps:.4f}  val_acc {acc:.2%}  "
              f"[{'#' * (20 * epoch // args.epochs):<20}] {epoch}/{args.epochs}  "
              f"epoch {time.time() - t0:.0f}s  ETA {eta}", flush=True)
        if acc > best:
            best = acc
            P.save(system, args.out)
    print(f"Best val accuracy {best:.2%}, saved to {args.out}")


if __name__ == "__main__":
    main()
