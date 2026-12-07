"""Brush finish (brush_plan.py strokes.json) over a SuperPaint 3.5 painting on the G4.

Run with APPLEBRIDGE_CTRL_PORT=9091:  trace_superpaint35_brush.py strokes.json plan.json PALETTE_JSON [start]
Same palette layout as trace_superpaint35.py. Brush = the toolbox slot at (37,100) (5 px round,
paints in the Area Fill colour). Every stroke ends on mouse-up, so several go into one gesture.
"""
import json, sys, time
sys.path.insert(0, '/Users/pitforster/Documents/Dev/AppleBridge_Working')
from mcp import tools
from trace_superpaint35 import CELL_X0, CELL_DX, CELL_Y, cell_for

BRUSH_TOOL = (37, 100)
PER_GESTURE = 6
PAUSE = 0.6


def steps_for(stroke, cell, last_cell):
    s = []
    if cell != last_cell:
        cx = CELL_X0 + CELL_DX * cell
        s += [[4, cx, CELL_Y, 0], [3, cx, CELL_Y, 1], [3, cx, CELL_Y, 0]]
    (x0, y0), (x1, y1) = stroke["pts"][0], stroke["pts"][-1]
    s += [[5, x0, y0, 0], [3, x0, y0, 1], [6, x1, y1, 1], [3, x1, y1, 0]]
    return s


def main():
    strokes = json.load(open(sys.argv[1]))["strokes"]
    plan = json.load(open(sys.argv[2]))
    palette = json.load(open(sys.argv[3]))["colors"]
    start = int(sys.argv[4]) if len(sys.argv) > 4 else 0
    cmap = [cell_for(c, palette) for c in plan["colors"]]
    tools.mac_pointer(actions=[{"click": list(BRUSH_TOOL)}, {"wait": 10}])
    last, t0 = None, time.time()
    for g in range(start, len(strokes), PER_GESTURE):
        steps = []
        for st in strokes[g:g + PER_GESTURE]:
            cell = cmap[st["ci"]]
            steps += steps_for(st, cell, last)
            last = cell
        r = tools.mac_pointer(steps=steps)
        if not (r.get("success") and r.get("finished")):
            raise SystemExit(f"strokes {g}..: gesture failed {r}")
        time.sleep(PAUSE)
        print(f"{time.time() - t0:6.0f}s strokes {min(g + PER_GESTURE, len(strokes))}/{len(strokes)}", flush=True)
    tools.mac_pointer(actions=[{"move": [990, 740]}])


if __name__ == "__main__":
    main()
