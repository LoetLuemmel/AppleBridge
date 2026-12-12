"""mac/legacy_poc/va_abrg/va_wish.py without a guest (V3, 2026-12-12).

Pinned here:
  - find_origin: the centre of a button title Vision read, minus the pane's centre in window coordinates, is the
    window's content origin; an ambiguous or unread title gives no origin rather than a guess; the window's own
    title bar is the last resort;
  - click_point: a check box is clicked on its box, a button in its centre;
  - found: an expected text matches inside a longer read line, whitespace-insensitively, and only above the
    confidence floor (Vision reports garbled reads at 0.3-0.5).

Run: python3 tests/test_va_wish.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "mac", "legacy_poc", "va_abrg"))
import va_wish as W  # noqa: E402

SPEC = {"name": "G", "panes": [
    {"id": "label", "kind": "static", "title": "Name:", "h": 20, "v": 20},
    {"id": "greet", "kind": "button", "title": "Greet", "h": 20, "v": 60},
    {"id": "loud", "kind": "check", "title": "Loud", "h": 120, "v": 60}]}
NAMES = {"label": "Stat10", "greet": "Butn12", "loud": "Chek13"}
PANES = [{"name": "Stat10", "h": 20, "v": 20, "width": 42, "height": 26},
         {"name": "Butn12", "h": 20, "v": 60, "width": 58, "height": 20},
         {"name": "Chek13", "h": 120, "v": 60, "width": 49, "height": 16}]


def box(text, cx, cy, w=30, h=12, conf=1.0):
    return {"text": text, "conf": conf, "x": cx - w // 2, "y": cy - h // 2, "w": w, "h": h}


def test_origin_from_button_title():
    # window content origin at (100, 80): the button's centre is at (100+20+29, 80+60+10) = (149, 150)
    assert W.find_origin(SPEC, NAMES, PANES, [box("Name:", 141, 113), box("Greet", 149, 150)]) == (100, 80)


def test_origin_from_a_static_text_when_buttons_merge():
    """Counter's start screen (mbp2013, 2026-12-12): the buttons read as one line "+1 ) | Reset", the static
    "Count: 0" at x 22, y 63, h 13 -> the content origin is (0, 40)."""
    spec = {"name": "C", "panes": [{"id": "value", "kind": "static", "title": "Count: 0", "h": 20, "v": 20},
                                   {"id": "plus", "kind": "button", "title": "+1", "h": 20, "v": 60}]}
    names = {"value": "Stat10", "plus": "Butn11"}
    panes = [{"name": "Stat10", "h": 20, "v": 20, "width": 120, "height": 25},
             {"name": "Butn11", "h": 20, "v": 60, "width": 59, "height": 20}]
    boxes = [{"text": "Count: 0", "conf": 1.0, "x": 22, "y": 63, "w": 59, "h": 13},
             {"text": "+1 ) | Reset", "conf": 0.3, "x": 26, "y": 103, "w": 119, "h": 17}]
    assert W.find_origin(spec, names, panes, boxes) == (0, 40)


def test_no_origin_without_a_clear_read():
    assert W.find_origin(SPEC, NAMES, PANES, [box("Name:", 141, 113, conf=0.3)]) is None
    two = [box("Greet", 149, 150), box("Greet", 400, 300)]
    assert W.find_origin(SPEC, NAMES, PANES, two) is None
    assert W.find_origin(SPEC, NAMES, PANES, [box("Greet", 149, 150, conf=0.4)]) is None


def test_origin_from_the_window_title_as_last_resort():
    """ggT by qwen2.5-coder:32b (model run 2, 2026-12-12): titles "OK" and "ggT: -", neither read; the title bar
    read as one box at x 194, y 26, w 134, h 17 -> origin (194+67-262, 26+8.5+7) = (-1, 42), the button anchor's
    (0, 42) within the measured spread."""
    spec = {"name": "T", "panes": [{"id": "ok", "kind": "button", "title": "OK", "h": 20, "v": 60}]}
    names = {"ok": "Butn11"}
    panes = [{"name": "Butn11", "h": 20, "v": 60, "width": 59, "height": 20}]
    title = {"text": "AppleBridge Demo 1", "conf": 1.0, "x": 194, "y": 26, "w": 134, "h": 17}
    assert W.find_origin(spec, names, panes, [title]) == (-1, 42)
    assert W.find_origin(spec, names, panes, [dict(title, conf=0.3)]) is None
    assert W.find_origin(spec, names, panes, [title, dict(title, x=600)]) is None   # two such windows: no guess


def test_a_pane_title_still_wins_over_the_window_title():
    title = {"text": "AppleBridge Demo 1", "conf": 1.0, "x": 500, "y": 500, "w": 134, "h": 17}
    assert W.find_origin(SPEC, NAMES, PANES, [box("Greet", 149, 150), title]) == (100, 80)


def test_click_points():
    assert W.click_point("button", PANES[1], (100, 80)) == [149, 150]
    assert W.click_point("check", PANES[2], (100, 80)) == [227, 148]


def test_found():
    boxes = [{"text": "Hello,  World!  ", "conf": 1.0}, {"text": "LOUD", "conf": 0.35}]
    assert W.found("Hello, World!", boxes)
    assert W.found("World", boxes)
    assert not W.found("LOUD", boxes)          # read, but below the confidence floor
    assert not W.found("quiet", boxes)


def test_spacing_does_not_count():
    boxes = [{"text": "10 н 7 =70", "conf": 0.3}]
    assert W.found("= 70", boxes, W.WINDOW_CONF)
    assert not W.found("= 70", boxes)          # below the floor for the rest of the screen
    assert not W.found("= 71", boxes, W.WINDOW_CONF)


def test_desktop_labels_do_not_count():
    """Counter, mbp2013 2026-12-12: an expected "3" was met by the desktop's "Apprentice 3". Only what is new since
    the program started may count outside the window."""
    baseline = [{"text": "Apprentice 3", "conf": 1.0, "x": 958, "y": 425}]
    now = baseline + [{"text": "Hello, World!", "conf": 1.0, "x": 30, "y": 47}]
    fresh = W.new_boxes(now, baseline)
    assert [b["text"] for b in fresh] == ["Hello, World!"]
    moved = [{"text": "Apprentice 3", "conf": 1.0, "x": 500, "y": 300}]
    assert W.new_boxes(moved, baseline) == moved


def test_window_region_is_clipped():
    assert W.window_region((0, 40)) == [0, 16, W.S.WINDOW_W + 40, W.S.WINDOW_H + 48]
    x, y, w, h = W.window_region((900, 700))
    assert x + w <= 1024 and y + h <= 768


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
