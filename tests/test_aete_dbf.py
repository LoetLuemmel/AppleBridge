"""aete_dbf.py writes dBASE III tables that FoxPro 2.x for the Mac opens as they are.

The writer is checked against the format itself (header, field descriptors,
records, terminator), and the table builder against the real TCL template
'aete' (fixture): its four whole standard suites must land in PROGS.WHOLE.
First use: dev2019, 2026-12-09, FoxPro 2.5b querying the tables via Do Script.

Run: python3 tests/test_aete_dbf.py
"""
import json
import os
import struct
import sys
import tempfile

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(_ROOT, "host", "tools"))
sys.path.insert(0, os.path.join(_ROOT, "host"))
import aete  # noqa: E402
import aete_dbf as D  # noqa: E402

FIX = os.path.join(_ROOT, "tests", "fixtures")


def _read(path):
    b = open(path, "rb").read()
    ver, yy, mm, dd, n, hlen, rlen = struct.unpack("<BBBBIHH", b[:12])
    fields, off = [], 32
    while b[off] != 0x0D:
        name = b[off:off + 11].split(b"\0")[0].decode()
        fields.append((name, chr(b[off + 11]), b[off + 16], b[off + 17]))
        off += 32
    assert off + 1 == hlen
    rows = [b[hlen + i * rlen: hlen + (i + 1) * rlen] for i in range(n)]
    assert b[hlen + n * rlen:] == b"\x1a"
    return ver, fields, rows, rlen


def test_header_fields_and_records_follow_dbase_iii():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "T.DBF")
        D.write_dbf(p, [("NAME", "C", 5, 0), ("N", "N", 4, 0), ("OK", "L", 1, 0)],
                    [["Rösti", 12, True], ["abcdefgh", None, False]])
        ver, fields, rows, rlen = _read(p)
    assert ver == 0x03 and rlen == 1 + 5 + 4 + 1
    assert fields == [("NAME", "C", 5, 0), ("N", "N", 4, 0), ("OK", "L", 1, 0)]
    assert rows[0] == b" R\x9asti  12T"                # MacRoman ö, number right-aligned
    assert rows[1] == b" abcde    F"                    # cut at the column, empty number blank


def test_line_ends_in_text_become_spaces():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "T.DBF")
        D.write_dbf(p, [("T", "C", 6, 0)], [["a\rb\nc"]])
        assert _read(p)[2][0] == b" a b c "


def test_whole_suites_and_counts_reach_progs():
    buf = open(os.path.join(FIX, "tcl_template.aete"), "rb").read()
    with tempfile.TemporaryDirectory() as d:
        term = os.path.join(d, ".applebridge", "terminology")
        os.makedirs(term)
        D.TERM = term
        entry = {"type": "APPL", "creator": "IPSc", "kind": "aete", "bytes": len(buf), "dynamic": True}
        json.dump({"files": {"MeinMac:MacNetScan": {"size": 1, "mod": 2, "entry": entry}}},
                  open(os.path.join(term, "catalog-1.json"), "w"))
        json.dump({"MeinMac:MacNetScan": {"size": 1, "mod": 2, "kind": "aete",
                                          "model": aete.model(buf, full=True)}},
                  open(os.path.join(term, "details-1.json"), "w"))
        D.write(1, d)
        _, fields, rows, _ = _read(os.path.join(d, "PROGS.DBF"))
    names = [f[0] for f in fields]
    row, pos = rows[0], 1
    vals = {}
    for name, _t, w, _d in fields:
        vals[name] = row[pos:pos + w].decode("mac_roman").strip()
        pos += w
    assert vals["NAME"] == "MacNetScan" and vals["CREATOR"] == "IPSc"
    assert vals["WHOLE"] == "reqd core misc TEXT" and vals["EVENTS"] == "0"
    assert vals["SCSZ"] == "T" and vals["COMPLETE"] == "T" and "PROG_ID" in names


def _rows(path):
    _, fields, rows, _ = _read(path)
    out = []
    for row in rows:
        pos, vals = 1, {}
        for name, _t, w, _d in fields:
            vals[name] = row[pos:pos + w].decode("mac_roman").strip()
            pos += w
        out.append(vals)
    return out


def test_ontology_tables_come_from_the_same_model():
    buf = open(os.path.join(FIX, "think_project_manager.aete"), "rb").read()
    m = aete.model(buf, full=True)
    classes = [c for s in m["suites"] for c in s.get("classes", [])]
    with tempfile.TemporaryDirectory() as d:
        D.TERM = d
        entry = {"type": "APPL", "creator": "KAHL", "kind": "aete", "bytes": len(buf), "dynamic": False}
        json.dump({"files": {"MeinMac:TPM": {"size": 1, "mod": 2, "entry": entry}}},
                  open(os.path.join(d, "catalog-1.json"), "w"))
        json.dump({"MeinMac:TPM": {"size": 1, "mod": 2, "kind": "aete", "model": m}},
                  open(os.path.join(d, "details-1.json"), "w"))
        D.write(1, d)
        props, elems, codes = (_rows(os.path.join(d, n + ".DBF")) for n in ("PROPS", "ELEMS", "CODES"))
    assert len(props) == sum(len(c["properties"]) for c in classes) > 0
    assert len(elems) == sum(len(c["elements"]) for c in classes)
    assert all(p["WRITABLE"] in ("T", "F") for p in props)
    # every event code appears once in CODES, used by this one program
    ev = {e["code"].rstrip() for s in m["suites"] for e in s["events"]}  # a column pads; "KAHL/UI  "
    got = {c["CODE"] for c in codes if c["KIND"] == "event"}
    assert ev == got and all(c["PROGRAMS"] == "1" for c in codes if c["KIND"] == "event")
    # STANDARD (no 'aeut' in the cache): exactly the terms declared in Apple's suites
    std = {c["CODE"] for c in codes if c["KIND"] == "event" and c["STANDARD"] == "T"}
    apple = {e["code"].rstrip() for s in m["suites"] for e in s["events"]
             if s["code"] in D.APPLE_SUITES or e["code"].split("/")[0] in D.APPLE_SUITES}
    assert std == apple and "core/getd" in std and not any(c.startswith("KAHL") for c in std)


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except Exception as e:                       # noqa: BLE001
            failed += 1
            print(f"FAIL {t.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
