#!/usr/bin/env python3
"""Capture the guest screen from the LOCAL Basilisk II process (fb-export).

The `fb-export` build of the emulator (macemu branch `fb-export`, a6e328b)
writes the Mac framebuffer, the current palette and the dirty tiles of the
last 10 Hz scan to $BASILISK_FB_DUMP (default /tmp/basilisk_fb.bin) when it
receives SIGUSR1 — atomically, via a temporary name, so a partial file is
never observed. Measured 2026-08-30: 12–31 ms from signal to a decoded PNG,
zero guest traffic. This module is the reusable half of that spike: request a
dump, parse it, decode it to PNG with host/screenshot_decode.

SAFETY — why the binary is checked before the signal: SIGUSR1's default
action TERMINATES a process that has no handler for it, and Basilisk II must
never be hard-killed (the guest image can corrupt — D-004). The patched build
carries the literal "BASILISK_FB_DUMP" in its text; `binary_has_export` reads
the *running pid's own executable* for that marker, so a published (unpatched)
bundle, a SheepShaver, or any other stand-in is refused without ever being
signalled. The refusal is the safe outcome.

Dump format (all little-endian, host order):
    "ABFB" u32 x  u32 y  u32 rowBytes  u32 depth(bpp)  u32 nBoxes
    256 * {r,g,b}                          (current 8-bit palette)
    nBoxes * {u16 x, u16 y, u16 w, u16 h}  (64x64 tiles dirty in the LAST scan)
    y * rowBytes bytes of pixels

The dirty boxes are what the refresh that performed the dump found changed
since the PREVIOUS 10 Hz scan — not since the previous dump. A consumer that
wants "since my last capture" keeps its own copy.

The env var is shared: the emulator reads $BASILISK_FB_DUMP from ITS
environment at dump time, this module from its own. Launch both with the same
value (or neither — the default matches) or the reader waits on a file the
emulator never writes.

RAM disk (2026-10-28): every dump is a full ~787 KB file write, and the watchers
plus the build gates wrote about 2 GB a day to each emulator Mac's SSD (article
"SSD wears"). host/fb_ramdisk.sh keeps an 8 MB RAM disk RAMDISK_VOLUME mounted
and sets BASILISK_FB_DUMP for the user's launchd domain, so an emulator started
by LaunchServices (`open`, the Finder, hang_watch) dumps there. A reader whose
own environment does not carry the variable — a launchd watcher, an SSH command
from the Xavier — therefore cannot know which of the two files the running
emulator writes: it waits for EITHER (`dump_paths`), on the machine that runs
the emulator. An explicit $BASILISK_FB_DUMP still names exactly one file.
"""

import os
import signal
import struct
import subprocess
import sys
import time

_HOST_DIR = os.path.dirname(os.path.abspath(__file__))
if _HOST_DIR not in sys.path:
    sys.path.insert(0, _HOST_DIR)
import guest_remote  # the frame of a guest on another Mac (APPLEBRIDGE_GUEST_SSH, 2026-10-01)  # noqa: E402
import shlex  # noqa: E402
import screenshot_decode  # noqa: E402

MARKER = b"BASILISK_FB_DUMP"


DEFAULT_DUMP = "/tmp/basilisk_fb.bin"
RAMDISK_VOLUME = "/Volumes/ABFB"
RAMDISK_DUMP = RAMDISK_VOLUME + "/basilisk_fb.bin"


def dump_path():
    return os.environ.get("BASILISK_FB_DUMP", DEFAULT_DUMP)


def dump_paths():
    """the files a dump may land in: the explicit one, else the RAM disk's and the default (see the module note)"""
    return [os.environ["BASILISK_FB_DUMP"]] if os.environ.get("BASILISK_FB_DUMP") else [RAMDISK_DUMP, DEFAULT_DUMP]


class FbExportError(Exception):
    """The fb-export path did not produce a frame. `reason` is a short code
    (no_emulator / not_basilisk / unpatched / signal_failed / timeout /
    bad_dump) so a caller can decide about a fallback without parsing prose."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


# Last known (pid, exe). NOT trusted blindly: a pid can be reused by an
# unrelated process, and SIGUSR1 to a stranger terminates it — so every
# capture re-reads the pid's comm and compares. That single `ps` spawn is the
# floor; the cache only saves the `pgrep` rediscovery (~10 ms of the ~50 ms a
# tool capture cost, measured 2026-08-31).
_last_emulator = None


def _comm(pid):
    if guest_remote.active():
        return guest_remote.run(["ps", "-p", str(pid), "-o", "comm="]).stdout.strip()
    return subprocess.run(["ps", "-p", str(pid), "-o", "comm="],
                          capture_output=True, text=True).stdout.strip()


def find_basilisk():
    """(pid, executable path) of the running LOCAL Basilisk II.

    Only Basilisk II — the export patch lives in its SDL video driver, and a
    SheepShaver would be terminated by the signal, not helped by it."""
    global _last_emulator
    if _last_emulator:
        pid, exe = _last_emulator
        if _comm(pid) == exe:
            return pid, exe
        _last_emulator = None
    out = (guest_remote.run(["pgrep", "-x", "BasiliskII"]) if guest_remote.active() else
           subprocess.run(["pgrep", "-x", "BasiliskII"], capture_output=True, text=True)).stdout.split()
    if not out:
        raise FbExportError("no_emulator", "no local BasiliskII process")
    pid = int(out[0])
    exe = _comm(pid)
    if not exe:
        raise FbExportError("no_emulator", f"BasiliskII pid {pid} vanished")
    _last_emulator = (pid, exe)
    return pid, exe


# The marker scan reads the whole ~5 MB executable — 35 of the 52 ms a tool
# capture was costing. The verdict cannot change while the same file (same
# inode, size, mtime) backs the same answer, so it is cached on exactly that.
_marker_cache = {}


def binary_has_export(exe):
    """True iff the executable carries the fb-export marker string.

    A plain byte search in chunks (with overlap, so a marker straddling a
    chunk boundary is still seen) — deliberately not `grep`, which declined
    to match inside this Mach-O binary while `strings` found the marker."""
    if guest_remote.active():
        # the binary is on the other Mac: grep there, -a so the Mach-O counts as text (plain grep declined to match)
        key = ("remote", guest_remote.TARGET, exe)
        if key not in _marker_cache:
            # 2026-11-08 (Linux guest odroid-c2): Linux `ps -o comm=` gives the bare name "BasiliskII", and the binary
            # sits inside a container. A guest host like that keeps a copy at ~/.applebridge/BasiliskII; the cd makes the
            # bare name resolve there. A Mac guest has no such folder and passes an absolute path, so nothing changes.
            r = guest_remote.shell(f"cd ~/.applebridge 2>/dev/null; LC_ALL=C grep -a -c {MARKER.decode()} {shlex.quote(exe)}")
            _marker_cache[key] = r.stdout.strip().isdigit() and int(r.stdout.strip()) > 0
        return _marker_cache[key]
    try:
        st = os.stat(exe)
        key = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
        if key in _marker_cache:
            return _marker_cache[key]
    except OSError as e:
        raise FbExportError("unpatched", f"cannot stat emulator binary: {e}")
    keep = len(MARKER) - 1
    try:
        with open(exe, "rb") as fh:
            tail = b""
            found = False
            while True:
                chunk = fh.read(1 << 20)
                if not chunk:
                    break
                if MARKER in tail + chunk[:keep] or MARKER in chunk:
                    found = True
                    break
                tail = chunk[-keep:]
    except OSError as e:
        raise FbExportError("unpatched", f"cannot read emulator binary: {e}")
    _marker_cache[key] = found
    return found


def request_dump(pid, path=None, timeout=5.0):
    """SIGUSR1 the (verified) emulator and return the fresh dump's bytes.

    Freshness is the mtime changing: the emulator writes to a temp name and
    renames, so a changed mtime is always a complete file. The dump happens on
    the next video refresh tick (~10 Hz), hence the poll. Without `path`, every
    file of `dump_paths()` is watched and the first that changes is read."""
    paths = [path] if path else dump_paths()
    if guest_remote.active():
        # ONE round trip: remove the old dump, signal, wait for the new file (the emulator writes a temp name and
        # renames, so an existing file is complete), send it back on stdout
        steps = int(timeout / 0.01)
        # 2026-10-08: several readers (the build tool, the wish service's live view, dialog_watch) dump the same remote
        # emulator; one reader's `rm` deleted the file between another's wait and its `cat` ("No such file" -> a build
        # without a verdict, twice). A mkdir lock serialises them; a lock older than 10 s is taken over (a killed reader).
        # 2026-11-08: a guest host whose emulator dumps elsewhere (odroid-c2: the container writes /data/fb, a bind mount)
        # names that file in ~/.applebridge/fb_dump; it then names exactly one file, as an explicit path does.
        # 2026-10-28: otherwise the dump may land in any of `paths` (RAM disk or default), and the lock keeps the
        # default file's name, so readers of either version serialise on one lock during a rollout.
        files = " ".join(shlex.quote(p) for p in paths)
        script = (f"F=$(cat ~/.applebridge/fb_dump 2>/dev/null); "
                  f"if [ -n \"$F\" ]; then set -- \"$F\"; L=\"$F\".lock; "
                  f"else set -- {files}; L={shlex.quote(path or DEFAULT_DUMP)}.lock; fi; "
                  f"j=0; until mkdir \"$L\" 2>/dev/null; do j=$((j+1)); "
                  f"[ $j -gt 200 ] && {{ rmdir \"$L\" 2>/dev/null; j=0; }}; sleep 0.05; done; trap 'rmdir \"$L\"' EXIT; "
                  f"rm -f \"$@\"; kill -USR1 {int(pid)} || exit 3; i=0; "
                  f"while :; do for f in \"$@\"; do [ -f \"$f\" ] && {{ cat \"$f\"; exit 0; }}; done; "
                  f"i=$((i+1)); [ $i -gt {steps} ] && exit 4; sleep 0.01; done")
        r = guest_remote.shell(script, timeout=timeout + 15, text=False)
        if r.returncode == 3:
            raise FbExportError("signal_failed", f"cannot signal remote pid {pid}")
        if r.returncode == 4:
            raise FbExportError("timeout", f"no dump at {' or '.join(paths)} on {guest_remote.TARGET} within {timeout:g}s")
        if r.returncode != 0:
            raise FbExportError("signal_failed", f"remote dump failed: {r.stderr.decode(errors='replace')[:160]}")
        return r.stdout
    def mtime(p):
        try:
            return os.stat(p).st_mtime_ns
        except OSError:
            return -1
    before = {p: mtime(p) for p in paths}
    t0 = time.monotonic()
    try:
        os.kill(pid, signal.SIGUSR1)
    except (ProcessLookupError, PermissionError) as e:
        raise FbExportError("signal_failed", f"cannot signal pid {pid}: {e}")
    while True:
        fresh = next((p for p in paths if mtime(p) not in (before[p], -1)), None)
        if fresh:
            break
        if time.monotonic() - t0 > timeout:
            raise FbExportError(
                "timeout",
                f"no dump at {' or '.join(paths)} within {timeout:g}s — emulator paused, "
                "or launched with a different $BASILISK_FB_DUMP")
        time.sleep(0.002)
    with open(fresh, "rb") as fh:
        return fh.read()


def parse_dump(buf):
    """Dump bytes -> dict of the frame's parts."""
    if len(buf) < 24:
        raise FbExportError("bad_dump", f"dump too short: {len(buf)} bytes")
    magic, x, y, rb, depth, nboxes = struct.unpack("<4sIIIII", buf[:24])
    if magic != b"ABFB":
        raise FbExportError("bad_dump", f"bad magic {magic!r}")
    off = 24
    palette = buf[off:off + 768]
    off += 768
    boxes = [struct.unpack("<HHHH", buf[off + i * 8:off + i * 8 + 8])
             for i in range(nboxes)]
    off += nboxes * 8
    pixels = buf[off:off + y * rb]
    if len(pixels) != y * rb:
        raise FbExportError("bad_dump",
                            f"short pixel block: {len(pixels)} != {y * rb}")
    return {"width": x, "height": y, "row_bytes": rb, "depth": depth,
            "palette": palette, "boxes": boxes, "pixels": pixels}


def check():
    """Availability without side effects: (pid, exe) if a signal would be
    safe AND useful, else the FbExportError a capture would raise."""
    pid, exe = find_basilisk()
    if not binary_has_export(exe):
        raise FbExportError(
            "unpatched",
            f"{exe} has no fb-export handler — signalling it would TERMINATE "
            "the emulator, refused (build: macemu branch fb-export)")
    return pid, exe


def capture_frame(timeout=5.0):
    """One frame as the parse_dump dict (raw pixels + palette), for code that
    LOOKS at the screen instead of saving it - e.g. guest_input's check that a
    menu really closed. Same safety as capture_png: never signals an unverified
    process."""
    pid, _ = check()
    return parse_dump(request_dump(pid, timeout=timeout))


def capture_png(region=None, timeout=5.0):
    """One frame as (png_bytes, meta). Raises FbExportError, never signals an
    unverified process. `region` = (x, y, w, h) guest pixels, cropped at
    decode — the dump itself is always the full frame (it is local and cheap;
    the crop only shrinks the PNG)."""
    t0 = time.monotonic()
    pid, exe = check()
    frame = parse_dump(request_dump(pid, timeout=timeout))
    png = screenshot_decode.raw_to_png_indexed(
        frame["width"], frame["height"], frame["depth"], frame["row_bytes"],
        frame["palette"], frame["pixels"],
        region=tuple(region) if region else None)
    meta = {
        "width": frame["width"], "height": frame["height"],
        "depth": frame["depth"], "dirty_tiles": len(frame["boxes"]),
        "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
        "pid": pid,
    }
    if region:
        meta["region"] = list(region)
    return png, meta


def main(argv):
    args = list(argv)

    def opt(name):
        if name in args:
            i = args.index(name)
            v = args[i + 1]
            del args[i:i + 2]
            return v
        return None

    out = opt("--out") or "fb_shot.png"
    region = opt("--region")
    if region:
        region = tuple(int(v) for v in region.split(","))
        if len(region) != 4:
            raise SystemExit("--region wants x,y,w,h")
    if "--check" in args:
        try:
            pid, exe = check()
            print(f"available: pid {pid} {exe}")
            return 0
        except FbExportError as e:
            print(f"unavailable ({e.reason}): {e}")
            return 1
    try:
        png, meta = capture_png(region=region)
    except FbExportError as e:
        raise SystemExit(f"capture failed ({e.reason}): {e}")
    with open(out, "wb") as fh:
        fh.write(png)
    print(f"{out}: {meta['width']}x{meta['height']}x{meta['depth']} "
          f"{len(png)} B in {meta['elapsed_ms']} ms, "
          f"dirty tiles last scan: {meta['dirty_tiles']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
