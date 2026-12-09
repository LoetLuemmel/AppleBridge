"""Plan a figure for the pen tool: the figure in K posterised colours, its surroundings only hinted. -> plan.json, preview.png

Usage: figure_plan.py SRC OUTDIR [K] [EPS] [MINAREA]
Env:   RECT="[x, y, w, h]" around the figure (GrabCut seed), WALL_Y / FLOOR_Y (rows of the baseboard's top and the
       floor's start), EXTRA=extra.json (hand-drawn shapes on top: [{"rgb": [r,g,b], "pts": [[x, y], ...]}, ...]).
Coordinates are SOURCE pixels; the painter maps them to the screen. Painter's order: surroundings, figure regions
big to small, extras last. Written 2026-12-07 for ComfyUI_00035_.png in Illustrator CS6 on the Mac Pro 3,1
(operator: "nur die Figur und die Umgebung zart angedeutet, die Schuhe als Pumps").
"""
import json, os, sys
import cv2, numpy as np
from PIL import Image

SRC, OUT = sys.argv[1], sys.argv[2]
K = int(sys.argv[3]) if len(sys.argv) > 3 else 8
EPS = float(sys.argv[4]) if len(sys.argv) > 4 else 1.5
MINAREA = float(sys.argv[5]) if len(sys.argv) > 5 else 60
a = np.array(Image.open(SRC).convert("RGB"))
H, W = a.shape[:2]
RECT = tuple(json.loads(os.environ.get("RECT", "[440, 30, 420, 990]")))
WALL_Y, FLOOR_Y = int(os.environ.get("WALL_Y", 766)), int(os.environ.get("FLOOR_Y", 799))

# the figure: GrabCut from a rectangle, then the largest component, holes filled
mask = np.zeros((H, W), np.uint8)
bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
cv2.grabCut(cv2.cvtColor(a, cv2.COLOR_RGB2BGR), mask, RECT, bgd, fgd, 6, cv2.GC_INIT_WITH_RECT)
fig = np.where((mask == 1) | (mask == 3), 255, 0).astype(np.uint8)
fig = cv2.morphologyEx(fig, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
n, lab, st, _ = cv2.connectedComponentsWithStats(fig)
fig = ((lab == 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))) * 255).astype(np.uint8)
# NO hole filling: a baseboard sliver between the legs closed a loop and the fill took the wall inside it (2026-12-07)
L = cv2.cvtColor(a, cv2.COLOR_RGB2LAB)[..., 0]
band = np.zeros_like(fig, bool); band[WALL_Y - 2:FLOOR_Y + 2] = True
fig[band & (L > 165)] = 0                       # the white baseboard is never the figure

# figure colours: k-means in Lab over the figure only
sm = cv2.bilateralFilter(a, 9, 40, 9)
lab3 = cv2.cvtColor(sm, cv2.COLOR_RGB2LAB).reshape(-1, 3).astype(np.float32)
sel = fig.reshape(-1) > 0
_, l, cen = cv2.kmeans(lab3[sel], K, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 0.3), 5,
                       cv2.KMEANS_PP_CENTERS)
lmap = np.full(H * W, 255, np.uint8); lmap[sel] = l.reshape(-1)
lmap = cv2.medianBlur(lmap.reshape(H, W), 5)
lmap[fig == 0] = 255
rgbs = cv2.cvtColor(cen.reshape(1, -1, 3).astype(np.uint8), cv2.COLOR_LAB2RGB).reshape(-1, 3)

def soft(c, t):                     # "zart": a colour pulled towards white
    return [int(round(v + (255 - v) * t)) for v in c]

wall = np.median(a[100:WALL_Y - 20, 50:350].reshape(-1, 3), 0)
board = np.median(a[WALL_Y + 4:FLOOR_Y - 4, 50:350].reshape(-1, 3), 0)
floor = np.median(a[FLOOR_Y + 30:H - 10, 50:350].reshape(-1, 3), 0)
polys = [{"rgb": soft(wall, .55), "pts": [[0, 0], [W, 0], [W, H], [0, H]], "what": "wall"},
         {"rgb": soft(floor, .45), "pts": [[0, FLOOR_Y], [W, FLOOR_Y], [W, H], [0, H]], "what": "floor"},
         {"rgb": soft(board, .75), "pts": [[0, WALL_Y], [W, WALL_Y], [W, FLOOR_Y - 6], [0, FLOOR_Y - 6]], "what": "baseboard"}]
regions = []
for k in range(K):
    m = (lmap == k).astype(np.uint8) * 255
    for c in cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        area = cv2.contourArea(c)
        if area < MINAREA:
            continue
        p = cv2.approxPolyDP(c, EPS, True).reshape(-1, 2)
        if len(p) >= 3:
            regions.append({"rgb": [int(v) for v in rgbs[k]], "pts": p.tolist(), "area": float(area), "what": f"c{k}"})
regions.sort(key=lambda d: -d["area"])
polys += regions
if os.environ.get("EXTRA"):
    polys += json.load(open(os.environ["EXTRA"]))
json.dump({"size": [W, H], "polys": polys}, open(OUT + "/plan.json", "w"))

pv = np.zeros((H, W, 3), np.uint8)
for q in polys:
    cv2.fillPoly(pv, [np.array(q["pts"], np.int32)], [int(v) for v in q["rgb"]])
Image.fromarray(pv).save(OUT + "/preview.png")
print("paths", len(polys), "vertices", sum(len(q["pts"]) for q in polys),
      "colours", sorted({tuple(q["rgb"]) for q in polys}).__len__())
