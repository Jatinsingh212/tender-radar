"""Generate PWA icons (192x192, 512x512, apple-touch-icon, favicon) for Tender Radar."""
import os
import math
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ICONS_DIR = os.path.join(HERE, "icons")
os.makedirs(ICONS_DIR, exist_ok=True)


def draw_radar_icon(size: int) -> Image.Image:
    # 32-bit RGBA image
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)

    # Background squircle / rounded rect
    corner_radius = int(size * 0.22)
    bg_color = (15, 23, 42, 255)       # Slate 900
    border_color = (56, 189, 248, 160) # Sky 400
    draw.rounded_rectangle([0, 0, size - 1, size - 1], radius=corner_radius, fill=bg_color, outline=border_color, width=max(2, int(size * 0.02)))

    # Radar rings
    cx, cy = size / 2, size / 2
    radii = [size * 0.15, size * 0.27, size * 0.38]
    for r in radii:
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(30, 58, 138, 200), width=max(1, int(size * 0.015)))

    # Crosshairs
    arm = size * 0.40
    draw.line([cx - arm, cy, cx + arm, cy], fill=(37, 99, 235, 140), width=max(1, int(size * 0.012)))
    draw.line([cx, cy - arm, cx, cy + arm], fill=(37, 99, 235, 140), width=max(1, int(size * 0.012)))

    # Radar sweep sector (45-degree wedge)
    sweep_points = [(cx, cy)]
    start_angle = 310
    end_angle = 370
    for a in range(start_angle, end_angle + 1, 2):
        rad = math.radians(a)
        sweep_points.append((cx + arm * math.cos(rad), cy + arm * math.sin(rad)))
    sweep_points.append((cx, cy))
    draw.polygon(sweep_points, fill=(59, 130, 246, 60))

    # Tender Target Blips
    # Blip 1: Central Amber Target
    b1_x, b1_y = cx + size * 0.18, cy - size * 0.18
    b_r1 = max(3, int(size * 0.035))
    draw.ellipse([b1_x - b_r1 * 2, b1_y - b_r1 * 2, b1_x + b_r1 * 2, b1_y + b_r1 * 2], fill=(245, 158, 11, 80))
    draw.ellipse([b1_x - b_r1, b1_y - b_r1, b1_x + b_r1, b1_y + b_r1], fill=(251, 191, 36, 255))

    # Blip 2: Emerald Blip (Active open tender)
    b2_x, b2_y = cx - size * 0.22, cy + size * 0.12
    b_r2 = max(2, int(size * 0.025))
    draw.ellipse([b2_x - b_r2 * 2, b2_y - b_r2 * 2, b2_x + b_r2 * 2, b2_y + b_r2 * 2], fill=(16, 185, 129, 80))
    draw.ellipse([b2_x - b_r2, b2_y - b_r2, b2_x + b_r2, b2_y + b_r2], fill=(52, 211, 153, 255))

    # Blip 3: Cyan Blip
    b3_x, b3_y = cx - size * 0.08, cy - size * 0.28
    b_r3 = max(2, int(size * 0.02))
    draw.ellipse([b3_x - b_r3, b3_y - b_r3, b3_x + b_r3, b3_y + b_r3], fill=(56, 189, 248, 240))

    # Center Pulse
    c_r = max(4, int(size * 0.045))
    draw.ellipse([cx - c_r * 1.6, cy - c_r * 1.6, cx + c_r * 1.6, cy + c_r * 1.6], fill=(59, 130, 246, 120))
    draw.ellipse([cx - c_r, cy - c_r, cx + c_r, cy + c_r], fill=(255, 255, 255, 255))

    return im


def full_bleed(size: int, content_scale: float) -> Image.Image:
    """Opaque square icon: platforms (Android adaptive icons, iOS) apply their own mask, so no transparent corners.
    Maskable icons keep the artwork inside the central safe zone (80% circle) -> content_scale ~0.72."""
    im = Image.new("RGBA", (size, size), (15, 23, 42, 255))
    inner = int(size * content_scale)
    art = draw_radar_icon(inner)
    im.alpha_composite(art, ((size - inner) // 2, (size - inner) // 2))
    return im


def main():
    sizes = {
        "icon-192.png": 192,
        "icon-512.png": 512,
        "apple-touch-icon.png": 180,
        "favicon.png": 64,
        "icon-maskable.png": 512,
    }
    special = {"icon-maskable.png": 0.72, "apple-touch-icon.png": 0.92}
    for filename, s in sizes.items():
        img = full_bleed(s, special[filename]) if filename in special else draw_radar_icon(s)
        p = os.path.join(ICONS_DIR, filename)
        img.save(p, "PNG")
        print(f"Created {p} ({s}x{s})")


if __name__ == "__main__":
    main()
