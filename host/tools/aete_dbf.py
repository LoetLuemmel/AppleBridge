#!/usr/bin/env python3
"""aete_dbf.py - a guest's program catalog, with every 'aete' in detail, as dBASE tables.

    aete_dbf.py collect [--port 9001]       read every catalogued 'aete' in full -> JSON cache
                                            (type-9 compression needs Unicorn: uv run --with unicorn)
    aete_dbf.py write   [--port 9001] DIR   PROGS.DBF, EVENTS.DBF, CLASSES.DBF from that cache

The catalog (mac_app_catalog, ~/.applebridge/terminology/catalog-<port>.json) holds a summary
per program. `collect` reads each program's terminology again through READFILE/R (a few KB a
file) and keeps the whole model; `write` needs no guest. The tables are dBASE III (version
0x03, no memo fields), which FoxPro 2.x for the Mac opens as they are: copy them to the guest
with mac_put_file (type F+DB, creator FOXX) and query them with Do Script (misc/dosc), SQL
SELECT included. Text is MacRoman; a value longer than its column is cut, never wrapped.

Tables (PROG_ID joins them):
  PROGS    one row per catalogued program file, with or without an 'aete'
  EVENTS   one row per event of each terminology (suite, name, 'class/id', direct/reply type)
  CLASSES  one row per class (properties, elements)
First measured on dev2019, 2026-12-09.
"""
import argparse
import datetime
import json
import os
import struct
import sys

_HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _HOST)
import aete  # noqa: E402

TERM = os.path.expanduser("~/.applebridge/terminology")


def _paths(port):
    return (os.path.join(TERM, f"catalog-{port}.json"), os.path.join(TERM, f"details-{port}.json"))


# ---- collect --------------------------------------------------------------------------------

def collect(port):
    sys.path.insert(0, os.path.dirname(_HOST))
    os.environ.setdefault("APPLEBRIDGE_CTRL_PORT", str(port))
    from mcp import tools as T                              # noqa: E402
    import aete_registry as R                               # noqa: E402
    cat_path, det_path = _paths(port)
    files = json.load(open(cat_path))["files"]
    details = json.load(open(det_path)) if os.path.exists(det_path) else {}
    conn = T.get_connection()

    def send(a, t):
        return conn.send_command(a, timeout=t)

    todo = [(p, e) for p, e in files.items() if e["entry"].get("kind") in ("aete", "aeut")]
    for n, (path, e) in enumerate(todo, 1):
        old = details.get(path)
        if old and old.get("size") == e["size"] and old.get("mod") == e["mod"] and old.get("model"):
            continue                                        # unchanged and read: a failure is tried again
        kind = e["entry"]["kind"]
        rec = {"size": e["size"], "mod": e["mod"], "kind": kind}
        try:
            r = R.read_resource(send, path, kind.encode())
            buf = r[1][0][1] if r and r[1] else None
            buf = R.expand(buf) if buf else None
            m = aete.model(buf, full=True) if buf else None
            rec["model"] = m
            if m is None:
                rec["error"] = "no bytes" if buf is None else "did not parse"
        except Exception as ex:                             # noqa: BLE001 - one file never stops the run
            rec["error"] = f"{type(ex).__name__}: {ex}"
        details[path] = rec
        if n % 20 == 0:
            json.dump(details, open(det_path, "w"))
            print(f"{n}/{len(todo)}", flush=True)
    json.dump(details, open(det_path, "w"))
    print(f"done: {len(todo)} terminologies, {sum(1 for d in details.values() if d.get('model'))} parsed")


# ---- dBASE III ------------------------------------------------------------------------------

def write_dbf(path, fields, rows):
    """fields: [(NAME, 'C'|'N'|'L', width, dec)]; rows: lists of Python values."""
    today = datetime.date.today()
    rec_len = 1 + sum(w for _, _, w, _ in fields)
    out = bytearray(struct.pack("<BBBBIHH20x", 0x03, today.year - 1900, today.month, today.day,
                                len(rows), 32 + 32 * len(fields) + 1, rec_len))
    for name, typ, width, dec in fields:
        assert len(name) <= 10 and width <= 254
        out += struct.pack("<11sc4xBB14x", name.encode("ascii"), typ.encode("ascii"), width, dec)
    out += b"\r"
    for row in rows:
        rec = bytearray(b" ")
        for (name, typ, width, dec), v in zip(fields, row):
            if typ == "C":
                b = str(v if v is not None else "").replace("\r", " ").replace("\n", " ")
                b = b.encode("mac_roman", errors="replace")[:width]
                rec += b.ljust(width, b" ")
            elif typ == "N":
                s = "" if v is None else (f"{v:.{dec}f}" if dec else str(int(v)))
                rec += s.encode("ascii")[-width:].rjust(width, b" ")
            elif typ == "L":
                rec += b"T" if v else b"F"
        assert len(rec) == rec_len
        out += rec
    out += b"\x1a"
    with open(path, "wb") as fh:
        fh.write(out)
    return len(rows)


PROGS = [("PROG_ID", "N", 6, 0), ("NAME", "C", 31, 0), ("VOLUME", "C", 12, 0), ("PATH", "C", 200, 0),
         ("TYPE", "C", 4, 0), ("CREATOR", "C", 4, 0), ("KIND", "C", 10, 0), ("BYTES", "N", 7, 0),
         ("SUITES", "N", 3, 0), ("EVENTS", "N", 5, 0), ("CLASSES", "N", 5, 0), ("SCSZ", "L", 1, 0),
         ("WHOLE", "C", 40, 0), ("COMPLETE", "L", 1, 0)]
EVENTS = [("PROG_ID", "N", 6, 0), ("SUITE", "C", 4, 0), ("SUITENAME", "C", 40, 0),
          ("EVENT", "C", 40, 0), ("CODE", "C", 9, 0), ("REACH", "C", 6, 0), ("DIRECT", "C", 4, 0),
          ("REPLY", "C", 4, 0), ("NAMED", "N", 3, 0), ("DESCR", "C", 120, 0)]
CLASSES = [("PROG_ID", "N", 6, 0), ("SUITE", "C", 4, 0), ("CLASS", "C", 40, 0), ("CODE", "C", 4, 0),
           ("PROPS", "N", 4, 0), ("ELEMENTS", "N", 4, 0), ("ELEMLIST", "C", 120, 0)]


def write(port, out_dir):
    cat_path, det_path = _paths(port)
    files = json.load(open(cat_path))["files"]
    details = json.load(open(det_path)) if os.path.exists(det_path) else {}
    progs, events, classes = [], [], []
    for pid, (path, e) in enumerate(sorted(files.items()), 1):
        en = e["entry"]
        d = details.get(path, {})
        m = d.get("model")
        suites = m["suites"] if m else []
        progs.append([pid, path.split(":")[-1], path.split(":")[0], path, en.get("type"),
                      en.get("creator"), en.get("kind"), en.get("bytes"), len(suites),
                      sum(len(s["events"]) for s in suites),
                      sum(len(s.get("classes", [])) for s in suites), en.get("dynamic"),
                      " ".join(s["code"] for s in (m or {}).get("whole_suites", [])),
                      bool(m and m.get("complete"))])
        for s in suites:
            for ev in s["events"]:
                events.append([pid, s["code"], s["name"], ev["name"], ev["code"], ev["reach"],
                               (ev.get("direct") or {}).get("type", ""),
                               (ev.get("reply") or {}).get("type", ""),
                               len(ev.get("named", [])), ev.get("desc", "")])
            for cl in s.get("classes", []):
                classes.append([pid, s["code"], cl["name"], cl["code"], len(cl["properties"]),
                                len(cl["elements"]), " ".join(x["class"] for x in cl["elements"])])
    os.makedirs(out_dir, exist_ok=True)
    for name, fields, rows in (("PROGS", PROGS, progs), ("EVENTS", EVENTS, events),
                               ("CLASSES", CLASSES, classes)):
        n = write_dbf(os.path.join(out_dir, name + ".DBF"), fields, rows)
        print(f"{name}.DBF: {n} rows")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("what", choices=["collect", "write"])
    ap.add_argument("out_dir", nargs="?")
    ap.add_argument("--port", type=int, default=int(os.environ.get("APPLEBRIDGE_CTRL_PORT", 9001)))
    a = ap.parse_args()
    if a.what == "collect":
        collect(a.port)
    else:
        if not a.out_dir:
            ap.error("write needs an output folder")
        write(a.port, a.out_dir)
