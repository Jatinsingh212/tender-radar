"""Generate the Tender Radar icons and the page logo from the logo artwork.

    python -B generate_pwa_assets.py        (needs Pillow and numpy; not deployed, see .vercelignore)

The source is icons/logo-source.png, the logo as supplied: teal and orange on white. It is small, so it is first
redrawn at high resolution: a smooth upscale, then every pixel snapped to the nearest logo colour. That keeps the
shapes and gives clean edges at every size, 512 px included. Written into icons/:

    icon-192.png, icon-512.png   white rounded tile ("any" icons; the corners are transparent)
    icon-maskable.png            full white square, logo inside the central safe zone (Android adaptive icons)
    apple-touch-icon.png         full white square (iOS rounds the corners itself)
    favicon.png                  64 px white rounded tile, the logo larger because it is shown small
    logo.png                     the logo on a transparent background, for the page header (the page draws the tile)
"""
import os

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ICONS_DIR = os.path.join(HERE, "icons")
SOURCE = os.path.join(ICONS_DIR, "logo-source.png")
WHITE = (255, 255, 255)
UPSCALE = 10      # source pixel -> master pixels
SUPERSAMPLE = 4   # tiles are drawn this much larger, then reduced, so their rounded corners are smooth

ICONS = {  # file: (size, logo height as a share of the icon, rounded tile)
    "icon-192.png": (192, 0.76, True),
    "icon-512.png": (512, 0.76, True),
    "icon-maskable.png": (512, 0.58, False),   # the logo's corners stay inside the 80 % safe circle
    "apple-touch-icon.png": (180, 0.70, False),
    "favicon.png": (64, 0.84, True),
}
HEADER_LOGO_HEIGHT = 160  # px; shown at about 28 px, so this covers 3x screens with room to spare


def master_logo(path=SOURCE):
    """The logo redrawn at UPSCALE times its size, cropped to the artwork, on a transparent background."""
    src = Image.open(path).convert("RGBA")
    flat = Image.new("RGBA", src.size, WHITE + (255,))
    flat.alpha_composite(src)
    flat = flat.convert("RGB")
    rgb = np.asarray(flat, dtype=np.float32)
    r, b = rgb[..., 0], rgb[..., 2]
    teal = np.median(rgb[(r < 90) & (b > r + 30)], axis=0)
    orange = np.median(rgb[(r > 200) & (r - b > 120)], axis=0)
    inks = [np.array(WHITE, dtype=np.float32), teal, orange]

    ink = np.abs(rgb - 255).max(axis=2) > 20
    ys, xs = np.nonzero(ink)
    m = 3
    box = (max(int(xs.min()) - m, 0), max(int(ys.min()) - m, 0),
           min(int(xs.max()) + m + 1, flat.width), min(int(ys.max()) + m + 1, flat.height))
    crop = flat.crop(box)
    big = np.asarray(crop.resize((crop.width * UPSCALE, crop.height * UPSCALE), Image.BICUBIC), dtype=np.float32)

    dist = np.stack([((big - c) ** 2).sum(axis=2) for c in inks])
    nearest = dist.argmin(axis=0)
    out = np.zeros(big.shape[:2] + (4,), dtype=np.uint8)
    for i in (1, 2):
        out[nearest == i, :3] = np.clip(inks[i].round(), 0, 255).astype(np.uint8)
        out[nearest == i, 3] = 255
    logo = Image.fromarray(out, "RGBA")
    return logo.crop(logo.getbbox())


def fit(logo, height):
    """The logo scaled to the given height, keeping its proportions."""
    return logo.resize((max(1, round(logo.width * height / logo.height)), height), Image.LANCZOS)


def tile(logo, size, share, rounded):
    """A white square icon, rounded with transparent corners or full-bleed, with the logo centred."""
    s = size * SUPERSAMPLE
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    if rounded:
        draw.rounded_rectangle([0, 0, s - 1, s - 1], radius=round(s * 0.22), fill=WHITE + (255,))
    else:
        draw.rectangle([0, 0, s - 1, s - 1], fill=WHITE + (255,))
    art = fit(logo, round(s * share))
    im.alpha_composite(art, ((s - art.width) // 2, (s - art.height) // 2))
    return im.resize((size, size), Image.LANCZOS)


def main():
    logo = master_logo()
    for name, (size, share, rounded) in ICONS.items():
        p = os.path.join(ICONS_DIR, name)
        tile(logo, size, share, rounded).save(p, "PNG", optimize=True)
        print(f"Created {p} ({size}x{size})")
    p = os.path.join(ICONS_DIR, "logo.png")
    header = fit(logo, HEADER_LOGO_HEIGHT)
    header.save(p, "PNG", optimize=True)
    print(f"Created {p} ({header.width}x{header.height})")


if __name__ == "__main__":
    main()
