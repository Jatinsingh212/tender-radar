"""Test-time augmentation views: slightly altered copies of a CAPTCHA that a model also reads and votes on."""
from PIL import Image, ImageChops, ImageFilter, ImageOps


def _bg(img):
    corners = [(0, 0), (img.width - 1, 0), (0, img.height - 1), (img.width - 1, img.height - 1)]
    return tuple(int(sum(c) / len(c)) for c in zip(*[img.getpixel(p) for p in corners]))


def shrink(img, s=0.9):
    w, h = img.size
    out = Image.new("RGB", (w, h), _bg(img))
    small = img.resize((int(w * s), int(h * s)), Image.BICUBIC)
    out.paste(small, ((w - small.width) // 2, (h - small.height) // 2))
    return out


def shift_white(img, dx=4):
    """Shift right by dx pixels, filling the gap with white (no wrap-around stroke)."""
    w, h = img.size
    out = Image.new("RGB", (w, h), (255, 255, 255))
    out.paste(img.crop((0, 0, max(0, w - dx), h)), (dx, 0))
    return out


VIEWS = {
    "orig": lambda im: im,
    "shrink": shrink,
    "contrast": lambda im: ImageOps.autocontrast(im, cutoff=2),
    "shift": shift_white,
    "smooth": lambda im: im.filter(ImageFilter.MedianFilter(3)),
}


def view(img, name):
    if not isinstance(img, Image.Image):
        img = Image.open(img)
    try:
        img.load()  # force pixel read before any conversion
    except Exception:
        pass
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in getattr(img, "info", {})):
        try:
            rgba = img.convert("RGBA")
            img = Image.alpha_composite(Image.new("RGBA", rgba.size, (255, 255, 255, 255)), rgba)
        except Exception:
            pass
    return VIEWS[name](img.convert("RGB"))
