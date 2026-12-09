"""Paint macdraw2_plan.py's 1-bit plan in Aldus SuperPaint 3.5 on the SE/30 (512x342, b/w).

Run with APPLEBRIDGE_CTRL_PORT=9061:  trace_superpaint_se30.py plan.json [start] [n]
Plan it with the palette below:
  BOX="[62, 84, 236, 177]" MAXPTS=50 PATTERNS="$(trace_superpaint_se30.py --patterns)" \
      macdraw2_plan.py SRC OUTDIR 12 1.0

Layout (measured 2026-12-07, System 7.5, SuperPaint 3.5 copied from the G4's installed folder):
  Paint layer; Line = None (click the line icon 80,40, then "None" 145,48, then the fill icon 110,40);
  v1 used the fill-type popup at (203,42) - that one holds TEXTURES (hatches, bricks, photo grains);
  v2 the "Patterns" button's popup (270,48), torn off and dragged down: cells 18 px apart, centres
  x = 166 + 18k, rows at y = 307 (black first) and y = 323 (the ramp, 1/16 to 16/16). Freehand tool at (38,268).
v3 (wider): View > Floating Palettes > Hide Line & Fill and Hide Frequent Fills, the document window dragged
up to the menu bar (title bar y 21-39) and grown, the palette lowered: ROW1=318 TITLE="[150, 30]", BOX 380x260.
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

# (x, y, brightness = 1 - black fraction measured in the palette). v2: SuperPaint's classic PATTERN palette
# (the "Patterns" button in the tool bar is itself a popup - torn off and dragged down until only its two top
# rows show at the bottom of the screen): row 2 is a ramp in sixteenths, row 1 starts with solid black.
ROW1 = int(os.environ.get("ROW1", 307))           # y of the palette's first row (v3: 318, palette lower, window up)
PATTERNS = [[166, ROW1, 0.00]] + [[184 + 36 * k, ROW1 + 16, round((2 * k + 1) / 16 + 1 / 16, 2)] for k in range(8)]
TITLE = tuple(json.loads(os.environ["TITLE"])) if os.environ.get("TITLE") else (150, 71)
FREEHAND = (38, 268)
TICKS = 5
MAXSTEPS = 64
PAUSE = 0.5
SAY = os.path.expanduser("~/Library/Application Support/AppleBridge/say_locked.sh")


MAXSTEP = 60     # v3 base rectangle (380 px edges) drew NOTHING twice: long pointer steps are lost, as in MacDraw


def split(pts):
    """closed outline with no step longer than MAXSTEP (only while the gesture still fits MAXSTEPS)"""
    out = [pts[0]]
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
        n = max(1, int(max(abs(bx - ax), abs(by - ay)) / MAXSTEP) + 1)
        out += [[round(ax + (bx - ax) * i / n), round(ay + (by - ay) * i / n)] for i in range(1, n + 1)]
    return out if len(out) + 10 <= MAXSTEPS else pts + [pts[0]]


def gesture(pts, cell):
    pts = split(pts)[:-1]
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
