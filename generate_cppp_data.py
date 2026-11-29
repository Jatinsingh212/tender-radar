"""Generate CPPP-style synthetic CAPTCHAs for fine-tuning the solver model.

CPPP CAPTCHAs characteristics (from downloaded samples):
- White/light background with noise dots
- 5-6 characters: mixed uppercase + lowercase letters + digits
- Multi-colored characters (blue, green, maroon, olive, dark blue)
- Variable font sizes (some chars bigger, some smaller)
- Scattered/spaced out characters with random vertical offsets
- Slight rotation per character
- No heavy distortion, warping or lines — just noise dots
- Drupal CAPTCHA module style

We generate synthetic CAPTCHAs matching this visual style for fine-tuning.
The model accepts lowercase only, and CPPP is case-insensitive, so labels are lowercase.
"""
import os
import random
import string
import glob

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# Use Windows system fonts
WIN_FONTS = os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts")
FONT_FILES = []
for name in ["arial", "arialbd", "ariali", "ARIALN", "calibri", "calibrib",
             "comic", "comicbd", "consola", "georgia", "georgiab", "times",
             "timesbd", "timesi", "verdana", "verdanab", "tahoma", "tahomabd",
             "trebuc", "trebucbd", "cour", "courbd", "cambria", "cambriai",
             "impact", "lucon", "segoeui", "segoeuib", "bahnschrift"]:
    for ext in (".ttf", ".TTF"):
        p = os.path.join(WIN_FONTS, name + ext)
        if os.path.exists(p):
            FONT_FILES.append(p)
            break

# Script / handwriting fonts: real CPPP captchas mix in calligraphy-style glyphs
# (stylised e, c, S...) that a serif/sans-only generator never teaches the model
SCRIPT_FONTS = []
for name in ["segoesc", "segoescb", "inkfree", "gabriola", "lhandw", "mistral",
             "palab", "palace", "freesc", "kunstler", "bradhitc", "bhkslxb",
             "parchm", "script", "snellb", "corbel", "constantia"]:
    for ext in (".ttf", ".TTF"):
        p = os.path.join(WIN_FONTS, name + ext)
        if os.path.exists(p):
            SCRIPT_FONTS.append(p)
            break

if not FONT_FILES:
    # Fallback: glob all ttf
    FONT_FILES = glob.glob(os.path.join(WIN_FONTS, "*.ttf"))[:20]
FONT_FILES += SCRIPT_FONTS[:10]

print(f"Found {len(FONT_FILES)} fonts ({len(SCRIPT_FONTS)} script)")

CHARSET = string.digits + string.ascii_lowercase
# Colors matching CPPP style (dark on white)
CHAR_COLORS = [
    (0, 0, 128),    # dark blue
    (0, 100, 0),    # dark green
    (128, 0, 0),    # maroon
    (0, 0, 0),      # black
    (128, 128, 0),  # olive
    (75, 0, 130),   # indigo
    (0, 128, 128),  # teal
    (139, 0, 0),    # dark red
    (0, 0, 139),    # dark blue variant
    (34, 139, 34),  # forest green
]


def make_cppp_captcha(text, rng, width=210, height=70, rotate=True):
    """Generate a single CPPP-style CAPTCHA image.

    rotate=True renders each character on its own tile and rotates it by up to
    ~28 degrees: real CPPP captchas tilt every glyph, and a model trained on
    unrotated text misreads rotated B/6, S/5, etc. (seen on live solves).
    """
    # White-ish background
    bg_r = rng.randint(240, 255)
    bg_g = rng.randint(240, 255)
    bg_b = rng.randint(240, 255)
    img = Image.new("RGB", (width, height), (bg_r, bg_g, bg_b))
    draw = ImageDraw.Draw(img)

    # Draw characters one by one with random positions
    n = len(text)
    # Space characters across the width
    x_start = rng.randint(5, 20)
    x_spacing = (width - x_start - 10) / n

    for i, char in enumerate(text):
        # Random font and size
        font_path = rng.choice(FONT_FILES)
        font_size = rng.randint(22, 42)
        try:
            font = ImageFont.truetype(font_path, font_size)
        except Exception:
            font = ImageFont.load_default()

        # Random color
        color = rng.choice(CHAR_COLORS)

        # Position with jitter
        x = int(x_start + i * x_spacing + rng.randint(-5, 5))
        y = rng.randint(2, max(3, height - font_size - 5))

        # Decide uppercase or lowercase randomly (CPPP shows mixed case)
        display_char = char.upper() if rng.random() < 0.5 else char
        if char in string.digits:
            display_char = char  # digits stay as-is

        if rotate and rng.random() < 0.85:
            # render the glyph on its own transparent tile, rotate, paste:
            # this is how the real portal draws its characters
            pad = font_size // 2 + 6
            tile = Image.new("RGBA", (pad * 2 + font_size, pad * 2 + font_size), (0, 0, 0, 0))
            ImageDraw.Draw(tile).text((pad, pad), display_char, fill=color, font=font)
            tile = tile.rotate(rng.uniform(-28, 28), resample=Image.BICUBIC)
            cx, cy = x + font_size // 2, y + font_size // 2
            img.paste(tile, (cx - tile.width // 2, cy - tile.height // 2), tile)
        else:
            # Draw the character
            draw.text((x, y), display_char, fill=color, font=font)

    # Add noise dots (CPPP has scattered dots)
    num_dots = rng.randint(80, 200)
    for _ in range(num_dots):
        x = rng.randint(0, width - 1)
        y = rng.randint(0, height - 1)
        c = rng.choice(CHAR_COLORS + [(180, 180, 180), (200, 200, 200)])
        draw.point((x, y), fill=c)

    # Occasionally add thin noise lines (some CPPP variants have them)
    if rng.random() < 0.3:
        for _ in range(rng.randint(1, 2)):
            x1, y1 = rng.randint(0, width), rng.randint(0, height)
            x2, y2 = rng.randint(0, width), rng.randint(0, height)
            c = rng.choice(CHAR_COLORS)
            draw.line([(x1, y1), (x2, y2)], fill=c, width=1)

    return img


def main():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="data/cppp_synth")
    p.add_argument("--count", type=int, default=5000)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--min-len", type=int, default=5)
    p.add_argument("--max-len", type=int, default=6)
    args = p.parse_args()

    rng = random.Random(args.seed)
    os.makedirs(args.out, exist_ok=True)

    for n in range(args.count):
        k = rng.randint(args.min_len, args.max_len)
        text = "".join(rng.choices(CHARSET, k=k))
        path = os.path.join(args.out, f"{text}_{n}.png")
        img = make_cppp_captcha(text, rng)
        img.save(path)
        if (n + 1) % 1000 == 0:
            print(f"{n + 1}/{args.count}")

    print(f"Wrote {args.count} CPPP-style CAPTCHAs to {args.out}")


if __name__ == "__main__":
    main()
