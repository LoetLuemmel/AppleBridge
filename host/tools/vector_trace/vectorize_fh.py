"""Posterise a template into K colours and stacked polygons for FreeHand 3's pen -> plan.json + preview.png.

Like vectorize.py (the Illustrator 8 run, 2026-12-05), but every polygon carries a colour INDEX `ci`
into `colors`, because FreeHand fills from a list of named colours, not from sliders.
Usage: vectorize_fh.py SRC OUTDIR K EPS MINAREA [X0 Y0 W]
"""
import json, sys
import cv2, numpy as np
from PIL import Image, ImageDraw

SRC, OUT = sys.argv[1], sys.argv[2]
K, EPS, MINAREA = int(sys.argv[3]), float(sys.argv[4]), float(sys.argv[5])
X0, Y0, W = (int(v) for v in sys.argv[6:9]) if len(sys.argv) > 8 else (90, 80, 690)
MAXPTS = 54                                   # SuperPaint: points per one-gesture freehand drag
im = Image.open(SRC).convert("RGB")
w, h = im.size
im = im.crop((14, 14, w - 14, h - 14))       # the rounded white frame
H = round(W * im.size[1] / im.size[0])
a = np.array(im.resize((W, H), Image.LANCZOS))
a = cv2.bilateralFilter(a, 9, 60, 9)
Z = a.reshape(-1, 3).astype(np.float32)
_, lab, cen = cv2.kmeans(Z, K, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 0.5), 4,
                         cv2.KMEANS_PP_CENTERS)
lab = lab.reshape(H, W)
lab = cv2.medianBlur(lab.astype(np.uint8), 7)
colors = [[int(v) for v in c] for c in cen]
polys = []
for k in range(K):
    m = (lab == k).astype(np.uint8) * 255
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for c in cs:
        area = cv2.contourArea(c)
        if area < MINAREA:
            continue
        e = EPS
        p = cv2.approxPolyDP(c, e, True).reshape(-1, 2)
        while len(p) > MAXPTS:                 # one freehand drag holds at most ~54 points
            e *= 1.25
            p = cv2.approxPolyDP(c, e, True).reshape(-1, 2)
        if len(p) < 3:
            continue
        polys.append({"area": float(area), "ci": k, "pts": [[int(x) + X0, int(y) + Y0] for x, y in p]})
polys.sort(key=lambda d: -d["area"])          # big first, small on top (painter's order)


def nearest(region):
    med = np.median(region.reshape(-1, 3), axis=0)
    return int(np.argmin(((cen - med) ** 2).sum(axis=1)))


water = nearest(a[int(H * 0.35):int(H * 0.6), int(W * 0.62):int(W * 0.72)])
sky = nearest(a[0:int(H * 0.05), 0:int(W * 0.5)])
base = [{"area": 1e9, "ci": water, "pts": [[X0, Y0], [X0 + W, Y0], [X0 + W, Y0 + H], [X0, Y0 + H]]},
        {"area": 1e9, "ci": sky, "pts": [[X0, Y0], [X0 + W, Y0], [X0 + W, Y0 + int(H * 0.07)], [X0, Y0 + int(H * 0.07)]]}]
polys = base + polys
json.dump({"box": [X0, Y0, X0 + W, Y0 + H], "colors": colors, "polys": polys}, open(OUT + "/plan.json", "w"))
pv = Image.new("RGB", (W, H), (255, 255, 255))
d = ImageDraw.Draw(pv)
for q in polys:
    d.polygon([(x - X0, y - Y0) for x, y in q["pts"]], fill=tuple(colors[q["ci"]]))
pv.save(OUT + "/preview.png")
print("polys", len(polys), "vertices", sum(len(q["pts"]) for q in polys), "size", W, H, "colors", colors)
