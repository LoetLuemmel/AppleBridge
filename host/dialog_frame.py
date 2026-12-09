"""Recognise a modal dialog / alert on a guest screenshot by its frame, and say so (2026-12-07).

Why: a gesture or key that opens an alert ("Sorry, objects must be contained within document
boundaries", "not enough memory") stops the front app in ModalDialog; every input after it lands on
the alert or nowhere, and the caller learns it screenshots later. The bridge reports success for each
of those inputs - the silent-success class (docs/OPERATING_NOTES.md).

How: every System 6/7 modal dialog and alert is drawn with the dBoxProc frame - from outside in a
1 px black line, 2 px white, 2 px black - on all four sides, whatever the app. Measured on the SE/30
(MacDraw II alerts, 2026-12-07). Each screen row becomes one Python int (bit x = black pixel), so
the edge test is five ANDs per row and runs in milliseconds even on a 1024x768 frame.
Movable modal dialogs (movableDBoxProc, with a title bar) are not recognised.

Stdlib only: the MCP server runs without Pillow.

Not to be confused with dialog_watch.py, the background watcher that reads the framebuffer every 45 s
and answers KNOWN dialogs (refs/*.json) and system-error bombs. This module is the per-call check in
the MCP client: after an input tool it looks once, for ANY modal frame, and tells the caller at once.
"""
import os
import struct
import subprocess
import threading
import zlib

MIN_W, MIN_H = 80, 30            # smaller is a control, not a dialog
SAY = os.path.expanduser("~/Library/Application Support/AppleBridge/say_locked.sh")


def png_rows(png: bytes):
    """-> (width, height, [row int: bit x set = dark pixel]) for 8-bit-or-less palette/grey PNGs and RGB(A)."""
    if png[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, plte = 8, b"", None
    while pos < len(png):
        ln, tag = struct.unpack(">I4s", png[pos:pos + 8])
        data = png[pos + 8:pos + 8 + ln]
        if tag == b"IHDR":
            w, h, depth, ctype = struct.unpack(">IIBB", data[:10])
            interlace = data[12]
        elif tag == b"PLTE":
            plte = data
        elif tag == b"IDAT":
            idat += data
        pos += 12 + ln
    if interlace:
        raise ValueError("interlaced PNG")
    chans = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    bpp_bits = depth * chans
    stride = (w * bpp_bits + 7) // 8
    bpp = max(1, bpp_bits // 8)
    raw = zlib.decompress(idat)
    # dark table per sample value
    if ctype == 3:
        dark = [(plte[3 * i] * 30 + plte[3 * i + 1] * 59 + plte[3 * i + 2] * 11) < 12800
                for i in range(len(plte) // 3)]
    elif ctype in (0, 4):
        dark = [v < (1 << depth) // 2 for v in range(1 << depth)]
    prev = bytearray(stride)
    rows, p = [], 0
    for _ in range(h):
        f = raw[p]
        line = bytearray(raw[p + 1:p + 1 + stride])
        p += 1 + stride
        if f == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif f == 3:
            for i in range(stride):
                line[i] = (line[i] + (((line[i - bpp] if i >= bpp else 0) + prev[i]) >> 1)) & 255
        elif f == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b, c = prev[i], (prev[i - bpp] if i >= bpp else 0)
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        prev = line
        bits = 0
        if depth == 8 and ctype in (0, 3):
            for x, v in enumerate(line):
                if dark[v]:
                    bits |= 1 << x
        elif depth < 8:
            per, mask = 8 // depth, (1 << depth) - 1
            for x in range(w):
                v = (line[x // per] >> (8 - depth * (x % per + 1))) & mask
                if dark[v]:
                    bits |= 1 << x
        else:                                   # RGB(A) / grey+alpha, 8 bit
            for x in range(w):
                s = line[x * bpp:x * bpp + chans]
                lum = s[0] if chans <= 2 else (s[0] * 30 + s[1] * 59 + s[2] * 11) // 100
                if lum < 128:
                    bits |= 1 << x
        rows.append(bits)
    return w, h, rows


def _runs(bits, minlen):
    """[(start, end_inclusive)] of runs of set bits at least minlen long."""
    s, out, x = bin(bits)[2:][::-1], [], 0
    while True:
        i = s.find("1" * minlen, x)
        if i < 0:
            return out
        j = s.find("0", i)
        j = len(s) if j < 0 else j
        out.append((i, j - 1))
        x = j


def find_dialogs(w, h, rows):
    """-> [[left, top, right, bottom]] of dBoxProc frames (outer edge, inclusive)."""
    found = []
    for y in range(0, h - 5):
        top = rows[y] & ~rows[y + 1] & ~rows[y + 2] & rows[y + 3] & rows[y + 4]
        if not top:
            continue
        for xs, xe in _runs(top, MIN_W):
            # the side walls: columns xs-3 (outer black), xs-2/xs-1 (white), xs/xs+1 (inner black)
            L, R = xs - 3, xe + 3
            if L < 0 or R >= w:
                continue
            yb = None
            for yy in range(y + MIN_H, h):
                bot = rows[yy] & ~rows[yy - 1] & ~rows[yy - 2] & rows[yy - 3] & rows[yy - 4]
                if (bot >> xs) & ((1 << (xe - xs + 1)) - 1) == (1 << (xe - xs + 1)) - 1:
                    yb = yy
                    break
            if yb is None:
                continue
            ok = 0
            for yy in range(y + 5, yb - 4):
                r = rows[yy]
                left = ((r >> L) & 1, (r >> (L + 1)) & 1, (r >> (L + 2)) & 1, (r >> (L + 3)) & 1, (r >> (L + 4)) & 1)
                right = ((r >> R) & 1, (r >> (R - 1)) & 1, (r >> (R - 2)) & 1, (r >> (R - 3)) & 1, (r >> (R - 4)) & 1)
                ok += left == (1, 0, 0, 1, 1) and right == (1, 0, 0, 1, 1)
            if ok >= 0.9 * max(1, yb - 4 - (y + 5)):
                rect = [L, y, R, yb]
                if rect not in found:
                    found.append(rect)
    return found


def signature(rows, rect):
    """A short fingerprint of what the dialog shows: a second alert at the same place differs."""
    L, T, R, B = rect
    mask = (1 << (R - L + 1)) - 1
    return "%08x" % (hash(tuple((rows[y] >> L) & mask for y in range(T, B + 1))) & 0xFFFFFFFF)


def dialogs_in_png(png: bytes):
    w, h, rows = png_rows(png)
    return find_dialogs(w, h, rows)


def dialogs_with_signature(png: bytes):
    """-> [(rect, signature)]"""
    w, h, rows = png_rows(png)
    return [(r, signature(rows, r)) for r in find_dialogs(w, h, rows)]


class Watch:
    """Remembers what is open per guest, so each dialog is announced once - when it appears."""

    def __init__(self):
        self.open = {}

    def note(self, guest, seen):
        """seen: rects, or (rect, signature) pairs. -> True when a dialog is on screen now that was not
        there at the previous look - a different one at the same place counts (one alert after another)."""
        key = guest or ""
        seen = [tuple(map(tuple, s)) if isinstance(s[0], (list, tuple)) else (tuple(s), "") for s in seen]
        seen = [(tuple(r), sig) for r, sig in seen]
        before = self.open.get(key, [])
        self.open[key] = seen
        return any(s not in before for s in seen)


def announce(guest, rect, shot_path=None):
    """The operator's own channel (operator_notify.py, APPLEBRIDGE_NOTIFY_CMD - the one dialog_watch.py
    and hang_watch.py use) and a spoken sentence (say_locked.sh). Never blocks the tool call."""
    who = f"Gast {guest}" if guest else "Gast"
    msg = f"auf {who} ist ein Dialog aufgegangen" + (f" (Bildschirm: {shot_path})" if shot_path else "")

    def send():
        try:
            import operator_notify
            operator_notify.notify(msg, log=lambda _: None, name=guest or None)
        except Exception:                          # noqa: BLE001 - a notification never breaks the bridge
            pass
    threading.Thread(target=send, daemon=True).start()
    try:
        if os.path.exists(SAY):
            subprocess.Popen([SAY, "dialog", f"AppleBridge: {msg.split(' (')[0]}"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass
    return msg
