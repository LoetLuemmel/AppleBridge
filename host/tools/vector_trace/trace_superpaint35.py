"""Paint plan.json (vectorize_fh.py) in Aldus SuperPaint 3.5 on the G4 with the virtual mouse.

Run with APPLEBRIDGE_CTRL_PORT=<the guest's control port> (g4: 9091).
  trace_superpaint35.py plan.json PALETTE_JSON [start] [n]

One region = ONE gesture: click its colour cell in the torn-off colour palette, then a single
freehand drag around the outline (Paint layer, Line = None, Area Fill = the cell's colour).
Every shape ends on mouse-up -- never use the polygon tool remotely: it runs its own tracking
loop between clicks until a double-click and starved the daemon until the G4 had to be
restarted (2026-12-07).

Layout this assumes (measured 2026-12-07, 1024x768, 8-bit, SuperPaint 3.5 on native OS 9.2.2):
  window zoomed; the colour popup (the "solid" icon at 178,42) torn off and dragged so that
  its row 1 lies at y=469, cell C1 at x=635, cells 9 px apart (cell 0 = white, fixed);
  C1..C9 set in Options > Colors... with "Change Document Palette".
PALETTE_JSON: the plan.json whose "colors" were typed into the palette (cell order).
"""
import json, sys, time
sys.path.insert(0, '/Users/pitforster/Documents/Dev/AppleBridge_Working')
from mcp import tools

CELL_X0, CELL_DX, CELL_Y = 635, 9, 469
MAX_PTS = 54                      # 64 steps: 3 for the cell click, move, press, close, release
TICKS = 5                         # SuperPaint samples the mouse every ~3-4 ticks: at 2, corners were skipped (an L became a diagonal)
PAUSE = 1.0                       # let the recorder catch every step
FREEHAND = (38, 268)            # the Freehand tool (Cmd-A switches to the marquee)


def cell_for(rgb, palette):
    return min(range(len(palette)), key=lambda i: sum((a - b) ** 2 for a, b in zip(rgb, palette[i])))


def thin(pts):
    if len(pts) <= MAX_PTS:
        return pts
    k = len(pts) / MAX_PTS
    return [pts[int(i * k)] for i in range(MAX_PTS)]


def gesture(cell, pts):
    cx = CELL_X0 + CELL_DX * cell
    s = [[4, cx, CELL_Y, 0], [3, cx, CELL_Y, 1], [3, cx, CELL_Y, 0],
         [6, pts[0][0], pts[0][1], 0], [4, pts[0][0], pts[0][1], 1]]
    s += [[TICKS, x, y, 1] for x, y in pts[1:]]
    s += [[TICKS, pts[0][0], pts[0][1], 1], [4, pts[0][0], pts[0][1], 0]]
    return s


def main():
    plan = json.load(open(sys.argv[1]))
    palette = json.load(open(sys.argv[2]))["colors"]
    start = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    n = int(sys.argv[4]) if len(sys.argv) > 4 else None
    polys = plan["polys"][: n] if n else plan["polys"]
    cmap = [cell_for(c, palette) for c in plan["colors"]]
    tools.mac_pointer(actions=[{"click": list(FREEHAND)}, {"wait": 10}])
    t0 = time.time()
    for i, q in enumerate(polys[start:], start):
        pts = thin(q["pts"])
        if len(pts) < 3:
            continue
        r = tools.mac_pointer(steps=gesture(cmap[q["ci"]], pts))
        if not (r.get("success") and r.get("finished")):
            raise SystemExit(f"poly {i}: gesture failed {r}")
        time.sleep(PAUSE)
        print(f"{time.time() - t0:6.0f}s poly {i + 1}/{len(polys)} ({len(pts)} pts, C{cmap[q['ci']] + 1})", flush=True)
    tools.mac_pointer(actions=[{"move": [990, 740]}])


if __name__ == "__main__":
    main()
