"""Brush-finish strokes for a SuperPaint painting: where the template is clearly lighter or darker than
the posterised preview (vectorize_fh.py), lay brush strokes along each spot's long axis.

Usage: brush_plan.py SRC PLANDIR [DIFF] [MAXSTROKES]   (reads PLANDIR/plan.json + preview.png,
writes PLANDIR/strokes.json + strokes_preview.png). Same crop/scale as vectorize_fh.py.
Each stroke: {"ci": palette index of plan["colors"], "pts": [[x, y], ...]} in screen pixels.
"""
import json, sys, math
import cv2, numpy as np
from PIL import Image, ImageDraw

SRC, D = sys.argv[1], sys.argv[2]
DIFF = float(sys.argv[3]) if len(sys.argv) > 3 else 38
MAXS = int(sys.argv[4]) if len(sys.argv) > 4 else 160
BRUSH = 4                                      # the smallest round brush (Options > Brush Shapes, row 1)
plan = json.load(open(D + "/plan.json"))
X0, Y0, X1, Y1 = plan["box"]
W, H = X1 - X0, Y1 - Y0
cols = np.array(plan["colors"], np.float32)
im = Image.open(SRC).convert("RGB")
w, h = im.size
im = im.crop((14, 14, w - 14, h - 14)).resize((W, H), Image.LANCZOS)
src = cv2.bilateralFilter(np.array(im), 5, 40, 5).astype(np.float32)
pv = np.array(Image.open(D + "/preview.png").convert("RGB")).astype(np.float32)
lum = lambda a: a @ np.array([0.299, 0.587, 0.114], np.float32)
d = lum(src) - lum(pv)
strokes = []
for sign in (1, -1):                          # highlights, then shadows
    m = ((d * sign) > DIFF).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m, 8)
    for k in range(1, n):
        area = stats[k, cv2.CC_STAT_AREA]
        if area < 14:
            continue
        ys, xs = np.nonzero(lab == k)
        rgb = src[ys, xs].mean(axis=0)
        ci = int(np.argmin(((cols - rgb) ** 2).sum(axis=1)))
        (cx, cy), (rw, rh), ang = cv2.minAreaRect(np.column_stack([xs, ys]).astype(np.float32))
        if rw < rh:
            rw, rh, ang = rh, rw, ang + 90
        if rh > 4 * BRUSH or area < 0.45 * max(rw * rh, 1):
            continue                          # a broad or ragged patch is not a brush stroke
        a = math.radians(ang)
        ux, uy, vx, vy = math.cos(a), math.sin(a), -math.sin(a), math.cos(a)
        half = max(rw / 2 - BRUSH / 2, 1)
        lanes = max(1, min(6, int(round(rh / BRUSH))))
        for j in range(lanes):
            off = (j - (lanes - 1) / 2) * BRUSH
            px, py = cx + vx * off, cy + vy * off
            p0 = [int(round(px - ux * half)) + X0, int(round(py - uy * half)) + Y0]
            p1 = [int(round(px + ux * half)) + X0, int(round(py + uy * half)) + Y0]
            strokes.append({"area": float(area), "ci": ci, "pts": [p0, p1]})
strokes.sort(key=lambda s: -s["area"])
strokes = strokes[:MAXS]
strokes.sort(key=lambda s: (s["ci"], s["pts"][0][1]))   # one colour at a time, top to bottom
json.dump({"strokes": strokes}, open(D + "/strokes.json", "w"))
out = Image.open(D + "/preview.png").convert("RGB")
dr = ImageDraw.Draw(out)
for s in strokes:
    dr.line([(x - X0, y - Y0) for x, y in s["pts"]], fill=tuple(plan["colors"][s["ci"]]), width=BRUSH)
out.save(D + "/strokes_preview.png")
print("strokes", len(strokes), "colours", sorted({s["ci"] for s in strokes}))
