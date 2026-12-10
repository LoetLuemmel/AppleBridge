#!/usr/bin/env python3
"""GUI tier of the test-bed assessment: a menu chosen with the REAL pointer, observed through the bridge.

    uv run python host/tools/testbed/gui.py --guest mbp2013 [--outdir docs/evidence/testbed-2026-12]

about: the Finder to the front (synthetic CLICK on an empty desktop corner), then Apple menu -> item 1 ("About This
Computer" / "About This Macintosh") as ONE press-drag-release of the real pointer, then a bridge screenshot, then
Cmd-W. A menu tracking loop polls the hardware pointer, so only a real pointer reaches it (CLAUDE.md, "Driving the
guest"); this check therefore exercises the guest's host-side pointer path as well as the menu. The window counts
as opened when the screen centre changed after the gesture, and as closed when it is back to the "before" state.

Pointer paths: the hub's own guest and the remote Intel guests use host/guest_input.py (cliclick, locally or over
ssh); odroid-c2 uses xdotool inside its container; a hardware row (no host pointer) uses the guest's own virtual
mouse, mac_pointer (a VBL gesture player, daemon 0.8d67+). One JSON line per run goes to <outdir>/gui.jsonl, the shot to <outdir>/<g>-about.png.
"""
import argparse
import base64
import hashlib
import json
import os
import socket
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "host"))

APPLE = (20, 10)        # the Apple menu title, guest coordinates
ITEM1 = (60, 30)        # its first item
DESK = (1000, 720)      # an empty desktop corner (the boot shepherd uses the same point)
CENTRE = [490, 130, 210, 170]   # right half of the About window: clear of the Verbose console (x < 486)
SMALL_W = 1024          # below this the corner and the centre above are off screen (SE/30: 512x342, 2026-12-10)


def screen_size(tools):
    """(width, height) from a full capture's PNG header, or None."""
    s = tools.mac_screenshot()
    if not s.get("success"):
        return None
    png = base64.b64decode(s["image"])
    return struct.unpack(">II", png[16:24]) if png[12:16] == b"IHDR" else None


def small_screen_points(w, h):
    """An empty desktop spot and a centre region for a small screen, where the Verbose console spans the width:
    the console is hidden for the check (MONITOR:0), so the centre is the About window's own middle."""
    return (w // 2 + 40, h - 12), [w // 4, h // 4, w // 2, h // 3]


def raw_verb(port, cmd, timeout=15):
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
        s.sendall((cmd + "\n\n").encode("mac_roman"))
        b = b""
        while True:
            d = s.recv(65536)
            if not d:
                break
            b += d
    return b.decode("mac_roman", "replace")

C2_CONTAINER = "basilisk-odroid-c2"


def pointer_menu(g, title, item):
    """One press-drag-release on the guest's real pointer. -> (ok, how)"""
    if g.name == "odroid-c2":
        x = f"docker exec -e DISPLAY=:1 {C2_CONTAINER} xdotool"
        cmd = (f"{x} mousemove {title[0]} {title[1]} sleep 0.4 mousedown 1 sleep 0.4 "
               f"mousemove {item[0]} {item[1]} sleep 0.6 mouseup 1")
        r = subprocess.run(["ssh", g.ssh, cmd], capture_output=True, text=True, timeout=60)
        return r.returncode == 0, "xdotool in the container"
    if g.hardware:                                          # no host pointer: the guest's own virtual mouse (0.8d67)
        from mcp import tools
        r = tools.mac_pointer(actions=[{"menu": [title[0], item[1]]}])
        return bool(r.get("success") and r.get("finished")), "virtual mouse (mac_pointer, daemon 0.8d67)"
    env = dict(os.environ, APPLEBRIDGE_CTRL_PORT=str(g.ctrl_port))
    if g.ssh:
        env["APPLEBRIDGE_GUEST_SSH"] = g.ssh
    else:
        env.pop("APPLEBRIDGE_GUEST_SSH", None)
    r = subprocess.run(["/usr/bin/python3", os.path.join(REPO, "host", "guest_input.py"), "menu",
                        str(title[0]), str(title[1]), str(item[0]), str(item[1])],
                       env=env, capture_output=True, text=True, timeout=90)
    return r.returncode == 0, "cliclick" + (" over ssh" if g.ssh else " on the hub") + (
        f" ({r.stdout.strip() or r.stderr.strip()})"[:120] if (r.stdout or r.stderr).strip() else "")


def pointer(g, verb, x, y):
    """A real-pointer move or click at guest (x, y). -> ok"""
    if g.name == "odroid-c2":
        xd = f"docker exec -e DISPLAY=:1 {C2_CONTAINER} xdotool mousemove {x} {y} sleep 0.4"
        if verb == "click":
            xd += " mousedown 1 sleep 0.25 mouseup 1"
        return subprocess.run(["ssh", g.ssh, xd], capture_output=True, timeout=60).returncode == 0
    if g.hardware:
        from mcp import tools
        r = tools.mac_pointer(actions=[{verb: [x, y]}])
        return bool(r.get("success") and r.get("finished"))
    env = dict(os.environ, APPLEBRIDGE_CTRL_PORT=str(g.ctrl_port))
    if g.ssh:
        env["APPLEBRIDGE_GUEST_SSH"] = g.ssh
    else:
        env.pop("APPLEBRIDGE_GUEST_SSH", None)
    return subprocess.run(["/usr/bin/python3", os.path.join(REPO, "host", "guest_input.py"), verb, str(x), str(y)],
                          env=env, capture_output=True, timeout=90).returncode == 0


TEST_TITLE = (129, 10)   # TBGui's "Test" menu title (measured on dev2019, 2026-12-05)
PING_ITEM = (150, 44)    # its second item, "Ping"
WIN = (40, 60)           # TBGui's window content origin, global


def app_test(g, tools, home, check, sc_flags="", prebuilt=None):
    """Build TBGui on the guest, launch it, drive it, read its log. Fills check(name, ok, evidence)."""
    d = f"{home}testbed:"
    nonce = os.urandom(3).hex()

    def sh(c, t=300):
        o = tools.mpw_execute(c, timeout=t).get("output") or ""
        return "" if o == "(no output)" else o

    if prebuilt:                                           # a machine without a compiler: install a TBGui built elsewhere
        sh(f"NewFolder \"{d}\"")
        sh(f"Delete -i \"{d}TBGui\" \"{d}TBGui.log\"")
        p = tools.mac_put_file(prebuilt, f"{d}TBGui", type="APPL", creator="TBgu")
        check("gui_build", p.get("success"), {"prebuilt": os.path.basename(prebuilt), "err": p.get("error")},
              gui_prebuilt=True)
        if not p.get("success"):
            return
    elif not sh("Which SC").strip():
        check("gui_build", False, {"absent": "no SC on this ToolServer (command tier only)"}, gui_absent=True)
        return
    else:
        build_app(sh, tools, d, sc_flags, check)
        if not bool(sh(f"Exists \"{d}TBGui\"").strip()):
            return
    run_app(g, tools, d, check)


def build_app(sh, tools, d, sc_flags, check):
    src = open(os.path.join(HERE, "tbgui.c")).read().replace("\n", "\r")
    tools.mac_write_file(f"{d}tbgui.c", src)
    lib, clib = "{Libraries}", "{CLibraries}"
    if not sh(f'Exists "{lib}Interface.o"').strip():          # wrong {Libraries} (SE/30): the LIBS trick
        for cand in ("{MPW}Interfaces&Libraries:Libraries:", "{MPW}Libraries:"):
            if sh(f'Exists "{cand}Libraries:Interface.o"').strip():
                lib, clib = cand + "Libraries:", cand + "CLibraries:"
                break
    link = (f"Link -model far -o \"{d}TBGui\" -t APPL -c 'TBgu' \"{d}tbgui.c.o\" \"{lib}Interface.o\" "
            f"\"{lib}MacRuntime.o\" \"{clib}StdCLib.o\" ≥ \"{d}gui_link.err\"")
    t0, qd = time.monotonic(), False
    for define in ("", "-d TB_DEFINE_QD "):
        sh(f"Delete -i \"{d}tbgui.c.o\" \"{d}TBGui\" \"{d}TBGui.log\"")
        sh(f"SC {sc_flags} {define}\"{d}tbgui.c\" -o \"{d}tbgui.c.o\" ≥ \"{d}gui_sc.err\"", 900)   # SE/30: ~2-4 min per SC
        sh(link)
        err = sh(f"Catenate \"{d}gui_link.err\"")
        if '"qd"' not in err:
            break
        qd = True
    built = bool(sh(f"Exists \"{d}TBGui\"").strip()) and "Errors prevented" not in err
    check("gui_build", built, {"qd_defined": qd, "libs": lib, "err": (err if not built else "")[-200:]},
          gui_build_s=round(time.monotonic() - t0, 1))


def run_app(g, tools, d, check):
    nonce = os.urandom(3).hex()
    la = tools.launch_app(f"{d}TBGui")
    time.sleep(3)

    def log():
        return (tools.mac_read_file(f"{d}TBGui.log").get("content") or "").replace("\r", "\n")

    def running():
        import socket
        with socket.create_connection(("127.0.0.1", g.ctrl_port), timeout=20) as s:
            s.sendall(b"PROCLIST\n\n")
            b = b""
            while True:
                x = s.recv(65536)
                if not x:
                    break
                b += x
        return "TBGui" in b.decode("mac_roman", "replace")

    check("gui_launch", la.get("success") and running() and "START" in log(), la.get("message") or la.get("error"))

    def near(prefix, x, y, tol=3):
        for l in log().splitlines():
            if l.startswith(prefix + " "):
                try:
                    a, b = (int(v) for v in l.split()[1:3])
                except ValueError:
                    continue
                if abs(a - x) <= tol and abs(b - y) <= tol:
                    return l
        return None

    tools.mac_type(f"hi {nonce}")
    time.sleep(1)
    tools.mac_menu(key="m")
    time.sleep(1.5)
    lg = log()
    check("gui_typing", f"TEXT hi {nonce}" in lg, [l for l in lg.splitlines() if l.startswith("TEXT")][-1:])
    check("gui_menu_key", "MENU 131 1" in lg, "Cmd-M -> Test>Mark")

    has_pointer = True        # every row has one since 0.8d67: the host's, or the guest's virtual mouse (hardware)
    if has_pointer:
        ok, how = pointer_menu(g, TEST_TITLE, PING_ITEM)
        time.sleep(1.5)
        check("gui_menu_pointer", ok and "PING" in log(), f"real pointer: Test > Ping ({how.split(' (')[0]})")
    tools.mac_click(WIN[0] + 200, WIN[1] + 80)
    time.sleep(1.5)
    check("gui_click_synthetic", near("CLICK", 200, 80) is not None, near("CLICK", 200, 80))
    if has_pointer:
        pointer(g, "click", WIN[0] + 120, WIN[1] + 150)
        time.sleep(1.5)
        hit = near("CLICK", 120, 150)
        check("gui_click_pointer", hit is not None, hit)
        pointer(g, "move", WIN[0] + 300, WIN[1] + 40)
        time.sleep(1.0)
        tools.mac_menu(key="m")
        time.sleep(1.5)
        hit = near("MOUSE", 300, 40)
        check("gui_mouse_move", hit is not None, hit or [l for l in log().splitlines() if l.startswith("MOUSE")][-1:])
    tools.mac_menu(key="q")
    time.sleep(2.5)
    check("gui_quit", "QUIT" in log() and not running(), log().splitlines()[-2:])


def run(guest, outdir, label=None, home=None, about=True, app=True, sc_flags="", prebuilt=None):
    import guests as gt
    g = gt.by_name(gt.load(), guest)
    os.environ["APPLEBRIDGE_CTRL_PORT"] = str(g.ctrl_port)
    sys.path.insert(0, REPO)
    from mcp import tools

    box = list(CENTRE)

    def centre():
        s = tools.mac_screenshot(box)
        return hashlib.sha1(s.get("image", "").encode()).hexdigest() if s.get("success") else None

    label = label or guest
    res = {"guest": label, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    if app:
        st = tools.mac_status()
        home = home or st.get("home") or "MeinMac:AppleBridge:"
        checks = {}

        def check(name, ok, ev, **m):
            checks[name] = {"ok": bool(ok), "evidence": str(ev)[:200]}
            res.update(m)
            print(f"{'PASS' if ok else 'FAIL'}  {name:20s} {str(ev)[:120]!r}", flush=True)
        app_test(g, tools, home, check, sc_flags, prebuilt)
        if sc_flags:
            res["sc_flags"] = sc_flags
        res["app"] = checks
    if not about:
        return finish(res, outdir)
    desk, region, hid = DESK, CENTRE, False
    size = screen_size(tools)
    if size and size[0] < SMALL_W:
        desk, region = small_screen_points(*size)
        hid = raw_verb(g.ctrl_port, "MONITOR:0").startswith("STATUS:0")
        res["screen"] = f"{size[0]}x{size[1]}"
    box[:] = region
    tools.mac_click(*desk)
    time.sleep(1.0)
    before = centre()
    t0 = time.monotonic()
    ok, how = pointer_menu(g, APPLE, ITEM1)
    res["pointer"] = how
    time.sleep(2.0)
    after = centre()
    res["menu_s"] = round(time.monotonic() - t0, 2)
    res["opened"] = bool(ok and before and after and before != after)
    if res["opened"]:
        os.makedirs(outdir, exist_ok=True)
        s = tools.mac_screenshot()
        if s.get("success"):
            path = os.path.join(outdir, f"{label}-about.png")
            open(path, "wb").write(base64.b64decode(s["image"]))
            res["shot"] = os.path.relpath(path, REPO)
        tools.mac_key(key="w", modifiers=["command"])
        time.sleep(1.5)
        res["closed"] = centre() == before
    if hid:
        raw_verb(g.ctrl_port, "MONITOR:1")
    return finish(res, outdir)


def finish(res, outdir):
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "gui.jsonl"), "a") as fh:
        fh.write(json.dumps(res) + "\n")
    print(json.dumps(res))
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--guest", required=True)
    ap.add_argument("--label")
    ap.add_argument("--home", help="the daemon's install folder (default: from STAT)")
    ap.add_argument("--no-about", action="store_true")
    ap.add_argument("--no-app", action="store_true")
    ap.add_argument("--sc-flags", default="", help="extra SC flags (see battery.py)")
    ap.add_argument("--prebuilt", help="host MacBinary of a TBGui built on another guest, for a machine without SC")
    ap.add_argument("--outdir", default=os.path.join(REPO, "docs", "evidence", "testbed-2026-12"))
    a = ap.parse_args()
    run(a.guest, a.outdir, a.label, a.home, not a.no_about, not a.no_app, a.sc_flags, a.prebuilt)
