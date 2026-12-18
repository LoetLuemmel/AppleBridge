#!/usr/bin/env python3
"""The screen of a guest that runs on an iOS device, over USB (2026-12-18, PocketShaver on the iPad).

`mac_screenshot` asks the guest's daemon, so it is blind exactly while a modal dialog, an open menu or a hung Finder
owns the guest. A guest on this Mac answers that with `mac_host_screenshot` (the emulator window), a guest on an iPad
had nothing: `idevicescreenshot` fails on iPadOS 17 ("Invalid service") and pymobiledevice3's road needs a root
tunnel. CoreMediaIO publishes a USB-attached iOS device's screen as a capture device (the QuickTime road) without
root; `ios_screenshot.swift` takes one frame from it. This module compiles that tool once per source version into
~/.applebridge/bin and runs it.

A guests.conf row opts in with `usb=<UDID>` (the device's, as `idevice_id -l` or Finder show it; a unique prefix
will do) and `screen=<W>x<H>`, the guest's own screen size: PocketShaver fills the iPad's screen with the guest, so a
frame scaled to that size is in guest coordinates and `region` means what it means everywhere else.

Stdlib only; the compiler is swiftc from the Xcode command-line tools.

    /usr/bin/python3 host/ios_screen.py <UDID> out.png [--screen 1112x834] [--region X Y W H]
"""

import argparse
import hashlib
import os
import subprocess
import sys
import time

SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ios_screenshot.swift")
BIN_DIR = os.path.expanduser("~/.applebridge/bin")
TIMEOUT = 60          # discovery (20 s) + the frame (15 s) + start-up, with room
# A capture session leaves the iPad off the device list for a few seconds, and a process that SEARCHES during that
# gap keeps it off: measured 2026-12-18, back-to-back captures alternated ok / 20 s miss, and a fresh search right
# after a miss missed again, while 5-10 s with no process at all brought the device back every time. So: look
# briefly, and on a miss stand back before the full search.
FIRST_WAIT = 4        # s: the first, short look (a present iPad is found in ~1-2 s)
QUIET = 8             # s: no process at all before the second look


class IOSScreenError(RuntimeError):
    pass


def parse_screen(value):
    """'1112x834' -> (1112, 834); raises ValueError for anything else."""
    w, sep, h = str(value).lower().partition("x")
    if not sep or not w.isdigit() or not h.isdigit() or not int(w) or not int(h):
        raise ValueError(f"screen must be <width>x<height>, got {value!r}")
    return int(w), int(h)


def binary_path(source=SOURCE, bin_dir=BIN_DIR):
    """Where the tool built from this source lives: the name carries the source's hash, so an edit rebuilds."""
    with open(source, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()[:12]
    return os.path.join(bin_dir, f"ios_screenshot-{digest}")


def build_args(binary, out, device, screen=None, region=None, wait=None):
    """The tool's command line."""
    args = [binary, out, device]
    if wait is not None:
        args += ["--wait", str(int(wait))]
    if screen:
        args += ["--size", str(screen[0]), str(screen[1])]
    if region:
        args += ["--crop"] + [str(int(v)) for v in region]
    return args


def ensure_built(source=SOURCE, bin_dir=BIN_DIR, run=subprocess.run):
    path = binary_path(source, bin_dir)
    if os.path.exists(path):
        return path
    os.makedirs(bin_dir, exist_ok=True)
    tmp = path + ".tmp"
    r = run(["xcrun", "swiftc", "-O", source, "-o", tmp], capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise IOSScreenError(f"swiftc failed: {(r.stderr or r.stdout).strip()[-600:]}")
    os.replace(tmp, path)
    return path


def capture(device, out, screen=None, region=None, run=subprocess.run, binary=None, sleep=time.sleep):
    """Write one frame of `device`'s screen to `out` (PNG). Returns the tool's one-line report."""
    if region is not None and screen is None:
        raise IOSScreenError("a region needs the guest's screen size (screen=<W>x<H> in its guests.conf row)")
    binary = binary or ensure_built(run=run)
    try:
        r = run(build_args(binary, out, device, screen, region, wait=FIRST_WAIT),
                capture_output=True, text=True, timeout=TIMEOUT)
        if r.returncode == 2:              # not on the list (yet): stand back, then the full search
            sleep(QUIET)
            r = run(build_args(binary, out, device, screen, region), capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise IOSScreenError(f"no frame from {device} within {TIMEOUT} s")
    if r.returncode != 0:
        # stderr also carries AVFoundation's deprecation chatter; the tool's own message is the last line
        lines = [ln for ln in (r.stderr or "").splitlines() if ln.strip() and "deprecated" not in ln]
        hint = " - is the device attached by USB, unlocked and trusted?" if r.returncode == 2 else ""
        raise IOSScreenError(f"{lines[-1] if lines else f'exit {r.returncode}'}{hint}")
    return r.stdout.strip()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("device", help="UDID (or a unique prefix) of the USB-attached iOS device")
    p.add_argument("out", help="PNG to write")
    p.add_argument("--screen", help="the guest's screen size, WxH: scale the frame to guest coordinates")
    p.add_argument("--region", nargs=4, type=int, metavar=("X", "Y", "W", "H"), help="crop, in guest coordinates")
    a = p.parse_args(argv)
    try:
        print(capture(a.device, a.out, parse_screen(a.screen) if a.screen else None, a.region))
    except (IOSScreenError, ValueError) as e:
        print(f"ios_screen: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
