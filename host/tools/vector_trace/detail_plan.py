"""Plan a finer pass over one detail of a picture already drawn with figure_plan.py (face, hands, ...).

Usage: detail_plan.py SRC PLAN OUTDIR  -> OUTDIR/plan.json + preview.png (same format as figure_plan.py)
Env: BOX="[x0, y0, x1, y1]" (source pixels), SCALE=4 (the crop is traced at SCALE x, so a contour vertex can sit
between source pixels), EPS=2.0 and MINAREA=30 (both at SCALE), KEEP="[...rgb...]" (the colours whose pixels, grown by
GROW source pixels, make the region traced; default: the skin tones), KEEP_AT="[x, y]" (source pixel: the region is
the KEEP component holding it, or a list of points; default the largest), EXTRA="[[src_rgb, drawn_rgb], ...]" (colours added to the
palette: matched against the template as src, drawn as drawn - the wall is (200,187,175) in the template but
(215,208,201) on the canvas; matched as the canvas colour the wall became skin, 2026-12-07).
The palette is the existing plan's (nearest colour in Lab, no new colours), so the detail matches what is already
on the canvas. Only pixels inside the grown mask are traced: the old drawing stays around it, and a box edge never
becomes a straight seam. Regions are listed big first (painter's order); every polygon is drawn ON TOP.
Written 2026-12-07 for the face of ComfyUI_00035_.png (the operator: "forme sie feiner nach ... beim Gesicht").
"""
import json, os, sys
import cv2, numpy as np
from PIL import Image

SRC, PLAN, OUT = sys.argv[1:4]
X0, Y0, X1, Y1 = json.loads(os.environ.get("BOX", "[628, 62, 742, 200]"))
S = int(os.environ.get("SCALE", 4))
EPS = float(os.environ.get("EPS", 2.0))
MINAREA = float(os.environ.get("MINAREA", 30))
GROW = int(os.environ.get("GROW", 10))

plan = json.load(open(PLAN))
pal = []
for q in plan["polys"]:
    if q["what"].startswith("c") and q["rgb"] not in pal:
        pal.append(q["rgb"])
extra = json.loads(os.environ.get("EXTRA", "[]"))
drawn = pal + [d for _, d in extra]
pal = np.array(pal + [s for s, _ in extra], np.uint8)
keep = json.loads(os.environ["KEEP"]) if os.environ.get("KEEP") else \
    [c for c in drawn if sum(c) > 300 and c[0] > c[2] + 30]                 # the skin tones

im = Image.open(SRC).convert("RGB").crop((X0, Y0, X1, Y1))
w, h = im.size
big = cv2.bilateralFilter(np.array(im.resize((w * S, h * S), Image.LANCZOS)), 9, 30, 9)
lab = cv2.cvtColor(big, cv2.COLOR_RGB2LAB).astype(np.float32)
plab = cv2.cvtColor(pal[None], cv2.COLOR_RGB2LAB).astype(np.float32)[0]
idx = np.linalg.norm(lab[:, :, None, :] - plab[None, None], axis=3).argmin(axis=2).astype(np.uint8)
idx = cv2.medianBlur(idx, 2 * (S // 2) + 3)
skin = np.isin(idx, [i for i, c in enumerate(drawn) if c in keep]).astype(np.uint8)
skin = cv2.morphologyEx(skin, cv2.MORPH_OPEN, np.ones((S, S), np.uint8))
n, cc, st, _ = cv2.connectedComponentsWithStats(skin)
if os.environ.get("KEEP_AT"):                                                 # [x, y] or [[x, y], ...] (both feet)
    at = json.loads(os.environ["KEEP_AT"])
    at = at if isinstance(at[0], list) else [at]
    skin = np.isin(cc, [cc[(ky - Y0) * S, (kx - X0) * S] for kx, ky in at]).astype(np.uint8)
elif n > 1:                                                                  # the face: the largest skin component
    skin = (cc == 1 + st[1:, cv2.CC_STAT_AREA].argmax()).astype(np.uint8)
mask = cv2.dilate(skin, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * GROW * S + 1,) * 2))

polys = []
for k in range(len(pal)):
    m = ((idx == k) & (mask > 0)).astype(np.uint8) * 255
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((S // 2 + 1,) * 2, np.uint8))
    for c in cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]:
        a = cv2.contourArea(c)
        if a < MINAREA:
            continue
        p = cv2.approxPolyDP(c, EPS, True).reshape(-1, 2)
        if len(p) >= 3:
            polys.append((a, {"rgb": drawn[k], "what": "detail",
                              "pts": [[round(X0 + (x + .5) / S, 2), round(Y0 + (y + .5) / S, 2)] for x, y in p]}))
polys = [d for _, d in sorted(polys, key=lambda t: -t[0])]
os.makedirs(OUT, exist_ok=True)
json.dump({"size": plan["size"], "polys": polys}, open(OUT + "/plan.json", "w"))

pv = np.array(Image.open(SRC).convert("RGB").crop((X0, Y0, X1, Y1)).resize((w * S, h * S)))
for q in polys:
    cv2.fillPoly(pv, [np.array([[(x - X0) * S, (y - Y0) * S] for x, y in q["pts"]], np.int32)], q["rgb"])
Image.fromarray(pv).save(OUT + "/preview.png")
print("polys", len(polys), "vertices", sum(len(q["pts"]) for q in polys), "palette", len(pal))
