"""The SHIPPED icons, pixel for pixel, enlarged for print and screens: from mac/AppleBridge_icon.r, not re-rendered.

usage: uv run --with pillow python pixel_renders.py <out_dir> [scale32] [scale16]     (default 32 and 64 -> 1024 px)

Each pixel becomes a scale x scale block (nearest neighbour), so what a reader sees is exactly what the Finder
draws: the 8-bit icons in the Macintosh system palette, the 1-bit ones in black, all with their masks as
transparency. Writes icl8-32px-x<s>.png, ICN-32px-x<s>.png, ics8-16px-x<s>.png, ics-16px-x<s>.png and a
side-by-side sheet. The artwork is CC BY-SA 2.5 - see ATTRIBUTION.md.
"""
import importlib.util
import os
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..", "..")
sys.path.insert(0, os.path.join(ROOT, "host"))
import kit_icon  # noqa: E402  (the parser for mac/AppleBridge_icon.r)

spec = importlib.util.spec_from_file_location("pi", os.path.join(HERE, "photo_icon.py"))
pi = importlib.util.module_from_spec(spec); spec.loader.exec_module(pi)


def bits(data, n):
    row = n // 8
    return [[(data[y * row + x // 8] >> (7 - x % 8)) & 1 for x in range(n)] for y in range(n)]


def render(n, colour, onebit, scale):
    """(colour image, 1-bit image), RGBA, each pixel a scale x scale block, mask -> alpha."""
    icon, mask = bits(onebit[:n * n // 8], n), bits(onebit[n * n // 8:], n)
    c = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    b = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    for y in range(n):
        for x in range(n):
            if mask[y][x]:
                c.putpixel((x, y), pi.PAL[colour[y * n + x]] + (255,))
                b.putpixel((x, y), (0, 0, 0, 255) if icon[y][x] else (255, 255, 255, 255))
    return c.resize((n * scale, n * scale), Image.NEAREST), b.resize((n * scale, n * scale), Image.NEAREST)


if __name__ == "__main__":
    out = sys.argv[1]
    s32 = int(sys.argv[2]) if len(sys.argv) > 2 else 32
    s16 = int(sys.argv[3]) if len(sys.argv) > 3 else 64
    os.makedirs(out, exist_ok=True)
    fam = kit_icon.icon_family()
    c32, b32 = render(32, fam["icl8"], fam["ICN#"], s32)
    c16, b16 = render(16, fam["ics8"], fam["ics#"], s16)
    for img, name in ((c32, f"icl8-32px-x{s32}"), (b32, f"ICN-32px-x{s32}"),
                      (c16, f"ics8-16px-x{s16}"), (b16, f"ics-16px-x{s16}")):
        img.save(os.path.join(out, name + ".png"), optimize=True)
    w = c32.width
    sheet = Image.new("RGB", (4 * w + 5 * 40, w + 80), (221, 221, 221))
    for i, img in enumerate((c32, b32, c16, b16)):
        sheet.paste(img, (40 + i * (w + 40), 40), img)
    sheet.save(os.path.join(out, "shipped-icons-sheet.png"), optimize=True)
    print("ok")
