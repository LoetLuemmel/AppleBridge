"""host/aete_graph.py - the knowledge graph across programs (aete phase 6, 2026-12-10).

Pinned here, each from something measured on dev2019:
  - a concept is a CODE; names are local: FileMaker 3's "layout" is the 'ctbl' a spreadsheet calls "table";
  - path() returns the object reference a caller of mac_ae_call needs (FileMaker: document > database >
    layout > cell answered "Spaghetti Bolognese" live), elements inherited through 'c@#^' included;
  - handoffs() puts a reader into a writer first and drops '****' matches with neither role - FileMaker's
    do menu "matched" Word's save ... in before roles existed;
  - a running program's live vocabulary replaces its file's in the registry (the Finder: 13 events and no
    classes in the file, 31 classes live).

Run: python3 tests/test_aete_graph.py
"""
import copy
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "host")]
import aete_graph as G  # noqa: E402
import aete_tools as A  # noqa: E402
from test_aete_tools import FM, prog  # noqa: E402

ALL = ["indx", "name", "test"]


def ev(name, code, direct=None, reply=None, named=()):
    return {"name": name, "code": code, "desc": "",
            "direct": {"type": direct, "optional": False, "desc": ""} if direct else None,
            "reply": {"type": reply, "desc": ""} if reply else None,
            "named": [{"keyword": k, "name": n, "type": t, "optional": True, "desc": ""} for k, n, t in named]}


def cls(name, code, elements=(), inherits=None):
    props = [{"name": "<Inheritance>", "code": "c@#^", "type": inherits, "writable": False}] if inherits else []
    return {"name": name, "code": code, "properties": props, "elements": [{"class": c, "forms": ALL} for c in elements]}


FMP = {"suites": [{"code": "core", "name": "Core", "enums": [], "classes": [
    cls("application", "capp", ["docu"]), cls("document", "docu", ["cDB "]), cls("database", "cDB ", ["ctbl"]),
    cls("layout", "ctbl", ["crow", "ccel"]), cls("record", "crow", ["ccel"]), cls("cell", "ccel")], "events": [
    ev("get data", "core/getd", "obj ", "****"), ev("do menu", "misc/menu", "TEXT", "****"),
    ev("set data", "core/setd", "obj ", None, [("data", "to", "****")]),
    ev("count", "core/cnte", "obj ", "long", [("kocl", "class", "type")])]}], "whole_suites": [], "complete": True}

SHEET = {"suites": [{"code": "core", "name": "Core", "enums": [], "classes": [
    cls("application", "capp", ["cwin"]), cls("item", "cobj", ["ctbl"]), cls("window", "cwin", inherits="cobj"),
    cls("table", "ctbl", ["crow"]), cls("row", "crow")], "events": [
    ev("get", "core/getd", "obj ", "****"), ev("save", "core/save", "obj ", None, [("kfil", "in", "alis")]),
    ev("set", "core/setd", "obj ", None, [("data", "to", "****")]),
    ev("open", "aevt/odoc", "alis"), ev("export", "XCEL/expo", "obj ", "alis"),
    ev("login", "XCEL/logn", "obj ", None, [("pass", "with password", "TEXT")])]}], "whole_suites": [], "complete": True}


def fm():
    return dict(prog(), model=FMP)


def sheet():
    return {"path": "MeinMac:Sheet", "name": "Sheet", "creator": "SHT1", "type": "APPL", "model": SHEET}


def test_path_is_a_reference_a_call_can_take():
    r = G.path(fm(), "cell")
    assert [s["class"] for s in r["steps"]] == ["document", "database", "layout", "cell"]
    assert r["reference"] == {"class": "cell", "index": 1, "of": {"class": "layout", "index": 1, "of": {
        "class": "database", "index": 1, "of": {"class": "document", "index": 1}}}}
    assert r["alternatives"] == 0 and G.path(fm(), "application")["reference"] == "null()"


def test_path_counts_alternatives_and_follows_inheritance():
    r = G.path(fm(), "record")
    assert [s["code"] for s in r["steps"]] == ["docu", "cDB ", "ctbl", "crow"]
    # a window inherits from item, which contains tables: the window's own elements list none
    assert [s["class"] for s in G.path(sheet(), "row")["steps"]] == ["window", "table", "row"]


def test_path_refuses_what_the_model_cannot_reach():
    try:
        G.path(dict(prog(), model=FM), "application")
        raised = False
    except ValueError:
        raised = True
    assert raised                                           # FM declares no application and contains none
    try:
        G.path(fm(), "spreadsheet")
        raise AssertionError("an unknown class must not be guessed")
    except ValueError as e:
        assert "unknown class" in str(e)


def test_a_concept_is_its_code_with_local_names():
    rows = G.concept([fm(), sheet()], "layout")
    assert [r["code"] for r in rows] == ["ctbl"] and rows[0]["names"] == {"layout": 1, "table": 1}
    by = {d["creator"]: d for d in rows[0]["declared_by"]}
    assert by["FMP3"]["reach"] == "document > database > layout" and by["SHT1"]["contains"] == ["row"]
    assert by["SHT1"]["contained_in"] == ["item", "window"]      # a window is an item: inherited elements count


def test_handoffs_put_a_reader_into_a_writer_first_and_drop_roleless_matches():
    h = G.handoffs([fm(), sheet()], "FMP3", "SHT1")
    first = h["handoffs"][0]
    assert first["from"]["event"] == "get data" and first["to"]["argument"] in ("in", "to", "direct"), first
    pairs = {(r["from"]["event"], r["to"]["event"], r["to"]["argument"]) for r in h["handoffs"]}
    assert ("get data", "set", "to") in pairs                 # '****' both sides, reader into writer
    assert not any(f == "do menu" and a == "with password" for f, _t, a in pairs)
    assert ("count", "login", "with password") not in pairs    # long is not TEXT
    assert h["by_confidence"]["declared"] == 0


def test_a_declared_match_is_marked_declared():
    h = G.handoffs([fm(), sheet()], "SHT1", "SHT1")
    r = next(r for r in h["handoffs"] if r["from"]["event"] == "export" and r["to"]["event"] == "open")
    assert r["confidence"] == "declared" and r["type"] == "alis"


def test_a_running_programs_vocabulary_replaces_its_files():
    term = tempfile.mkdtemp()
    progs = [dict(prog(), model=copy.deepcopy(FM))]
    assert G.concept(A._with_live(progs, 9999, term), "ctbl")[0]["names"] == {"layout": 1}
    A.save_live(9999, "FMP3", "FileMaker live", FMP, term=term)
    A.save_live(9999, "MACS", "Finder", SHEET, term=term)
    merged = A._with_live([dict(prog(), model=copy.deepcopy(FM))], 9999, term)
    assert merged[0]["model"] is not FM and merged[0]["live"]
    finder = next(p for p in merged if p["creator"] == "MACS")
    assert finder["path"] == "live:MACS" and os.path.exists(A.live_path(9999, term))


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except (AssertionError, ValueError, KeyError, StopIteration) as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e!r}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
