"""mac/legacy_poc/va_abrg/va_spec.py: the layout spec an author writes for Visual Architect (D-039, 2026-12-12).

Pinned here:
  - the three example specs in specs/ are valid, and their command numbers start at 2001 in pane order;
  - every rule names the field it refuses: unknown kinds, duplicate ids, a title on an edit text, a pane outside the
    window, a handler on a pane that sends no click, unbalanced braces, calls that block the event loop;
  - string and comment contents do not count for brace balance.

Run: python3 tests/test_va_spec.py
"""
import copy
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
VA = os.path.join(HERE, "..", "mac", "legacy_poc", "va_abrg")
sys.path.insert(0, VA)
import va_spec as S  # noqa: E402

BASE = {
    "name": "Greeter",
    "panes": [
        {"id": "label", "kind": "static", "title": "Name:", "h": 20, "v": 20},
        {"id": "field", "kind": "edit", "text": "World", "h": 80, "v": 18, "w": 160},
        {"id": "greet", "kind": "button", "title": "Greet", "h": 20, "v": 60},
    ],
    "handlers": {"greet": "NoteAlert(128, NULL);"},
}


def bad(mutate):
    s = copy.deepcopy(BASE)
    mutate(s)
    return S.validate(s)


def has(problems, text):
    assert any(text in p for p in problems), (text, problems)


def test_examples_are_valid():
    files = sorted(glob.glob(os.path.join(VA, "specs", "*.json")))
    assert len(files) >= 3, files
    for f in files:
        with open(f, encoding="utf-8") as fh:
            spec = json.load(fh)
        assert S.validate(spec) == [], (f, S.validate(spec))
        cmds = S.commands(spec)
        assert sorted(cmds.values()) == list(range(S.COMMAND_BASE, S.COMMAND_BASE + len(cmds))), cmds


def test_base_is_valid():
    assert S.validate(BASE) == []
    assert S.commands(BASE) == {"greet": 2001}


def test_commands_follow_pane_order_not_handler_order():
    s = copy.deepcopy(BASE)
    s["panes"].append({"id": "again", "kind": "button", "title": "Again", "h": 90, "v": 60})
    s["handlers"] = {"again": "SysBeep(1);", "greet": "SysBeep(1);"}
    assert S.commands(s) == {"greet": 2001, "again": 2002}


def test_pane_rules():
    has(bad(lambda s: s["panes"][0].update(kind="popup")), "panes[0].kind")
    has(bad(lambda s: s["panes"][1].update(id="label")), "used twice")
    has(bad(lambda s: s["panes"][1].update(title="x")), "an edit text has no title")
    has(bad(lambda s: s["panes"][0].update(text="x")), "only an edit text has text")
    has(bad(lambda s: s["panes"][2].pop("title")), "a button needs a title")
    has(bad(lambda s: s["panes"][0].update(h=S.WINDOW_W)), "panes[0].h")
    has(bad(lambda s: s["panes"][1].update(w=S.WINDOW_W)), "ends outside the window")
    has(bad(lambda s: s["panes"][0].update(id="2bad")), "panes[0].id")
    has(bad(lambda s: s["panes"][0].update(title="☃")), "MacRoman")
    has(bad(lambda s: s["panes"][0].update(colour="red")), "unknown field 'colour'")
    has(bad(lambda s: s.update(panes=[])), "panes: a non-empty list")
    has(bad(lambda s: s.update(name="")), "name:")
    has(bad(lambda s: s.update(extra=1)), "unknown field 'extra'")


def test_handler_rules():
    has(bad(lambda s: s["handlers"].update(label="SysBeep(1);")), "a static sends no click")
    has(bad(lambda s: s["handlers"].update(nobody="SysBeep(1);")), "no pane 'nobody'")
    has(bad(lambda s: s["handlers"].update(greet="if (x) { SysBeep(1);")), "do not balance")
    has(bad(lambda s: s["handlers"].update(greet="  ")), "an empty body")
    has(bad(lambda s: s["handlers"].update(greet="while (1) SysBeep(1);")), "endless loop")
    has(bad(lambda s: s["handlers"].update(greet="while (!Button()) ;")), "Button() spin")
    has(bad(lambda s: s["handlers"].update(greet="ExitToShell();")), "ExitToShell")
    has(bad(lambda s: s.update(init="for (;;) ;")), "endless loop")
    has(bad(lambda s: s.update(members="struct { int a;")), "members: braces")


def test_balance_ignores_literals_and_comments():
    assert S._balanced('ParamText("\\p{(", "\\p", "\\p", "\\p");')
    assert S._balanced("char c = '{'; /* } */ // )\n")
    assert not S._balanced('ParamText("\\p);')


def test_align_and_test_steps():
    has(bad(lambda s: s.update(align=[{"edge": "middle", "panes": ["label", "greet"]}])), "align[0].edge")
    has(bad(lambda s: s.update(align=[{"edge": "left", "panes": ["label"]}])), "at least two")
    has(bad(lambda s: s.update(align=[{"edge": "left", "panes": ["label", "ghost"]}])), "no pane 'ghost'")
    has(bad(lambda s: s.update(test=[{"click": "ghost"}])), "test[0].click")
    has(bad(lambda s: s.update(test=[{"expect": ""}])), "test[0].expect")
    has(bad(lambda s: s.update(test=[{"expect": "3"}])), "at least 3 characters")
    has(bad(lambda s: s.update(test=[{"key": "space"}])), "test[0].key")
    has(bad(lambda s: s.update(test=[{"wait": 1}])), "unknown step 'wait'")
    assert bad(lambda s: s.update(test=[{"click": "greet"}, {"type": "Ann"}, {"expect": "Hello"},
                                        {"key": "return"}])) == []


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
