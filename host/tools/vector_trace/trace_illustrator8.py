"""Draw plan.json in Illustrator 8 on the G4 with the virtual mouse: one pen path per posterised region."""
import json, sys, time
sys.path.insert(0, '/Users/pitforster/Documents/Dev/AppleBridge_Working')
from mcp import tools

SEL, PEN, RECT = (41, 111), (41, 135), (65, 157)
FILL, STROKE, DEFAULT, NONE, WHITE = (39, 345), (70, 375), (37, 374), (802, 388), (834, 388)
SLIDERS = (224, 247, 269)                      # R G B tracks (palette in RGB mode); v at x = 847 + v * 103 / 255
BUDGET = 52                                    # steps per gesture (the daemon holds 64)

LAST = [None]                                  # where the pointer is: each gesture starts there and glides on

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
def press(p): return {"press": list(p), "ticks": 12}

def cmyk(rgb):
    r, g, b = (v / 255 for v in rgb)
    k = 1 - max(r, g, b)
    if k >= 0.999:
        return 0, 0, 0, 100
    c, m, y = ((1 - v - k) / (1 - k) for v in (r, g, b))
    return [round(100 * v) for v in (c, m, y, k)]

def colour(rgb):
    return [press((round(847 + v * 103 / 255) if v > 2 else 844, y)) for v, y in zip(rgb, SLIDERS)]

def main(plan, start=0):
    polys = json.load(open(plan))["polys"]
    if start == 0:
        tools.mac_key(key="a", modifiers=["command"]); tools.mac_key(key="delete"); time.sleep(0.5)
        run([click(STROKE), click(NONE), click(FILL)])   # no swatch for the fill: it would put the palette back to CMYK
    t0 = time.time()
    for i, q in enumerate(polys[start:], start):
        tools.mac_key(key="a", modifiers=["command", "shift"])          # deselect: the pen must start a NEW path
        pts = q["pts"]
        if q.get("rect"):
            acts = [click(RECT), {"drag": [pts[0], pts[2]]}]
        else:
            acts = [click(PEN)] + [click(p) for p in pts] + [click(pts[0]), click(SEL)]
        run(acts + colour(q["rgb"]))
        print(f"{time.time() - t0:6.0f}s poly {i + 1}/{len(polys)} ({len(pts)} pts)", flush=True)
    tools.mac_key(key="a", modifiers=["command", "shift"])
    run([{"move": [790, 700]}])

if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 0)