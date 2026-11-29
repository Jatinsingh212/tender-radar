"""CRNN: CNN feature extractor -> BiLSTM -> per-column character logits, trained with CTC."""
import os

import numpy as np
import torch
import torch.nn as nn
from PIL import Image

from config import BLANK, CHAR_TO_IDX, IDX_TO_CHAR, IMG_HEIGHT, IMG_WIDTH, NUM_CLASSES


def conv_block(cin, cout, pool):
    return nn.Sequential(
        nn.Conv2d(cin, cout, 3, padding=1, bias=False),
        nn.BatchNorm2d(cout),
        nn.ReLU(inplace=True),
        nn.MaxPool2d(pool),
    )


class CRNN(nn.Module):
    def __init__(self, num_classes=NUM_CLASSES, hidden=128):
        super().__init__()
        # 1x64x192 -> 256x4x48 : height collapses, width stays as the sequence axis
        self.cnn = nn.Sequential(
            conv_block(1, 32, (2, 2)),    # 32x96
            conv_block(32, 64, (2, 2)),   # 16x48
            conv_block(64, 128, (2, 1)),  # 8x48
            conv_block(128, 256, (2, 1)), # 4x48
            nn.Dropout2d(0.2),
        )
        self.rnn = nn.LSTM(256 * 4, hidden, num_layers=2, bidirectional=True,
                           batch_first=True, dropout=0.25)
        self.fc = nn.Linear(hidden * 2, num_classes)

    def forward(self, x):
        f = self.cnn(x)                          # B, C, H, W
        b, c, h, w = f.shape
        f = f.permute(0, 3, 1, 2).reshape(b, w, c * h)  # B, T, C*H
        f, _ = self.rnn(f)
        return self.fc(f)                        # B, T, classes


class ResBlock(nn.Module):
    def __init__(self, cin, cout):
        super().__init__()
        self.body = nn.Sequential(
            nn.Conv2d(cin, cout, 3, padding=1, bias=False), nn.BatchNorm2d(cout), nn.ReLU(inplace=True),
            nn.Conv2d(cout, cout, 3, padding=1, bias=False), nn.BatchNorm2d(cout),
        )
        self.skip = nn.Identity() if cin == cout else nn.Sequential(nn.Conv2d(cin, cout, 1, bias=False), nn.BatchNorm2d(cout))
        self.act = nn.ReLU(inplace=True)

    def forward(self, x):
        return self.act(self.body(x) + self.skip(x))


class ResCRNN(nn.Module):
    """Bigger model: ResNet-style CNN (8 residual blocks, up to 384 channels) -> 2-layer BiLSTM."""

    def __init__(self, num_classes=NUM_CLASSES, hidden=256):
        super().__init__()
        # 1x64x192 -> 384x4x48 -> 512x1x48 : width stays as the sequence axis (T=48)
        self.cnn = nn.Sequential(
            nn.Conv2d(1, 64, 3, padding=1, bias=False), nn.BatchNorm2d(64), nn.ReLU(inplace=True),
            ResBlock(64, 64), nn.MaxPool2d((2, 2)),                          # 32x96
            ResBlock(64, 128), ResBlock(128, 128), nn.MaxPool2d((2, 2)),     # 16x48
            ResBlock(128, 256), ResBlock(256, 256), nn.MaxPool2d((2, 1)),    # 8x48
            ResBlock(256, 384), ResBlock(384, 384), nn.MaxPool2d((2, 1)),    # 4x48
            nn.Dropout2d(0.2),
            nn.Conv2d(384, 512, (4, 1), bias=False), nn.BatchNorm2d(512), nn.ReLU(inplace=True),  # collapse height
        )
        self.rnn = nn.LSTM(512, hidden, num_layers=2, bidirectional=True, batch_first=True, dropout=0.25)
        self.fc = nn.Linear(hidden * 2, num_classes)

    def forward(self, x):
        f = self.cnn(x).squeeze(2).permute(0, 2, 1)  # B, T, 512
        f, _ = self.rnn(f)
        return self.fc(f)


ARCHS = {"crnn": CRNN, "rescrnn": ResCRNN}


def build_model(arch="crnn", hidden=128):
    return ARCHS[arch](hidden=hidden)


def _composite_white(img):
    """Composite any transparency (RGBA/LA/PA/P with transparency) on white.

    Portal CAPTCHAs are dark-on-white; converting transparent pixels straight to
    L/RGB composites them on BLACK, washing out thin glyphs and splitting
    ensemble votes (ONNX members composite, .pt members did not).
    """
    try:
        img.load()
    except Exception:
        pass
    if img.mode in ("RGBA", "LA"):
        bg = Image.new("RGBA" if img.mode == "RGBA" else "LA", img.size, (255, 255, 255, 255) if img.mode == "RGBA" else (255, 255))
        try:
            img = Image.alpha_composite(bg, img)
        except Exception:
            pass
    elif img.mode == "PA":
        try:
            img = img.convert("RGBA")
            img = Image.alpha_composite(Image.new("RGBA", img.size, (255, 255, 255, 255)), img)
        except Exception:
            pass
    elif img.mode == "P" and ("transparency" in img.info or img.palette):
        try:
            img = img.convert("RGBA")
            img = Image.alpha_composite(Image.new("RGBA", img.size, (255, 255, 255, 255)), img)
        except Exception:
            pass
    return img


def load_image(path_or_img):
    img = path_or_img if isinstance(path_or_img, Image.Image) else Image.open(path_or_img)
    img = _composite_white(img).convert("L").resize((IMG_WIDTH, IMG_HEIGHT), Image.BILINEAR)
    arr = np.asarray(img, dtype=np.float32) / 255.0
    return torch.from_numpy(arr).unsqueeze(0)  # 1, H, W


def label_from_filename(path):
    return os.path.splitext(os.path.basename(path))[0].split("_")[0]


def encode(text):
    return [CHAR_TO_IDX[c] for c in text]


def greedy_decode(logits):
    """logits: B, T, C -> list of strings (collapse repeats, drop blanks)."""
    out = []
    for seq in logits.argmax(-1).tolist():
        chars, prev = [], BLANK
        for idx in seq:
            if idx != prev and idx != BLANK:
                chars.append(IDX_TO_CHAR[idx])
            prev = idx
        out.append("".join(chars))
    return out
