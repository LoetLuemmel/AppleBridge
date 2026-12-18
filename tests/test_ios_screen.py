"""A guest on a USB-attached iOS device: its screen over USB (host/ios_screen.py, guests.conf usb=/screen=).

Verified live on 2026-12-18 against PocketShaver on the iPad Pro 10.5 (1600x1200 frame, guest 1112x834). Here no
device and no compiler: the tool's command line, its exit codes and the MCP routing are checked with a stub `run`.

Run: python3 tests/test_ios_screen.py
"""

import base64
import os
import subprocess
import sys
import tempfile

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "host"))
sys.path.insert(0, ROOT)
import ios_screen as S          # noqa: E402
import guests as G              # noqa: E402
from mcp import tools as T      # noqa: E402

UDID = "386dae5aac131b1d45bc71d1ec2555e7a7e61fe2"
ROW = f"ipad 9100 9101 hw usb={UDID} screen=1112x834"


class Done:
    def __init__(self, rc=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def _raises(fn, exc, fragment):
    try:
        fn()
    except exc as e:
        assert fragment in str(e), f"{fragment!r} not in {e}"
        return
    raise AssertionError("did not raise")


# --- the guest table ---------------------------------------------------------------------------------------------

def test_the_row_carries_the_device_and_the_guest_screen():
    g = G.parse(ROW)[0]
    assert g.hardware and g.usb_device == UDID and g.screen_size == (1112, 834)
    plain = G.parse("g4 9090 9091 hw boot=420")[0]
    assert plain.usb_device is None and plain.screen_size is None


def test_bad_values_are_refused_with_the_line():
    _raises(lambda: G.parse("ipad 9100 9101 hw usb=iPad"), G.GuestTableError, "line 1: usb=")
    _raises(lambda: G.parse("ipad 9100 9101 hw screen=1112*834"), G.GuestTableError, "<width>x<height>")


# --- the tool ----------------------------------------------------------------------------------------------------

def test_command_line_scales_then_crops():
    a = S.build_args("/b", "/o.png", UDID, (1112, 834), [10, 20, 300, 200])
    assert a == ["/b", "/o.png", UDID, "--size", "1112", "834", "--crop", "10", "20", "300", "200"]
    assert S.build_args("/b", "/o.png", UDID) == ["/b", "/o.png", UDID]


def test_parse_screen():
    assert S.parse_screen("1112x834") == (1112, 834)
    for bad in ("1112", "0x834", "axb", ""):
        _raises(lambda: S.parse_screen(bad), ValueError, "screen must be")


def test_the_binary_name_follows_the_source_so_an_edit_rebuilds():
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "x.swift")
        open(src, "w").write("print(1)\n")
        first = S.binary_path(src, d)
        open(src, "w").write("print(2)\n")
        assert S.binary_path(src, d) != first and os.path.dirname(first) == d


def test_a_built_tool_is_not_rebuilt_and_a_failed_build_says_why():
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "x.swift")
        open(src, "w").write("x\n")
        calls = []
        _raises(lambda: S.ensure_built(src, d, run=lambda a, **k: calls.append(a) or Done(1, err="error: boom")),
                S.IOSScreenError, "boom")
        open(S.binary_path(src, d), "w").close()
        assert S.ensure_built(src, d, run=lambda a, **k: calls.append(a)) == S.binary_path(src, d)
        assert len(calls) == 1


def test_no_device_names_the_usb_checks_and_drops_the_deprecation_chatter():
    err = ("2026-12-18 ipadshot WARNING: AVCaptureDeviceTypeExternal is deprecated for Continuity Cameras.\n"
           f"no USB screen-capture device matching {UDID} within 20 s; seen: none\n")
    _raises(lambda: S.capture(UDID, "/o", run=lambda a, **k: Done(2, err=err), binary="/b", sleep=lambda s: None),
            S.IOSScreenError, "within 20 s; seen: none - is the device attached by USB")


def test_a_region_needs_the_screen_size():
    _raises(lambda: S.capture(UDID, "/o", None, [0, 0, 1, 1], binary="/b"), S.IOSScreenError, "screen=")


def test_a_timeout_is_reported_not_raised_raw():
    def run(a, **k):
        raise subprocess.TimeoutExpired(a, 60)
    _raises(lambda: S.capture(UDID, "/o", run=run, binary="/b"), S.IOSScreenError, "no frame")


def test_a_miss_stands_back_then_searches_again_in_full():
    """Back-to-back captures alternated ok / miss (2026-12-18): a search during the post-capture gap keeps the
    iPad off the list. The first look is short, a miss is followed by a pause with NO process, then a full search."""
    calls, pauses = [], []

    def run(a, **k):
        calls.append(a)
        return Done(2, err="no USB screen-capture device matching x within 4 s; seen: none\n") if len(calls) == 1 \
            else Done(0, out="ok 1112x834")
    assert S.capture(UDID, "/o", run=run, binary="/b", sleep=pauses.append) == "ok 1112x834"
    assert calls[0][-2:] == ["--wait", str(S.FIRST_WAIT)] and "--wait" not in calls[1]
    assert pauses == [S.QUIET]


def test_a_present_device_is_taken_on_the_first_short_look():
    calls = []

    def run(a, **k):
        calls.append(a)
        return Done(0, out="ok")
    S.capture(UDID, "/o", run=run, binary="/b", sleep=lambda s: (_ for _ in ()).throw(AssertionError("no pause")))
    assert len(calls) == 1


# --- the MCP routing ---------------------------------------------------------------------------------------------

def test_mac_host_screenshot_on_a_usb_row_takes_the_device_screen_instead_of_refusing():
    table = G.parse(ROW + "\nfar 9010 9011 hw")
    load, cap = T.guest_table.load, T.ios_screen.capture
    seen = []

    def capture(device, out, screen=None, region=None):
        seen.append((device, screen, region))
        open(out, "wb").write(b"\x89PNG fake")
        return "300x200 from 1600x1200"
    T.guest_table.load, T.ios_screen.capture = (lambda path=None: table), capture
    try:
        r = T.call_tool("mac_host_screenshot", {"guest": "ipad", "region": [10, 20, 300, 200]})
        assert r["success"] and r["via"] == "usb" and base64.b64decode(r["image"]) == b"\x89PNG fake", r
        assert seen == [(UDID, (1112, 834), (10, 20, 300, 200))]
        far = T.call_tool("mac_host_screenshot", {"guest": "far"})      # a hw row without usb= is still refused
        assert far.get("refused") and not seen[1:], far
    finally:
        T.guest_table.load, T.ios_screen.capture = load, cap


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
