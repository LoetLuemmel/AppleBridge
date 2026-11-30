"""High-key ("StuffIt Expander" lighting) variant of the SE/30 + Bay Bridge photo icon.

usage: photo_light.py <se30.jpg> <haer_tower.jpg> <out_dir>
Writes src.png, i32.png/i16.png (system palette), sheet.png and photo_icon_light.r (custom icon -16455).
"""
import os, sys
import os as _os
import importlib.util
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps, ImageEnhance

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("pc", os.path.join(HERE, "photo_compose.py"))
pc = importlib.util.module_from_spec(spec); spec.loader.exec_module(pc)
pi = pc.pi
S = 512

# SE/30 silhouette in the 250x259 thumbnail (hand-traced): excludes the photo's floor shadow
SE30_POLY = [(32, 36), (98, 22), (215, 21), (221, 30), (222, 172), (225, 186), (213, 213),
             (96, 233), (36, 205), (32, 190)]


def se30_layer(path):
    im = Image.open(path).convert("RGB")
    flood = pc.cutout_on_white(im)
    poly = Image.new("L", im.size, 0)
    fx, fy = im.size[0] / 250, im.size[1] / 259             # polygon traced on the 250x259 thumbnail
    ImageDraw.Draw(poly).polygon([(x * fx, y * fy) for x, y in SE30_POLY], fill=255)
    a = ImageChops.darker(flood, poly).point(lambda v: 255 if v > 100 else 0)
    box = a.getbbox(); im = im.crop(box); a = a.crop(box)
    # high key: neutral, cool platinum; dark screen becomes blue-grey glass
    lum = ImageOps.autocontrast(im.convert("L"), cutoff=1)
    if _os.environ.get("SE30", "cool") == "natural":    # natural platinum: neither khaki nor lavender-white
        g = float(_os.environ.get("SE30GAMMA", 0.85))      # < 0.85 lifts the case (the 16x16 needs it)
        lum = lum.point(lambda v: int(255 * (v / 255) ** g))
        col = ImageOps.colorize(lum, black=(35, 35, 45), mid=(178, 176, 166), white=(248, 246, 236))
        return col, a
    lum = lum.point(lambda v: int(255 * (v / 255) ** 0.75))                    # lift the mid-tones
    col = ImageOps.colorize(lum, black=(35, 40, 80), mid=(200, 200, 212), white=(255, 255, 255))
    return col, a


def bridge_layer(path):
    im = Image.open(path).convert("L")
    w, h = im.size
    im = im.crop((int(w * 0.30), int(h * 0.20), int(w * 0.98), int(h * 0.78)))
    blur = im.filter(ImageFilter.GaussianBlur(12))
    diff = ImageChops.subtract(blur, im)
    mask = diff.point(lambda v: 255 if v > 28 else 0)                                 # strong lines only: no hangers
    mask = mask.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))      # drop specks
    mask = mask.filter(ImageFilter.MaxFilter(15))                                      # bolder: cable survives 32 px
    rgb = Image.new("RGB", im.size, (30, 85, 210))                                   # light steel blue
    hl = mask.filter(ImageFilter.MinFilter(9))                                         # inner core -> highlight
    rgb.paste((120, 175, 255), (0, 0), hl)
    return rgb, mask


import os as _os
SCHEME = _os.environ.get("BRIDGE", "navy")
COLOURS = {"navy": ((0, 0, 70), (0, 30, 140), (60, 110, 230)),
           "gg": ((90, 10, 0), (205, 55, 20), (255, 140, 90)),
           "photo": ((0, 0, 70), (0, 30, 140), (60, 110, 230))}     # International Orange


def tube(canvas, alpha, draw_fn, width):
    """A shaded steel member: dark blue rim, blue body, light core line (light from the upper left)."""
    rim, body, core = COLOURS[SCHEME]
    for w, col in ((width, rim), (max(2, width - 12), body), (max(2, width // 4), core)):
        m = Image.new("L", (S, S), 0)
        draw_fn(ImageDraw.Draw(m), w)
        canvas.paste(col, (0, 0), m)
        if col == rim:
            alpha.paste(255, (0, 0), m)


def draw_bridge(canvas, alpha):
    tx, top, deck = 380, 40, 300
    def cable(d, w):
        pts = []
        for i in range(0, 101):                          # left half: tower top down to the deck at x=0
            t = i / 100; x = tx - t * tx; y = top + (deck - 40 - top) * (1 - (1 - t) ** 2)
            pts.append((x, y))
        d.line(pts, fill=255, width=w, joint="curve")
        pts = []
        for i in range(0, 101):                          # right half
            t = i / 100; x = tx + t * (512 - tx); y = top + (deck - 90 - top) * (1 - (1 - t) ** 2)
            pts.append((x, y))
        d.line(pts, fill=255, width=w, joint="curve")
    tube(canvas, alpha, lambda d, w: d.rectangle([0, deck - w // 2, 512, deck + w // 2], fill=255), 40)   # deck
    if SCHEME == "gg":                                   # Golden Gate: two legs, Art Deco portal struts
        for lx in (tx - 34, tx + 34):
            tube(canvas, alpha, lambda d, w, lx=lx: d.rectangle([lx - w // 2, top, lx + w // 2, deck + 60], fill=255), 26)
        for sy in (top + 10, top + 85, top + 160):
            tube(canvas, alpha, lambda d, w, sy=sy: d.rectangle([tx - 40, sy - w // 2, tx + 40, sy + w // 2], fill=255), 22)
    else:
        tube(canvas, alpha, lambda d, w: d.rectangle([tx - w // 2, top, tx + w // 2, deck + 60], fill=255), 36)  # tower
    tube(canvas, alpha, cable, 32)                                                                          # main cable


def compose(se30, tower):
    canvas = Image.new("RGB", (S, S), (255, 255, 255))
    alpha = Image.new("L", (S, S), 0)
    if _os.environ.get("SMALL"):                   # 16x16 source: only bold members survive, no photo detail
        tube(canvas, alpha, lambda d, w: d.rectangle([-10, 285 - w // 2, 522, 285 + w // 2], fill=255), 56)   # deck
        tube(canvas, alpha, lambda d, w: d.rectangle([190 - w // 2, 20, 190 + w // 2, 320], fill=255), 64)    # tower
        def cable16(d, w):
            for (x0, y0, x1, y1) in ((190, 40, -20, 190), (190, 40, 530, 230)):
                d.line([(x0, y0), (x1, y1)], fill=255, width=w)
        tube(canvas, alpha, cable16, 48)
    elif SCHEME == "photo":                        # version 1's bridge: the HAER photo, dark blue (photo_compose)
        b, bm = pc.bridge_layer(tower)
        sc = 560 / b.width
        b = b.resize((int(b.width * sc), int(b.height * sc)), Image.LANCZOS)
        bm = bm.resize(b.size, Image.LANCZOS)
        bx, by = 512 - b.width + 40, 40
        canvas.paste(b, (bx, by), bm)
        alpha.paste(bm, (bx, by))
        tw = int(_os.environ.get("TOWER", 0))      # strengthen the photo's thin tower (x 172, from y 45)
        if tw:
            tube(canvas, alpha, lambda d, w: d.rectangle([172 - w // 2, 45, 172 + w // 2, 320], fill=255), tw)
        cw = int(_os.environ.get("CABLE", 0))      # continuous main cable along the photo's path (sags slightly)
        if cw:
            def main_cable(d, w):
                for (x0, y0, x1, y1) in ((172, 62, -10, 140), (172, 62, 520, 198)):
                    pts = [(x0 + (x1 - x0) * t / 50, y0 + (y1 - y0) * t / 50 + 18 * (1 - (2 * t / 50 - 1) ** 2) * 0.5)
                           for t in range(51)]
                    d.line(pts, fill=255, width=w, joint="curve")
            tube(canvas, alpha, main_cable, cw)
    else:
        draw_bridge(canvas, alpha)                 # geometry after the HAER tower photo, drawn bold for 32 px
    m, ma = se30_layer(se30)
    sc = int(_os.environ.get("MH", 330)) / m.height     # MH=270, MY=189: the size and place the case has in version 1
    m = m.resize((int(m.width * sc), int(m.height * sc)), Image.LANCZOS)
    ma = ma.resize(m.size, Image.LANCZOS).point(lambda v: 255 if v > 128 else 0)
    mx, my = int(_os.environ.get("MX", 20)), int(_os.environ.get("MY", 512 - m.height - 20))
    full = Image.new("L", (S, S), 0); full.paste(ma, (mx, my))
    # dark rim on the SHADOW side only (bottom/right), as the light comes from the upper left
    shifted = ImageChops.offset(full, 12, 12)
    rim = ImageChops.subtract(shifted, full)
    canvas.paste((45, 45, 80), (0, 0), rim)
    canvas.paste(m, (mx, my), ma)
    # specular highlight on the upper-left of the case
    spot = Image.new("L", (S, S), 0)
    ImageDraw.Draw(spot).ellipse([mx - 40, my - 60, mx + 150, my + 100], fill=70)
    spot = ImageChops.darker(spot.filter(ImageFilter.GaussianBlur(40)), full)
    canvas.paste((255, 255, 255), (0, 0), spot)
    alpha = ImageChops.lighter(alpha, ImageChops.lighter(full, rim))
    out = canvas.convert("RGBA"); out.putalpha(alpha)
    return out


def icon(src, n):
    rgb = Image.new("RGB", src.size, (255, 255, 255)); rgb.paste(src, (0, 0), src)
    small = rgb.resize((n, n), Image.BOX).filter(ImageFilter.UnsharpMask(radius=0.6, percent=50, threshold=1))
    q = small.quantize(palette=pi.PAL_IMG, dither=Image.NONE).convert("RGB")
    mask = src.split()[3].resize((n, n), Image.BOX).point(lambda v: 255 if v > 60 else 0)
    return q, mask


def rez_text(src):
    idx = {c: i for i, c in enumerate(pi.PAL)}

    def build(n):
        q, mask = icon(src, n)
        ind, bw, mk = [], [], []
        for y in range(n):
            for x in range(n):
                m = 1 if mask.getpixel((x, y)) else 0
                c = q.getpixel((x, y))
                ind.append(idx[c] if m else 0)
                lum = 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2]
                bw.append(1 if (m and lum < 140) else 0); mk.append(m)

        def bits(a):
            return bytes(sum(b << (7 - k) for k, b in enumerate(a[i:i + 8])) for i in range(0, len(a), 8))
        return bytes(ind), bits(bw) + bits(mk)

    def rez(t, data):
        hx = data.hex().upper()
        lines = ['\t$"%s"' % ' '.join(hx[i:i + 4] for i in range(j, min(j + 32, len(hx)), 4)) for j in range(0, len(hx), 32)]
        return "data '%s' (-16455, purgeable) {\n%s\n};\n" % (t, "\n".join(lines))
    i8, icn = build(32); s8, ics = build(16)
    return ("/* photographic icon, high-key draft: SE/30 + Bay Bridge (HAER) */\n"
            + rez("icl8", i8) + rez("ICN#", icn) + rez("ics8", s8) + rez("ics#", ics))


if __name__ == "__main__":
    se30, tower, out = sys.argv[1:4]
    os.makedirs(out, exist_ok=True)
    src = compose(se30, tower)
    src.save(os.path.join(out, "src.png"))
    open(os.path.join(out, "photo_icon_light.r"), "w").write(rez_text(src))
    sheet = Image.new("RGB", (560, 300), (204, 204, 204))
    for k, n in enumerate((32, 16)):
        q, m = icon(src, n)
        q.save(os.path.join(out, "i%d.png" % n))
        sheet.paste(q.resize((n * 8, n * 8), Image.NEAREST), (10 + k * 280, 10), m.resize((n * 8, n * 8), Image.NEAREST))
        sheet.paste(q, (10 + k * 280, 270 - n), m)
    sheet.save(os.path.join(out, "sheet.png"))
    print("ok")
