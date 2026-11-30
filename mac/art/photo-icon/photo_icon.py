"""Photographic-style icon experiment: render a shaded scene at 512 px, shrink to 32/16, map to the
Mac's 8-bit system palette (the way Photoshop's own icon looks: a picture, shrunk).

usage: photo_icon.py out_dir
Writes src_daemon.png (512), and a comparison sheet sheet.png with variants:
  A  area-average shrink, nearest system colour
  B  area-average shrink + light sharpen, nearest system colour
  C  as A but Floyd-Steinberg dither to the system palette
"""
import os, sys
from PIL import Image, ImageDraw, ImageFilter, ImageChops

S = 512


def system_palette():
    lv = [0xFF, 0xCC, 0x99, 0x66, 0x33, 0x00]
    pal = [(r, g, b) for r in lv for g in lv for b in lv][:215]          # cube, black (index 215) dropped here
    ramp = [0xEE, 0xDD, 0xBB, 0xAA, 0x88, 0x77, 0x55, 0x44, 0x22, 0x11]
    pal += [(v, 0, 0) for v in ramp] + [(0, v, 0) for v in ramp] + [(0, 0, v) for v in ramp] + [(v, v, v) for v in ramp]
    pal += [(0, 0, 0)]
    assert len(pal) == 256
    return pal


PAL = system_palette()
PAL_IMG = Image.new("P", (1, 1))
PAL_IMG.putpalette([c for rgb in PAL for c in rgb])


def vgrad(w, h, top, bot):
    g = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(g)
    for y in range(h):
        t = y / max(1, h - 1)
        d.line([(0, y), (w, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bot)))
    return g


def hgrad(w, h, left, right):
    return vgrad(h, w, left, right).rotate(90, expand=True).transpose(Image.FLIP_TOP_BOTTOM)


def paste_shape(canvas, fill_img, mask):
    canvas.paste(fill_img, (0, 0), mask)


def shadow(canvas, mask, dx=10, dy=14, blur=14, strength=110):
    sh = Image.new("L", (S, S), 0)
    sh.paste(mask.point(lambda v: strength if v else 0), (dx, dy))
    sh = sh.filter(ImageFilter.GaussianBlur(blur))
    canvas.paste((40, 40, 50), (0, 0), sh)


def render_daemon():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    base = Image.new("RGB", (S, S), (255, 255, 255))
    alpha = Image.new("L", (S, S), 0)

    def shape(draw_fn):
        m = Image.new("L", (S, S), 0)
        draw_fn(ImageDraw.Draw(m))
        return m

    # ---- compact Mac (left), beige plastic with light from the upper left
    mac_body = shape(lambda d: d.rounded_rectangle([30, 150, 205, 420], 22, fill=255))
    mac_foot = shape(lambda d: d.rounded_rectangle([45, 405, 190, 440], 8, fill=255))
    # ---- tower server (right), darker grey
    srv = shape(lambda d: d.rounded_rectangle([330, 120, 480, 440], 14, fill=255))
    for m in (mac_body, mac_foot, srv):
        shadow(base, m)
    paste_shape(base, hgrad(S, S, (255, 250, 215), (200, 190, 140)), mac_body)
    paste_shape(base, hgrad(S, S, (215, 205, 160), (150, 140, 100)), mac_foot)
    paste_shape(base, hgrad(S, S, (160, 162, 175), (70, 72, 85)), srv)
    d = ImageDraw.Draw(base)
    # Mac screen: dark glass with a soft reflection and a blue glow
    d.rounded_rectangle([58, 178, 178, 290], 10, fill=(30, 34, 48))
    scr = Image.new("L", (S, S), 0)
    ImageDraw.Draw(scr).rounded_rectangle([66, 186, 170, 282], 8, fill=255)
    paste_shape(base, vgrad(S, S, (90, 140, 210), (25, 45, 95)), scr)
    refl = Image.new("L", (S, S), 0)
    ImageDraw.Draw(refl).polygon([(70, 190), (130, 190), (82, 260), (70, 260)], fill=70)
    base.paste((255, 255, 255), (0, 0), refl.filter(ImageFilter.GaussianBlur(4)))
    d.rectangle([70, 330, 140, 338], fill=(120, 110, 90))                   # floppy slot
    d.line([(36, 156), (198, 156)], fill=(255, 252, 240), width=3)          # top highlight
    # server: drive bays and a green LED
    for y in (160, 205, 250):
        d.rounded_rectangle([352, y, 458, y + 32], 4, fill=(70, 72, 82))
        d.line([(356, y + 4), (454, y + 4)], fill=(140, 142, 152), width=2)
    d.ellipse([440, 395, 456, 411], fill=(40, 220, 70))
    glow = Image.new("L", (S, S), 0)
    ImageDraw.Draw(glow).ellipse([430, 385, 466, 421], fill=120)
    base.paste((120, 255, 140), (0, 0), glow.filter(ImageFilter.GaussianBlur(8)))
    d.line([(336, 126), (474, 126)], fill=(220, 222, 230), width=3)
    # ---- the blue arch bridge between them, steel tube with a highlight
    arch = Image.new("L", (S, S), 0)
    ad = ImageDraw.Draw(arch)
    ad.arc([150, 60, 390, 380], 200, 340, fill=255, width=34)
    deck = Image.new("L", (S, S), 0)
    ImageDraw.Draw(deck).rectangle([170, 232, 345, 254], fill=255)
    hang = Image.new("L", (S, S), 0)
    hd = ImageDraw.Draw(hang)
    for x in (205, 240, 275, 310):
        hd.line([(x, 120 if x in (240, 275) else 150), (x, 236)], fill=255, width=7)
    for m in (arch, deck, hang):
        shadow(base, m, 6, 9, 8, 90)
    paste_shape(base, vgrad(S, S, (110, 170, 255), (10, 60, 170)), hang)
    paste_shape(base, vgrad(S, S, (120, 180, 255), (0, 50, 160)), arch)
    paste_shape(base, vgrad(S, S, (90, 150, 240), (0, 40, 130)), deck)
    hl = Image.new("L", (S, S), 0)
    ImageDraw.Draw(hl).arc([163, 73, 377, 367], 210, 330, fill=170, width=5)
    base.paste((235, 245, 255), (0, 0), hl.filter(ImageFilter.GaussianBlur(2)))

    for m in (mac_body, mac_foot, srv, arch, deck, hang):
        alpha = ImageChops.lighter(alpha, m)
    edge = ImageChops.subtract(alpha.filter(ImageFilter.MaxFilter(17)), alpha)
    base.paste((25, 25, 35), (0, 0), edge)
    alpha = alpha.filter(ImageFilter.MaxFilter(17))
    img = base.convert("RGBA")
    img.putalpha(alpha)
    return img


def to_icon(src, n, sharpen=False, dither=False):
    rgb = Image.new("RGB", src.size, (255, 255, 255))
    rgb.paste(src, (0, 0), src)
    small = rgb.resize((n, n), Image.BOX)
    if sharpen:
        small = small.filter(ImageFilter.UnsharpMask(radius=0.6, percent=60, threshold=1))
    q = small.quantize(palette=PAL_IMG, dither=Image.FLOYDSTEINBERG if dither else Image.NONE)
    mask = src.split()[3].resize((n, n), Image.BOX).point(lambda v: 255 if v > 90 else 0)
    out = q.convert("RGB")
    white = Image.new("RGB", (n, n), (255, 255, 255))
    white.paste(out, (0, 0), mask)
    return white, len(set(q.getdata()))


if __name__ == "__main__":
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    src = render_daemon()
    src.save(os.path.join(out, "src_daemon.png"))
    variants = [("A", dict()), ("B", dict(sharpen=True)), ("C", dict(dither=True))]
    sheet = Image.new("RGB", (40 + 3 * 300, 520), (200, 200, 200))
    d = ImageDraw.Draw(sheet)
    for k, (name, kw) in enumerate(variants):
        i32, c32 = to_icon(src, 32, **kw)
        i16, c16 = to_icon(src, 16, **kw)
        x = 20 + k * 300
        sheet.paste(i32.resize((256, 256), Image.NEAREST), (x, 20))
        sheet.paste(i32, (x, 300)); sheet.paste(i16, (x + 50, 308))
        sheet.paste(i32.resize((64, 64), Image.NEAREST), (x + 90, 290))
        d.text((x, 370), "%s  32x32: %d colours, 16x16: %d" % (name, c32, c16), fill=(0, 0, 0))
        i32.save(os.path.join(out, "daemon32_%s.png" % name)); i16.save(os.path.join(out, "daemon16_%s.png" % name))
    sheet.paste(src.convert("RGB").resize((128, 128), Image.LANCZOS), (20, 390))
    d.text((160, 450), "source (512 px, shown 128)", fill=(0, 0, 0))
    sheet.save(os.path.join(out, "sheet.png"))
    print("ok")
