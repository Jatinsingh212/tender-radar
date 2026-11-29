"""PARSeq (pretrained scene-text recognizer, github.com/baudm/parseq) adapted for CAPTCHA fine-tuning.

The pretrained model reads 94 characters; predictions are restricted to CHARSET at decode time.
The PARSeq code is loaded from third_party/parseq when bundled (offline), otherwise from torch.hub.
"""
import os

import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image

from config import CHARSET

IMG_H, IMG_W = 32, 128  # PARSeq's input size
BUNDLED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "third_party", "parseq")


def load_parseq(pretrained=True):
    if not pretrained and os.path.isfile(os.path.join(BUNDLED, "hubconf.py")):
        system = torch.hub.load(BUNDLED, "parseq", source="local", pretrained=False)  # no internet needed
    else:
        system = torch.hub.load("baudm/parseq", "parseq", pretrained=pretrained, trust_repo=True)
    system.is_parseq = True
    return system


def preprocess(path_or_img):
    img = path_or_img if isinstance(path_or_img, Image.Image) else Image.open(path_or_img)
    try:
        img.load()  # force pixel read before compositing lazily-opened PNGs
    except Exception:
        pass
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        try:
            rgba = img.convert("RGBA")
            img = Image.alpha_composite(Image.new("RGBA", rgba.size, (255, 255, 255, 255)), rgba)
        except Exception:
            pass
    img = img.convert("RGB").resize((IMG_W, IMG_H), Image.BICUBIC)
    x = torch.frombuffer(bytearray(img.tobytes()), dtype=torch.uint8).view(IMG_H, IMG_W, 3)
    return x.permute(2, 0, 1).float().div(255).sub(0.5).div(0.5)  # 3, H, W in [-1, 1]


class PARSeqLoss(nn.Module):
    """PARSeq's permutation-language-modelling loss as a forward() so nn.DataParallel can split batches."""

    def __init__(self, system):
        super().__init__()
        self.system = system

    def forward(self, images, tgt):
        s = self.system
        # PARSeq builds its masks on s._device; under DataParallel each replica runs on its own GPU
        s._device = images.device
        memory = s.model.encode(images)
        tgt_perms = s.gen_tgt_perms(tgt)
        tgt_in, tgt_out = tgt[:, :-1], tgt[:, 1:]
        tgt_padding_mask = (tgt_in == s.pad_id) | (tgt_in == s.eos_id)
        loss, loss_numel = 0, 0
        n = (tgt_out != s.pad_id).sum().item()
        for i, perm in enumerate(tgt_perms):
            tgt_mask, query_mask = s.generate_attn_masks(perm)
            out = s.model.decode(tgt_in, memory, tgt_mask, tgt_padding_mask, tgt_query_mask=query_mask)
            logits = s.model.head(out).flatten(end_dim=1).float()
            loss = loss + n * F.cross_entropy(logits, tgt_out.flatten(), ignore_index=s.pad_id)
            loss_numel += n
            if i == 1:  # after the canonical and reverse orders, drop [EOS] targets
                tgt_out = torch.where(tgt_out == s.eos_id, s.pad_id, tgt_out)
                n = (tgt_out != s.pad_id).sum().item()
        return (loss / loss_numel).unsqueeze(0)


def _allowed_mask(system, num_classes, device):
    stoi = system.tokenizer._stoi
    keep = torch.full((num_classes,), float("-inf"), device=device)
    keep[[system.tokenizer.eos_id] + [stoi[c] for c in CHARSET]] = 0.0
    return keep


@torch.no_grad()
def decode(system, images):
    """images: B,3,32,128 -> list of strings using only CHARSET."""
    logits = system(images).float()
    probs = (logits + _allowed_mask(system, logits.shape[-1], logits.device)).softmax(-1)
    labels, _ = system.tokenizer.decode(probs)
    return labels


def save(system, path):
    torch.save({"state_dict": system.state_dict(), "arch": "parseq", "charset": CHARSET}, path)


def load(path, ckpt=None):
    ckpt = ckpt or torch.load(path, map_location="cpu")
    system = load_parseq(pretrained=False)
    system.load_state_dict(ckpt["state_dict"])
    return system.eval()
