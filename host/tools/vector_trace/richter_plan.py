"""Plan a grey 'photo painting' (Gerhard Richter style) for ps_painter_mac.py: painterly underpainting
in coarse-to-fine passes of curved soft strokes, then horizontal smudge drags (the squeegee blur).

Usage: richter_plan.py SRC OUTDIR [W H]  -> OUTDIR/plan.json, preview_paint.png, target.png
Strokes follow the isophotes of the blurred template (perpendicular to its gradient) and stop where
the template leaves the stroke's grey (Hertzmann 1998). The canvas is simulated with the measured
brush (soft round, hardness 50, 80 % opacity: 2026-12-07 on Photoshop CS6), so a pass only paints
where the simulated canvas is still wrong. Greys are quantised to 16 levels and sorted per pass,
so the painter changes colour rarely.
"""
import json, sys, random
import cv2, numpy as np
from PIL import Image

SRC, OUT = sys.argv[1], sys.argv[2]
W, H = (int(sys.argv[3]), int(sys.argv[4])) if len(sys.argv) > 4 else (1400, 1050)
ORIGIN = [441, 304]
PASSES = [(80, 24, 8), (40, 16, 10), (20, 11, 10), (10, 9, 10)]   # (diameter, error threshold, max segments)
OPACITY = 0.8
LEVELS = 16
random.seed(7)

im = Image.open(SRC).convert("L")
w, h = im.size
im = im.crop((14, 14, w - 14, h - 14)).resize((W, H), Image.LANCZOS)
T = np.array(im).astype(np.float32)
T = np.clip((T - 128) * 1.1 + 128, 0, 255)               # a touch more contrast, like a b/w print
cv2.imwrite(OUT + "/target.png", T.astype(np.uint8))
SMEAR = 15                                                # px: Richter's horizontal squeegee blur
T = cv2.GaussianBlur(cv2.blur(T, (SMEAR, 1)), (0, 0), 2)  # paint toward what survives the smear
cv2.imwrite(OUT + "/target_smeared.png", T.astype(np.uint8))
C = np.full((H, W), 128.0, np.float32)


def quant(g):
    step = 256 / LEVELS
    return int(min(255, round(g / step) * step + step / 2 - 8))


def stamp(C, pts, grey, d):
    x0 = max(0, min(p[0] for p in pts) - d); x1 = min(W, max(p[0] for p in pts) + d + 1)
    y0 = max(0, min(p[1] for p in pts) - d); y1 = min(H, max(p[1] for p in pts) + d + 1)
    m = np.zeros((y1 - y0, x1 - x0), np.float32)
    cv2.polylines(m, [np.array([[x - x0, y - y0] for x, y in pts], np.int32)], False, 1.0,
                  thickness=max(1, int(d * 0.75)), lineType=cv2.LINE_AA)
    m = cv2.GaussianBlur(m, (0, 0), d / 6.0) * OPACITY
    C[y0:y1, x0:x1] = C[y0:y1, x0:x1] * (1 - m) + grey * m


ops = [{"tool": "paintbrushTool"}, {"opacity": 8}]
total = 0
for d, thr, maxseg in PASSES:
    ref = cv2.GaussianBlur(T, (0, 0), d / 4.0)
    gx = cv2.Sobel(ref, cv2.CV_32F, 1, 0, ksize=5); gy = cv2.Sobel(ref, cv2.CV_32F, 0, 1, ksize=5)
    err = np.abs(C - ref)
    step = max(4, int(d * 0.7))
    strokes = []
    for y in range(0, H, step):
        for x in range(0, W, step):
            cell = err[y:y + step, x:x + step]
            if cell.mean() < thr:
                continue
            iy, ix = np.unravel_index(np.argmax(cell), cell.shape)
            px, py = int(x + ix), int(y + iy)
            grey = quant(ref[py, px])
            pts = [(px, py)]
            dx, dy = 0.0, 0.0
            for _ in range(maxseg):
                cx, cy = pts[-1]
                if abs(ref[cy, cx] - grey) > abs(C[cy, cx] - grey) and len(pts) > 2:
                    break
                g = np.hypot(gx[cy, cx], gy[cy, cx])
                if g < 1:
                    if dx == 0 and dy == 0:
                        dx, dy = 1.0, 0.0
                else:
                    ndx, ndy = -gy[cy, cx] / g, gx[cy, cx] / g
                    if ndx * dx + ndy * dy < 0:
                        ndx, ndy = -ndx, -ndy
                    dx, dy = (0.6 * ndx + 0.4 * dx, 0.6 * ndy + 0.4 * dy) if (dx or dy) else (ndx, ndy)
                    n = np.hypot(dx, dy); dx, dy = dx / n, dy / n
                nx, ny = int(round(cx + dx * d / 2)), int(round(cy + dy * d / 2))
                if not (0 <= nx < W and 0 <= ny < H):
                    break
                pts.append((nx, ny))
            if len(pts) < 2:
                pts.append((min(W - 1, px + 2), py))
            strokes.append((grey, random.random(), pts))
    strokes.sort()
    ops += [{"brush": [d, 50]}]
    last = None
    for grey, _, pts in strokes:
        if grey != last:
            ops.append({"grey": grey}); last = grey
        ops.append({"stroke": [list(p) for p in pts]})
        stamp(C, pts, grey, d)
    total += len(strokes)
    print("pass d=%d: %d strokes, mean abs error now %.1f" % (d, len(strokes), np.abs(C - T).mean()))
cv2.imwrite(OUT + "/preview_paint.png", np.clip(C, 0, 255).astype(np.uint8))
# the squeegee: on a copy of the layer (the sharp painting survives), always left to right, long
# gently waving pulls, rows overlapping (v1: alternating directions sawtoothed every vertical edge)
ops += [{"js": "var d=app.activeDocument;var l=d.activeLayer.duplicate();d.activeLayer=l;l.name='Rakel'"},
        {"tool": "smudgeTool"}, {"brush": [90, 0]}, {"opacity": 3}]
for k, y in enumerate(range(15, H, 30)):
    ph = random.random() * 6.28
    ops.append({"stroke": [[x, int(y + 3 * np.sin(ph + x / 220.0))] for x in range(-20, W + 21, 70)], "dt": 0.008})
ops.append({"js": "app.activeDocument.activeLayer.desaturate()"})
json.dump({"origin": ORIGIN, "ops": ops}, open(OUT + "/plan.json", "w"))
print("strokes", total, "ops", len(ops))
