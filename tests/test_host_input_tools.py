"""Tests for the MCP wrappers around the real-mouse driver.

These tools move the HOST's cursor, so the tests must never let a gesture
actually happen: the Session is faked and every cliclick invocation is recorded
instead of run. What matters is that the wrappers pass guest coordinates
through unchanged, and that a refusal from the driver arrives as a normal
`success: False` result rather than an exception — a refusal means no click
happened, which is the safe outcome and must stay legible.

Run: python3 tests/test_host_input_tools.py   (or via pytest)
"""

import base64
import os
import sys

_MCP = os.path.join(os.path.dirname(__file__), "..", "mcp")
sys.path.insert(0, _MCP)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "host"))


def _load_tools():
    import types
    stub = types.ModuleType("mac_connection")
    stub.get_connection = lambda: None
    stub.MacConnection = object
    sys.modules.setdefault("mac_connection", stub)
    path = os.path.join(_MCP, "tools.py")
    src = open(path).read().replace("from .mac_connection import get_connection",
                                    "from mac_connection import get_connection")
    mod = types.ModuleType("abtools")
    mod.__file__ = os.path.abspath(path)
    exec(compile(src, path, "exec"), mod.__dict__)
    return mod


tools = _load_tools()
gi = tools.guest_input
# Captured BEFORE setup() swaps in the fake, so the surface comparison below
# has something real to compare against.
REAL_SESSION = gi.Session

# The live geometry on 2026-07-25; guest (0,0) -> host (605,132).
ORIGIN, TITLE_H, GUEST = (605, 104), 28, (1024, 768)
CALLS = []


class FakeSession:
    """Stands in for the real driver: same surface, records instead of clicking."""
    raise_on_enter = None

    def __init__(self, app=None, activate=True, dry_run=False,
                 keep_front=False):
        # The signature is copied from the real Session on purpose, and this
        # docstring's "same surface" claim went stale the moment keep_front was
        # added: every tool raised TypeError while the unit tests stayed green,
        # because a fake only fails where somebody asserts on it.
        CALLS.append(("session", app, activate, keep_front))

    def __enter__(self):
        if FakeSession.raise_on_enter:
            raise gi.InputError(FakeSession.raise_on_enter)
        return self

    def __exit__(self, *exc):
        return False

    def geometry(self):
        return {"app": "BasiliskII", "origin": ORIGIN, "window": (1024, 796),
                "guest_size": GUEST, "title_h": TITLE_H}

    def point(self, gx, gy):
        gi.check_in_bounds(gx, gy, GUEST)        # the real guard stays in play
        return gi.guest_to_host(ORIGIN, TITLE_H, gx, gy)

    def cliclick(self, args):
        CALLS.append(("cliclick", args))
        return ""

    def keyscript(self, script):
        CALLS.append(("keyscript", script))
        return ""


REAL_RELEASE = gi.release_menu_if_open
RELEASE_RESULT = [False]


def setup():
    CALLS.clear()
    FakeSession.raise_on_enter = None
    gi.Session = FakeSession
    RELEASE_RESULT[0] = False
    # never look at the real emulator from a unit test
    gi.release_menu_if_open = lambda s, tx, ty, item, **k: (
        CALLS.append(("release_check", tx, ty, tuple(item))) or RELEASE_RESULT[0])


def last_cliclick():
    return [c[1] for c in CALLS if c[0] == "cliclick"][-1]


# --- mac_host_click ---------------------------------------------------------
def test_click_maps_guest_to_host_and_reports_both():
    setup()
    r = tools.mac_host_click(18, 9)
    assert r["success"] is True
    assert r["guest"] == [18, 9]
    assert r["host"] == [623, 141]              # 605+18, 104+28+9
    assert "c:623,141" in last_cliclick()


def test_click_moves_before_clicking():
    setup()
    tools.mac_host_click(100, 200)
    args = last_cliclick()
    assert args[0].startswith("m:")             # settle the cursor first


def test_double_click_is_passed_through():
    setup()
    r = tools.mac_host_click(100, 200, count=2)
    assert r["count"] == 2
    assert last_cliclick().count("c:705,332") == 2


def test_modifier_list_becomes_a_held_chord():
    setup()
    r = tools.mac_host_click(10, 10, modifiers=["cmd", "shift"])
    assert r["modifiers"] == ["cmd", "shift"]
    assert "kd:cmd,shift" in last_cliclick()


def test_unknown_modifier_refuses_without_clicking():
    setup()
    r = tools.mac_host_click(10, 10, modifiers=["hyper"])
    assert r["success"] is False and "unknown modifier" in r["error"]
    assert not [c for c in CALLS if c[0] == "cliclick"]


def test_off_screen_point_refuses_without_clicking():
    setup()
    r = tools.mac_host_click(2000, 50)
    assert r["success"] is False
    assert "outside" in r["error"]
    assert not [c for c in CALLS if c[0] == "cliclick"]   # nothing happened


def test_a_driver_refusal_is_a_result_not_an_exception():
    setup()
    FakeSession.raise_on_enter = "BasiliskII is not frontmost ('Safari' is)"
    r = tools.mac_host_click(10, 10)
    assert r["success"] is False
    assert "not frontmost" in r["error"]


# --- mac_host_menu ----------------------------------------------------------
def test_menu_sends_one_gesture_with_both_points():
    setup()
    r = tools.mac_host_menu(18, 9, 70, 112)
    assert r["success"] is True
    args = last_cliclick()
    assert "dd:623,141" in args                 # press on the title
    assert args[-1] == "du:675,244"             # release on the item
    assert len([c for c in CALLS if c[0] == "cliclick"]) == 1   # ONE call


def test_menu_press_and_release_are_never_split():
    # Split across invocations the menu stays open, which starves the daemon.
    setup()
    tools.mac_host_menu(18, 9, 70, 112)
    args = last_cliclick()
    assert any(a.startswith("dd:") for a in args)
    assert any(a.startswith("du:") for a in args)


def test_menu_refuses_an_off_screen_item():
    setup()
    r = tools.mac_host_menu(18, 9, 70, 9999)
    assert r["success"] is False and "outside" in r["error"]
    assert not [c for c in CALLS if c[0] == "cliclick"]


def test_menu_via_waypoints_travel_inside_the_one_gesture():
    # 2026-11-30: a straight drag to a submenu item crosses other parent rows.
    setup()
    r = tools.mac_host_menu(18, 9, 70, 112, via=[[40, 50], [60, 50]])
    assert r["success"] is True and r["waypoints"] == [[40, 50], [60, 50]]
    args = last_cliclick()
    assert len([c for c in CALLS if c[0] == "cliclick"]) == 1
    assert args.index("dd:623,141") < args.index("m:645,182") < args.index("m:665,182") \
        < args.index("du:675,244")


def test_menu_refuses_an_off_screen_waypoint():
    setup()
    r = tools.mac_host_menu(18, 9, 70, 112, via=[[40, 9999]])
    assert r["success"] is False and "outside" in r["error"]
    assert not [c for c in CALLS if c[0] == "cliclick"]


def test_menu_refuses_a_malformed_waypoint():
    setup()
    r = tools.mac_host_menu(18, 9, 70, 112, via=[[40]])
    assert r["success"] is False
    assert not [c for c in CALLS if c[0] == "cliclick"]


# --- mac_host_screenshot ----------------------------------------------------
def test_screenshot_returns_the_shape_the_server_renders_as_an_image():
    setup()
    png = b"\x89PNG\r\n\x1a\n fake"

    def fake_capture(path, region=None, app=None, dry_run=False):
        with open(path, "wb") as fh:
            fh.write(png)
        CALLS.append(("capture", region))
        return path

    orig, gi.capture = gi.capture, fake_capture
    try:
        r = tools.mac_host_screenshot()
        assert r["success"] is True
        assert r["format"] == "png"                       # server keys off these
        assert base64.b64decode(r["image"]) == png
    finally:
        gi.capture = orig


def test_screenshot_region_is_passed_in_guest_coordinates():
    setup()

    def fake_capture(path, region=None, app=None, dry_run=False):
        with open(path, "wb") as fh:
            fh.write(b"x")
        CALLS.append(("capture", region))
        return path

    orig, gi.capture = gi.capture, fake_capture
    try:
        r = tools.mac_host_screenshot(region=[250, 80, 560, 420])
        assert r["region"] == [250, 80, 560, 420]
        assert ("capture", (250, 80, 560, 420)) in CALLS
    finally:
        gi.capture = orig


def test_malformed_region_is_rejected():
    setup()
    for bad in ([1, 2, 3], "nope", [1, 2, 3, "x"]):
        r = tools.mac_host_screenshot(region=bad)
        assert r["success"] is False
        assert "region must be" in r["error"]


def test_capture_failure_is_reported_not_raised():
    setup()

    def boom(path, region=None, app=None, dry_run=False):
        raise gi.InputError("no emulator process found")

    orig, gi.capture = gi.capture, boom
    try:
        r = tools.mac_host_screenshot()
        assert r["success"] is False and "no emulator" in r["error"]
    finally:
        gi.capture = orig


# --- registration -----------------------------------------------------------
def test_all_three_tools_are_registered():
    names = [t["name"] for t in tools.TOOLS]
    for n in ("mac_host_click", "mac_host_menu", "mac_host_screenshot",
              "mac_host_type", "mac_host_move"):
        assert n in names, f"{n} missing from TOOLS"
        assert n in tools.TOOL_HANDLERS, f"{n} missing from TOOL_HANDLERS"


def test_schemas_and_handlers_stay_in_sync():
    assert set(t["name"] for t in tools.TOOLS) == set(tools.TOOL_HANDLERS)
def test_the_fake_session_takes_what_the_real_one_takes():
    """The fake claims "same surface". It stopped being true once, silently:
    keep_front was added to the real Session and every tool raised TypeError
    while these tests stayed green. Compare the signatures instead of trusting
    the claim."""
    import inspect
    real = set(inspect.signature(REAL_SESSION.__init__).parameters)
    fake = set(inspect.signature(FakeSession.__init__).parameters)
    assert real == fake, f"real-only {real - fake}, fake-only {fake - real}"


def test_keep_front_reaches_the_driver():
    """A parameter the tool accepts and drops would report a saving nobody
    gets — 0.695 s per gesture, invisibly not taken."""
    setup()
    tools.mac_host_click(10, 10, keep_front=True)
    assert ("session", None, True, True) in CALLS, CALLS
    setup()
    tools.mac_host_menu(18, 9, 70, 112, keep_front=True)
    assert ("session", None, True, True) in CALLS, CALLS


# --- mac_host_type / mac_host_move (2026-12-01, lesson 1) ---------------------
def test_type_sends_text_then_key_on_the_real_keyboard():
    setup()
    r = tools.mac_host_type(text="SplashDemo", key="return")
    assert r["success"] is True
    args = last_cliclick()
    assert "t:SplashDemo" in args and not any(a.startswith("kp:") for a in args), \
        "cliclick kp: never reached Basilisk II (lesson 2)"
    assert "-w" in args, "keystrokes need a gap or a dialog drops some"
    kinds = [c[0] for c in CALLS if c[0] in ("cliclick", "keyscript")]
    assert kinds == ["cliclick", "keyscript"], "text first, then the key"
    assert CALLS[-1][1].endswith("key code 36")


def test_backspace_is_a_key_name():
    setup()
    assert tools.mac_host_type(key="backspace")["success"] is True
    assert CALLS[-1] == ("keyscript", 'tell application "System Events" to key code 51')


def test_menu_checks_that_the_menu_closed_and_reports_a_release():
    setup()
    r = tools.mac_host_menu(18, 9, 70, 112)
    assert ("release_check", 18, 9, (675, 244)) in CALLS     # item 605+70, 104+28+112
    assert "released_open_menu" not in r
    setup()
    RELEASE_RESULT[0] = True
    r = tools.mac_host_menu(18, 9, 70, 112)
    assert r["released_open_menu"] is True and "screenshot" in r["hint"]


def test_type_holds_modifiers_around_the_text():
    """pi on a Mac is option-p: the base key with the modifier held."""
    setup()
    tools.mac_host_type(text="p", modifiers=["option"])
    args = last_cliclick()
    assert args.index("kd:alt") < args.index("t:p") < args.index("ku:alt")


def test_type_refuses_non_ascii_without_touching_the_keyboard():
    setup()
    r = tools.mac_host_type(text="SplashDemo.\u03c0")
    assert r["success"] is False and "ASCII" in r["error"]
    assert not CALLS, "refused before any session (focus change) or keystroke"


def test_type_never_presses_esc():
    """Esc is the operator's stop key while a Session runs."""
    setup()
    r = tools.mac_host_type(key="escape")
    assert r["success"] is False and "stop key" in r["error"]
    assert not CALLS


def test_type_with_nothing_to_type_is_refused():
    setup()
    assert tools.mac_host_type()["success"] is False


def test_move_parks_the_pointer_without_clicking():
    setup()
    r = tools.mac_host_move(560, 450)
    assert r["success"] is True and r["host"] == [1165, 582]      # 605+560, 104+28+450
    args = last_cliclick()
    assert args == ["m:1165,582", "m:1165,582"], "the move twice: one alone is dropped on 10.15"
    assert not any(a.startswith(("c:", "dd:", "du:")) for a in args)


def test_move_refuses_an_off_screen_point():
    setup()
    r = tools.mac_host_move(5000, 10)
    assert r["success"] is False and not [c for c in CALLS if c[0] == "cliclick"]


def test_fb_screenshot_save_path_writes_the_file_and_drops_the_image():
    import tempfile
    png = b"\x89PNG\r\n\x1a\nfake"
    orig = tools.fb_export.capture_png
    tools.fb_export.capture_png = lambda region=None: (png, {"width": 10, "height": 10})
    try:
        d = tempfile.mkdtemp()
        out = os.path.join(d, "sub", "shot.png")
        r = tools.mac_fb_screenshot(region=[0, 0, 10, 10], save_path=out)
        assert r["success"] and r["saved"] == {"path": out, "bytes": len(png)}
        assert "image" not in r, "a documentation run should not pass every picture through the conversation"
        assert open(out, "rb").read() == png
        r = tools.mac_fb_screenshot(save_path=out, return_image=True)
        assert base64.b64decode(r["image"]) == png
        assert tools.mac_fb_screenshot(save_path="relative.png")["success"] is False
    finally:
        tools.fb_export.capture_png = orig


def test_the_new_host_tools_have_an_ssh_road_and_a_local_refusal():
    for n in ("mac_host_type", "mac_host_move"):
        assert n in tools.REMOTE_CAPABLE and n in tools.HOST_LOCAL_TOOLS


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
