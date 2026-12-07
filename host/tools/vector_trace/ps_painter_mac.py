#!/usr/bin/python
"""Paint a stroke list in Photoshop CS6 on an OS X host with the REAL mouse (Quartz events).

Runs ON the painting Mac (Mac Pro 3,1, El Capitan, system /usr/bin/python 2.7 + PyObjC Quartz):
    /usr/bin/python ps_painter_mac.py plan.json [start]
plan.json: {"origin": [sx, sy], "ops": [...]} with ops
    {"tool": "paintbrushTool" | "smudgeTool" | ...}   selected with ActionManager 'slct' (CS6 has no app.currentTool)
    {"brush": [diameter_px, hardness_pct]}            the current tool's tip (ActionManager)
    {"opacity": 0..9}                                 digit key: 1 = 10 % ... 9 = 90 %, 0 = 100 %
    {"grey": 0..255}                                  foreground colour
    {"stroke": [[x, y], ...], "dt": s}                one drag in DOCUMENT pixels
    {"js": "..."}                                     a finishing command (e.g. desaturate)
Only the settings go through Photoshop's scripting (a painter mixing paint); every mark on the
canvas is a mouse drag. Prints progress every 50 strokes. Measured 2026-12-07.
"""
import json, subprocess, sys, time
import Quartz

DIGIT = {1: 18, 2: 19, 3: 20, 4: 21, 5: 23, 6: 22, 7: 26, 8: 28, 9: 25, 0: 29}


JSX = "/tmp/painter/cmd.jsx"


def js(code):
    """Run JavaScript in Photoshop from a file; errors come back as text, never as a modal alert."""
    open(JSX, "w").write("try{%s;'ok'}catch(e){'ERR '+e}" % code)
    out = subprocess.check_output(["osascript", "-e",
                                   'tell application "Adobe Photoshop CS6" to do javascript (read POSIX file "%s")' % JSX]).strip()
    if out.startswith("ERR"):
        raise SystemExit("photoshop: %s in %s" % (out, code[:80]))
    return out


def set_tool(name):
    js("var r=new ActionReference();r.putClass(stringIDToTypeID('%s'));var d=new ActionDescriptor();"
       "d.putReference(charIDToTypeID('null'),r);executeAction(charIDToTypeID('slct'),d,DialogModes.NO)" % name)


def set_grey(g):
    js("var c=new SolidColor();c.rgb.red=%d;c.rgb.green=%d;c.rgb.blue=%d;app.foregroundColor=c;" % (g, g, g))


def set_brush(diam, hard):
    js("var r=new ActionReference();r.putEnumerated(charIDToTypeID('Brsh'),charIDToTypeID('Ordn'),charIDToTypeID('Trgt'));"
       "var d=new ActionDescriptor();d.putReference(charIDToTypeID('null'),r);var b=new ActionDescriptor();"
       "b.putUnitDouble(stringIDToTypeID('masterDiameter'),charIDToTypeID('#Pxl'),%d);"
       "b.putUnitDouble(charIDToTypeID('Hrdn'),charIDToTypeID('#Prc'),%d);"
       "d.putObject(charIDToTypeID('T   '),charIDToTypeID('Brsh'),b);executeAction(charIDToTypeID('setd'),d,DialogModes.NO);" % (diam, hard))


def key(code):
    for down in (True, False):
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, Quartz.CGEventCreateKeyboardEvent(None, code, down))
        time.sleep(0.02)


def mouse(kind, p):
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, Quartz.CGEventCreateMouseEvent(None, kind, p, Quartz.kCGMouseButtonLeft))


def drag(pts, ox, oy, dt):
    sp = [(ox + x, oy + y) for x, y in pts]
    mouse(Quartz.kCGEventMouseMoved, sp[0]); time.sleep(0.02)
    mouse(Quartz.kCGEventLeftMouseDown, sp[0]); time.sleep(0.02)
    for a, b in zip(sp, sp[1:]):                     # interpolate: an event every <= 4 px
        n = max(1, int(max(abs(b[0] - a[0]), abs(b[1] - a[1])) / 4))
        for i in range(1, n + 1):
            mouse(Quartz.kCGEventLeftMouseDragged, (a[0] + (b[0] - a[0]) * i / float(n), a[1] + (b[1] - a[1]) * i / float(n)))
            time.sleep(dt)
    mouse(Quartz.kCGEventLeftMouseUp, sp[-1]); time.sleep(0.03)


def main():
    plan = json.load(open(sys.argv[1]))
    start = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    ox, oy = plan["origin"]
    t0, n = time.time(), 0
    for i, op in enumerate(plan["ops"]):
        if "tool" in op:
            set_tool(op["tool"])
        elif "brush" in op:
            set_brush(*op["brush"])
        elif "opacity" in op:
            key(DIGIT[op["opacity"]])
        elif "js" in op:
            js(op["js"])
        elif "grey" in op:
            set_grey(op["grey"])
        elif "stroke" in op:
            n += 1
            if i < start:
                continue
            drag(op["stroke"], ox, oy, op.get("dt", 0.004))
            if n % 50 == 0:
                print("%6.0fs op %d/%d strokes %d" % (time.time() - t0, i, len(plan["ops"]), n))
                sys.stdout.flush()
    mouse(Quartz.kCGEventMouseMoved, (ox + 1450, oy + 500))
    print("done %d strokes in %.0fs" % (n, time.time() - t0))


if __name__ == "__main__":
    main()
