"""Tests for host/dialog_frame.py - a modal dialog that opens on the guest is noticed (2026-12-07).

The fixtures are real SE/30 screens from a MacDraw II session in which two alerts sat unnoticed
while further gestures went nowhere: the operator asked for a notification when a message box opens.

Run: python3 tests/test_dialog_frame.py   (or via pytest)
"""
import os
import sys

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "host"))
import dialog_frame as dw  # noqa: E402

FIX = os.path.join(HERE, "fixtures", "dialogs")


def shot(name):
    return open(os.path.join(FIX, name), "rb").read()


def test_alert_found():
    assert dw.dialogs_in_png(shot("se30_alert_memory.png")) == [[68, 84, 443, 204]]


def test_modal_dialogs_found():
    assert dw.dialogs_in_png(shot("se30_pens_dialog.png")) == [[70, 56, 440, 261]]
    assert dw.dialogs_in_png(shot("se30_save_changes.png")) == [[98, 82, 413, 207]]


def test_no_false_alarm_on_window_or_drawing():
    assert dw.dialogs_in_png(shot("se30_no_dialog.png")) == []
    assert dw.dialogs_in_png(shot("se30_drawing_no_dialog.png")) == []


def test_synthetic_frame():
    w, h = 200, 120
    rows = [0] * h
    L, T, R, B = 20, 10, 170, 90

    def hline(y, x0, x1):
        for x in range(x0, x1 + 1):
            rows[y] |= 1 << x

    def vline(x, y0, y1):
        for y in range(y0, y1 + 1):
            rows[y] |= 1 << x

    for k in (0, 3, 4):                       # 1 black, 2 white, 2 black - from outside in
        hline(T + k, L + k, R - k)
        hline(B - k, L + k, R - k)
        vline(L + k, T + k, B - k)
        vline(R - k, T + k, B - k)
    assert dw.find_dialogs(w, h, rows) == [[L, T, R, B]]


def test_announced_once_per_appearance():
    w = dw.Watch()
    a = [[68, 84, 443, 204]]
    assert w.note("se30", a) is True          # opens: announce
    assert w.note("se30", a) is False         # still the same one
    assert w.note("se30", []) is False        # closed
    assert w.note("se30", a) is True          # opens again
    assert w.note("g4", a) is True            # another guest is another screen


def test_next_alert_at_same_place_is_new():
    """MacDraw II showed 'objects must be contained...', then 'not enough memory' in the same frame."""
    a = dw.dialogs_with_signature(shot("se30_alert_memory.png"))
    b = [(a[0][0], "deadbeef")]
    w = dw.Watch()
    assert w.note("se30", a) is True
    assert w.note("se30", a) is False
    assert w.note("se30", b) is True


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)
