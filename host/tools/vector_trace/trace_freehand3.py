"""Draw plan.json (vectorize_fh.py) in Aldus FreeHand 3.0 (German) on the G4 with the virtual mouse.

Run with APPLEBRIDGE_CTRL_PORT=<the guest's control port> (g4: 9091).
  trace_freehand3.py plan.json colors        define the K named colours C1..CK (Einstellung > Farben...)
  trace_freehand3.py plan.json draw [start]  one pen path per region, filled from the Farben palette

Layout this assumes (measured 2026-12-07, 1024x768, FreeHand 3.0 on native OS 9.2.2):
  toolbox at the top left; the Farben palette dragged to x ~800 with its target set to "Fuellung"
  (the fill indicator clicked) and the default stroke set to "Keine" with nothing selected;
  its rows are 16 px apart: Keine 489, Weiss 505, Schwarz 521, then the colours in creation order.
  FIRST_ROW is the row of C1 (after any test colour such as T1).
Learned: Tab deselects (a new pen path must not continue the last one); a pen path is closed by
clicking its first point again; colour fields take typed percentages, Tab moves between them.
"""
import json, os, sys, time
sys.path.insert(0, '/Users/pitforster/Documents/Dev/AppleBridge_Working')
from mcp import tools

PEN = (56, 141)
MENU_FARBEN = (387, 123)          # Einstellung > Farben...
NAME_FIELD = (444, 100)
ROW_X, ROW_H = 860, 16
FIRST_ROW = int(os.environ.get("FH_FIRST_ROW", 553))   # 537 in a fresh document without the test colour T1
BUDGET = 60                       # steps per gesture (the daemon holds 64)
LAST = [None]


def fits(b):
    try:
        return len(tools.build_gesture(b)) <= BUDGET
    except ValueError:
        return False


def end_point(a):
    for k in ("click", "press", "move"):
        if k in a:
            return a[k]
    return a["drag"][1] if "drag" in a else None


def run(actions):
    batch = []

    def flush():
        if batch:
            g = ([{"move": LAST[0]}] if LAST[0] else []) + batch
            r = tools.mac_pointer(actions=g)
            if not (r.get("success") and r.get("finished")):
                raise SystemExit(f"gesture failed: {g} {r}")
            LAST[0] = end_point(batch[-1]) or LAST[0]
            batch.clear()
    for a in actions:
        head = [{"move": LAST[0]}] if LAST[0] else []
        if batch and not fits(head + batch + [a]):
            flush()
        batch.append(a)
    flush()


def click(p): return {"click": list(p)}


def define_colors(colors):
    for i, rgb in enumerate(colors, 1):
        run([{"menu": list(MENU_FARBEN)}, {"wait": 40}, click(NAME_FIELD)])
        pct = [round(v * 100 / 255) for v in rgb]
        tools.mac_type(f"C{i}\t{pct[0]}\t{pct[1]}\t{pct[2]}")
        time.sleep(0.3)
        tools.mac_key(key="return")
        time.sleep(0.8)
        print(f"C{i} = {pct}", flush=True)


MIN_D = 8                         # FreeHand reads two pen clicks this close as a double-click: the path ends


def spaced(pts):
    out = []
    for p in pts:
        if not out or max(abs(p[0] - out[-1][0]), abs(p[1] - out[-1][1])) >= MIN_D:
            out.append(p)
    while len(out) > 3 and max(abs(out[-1][0] - out[0][0]), abs(out[-1][1] - out[0][1])) < MIN_D:
        out.pop()                 # the closing click on pts[0] must not double-click the last point
    return out


def draw(polys, start=0):
    t0 = time.time()
    for i, q in enumerate(polys[start:], start):
        tools.mac_key(key="tab")                       # deselect: the pen must start a NEW path
        pts = spaced(q["pts"])
        if len(pts) < 3:
            continue
        row = (ROW_X, FIRST_ROW + ROW_H * q["ci"])
        run([click(PEN), {"wait": 10}] + [click(p) for p in pts] + [click(pts[0]), {"wait": 6}, click(row)])
        print(f"{time.time() - t0:6.0f}s poly {i + 1}/{len(polys)} ({len(pts)} pts, C{q['ci'] + 1})", flush=True)
    tools.mac_key(key="tab")
    run([{"move": [990, 740]}])


if __name__ == "__main__":
    plan = json.load(open(sys.argv[1]))
    if sys.argv[2] == "colors":
        define_colors(plan["colors"])
    else:
        n = int(sys.argv[4]) if len(sys.argv) > 4 else None
        start = int(sys.argv[3]) if len(sys.argv) > 3 else 0
        polys = plan["polys"][: n] if n else plan["polys"]
        draw(polys, start)
