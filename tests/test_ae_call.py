"""mac_ae_call - phase 5 of the aete plan (2026-12-10): any catalogued program's event by its own terms.

Pinned here:
  - an event is found by its name, its code, a generated tool's name, or AppleScript's English for a
    standard code the program declares ("get" for FileMaker 3's "get data"); keywords likewise ("each"
    for count's kocl, which FileMaker calls "class");
  - an ambiguous name is refused with the candidates and nothing is sent - 'open' in two suites must not
    be guessed between; an unknown one lists similar events;
  - a bad argument is refused on the host with the event's arguments, before anything is sent;
  - mac_ae_call and the generated tools send the identical event (one send path).

The model is test_aete_tools.FM (FileMaker 3's shape). Live on dev2019 the same calls answered 4 records
and the two Nudelgericht titles (0.3-0.6 s).

Run: python3 tests/test_ae_call.py
"""
import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT, os.path.join(ROOT, "host")]
import aedesc  # noqa: E402
import aete_tools as A  # noqa: E402
from test_aete_tools import FM, LAYOUT, prog  # noqa: E402
from mcp import tools as T  # noqa: E402

FM2 = copy.deepcopy(FM)
FM2["suites"][0]["events"].append(
    {"name": "get data", "code": "core/getd", "desc": "Get the data of an object",
     "direct": {"type": "obj ", "optional": False, "desc": ""}, "reply": {"type": "****", "desc": ""}, "named": []})
FM2["suites"].append({"code": "FMPR", "name": "FileMaker", "classes": [], "enums": [], "events": [
    {"name": "open", "code": "aevt/odoc", "desc": "", "direct": {"type": "obj ", "optional": False, "desc": ""},
     "reply": None, "named": []},
    {"name": "open", "code": "FMPR/open", "desc": "", "direct": {"type": "obj ", "optional": False, "desc": ""},
     "reply": None, "named": []}]})


def program():
    return dict(prog(), model=FM2)


def call(*a, **k):
    sent = []

    def fake_send(creator, cls, eid, parameters=None, expect_reply=True, wait_seconds=None, **_):
        sent.append((creator, f"{cls}/{eid}", parameters, wait_seconds))
        return {"success": True, "event": f"{cls}/{eid}", "reply": "4"}
    keep = (T._registry, T.mac_send_apple_event, T._live_program)
    T._registry = lambda port=None: [program()]
    T.mac_send_apple_event = fake_send
    T._live_program = LIVE.get
    try:
        return T.mac_ae_call(*a, **k), sent
    finally:
        T._registry, T.mac_send_apple_event, T._live_program = keep


class _Live:
    """Stands in for _live_program: what the running program answers to Get AETE, or why it was not asked."""
    model = None

    def get(self, creator, name=None, refresh=False):
        if self.model is None:
            return None, "it is not running"
        return {"path": None, "name": name, "creator": creator, "type": "APPL", "model": self.model}, ""


LIVE = _Live()
FINDER_LIVE = {"suites": [{"code": "core", "name": "Standard Suite", "classes": [
    {"name": "window", "code": "cwin", "properties": [], "elements": []}], "enums": [], "events": [
    {"name": "count", "code": "core/cnte", "desc": "", "direct": {"type": "obj ", "optional": False, "desc": ""},
     "reply": {"type": "long", "desc": ""},
     "named": [{"keyword": "kocl", "name": "each", "type": "type", "optional": False, "desc": ""}]}]}],
    "whole_suites": [], "complete": True, "align": False}


def test_count_by_name_with_applescripts_each():
    r, sent = call("FMP3", "count", {"direct": LAYOUT, "each": "record"})
    assert r["success"] and r["term"] == "count" and len(sent) == 1, r
    creator, code, params, wait = sent[0]
    assert (creator, code, wait) == ("FMP3", "core/cnte", 30.0) and params.endswith("kocl:type(crow)")
    aedesc.encode_params(aedesc.parse(params))


def test_get_finds_the_programs_get_data():
    r, sent = call("FMP3", "get", {"direct": {"class": "cell", "name": "Rezepttitel",
                                              "of": {"class": "record", "index": 1, "of": LAYOUT}}})
    assert r["success"] and sent[0][1] == "core/getd" and r["term"] == "get data", r


def test_by_code_with_an_enum_by_name_and_no_reply_waits_briefly():
    r, sent = call("FMP3", "core/clos", {"direct": LAYOUT, "saving": "no"})
    assert r["success"] and sent[0][1] == "core/clos" and "savo:no" in sent[0][2] and sent[0][3] == 5.0


def test_an_ambiguous_name_is_refused_with_candidates_and_nothing_sent():
    r, sent = call("FMP3", "open", {"direct": "x"})
    assert not r["success"] and sent == [] and "ambiguous" in r["error"]
    assert {c["code"] for c in r["candidates"]} == {"aevt/odoc", "FMPR/open"}
    r, sent = call("FMP3", "FMPR/open", {"direct": LAYOUT})
    assert r["success"] and sent[0][1] == "FMPR/open"


def test_an_unknown_event_lists_similar_ones_and_sends_nothing():
    r, sent = call("FMP3", "script")
    assert not r["success"] and sent == [] and "not in its vocabulary" in r["error"]
    assert [c["code"] for c in r["similar"]] == ["misc/dosc"] and r["events"]


def test_a_bad_argument_is_refused_on_the_host_with_the_arguments():
    for args, word in (({"each": "record"}, "missing"), ({"direct": LAYOUT, "each": "row"}, "unknown class"),
                       ({"direct": LAYOUT, "each": "record", "colour": 1}, "unknown argument")):
        r, sent = call("FMP3", "count", args)
        assert not r["success"] and sent == [] and word in r["error"], (args, r)
        assert set(r["arguments"]) == {"direct", "class"} and r["arguments"]["direct"]["required"]


def test_an_event_the_file_lacks_is_looked_up_in_the_running_program():
    # the registry's FileMaker stands in for the Finder's FILE (13 events, no windows); the running one has count
    r, sent = call("FMP3", "zaubern")
    assert not r["success"] and "not running" in r["error"] and sent == []
    LIVE.model = copy.deepcopy(FINDER_LIVE)
    LIVE.model["suites"][0]["events"][0]["name"] = "zaubern"
    try:
        r, sent = call("FMP3", "zaubern", {"direct": "null()", "each": "window"})
    finally:
        LIVE.model = None
    assert r["success"] and sent[0][1] == "core/cnte" and "live Get AETE" in r["vocabulary"], r
    assert sent[0][2].endswith("kocl:type(cwin)")


def test_the_registry_vocabulary_is_named_in_the_reply():
    r, _ = call("FMP3", "count", {"direct": LAYOUT, "each": "record"})
    assert r["vocabulary"].startswith("registry")

def test_event_spec_resolves_name_code_tool_name_and_standard_term_and_nothing_looser():
    pg = program()
    assert A.event_spec(pg, "count")[0]["code"] == "core/cnte"
    assert A.event_spec(pg, "COUNT")[0]["code"] == "core/cnte"
    assert A.event_spec(pg, "core/clos")[0]["event"] == "close"
    assert A.event_spec(pg, "filemaker_do_script")[0]["code"] == "misc/dosc"
    assert A.event_spec(pg, "get")[0]["code"] == "core/getd"           # AppleScript's word for "get data"
    spec, cands = A.event_spec(pg, "open")
    assert spec is None and len(cands) == 2
    assert A.event_spec(pg, "script") == (None, [])                       # a tail of "do script" is no match
    assert A.event_spec(prog(), "get") == (None, [])                      # a standard term the program lacks


def test_normalize_args_by_name_keyword_and_applescript_word():
    sp = A.event_spec(program(), "count")[0]
    assert A.normalize_args(sp, {"direct object": 1, "each": 2}) == {"direct": 1, "class": 2}
    assert A.normalize_args(sp, {"----": 1, "kocl": 2}) == {"direct": 1, "class": 2}
    assert A.normalize_args(sp, {"colour": 3}) == {"colour": 3}           # left for `parameters` to refuse


def test_similar_events_share_a_word():
    assert [s["code"] for s in A.similar_events(program(), "script")] == ["misc/dosc"]
    assert A.similar_events(program(), "zaubern") == []

def test_dry_run_builds_without_sending():
    r, sent = call("FMP3", "count", {"direct": LAYOUT, "each": "record"}, dry_run=True)
    assert r["success"] and sent == [] and r["parameters"].endswith("kocl:type(crow)") and r["code"] == "core/cnte"


def test_the_generated_tool_sends_the_identical_event():
    _r, via_call = call("FMP3", "count", {"direct": LAYOUT, "class": "record"})
    sp = next(s for s in A.tool_specs(program()) if s["name"] == "filemaker_count")
    sent = []
    keep = T.mac_send_apple_event
    T.mac_send_apple_event = lambda c, cl, e, parameters=None, wait_seconds=None, **_: (
        sent.append((c, f"{cl}/{e}", parameters, wait_seconds)) or {"success": True})
    try:
        T._send_spec(sp, FM2, {"direct": LAYOUT, "class": "record"})
    finally:
        T.mac_send_apple_event = keep
    assert sent == via_call



TOAST = {"suites": [{"code": "CDr3", "name": "Toast Suite", "events": [
    {"name": "compare", "code": "CDr3/CmpF", "desc": "", "direct": None, "reply": {"type": "bool", "desc": ""},
     "named": [{"keyword": "Cmpo", "name": "original", "type": "alis", "optional": False, "desc": ""},
               {"keyword": "Cmpc", "name": "copy", "type": "alis", "optional": False, "desc": ""}]},
    {"name": "set", "code": "core/setd", "desc": "", "reply": None,
     "direct": {"type": "obj ", "optional": False, "desc": ""},
     "named": [{"keyword": "data", "name": "to", "type": "****", "optional": False, "desc": ""}]}],
    "classes": [{"name": "application", "code": "capp", "elements": [], "properties": [
        {"name": "user interaction", "code": "AUia", "type": "AUia", "writable": True}]}],
    "enums": [{"code": "AUia", "values": [{"code": "AUi1", "name": "allowed"},
                                          {"code": "AUi2", "name": "not allowed"}]}]}],
    "whole_suites": [], "complete": True}


def _toast(name, path):
    return {"path": path, "name": name, "creator": "CDr3", "type": "APPL", "model": TOAST, "copies": 1}


def test_a_file_argument_is_a_path_the_guest_resolves():
    sp, _ = A.event_spec(_toast("Toast Deluxe 4.1.3", "MeinMac:Toast"), "compare")
    p = A.parameters(sp, {"original": "MeinMac:TD Original", "copy": "MeinMac:A Folder:TD Copy"}, TOAST)
    assert p == 'Cmpo:file("MeinMac:TD Original"), Cmpc:file("MeinMac:A Folder:TD Copy")', p
    aedesc.encode_params(aedesc.parse(p))
    # notation still passes as written
    p = A.parameters(sp, {"original": 'alias("MeinMac:X")', "copy": "MeinMac:Y"}, TOAST)
    assert p.startswith('Cmpo:alias("MeinMac:X")'), p


def test_set_takes_the_propertys_own_enumeration():
    # Toast 4.1.3, dev2019 2026-12-10: "not allowed" went out as TEXT; the property is an enumeration
    sp, _ = A.event_spec(_toast("Toast Deluxe 4.1.3", "MeinMac:Toast"), "set")
    p = A.parameters(sp, A.normalize_args(sp, {"direct": {"property": "user interaction"}, "to": "not allowed"}),
                     TOAST)
    assert p.endswith("data:AUi2"), p
    try:
        A.parameters(sp, A.normalize_args(sp, {"direct": {"property": "user interaction"}, "data": "gelegentlich"}),
                     TOAST)
    except ValueError as e:
        assert "declared values" in str(e)
    else:
        raise AssertionError("an undeclared value was accepted")


def test_the_required_events_work_undeclared_and_open_takes_paths():
    # Netscape 3.04's aete lists no quit; it quit at once when sent one (2026-12-10)
    ns = _toast("Netscape", "MeinMac:Netscape")
    sp, _ = A.event_spec(ns, "quit")
    assert sp["code"] == "aevt/quit" and sp["send"]["creator"] == "CDr3"
    sp, _ = A.event_spec(ns, "aevt/odoc")
    p = A.parameters(sp, {"direct": ["MeinMac:a", "MeinMac:b"]}, TOAST)
    assert p == "'----':[file(\"MeinMac:a\"), file(\"MeinMac:b\")]", p
    assert A.event_spec(ns, "zaubern") == (None, [])


def test_versions_sharing_a_creator_are_told_apart_by_the_running_one():
    old, new = _toast("Toast CD-ROM Pro 3.0.3", "MeinMac:T3"), _toast("Toast Deluxe 4.1.3", "MeinMac:T4")
    keep = (T._registry, T._proclist, T.get_connection, T.mac_send_apple_event)
    sent = []
    T._registry = lambda port=None: [old, new]
    T.get_connection = lambda: None
    T.mac_send_apple_event = lambda *a, **k: sent.append(a) or {"success": True, "reply": "true"}
    try:
        T._proclist = lambda conn: [("Finder", "FNDR", "MACS", False), ("Toast Deluxe 4.1.3", "APPL", "CDr3", True)]
        r = T.mac_ae_call("CDr3", "compare", {"original": "MeinMac:a", "copy": "MeinMac:b"})
        assert r["success"] and r["program"] == "Toast Deluxe 4.1.3", r
        T._proclist = lambda conn: []
        r = T.mac_ae_call("CDr3", "compare", {"original": "MeinMac:a", "copy": "MeinMac:b"})
        assert not r["success"] and "by path" in r["error"] and "MeinMac:T3" in " ".join(r["candidates"]), r
    finally:
        T._registry, T._proclist, T.get_connection, T.mac_send_apple_event = keep



def test_one_event_in_two_suites_is_not_ambiguous():
    # the running Finder lists aevt/odoc in the Required AND the Standard Suite (mbp2013, 2026-12-10)
    m = copy.deepcopy(TOAST)
    m["suites"].append({"code": "core", "name": "Standard Suite", "classes": [], "enums": [], "events": [
        {"name": "open", "code": "aevt/odoc", "desc": "", "reply": None,
         "direct": {"type": "alis", "optional": False, "desc": ""}, "named": []}]})
    m["suites"].append({"code": "reqd", "name": "Required Suite", "classes": [], "enums": [], "events": [
        {"name": "open", "code": "aevt/odoc", "desc": "", "reply": None,
         "direct": {"type": "alis", "optional": False, "desc": ""}, "named": []}]})
    sp, cands = A.event_spec(dict(_toast("Finder", "MeinMac:Finder"), model=m), "open")
    assert sp is not None and sp["code"] == "aevt/odoc" and len(cands) == 2
    # the fuller entry is the Standard Suite's, whose direct object is 'obj ': a path still becomes a file
    m["suites"][-2]["events"][0]["direct"]["type"] = "obj "
    m["suites"][-2]["events"][0]["named"] = [{"keyword": "usin", "name": "using", "type": "obj ",
                                              "optional": True, "desc": ""}]
    sp, _ = A.event_spec(dict(_toast("Finder", "MeinMac:Finder"), model=m), "open")
    p = A.parameters(sp, {"direct": "MeinMac:AppleBridge:"}, m)
    assert p == "'----':file(\"MeinMac:AppleBridge:\")", p
    aedesc.encode_params(aedesc.parse(p))


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except (AssertionError, ValueError, KeyError) as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e!r}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
