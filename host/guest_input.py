#!/usr/bin/env python3
"""guest_input.py — drive the emulated Mac's REAL mouse in GUEST coordinates.

Why this exists
---------------
Some classic-Mac controls can only be driven by a real mouse. Menus, Standard
File lists and other modal tracking loops POLL the hardware pointer, so the
daemon's synthetic clicks (which set the low-memory mouse for one instant) never
reach them. The working answer on a LOCAL emulator is to move the host's own
cursor with `cliclick` — but doing that by hand went wrong in three distinct
ways in a single session (2026-07-25), and each is now handled here:

  1. The emulator was not frontmost, so the click landed in the host's browser.
     -> every gesture verifies the front application first, and by default
        activates the emulator and restores the previous front app afterwards.
  2. Window geometry was cached; the window then MOVED mid-session
     (448,128 -> 605,104) and every later coordinate was silently wrong.
     -> geometry is re-read immediately before each gesture, never cached.
  3. A menu was held open across two screenshots (~10 s). That blocks the
     guest's event loop, which starves the background daemon: the bridge logged
     `OTSnd err=-3158` and dropped for 30 s.
     -> `menu` performs press-move-release as ONE cliclick invocation, and
        `shot` grabs the window host-side, because the daemon cannot answer
        while a tracking loop owns the machine.

Coordinates are always GUEST coordinates (0,0 = top-left of the emulated
screen), which is what a screenshot of the guest shows. The host mapping
(window origin + title-bar height) is this module's job, not the caller's.

Scope: the LOCAL emulator on this host only — a remote guest has no host cursor
to borrow. stdlib only; needs `cliclick` on PATH.

Usage
    guest_input.py geometry
    guest_input.py move  <gx> <gy>
    guest_input.py click <gx> <gy> [--count N] [--hold cmd,shift]
    guest_input.py menu  <titleX> <titleY> <itemX> <itemY>
    guest_input.py shot  [out.png] [--region gx,gy,w,h]
    guest_input.py menushot <titleX> <titleY> [out.png] [--dwell ms] [--region ...]
                            [--over gx,gy]   # reveal a hierarchical submenu

    --app NAME      emulator process (default: auto-detect Basilisk/SheepShaver)
    --no-activate   never bring the emulator forward; abort if it is not front
    --dry-run       print what would run, touch nothing
"""

import guest_remote  # run on another Mac when APPLEBRIDGE_GUEST_SSH is set (2026-10-01)
import argparse
import os
import re
import shutil
import subprocess
import sys
import threading
import time

EMULATORS = ("BasiliskII", "SheepShaver")
try:                                   # WHICH emulator's prefs (SheepShaver has its own)
    import emulator_prefs as _emu_prefs
    PREFS_PATH = _emu_prefs.resolve()["path"]
except Exception:                      # deployed copy predating the module
    PREFS_PATH = os.path.expanduser("~/.basilisk_ii_prefs")
DEFAULT_GUEST_SIZE = (1024, 768)
# Fallback only: the title bar is normally derived as window height - guest
# height, which stays correct if the emulator is ever resized or restyled.
FALLBACK_TITLE_H = 28


class InputError(Exception):
    """A refusal to act — never a partially-executed gesture."""


class OperatorStop(InputError):
    """The operator pressed Esc: the gesture was cut off and the button released.

    Unlike every other InputError this one can follow a PARTIAL gesture — that is
    its purpose. The caller must not retry on its own: the person at the machine
    wants the mouse back, so report it and ask.
    """


# --------------------------------------------------------------------------
# pure helpers (unit-tested without a mouse)
# --------------------------------------------------------------------------
def parse_guest_size(prefs_text, default=DEFAULT_GUEST_SIZE):
    """Read the emulated screen size from a Basilisk prefs body ('screen win/W/H')."""
    m = re.search(r"^screen\s+\w+/(\d+)/(\d+)", prefs_text or "", re.M)
    if not m:
        return default
    w, h = int(m.group(1)), int(m.group(2))
    # A zero dimension is a prefs file that does not describe THIS emulator
    # (SheepShaver's carried `screen win/0/768` on 2026-08-30, and resolve()
    # had picked it): every gesture then refused with "outside the 0x768
    # screen". A screen has no zero side; fall back rather than refuse.
    if w <= 0 or h <= 0:
        return default
    return (w, h)


def parse_window_geometry(osascript_output):
    """Parse '448, 128, 1024, 796' -> (x, y, w, h)."""
    nums = [int(n) for n in re.findall(r"-?\d+", osascript_output or "")]
    if len(nums) < 4:
        raise InputError(f"could not read the emulator window rect: "
                         f"{osascript_output!r}")
    return tuple(nums[:4])


def parse_front_and_geometry(output):
    """Parse 'Terminal|605|104|1024|796' -> ('Terminal', (605, 104, 1024, 796)).

    A separator rather than AppleScript's own ', ' list form, and the name kept
    OUT of the number scan: `parse_window_geometry` reads every integer it can
    find, so an application with a digit in its name ("Basilisk II 2") would
    have donated it to the window rect and shifted every click by that amount.
    """
    parts = (output or "").split("|")
    if len(parts) != 5:
        raise InputError(f"could not read front app + window rect: {output!r}")
    return parts[0].strip(), parse_window_geometry("|".join(parts[1:]))


def title_bar_height(win_h, guest_h):
    """Height of the host window chrome above the emulated screen.

    Derived rather than assumed: a wrong constant shifts every click by exactly
    that many pixels, which reads as "my coordinates are off" instead of "the
    title bar is a different size".
    """
    h = win_h - guest_h
    return h if 0 <= h <= 200 else FALLBACK_TITLE_H


def guest_to_host(origin, title_h, gx, gy):
    """Map a guest point to a host screen point."""
    return (origin[0] + gx, origin[1] + title_h + gy)


def check_in_bounds(gx, gy, guest_size):
    """Refuse coordinates outside the emulated screen.

    This is the guard that would have prevented clicking into the host's
    browser: an out-of-range guest point maps to a host point that belongs to
    some other application entirely.
    """
    w, h = guest_size
    if not (0 <= gx < w and 0 <= gy < h):
        raise InputError(f"guest point ({gx},{gy}) is outside the {w}x{h} "
                         f"emulated screen — refusing to click outside the emulator")


def parse_modifiers(hold):
    """'cmd,shift' -> ['cmd', 'shift'] in cliclick's words; refuses an unknown one."""
    if not hold:
        return []
    known = {"cmd": "cmd", "command": "cmd", "shift": "shift",
             "alt": "alt", "option": "alt", "ctrl": "ctrl", "control": "ctrl"}
    keys = []
    for raw in hold.split(","):
        k = raw.strip().lower()
        if not k:
            continue
        if k not in known:
            raise InputError(f"unknown modifier {raw!r} "
                             f"(use: {', '.join(sorted(set(known)))})")
        keys.append(known[k])
    return keys


def modifier_args(hold):
    """Turn 'cmd,shift' into the cliclick key-down/key-up pair."""
    keys = parse_modifiers(hold)
    if not keys:
        return [], []
    joined = ",".join(keys)
    return [f"kd:{joined}"], [f"ku:{joined}"]


def build_click(host_pt, count=1, hold=None):
    """cliclick args for a click: move FIRST, then click at the same point.

    The separate move matters — a click at a point the cursor has not reached
    is treated by some classic controls as a click at the OLD location.
    """
    down, up = modifier_args(hold)
    x, y = host_pt
    args = ["m:%d,%d" % (x, y), "w:120"] + down
    args += ["c:%d,%d" % (x, y)] * max(1, int(count))
    return args + up


# Keys the real keyboard can press by name, as macOS virtual key codes.
# They go through System Events (`key code`), NOT cliclick's `kp:`: in lesson 2
# (2026-12-01, ResEdit on dev2019) return, delete, left and end sent with `kp:`
# never reached Basilisk II at all - while `key code 51` from System Events
# deleted at once, and cliclick's `t:` text and `kd:` modifiers arrive fine.
# Esc is left out on purpose: it is the operator's stop key while a Session runs
# (EscWatch), and a driver must not press the key that means "a person wants the
# mouse back". mac_key escape (synthetic) reaches nearly every dialog anyway.
HOST_KEYS = {
    "return": 36, "enter": 76, "tab": 48, "space": 49,
    "delete": 51, "backspace": 51, "forwarddelete": 117,
    "left": 123, "right": 124, "down": 125, "up": 126,
    "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
}
APPLESCRIPT_MODIFIER = {"cmd": "command down", "shift": "shift down",
                        "alt": "option down", "ctrl": "control down"}
TYPE_DELAY_MS = 60          # between keystrokes; TPM's Standard File took every one at 60 ms (2026-12-01)
MAX_TYPE_CHARS = 256


def build_type(text, hold=None, delay_ms=TYPE_DELAY_MS):
    """cliclick args that type `text` on the HOST's real keyboard into the guest.

    Exists because synthetic keystrokes (mac_type/mac_key, posted into the guest's
    event queue) never reached the THINK Project Manager's Standard File dialog -
    `Typed` came back and the field stayed empty - while the real keyboard worked
    (2026-12-01, lesson 1). `hold` (e.g. "alt") is held around the text, which is
    how characters beyond ASCII are made the Mac way: pi is "p" held with option.

    The emulator sees PHYSICAL keys: cliclick turns each character into the host
    layout's key, Basilisk II passes that key on, and the guest's own keyboard
    layout decides the character. Only printable ASCII is accepted - anything else
    has no key of its own on the host and would arrive as the wrong letter.
    """
    if not text:
        raise InputError("no text to type")
    if len(text) > MAX_TYPE_CHARS:
        raise InputError(f"at most {MAX_TYPE_CHARS} characters per call, got {len(text)}")
    bad = sorted({c for c in text if not (32 <= ord(c) < 127)})
    if bad:
        raise InputError("only printable ASCII can be typed on the host keyboard; "
                         f"not {''.join(bad)!r} - type the base key with modifiers "
                         "instead (e.g. text 'p' + modifiers ['option'] = pi), or use "
                         "\"key\" for return/tab/backspace/arrows")
    down, up = modifier_args(hold)
    return ["-w", str(int(delay_ms))] + down + ["t:" + text] + up


def build_key_script(key, hold=None):
    """The AppleScript that presses one named key, modifiers held (System Events)."""
    k = (key or "").strip().lower()
    if k in ("esc", "escape"):
        raise InputError("Esc is the operator's stop key and is not pressed by the driver - "
                         "use mac_key escape (synthetic) instead")
    if k not in HOST_KEYS:
        raise InputError(f"unknown key {key!r} (use: {', '.join(sorted(HOST_KEYS))})")
    mods = [APPLESCRIPT_MODIFIER[m] for m in parse_modifiers(hold)]
    using = f" using {{{', '.join(mods)}}}" if mods else ""
    return f'tell application "System Events" to key code {HOST_KEYS[k]}{using}'


# A menu bar title MenuSelect has highlighted is drawn inverted: the rows above
# and below its text turn black. Measured on dev2019's captures (2026-12-01):
# 0.87-0.90 of those pixels dark on a highlighted title (Apple, File, Edit), 0.00
# on a plain one - so a threshold in the middle cannot confuse the two.
TITLE_DARK_ROWS = (2, 3, 16, 17)
TITLE_HALF_W = 8
TITLE_DARK_MIN = 0.5


MENU_SETTLE_S = 0.35        # after the release, before looking: MenuSelect un-highlights within a frame or two


def release_menu_if_open(session, title_gx, title_gy, item_host_pt, frame_fn=None, settle=MENU_SETTLE_S):
    """After a menu gesture: if the title is STILL highlighted, the release was lost and the
    menu is open - release the button at the item. Returns True (released), False (closed as
    it should be) or None (could not look: no fb export, not a menu bar title, not 8-bit).

    Seen twice (2026-12-01): a Standard File popup in TPM and ResEdit's Edit menu stayed open
    after the press-drag-release, and a menu left open starves the daemon. A lone mouse-up at
    the item is the person's way out, and harmless when the app is merely slow to call
    HiliteMenu(0): a mouse-up without a mouse-down presses nothing."""
    if title_gy >= 20:                      # a pop-up, not the menu bar: no title to read
        return None
    if frame_fn is None:
        import fb_export
        frame_fn = fb_export.capture_frame
    time.sleep(settle)
    try:
        lit = title_highlighted(frame_fn(), title_gx)
    except Exception:                       # noqa: BLE001  (no fb export here: cannot look, do not guess)
        return None
    if not lit:
        return lit
    session.cliclick(["du:%d,%d" % tuple(item_host_pt)])
    return True


def title_highlighted(frame, gx):
    """True when the menu bar title at guest x `gx` is drawn highlighted in an
    fb_export frame (parse_dump dict); None when the frame cannot say (not 8-bit)."""
    if frame.get("depth") != 8:
        return None
    w, rb, pal, pix = frame["width"], frame["row_bytes"], frame["palette"], frame["pixels"]
    dark = total = 0
    for y in TITLE_DARK_ROWS:
        for x in range(max(0, gx - TITLE_HALF_W), min(w, gx + TITLE_HALF_W + 1)):
            i = pix[y * rb + x]
            r, g, b = pal[i * 3], pal[i * 3 + 1], pal[i * 3 + 2]
            dark += (r * 299 + g * 587 + b * 114) < 96000
            total += 1
    return total > 0 and dark / total >= TITLE_DARK_MIN


def build_move(host_pt):
    """cliclick args that park the pointer: the move twice in one call.

    2026-11-22 (claudia, macOS 10.15.8, cliclick 5.1): a cliclick call with ONE
    move is dropped - the host cursor does not move at all (12 of 12 tries); with
    the move twice in the same call it lands (6 of 6). mbp2013 (11.7.11) moves
    either way."""
    x, y = host_pt
    return ["m:%d,%d" % (x, y), "m:%d,%d" % (x, y)]


# A submenu is not drawn until the pointer RESTS on its parent item, so each
# --via waypoint gets a dwell long enough for MenuSelect to open it (400 ms opened
# Photoshop 3.0's Filter submenus on 2026-11-30). Capped so a held-open menu stays
# well inside the daemon heartbeat.
VIA_DWELL_MS = 400
MAX_VIA = 4


def parse_point(text):
    """'gx,gy' -> tuple of two ints."""
    parts = [p.strip() for p in (text or "").split(",")]
    if len(parts) != 2 or not all(p.lstrip("-").isdigit() for p in parts):
        raise InputError(f"--via wants 'gx,gy', got {text!r}")
    return (int(parts[0]), int(parts[1]))


def build_menu_gesture(title_pt, item_pt, via=None):
    """cliclick args for a full menu pull-down in ONE invocation.

    Press on the title, drag to the item, release. Split across invocations the
    menu stays open between them, and a menu that stays open blocks the guest's
    event loop — which starves the background daemon and drops the bridge.

    `via` is a list of points the pointer rests on, in order, between the title
    and the item — the path into a HIERARCHICAL submenu. A straight drag to a
    submenu item crosses other parent rows and opens THEIR submenus (2026-11-30:
    Filter -> Verzerrungsfilter -> Strudel would have passed over Videofilter).
    """
    tx, ty = title_pt
    ix, iy = item_pt
    via = list(via or [])
    if len(via) > MAX_VIA:
        raise InputError(f"at most {MAX_VIA} --via points, got {len(via)}")
    # demo mode (2026-10-24): a GLIDING drag straight from the title to the item crossed the neighbouring title while still
    # in the menu bar and opened THAT menu (Apple menu -> File -> New). Go straight down into the open menu first, then across.
    first_y = via[0][1] if via else iy
    first_x = via[0][0] if via else ix
    down_first = ["m:%d,%d" % (tx, first_y), "w:150"] if demo_easing() and first_x != tx else []
    path = []
    for vx, vy in via:
        path += ["m:%d,%d" % (vx, vy), "w:%d" % VIA_DWELL_MS]
    return ["m:%d,%d" % (tx, ty), "w:150",
            "dd:%d,%d" % (tx, ty), "w:400"] + down_first + path + [
            "m:%d,%d" % (ix, iy), "w:250",
            "du:%d,%d" % (ix, iy)]


def build_capture_region(origin, title_h, guest_size, region=None):
    """screencapture -R rect for the whole guest screen, or a guest sub-rect."""
    if region is None:
        x, y = guest_to_host(origin, title_h, 0, 0)
        return (x, y, guest_size[0], guest_size[1])
    gx, gy, w, h = region
    x, y = guest_to_host(origin, title_h, gx, gy)
    return (x, y, w, h)


def parse_region(text):
    """'gx,gy,w,h' -> tuple of four ints."""
    parts = [p.strip() for p in (text or "").split(",")]
    if len(parts) != 4 or not all(p.lstrip("-").isdigit() for p in parts):
        raise InputError(f"--region wants 'gx,gy,w,h', got {text!r}")
    return tuple(int(p) for p in parts)


# --------------------------------------------------------------------------
# host interaction
# --------------------------------------------------------------------------
# How long any single gesture step may take before it is abandoned. It exists
# for one case: `hold_and_capture` leaves the real mouse button DOWN across a
# screencapture, and the release waits for that capture to return. Unbounded,
# a hung capture leaves the button held — and a held button is a stuck machine
# for the person sitting in front of it, not just for us.
STEP_TIMEOUT = 10


DEMO_FLAG = "/tmp/applebridge_demo_mouse"


def demo_easing():
    """demo mode (operator, 2026-09-30): while the flag file exists the pointer GLIDES to each target (cliclick -e) so a
    person watching can follow; the file's content is the easing factor (empty: 200). Absent = unchanged, fast gestures.
    Measurement runs refuse to start while it is set (it changes gesture timing)."""
    try:
        # 2026-10-24: a per-guest flag `/tmp/applebridge_demo_mouse.<host>` (host of APPLEBRIDGE_GUEST_SSH) glides only
        # the gestures into that guest, so a demo on one guest leaves the other guest's runs at normal speed.
        host = os.environ.get("APPLEBRIDGE_GUEST_SSH", "").rsplit("@", 1)[-1]
        flag = next((f for f in ([DEMO_FLAG + "." + host] if host else []) + [DEMO_FLAG] if os.path.exists(f)), None)
        if not flag: return []
        v = open(flag).read().strip()
        return ["-e", str(int(v) if v.isdigit() else 200)]
    except Exception:
        return []


def _run(argv, check=True, timeout=None):
    try:
        # a guest on another Mac (APPLEBRIDGE_GUEST_SSH): the gesture happens THERE — guest_remote.py
        p = guest_remote.run(argv, timeout=timeout) if guest_remote.active() else \
            subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise InputError(f"{argv[0]} did not finish within {timeout}s")
    if check and p.returncode != 0:
        raise InputError(f"{argv[0]} failed: {(p.stderr or p.stdout).strip()}")
    return (p.stdout or "").strip()


def _osascript(script):
    return _run(["osascript", "-e", script])


def running_emulator(explicit=None):
    """Which emulator process to drive."""
    if explicit:
        return explicit
    for name in EMULATORS:
        probe = guest_remote.run(["pgrep", "-x", name]) if guest_remote.active() else \
            subprocess.run(["pgrep", "-x", name], capture_output=True)
        if probe.returncode == 0:
            return name
    raise InputError("no emulator process found (BasiliskII / SheepShaver)")


def frontmost_app():
    return _osascript('tell application "System Events" to get name of first '
                      'process whose frontmost is true')


def front_and_geometry(app):
    """Who is frontmost AND where the emulator window is — in ONE osascript.

    Measured 2026-08-04: a host click costs 1.851 s, of which four separate
    `osascript` invocations account for ~1.03 s. Each pays its own interpreter
    start, so asking both questions in one call removes a whole start (~0.15 s)
    without changing what is asked or when.

    Reading the rect BEFORE the activation is safe — bringing a window forward
    does not move it — and it is still read once per gesture, which is the
    property that matters: the emulator window moved mid-session once, and a
    rect cached ACROSS gestures turns every later click into a silent miss.
    """
    return parse_front_and_geometry(_osascript(
        'tell application "System Events"\n'
        '  set f to name of first process whose frontmost is true\n'
        f'  tell process "{app}"\n'
        '    set p to position of window 1\n'
        '    set s to size of window 1\n'
        '  end tell\n'
        '  return f & "|" & (item 1 of p) & "|" & (item 2 of p) & '
        '"|" & (item 1 of s) & "|" & (item 2 of s)\n'
        'end tell'))


# --------------------------------------------------------------------------
# the operator's stop key (2026-11-30)
# --------------------------------------------------------------------------
# Esc on the HOST keyboard stops the real mouse. The operator asked for a way to
# interrupt a run without wrestling the pointer (it happened twice in one day:
# a painting run and a ClarisWorks count both went wrong because the operator
# reached for the mouse mid-gesture). Measured before building it: polling
# CGEventSourceKeyState every 20 ms saw 4/4 presses, with the Terminal AND with
# BasiliskII in front; no event tap, so no new permission prompt where the
# terminal already holds Input Monitoring. The poll costs nothing the guest can
# notice. Esc still reaches the front app too (with Basilisk in front, the
# guest gets it) — it is a stop, not an invisible one.
#
# The watch runs for the life of a Session, so a script that keeps one Session
# for many gestures (painting, toggling) is covered between gestures as well.
# Local emulator only: a remote guest's keyboard is on another machine.
# APPLEBRIDGE_ESC_STOP=0 switches it off.
ESC_KEYCODE = 53
ESC_POLL_S = 0.02
RELEASE_ALL = ["du:.", "ku:cmd,alt,shift,ctrl"]   # button up where the pointer IS, modifiers up


def _esc_reader():
    """-> a callable returning True while Esc is down, or None where unavailable."""
    if os.environ.get("APPLEBRIDGE_ESC_STOP", "1") == "0" or sys.platform != "darwin":
        return None
    try:
        import ctypes
        import ctypes.util
        cg = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreGraphics"))
        fn = cg.CGEventSourceKeyState
        fn.argtypes = [ctypes.c_int32, ctypes.c_uint16]
        fn.restype = ctypes.c_bool
    except Exception:                      # noqa: BLE001  (no CoreGraphics: no stop key, never a crash)
        return None
    return lambda: bool(fn(0, ESC_KEYCODE))  # 0 = kCGEventSourceStateCombinedSessionState


class EscWatch:
    """Latches an Esc PRESS (up -> down) seen while it runs.

    Edge-triggered: a key already held when the watch starts does not count, so
    an Esc the operator is still releasing from an earlier moment cannot stop
    the next gesture before it begins.
    """

    def __init__(self, reader=None, poll_s=ESC_POLL_S):
        self.reader = reader
        self.poll_s = poll_s
        self.pressed = threading.Event()
        self._halt = threading.Event()
        self._thread = None

    def start(self):
        if self.reader is None or self._thread is not None:
            return self
        self._thread = threading.Thread(target=self._loop, name="esc-watch", daemon=True)
        self._thread.start()
        return self

    def _loop(self):
        was_down = self.reader()
        while not self._halt.is_set():
            down = self.reader()
            if down and not was_down:
                self.pressed.set()
            was_down = down
            self._halt.wait(self.poll_s)

    def stop(self):
        self._halt.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
            self._thread = None


def run_stoppable(argv, watch, timeout=None, release=None, popen=subprocess.Popen):
    """Run one cliclick invocation, cutting it off if the operator presses Esc.

    On a stop: kill it, run `release` (button and modifiers up), raise OperatorStop.
    """
    p = popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    t0 = time.monotonic()
    while True:
        try:
            out, err = p.communicate(timeout=ESC_POLL_S)
            break
        except subprocess.TimeoutExpired:
            pass
        if watch.pressed.is_set():
            p.kill()
            p.communicate()
            if release:
                subprocess.run(release, capture_output=True, text=True, timeout=STEP_TIMEOUT)
            raise OperatorStop("stopped by the operator (Esc) — gesture cut off, mouse button "
                               "and modifiers released; ask before driving the mouse again")
        if timeout is not None and time.monotonic() - t0 > timeout:
            p.kill()
            p.communicate()
            raise InputError(f"{argv[0]} did not finish within {timeout}s")
    if p.returncode != 0:
        raise InputError(f"{argv[0]} failed: {(err or out).strip()}")
    return (out or "").strip()


class Session:
    """Geometry + focus handling for one gesture.

    Geometry is read per gesture on purpose: the emulator window moved mid-run
    once already, and a cached origin turns every later click into a silent miss.
    """

    def __init__(self, app=None, activate=True, dry_run=False,
                 keep_front=False):
        self.app = running_emulator(app)
        self.activate = activate
        self.dry_run = dry_run
        # Leave the emulator frontmost instead of handing focus back. OFF by
        # default, and deliberately opt-in: the restore exists because a stray
        # click once landed in the host's browser, and a driver that silently
        # keeps the machine is worse than a slow one. Measured 2026-08-04, the
        # cost of the courtesy is 0.695 s per gesture — 37 % — because handing
        # focus back means the NEXT gesture must take it again (set frontmost,
        # a deliberate 400 ms settle, set back). For a run of gestures that is
        # paid every time; for a single one it is paid once and is the right
        # trade. Hand focus back with `guest_input.py front <app>`.
        self.keep_front = keep_front
        self.previous_front = None
        self._geom = None
        # the operator's stop key; inert for a dry run and for a remote guest
        self.esc = EscWatch(None if (dry_run or guest_remote.active()) else _esc_reader())

    def guest_size(self):
        if guest_remote.active():               # the guest's own machine has its prefs, not this one
            try:
                p = guest_remote.shell("cat ~/.basilisk_ii_prefs 2>/dev/null", timeout=10)
            except Exception:                   # noqa: BLE001  (no prefs there, e.g. a Linux container)
                return DEFAULT_GUEST_SIZE
            return parse_guest_size(p.stdout) if p.returncode == 0 else DEFAULT_GUEST_SIZE
        try:
            with open(PREFS_PATH) as fh:
                return parse_guest_size(fh.read())
        except OSError:
            return DEFAULT_GUEST_SIZE

    def geometry(self):
        """Where the emulator window is — read once per gesture, then reused.

        Once per GESTURE, not once per session-of-many: `__enter__` reads it
        alongside the frontmost check and caches it here, so a menu (which needs
        the rect for both the title and the item) no longer pays for it twice.
        Across gestures it is always re-read; a stale origin is a silent miss.
        """
        if self._geom is not None:
            return self._geom
        out = _osascript(f'tell application "System Events" to tell process '
                         f'"{self.app}" to get {{position, size}} of window 1')
        x, y, w, h = parse_window_geometry(out)
        return self._cache_geometry(x, y, w, h)

    def _cache_geometry(self, x, y, w, h):
        gw, gh = self.guest_size()
        self._geom = {"app": self.app, "origin": (x, y), "window": (w, h),
                      "guest_size": (gw, gh), "title_h": title_bar_height(h, gh)}
        return self._geom

    def __enter__(self):
        self.esc.start()
        try:
            return self._enter()
        except BaseException:
            self.esc.stop()
            raise

    def _enter(self):
        # One osascript for both questions; see front_and_geometry().
        front, rect = front_and_geometry(self.app)
        self._cache_geometry(*rect)
        if front != self.app:
            if not self.activate:
                raise InputError(f"{self.app} is not frontmost ({front!r} is) — "
                                 f"refusing to click into another application")
            self.previous_front = front
            if not self.dry_run:
                _osascript('tell application "System Events" to set frontmost '
                           f'of process "{self.app}" to true')
                # Let the switch land before the first synthetic motion.
                _run(["cliclick", "w:400"])
        return self

    def __exit__(self, *exc):
        self.esc.stop()
        if self.previous_front and not self.dry_run and not self.keep_front:
            _osascript('tell application "System Events" to set frontmost of '
                       f'process "{self.previous_front}" to true')
        return False

    def cliclick(self, args, timeout=None, stoppable=True):
        """`stoppable=False` for a step that must run even after Esc — a release."""
        if self.dry_run:
            print("cliclick " + " ".join(args))
            return ""
        argv = ["cliclick"] + demo_easing() + args
        if not stoppable or self.esc.reader is None:
            return _run(argv, timeout=timeout)
        if self.esc.pressed.is_set():           # pressed between gestures: do not start the next one
            _run(["cliclick"] + RELEASE_ALL, check=False, timeout=STEP_TIMEOUT)
            raise OperatorStop("stopped by the operator (Esc) before the next gesture — "
                               "ask before driving the mouse again")
        return run_stoppable(argv, self.esc, timeout, release=["cliclick"] + RELEASE_ALL)

    def keyscript(self, script):
        """Press a named key through System Events (see HOST_KEYS for why not cliclick)."""
        if self.dry_run:
            print("osascript -e " + script)
            return ""
        if self.esc.pressed.is_set():
            raise OperatorStop("stopped by the operator (Esc) before the next gesture - "
                               "ask before driving the keyboard again")
        return _osascript(script)

    def point(self, gx, gy):
        g = self.geometry()
        check_in_bounds(gx, gy, g["guest_size"])
        return guest_to_host(g["origin"], g["title_h"], gx, gy)


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------
def cmd_geometry(args):
    g = Session(args.app, dry_run=True).geometry()
    print(f"app:        {g['app']}")
    print(f"origin:     {g['origin'][0]},{g['origin'][1]}")
    print(f"window:     {g['window'][0]}x{g['window'][1]}")
    print(f"guest:      {g['guest_size'][0]}x{g['guest_size'][1]}")
    print(f"title bar:  {g['title_h']} px")
    print(f"front app:  {frontmost_app()}")
    print(f"mapping:    host = ({g['origin'][0]} + gx, "
          f"{g['origin'][1] + g['title_h']} + gy)")
    return 0


def cmd_move(args):
    with Session(args.app, not args.no_activate, args.dry_run,
                 keep_front=args.keep_front) as s:
        # see build_move(): one move per call is dropped on claudia (W03 Stoppuhr T4)
        s.cliclick(build_move(s.point(args.x, args.y)))
    return 0


def cmd_click(args):
    with Session(args.app, not args.no_activate, args.dry_run,
                 keep_front=args.keep_front) as s:
        s.cliclick(build_click(s.point(args.x, args.y), args.count, args.hold))
    return 0


def cmd_type(args):
    text_args = build_type(args.text, args.hold) if args.text else None
    key_script = build_key_script(args.key, args.hold) if args.key else None
    if not text_args and not key_script:
        raise InputError("nothing to type: give text, --key, or both")
    with Session(args.app, not args.no_activate, args.dry_run,
                 keep_front=args.keep_front) as s:
        if text_args:
            s.cliclick(text_args)
        if key_script:
            s.keyscript(key_script)
    return 0


def cmd_menu(args):
    with Session(args.app, not args.no_activate, args.dry_run,
                 keep_front=args.keep_front) as s:
        g = s.geometry()
        check_in_bounds(args.title_x, args.title_y, g["guest_size"])
        check_in_bounds(args.item_x, args.item_y, g["guest_size"])
        via = [parse_point(v) for v in (args.via or [])]
        for vx, vy in via:
            check_in_bounds(vx, vy, g["guest_size"])
        title = guest_to_host(g["origin"], g["title_h"], args.title_x, args.title_y)
        item = guest_to_host(g["origin"], g["title_h"], args.item_x, args.item_y)
        hvia = [guest_to_host(g["origin"], g["title_h"], vx, vy) for vx, vy in via]
        s.cliclick(build_menu_gesture(title, item, hvia))
        if not args.dry_run and release_menu_if_open(s, args.title_x, args.title_y, item):
            print("guest_input: the menu stayed open after the release - released it at the item",
                  file=sys.stderr)
    return 0


def cmd_front(args):
    """Hand focus back to a named application.

    The counterpart to --keep-front, and the reason that flag is safe to offer:
    a driver that can take the machine must have a one-liner that gives it back.
    """
    app = args.name
    _osascript('tell application "System Events" to set frontmost of process '
               f'"{app}" to true')
    print(f"front app:  {frontmost_app()}")
    return 0


def to_guest_scale(out_path, want_w, want_h, run=None):
    """Resample a host capture down to the size it was ASKED for. -> (w, h) or None.

    A capture of a 1024x768 guest area on a 2x display comes back 2048x1536.
    Those extra pixels carry no extra information — the emulator maps one guest
    pixel to a 2x2 block — so they are four times the bytes for the same
    picture, and 4.2 MB of them travelled over the control port in one reply.

    The size is not the main reason, though. This surface's whole convention is
    that **the pixels of a capture ARE guest coordinates, 1:1** — that is what
    lets a caller read a target off an image and pass it straight back. A 2x
    capture quietly breaks that for every host-side picture while `mac_screenshot`
    keeps it, so the two sources of "a picture of the guest" would disagree
    about what a coordinate means. Resampling restores one rule for both.

    Conditional on the measurement, never on an assumption about Retina: if the
    file already has the requested size (a 1x display), nothing is resampled.
    """
    runner = run or _run
    try:
        got = runner(["sips", "-g", "pixelWidth", "-g", "pixelHeight", out_path])
        nums = [int(n) for n in re.findall(r"pixel(?:Width|Height):\s*(\d+)", got)]
        if len(nums) < 2:
            return None
        have_w, have_h = nums[0], nums[1]
        if (have_w, have_h) == (want_w, want_h):
            return (have_w, have_h)
        runner(["sips", "--resampleHeightWidth", str(want_h), str(want_w), out_path])
        return (want_w, want_h)
    except InputError:
        # A failed resample is not a failed capture: the picture is still there,
        # just bigger than asked for. Losing it over a cosmetic step would be
        # the worse trade.
        return None


def capture(out_path, region=None, app=None, dry_run=False):
    """Capture the guest screen HOST-side into out_path; returns the path.

    Deliberately not the bridge's screenshot: the daemon cannot answer while a
    menu or modal dialog owns the machine, which is exactly when a picture is
    needed to find the next coordinate. `region` is in GUEST coordinates.
    """
    g = Session(app, activate=False, dry_run=dry_run).geometry()
    x, y, w, h = build_capture_region(g["origin"], g["title_h"],
                                      g["guest_size"], region)
    _capture_rect(x, y, w, h, out_path, dry_run)
    return out_path


def _capture_rect(x, y, w, h, out_path, dry_run=False, timeout=None):
    """screencapture of one rect in POINTS, brought back to that size in PIXELS.

    `-R` is measured to take points and return pixels (2026-08-04, both ways on
    a 2x display), which is why the resample target is the requested w/h and not
    something read back off the screen.
    """
    argv = ["screencapture", "-x", f"-R{x},{y},{w},{h}", out_path]
    if dry_run:
        print(" ".join(argv))
        return out_path
    if guest_remote.active():                 # capture on the remote Mac, bring the file here
        remote = "/tmp/ab_guest_capture.png"
        _run(argv[:-1] + [remote], timeout=timeout); guest_remote.fetch(remote, out_path)
    else:
        _run(argv, timeout=timeout)
    to_guest_scale(out_path, w, h)
    return out_path


def hold_and_capture(session, title_pt, out_path, region=None, dwell_ms=250,
                     over_pt=None):
    """Press-and-HOLD the real mouse on a menu title, capture the open menu
    HOST-side, then ALWAYS release.

    `over_pt` drags to a further point WHILE HELD before capturing. That is what
    a HIERARCHICAL item needs: a submenu is not drawn when its parent menu opens,
    only once the pointer rests on the parent item, so holding at the title alone
    photographs a submenu that is never there — and reads exactly like a submenu
    that is empty. (THINK's `Switch To Project` is the case that motivated it:
    the resource says it is hierarchical, submenu 104, and 104 exists only at
    runtime.) The release still happens at the TITLE, never at `over_pt`: coming
    back to the title selects nothing, whereas releasing on the item would pick
    it — a measurement must not also be a click.

    This is the one place the module deliberately does what `menu` refuses to:
    it leaves the button DOWN across a screencapture. That is required to READ a
    menu whose contents cannot be known in advance -- the Application menu's list
    of running processes is the case that motivated it, and `menu`/HOSTMENU cannot
    serve it because they want the item coordinate up front. The capture is
    host-side for the same reason `shot` is: while the menu is held the guest's
    event loop (and the background daemon) is starved, so only a picture taken off
    the daemon's path can be read during that window. The release lives in a
    `finally` -- a held button that leaks is a stuck machine, and that must never
    depend on the capture succeeding.
    """
    tx, ty = title_pt
    # cliclick leaves the button DOWN when it exits after `dd` (the difference
    # from `c`), so the menu stays open for the capture below. The trailing wait
    # is the menu's render time, paid inside this one invocation.
    steps = ["m:%d,%d" % (tx, ty), "w:150",
             "dd:%d,%d" % (tx, ty), "w:%d" % max(0, int(dwell_ms))]
    if over_pt is not None:
        # One invocation, still: the drag and the dwell must not be split across
        # two cliclick calls, because every gap is time the guest spends inside a
        # tracking loop with the daemon starved.
        steps += ["m:%d,%d" % (over_pt[0], over_pt[1]),
                  "w:%d" % max(0, int(dwell_ms))]
    session.cliclick(steps)
    try:
        g = session.geometry()
        x, y, w, h = build_capture_region(g["origin"], g["title_h"],
                                          g["guest_size"], region)
        # Bounded: the release below waits for this to return, so an unbounded
        # capture would hold the mouse button for as long as it hangs. The
        # `finally` guarantees the release RUNS; the timeout is what guarantees
        # it runs SOON. Same helper as `capture`, so a held-menu picture obeys
        # the same 1:1 guest-coordinate rule as every other picture here.
        _capture_rect(x, y, w, h, out_path, session.dry_run, STEP_TIMEOUT)
    finally:
        session.cliclick(["du:%d,%d" % (tx, ty)], timeout=STEP_TIMEOUT, stoppable=False)
    return out_path


def cmd_shot(args):
    region = parse_region(args.region) if args.region else None
    out = capture(args.out or "guest.png", region, args.app, args.dry_run)
    if not args.dry_run:
        print(out)
    return 0


def cmd_menushot(args):
    region = parse_region(args.region) if args.region else None
    with Session(args.app, not args.no_activate, args.dry_run,
                 keep_front=args.keep_front) as s:
        title = s.point(args.title_x, args.title_y)
        over = None
        if args.over:
            ox, oy = (int(v) for v in args.over.split(","))
            over = s.point(ox, oy)
        out = hold_and_capture(s, title, args.out or "menu.png", region,
                               args.dwell, over)
    if not args.dry_run:
        print(out)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--app", help="emulator process name")
    p.add_argument("--no-activate", action="store_true",
                   help="abort instead of bringing the emulator forward")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--keep-front", action="store_true",
                   help="leave the emulator frontmost instead of handing focus "
                        "back (saves ~0.7s on EVERY following gesture; give it "
                        "back with `guest_input.py front <app>`)")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("geometry").set_defaults(func=cmd_geometry)

    m = sub.add_parser("move"); m.add_argument("x", type=int)
    m.add_argument("y", type=int); m.set_defaults(func=cmd_move)

    c = sub.add_parser("click"); c.add_argument("x", type=int)
    c.add_argument("y", type=int)
    c.add_argument("--count", type=int, default=1)
    c.add_argument("--hold", help="modifiers held during the click, e.g. cmd,shift")
    c.set_defaults(func=cmd_click)

    ty = sub.add_parser("type", help="type on the host's REAL keyboard into the guest")
    ty.add_argument("text", nargs="?", help="printable ASCII, typed first")
    ty.add_argument("--key", help="then press this key: " + ", ".join(sorted(HOST_KEYS)))
    ty.add_argument("--hold", help="modifiers held around it, e.g. alt (option-p = pi)")
    ty.set_defaults(func=cmd_type)

    mn = sub.add_parser("menu")
    for name in ("title_x", "title_y", "item_x", "item_y"):
        mn.add_argument(name, type=int)
    mn.add_argument("--via", action="append", metavar="GX,GY",
                    help="rest on this guest point before the item (repeatable, in "
                         "order) — the path into a submenu: the parent item, then a "
                         "point inside the submenu on the parent's row")
    mn.set_defaults(func=cmd_menu)

    fr = sub.add_parser("front", help="hand focus back to an application")
    fr.add_argument("name")
    fr.set_defaults(func=cmd_front)

    sh = sub.add_parser("shot"); sh.add_argument("out", nargs="?")
    sh.add_argument("--region", help="guest sub-rect 'gx,gy,w,h'")
    sh.set_defaults(func=cmd_shot)

    ms = sub.add_parser("menushot",
                        help="hold a menu open and capture it (reads menus "
                             "whose items you cannot know in advance)")
    ms.add_argument("title_x", type=int)
    ms.add_argument("title_y", type=int)
    ms.add_argument("out", nargs="?")
    ms.add_argument("--region", help="guest sub-rect 'gx,gy,w,h' to capture")
    ms.add_argument("--dwell", type=int, default=250,
                    help="ms to hold before capturing (menu render time)")
    ms.add_argument("--over", metavar="GX,GY",
                    help="drag onto this guest point while held, before "
                         "capturing — required to reveal a HIERARCHICAL item's "
                         "submenu, which is not drawn until the pointer rests "
                         "on the parent item")
    ms.set_defaults(func=cmd_menushot)

    args = p.parse_args(argv)
    if not args.dry_run and args.cmd != "shot" and not shutil.which("cliclick"):
        print("guest_input: cliclick not found on PATH (brew install cliclick)",
              file=sys.stderr)
        return 2
    try:
        return args.func(args)
    except InputError as e:
        print(f"guest_input: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
