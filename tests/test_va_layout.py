"""mac/legacy_poc/va_abrg/va_layout.py without a guest (V1, 2026-12-12).

Pinned here, on nams replies recorded on mbp2013:
  - verify() accepts the Greeter, Counter and Options windows exactly as VA built them;
  - it names a pane that sits elsewhere, carries another text or class, is missing, or has the wrong size;
  - an aligned pane is judged by its group's common edge, not by the position the spec first gave it.

Run: python3 tests/test_va_layout.py
"""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
VA = os.path.join(HERE, "..", "mac", "legacy_poc", "va_abrg")
sys.path.insert(0, VA)
import va_layout as L  # noqa: E402


# Counter as V1 built it on mbp2013 (2026-12-12): the example in specs/ has since given its value a label (V3), and
# the recorded nams reply below belongs to this text.
COUNTER_V1 = {"name": "Counter", "panes": [
    {"id": "value", "kind": "static", "title": "0", "h": 20, "v": 20, "w": 80},
    {"id": "plus", "kind": "button", "title": "+1", "h": 20, "v": 60},
    {"id": "reset", "kind": "button", "title": "Reset", "h": 90, "v": 60}],
    "align": [{"edge": "top", "panes": ["plus", "reset"]}]}


def spec(name):
    if name == "counter":
        return json.loads(json.dumps(COUNTER_V1))
    with open(os.path.join(VA, "specs", name + ".json"), encoding="utf-8") as f:
        return json.load(f)


def pane(name, cls, h, v, w, ht, text):
    return {"name": name, "class": cls, "h": h, "v": v, "width": w, "height": ht, "selected": False, "text": text}


# nams after va_layout.py on mbp2013, 2026-12-12
GREETER = ({"label": "Stat10", "field": "Edit11", "greet": "Butn12"},
           [pane("Stat10", -24692, 20, 20, 42, 26, "Name:"), pane("Edit11", -39874, 80, 18, 160, 16, "World"),
            pane("Butn12", -41550, 20, 60, 58, 20, "Greet")])
COUNTER = ({"value": "Stat10", "plus": "Butn11", "reset": "Butn12"},
           [pane("Stat10", -24692, 20, 20, 80, 25, "0"), pane("Butn11", -41550, 20, 60, 59, 20, "+1"),
            pane("Butn12", -41550, 90, 60, 59, 20, "Reset")])
OPTIONS = ({"loud": "Chek10", "report": "Butn11", "status": "Stat12"},
           [pane("Chek10", -41402, 20, 20, 49, 16, "Loud"), pane("Butn11", -41550, 20, 60, 58, 20, "Report"),
            pane("Stat12", -24692, 120, 64, 120, 24, "-")])


def test_recorded_windows_verify():
    for name, (names, panes) in (("greeter", GREETER), ("counter", COUNTER), ("options", OPTIONS)):
        assert L.verify(spec(name), names, panes) == [], name


def test_each_difference_is_named():
    s, (names, panes) = spec("greeter"), GREETER

    def probs(mutate):
        p = copy.deepcopy(panes)
        mutate(p)
        return L.verify(s, names, p)

    assert any("field: v 16" in x for x in probs(lambda p: p[1].update(v=16)))
    assert any("text 'Hi'" in x for x in probs(lambda p: p[2].update(text="Hi")))
    assert any("class" in x for x in probs(lambda p: p[2].update({"class": -24692})))
    assert any("width 150" in x for x in probs(lambda p: p[1].update(width=150)))
    missing = probs(lambda p: p.pop())
    assert any("greet: no pane" in x for x in missing) and any("2 panes" in x for x in missing)


def test_aligned_edges():
    s, (names, panes) = spec("greeter"), GREETER    # label and greet are aligned left
    s = copy.deepcopy(s)
    s["panes"][2]["h"] = 24                          # the spec's own h no longer matters for an aligned pane
    assert L.verify(s, names, panes) == []
    p = copy.deepcopy(panes)
    p[2]["h"] = 24                                   # but the group's left edges must agree
    assert any("align left" in x for x in L.verify(s, names, p))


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
