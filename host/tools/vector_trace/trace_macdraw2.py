"""Draw macdraw2_plan.py's plan.json in MacDraw II 1.0 on the SE/30 with the virtual mouse.

Run with APPLEBRIDGE_CTRL_PORT=9061:  trace_macdraw2.py plan.json [start] [n]
One gesture per region: freehand tool, one drag around the outline, then a click on the region's
cell in the pattern bar (the new shape is still selected, so the bar sets its FILL).
Measured 2026-12-07 on the SE/30 (System 7.5, 512x342):
  - the freehand tool SMOOTHS the drag into curves; Edit > Unsmooth (menu [90, 237]) afterwards
    gives the polygon back with every sampled point, so the whole picture is unsmoothed at the end;
  - Pens... > Pen size 0 before drawing = no outline (the rectangle drawn before kept its 1 px);
  - 5 ticks per vertex keep the corners (as in SuperPaint on the G4);
  - one pointer step longer than ~100 px is LOST by the freehand tool (a 230 px edge became a
    4 px sliver; a too-big region came back "objects must be contained within document
    boundaries"), so long edges are split into steps of at most MAXSTEP px;
  - MacDraw II ships with an 800 KB partition: "not enough memory" after a few regions, so its
    SIZE resource was raised to 3 MB with Rez on the SE/30.
"""
import base64, json, os, subprocess, sys, time
sys.path.insert(0, '/Users/pitforster/Documents/Dev/AppleBridge_Working/host')
import dialog_frame
sys.path.insert(0, '/Users/pitforster/Documents/Dev/AppleBridge_Working')
from mcp import tools

FREEHAND = (13, 168)
BAR_Y = 47
TICKS = 5
PAUSE = 0.5
MODE = __import__("os").environ.get("MD_MODE", "poly")
MAXSTEP = 80
MAXSTEPS = 64


def split(pts):
    out = [pts[0]]
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
        n = max(1, int(max(abs(bx - ax), abs(by - ay)) / MAXSTEP) + 1)
        out += [[round(ax + (bx - ax) * i / n), round(ay + (by - ay) * i / n)] for i in range(1, n + 1)]
    return out          # closed: ends on pts[0]


def gesture(pts, cell_x):
    (x0, y0), fx, fy = pts[0], *FREEHAND
    s = [[4, fx, fy, 0], [3, fx, fy, 1], [3, fx, fy, 0], [6, x0, y0, 0], [4, x0, y0, 1]]
    s += [[TICKS, x, y, 1] for x, y in split(pts)[1:]]
    s += [[4, x0, y0, 0], [6, cell_x, BAR_Y, 0], [3, cell_x, BAR_Y, 1], [3, cell_x, BAR_Y, 0]]
    return s


POLYGON = (13, 185)
SAY = os.path.expanduser("~/Library/Application Support/AppleBridge/say_locked.sh")
SHOTS = os.environ.get("MD_SHOTS", "/tmp")


def dialog_open():
    """The dBoxProc frame of an alert or modal dialog on screen (host/dialog_frame.py) -> rects."""
    r = tools.mac_screenshot()
    return dialog_frame.dialogs_in_png(base64.b64decode(r["image"])) if r.get("image") else []


def alarm(i, what):
    """A dialog is up: save the screen, post a notification, say it aloud, stop the run."""
    r = tools.mac_screenshot()
    path = os.path.join(SHOTS, f"macdraw_dialog_poly{i + 1}.png")
    open(path, "wb").write(base64.b64decode(r["image"]))
    msg = f"MacDraw auf dem SE/30: Dialog nach Flaeche {i + 1}, {what}"
    subprocess.run(["osascript", "-e", f'display notification "{msg}" with title "AppleBridge" sound name "Basso"'])
    if os.path.exists(SAY):
        subprocess.run([SAY, "macdraw", msg])     # the driver stops; the client's own watch speaks too
    raise SystemExit(f"{msg} -> {path}")


def gesture_poly(pts, cell_x):
    """Polygon tool: a click per vertex, a double-click on the last one closes nothing but ends it;
    MacDraw closes the shape when the last click lands on the first vertex."""
    (x0, y0), fx, fy = pts[0], *POLYGON
    s = [[4, fx, fy, 0], [3, fx, fy, 1], [3, fx, fy, 0]]
    for x, y in pts + [pts[0]]:
        s += [[4, x, y, 0], [2, x, y, 1]]
    s += [[2, x0, y0, 0], [2, x0, y0, 1], [2, x0, y0, 0],
          [6, cell_x, BAR_Y, 0], [3, cell_x, BAR_Y, 1], [3, cell_x, BAR_Y, 0]]
    return s


def main():
    plan = json.load(open(sys.argv[1]))
    start = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    n = int(sys.argv[3]) if len(sys.argv) > 3 else len(plan["polys"])
    cells = [p[0] for p in plan["patterns"]]
    t0 = time.time()
    for i, q in enumerate(plan["polys"][start:start + n], start):
        g = (gesture_poly if MODE == "poly" else gesture)(q["pts"], cells[q["ci"]])
        if len(g) > MAXSTEPS:
            raise SystemExit(f"poly {i}: {len(g)} steps > {MAXSTEPS}")
        r = tools.mac_pointer(steps=g)
        if not (r.get("success") and r.get("finished")):
            raise SystemExit(f"poly {i}: gesture failed {r}")
        print(f"{time.time() - t0:6.0f}s poly {i + 1}/{len(plan['polys'])} ({len(q['pts'])} pts, level {q['ci']})", flush=True)
        time.sleep(PAUSE)
        if dialog_open():
            alarm(i, "Alert oder modaler Dialog")


if __name__ == "__main__":
    main()
