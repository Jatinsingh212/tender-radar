"""CAPTCHA images: decode, composite on white, and check that an image really carries a CAPTCHA (plan Phase 3 item 5;
STATEGEP-1, STATEGEP-2, CML-1, CPPP-11).

NIC-GeP CAPTCHAs are small transparent PNGs (about 740-860 bytes) whose glyphs live only in the alpha channel. The
old checks threw away every image under 1,500 bytes, so no real NIC CAPTCHA ever reached a solver, and the serverless
path converted RGBA straight to RGB, which turns the transparent background black under black glyphs. Here an image
counts as a CAPTCHA when it decodes, is wide enough, and has a plausible share of dark pixels once composited on
white; its size in bytes no longer matters.

Only Pillow is needed (no solver, no network), so the fetchers and the tests can use it anywhere.
"""
import io

MIN_WIDTH = 100     # every real NIC and CPPP CAPTCHA is wider than this
INK_MIN = 0.02      # a blank placeholder composites to (almost) no dark pixels
INK_MAX = 0.50      # a black or noise image is mostly dark
DARK_LEVEL = 128    # grey level below which a pixel counts as ink


def load_captcha(data):
    """The image in `data` (bytes) as an RGB PIL image, with any transparency composited on white, so the glyphs of
    a transparent PNG stay visible. Raises on bytes that are not an image."""
    from PIL import Image
    img = Image.open(io.BytesIO(data))
    img.load()  # read the pixels now: compositing a lazily opened image can lose the glyphs
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        img = img.convert("RGBA")
        img = Image.alpha_composite(Image.new("RGBA", img.size, (255, 255, 255, 255)), img)
    return img.convert("RGB")


def check_captcha(data):
    """(ok, info) for CAPTCHA image bytes. info: bytes, width, height, ink (share of dark pixels after compositing)
    and, when not ok, reason: why this is not a usable CAPTCHA. Never raises."""
    info = {"bytes": len(data or b""), "width": 0, "height": 0, "ink": 0.0, "reason": ""}
    if not data:
        info["reason"] = "no image"
        return False, info
    try:
        img = load_captcha(data)
    except Exception as e:
        info["reason"] = f"not an image ({type(e).__name__})"
        return False, info
    w, h = img.size
    hist = img.convert("L").histogram()
    info.update(width=w, height=h, ink=round(sum(hist[:DARK_LEVEL]) / max(w * h, 1), 4))
    if w < MIN_WIDTH:
        info["reason"] = f"too narrow ({w} px)"
    elif info["ink"] < INK_MIN:
        info["reason"] = f"blank (ink {info['ink']:.3f})"
    elif info["ink"] > INK_MAX:
        info["reason"] = f"mostly dark (ink {info['ink']:.3f})"
    return not info["reason"], info


def describe(info):
    """A short text for an info dict from check_captcha(), for error messages and progress lines."""
    size = f"{info.get('width', 0)}x{info.get('height', 0)} px" if info.get("width") else "no picture"
    text = f"{info.get('bytes', 0)} bytes, {size}, ink {float(info.get('ink') or 0):.3f}"
    return text + (f": {info['reason']}" if info.get("reason") else "")
