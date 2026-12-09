#!/usr/bin/python
"""Draw a figure_plan.py plan in Illustrator CS6 on an OS X host with the REAL mouse and the pen tool.

Runs ON the painting Mac (Mac Pro 3,1, El Capitan, /usr/bin/python 2.7 + PyObjC Quartz):
    /usr/bin/python il_painter_mac.py plan.json [start] [stop]
Every path is drawn with the pen tool, one real mouse click per anchor and a last click on the first anchor to
close it. Only the settings go through Illustrator's scripting (a painter mixing paint): the fill colour for the
next path, no stroke, deselect. After each path the script reads the new path back (anchors, closed) and logs a
mismatch, so a click that the pen took for something else (an anchor of its own path deleted, a path closed early)
shows up instead of passing silently.
Illustrator must have Smart Guides OFF (View, Cmd-U): they snap every click up to 4 pt to nearby anchors and to
horizontal/vertical alignments, coincident anchors merge, and paths lose points (2026-12-07: 65 of 88 paths). The
prefs file also has /disableAutoAddDelete 1 and /snapToPoint 0 (backup: "Adobe Illustrator Prefs.vor-pen-2026-12-07").
Setup: a 1280 x 1024 pt RGB document at 100 % (made if none is open); the screen<->document map is measured with
two pen clicks before drawing (no guessing at window chrome). Written 2026-12-07 for ComfyUI_00035_.png.
"""
import json, subprocess, sys, time
import Quartz

APP = "/Applications/Adobe Illustrator CS6/Adobe Illustrator.app"
JSX = "/tmp/painter/il_cmd.jsx"
CLICK_DT = 0.035
# VIEW="zoom, x, y": draw zoomed in, centred on image point (x, y) - for a detail pass (detail_plan.py): at 400 %
# a click lands within a quarter point and MIN_D (screen px) allows anchors 1 pt apart. Default: 100 %, artboard centre.
VIEW = [float(v) for v in __import__("os").environ.get("VIEW", "1,-1,-1").split(",")]
VIEWJS = ""


def js(code):
    open(JSX, "w").write("(function(){try{%s}catch(e){return 'ERR '+e+' line '+e.line}})()" % code)
    out = subprocess.check_output(["osascript", "-e", 'tell application "%s" to do javascript (read POSIX file "%s")' % (APP, JSX)]).strip()
    if out.startswith("ERR"):
        raise SystemExit("illustrator: %s in %s" % (out, code[:100]))
    return out


def activate():
    subprocess.call(["osascript", "-e", 'tell application "%s" to activate' % APP])
    time.sleep(0.6)


def mouse(kind, p):
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, Quartz.CGEventCreateMouseEvent(None, kind, p, Quartz.kCGMouseButtonLeft))


def click(p):
    mouse(Quartz.kCGEventMouseMoved, p); time.sleep(CLICK_DT)
    mouse(Quartz.kCGEventLeftMouseDown, p); time.sleep(0.02)
    mouse(Quartz.kCGEventLeftMouseUp, p); time.sleep(CLICK_DT)


def key(code, flags=0):
    """flags are set on EVERY event (0 included) and the Command key is released after a Command chord:
    2026-12-07 a Cmd-U left Command 'down', the next plain "p" (pen) arrived as Cmd-P and opened Print"""
    for down in (True, False):
        e = Quartz.CGEventCreateKeyboardEvent(None, code, down)
        Quartz.CGEventSetFlags(e, flags if down else 0)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, e)
        time.sleep(0.03)
    if flags:
        e = Quartz.CGEventCreateKeyboardEvent(None, 55, False)
        Quartz.CGEventSetFlags(e, 0)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, e)
        time.sleep(0.05)


def pen():
    key(35)                                  # "p"


def setup(W, H):
    global VIEWJS
    z, vx, vy = VIEW
    VIEWJS = ("var v = d.views[0]; v.zoom = %g; var ab = d.artboards[0].artboardRect;" % z +
              ("v.centerPoint = [(ab[0]+ab[2])/2, (ab[1]+ab[3])/2];" if vx < 0 else
               "v.centerPoint = [ab[0] + %g * (ab[2]-ab[0]) / %d, ab[1] + %g * (ab[3]-ab[1]) / %d];" % (vx, W, vy, H)))
    r = js("var d = app.documents.length ? app.activeDocument : app.documents.add(DocumentColorSpace.RGB, %d, %d);"
           "d.activate();" % (W, H) + VIEWJS +
           "d.defaultStroked = false; d.defaultFilled = true;"
           "try { app.preferences.setBooleanPreference('disableAutoAddDelete', true); } catch (e) {}"
           "return ab.join(',') + '|' + d.name;")
    ab, name = r.split("|")
    return [float(v) for v in ab.split(",")], name


def last_path():
    """-> (anchors, closed, x0, y0) of the newest path, or None"""
    r = js("var d = app.activeDocument; if (!d.pathItems.length) return 'none'; var p = d.pathItems[0];"
           "return p.pathPoints.length + ',' + p.closed + ',' + p.pathPoints[0].anchor[0] + ',' + p.pathPoints[0].anchor[1];")
    if r == "none":
        return None
    n, c, x, y = r.split(",")
    return int(n), c == "true", float(x), float(y)


def calibrate():
    """two pen clicks at known screen points -> the screen<->document map; the test path is removed"""
    js("app.activeDocument.selection = null;")
    activate(); pen()
    pts = [(900.0, 500.0), (1500.0, 1100.0)]
    found = []
    for p in pts:
        click(p)
        found.append(last_path())
        js("app.activeDocument.selection = null; if (app.activeDocument.pathItems.length) app.activeDocument.pathItems[0].remove();")
        pen()
    (_, _, ax, ay), (_, _, bx, by) = found
    sx = (pts[1][0] - pts[0][0]) / (bx - ax); sy = (pts[1][1] - pts[0][1]) / (by - ay)
    return lambda dx, dy: (pts[0][0] + (dx - ax) * sx, pts[0][1] + (dy - ay) * sy)


def set_fill(rgb):
    # defaultFilled = true AFTER the colour reset it to white (2026-12-07: three white paths) - flags first, colour last;
    # the colour is read back so a silent reset cannot recur
    # the view is put back where the calibration measured it before EVERY path: 2026-12-07 it scrolled 16 pt during
    # a run (the operator's mouse came in) and everything drawn after it sat 16 pt too high
    r = js("var c = new RGBColor(); c.red = %d; c.green = %d; c.blue = %d; var d = app.activeDocument; d.selection = null;"
           % tuple(rgb) + VIEWJS +
           "d.defaultStroked = false; d.defaultFilled = true; d.defaultFillColor = c; var f = d.defaultFillColor;"
           "return Math.round(f.red) + ',' + Math.round(f.green) + ',' + Math.round(f.blue);")
    if [int(v) for v in r.split(",")] != [int(v) for v in rgb]:
        raise SystemExit("fill colour did not take: wanted %s, Illustrator has %s" % (rgb, r))


MIN_D = 4.0      # 2026-12-07 first run: 65 of 88 paths lost anchors - the pen deletes/closes on a click near an anchor


def thin(pts):
    """drop anchors closer than MIN_D to the previous kept one or to any kept one (not the first: that one closes)"""
    out = []
    for p in pts:
        if all((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 >= MIN_D ** 2 for q in out):
            out.append(p)
    return out


def draw(sp, dt):
    global CLICK_DT
    CLICK_DT = dt
    pen()
    for p in sp:
        click(p)
    click(sp[0])                             # on the first anchor: closes the path
    return last_path()


def main():
    plan = json.load(open(sys.argv[1]))
    start = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    stop = int(sys.argv[3]) if len(sys.argv) > 3 else len(plan["polys"])
    W, H = plan["size"]
    activate()
    ab, name = setup(W, H)
    l, t, r, b = ab
    doc = lambda x, y: (l + x * (r - l) / float(W), t + y * (b - t) / float(H))
    to_screen = calibrate()
    screen = lambda x, y: to_screen(*doc(x, y))
    print("document %s artboard %s; image (0,0) -> screen %s, (%d,%d) -> %s" % (name, ab, screen(0, 0), W, H, screen(W, H)))
    t0, bad = time.time(), []
    for i, q in enumerate(plan["polys"]):
        if i < start or i >= stop:
            continue
        set_fill(q["rgb"])
        activate() if i == start else None
        pen()
        sp = thin([screen(x, y) for x, y in q["pts"]])
        if len(sp) < 3:
            continue
        speeds = (0.035, 0.08)
        for n, dt in enumerate(speeds):      # a wrong path is drawn again, slower; the LAST try is always kept
            got = draw(sp, dt)               # (2026-12-07: removing it too made whole objects vanish)
            if got and got[0] == len(sp) and got[1]:
                break
            if n + 1 < speeds.__len__():
                print("  path %d (%s): planned %d anchors, got %s - again slower" % (i, q.get("what"), len(sp), got))
                js("var d = app.activeDocument; d.selection = null; d.pathItems[0].remove(); return 'ok';")
            else:
                print("  path %d (%s): planned %d anchors, got %s - KEPT" % (i, q.get("what"), len(sp), got))
                if got and not got[1]:       # never leave an open path: the next path would continue it
                    js("var p = app.activeDocument.pathItems[0]; p.closed = true; app.activeDocument.selection = null; return 'ok';")
                bad.append(i)
        if i % 10 == 0:
            print("%6.0fs path %d/%d" % (time.time() - t0, i + 1, len(plan["polys"])))
        sys.stdout.flush()
    js("app.activeDocument.selection = null;")
    mouse(Quartz.kCGEventMouseMoved, (2400, 800))
    print("done %d paths in %.0fs, %d mismatches %s" % (stop - start, time.time() - t0, len(bad), bad))


if __name__ == "__main__":
    main()
