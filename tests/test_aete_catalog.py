"""Step 3 of the aete plan: the catalog, Get AETE for programs with 'scsz', and
System 7's compressed resources.

Three findings from dev2019 (2026-12-09) are pinned here:
  - the Finder's FILE holds a 1,828-byte 'aete' without classes, the RUNNING
    Finder answers Get AETE with 22,688 bytes and 31 classes - a program that
    carries 'scsz' must be asked, not read;
  - nine of Apple's scripting additions keep their 'aete' COMPRESSED (A8 9F 65 72),
    which the Resource Manager hides and a ranged reader does not;
  - one system extension (CFM-68K Runtime Enabler) cannot be opened at all, and
    that must not stop a catalog of everything else.

Run: python3 tests/test_aete_catalog.py   (or via pytest)
"""

import os
import sys
import tempfile

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(_ROOT, "host"))
sys.path.insert(0, _ROOT)
import aete  # noqa: E402
import aete_registry as R  # noqa: E402
import rsrc_dcmp  # noqa: E402
from tests.test_rsrc_extract import build_fork  # noqa: E402
from tests.test_aete_model import _call, _Conn, load  # noqa: E402

FIX = os.path.join(_ROOT, "tests", "fixtures")


def _raw(name):
    with open(os.path.join(FIX, name), "rb") as fh:
        return fh.read()


# ---- compressed resources ----------------------------------------------------------

def test_a_compressed_aete_is_expanded_to_its_declared_length():
    raw = _raw("display_dialog_compressed.aete")
    assert rsrc_dcmp.is_compressed(raw)
    out = rsrc_dcmp.decompress(raw)
    assert len(out) == 710                               # what the header declares
    m = aete.model(out)
    assert m["complete"]
    assert [e["name"] for s in m["suites"] for e in s["events"]] == ["display dialog"]


def test_a_damaged_compressed_resource_raises_instead_of_passing_as_short():
    raw = bytearray(_raw("display_dialog_compressed.aete"))
    raw[10:12] = b"\xff\xff"                              # declared length now wrong
    try:
        rsrc_dcmp.decompress(bytes(raw))
    except rsrc_dcmp.DecompressError:
        return
    raise AssertionError("a wrong length passed")


def test_an_aete_that_declares_nothing_is_complete_not_unparsed():
    # Acrobat Reader 3.01 / DropStuff 5.5 (dev2019): one Required Suite, no events.
    b = (b"\x01\x00\x00\x00\x00\x00\x00\x01" + b"\x0eRequired Suite"
         + b"\x02ab" + b"reqd" + bytes(12))
    m = aete.model(b)
    assert m is not None and m["complete"] and m["suites"][0]["code"] == "reqd"
    assert R.summary(b)["events"] == 0
    shifted = b[:26] + b"\x00" + b[26:]                  # one byte off: not "empty"
    assert aete.model(shifted) is None


def test_expand_leaves_plain_data_alone_and_undecodable_data_visible():
    plain = load("splashdemo")
    assert R.expand(plain) is plain
    broken = rsrc_dcmp.SIGNATURE + b"\x00\x12\x09\x01" + bytes(10)   # type 9: refused
    assert R.expand(broken) == broken


def test_the_ranged_reader_hands_over_the_expanded_bytes():
    rsrc = build_fork([("aete", 0, "", _raw("display_dialog_compressed.aete"))])
    conn = _Conn(rsrc)
    got = R.read_resource(lambda c, t: conn.send_command(c, t), "MeinMac:X", b"aete")
    assert len(got[1][0][1]) == 710


# ---- the 'scsz' rule ---------------------------------------------------------------

FINDER = "Finder\tFNDR\tMACS\t0\t8192\t1\t1\t1\t0\n"


def _finder_file():
    """The Finder's file as dev2019 has it: a small 'aete' plus 'scsz'."""
    return build_fork([("aete", 0, "", load("splashdemo")), ("scsz", 0, "", bytes(18))])


def _with_creator(rsrc, creator):
    from tests import test_aete_model as M
    orig = M._Conn._mb

    def mb(self, r):
        import base64
        import macbinary
        blob = macbinary.encode(b"", r, name="App", type_="FNDR", creator=creator)
        return 0, base64.b64encode(blob).decode("ascii"), ""
    M._Conn._mb = mb
    return orig


def test_a_running_program_with_scsz_is_asked_not_read():
    from tests import test_aete_model as M
    orig = _with_creator(None, "MACS")
    try:
        r, _ = _call(_finder_file(), procs=FINDER,
                     gdte=[load("finder_scripting_extension")])
    finally:
        M._Conn._mb = orig
    assert r["success"] and r["source"].startswith("Get AETE"), r
    assert r["file_differs"] is True
    assert sum(len(s.get("classes", [])) for s in r["suites"]) == 31


def test_a_program_with_scsz_that_is_not_running_comes_with_a_warning():
    from tests import test_aete_model as M
    orig = _with_creator(None, "MACS")
    try:
        r, _ = _call(_finder_file(), procs="")
    finally:
        M._Conn._mb = orig
    assert r["success"] and "scsz" in r["warning"]
    assert r["source"] == "READFILE/R"


def test_dynamic_never_reads_the_file_even_when_the_program_runs():
    from tests import test_aete_model as M
    orig = _with_creator(None, "MACS")
    try:
        r, _ = _call(_finder_file(), procs=FINDER, dynamic="never",
                     gdte=[load("finder_scripting_extension")])
    finally:
        M._Conn._mb = orig
    assert r["source"] == "READFILE/R"


def test_a_creator_alone_asks_the_running_program():
    r, conn = _call(b"", procs=FINDER, gdte=[load("finder_scripting_extension")],
                    path=None, creator="MACS")
    assert r["success"] and r["source"] == "Get AETE (ascr/gdte) from the running Finder"
    assert conn.sent == []                                 # no file was read


def test_a_creator_that_is_neither_running_nor_catalogued_is_refused():
    from mcp import tools as T
    keep = T._catalog_path
    T._catalog_path = lambda: os.path.join(tempfile.mkdtemp(), "none.json")
    try:
        r, _ = _call(b"", procs="", path=None, creator="ZZZZ")
    finally:
        T._catalog_path = keep
    assert not r["success"] and "mac_app_catalog" in r["error"]


def test_no_aete_but_an_aeut_shows_the_standard_terminology():
    r, _ = _call(build_fork([("aeut", 0, "", load("splashdemo"))]))
    assert r["success"] and r["kind"] == "aeut" and "STANDARD" in r["note"]


# ---- the catalog ---------------------------------------------------------------------

class _Guest:
    """LISTDIR + READFILE/R over a small invented volume."""

    def __init__(self):
        self.files = {
            "V:Apps:Splash": ("APPL", "SpDm", build_fork([("aete", 0, "", load("splashdemo"))])),
            "V:Apps:Paint": ("APPL", "PNTG", build_fork([("ICN#", 128, "", bytes(256))])),
            "V:Apps:Readme": ("TEXT", "ttxt", b""),
            "V:System:Display Dialog": ("osax", "ascr", build_fork(
                [("aete", 0, "", _raw("display_dialog_compressed.aete"))])),
            "V:System:Locked": ("INIT", "cfm8", None),          # cannot be opened
        }
        self.dirs = {"V:": ["Apps", "System", "Trash"], "V:Apps:": [], "V:System:": [],
                     "V:Trash:": []}
        self.reads = 0

    def send(self, cmd, timeout):
        import base64
        import macbinary
        if cmd.startswith("LISTDIR:"):
            d = cmd[len("LISTDIR:"):]
            rows = [f"{n}\tfldr\t\t0\t0" for n in self.dirs.get(d, [])]
            rows += [f"{p[len(d):]}\t{t}\t{c}\t{len(f or b'')}\t7"
                     for p, (t, c, f) in self.files.items()
                     if p.startswith(d) and ":" not in p[len(d):]]
            return 0, "\n".join(rows), ""
        if cmd.startswith("READFILE/R:"):
            off, ln, path = cmd[len("READFILE/R:"):].split(":", 2)
            t, c, fork = self.files[path]
            if fork is None:
                return -1, "", "READFILE failed"
            self.reads += 1
            blob = macbinary.encode(b"", fork[int(off):int(off) + int(ln)], name="x",
                                    type_=t, creator=c)
            return 0, base64.b64encode(blob).decode("ascii"), ""
        if cmd == "PROCLIST/Q":
            return 0, "", ""
        raise AssertionError(cmd)


def test_the_catalog_finds_every_scriptable_program_and_survives_a_locked_one():
    g = _Guest()
    cache = os.path.join(tempfile.mkdtemp(), "cat.json")
    r = R.catalog(g.send, ["V:"], cache_path=cache)
    e = r["entries"]
    assert set(e) == {"V:Apps:Splash", "V:Apps:Paint", "V:System:Display Dialog",
                      "V:System:Locked"}                    # TEXT is no candidate
    assert e["V:Apps:Splash"]["kind"] == "aete" and e["V:Apps:Splash"]["classes"] == 2
    assert e["V:Apps:Paint"]["kind"] == "none"
    assert e["V:System:Display Dialog"]["events"] == 1      # compressed, expanded
    assert e["V:System:Locked"]["kind"] == "unreadable"
    assert r["folders_listed"] == 3                         # V:, Apps, System - not Trash


def test_a_second_run_reads_nothing_that_has_not_changed():
    g = _Guest()
    cache = os.path.join(tempfile.mkdtemp(), "cat.json")
    R.catalog(g.send, ["V:"], cache_path=cache)
    first = g.reads
    r = R.catalog(g.send, ["V:"], cache_path=cache)
    assert g.reads == first and r["files_read"] == 0 and r["files_reused"] == 4
    r = R.catalog(g.send, ["V:"], cache_path=cache, refresh=True)
    assert r["files_read"] == 4


def test_a_refresh_of_one_root_keeps_the_others_and_forgets_deleted_files():
    import json
    g = _Guest()
    cache = os.path.join(tempfile.mkdtemp(), "cat.json")
    R.catalog(g.send, ["V:"], cache_path=cache)
    with open(cache) as fh:
        data = json.load(fh)
    data["files"]["W:Other:App"] = {"size": 1, "mod": 1, "entry": {"kind": "aete"}}
    with open(cache, "w") as fh:
        json.dump(data, fh)
    del g.files["V:Apps:Paint"]
    R.catalog(g.send, ["V:"], cache_path=cache, refresh=True)
    with open(cache) as fh:
        files = json.load(fh)["files"]
    assert "W:Other:App" in files and "V:Apps:Paint" not in files


def test_the_walk_stops_where_it_was_told_and_says_so():
    g = _Guest()
    files, listed, cut = R.walk(g.send, "V:", max_folders=1)
    assert cut and listed == 1


def test_running_reads_proclist():
    send = lambda c, t: (0, FINDER + "ToolServer\tAPPL\tMPSX\t0\t1\t1\t1\t1\t1\n", "")
    assert R.running(send) == {"MACS": "Finder", "MPSX": "ToolServer"}
    assert R.parse_listdir("a\tAPPL\tX\t1\t2\nbad\n") == [("a", "APPL", "X", 1, 2)]


def test_the_catalog_refuses_a_daemon_without_ranges():
    from mcp import tools as T
    assert T._version_key("0.8d71") >= (0, 8, 71) > T._version_key("0.8d70")
    assert T._version_key("1.0") > T._version_key("0.8d71")


def test_a_suite_listed_without_terms_means_the_whole_standard_suite():
    # Visual Architect's template 'aete' in every TCL 2.0 program (MacNetScan MT,
    # Mac-59 1.1, dev2019): four standard suites, no terms of their own. Inside
    # Macintosh: IAC ch. 8 - "all of this suite, terms from 'aeut'", not "nothing";
    # Mac-59 answered count windows -> 3 over Apple Events (2026-12-09).
    b = _raw("tcl_template.aete")
    m = aete.model(b)
    assert m["complete"]
    assert [s["code"] for s in m["whole_suites"]] == ["reqd", "core", "misc", "TEXT"]
    s = R.summary(b)
    assert s["events"] == 0 and s["suites"] == []
    assert s["whole_suites"] == ["reqd", "core", "misc", "TEXT"]


def test_a_suite_with_terms_is_not_a_whole_suite():
    m = aete.model(load("splashdemo"))
    named = {s["code"] for s in m["suites"] if s["events"] or s.get("classes")}
    assert not named & {s["code"] for s in m["whole_suites"]}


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
