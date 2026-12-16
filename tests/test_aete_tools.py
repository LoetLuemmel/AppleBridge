"""host/aete_tools.py: the registry as questions, and a program's events as generated tools.

The model below has the shape aete.model() produces, cut down from FileMaker Pro 3.0's terminology
(dev2019, 2026-12-09), so the tests need neither a guest nor the local cache."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "host"))
import aedesc  # noqa: E402
import aete_tools as A  # noqa: E402

FM = {"suites": [
    {"code": "****", "name": "Core", "events": [
        {"name": "count", "code": "core/cnte", "desc": "Return the number of elements",
         "direct": {"type": "obj ", "optional": False, "desc": "the container"},
         "reply": {"type": "long", "desc": ""},
         "named": [{"keyword": "kocl", "name": "class", "type": "type", "optional": False, "desc": "of what"}]},
        {"name": "close", "code": "core/clos", "desc": "Close an object",
         "direct": {"type": "obj ", "optional": False, "desc": ""}, "reply": None,
         "named": [{"keyword": "savo", "name": "saving", "type": "savo", "optional": True, "desc": "",
                    "values": ["yes ", "no  ", "ask "]}]},
        {"name": "do script", "code": "misc/dosc", "desc": "Run a FileMaker script",
         "direct": {"type": "TEXT", "optional": False, "desc": ""}, "reply": None, "named": []}],
     "classes": [
        {"name": "database", "code": "cDB ", "properties": [], "elements": [{"class": "ctbl", "forms": ["indx"]}]},
        {"name": "layout", "code": "ctbl", "properties": [{"name": "name", "code": "pnam", "type": "TEXT",
                                                             "writable": False}],
         "elements": [{"class": "crow", "forms": ["indx", "ID  "]}]},
        {"name": "record", "code": "crow", "properties": [], "elements": [{"class": "ccel", "forms": ["name"]}]},
        {"name": "cell", "code": "ccel", "properties": [], "elements": []}],
     "enums": [{"code": "savo", "values": [{"code": "yes ", "name": "yes"}, {"code": "no  ", "name": "no"},
                                           {"code": "ask ", "name": "ask"}]}]}],
    "whole_suites": [], "complete": True, "align": False}


def prog(name="FileMaker Pro 3.0 45127017", path="MeinMac:FileMaker 3.0:FileMaker Pro 3.0", creator="FMP3"):
    return {"path": path, "name": name, "creator": creator, "type": "APPL", "model": FM}


def spec(name):
    return next(s for s in A.tool_specs(prog()) if s["name"] == name)


LAYOUT = {"class": "layout", "index": 1, "of": {"class": "database", "index": 1}}


def test_every_event_becomes_one_tool_named_after_the_program():
    assert [s["name"] for s in A.tool_specs(prog())] == \
        ["filemaker_count", "filemaker_close", "filemaker_do_script"]


def test_the_schema_comes_from_the_declared_types():
    s = spec("filemaker_close")["inputSchema"]
    assert s["required"] == ["direct"]
    assert s["properties"]["saving"]["enum"] == ["yes", "no", "ask"]       # the enumeration, by name
    assert spec("filemaker_do_script")["inputSchema"]["properties"]["direct"]["type"] == "string"


def test_a_count_builds_the_notation_that_worked_by_hand_and_parses():
    p = A.parameters(spec("filemaker_count"), {"direct": LAYOUT, "class": "record"}, FM)
    assert p == ("'----':obj{want:type(ctbl), form:indx, seld:1, from:obj{want:type(cDB), form:indx, seld:1, "
                 "from:null()}}, kocl:type(crow)")
    aedesc.encode_params(aedesc.parse(p))


def test_a_whose_clause_is_the_filemaker_form_cmpd_with_exmn():
    ref = {"class": "record", "whose": {"element": {"class": "cell", "name": "Ort"}, "=": "Muenchen"}, "of": LAYOUT}
    n = A.objref(ref, A.Vocabulary(FM))
    assert "form:test, seld:cmpd{relo:enum('=   '), obj1:obj{want:type(ccel), form:name, seld:\"Ort\", " \
           "from:exmn()}, obj2:\"Muenchen\"}" in n
    aedesc.encode_params(aedesc.parse("'----':" + n))


def test_every_is_abso_all():
    assert "seld:abso(«616C6C20»)" in A.objref({"class": "record", "every": True}, A.Vocabulary(FM))


def test_every_and_whose_together_are_refused_not_reduced_to_every():
    # dev2019, 2026-12-10: every + whose went out as "every record" - the filter was dropped without a word.
    ref = {"class": "record", "every": True, "whose": {"element": {"class": "cell", "name": "Typ"}, "=": "Suppe"},
           "of": LAYOUT}
    try:
        A.objref(ref, A.Vocabulary(FM))
    except ValueError as e:
        assert "every and whose" in str(e) and "leave out every" in str(e)
    else:
        raise AssertionError("every + whose was accepted")


def test_any_two_selectors_are_refused():
    try:
        A.objref({"class": "record", "index": 1, "name": "x"}, A.Vocabulary(FM))
    except ValueError as e:
        assert "index and name" in str(e)
    else:
        raise AssertionError("index + name was accepted")


def test_every_false_is_no_selector():
    assert "form:indx, seld:2" in A.objref({"class": "record", "every": False, "index": 2}, A.Vocabulary(FM))


def test_an_enumerated_value_is_sent_as_its_code():
    p = A.parameters(spec("filemaker_close"), {"direct": {"class": "database", "index": 1}, "saving": "no"}, FM)
    assert p.endswith("savo:no")                       # a bare code is an enumeration; padded to 'no  '
    assert b"enum" in aedesc.encode_params(aedesc.parse(p)) and b"no  " in aedesc.encode_params(aedesc.parse(p))


def test_a_name_the_program_does_not_know_is_refused_not_passed_on():
    # "row" is no class of FileMaker 3 ("record" is): sent as a code it would fail on the guest, silently.
    try:
        A.objref({"class": "row", "index": 1}, A.Vocabulary(FM))
    except ValueError as e:
        assert "row" in str(e)
    else:
        raise AssertionError("an unknown class name was accepted")


def test_missing_and_unknown_arguments_are_refused():
    for args in ({"class": "record"}, {"direct": LAYOUT, "class": "record", "bogus": 1}):
        try:
            A.parameters(spec("filemaker_count"), args, FM)
        except ValueError:
            continue
        raise AssertionError(f"accepted {args}")


def test_the_registry_answers_across_programs_and_folds_copies():
    other = dict(prog(path="AppleShare:DUO 230:FileMaker Pro 3.0"))
    progs = [prog(), other, {"path": "MeinMac:Ed", "name": "Ed", "creator": "EDIT", "type": "APPL",
                             "model": {"suites": [], "whole_suites": []}}]
    assert A.distinct(progs)[1]["copies"] == 2
    assert A.distinct(progs)[1]["path"].startswith("MeinMac:")           # the local copy is the one reported
    assert [r["program"] for r in A.who_understands(progs, "core/cnte")] == ["FileMaker Pro 3.0 45127017"]
    assert A.script_doors(progs)[0]["doors"] == ["do script (misc/dosc)"]
    assert A.shared_classes(progs, "crow")[0]["class"] == "record"
    om = A.object_model(prog())
    assert {"class": "crow", "by": ["indx", "ID  "], "class_name": "record"} in \
        next(c for c in om["classes"] if c["code"] == "ctbl")["elements"]


def test_the_program_list_counts_events_and_classes_and_filters_by_name():
    rows = A.programs_list([prog(), {"path": "MeinMac:Ed", "name": "Ed", "creator": "EDIT", "type": "APPL",
                                     "model": {"suites": [], "whole_suites": []}}], "filemaker")
    assert [(r["program"], r["events"], r["classes"]) for r in rows] == [("FileMaker Pro 3.0 45127017", 3, 4)]


def test_tool_names_fit_the_client_limit():
    long = dict(prog(name="An Application With A Very Long Name Indeed"))
    long["model"] = json.loads(json.dumps(FM))
    long["model"]["suites"][0]["events"][0]["name"] = "count all the elements of a container here please"
    assert all(len(s["name"]) <= A.NAME_MAX for s in A.tool_specs(long))



INSTALLER = {"suites": [{"code": "reqd", "name": "Required Suite", "events": [], "classes": [], "enums": []},
                        {"code": "MVis", "name": "Installer Suite", "events": [], "classes": [], "enums": []}],
             "whole_suites": []}


def test_a_name_that_also_names_an_installer_picks_the_program():
    # dev2019, 2026-12-10: "FileMaker Pro" matched FileMaker Pro 3.0 and the FileMaker Pro 5.0v3 Updater (VIS3)
    updater = {"path": "S:FileMaker Pro 5.0v3 Updater", "name": "FileMaker Pro 5.0v3 Updater", "creator": "VIS3",
               "type": "APPL", "model": INSTALLER}
    assert A.installer_stub(updater) and not A.installer_stub(prog())
    chosen, found = A.pick([prog(), updater], "FileMaker Pro")
    assert chosen["creator"] == "FMP3" and len(found) == 2


def test_an_exact_name_wins_and_two_real_programs_stay_ambiguous():
    other = prog(name="FileMaker Pro 3.0 45127017 copy", path="S:copy", creator="FMP3")
    chosen, _ = A.pick([prog(), other], "FileMaker Pro 3.0 45127017")
    assert chosen["path"] == prog()["path"]
    chosen, found = A.pick([prog(), other], "FileMaker")
    assert chosen is None and len(found) == 2


def test_an_enabled_program_comes_back_after_a_restart_and_leaves_when_disabled():
    import tempfile
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from mcp import tools as T
    keep = (T._registry, T.ENABLED_PATH, list(T.TOOLS), dict(T.TOOL_HANDLERS))
    T._registry = lambda port=None: [prog()]
    T.ENABLED_PATH = os.path.join(tempfile.mkdtemp(), "enabled.json")
    try:
        assert T.mac_app_enable("FMP3")["success"]
        assert [r["creator"] for r in T._enabled_rows()] == ["FMP3"]
        # a restart: a fresh server has only the built-in tools
        T.mac_app_enable("FMP3", disable=True, _remember=False)
        assert "filemaker_count" not in T.TOOL_HANDLERS and T._enabled_rows()
        log = T.restore_enabled()
        assert "filemaker_count" in T.TOOL_HANDLERS and log == ["FileMaker Pro 3.0 45127017 on port "
                                                                 f"{T.current_port()}: 3 tools"]
        assert T.TOOLS_CHANGED is False                # part of the first tools/list, not a change
        T.mac_app_enable("FMP3", disable=True)
        assert T._enabled_rows() == [] and "filemaker_count" not in T.TOOL_HANDLERS
        # a remembered program gone from the registry is reported and kept
        T._save_enabled(prog(creator="GONE"), None, enabled=True)
        assert "not in the registry" in T.restore_enabled()[0] and len(T._enabled_rows()) == 1
    finally:
        T._registry, T.ENABLED_PATH = keep[0], keep[1]
        T.TOOLS[:] = keep[2]
        T.TOOL_HANDLERS.clear(); T.TOOL_HANDLERS.update(keep[3])


def test_an_upper_case_4_char_code_is_a_code_not_a_folded_name():
    # ClarisWorks save `as` "TEXT" went out as type(ctxt), the class "text", and wrote a ClarisWorks file
    # (odroid-c2, 2026-12-16). A lower-case name and an exact name still resolve as names.
    voc = A.Vocabulary(FM)
    assert A.value("TEXT", "type", None, voc) == "type(TEXT)"
    assert A.value("text", "type", None, voc) == "type(ctxt)"
    assert A.value("PICT", "type", None, voc) == "type(PICT)"


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except (AssertionError, ValueError) as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
