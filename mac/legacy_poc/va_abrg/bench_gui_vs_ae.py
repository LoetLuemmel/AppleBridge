"""Visual Architect layout task: GUI agent vs. patched-in Apple Events (mbp2013, 2026-12-11).

Task (forward): button id 1 by +40/+20, text id 5 by 0/+30, button width +20, save.  Backward undoes it.
Runs go in pairs that return to the start: (mouse fwd, AE back), (AE fwd, mouse back), ... 10 runs per method.
Each run is timed from its first action to a pans read that confirms the result (both paths end the same way).
Correctness: pans after the run against pans before + the intended delta (pixel-exact).
Run with APPLEBRIDGE_CTRL_PORT=9011 and the Main view open and front in VA ABrg 9."""
import json, os, sys, time
sys.path.insert(0, "/Users/pitforster/Documents/Dev/AppleBridge_Working")
from mcp import tools as T

OFF = (12, 58)                      # screen = enclosure position + OFF (measured: button 29,84 -> 41,142)
WIN = int(sys.argv[1])              # Main's WindowPtr from 'wins'
PAIRS = int(sys.argv[2]) if len(sys.argv) > 2 else 5


def ae(eid, params="'----':null()"):
    r = T.mac_send_apple_event(target_creator="BobF", event_class="ABrg", event_id=eid,
                               parameters=params, wait_seconds=20)
    if not r.get("success"):
        raise RuntimeError(f"{eid}: {r.get('error')}")
    return r.get("reply_value")


def panes():
    v, cur, out, i = ae("pans"), None, {}, 0
    while i < len(v):
        if isinstance(v[i], str):
            cur = v[i]; i += 1; continue
        d, cls, pid, h, vv, w, hh = v[i:i + 7]; i += 7
        if cur == "Main" and pid in (1, 5):
            out[pid] = (h, vv, w, hh)
    return out


def glide(steps, p1, p2, n=6):
    for k in range(1, n + 1):
        steps.append([4, p1[0] + (p2[0] - p1[0]) * k // n, p1[1] + (p2[1] - p1[1]) * k // n, 1])


def drag(p1, p2, select=True):
    s = [[3, p1[0], p1[1], 0]]
    if select:                                   # VA: the first click selects, only a held press drags
        s += [[3, p1[0], p1[1], 1], [60, p1[0], p1[1], 0]]   # > double-click time, or VA opens the pane inspector
    s += [[30, p1[0], p1[1], 1]]
    glide(s, p1, p2)
    s += [[20, p2[0], p2[1], 1], [5, p2[0], p2[1], 0]]
    r = T.mac_pointer(steps=s, wait=True)
    if not r.get("success"):
        raise RuntimeError(f"pointer: {r.get('error')}")


def scr(h, v):
    return (h + OFF[0], v + OFF[1])


def mouse_run(sgn, st):
    bh, bv, bw, bhh = st[1]; th, tv, tw, thh = st[5]
    c = scr(bh + bw // 2, bv + bhh // 2)
    drag(c, (c[0] + 40 * sgn, c[1] + 20 * sgn))
    c = scr(th + tw // 2, tv + thh // 2)
    drag(c, (c[0], c[1] + 30 * sgn))
    nbh, nbv = bh + 40 * sgn, bv + 20 * sgn
    c = scr(nbh + 6, nbv + 6)                    # select the button again (a click inside, away from its title)
    T.mac_pointer(steps=[[3, c[0], c[1], 0], [3, c[0], c[1], 1], [10, c[0], c[1], 0]], wait=True)
    hnd = scr(nbh + bw - 1, nbv + bhh - 1)       # VA's grow handle: the frame's bottom-right corner
    drag(hnd, (hnd[0] + 20 * sgn, hnd[1]), select=False)
    r = T._inject("KEY:115:1:256", {})           # Cmd-S
    if not r.get("success"):
        raise RuntimeError(f"Cmd-S: {r.get('error')}")


def dclick(pt):
    T.mac_pointer(steps=[[3, pt[0], pt[1], 0], [3, pt[0], pt[1], 1], [6, pt[0], pt[1], 0],
                         [3, pt[0], pt[1], 1], [6, pt[0], pt[1], 0]], wait=True)


MISSES = []

def front():
    return [x for x in ae("wins") if isinstance(x, str) and x != "Tools"][0]   # "Tools" is a floating palette, always first


def open_inspector(pt):                          # a careful GUI agent looks before it types: verify, retry twice
    for k in range(3):                           # select with one click, then Pane > Pane Info... by menu
        T.mac_pointer(steps=[[3, pt[0], pt[1], 0], [3, pt[0], pt[1], 1], [6, pt[0], pt[1], 0]], wait=True)
        T.mac_pointer(actions=[{"menu": [177, 27]}], wait=True)   # Pane > Pane Info... (its Cmd-I is Style > Italic!)
        if front() not in ("Main", "Visual Architect.rsrc"):
            return
        MISSES.append(pt); time.sleep(0.6)
    raise RuntimeError(f"inspector did not open at {pt}")


def fields(vals):                                # inspector: Identifier is selected; Tab -> Left, Top, Width, Height
    for x in vals:
        T.mac_key(key="tab")
        if x is not None:
            T.mac_type(str(x))
    T.mac_key(key="tab")                         # the last value is applied on Tab
    if front() in ("Main", "Visual Architect.rsrc"):
        raise RuntimeError("inspector no longer in front: Cmd-W withheld")
    T.mac_key(key="w", modifiers=["command"])    # close the inspector


def insp_run(sgn, st):
    (bh, bv, bw, bhh), (th, tv, tw, thh) = st[1], st[5]
    open_inspector(scr(bh + 4, bv + 4))          # the button's corner: its centre is the title
    fields([bh + 40 * sgn, bv + 20 * sgn, bw + 20 * sgn])
    open_inspector(scr(th + tw // 2, tv + thh // 2))   # the text is grabbed on its glyphs only
    fields([None, tv + 30 * sgn])
    T.mac_key(key="s", modifiers=["command"])


def ae_run(sgn, st):
    p = lambda pid, dh, dv: f"'----':long({WIN}), pane:long({pid}), 'dh  ':long({dh}), 'dv  ':long({dv})"
    ae("move", p(1, 40 * sgn, 20 * sgn))
    ae("move", p(5, 0, 30 * sgn))
    ae("size", p(1, 20 * sgn, 0))
    ae("save", f"'----':long({WIN})")


def expect(st, sgn):
    (bh, bv, bw, bhh), (th, tv, tw, thh) = st[1], st[5]
    return {1: (bh + 40 * sgn, bv + 20 * sgn, bw + 20 * sgn, bhh), 5: (th, tv + 30 * sgn, tw, thh)}


def run(kind, sgn):
    st = panes()
    m0 = len(MISSES)
    t0 = time.time()
    try:
        {"mouse": mouse_run, "insp": insp_run, "ae": ae_run}[kind](sgn, st)
        err = None
    except Exception as e:
        err = str(e)
    got = panes()
    dt = time.time() - t0
    exp = expect(st, sgn)
    ok = got == exp
    rec = {"kind": kind, "dir": sgn, "seconds": round(dt, 2), "ok": ok, "misses": len(MISSES) - m0, "before": st, "expected": exp, "got": got,
           "error": err}
    print(json.dumps(rec), flush=True)
    return rec


if __name__ == "__main__":
    out = []
    for i in range(PAIRS):
        out.append(run("insp", +1)); out.append(run("insp", -1))
    for i in range(PAIRS):                       # blocks, not interleaved: before v10 an AE move left VA's
        out.append(run("ae", +1)); out.append(run("ae", -1))   # editor record behind (found and fixed 2026-12-11)
    json.dump(out, open(os.path.join(os.path.dirname(__file__), "bench_result.json"), "w"), indent=1)
