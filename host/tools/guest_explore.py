#!/usr/bin/env python3
"""guest_explore.py — look around a guest that has no toolchain.

On a machine with no MPW and no ToolServer there is no `Files`, no `DumpFile`
and no `DeRez`; the only things that answer are the verbs the daemon implements
itself. That is not as limiting as it sounds — this walks directories, reads
both forks, and inventories a file's resource types, which between them answer
most questions one actually asks about a classic Mac volume.

    guest_explore.py volumes
    guest_explore.py ls  'Macintosh:C Development:'
    guest_explore.py probe 'Macintosh:C Development:THINK C:THINK Project Manager'
    guest_explore.py get 'Macintosh:…:demo.c' ./demo.c

`probe` is the interesting one. It reports both fork sizes and the resource
**types** present, parsed out of the resource map rather than guessed by
searching for byte patterns — a substring hit inside compiled code would
otherwise pass for a resource. An **`aete`** means the application carries Apple
Event terminology, i.e. it is scriptable, which decides whether it can be driven
over the bridge or only by a human at its menus.

Run it on the machine whose control port serves the bridge: that port binds
127.0.0.1 and is deliberately not reachable from elsewhere.
"""

import argparse
import base64
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                os.pardir, os.pardir, "mcp"))
from mac_connection import MacConnection             # noqa: E402

_CONN = MacConnection()


def send(cmd, timeout=240.0):
    return _CONN.send_command(cmd, timeout=timeout)


def _macbinary_forks(b64):
    """-> (data, rsrc) from the host's base64 MacBinary framing of READFILE."""
    blob = base64.b64decode(b64)
    if len(blob) < 128:
        raise ValueError(f"short reply ({len(blob)} B)")
    dlen = int.from_bytes(blob[83:87], "big")
    rlen = int.from_bytes(blob[87:91], "big")
    pad = (-dlen) % 128
    return blob[128:128 + dlen], blob[128 + dlen + pad:128 + dlen + pad + rlen]


# The parse lives in host/aete.py (2026-12-09) so the MCP tool mac_app_terminology
# reads the same terminology; these names stay importable from here for the tests.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir))
from aete import (resource_types, extract, parse_aete, parse_aete_classes,  # noqa: E402,F401
                  verdict, AETE_OPTIONAL, AETE_PROP_WRITABLE)


def cmd_aete(args):
    st, out, err = send("READFILE:" + args.path)
    if st != 0:
        print(f"READFILE failed: {err or st}")
        return 1
    _, rsrc = _macbinary_forks(out)
    found = extract(rsrc, b"aete")
    if not found:
        print("no 'aete' resource — this application is not scriptable")
        return 1
    rid, buf = found[0]
    print(f"{args.path}\n  aete({rid}), {len(buf)} B")
    suites = parse_aete(buf, align=False)
    if not suites:
        print("  could not parse the terminology")
        return 1
    classes = dict(parse_aete_classes(buf, align=False) or [])
    for name, desc, events, declared in suites:
        if not events and name not in classes:
            print(f"\n  suite: {name}  —  (no events)")
            continue
        print(f"\n  suite: {name}  —  {desc[:60]}")
        shown = f"{len(events)} of {declared}" if len(events) != declared else f"{declared}"
        if events:
            print(f"  {shown} events:")
        for ev, cls, eid, ed, sig in events:
            print(f"    {cls}/{eid}  {ev:<22} {ed[:44]}")
            if not args.full:
                continue
            d = sig["direct"]
            need = "optional" if d["optional"] else "REQUIRED"
            if d["type"] == "null":
                print(f"        direct : none")
            else:
                print(f"        direct : {d['type']}  ({need})")
            if sig["reply"]["type"] != "null":
                print(f"        reply  : {sig['reply']['type']}")
            for prm in sig["named"]:
                mark = "optional" if prm["optional"] else "REQUIRED"
                print(f"        {prm['keyword']}    {prm['name'][:18]:<18} "
                      f"{prm['type']}  ({mark})")
            print(f"        -> {verdict(sig)}")
        for cl in classes.get(name, []):
            if cl["code"] == "cwin" and cl["name"].endswith("s") and not cl["elements"] \
                    and all(p[1] == "c@#!" for p in cl["properties"]):
                continue                             # the plural entry: no terms of its own
            print(f"  class {cl['code']}  {cl['name']:<20} {cl['desc'][:44]}")
            for pn, pc, pt, pd, rw in cl["properties"]:
                if pc == "c@#!":
                    continue
                print(f"        {pc}  {pn[:18]:<18} {pt}  {'r/w' if rw else 'read-only'}"
                      f"   {pd[:36]}")
            for ec, forms in cl["elements"]:
                print(f"        elements {ec} by {', '.join(forms)}")
    return 0


# --- verbs -------------------------------------------------------------------

def cmd_volumes(_args):
    st, out, err = send("DISKINFO", timeout=60)
    if st != 0 and not out.strip():
        print(f"DISKINFO failed: {err or st}")
        return 1
    print(f"{'volume':<24}{'vRef':>6}{'total':>14}{'free':>14}")
    for line in out.strip().splitlines():
        p = line.split("\t")
        if len(p) >= 4:
            print(f"{p[0]:<24}{p[1]:>6}{int(p[2]):>14,}{int(p[3]):>14,}")
    return 0


def cmd_ls(args):
    path = args.path if args.path.endswith(":") else args.path + ":"
    st, out, err = send("LISTDIR:" + path, timeout=120)
    if st != 0 and not out.strip():
        print(f"LISTDIR failed: {err or st}")
        return 1
    rows = [l.split("\t") for l in out.strip().splitlines() if l.strip()]
    folders = [r for r in rows if len(r) > 1 and r[1] == "fldr"]
    files = [r for r in rows if not (len(r) > 1 and r[1] == "fldr")]
    print(f"{path}   —   {len(folders)} folders, {len(files)} files")
    for r in folders:
        print(f"  [{r[0]}]")
    for r in files:
        typ = r[1] if len(r) > 1 else ""
        crt = r[2] if len(r) > 2 else ""
        size = int(r[3]) if len(r) > 3 and r[3].isdigit() else 0
        print(f"  {r[0]:<42}{typ:<6}{crt:<6}{size:>10,}")
    return 0


def cmd_probe(args):
    st, out, err = send("READFILE:" + args.path)
    if st != 0:
        print(f"READFILE failed: {err or st}")
        return 1
    data, rsrc = _macbinary_forks(out)
    print(args.path)
    print(f"  data fork     {len(data):>10,} B")
    print(f"  resource fork {len(rsrc):>10,} B")
    types = resource_types(rsrc)
    if not types:
        print("  no parseable resource map")
        return 0
    print(f"  {len(types)} resource types:")
    line, width = "   ", 0
    for code, count in types:
        item = f"{code}({count})"
        if width + len(item) > 68:
            print(line); line, width = "   ", 0
        line += " " + item; width += len(item) + 1
    if line.strip():
        print(line)

    # The question this tool exists to answer.
    have = {c for c, _ in types}
    if "aete" in have:
        print("\n  SCRIPTABLE: carries 'aete' (Apple Event terminology) —"
              "\n  it can be driven over the bridge, not only by hand at its menus.")
    else:
        print("\n  no 'aete': no Apple Event terminology, so it is driven by"
              "\n  synthetic input and the real mouse, not by scripting.")
    return 0


def cmd_get(args):
    st, out, err = send("READFILE:" + args.path)
    if st != 0:
        print(f"READFILE failed: {err or st}")
        return 1
    data, rsrc = _macbinary_forks(out)
    with open(args.local, "wb") as fh:
        fh.write(data)
    print(f"wrote {len(data):,} B (data fork) -> {args.local}")
    if rsrc:
        with open(args.local + ".rsrc", "wb") as fh:
            fh.write(rsrc)
        print(f"wrote {len(rsrc):,} B (resource fork) -> {args.local}.rsrc")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="verb", required=True)
    sub.add_parser("volumes", help="mounted volumes (DISKINFO)")
    p_ls = sub.add_parser("ls", help="list a folder (LISTDIR)")
    p_ls.add_argument("path")
    p_pr = sub.add_parser("probe", help="fork sizes + resource types; is it scriptable?")
    p_pr.add_argument("path")
    p_ae = sub.add_parser("aete", help="the Apple Event vocabulary an app accepts")
    p_ae.add_argument("--full", action="store_true",
                      help="also the PARAMETER TYPES — reply, direct object and "
                           "named parameters with their optional flag, plus a "
                           "verdict on whether AESEND can build the event")
    p_ae.add_argument("path")
    p_gt = sub.add_parser("get", help="save a file's forks locally")
    p_gt.add_argument("path"); p_gt.add_argument("local")
    args = ap.parse_args()

    try:
        return {"volumes": cmd_volumes, "ls": cmd_ls, "probe": cmd_probe,
                "aete": cmd_aete, "get": cmd_get}[args.verb](args)
    except OSError as e:
        print(f"control port unreachable: {e}")
        print("Run this on the machine whose host server is running.")
        return 2


if __name__ == "__main__":
    sys.exit(main())
