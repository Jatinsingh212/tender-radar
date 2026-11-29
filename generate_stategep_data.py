"""Generate NIC-GeP-style synthetic CAPTCHAs (state e-procurement portals).

Style (from tntenders.gov.in samples): black sans/serif glyphs on white,
5-6 chars, mixed-case rendering (labels lowercase - NIC captchas are
case-insensitive), square black noise BLOCKS + speckle dots scattered over
the image, occasionally clipping glyphs.
"""
import os
import random
import string
import glob

from PIL import Image, ImageDraw, ImageFont

WIN_FONTS = os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts")
FONT_FILES = []
for name in ["arial", "arialbd", "ARIALN", "calibri", "consola", "cour", "courbd",
             "georgia", "times", "timesbd", "verdana", "tahoma", "segoeui", "lucon"]:
    for ext in (".ttf", ".TTF"):
        p = os.path.join(WIN_FONTS, name + ext)
        if os.path.exists(p):
            FONT_FILES.append(p)
            break
if not FONT_FILES:
    FONT_FILES = glob.glob(os.path.join(WIN_FONTS, "*.ttf"))[:20]

CHARSET = string.digits + string.ascii_lowercase
# characters that render in an uppercase form when displayed either way
AMBIGUOUS = set("")


def make_gep_captcha(text, rng, width=217, height=45):
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    n = len(text)
    x = rng.randint(3, 14)
    slot = (width - 20) / n
    for i, char in enumerate(text):
        font_size = rng.randint(26, 38)
        try:
            font = ImageFont.truetype(rng.choice(FONT_FILES), font_size)
        except Exception:
            font = ImageFont.load_default()
        display = char.upper() if rng.random() < 0.55 else char
        y = rng.randint(2, max(3, height - font_size - 4))
        draw.text((int(x + i * slot + rng.randint(-3, 3)), y), display, fill=(0, 0, 0), font=font)

    # square noise blocks - the NIC GeP signature
    for _ in range(rng.randint(12, 30)):
        bx, by = rng.randint(0, width - 4), rng.randint(0, height - 4)
        bs = rng.choice((2, 3, 3, 4, 5))
        draw.rectangle([bx, by, bx + bs, by + bs], fill=(0, 0, 0))
    # strike-through line (present on real NIC-GeP captchas)
    if rng.random() < 0.7:
        y0, y1 = rng.randint(5, height - 6), rng.randint(5, height - 6)
        draw.line([(0, y0), (width, y1)], fill=(0, 0, 0), width=rng.choice((1, 1, 2)))
    # speckle dots
    for _ in range(rng.randint(60, 160)):
        draw.point((rng.randint(0, width - 1), rng.randint(0, height - 1)), fill=(0, 0, 0))
    return img


def main():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="data/stategep_synth")
    p.add_argument("--count", type=int, default=25000)
    p.add_argument("--seed", type=int, default=21)
    p.add_argument("--min-len", type=int, default=5)
    p.add_argument("--max-len", type=int, default=6)
    args = p.parse_args()
    rng = random.Random(args.seed)
    os.makedirs(args.out, exist_ok=True)
    for k in range(args.count):
        length = rng.randint(args.min_len, args.max_len)
        text = "".join(rng.choices(CHARSET, k=length))
        make_gep_captcha(text, rng).save(os.path.join(args.out, f"{text}_{k}.png"))
        if (k + 1) % 5000 == 0:
            print(f"{k + 1}/{args.count}")
    print(f"Wrote {args.count} NIC-GeP-style CAPTCHAs to {args.out}")


if __name__ == "__main__":
    main()
