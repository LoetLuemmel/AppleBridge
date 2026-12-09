"""Plan a 1-bit pattern picture for MacDraw II 1.0 on the SE/30 (512x342, black and white).

Usage: macdraw2_plan.py SRC OUTDIR [MINAREA] [EPS]  -> OUTDIR/plan.json + preview.png
Env: BOX="[x0, y0, w, h]", CROP="[x0, y0, x1, y1]" (source pixels), MAXPTS, CLAHE=<clip limit> (local contrast), PATTERNS="[[x, y, brightness], ...]" (SuperPaint on the SE/30:
trace_superpaint_se30.py names its palette cells).
The template is reduced to grey levels, each mapped to one fill pattern of MacDraw II's pattern
bar (measured 2026-12-07: black fraction of the cell -> brightness). Regions become polygons in
painter's order (big first), at most MAXPTS points each so one freehand drag holds them.
"""
import json, sys
import cv2, numpy as np
from PIL import Image

SRC, OUT = sys.argv[1], sys.argv[2]
MINAREA = float(sys.argv[3]) if len(sys.argv) > 3 else 20
EPS = float(sys.argv[4]) if len(sys.argv) > 4 else 1.2
import os
X0, Y0, W, H = json.loads(os.environ.get("BOX", "[100, 75, 300, 225]"))
MAXPTS = int(os.environ.get("MAXPTS", 40))
# pattern cells: (x, y, brightness = 1 - black fraction). Default: MacDraw II's pattern bar (y = 47).
PATTERNS = json.loads(os.environ.get("PATTERNS", "null")) or \
    [(81, 47, 1.00), (177, 47, 0.92), (145, 47, 0.73), (129, 47, 0.50), (113, 47, 0.27), (97, 47, 0.00)]
LEV = np.array([p[2] for p in PATTERNS], np.float32)

im = Image.open(SRC).convert("RGB")
w, h = im.size
# CROP="[x0, y0, x1, y1]" in source pixels: a box of another aspect than the template (default: a 14 px frame off)
im = im.crop(tuple(json.loads(os.environ["CROP"])) if os.environ.get("CROP") else (14, 14, w - 14, h - 14)).resize((W, H), Image.LANCZOS)
rgb = cv2.bilateralFilter(np.array(im), 7, 40, 7).astype(np.float32) / 255
g = rgb @ np.array([0.15, 0.55, 0.30], np.float32)   # a green filter, as on b/w film: the red tower goes dark
if os.environ.get("CLAHE"):                         # local contrast: the skyline stands out from the haze
    g = cv2.createCLAHE(clipLimit=float(os.environ["CLAHE"]), tileGridSize=(4, 4)).apply(
        (np.clip(g, 0, 1) * 255).astype(np.uint8)).astype(np.float32) / 255
lo, hi = np.percentile(g, 2), np.percentile(g, 98)
g = np.clip((g - lo) / (hi - lo), 0, 1)
lab = np.abs(g[..., None] - LEV[None, None, :]).argmin(axis=2).astype(np.uint8)
lab = cv2.medianBlur(lab, 5)
polys = []
for k in range(len(PATTERNS)):
    m = (lab == k).astype(np.uint8) * 255
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for c in cs:
        area = cv2.contourArea(c)
        if area < MINAREA:
            continue
        e = EPS
        p = cv2.approxPolyDP(c, e, True).reshape(-1, 2)
        while len(p) > MAXPTS:
            e *= 1.25
            p = cv2.approxPolyDP(c, e, True).reshape(-1, 2)
        if len(p) < 3:
            continue
        polys.append({"area": float(area), "ci": k, "pts": [[int(x) + X0, int(y) + Y0] for x, y in p]})
polys.sort(key=lambda d: -d["area"])
base = int(np.bincount(lab.ravel(), minlength=len(PATTERNS)).argmax())
polys = [{"area": 1e9, "ci": base, "pts": [[X0, Y0], [X0 + W, Y0], [X0 + W, Y0 + H], [X0, Y0 + H]]}] + polys
json.dump({"box": [X0, Y0, X0 + W, Y0 + H], "patterns": PATTERNS, "polys": polys}, open(OUT + "/plan.json", "w"))

# preview with the real 8x8 look: dither each level with a matching ordered pattern
bayer = np.array([[0, 32, 8, 40, 2, 34, 10, 42], [48, 16, 56, 24, 50, 18, 58, 26], [12, 44, 4, 36, 14, 46, 6, 38],
                  [60, 28, 52, 20, 62, 30, 54, 22], [3, 35, 11, 43, 1, 33, 9, 41], [51, 19, 59, 27, 49, 17, 57, 25],
                  [15, 47, 7, 39, 13, 45, 5, 37], [63, 31, 55, 23, 61, 29, 53, 21]], np.float32) / 64
canvas = np.zeros((H, W), np.uint8)
for q in polys:
    cv2.fillPoly(canvas, [np.array([[x - X0, y - Y0] for x, y in q["pts"]], np.int32)], q["ci"])
th = np.tile(bayer, (H // 8 + 1, W // 8 + 1))[:H, :W]
pv = (LEV[canvas] > th).astype(np.uint8) * 255
Image.fromarray(pv).resize((W * 2, H * 2), Image.NEAREST).save(OUT + "/preview.png")
print("polys", len(polys), "vertices", sum(len(q["pts"]) for q in polys),
      "per level", np.bincount([q["ci"] for q in polys], minlength=len(PATTERNS)).tolist())
