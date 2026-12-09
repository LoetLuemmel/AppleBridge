"""host/aete.py's JSON model and the MCP tool `mac_app_terminology` built on it.

The aete article (applebridge/product-planning, 2026-12-08) asks for "step 1 -
discovery": an application describes itself and the agent reads that instead of
guessing codes. The parser existed in guest_explore.py, reachable only from a
shell; these tests pin what the tool now promises an agent:

  - every event has a `code`, a `reach` (which verb builds it) and an `example`
    that mac_send_apple_event's own parser accepts - a template that would be
    rejected is worse than none;
  - the template points at a class the application declares, not at '????';
  - enumerations are kept (they were skipped) and attached to the parameters
    whose type names them.

Real terminology where there is some (THINK Project Manager, SplashDemo); an
enumeration is built by hand, because neither real fixture declares one.

Run: python3 tests/test_aete_model.py   (or via pytest)
"""

import base64
import os
import struct
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(_ROOT, "host"))
sys.path.insert(0, _ROOT)
import aete  # noqa: E402
import aedesc  # noqa: E402
import macbinary  # noqa: E402
from tests.test_rsrc_extract import build_fork  # noqa: E402

FIX = os.path.join(_ROOT, "tests", "fixtures")


def load(name):
    with open(os.path.join(FIX, name + ".aete"), "rb") as fh:
        return fh.read()


def events(m):
    return {e["code"]: e for s in m["suites"] for e in s["events"]}


# ---- a hand-built aete, written the way Rez packs it ----------------------------

class _B:
    def __init__(self):
        self.b = bytearray()

    def _even(self):
        if len(self.b) % 2:
            self.b.append(0)

    def u16(self, v):
        self._even(); self.b += struct.pack(">H", v); return self

    def os(self, code):
        self._even(); self.b += code.encode("mac_roman"); return self

    def ps(self, s):
        e = s.encode("mac_roman"); self.b += bytes([len(e)]) + e; return self

    def end(self):
        """Rez's `align word` closing an array element."""
        self._even(); return self


def enum_aete():
    """One suite: event 'TstS/shap' whose direct parameter is of type 'kShp', an
    enumeration of square/round; no classes."""
    b = _B()
    b.u16(1).u16(0).u16(0).u16(1)                      # version, language, script, 1 suite
    b.ps("Test Suite").ps("for the test").os("TstS").u16(1).u16(1)
    b.u16(1)                                           # 1 event
    b.ps("set shape").ps("").os("TstS").os("shap")
    b.os("null").ps("").u16(0)                         # reply
    b.os("kShp").ps("the shape").u16(0)                # direct: required
    b.u16(1)                                           # 1 named parameter
    b.ps("size").os("SIZE").os("long").ps("").u16(aete.AETE_OPTIONAL)
    b.u16(0).u16(0)                                    # classes, comparisons
    b.u16(1).os("kShp").u16(2)                         # 1 enumeration, 2 values
    b.ps("square").os("squa").ps("four corners").end()   # 13 B: an odd end, a fill byte
    b.ps("round").os("rond").ps("").end()
    return bytes(b.b)


# ---- the model -----------------------------------------------------------------

def test_the_real_terminology_parses_whole():
    for name in ("think_project_manager", "splashdemo"):
        m = aete.model(load(name))
        assert m and m["complete"], name


def test_every_example_is_accepted_by_the_sender():
    """The `example` is what an agent pastes into mac_send_apple_event; if
    aedesc.parse would reject it, the tool hands out a broken call."""
    for name in ("think_project_manager", "splashdemo"):
        for code, e in events(aete.model(load(name))).items():
            if e["example"]:
                aedesc.encode_params(aedesc.parse(e["example"]))   # raises on a bad template


def test_reach_tells_text_from_descriptor():
    ev = events(aete.model(load("splashdemo")))
    assert ev["SplD/smsg"]["reach"] == "aesend"      # text direct object
    assert ev["SplD/abou"]["reach"] == "aesend"      # none
    assert ev["core/clos"]["reach"] == "aedesc"      # an object specifier
    assert events(aete.model(load("think_project_manager")))["KAHL/MAKE"]["reach"] == "aedesc"


def test_the_template_points_at_a_class_the_application_has():
    ev = events(aete.model(load("splashdemo")))
    assert ev["core/clos"]["example"] == \
        "'----':obj{want:type(cwin), form:indx, seld:1, from:null()}"
    assert ev["core/crel"]["example"] == "kocl:type(cwin)"
    assert "type(PDOC)" in events(aete.model(load("think_project_manager")))["KAHL/MAKE"]["example"]


def test_the_plural_class_entry_is_not_listed_as_a_class():
    classes = [c for s in aete.model(load("splashdemo"))["suites"] for c in s.get("classes", [])]
    assert sorted(c["code"] for c in classes) == ["capp", "cwin"]
    win = next(c for c in classes if c["code"] == "cwin")
    assert {p["code"]: p["writable"] for p in win["properties"]} == \
        {"pnam": True, "ctxt": True, "pbnd": True, "pidx": False}


def test_full_false_is_smaller_and_drops_only_detail():
    buf = load("think_project_manager")
    big, small = aete.model(buf, full=True), aete.model(buf, full=False)
    assert set(events(big)) == set(events(small))
    e = events(small)["KAHL/MAKE"]
    assert set(e) == {"name", "code", "reach", "example"}


def test_enumerations_are_kept_and_attached():
    m = aete.model(enum_aete())
    assert m["complete"]
    s = m["suites"][0]
    assert s["enums"] == [{"code": "kShp", "values": [{"code": "squa", "name": "square"},
                                                       {"code": "rond", "name": "round"}]}]
    e = s["events"][0]
    assert e["direct"]["values"] == ["squa", "rond"]
    assert e["example"] == "'----':squa"            # the first allowed value, bare = enumerated
    assert e["reach"] == "aedesc"
    aedesc.encode_params(aedesc.parse(e["example"]))


def test_the_older_forms_still_come_out_of_the_same_walk():
    """guest_explore.py and test_aete_parameters.py read these."""
    suites = aete.parse_aete(enum_aete(), align=False)
    (name, _desc, evs, declared), = suites
    assert (name, declared, evs[0][1], evs[0][2]) == ("Test Suite", 1, "TstS", "shap")
    assert aete.parse_aete_classes(enum_aete()) is None


def test_the_finder_terminology_reads_to_the_end():
    """22,688 bytes off dev2019's Finder Scripting Extension (2026-12-09): the
    first real aete here with enumerators, and the walk stopped inside them -
    an enumerator ends in a Pascal string, and Rez aligns the next one."""
    m = aete.model(load("finder_scripting_extension"))
    assert m["complete"]
    fndr = next(s for s in m["suites"] if s["code"] == "fndr")
    enums = {e["code"]: [v["code"] for v in e["values"]] for e in fndr["enums"]}
    assert enums["vwby"] == ["cflc", "exsi", "smic", "kyal"]
    assert len(enums["gsen"]) == 8
    assert len(fndr["classes"]) == 31
    # 34 events, three of them (open, print, quit) declared in two suites.
    assert sum(len(s["events"]) for s in m["suites"]) == 34 and len(events(m)) == 31


def test_the_finder_template_aims_at_a_window_not_a_suitcase():
    assert "type(cwin)" in events(aete.model(load("finder_scripting_extension")))["core/clos"]["example"]


# ---- the resource fork ----------------------------------------------------------

def test_the_fork_is_read_by_its_map_not_searched():
    """A literal 'aete' inside another resource's bytes must not pass for one."""
    rsrc = build_fork([("CODE", 1, "", b"xxaetexx"), ("aete", 0, "", b"AB"),
                       ("aete", 1, "", b"CDE")])
    assert aete.resource_types(rsrc) == [("CODE", 1), ("aete", 2)]
    assert aete.extract(rsrc, b"aete") == [(0, b"AB"), (1, b"CDE")]
    assert aete.extract(build_fork([("CODE", 1, "", b"aete")]), b"aete") == []
    assert aete.resource_types(b"") == [] and aete.extract(b"", b"aete") == []


# ---- the MCP tool --------------------------------------------------------------

class _Conn:
    """The control port as the host server answers it. `ranges=False` is a daemon
    older than 0.8d71: READFILE/R falls through to ToolServer and fails."""

    def __init__(self, rsrc, ranges=True, procs=""):
        self.rsrc, self.ranges, self.sent, self.procs = rsrc, ranges, [], procs

    def is_connected(self):
        return True

    def _mb(self, rsrc):
        blob = macbinary.encode(b"", rsrc, name="App", type_="APPL", creator="SpDm")
        return 0, base64.b64encode(blob).decode("ascii"), ""

    def send_command(self, command, timeout=30.0):
        if command == "PROCLIST/Q":
            return 0, self.procs, ""               # not counted: not a read of the file
        self.sent.append(command)
        if command.startswith("READFILE/R:"):
            if not self.ranges:
                return -1, "", "READFILE failed"
            off, ln, _path = command[len("READFILE/R:"):].split(":", 2)
            off, ln = int(off), int(ln)
            return self._mb(self.rsrc[off:off + ln])      # clamped, like the daemon
        if command.startswith("READFILE:"):
            return self._mb(self.rsrc)
        raise AssertionError(command)


def _call(rsrc, ranges=True, procs="", gdte=None, path="MeinMac:App", **kw):
    """`gdte`: what the running program answers to Get AETE ([bytes] or None)."""
    from mcp import tools as T
    conn = _Conn(rsrc, ranges, procs)
    get, ask = T.get_connection, T._gdte
    T.get_connection = lambda: conn
    T._gdte = lambda creator: (gdte, "") if gdte else (None, "errAEEventNotHandled")
    try:
        return T.mac_app_terminology(path, **kw), conn
    finally:
        T.get_connection, T._gdte = get, ask


def _big_app():
    """An aete beside half a megabyte of CODE: what the range reader is for."""
    return build_fork([("CODE", 1, "", bytes(500_000)), ("vers", 1, "", b"\x01\x00"),
                       ("aete", 0, "", load("splashdemo"))])


def test_the_tool_reads_the_aete_in_ranges_not_the_whole_file():
    r, conn = _call(_big_app())
    assert r["success"] and r["scriptable"] and r["complete"], r
    assert r["source"] == "READFILE/R"
    assert not any(c.startswith("READFILE:") for c in conn.sent), conn.sent
    assert len(conn.sent) == 4                       # header, map, length, aete
    assert r["bytes_fetched"] < 5_000, r["bytes_fetched"]
    assert r["creator"] == "SpDm"
    assert "CODE(1)" in r["resource_types"]
    # The empty Required Suite is left out of the answer.
    assert [s["code"] for s in r["suites"]] == ["SplD", "SpOM"]


def test_an_older_daemon_falls_back_to_the_whole_file_and_says_so():
    r, conn = _call(_big_app(), ranges=False)
    assert r["success"] and r["complete"], r
    assert conn.sent[-1] == "READFILE:MeinMac:App"
    assert r["source"].startswith("READFILE (whole file")
    assert r["bytes_fetched"] > 500_000
    assert [s["code"] for s in r["suites"]] == ["SplD", "SpOM"]


def test_both_roads_give_the_same_terminology():
    a, _ = _call(_big_app())
    b, _ = _call(_big_app(), ranges=False)
    assert a["suites"] == b["suites"]


def test_the_map_alone_names_every_resource():
    rsrc = _big_app()
    map_off, map_len = (int.from_bytes(rsrc[i:i + 4], "big") for i in (4, 12))
    e = aete.map_entries(rsrc[map_off:map_off + map_len])
    assert sorted(e) == ["CODE", "aete", "vers"]
    assert dict(aete.extract(rsrc, b"aete"))[0] == load("splashdemo")


def test_the_tool_narrows_to_one_suite():
    rsrc = build_fork([("aete", 0, "", load("splashdemo"))])
    r, _ = _call(rsrc, suite="SpOM")
    assert [s["name"] for s in r["suites"]] == ["SplashDemo Objects"]
    r, _ = _call(rsrc, suite="nope")
    assert not r["success"] and "SplashDemo Objects (SpOM)" in r["error"]


def test_no_aete_is_an_answer_not_an_error():
    r, conn = _call(build_fork([("vers", 1, "", b"\x01\x00")]))
    assert len(conn.sent) == 2                       # header and map: nothing to fetch
    assert r["success"] and r["scriptable"] is False
    assert "aevt/oapp" in r["note"]


def test_a_file_without_a_resource_fork_is_not_scriptable():
    r, conn = _call(b"")
    assert r["success"] and r["scriptable"] is False and len(conn.sent) == 1


# ---- the verb, end to end in source ----------------------------------------------

def test_the_range_verb_is_routed_on_both_sides():
    """A verb the host does not route falls through to ToolServer and answers
    STATUS:0 with nothing - the 'reports success, does nothing' class. The host
    must route READFILE/R before that point, the daemon must dispatch it, and
    the prefix must not be swallowed by READFILE's own (it is not: no colon
    after READFILE)."""
    from tests.test_native_verbs import HOST_SRC, _fallthrough_at
    assert 'cmd.startswith("READFILE/R:")' in HOST_SRC[:_fallthrough_at()]
    mac = os.path.join(_ROOT, "mac")
    main_c = open(os.path.join(mac, "src", "main.c"), encoding="mac_roman").read()
    fileio = open(os.path.join(mac, "src", "fileio.c"), encoding="mac_roman").read()
    hdr = open(os.path.join(mac, "include", "applebridge.h"), encoding="mac_roman").read()
    assert '#define PROTO_READRANGE "READFILE/R:"' in hdr
    assert "ReadRangeVerb(conn, request, requestLen)" in main_c
    assert "Boolean ReadRangeVerb(ABConn *conn" in fileio
    assert not "READFILE/R:".startswith("READFILE:")


def test_whole_standard_suites_are_named_not_dropped():
    with open(os.path.join(FIX, "tcl_template.aete"), "rb") as fh:
        rsrc = build_fork([("aete", 0, "", fh.read())])
    r, _ = _call(rsrc)
    assert r["success"] and r["scriptable"] and r["suites"] == []
    assert [s["code"] for s in r["whole_suites"]] == ["reqd", "core", "misc", "TEXT"]
    assert "aeut" in r["whole_suites_note"]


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
