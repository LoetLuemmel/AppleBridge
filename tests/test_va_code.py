"""mac/legacy_poc/va_abrg/va_code.py: the user class written from a layout spec (V2, D-039, 2026-12-12).

Pinned here:
  - parse_pointers reads VA's x_CMain.h pointer block (the form VA generated on mbp2013);
  - generate() aliases every pane by spec id, wires each handled control's click command, dispatches the command
    numbers in DoCommand and passes the rest on to x_CMain;
  - the linemap points every line of a handler body, of init and of members at that part, and map_errors uses it:
    the live case (an undefined identifier in Counter's reset handler, CMain.cp line 76) maps to handlers.reset;
  - a pane without a pointer is refused before anything is written.

Run: python3 tests/test_va_code.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
VA = os.path.join(HERE, "..", "mac", "legacy_poc", "va_abrg")
sys.path.insert(0, VA)
import va_code as C  # noqa: E402

X_CMAIN_H = """
class x_CMain : public CDocument
{
\t\t\t\t\t\t\t\t\t\t// Pointers to panes in window
\tCStaticText\t*fMain_Stat10;
\tCButton\t*fMain_Butn11;
\tCButton\t*fMain_Butn12;
};
"""


# The Counter spec exactly as the live V2 run compiled it (mbp2013, 2026-12-12); frozen here because the example in
# specs/ has moved on (V3 gave its value a label) and the recorded error line belongs to this text.
COUNTER_V2 = {
    "name": "Counter",
    "wish": "A counter: a number and two buttons, plus one and reset.",
    "panes": [
        {"id": "value", "kind": "static", "title": "0", "h": 20, "v": 20, "w": 80},
        {"id": "plus", "kind": "button", "title": "+1", "h": 20, "v": 60},
        {"id": "reset", "kind": "button", "title": "Reset", "h": 90, "v": 60}],
    "align": [{"edge": "top", "panes": ["plus", "reset"]}],
    "members": "long count;",
    "init": "count = 0;",
    "handlers": {
        "plus": "Str255 s;\ncount++;\nNumToString(count, s);\nfMain_value->SetTextString(s);",
        "reset": "count = 0;\nfMain_value->SetTextString(\"\\p0\");"},
}


def counter():
    return json.loads(json.dumps(COUNTER_V2))


NAMES = {"value": "Stat10", "plus": "Butn11", "reset": "Butn12"}


def test_parse_pointers():
    assert C.parse_pointers(X_CMAIN_H) == {"Stat10": "CStaticText", "Butn11": "CButton", "Butn12": "CButton"}


def test_generate_wires_and_dispatches():
    h, cp, _ = C.generate(counter(), NAMES, C.parse_pointers(X_CMAIN_H))
    assert "class CMain : public x_CMain" in h and "void\tDo_plus(void);" in h and "long count;" in h
    for alias in ("#define fMain_value\tfMain_Stat10", "#define fMain_plus\tfMain_Butn11",
                  "#define fMain_reset\tfMain_Butn12"):
        assert alias in cp, alias
    assert "#define cmd_plus\t2001L" in cp and "#define cmd_reset\t2002L" in cp
    assert "fMain_plus->SetClickCmd(cmd_plus);" in cp and "fMain_reset->SetClickCmd(cmd_reset);" in cp
    assert "case cmd_plus:\n\t\t\tDo_plus();" in cp
    assert "x_CMain::DoCommand(theCommand);" in cp
    assert cp.index("SetClickCmd") < cp.index("count = 0;")    # init runs after the wiring


def test_linemap_and_live_error():
    _, cp, lm = C.generate(counter(), NAMES, C.parse_pointers(X_CMAIN_H))
    lines = cp.split("\n")
    for n, part in lm["CMain.cp"].items():
        if part == "handlers.reset" and "SetTextString" in lines[n - 1]:
            break
    else:
        raise AssertionError("no line of the reset handler is mapped")
    assert lm["CMain.h"] and set(lm["CMain.h"].values()) == {"members"}
    # the live CERR from mbp2013 (2026-12-12) on the same generator: CMain.cp line 76
    errs = C.map_errors([{"file": "CMain.cp", "line": n, "message": "undefined identifier 'undefinedThing'"},
                         {"file": "x_CMain.cp", "line": 3, "message": "elsewhere"}], lm)
    assert errs[0]["part"] == "handlers.reset" and errs[1]["part"] is None


def test_live_line_number_is_stable():
    """The live run's error sat on CMain.cp line 76: the generator must keep producing the same layout, or the
    recorded evidence no longer matches the code that produced it."""
    import copy
    bad = copy.deepcopy(counter())
    bad["handlers"]["reset"] = "count = 0;\nfMain_value->SetTextString(undefinedThing);"
    _, cp, lm = C.generate(bad, NAMES, C.parse_pointers(X_CMAIN_H))
    assert "undefinedThing" in cp.split("\n")[75], cp.split("\n")[70:80]
    assert lm["CMain.cp"][76] == "handlers.reset"


def test_quit_never_asks_to_save():
    """V4, 2026-12-12: an edit field made the form dirty and Quit waited on "Save changes?". SetAskToSave(FALSE)
    opened Save As instead; clearing dirty in Close is the cure."""
    h, c, _ = C.generate(counter(), NAMES, C.parse_pointers(X_CMAIN_H))
    assert "Boolean\tClose(Boolean quitting);" in h
    assert "Boolean CMain::Close(Boolean quitting)" in c and "dirty = FALSE;" in c
    assert "SetAskToSave" not in c


def test_pascal_string_helpers_are_in_every_file():
    """After model run 2 (2026-12-12): Cat, CatC and CatNum are the template's, on the line after `extern
    gApplication` (which was blank), so no other generated line moves."""
    _, cp, _ = C.generate(counter(), NAMES, C.parse_pointers(X_CMAIN_H))
    lines = cp.split("\n")
    i = next(n for n, l in enumerate(lines) if l.startswith("extern\tCApplication"))
    helpers = lines[i + 1]
    for f in ("static void Cat(Str255 d, const unsigned char *s)", "static void CatC(Str255 d, char c)",
              "static void CatNum(Str255 d, long n)"):
        assert f in helpers, f
    assert helpers.index("void Cat(") < helpers.index("void CatNum(")      # CatNum calls Cat: defined first
    assert cp.count("static void Cat(") == 1


def test_missing_pointer_refused():
    try:
        C.generate(counter(), dict(NAMES, reset="Butn99"), C.parse_pointers(X_CMAIN_H))
    except ValueError as e:
        assert "reset" in str(e)
    else:
        raise AssertionError("a pane without a pointer was accepted")


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except AssertionError as e:
                fails += 1
                print(f"FAIL {name}: {e}")
    sys.exit(1 if fails else 0)
