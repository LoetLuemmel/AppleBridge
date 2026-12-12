"""A layout spec, end to end and hands-free: layout, code, build, run, behavioural check (V3, D-039).

    va_wish.py spec.json [--keep] [--shots DIR]   ->  one JSON verdict on stdout

    verdict: "pass" | "fail" (a test step not met) | "compile" (the user class did not compile) |
             "layout" (VA did not build the spec's window) | "invalid" (the spec) | "error" (the pipeline)

Steps, all measured on mbp2013 (2026-12-12):
  1. va_layout.Project: copy, TPM, VA, apply, verify.               (~30 s)
  2. KAHL/MAKE, Generate All, user class, KAHL/MAKE.               (~75 s)
  3. VA quits; TPM to the front; Build Application; Rez SIZE.       (va_client.build_application)
  4. TPM quits; the program starts; its window is found on screen; the test steps run.
  5. The program and the copy go away (unless --keep).

The window is found, not assumed: Vision OCR (host/ocr/ocr_boxes.swift) reads the screen, and the centre of a button's
title is the centre of that button's pane, so the content origin is that point minus the pane's centre in window
coordinates (nams gave the pane's place and size). Clicks go through the virtual mouse (a TCL control tracks the
real pointer, so a synthetic click would not reach it). An expected text passes when Vision reads it anywhere on the
screen: an alert is a window of its own.
"""
import base64
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import va_client as V  # noqa: E402
import va_layout as L  # noqa: E402
import va_spec as S    # noqa: E402

T = V.T
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
OCR_SRC = os.path.join(REPO, "host", "ocr", "ocr_boxes.swift")
OCR_BIN = os.path.expanduser("~/.applebridge/bin/ocr_boxes")
APP_NAME = "SayHello"          # the template project's application name (Build Application keeps it)
KEYS = {k: k for k in S.KEYS}


# -- seeing --------------------------------------------------------------------------------------------------------
def ocr_bin():
    if not os.path.exists(OCR_BIN) or os.path.getmtime(OCR_BIN) < os.path.getmtime(OCR_SRC):
        os.makedirs(os.path.dirname(OCR_BIN), exist_ok=True)
        subprocess.run(["swiftc", "-O", OCR_SRC, "-o", OCR_BIN], check=True, capture_output=True)
    return OCR_BIN


def screen(path, tries=3, pause=10.0):
    """One capture, retried: a single control-server timeout (V4 run 4, 2026-12-12) otherwise turned one stall of
    the bridge into an `error` verdict and left the program running."""
    for i in range(tries):
        r = T.mac_screenshot()
        if r.get("success") and r.get("image"):
            break
        if i + 1 < tries:
            time.sleep(pause)
    else:
        raise RuntimeError(f"no screenshot: {r.get('error')}")
    with open(path, "wb") as f:
        f.write(base64.b64decode(r["image"]))
    return path


def read_screen(path):
    out = subprocess.run([ocr_bin(), path], capture_output=True, text=True, timeout=60).stdout
    boxes = []
    for line in out.splitlines():
        try:
            boxes.append(json.loads(line))
        except ValueError:
            pass
    return boxes


def norm(s):
    return " ".join(s.split())


def squeeze(s):
    return "".join(s.split())


def found(text, boxes, min_conf=0.5):
    """Spacing is the reader's, not the program's: Vision read "10 x 7 = 70" as "10 н 7 =70" and "= 70" in the
    same picture at another scale (Einmaleins, 2026-12-12), so blanks do not count."""
    want = squeeze(text)
    return any(want in squeeze(b["text"]) for b in boxes if b.get("conf", 0) >= min_conf)


# Inside the program's own window a lower confidence is enough. Vision gives only 0.3, 0.5 or 1.0, and an
# unfamiliar line ("9 x 7 = 63", its x read as a Cyrillic letter) gets 0.3 with every digit right. Three characters
# or more, read in the program's window, do not match by chance. Elsewhere on the screen, 0.5 still applies.
WINDOW_CONF = 0.3


def new_boxes(boxes, baseline, slack=6):
    """Boxes that were not on the screen when the program started (same text within `slack` pixels): the desktop's
    own labels ("Apprentice 3") must not satisfy an expected "3" (Counter, mbp2013, 2026-12-12)."""
    def seen(b):
        return any(norm(a["text"]) == norm(b["text"]) and abs(a["x"] - b["x"]) <= slack
                   and abs(a["y"] - b["y"]) <= slack for a in baseline)
    return [b for b in boxes if not seen(b)]


def window_region(origin):
    """The program's window on screen, title bar and frame included, clipped to the 1024x768 screen."""
    x, y = max(0, origin[0] - 6), max(0, origin[1] - 24)
    return [x, y, min(1024 - x, S.WINDOW_W + 40), min(768 - y, S.WINDOW_H + 48)]


def read_region(path, region, scale=3):
    out = subprocess.run([ocr_bin(), path] + [str(v) for v in region] + [str(scale)],
                         capture_output=True, text=True, timeout=60).stdout
    boxes = []
    for line in out.splitlines():
        try:
            boxes.append(json.loads(line))
        except ValueError:
            pass
    return boxes


def expect_met(text, shot, origin, baseline):
    """-> (met, what was read). The window is read on its own (a crop reads small Chicago text far better than the
    whole screen: "Hello, World!" 1.00 in the crop, "fHello, worid!" on the full screen); the rest of the screen
    counts only where it changed since the start, which is where an alert appears."""
    win = read_region(shot, window_region(origin))
    if found(text, win, WINDOW_CONF):
        return True, [b["text"] for b in win]
    fresh = new_boxes(read_screen(shot), baseline)
    return found(text, fresh), [b["text"] for b in win] + [b["text"] for b in fresh]


# Where a static text's first line sits inside its pane, measured on mbp2013 (2026-12-12, Counter's "Count: 0" at
# pane (20, 20) read at x 22, centre y 69.5 with the content origin at (0, 40)): 2 px in, centre 9 px down.
STATIC_DX, STATIC_DY = 2, 9


def find_origin(spec, names, panes, boxes):
    """-> (x, y) of the window's content origin on screen, else None. A button's title is centred in its pane, so
    its read centre minus the pane's centre gives the origin; failing that, a static text's read left edge and
    first line (STATIC_DX/DY). Vision can merge neighbouring button titles into one line ("+1 ) | Reset"), so
    buttons alone are not enough. Only an unambiguous read at confidence 0.5 or more counts."""
    by = {p["name"]: p for p in panes}
    for kinds in (("button",), ("static",)):
        for pane in spec["panes"]:
            if pane["kind"] not in kinds:
                continue
            p = by.get(names[pane["id"]])
            hits = [b for b in boxes if norm(b["text"]) == norm(pane["title"]) and b.get("conf", 0) >= 0.5]
            if p is None or len(hits) != 1:
                continue
            b = hits[0]
            cy = b["y"] + b["h"] / 2.0
            if pane["kind"] == "button":
                cx = b["x"] + b["w"] / 2.0
                return round(cx - (p["h"] + p["width"] / 2.0)), round(cy - (p["v"] + p["height"] / 2.0))
            return b["x"] - p["h"] - STATIC_DX, round(cy - p["v"] - STATIC_DY)
    hits = [b for b in boxes if norm(b["text"]) == WINDOW_TITLE and b.get("conf", 0) >= 0.5]
    if len(hits) == 1:                                   # the last resort: the title bar, whatever the author wrote
        b = hits[0]
        return round(b["x"] + b["w"] / 2.0 + TITLE_DX), round(b["y"] + b["h"] / 2.0 + TITLE_DY)
    return None


# The template's window title, and where the content origin lies from the centre of its read box. Measured on
# 2026-12-12 over 8 program starts on mbp2013 (model runs 1 and 2): the title read at confidence 1.0 every time, and
# the origin found from a button or static text lay at dx -260..-265, dy 3.5..8.5 from it. A program whose only
# titles are "OK" (two characters, which Vision does not read) and a blank or one-character static had no anchor and
# came back as `error` with its window drawn correctly (model run 2: qwen2.5-coder:32b, ggT and Rueckwaerts).
WINDOW_TITLE = "AppleBridge Demo 1"
TITLE_DX, TITLE_DY = -262, 7


# Where a TCL program's first window opens, title bar included, with room to spare. Read on its own when the full
# screen gave no unambiguous title: Einmaleins' "OK" read "0K" and "Zahl:" at 0.3 on the full screen (2026-12-12).
START_REGION = [0, 20, 600, 280]


def click_point(kind, p, origin):
    """Where to click a pane: a check box or radio button on its box (left end), anything else in its centre."""
    ox, oy = origin
    cy = oy + p["v"] + p["height"] // 2
    if kind in ("check", "radio"):
        return [ox + p["h"] + 7, cy]
    return [ox + p["h"] + p["width"] // 2, cy]


# -- the run -------------------------------------------------------------------------------------------------------
def run(spec, keep=False, shots=None):
    shots = shots or os.path.join(os.environ.get("TMPDIR", "/tmp"), "va_wish")
    os.makedirs(shots, exist_ok=True)
    out = {"spec": spec.get("name"), "verdict": "error", "steps": [], "t": {}}
    problems = S.validate(spec)
    if problems:
        out.update(verdict="invalid", problems=problems)
        return out
    t0 = time.time()
    p = L.Project("VAW " + spec["name"][:20], keep=keep)
    app = None
    started = False
    try:
        p.open()
        names = p.apply(spec)
        out["names"] = names
        panes = p.va.panes()
        out["layout"] = L.verify(spec, names, panes)
        out["t"]["layout"] = round(time.time() - t0, 1)
        if out["layout"]:
            out["verdict"] = "layout"
            return out
        ptrs, info = p.generate()
        build = p.compile(p.write_user_class(spec, names, ptrs))
        out["build"] = build
        out["t"]["code"] = round(time.time() - t0, 1)
        if not build["compiled"]:
            out["verdict"] = "compile"
            return out
        T.mac_send_apple_event(target_creator="BobF", event_class="aevt", event_id="quit", wait_seconds=20)
        time.sleep(2)
        T.launch_app(path=L.TPM_APP, settle_seconds=3)           # TPM to the front for its Project menu
        listing = V.build_application(p.folder, APP_NAME)
        out["app"] = {"size": listing.get("size"), "creator": listing.get("creator")}
        T.mac_send_apple_event(target_creator="KAHL", event_class="aevt", event_id="quit", wait_seconds=20)
        time.sleep(2)
        out["t"]["build"] = round(time.time() - t0, 1)
        r = T.launch_app(path=p.folder + APP_NAME, settle_seconds=5)
        if not r.get("success"):
            raise RuntimeError(f"the program did not start: {r}")
        started = True
        app = listing.get("creator") or None
        shot0 = screen(os.path.join(shots, f"{spec['name']}_0_start.png"))
        boxes = read_screen(shot0)
        origin = find_origin(spec, names, panes, boxes)
        if origin is None:                                       # a new window opens top left: read that, enlarged
            origin = find_origin(spec, names, panes, read_region(shot0, START_REGION))
        out["origin"] = origin
        if origin is None:
            raise RuntimeError("the program's window was not found (no button, static or window title read on screen)")
        by = {q["name"]: q for q in panes}
        kind = {q["id"]: q["kind"] for q in spec["panes"]}
        ok = True
        for i, step in enumerate(spec.get("test", []) or [], 1):
            (k, v), = step.items()
            rec = {"step": step}
            if k == "click":
                pt = click_point(kind[v], by[names[v]], origin)
                T.mac_pointer(actions=[{"click": pt}], wait=True)
                rec["at"] = pt
                time.sleep(1.2)
            elif k == "type":
                T.mac_type(text=v)
                time.sleep(0.8)
            elif k == "key":
                T.mac_key(key=KEYS[v])
                time.sleep(1.0)
            elif k == "expect":
                shot = screen(os.path.join(shots, f"{spec['name']}_{i}_expect.png"))
                for _ in range(3):                               # an alert may take a moment to draw
                    hit, read = expect_met(v, shot, origin, boxes)
                    if hit:
                        break
                    time.sleep(1.0)
                    shot = screen(shot)
                rec["found"] = hit
                rec["read"] = read[:12]
                ok = ok and hit
            out["steps"].append(rec)
        out["verdict"] = "pass" if ok else "fail"
        return out
    except Exception as e:                                       # the pipeline's fault, reported, not raised
        out["error"] = repr(e)
        return out
    finally:
        out["t"]["total"] = round(time.time() - t0, 1)
        try:
            if started:                                          # never Cmd-Q into whatever else is front
                if app and app != "????":
                    T.mac_send_apple_event(target_creator=app, event_class="aevt", event_id="quit", wait_seconds=15)
                else:
                    T.launch_app(path=p.folder + APP_NAME, settle_seconds=1)   # to the front first
                    T.mac_key(key="q", modifiers=["command"])
                time.sleep(2)
        except Exception:
            pass
        p.close()


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    if not args:
        print("usage: va_wish.py spec.json [--keep] [--shots DIR]", file=sys.stderr)
        return 2
    shots = None
    if "--shots" in argv:
        shots = argv[argv.index("--shots") + 1]
        args = [a for a in args if a != shots]
    with open(args[0], encoding="utf-8") as f:
        spec = json.load(f)
    out = run(spec, keep="--keep" in argv, shots=shots)
    print(json.dumps(out))
    return 0 if out["verdict"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
