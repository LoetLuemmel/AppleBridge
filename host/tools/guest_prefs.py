#!/usr/bin/env python3
"""Set a guest's identity (TCPPORT= / NAME=) in its "AppleBridge Prefs" - only after checking WHO is on the line.

Why: a guest disk copied from another guest carries that guest's identity. On 2026-12-18 the iPad (PocketShaver)
booted a copy of the Mac's SheepShaver disk, so both dialled 9080 as `sheepshaver` and took the link from each other
every few seconds; a prefs write sent "to the iPad" landed on whichever guest held the link at that moment. So this
tool refuses to write unless the daemon port it talks through is connected to the peer address you name.

    host/tools/guest_prefs.py ipad --peer 192.168.3.120 --dry-run
    host/tools/guest_prefs.py ipad --peer 192.168.3.120
    host/tools/guest_prefs.py ipad --via sheepshaver --peer 192.168.3.120   # the copy still dials sheepshaver's port

`guest` is the row of host/guests.conf whose daemon port and name are written. `--via` is the row the guest dials
TODAY (default: the same row) - the command goes through that row's control port, and the peer is checked on that
row's daemon port. The new values take effect when the daemon next dials, e.g. after
`launchctl kickstart -k gui/$UID/de.390er.applebridge-host-<via>`.

Stdlib only, runs under /usr/bin/python3 like the host server.
"""
import argparse
import base64
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HOST = os.path.dirname(HERE)
sys.path.insert(0, HOST)
import guests as G                    # noqa: E402
from send_command import send_command  # noqa: E402

PREFS_LEAF = "Preferences:AppleBridge Prefs"


def _run(argv):
    r = subprocess.run(argv, capture_output=True, text=True)
    return r.returncode, r.stdout


def peer_connected(daemon_port, peer, run=_run):
    """True when an ESTABLISHED connection on the daemon port leads to `peer`."""
    _rc, out = run(["lsof", "-nP", f"-iTCP:{int(daemon_port)}", "-sTCP:ESTABLISHED"])
    return f"->{peer}:" in (out or "")


def reply_stdout(reply):
    """The STDOUT part of a control-port reply ('STATUS:0\\rSTDOUT:<n>\\r<text>STDERR:...'), or None on failure."""
    m = re.match(r"STATUS:(-?\d+)\r?STDOUT:(\d+)\r?", reply or "")
    if not m or m.group(1) != "0":
        return None
    rest = reply[m.end():]
    cut = rest.rfind("STDERR:")
    return rest[:cut] if cut >= 0 else rest


def rewrite_prefs(text, tcpport, name):
    """Set TCPPORT= and NAME= in the prefs text; a key that is missing is appended. Other lines stay as they are."""
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    want = {"TCPPORT": str(int(tcpport)), "NAME": name}
    seen = set()
    for i, line in enumerate(lines):
        key = line.split("=", 1)[0].strip().upper() if "=" in line else None
        if key in want:
            lines[i] = f"{key}={want[key]}"
            seen.add(key)
    lines += [f"{k}={v}" for k, v in want.items() if k not in seen]
    return "\r".join(lines) + "\r"


def identity(text):
    """-> {'TCPPORT': ..., 'NAME': ...} as found in the prefs text (missing keys absent)."""
    found = {}
    for line in (text or "").replace("\r", "\n").split("\n"):
        if "=" in line:
            k, v = line.split("=", 1)
            if k.strip().upper() in ("TCPPORT", "NAME"):
                found[k.strip().upper()] = v.strip()
    return found


def writefile_verb(mac_path, data):
    """WRITEFILE:<pathB64>:<type hex>:<creator hex>:<data B64>:<rsrc B64> for a TEXT file of the daemon ('ABrg')."""
    return "WRITEFILE:" + ":".join((base64.b64encode(mac_path.encode("mac_roman")).decode(), b"TEXT".hex(),
                                    b"ABrg".hex(), base64.b64encode(data.encode("mac_roman")).decode(), ""))


def main(argv=None, send=send_command, run=_run):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("guest", help="row of guests.conf whose daemon port and name the guest should carry")
    ap.add_argument("--peer", required=True, help="IP address the guest's connection comes from (checked first)")
    ap.add_argument("--via", help="row the guest dials today (default: the same row)")
    ap.add_argument("--prefs", help="Mac path of the prefs file (default: {SystemFolder}" + PREFS_LEAF + ")")
    ap.add_argument("--table", help="path of the guest table (default host/guests.conf)")
    ap.add_argument("--dry-run", action="store_true", help="show the change, write nothing")
    a = ap.parse_args(argv)

    try:
        table = G.load(a.table)
        target = G.by_name(table, a.guest)
        via = G.by_name(table, a.via or a.guest)
    except G.GuestTableError as e:
        print(f"guests.conf: {e}", file=sys.stderr)
        return 2
    if not peer_connected(via.daemon_port, a.peer, run=run):
        print(f"refusing: daemon port {via.daemon_port} ({via.name}) is not connected to {a.peer} - "
              f"another guest may hold it", file=sys.stderr)
        return 1

    def cmd(c):
        return send(c, port=via.ctrl_port)

    path = a.prefs
    if not path:
        folder = reply_stdout(cmd('Echo "{SystemFolder}"'))
        if not folder or not folder.strip():
            print("could not resolve {SystemFolder} through ToolServer; pass --prefs", file=sys.stderr)
            return 1
        path = folder.strip() + PREFS_LEAF
    old = reply_stdout(cmd(f'Catenate "{path}"'))
    if old is None:
        print(f"could not read {path!r}", file=sys.stderr)
        return 1
    new = rewrite_prefs(old, target.daemon_port, target.name)
    before, after = identity(old), identity(new)
    print(f"{path}: {before} -> {after} (peer {a.peer} on {via.name}:{via.daemon_port})")
    if a.dry_run or before == after:
        print("dry run: nothing written" if a.dry_run else "already set: nothing written")
        return 0
    if reply_stdout(cmd(writefile_verb(path, new))) is None:
        print("WRITEFILE failed", file=sys.stderr)
        return 1
    if identity(reply_stdout(cmd(f'Catenate "{path}"')) or "") != after:
        print("written, but reading it back shows other values", file=sys.stderr)
        return 1
    print(f"written. Takes effect when the daemon dials again, e.g. "
          f"launchctl kickstart -k gui/{os.getuid()}/{via.label('host')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
