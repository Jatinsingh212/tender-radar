"""A hard, highly varied synthetic text-CAPTCHA generator for learning about robustness.

Each image randomly combines: many fonts (with random weight/width on variable fonts),
per-character rotation/scale/offset, overlapping or wide spacing, hollow/outlined/shadowed
text, 1-D and 2-D warping, perspective, noise lines/arcs/grids/pixels, coloured, gradient,
textured or dark backgrounds, blur, low resolution and JPEG artefacts.

Fonts come from Windows' font folder, Linux system fonts, and any folders listed in the
CAPTCHA_FONT_DIRS environment variable (e.g. a Google Fonts checkout). Font families are split
deterministically: CAPTCHA_FONT_SPLIT=train (default) never uses the held-out families,
=heldout uses only them (to test generalisation to unseen fonts), =all uses everything.
"""
import glob
import hashlib
import io
import math
import os
import random
import re

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from config import CHARSET

WIN_FONT_DIR = os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts")
WIN_FONT_NAMES = ["arial", "arialbd", "ariali", "ARIALN", "calibri", "calibrib", "cambriab", "comic",
                  "comicbd", "consola", "consolab", "constan", "corbel", "Candara", "Candarab", "georgia",
                  "georgiab", "times", "timesbd", "timesi", "verdana", "verdanab", "tahoma", "tahomabd",
                  "trebuc", "trebucbd", "cour", "courbd", "bahnschrift", "impact", "lucon", "segoeui"]
LINUX_FONT_RE = re.compile(r"/(DejaVu|Liberation|Free(Sans|Serif|Mono)|NotoSans-|NotoSerif-|Ubuntu)[^/]*\.ttf$")
HELDOUT_EVERY = 7  # ~1 in 7 font families is held out


def _family(path, from_extra_dir):
    if from_extra_dir:  # Google Fonts layout: .../ofl/<family>/<file>.ttf
        return os.path.basename(os.path.dirname(path)).lower()
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    return re.sub(r"([-_ ]?(bold|italic|regular|light|medium|oblique|condensed|narrow|semibold|black|thin))+$|"
                  r"(bd|bi|z|i|b|l|li)$", "", stem) or stem


def _covers_charset(path):
    try:
        from fontTools.ttLib import TTFont
    except ImportError:
        return True
    try:
        cmap = TTFont(path, fontNumber=0, lazy=True).getBestCmap() or {}
        return all(ord(c) in cmap for c in CHARSET)
    except Exception:
        return False


def _discover_fonts():
    found = [(p, False) for n in WIN_FONT_NAMES for p in glob.glob(os.path.join(WIN_FONT_DIR, n + ".tt*"))]
    found += [(p, False) for p in glob.glob("/usr/share/fonts/**/*.ttf", recursive=True) if LINUX_FONT_RE.search(p)]
    for d in filter(None, os.environ.get("CAPTCHA_FONT_DIRS", "").split(os.pathsep)):
        found += [(p, True) for p in glob.glob(os.path.join(d, "**", "*.[to]tf"), recursive=True)]
    split = os.environ.get("CAPTCHA_FONT_SPLIT", "train")
    fonts = []
    for path, extra in sorted(set(found)):
        heldout = int(hashlib.md5(_family(path, extra).encode()).hexdigest(), 16) % HELDOUT_EVERY == 0
        if split == "all" or (split == "heldout") == heldout:
            if _covers_charset(path):
                fonts.append(path)
    return fonts


FONTS = _discover_fonts()
if not FONTS:
    raise SystemExit("No usable TrueType fonts found")


def _rand_color(rng, lo, hi):
    return tuple(rng.randint(lo, hi) for _ in range(3))


def _load_font(rng, path, size):
    font = ImageFont.truetype(path, size)
    try:  # variable fonts: random weight / width / slant
        axes = font.get_variation_axes()
        font.set_variation_by_axes([rng.uniform(a["minimum"], a["maximum"]) for a in axes])
    except Exception:
        pass
    return font


def _background(rng, w, h):
    kind = rng.random()
    if kind < 0.35:
        return Image.new("RGB", (w, h), _rand_color(rng, 200, 255))
    if kind < 0.65:  # horizontal or vertical gradient
        a, b = np.array(_rand_color(rng, 150, 255)), np.array(_rand_color(rng, 150, 255))
        if rng.random() < 0.7:
            t = np.linspace(0, 1, w)[None, :, None]
            arr = (a * (1 - t) + b * t).repeat(h, 0)
        else:
            t = np.linspace(0, 1, h)[:, None, None]
            arr = (a * (1 - t) + b * t).repeat(w, 1)
        return Image.fromarray(arr.astype(np.uint8))
    if kind < 0.9:  # blurred noise texture
        arr = np.random.default_rng(rng.randint(0, 2**31)).integers(170, 256, (h, w, 3), dtype=np.uint8)
        return Image.fromarray(arr).filter(ImageFilter.GaussianBlur(rng.uniform(1, 3)))
    img = Image.new("RGB", (w, h), _rand_color(rng, 215, 255))  # hatch pattern
    d, col, step = ImageDraw.Draw(img), _rand_color(rng, 170, 225), rng.randint(4, 9)
    for x in range(-h, w, step):
        d.line([(x, 0), (x + h, h)], fill=col)
    return img


def _glyph(rng, ch, font_path, size, color, hollow, shadow):
    font = _load_font(rng, font_path, size)
    stroke = rng.randint(1, 2) if hollow else 0
    l, t, r, b = font.getbbox(ch, stroke_width=stroke)
    pad = 8
    img = Image.new("RGBA", (r - l + 2 * pad, b - t + 2 * pad), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pos = (pad - l, pad - t)
    if shadow:
        off = rng.randint(1, 3)
        d.text((pos[0] + off, pos[1] + off), ch, font=font, fill=_rand_color(rng, 120, 200) + (255,))
    if hollow:
        d.text(pos, ch, font=font, fill=(0, 0, 0, 0), stroke_width=stroke, stroke_fill=color + (255,))
    else:
        d.text(pos, ch, font=font, fill=color + (255,))
    return img.rotate(rng.uniform(-35, 35), resample=Image.BICUBIC, expand=True)


def _warp(rng, img):
    arr = np.asarray(img)
    h, w = arr.shape[:2]
    out = arr.copy()
    amp, period, phase = rng.uniform(1, 5), rng.uniform(40, 120), rng.uniform(0, 2 * math.pi)
    for x in range(w):  # vertical wave
        out[:, x] = np.roll(out[:, x], int(amp * math.sin(2 * math.pi * x / period + phase)), axis=0)
    if rng.random() < 0.35:  # horizontal wave -> 2-D warp
        amp, period, phase = rng.uniform(1, 3), rng.uniform(15, 40), rng.uniform(0, 2 * math.pi)
        for y in range(h):
            out[y] = np.roll(out[y], int(amp * math.sin(2 * math.pi * y / period + phase)), axis=0)
    return Image.fromarray(out)


def _perspective(rng, img):
    w, h = img.size
    j = lambda m: rng.uniform(-m, m)
    quad = (j(12), j(6), j(12), h + j(6), w + j(12), h + j(6), w + j(12), j(6))
    return img.transform((w, h), Image.QUAD, quad, resample=Image.BICUBIC, fillcolor=img.getpixel((0, 0)))


def _noise(rng, img, text_color):
    d = ImageDraw.Draw(img)
    w, h = img.size
    for _ in range(rng.randint(0, 4)):
        col = text_color if rng.random() < 0.5 else _rand_color(rng, 0, 180)
        d.line([(rng.randint(0, w), rng.randint(0, h)) for _ in range(2)], fill=col, width=rng.randint(1, 3))
    for _ in range(rng.randint(0, 2)):
        x0, y0 = rng.randint(-40, w // 2), rng.randint(-20, h // 2)
        d.arc([x0, y0, x0 + rng.randint(60, 200), y0 + rng.randint(30, 90)],
              rng.randint(0, 180), rng.randint(180, 360), fill=_rand_color(rng, 0, 150), width=rng.randint(1, 3))
    if rng.random() < 0.12:  # grid
        col, step = _rand_color(rng, 90, 190), rng.randint(8, 16)
        for x in range(rng.randint(0, step), w, step):
            d.line([(x, 0), (x, h)], fill=col)
        for y in range(rng.randint(0, step), h, step):
            d.line([(0, y), (w, y)], fill=col)
    for _ in range(rng.randint(0, 300)):
        d.point((rng.randint(0, w - 1), rng.randint(0, h - 1)), fill=_rand_color(rng, 0, 255))


def _degrade(rng, img):
    w, h = img.size
    if rng.random() < 0.2:  # low resolution
        s = rng.uniform(0.4, 0.75)
        img = img.resize((max(8, int(w * s)), max(8, int(h * s))), Image.BILINEAR).resize((w, h), Image.BILINEAR)
    if rng.random() < 0.35:
        img = img.filter(ImageFilter.GaussianBlur(rng.uniform(0.3, 1.0)))
    if rng.random() < 0.25:  # JPEG artefacts
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=rng.randint(15, 60))
        img = Image.open(io.BytesIO(buf.getvalue())).convert("RGB")
    return img


def make(text, rng=random, width=192, height=64):
    img = _background(rng, width, height)
    one_font = rng.random() < 0.5
    font_path = rng.choice(FONTS)
    mono = rng.random() < 0.5
    base_color = _rand_color(rng, 0, 120)
    size = rng.randint(30, 44)
    hollow = rng.random() < 0.1
    shadow = not hollow and rng.random() < 0.1

    glyphs = [_glyph(rng, ch, font_path if one_font else rng.choice(FONTS), int(size * rng.uniform(0.85, 1.15)),
                     base_color if mono else _rand_color(rng, 0, 140), hollow, shadow)
              for ch in text]
    overlap = rng.uniform(-8, 6)  # negative = characters touch/overlap
    total = sum(g.width for g in glyphs) + overlap * (len(glyphs) - 1)
    scale = min(1.0, (width - 10) / total, (height - 2) / max(g.height for g in glyphs))
    if scale < 1.0:
        glyphs = [g.resize((max(1, int(g.width * scale)), max(1, int(g.height * scale))), Image.BICUBIC) for g in glyphs]
        total = sum(g.width for g in glyphs) + overlap * scale * (len(glyphs) - 1)

    x = rng.uniform(3, max(3, width - total - 3))
    for g in glyphs:
        y = (height - g.height) / 2 + rng.uniform(-6, 6)
        img.paste(g, (int(x), int(max(0, min(height - g.height, y)))), g)
        x += g.width + overlap * scale

    if rng.random() < 0.6:
        img = _warp(rng, img)
    if rng.random() < 0.3:
        img = _perspective(rng, img)
    _noise(rng, img, base_color)
    img = _degrade(rng, img)
    if rng.random() < 0.12:  # light text on dark background
        img = ImageOps.invert(img)
    return img
