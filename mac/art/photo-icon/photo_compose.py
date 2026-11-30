"""Draft: SE/30 photo + HAER Bay Bridge tower photo -> 512 px composite -> 32/16 system-palette icons.

usage: photo_compose.py <se30.jpg> <haer_tower.jpg> <out_dir>
Local experiment only: the SE/30 photo is a web thumbnail of unknown licence.
"""
import os, sys
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps
import importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("pi", os.path.join(HERE, "photo_icon.py"))
pi = importlib.util.module_from_spec(spec); spec.loader.exec_module(pi)
S = 512


def cutout_on_white(im, thresh=250):
    """Alpha for an object photographed on (near) white: flood the background from the border.
    Background = every channel >= thresh (pure white); the beige case is below that in blue."""
    r, g_, b = im.split()
    g = ImageChops.darker(ImageChops.darker(r, g_), b)
    bg = g.point(lambda v: 255 if v >= thresh else 0)
    w, h = g.size
    seed = Image.new("L", (w + 2, h + 2), 255)          # border = background
    seed.paste(bg, (1, 1))
    ImageDraw.floodfill(seed, (0, 0), 128)                       # background connected to the border
    bgmask = seed.crop((1, 1, w + 1, h + 1)).point(lambda v: 255 if v == 128 else 0)
    alpha = ImageOps.invert(bgmask).filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.8))
    return alpha


def bridge_layer(path, tint=(70, 120, 200)):
    im = Image.open(path).convert("L")
    w, h = im.size
    im = im.crop((int(w * 0.30), int(h * 0.20), int(w * 0.98), int(h * 0.78)))   # tower + cable + deck
    # structure = darker than the smooth sky; keep thin cables with a local-contrast mask
    blur = im.filter(ImageFilter.GaussianBlur(12))
    diff = ImageChops.subtract(blur, im)                          # dark detail against its surroundings
    mask = diff.point(lambda v: 255 if v > 10 else 0).filter(ImageFilter.MaxFilter(3))
    mask = mask.filter(ImageFilter.MaxFilter(11)).filter(ImageFilter.MinFilter(3))   # bold enough for 32 px
    im = ImageChops.darker(im, im.filter(ImageFilter.MinFilter(9)))                  # thicken the dark steel
    # steel tone: grey photo, multiplied with our blue
    rgb = ImageOps.colorize(ImageOps.autocontrast(im, cutoff=1), black=(10, 25, 60), white=tint)
    return rgb, mask


def compose(se30, tower):
    canvas = Image.new("RGB", (S, S), (255, 255, 255))
    alpha = Image.new("L", (S, S), 0)
    # bridge behind, right, large
    b, bm = bridge_layer(tower)
    scale = 560 / b.width
    b = b.resize((int(b.width * scale), int(b.height * scale)), Image.LANCZOS)
    bm = bm.resize(b.size, Image.LANCZOS)
    bx, by = 512 - b.width + 40, 40
    canvas.paste(b, (bx, by), bm)
    alpha.paste(bm, (bx, by))
    # SE/30 in front, left
    m = Image.open(se30).convert("RGB")
    ma = cutout_on_white(m)
    box = ma.getbbox(); m = m.crop(box); ma = ma.crop(box)
    sc = 330 / m.height
    m = m.resize((int(m.width * sc), int(m.height * sc)), Image.LANCZOS)
    ma = ma.resize(m.size, Image.LANCZOS)
    m = ImageOps.autocontrast(m, cutoff=1)
    # platinum on white vanishes at 32 px: darken the body towards a beige the palette has (CCCC99 / 999966)
    m = Image.blend(m, Image.new("RGB", m.size, (150, 140, 100)), 0.35)
    ma = ma.point(lambda v: 255 if v > 100 else 0)
    mx, my = 20, 512 - m.height - 20
    sh = Image.new("L", (S, S), 0); sh.paste(ma, (mx + 12, my + 10)); sh = sh.filter(ImageFilter.GaussianBlur(10))
    canvas.paste((60, 60, 70), (0, 0), sh.point(lambda v: v * 0.5))
    ring = ImageChops.subtract(ma.filter(ImageFilter.MaxFilter(15)), ma)       # dark outline, ~1 px at 32
    canvas.paste((20, 20, 30), (mx, my), ring)
    canvas.paste(m, (mx, my), ma)
    ma = ma.filter(ImageFilter.MaxFilter(15))
    alpha = ImageChops.lighter(alpha, ma.resize(ma.size) if False else Image.new("L", (S, S), 0))
    full = Image.new("L", (S, S), 0); full.paste(ma, (mx, my)); alpha = ImageChops.lighter(alpha, full)
    out = canvas.convert("RGBA"); out.putalpha(alpha)
    return out


if __name__ == "__main__":
    se30, tower, out = sys.argv[1:4]
    os.makedirs(out, exist_ok=True)
    src = compose(se30, tower)
    src.save(os.path.join(out, "src.png"))
    sheet = Image.new("RGB", (40 + 3 * 300, 540), (200, 200, 200))
    d = ImageDraw.Draw(sheet)
    for k, (name, kw) in enumerate((("A", {}), ("B", dict(sharpen=True)), ("C", dict(dither=True)))):
        i32, c32 = pi.to_icon(src, 32, **kw)
        i16, c16 = pi.to_icon(src, 16, **kw)
        x = 20 + k * 300
        sheet.paste(i32.resize((256, 256), Image.NEAREST), (x, 20))
        sheet.paste(i32, (x, 300)); sheet.paste(i16, (x + 50, 308))
        sheet.paste(i32.resize((64, 64), Image.NEAREST), (x + 90, 290))
        d.text((x, 370), "%s  32: %d colours, 16: %d" % (name, c32, c16), fill=(0, 0, 0))
        i32.save(os.path.join(out, "i32_%s.png" % name)); i16.save(os.path.join(out, "i16_%s.png" % name))
    flat = Image.new("RGB", (S, S), (255, 255, 255)); flat.paste(src, (0, 0), src)
    sheet.paste(flat.resize((140, 140), Image.LANCZOS), (20, 390))
    d.text((170, 450), "composite (512 px, shown 140)", fill=(0, 0, 0))
    sheet.save(os.path.join(out, "sheet.png"))
    print("ok")
