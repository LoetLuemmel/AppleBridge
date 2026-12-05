"""mac_pointer: the virtual mouse's gesture builder and its PTRPLAY/PTRSTAT round trip.

The daemon (0.8d67) plays steps (ticks, h, v, button) from a VBL task on the REAL pointer. What can go wrong on
the host side is the script: a gesture that ends with the button held leaves the Mac with a stuck mouse, one
that jumps while the button is down makes a tracking loop miss the path, and one over 64 steps does not fit the
daemon's block. The live proof is on the machines (SE/30 and G4 prototype runs, 2026-12-05); these pin the
script and the polling.

Run: python3 tests/test_mac_pointer.py   (or via pytest)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from test_input_modifiers import _load_tools  # noqa: E402

tools = _load_tools()


def _max_jump_while_down(steps):
    worst = 0
    for (t0, h0, v0, b0), (t1, h1, v1, b1) in zip(steps, steps[1:]):
        if b0 and b1:
            worst = max(worst, abs(h1 - h0), abs(v1 - v0))
    return worst


def test_every_gesture_ends_released():
    for a in ([{"menu": [20, 30]}], [{"click": [5, 5], "count": 2}], [{"drag": [[1, 1], [300, 400]]}],
              [{"press": [10, 10], "ticks": 30}], [{"move": [3, 4]}, {"wait": 10}]):
        assert tools.build_gesture(a)[-1][3] == 0, a


def test_drag_glides_in_small_steps_while_the_button_is_down():
    st = tools.build_gesture([{"drag": [[800, 85], [800, 385]]}])
    assert st[0][1:] == (800, 85, 0)
    assert any(s[1:] == (800, 385, 1) for s in st)
    assert _max_jump_while_down(st) <= tools.PTR_STRIDE


def test_double_click_is_two_presses_at_one_point():
    st = tools.build_gesture([{"click": [976, 52], "count": 2}])
    downs = [s for a, s in zip(st, st[1:]) if a[3] == 0 and s[3] == 1]
    assert len(downs) == 2 and all(s[1:3] == (976, 52) for s in downs)


def test_menu_presses_in_the_bar_and_releases_on_the_item():
    st = tools.build_gesture([{"menu": [20, 30]}])
    first_down = next(s for s in st if s[3] == 1)
    assert first_down[2] == tools.PTR_MENU_BAR_V
    release = st[-1]
    assert release[3] == 0 and release[2] == 30


def test_too_long_and_malformed_are_refused():
    many = [{"click": [i, i]} for i in range(30)]
    for bad in (many, [], [{"fly": [1, 2]}], [{"click": [1]}], [{"wait": 5}]):
        try:
            tools.build_gesture(bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad!r}")


def test_a_long_hold_is_refused_because_it_freezes_the_bridge():
    for bad in ({"actions": [{"press": [10, 10], "ticks": 900}]}, {"steps": [[6, 1, 1, 0], [700, 1, 1, 1], [1, 1, 1, 0]]}):
        r = tools.mac_pointer(**bad)
        assert not r["success"] and "10 s" in r["error"], r
    assert tools.build_gesture([{"press": [10, 10], "ticks": 590}])[-1][3] == 0


def test_raw_steps_must_release():
    r = tools.mac_pointer(steps=[[5, 10, 10, 1]])
    assert not r["success"] and "release" in r["error"]


def _stub(replies):
    sent = []

    def inject(verb, label):
        sent.append(verb)
        msg = replies(verb, sent)
        return {"success": True, "message": msg, **label}
    saved = tools._inject, tools.time.sleep
    tools._inject, tools.time.sleep = inject, (lambda s: None)
    return sent, saved


def _restore(saved):
    tools._inject, tools.time.sleep = saved


def test_plays_then_polls_until_idle():
    def replies(verb, sent):
        if verb.startswith("PTRPLAY:"):
            return "playing steps=6 ticks=51 idx=0/6 btn=0 at=1,1 blk=00123400"
        n = sum(v == "PTRSTAT" for v in sent)
        return ("state=playing idx=3/6" if n < 3 else "state=idle idx=6/6 btn=0 at=30,30") + " blk=00123400"
    sent, saved = _stub(replies)
    try:
        r = tools.mac_pointer(actions=[{"menu": [20, 30]}])
    finally:
        _restore(saved)
    assert r["success"] and r["finished"] and r["pointer"] == "30,30"
    assert sent[0].startswith("PTRPLAY:6,20,10,0;") and sent.count("PTRSTAT") == 3


def test_old_daemon_is_named_not_silent():
    # an unrouted or unknown verb answers with nothing useful: say which daemon is needed
    sent, saved = _stub(lambda verb, sent: "")
    try:
        r = tools.mac_pointer(actions=[{"click": [1, 1]}])
    finally:
        _restore(saved)
    assert not r["success"] and "0.8d67" in r["error"]


def test_busy_is_reported():
    sent, saved = _stub(lambda verb, sent: "ERR busy idx=2/9")
    try:
        r = tools.mac_pointer(actions=[{"click": [1, 1]}])
    finally:
        _restore(saved)
    assert not r["success"] and "busy" in r["error"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
