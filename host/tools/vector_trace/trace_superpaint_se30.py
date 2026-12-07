"""Paint macdraw2_plan.py's 1-bit plan in Aldus SuperPaint 3.5 on the SE/30 (512x342, b/w).

Run with APPLEBRIDGE_CTRL_PORT=9061:  trace_superpaint_se30.py plan.json [start] [n]
Plan it with the palette below:
  BOX="[62, 84, 236, 177]" MAXPTS=50 PATTERNS="$(trace_superpaint_se30.py --patterns)" \
      macdraw2_plan.py SRC OUTDIR 12 1.0

Layout (measured 2026-12-07, System 7.5, SuperPaint 3.5 copied from the G4's installed folder):
  Paint layer; Line = None (click the line icon 80,40, then "None" 145,48, then the fill icon 110,40);
  fill type Pattern (203,42), its popup torn off and dragged right: cells 36 px apart, first
  cell centre (331,136). Freehand tool at (38,268).
One region = one gesture: click its pattern cell, click the document's title bar (after a click in
the floating palette the document window swallows the next click to activate itself: the first
test drag drew nothing), then one freehand drag around the outline (corners kept at 5 ticks).
After every region the screen is checked for an alert (host/dialog_frame.py): the run stops,
notifies and says so.
"""
import base64, json, os, subprocess, sys, time
sys.path.insert(0, '/Users/pitforster/Documents/Dev/AppleBridge_Working')
sys.path.insert(0, '/Users/pitforster/Documents/Dev/AppleBridge_Working/host')
from mcp import tools
import dialog_frame

# (x, y, brightness = 1 - black fraction measured in the palette)
PATTERNS = [[403, 136, 1.00], [403, 172, 0.90], [367, 136, 0.75], [331, 136, 0.27],
            [439, 208, 0.00]]
TITLE = (150, 71)
FREEHAND = (38, 268)
TICKS = 5
MAXSTEPS = 64
PAUSE = 0.5
SAY = os.path.expanduser("~/Library/Application Support/AppleBridge/say_locked.sh")


def gesture(pts, cell):
    cx, cy = cell[0], cell[1]
    (x0, y0), (tx, ty) = pts[0], TITLE
    s = [[4, cx, cy, 0], [3, cx, cy, 1], [3, cx, cy, 0], [5, tx, ty, 0], [3, tx, ty, 1], [3, tx, ty, 0],
         [6, x0, y0, 0], [4, x0, y0, 1]]
    s += [[TICKS, x, y, 1] for x, y in pts[1:]]
    s += [[TICKS, x0, y0, 1], [4, x0, y0, 0]]
    return s


def dialog_open():
    r = tools.mac_screenshot()
    return dialog_frame.dialogs_in_png(base64.b64decode(r["image"])) if r.get("image") else []


def alarm(i):
    msg = f"SuperPaint auf dem SE/30: Dialog nach Flaeche {i + 1}"
    subprocess.run(["osascript", "-e", f'display notification "{msg}" with title "AppleBridge" sound name "Basso"'])
    if os.path.exists(SAY):
        subprocess.run([SAY, "superpaint", msg])
    raise SystemExit(msg)


def main():
    if sys.argv[1] == "--patterns":
        print(json.dumps(PATTERNS))
        return
    plan = json.load(open(sys.argv[1]))
    start = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    n = int(sys.argv[3]) if len(sys.argv) > 3 else len(plan["polys"])
    cells = plan["patterns"]
    tools.mac_pointer(actions=[{"click": list(FREEHAND)}, {"wait": 10}])
    t0 = time.time()
    for i, q in enumerate(plan["polys"][start:start + n], start):
        g = gesture(q["pts"], cells[q["ci"]])
        if len(g) > MAXSTEPS:
            raise SystemExit(f"poly {i}: {len(g)} steps > {MAXSTEPS}")
        r = tools.mac_pointer(steps=g)
        if not (r.get("success") and r.get("finished")):
            raise SystemExit(f"poly {i}: gesture failed {r}")
        print(f"{time.time() - t0:6.0f}s poly {i + 1}/{len(plan['polys'])} ({len(q['pts'])} pts, level {q['ci']})", flush=True)
        time.sleep(PAUSE)
        if dialog_open():
            alarm(i)
    tools.mac_pointer(actions=[{"move": [200, 325]}])


if __name__ == "__main__":
    main()
