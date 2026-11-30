"""The daemon icon's composite at publication size: the same scene as the shipped 32x32 ("version 9"), drawn at
any size instead of 512 px.

usage: uv run --with pillow --with numpy --with scipy python photo_hires.py <se30.jpg> <haer_tower.jpg> <out_dir> [size]
       (size default 1024; CLEAN=0 keeps the bridge layer exactly as the 32x32 icon gets it)

photo_light.py composes on a 512 px canvas with its coordinates written for that canvas; this draws the same
layers with every canvas coordinate, width and blur scaled by size/512, so nothing is enlarged after the fact.
The limit is the sources: the SE/30 photo is 1024x1062 (the case is drawn at 270/512 of the height, so it holds
up to ~1900 px), the HAER tower 960x763 (its crop is 653 px wide and drawn at 560/512 of the width, so it is
slightly enlarged above ~600 px - it is a recoloured silhouette, which takes that well). 1024 px is the largest
macOS icon size and the honest ceiling; above it, only the drawn members gain detail.

Writes: AppleBridge-icon-<size>.png (transparent), AppleBridge-icon-<size>-white.png (on white).
The artwork is CC BY-SA 2.5 - see ATTRIBUTION.md.
"""
import importlib.util
import os
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("SE30", "natural")
spec = importlib.util.spec_from_file_location("pl", os.path.join(HERE, "photo_light.py"))
pl = importlib.util.module_from_spec(spec); spec.loader.exec_module(pl)
pc = pl.pc

# version 9, as in README.md: BRIDGE=photo SE30=natural MX=61 MY=189 MH=270 TOWER=30 CABLE=24
MX, MY, MH, TOWER, CABLE = 61, 189, 270, 30, 24
RIM, BODY, CORE = pl.COLOURS["photo"]
CLEAN = os.environ.get("CLEAN", "1") != "0"     # 0: the bridge layer exactly as the 32x32 icon gets it


def clean_mask(mask, min_area=900):
    """The bridge mask for a LARGE rendering: drop the isolated specks (hanger remnants a 32 px icon averages
    away, which show as stray squares when enlarged), keep the members. In the photo's own pixels."""
    import numpy as np
    from scipy import ndimage
    a = np.array(mask) > 127
    lab, n = ndimage.label(a)
    sizes = ndimage.sum(a, lab, range(1, n + 1))
    keep = np.isin(lab, [i + 1 for i, s in enumerate(sizes) if s >= min_area])
    return Image.fromarray((keep * 255).astype("uint8"))


def compose(se30, tower, size):
    k = size / 512
    S = size
    canvas = Image.new("RGB", (S, S), (255, 255, 255))
    alpha = Image.new("L", (S, S), 0)

    def tube(draw_fn, width):
        for w, col in ((width, RIM), (max(2, width - 12 * k), BODY), (max(2, width / 4), CORE)):
            m = Image.new("L", (S, S), 0)
            draw_fn(ImageDraw.Draw(m), int(w))
            canvas.paste(col, (0, 0), m)
            if col == RIM:
                alpha.paste(255, (0, 0), m)

    # the HAER bridge, recoloured (pc.bridge_layer works in the photo's own pixels)
    b, bm = pc.bridge_layer(tower)
    if CLEAN:
        bm = clean_mask(bm)
    sc = 560 * k / b.width
    b = b.resize((round(b.width * sc), round(b.height * sc)), Image.LANCZOS)
    bm = bm.resize(b.size, Image.LANCZOS)
    if CLEAN:                                       # smooth edges at the target size, not the source's blocks
        bm = bm.filter(ImageFilter.GaussianBlur(3 * k)).point(lambda v: 255 if v > 110 else 0) \
               .filter(ImageFilter.GaussianBlur(0.7 * k))
        b = b.filter(ImageFilter.GaussianBlur(2.5 * k))     # the steel's square MinFilter texture, softened
    bx, by = S - b.width + round(40 * k), round(40 * k)
    canvas.paste(b, (bx, by), bm)
    alpha.paste(bm, (bx, by))
    tx = 172 * k
    tube(lambda d, w: d.rectangle([tx - w // 2, 45 * k, tx + w // 2, 320 * k], fill=255), TOWER * k)

    def main_cable(d, w):
        for (x0, y0, x1, y1) in ((172, 62, -10, 140), (172, 62, 520, 198)):
            pts = [((x0 + (x1 - x0) * t / 50) * k, (y0 + (y1 - y0) * t / 50 + 9 * (1 - (2 * t / 50 - 1) ** 2)) * k)
                   for t in range(51)]
            d.line(pts, fill=255, width=w, joint="curve")
    tube(main_cable, CABLE * k)

    # the SE/30 in front
    m, ma = pl.se30_layer(se30)
    sc = MH * k / m.height
    m = m.resize((round(m.width * sc), round(m.height * sc)), Image.LANCZOS)
    ma = ma.resize(m.size, Image.LANCZOS).point(lambda v: 255 if v > 128 else 0)
    mx, my = round(MX * k), round(MY * k)
    full = Image.new("L", (S, S), 0); full.paste(ma, (mx, my))
    off = round(12 * k)
    rim = ImageChops.subtract(ImageChops.offset(full, off, off), full)    # shadow side only (light: upper left)
    canvas.paste((45, 45, 80), (0, 0), rim)
    canvas.paste(m, (mx, my), ma)
    spot = Image.new("L", (S, S), 0)
    ImageDraw.Draw(spot).ellipse([mx - 40 * k, my - 60 * k, mx + 150 * k, my + 100 * k], fill=70)
    spot = ImageChops.darker(spot.filter(ImageFilter.GaussianBlur(40 * k)), full)
    canvas.paste((255, 255, 255), (0, 0), spot)
    alpha = ImageChops.lighter(alpha, ImageChops.lighter(full, rim))
    out = canvas.convert("RGBA"); out.putalpha(alpha)
    return out


if __name__ == "__main__":
    se30, tower, out = sys.argv[1:4]
    size = int(sys.argv[4]) if len(sys.argv) > 4 else 1024
    os.makedirs(out, exist_ok=True)
    img = compose(se30, tower, size)
    img.save(os.path.join(out, f"AppleBridge-icon-{size}.png"), optimize=True)
    flat = Image.new("RGB", img.size, (255, 255, 255)); flat.paste(img, (0, 0), img)
    flat.save(os.path.join(out, f"AppleBridge-icon-{size}-white.png"), optimize=True)
    print("ok", size)
