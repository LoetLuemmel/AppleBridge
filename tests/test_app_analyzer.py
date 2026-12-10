"""host/app_analyzer.py + mac_app_analyze + mac_menu_front by name - aete phase 8 (2026-12-10).

Pins, each from dev2019 that day:
  - MENU parsing: Command keys, submenus ($1B), disabled items, the Apple menu's title ($14), a menu the
    program fills at run time (SimpleText's Font) marked so - not reported as a menu without commands;
  - a name in two menus is refused with candidates (ResEdit: 'Gray Background' in three);
  - the probe sends a control event first and stops when it times out (ResEdit in its Open dialog) or when
    the program goes away (Note Pad quit after an odoc - which is why odoc and oapp are not probed);
  - a menu command is refused while another program is in front (a Cmd-N meant for SimpleText opened
    ResEdit's New dialog), and an item with a Command key goes by that key, with no patch;
  - without Route B installed, mac_menu_front stops before it presses a menu title for nothing.

Run: python3 tests/test_app_analyzer.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "host")]
import app_analyzer as A  # noqa: E402


def pstr(s):
    b = s.encode("mac_roman")
    return bytes([len(b)]) + b


def menu(mid, title, items, enable=0xFFFFFFFF):
    out = mid.to_bytes(2, "big", signed=True) + bytes(8) + enable.to_bytes(4, "big") + pstr(title)
    for it in items:
        name, key, mark = (it + (None, None))[:3] if isinstance(it, tuple) else (it, None, None)
        out += pstr(name) + bytes([0, ord(key) if isinstance(key, str) else (key or 0), mark or 0, 0])
    return out + b"\x00"


FILE = menu(129, "File", [("New", "N"), ("Open…", "O"), "-", ("Close", "W"), "Save As…",
                          ("Recent", A.HIER, 140)], enable=0xFFFFFFFF & ~(1 << 5))
APPLEM = menu(128, "\x14", ["About SimpleText…", "-"])
FONT = menu(131, "Font", [])
COLOR1 = menu(10, "Color", ["Blue", "Red"])
COLOR2 = menu(11, "Labels", ["Blue", "None"])


def test_menu_items_keys_submenus_and_enabled():
    m = A.parse_menu(FILE)
    assert m["id"] == 129 and m["title"] == "File"
    names = [i["name"] for i in m["items"]]
    assert names == ["New", "Open…", "-", "Close", "Save As…", "Recent"]
    assert m["items"][0]["key"] == "N" and "key" not in m["items"][4]
    assert m["items"][5]["submenu"] == 140 and "key" not in m["items"][5]
    assert m["items"][0]["enabled"] and not m["items"][4]["enabled"]      # bit 5 cleared = item 5
    assert A.parse_menu(APPLEM)["title"] == A.APPLE


def test_menu_bar_order_runtime_menus_and_commands():
    res = {"MENU": [(r, None, b) for r, b in ((131, FONT), (129, FILE), (128, APPLEM), (10, COLOR1))],
           "MBAR": [(128, None, (3).to_bytes(2, "big") + b"".join(i.to_bytes(2, "big") for i in (128, 129, 131)))]}
    ms = A.menus(res)
    assert [m["id"] for m in ms] == [128, 129, 131, 10]
    assert all(m.get("in_menu_bar") for m in ms[:3]) and not ms[3].get("in_menu_bar")


def test_routes_prefer_the_command_key():
    m = A.parse_menu(FILE)
    assert A.route(m, m["items"][0]) == {"tool": "mac_menu", "args": {"key": "n"},
                                         "needs": A.route(m, m["items"][0])["needs"]}
    r = A.route(m, m["items"][4])
    assert r["tool"] == "mac_menu_front" and r["args"] == {"menu_id": 129, "item": 5}


def test_find_items_ignores_case_and_ellipsis_and_reports_ambiguity():
    ms = [A.parse_menu(b) for b in (FILE, APPLEM, COLOR1, COLOR2)]
    (m, it), = A.find_items(ms, "file", "open...")
    assert (m["id"], it["item"]) == (129, 2)
    assert len(A.find_items(ms, None, "blue")) == 2                    # ResEdit's 'Color' menus
    assert len(A.find_items(ms, "Labels", "Blue")) == 1
    assert A.find_items(ms, "apple", "About SimpleText")[0][0]["id"] == 128
    assert A.find_items(ms, "Edit", "New") == []


def test_size_aedt_mbar_and_verdicts():
    s = A.parse_size((0x5880 | A.HLE_AWARE).to_bytes(2, "big") + (512 * 1024).to_bytes(4, "big")
                     + (192 * 1024).to_bytes(4, "big"))
    assert s["isHighLevelEventAware"] and s["canBackground"] and s["preferred_kb"] == 512
    assert not A.parse_size((0x5880).to_bytes(2, "big"))["isHighLevelEventAware"]
    assert A.parse_aedt(b"aevtodoc" + (5).to_bytes(4, "big") + b"corecrel" + (100).to_bytes(4, "big")) == \
        [{"code": "aevt/odoc", "command": 5}, {"code": "core/crel", "command": 100}]
    assert A.verdict(False, False, False, 9).startswith("deaf")
    assert "aedt" in A.verdict(True, False, True, 9) and A.verdict(True, True, False, 0).startswith("scriptable")


def fake(answers):
    sent = []

    def send(cls, eid):
        sent.append(f"{cls}/{eid}")
        return answers.get(f"{cls}/{eid}", -1708)
    return send, sent


def test_probe_finds_undeclared_handlers_and_never_sends_unsafe_events():
    send, sent = fake({"core/getd": -1728, "misc/dosc": -1701})
    r = A.probe_events(send, declared=("core/getd",))
    assert r["control"] == "not handled" and sent[0] == "zzzz/zzzz"
    assert r["undeclared_handled"] == ["misc/dosc"]
    unsafe = {"aevt/oapp", "aevt/odoc", "aevt/pdoc", "aevt/quit", "core/clos", "core/save", "core/delo",
              "core/crel", "ascr/gdte"}
    assert not unsafe & {f"{c}/{e}" for c, e, _n in A.SAFE_PROBES}


def test_probe_stops_on_a_silent_control_or_a_vanished_program():
    send, sent = fake({"zzzz/zzzz": -1712})
    r = A.probe_events(send)
    assert r["control"] == "no answer" and sent == ["zzzz/zzzz"] and "modal" in r["stopped"]
    send, sent = fake({"core/setd": -600})
    r = A.probe_events(send)
    assert len(r["events"]) == 2 and "core/setd" in r["stopped"]
    send, sent = fake({"zzzz/zzzz": 0})
    assert "wildcard" in A.probe_events(send)["stopped"]


def test_menu_front_by_name_refuses_another_front_program_and_uses_the_key():
    from mcp import tools as T
    analysis = {"path": "MeinMac:SimpleText", "creator": "ttxt",
                "menus": [A.parse_menu(FILE), A.parse_menu(COLOR1), A.parse_menu(COLOR2)]}
    keep = (T._analysis, T._proclist, T.mac_menu, T.get_connection, T._inject)
    pressed = []
    T._analysis = lambda program, refresh=False: (analysis, None)
    T.get_connection = lambda: None
    T.mac_menu = lambda key=None, **k: pressed.append(key) or {"success": True}
    try:
        T._proclist = lambda c: [("ResEdit", "APPL", "RSED", True), ("SimpleText", "APPL", "ttxt", False)]
        r = T.mac_menu_front(program="ttxt", name="New")
        assert not r["success"] and r["front"] == "ResEdit" and pressed == []
        T._proclist = lambda c: [("SimpleText", "APPL", "ttxt", True)]
        r = T.mac_menu_front(program="ttxt", name="new")
        assert r["success"] and pressed == ["n"] and r["resolved"]["menu_id"] == 129
        r = T.mac_menu_front(program="ttxt", name="Blue")
        assert not r["success"] and len(r["candidates"]) == 2
        # no Command key and no Route B: stop before any trigger
        T._inject = lambda verb, d: {"message": "not installed" if verb == "MSREAD" else "OpenResFile failed",
                                     "success": True}
        r = T.mac_menu_front(program="ttxt", title="Labels", name="Blue")
        assert not r["success"] and "not installed" in r["error"] and r["resolved"]["menu_id"] == 11
    finally:
        T._analysis, T._proclist, T.mac_menu, T.get_connection, T._inject = keep


def test_analyze_reads_a_whole_fork_through_ranges():
    import base64
    import macbinary
    sys.path.insert(0, os.path.join(ROOT, "tests"))
    from test_rsrc_extract import build_fork
    size = (0x5880 | A.HLE_AWARE).to_bytes(2, "big") + bytes(8)
    mbar = (2).to_bytes(2, "big") + (128).to_bytes(2, "big") + (129).to_bytes(2, "big")
    fork = build_fork([("SIZE", -1, None, size), ("MENU", 128, None, APPLEM), ("MENU", 129, "File menu", FILE),
                       ("MENU", 131, None, FONT), ("MBAR", 128, None, mbar), ("CODE", 0, None, b"\0" * 8)])
    asked = []

    def send(cmd, _t):
        _v, off, ln, path = cmd.split(":", 3)
        asked.append((int(off), int(ln)))
        part = fork[int(off):int(off) + int(ln)]
        return 0, base64.b64encode(macbinary.encode(b"", part, type_="APPL", creator="ttxt")).decode(), ""
    meta, res, types = A.read_all(send, "MeinMac:T", ("MENU", "MBAR"))
    assert meta["creator"] == "ttxt" and dict(types)["MENU"] == 3 and "CODE" in dict(types)
    assert [(r, n) for r, n, _b in res["MENU"]] == [(128, None), (129, "File menu"), (131, None)]
    a = A.analyze(send, "MeinMac:T")
    assert a["apple_events"] and a["dictionary"] is None and a["aedt"] == [] and a["menu_bar_known"]
    assert [m["id"] for m in a["menus"]] == [128, 129, 131] and "runtime" in a["menus"][2]
    names = [(c["menu"], c["item"]) for c in a["menu_commands"]]
    assert ("File", "New") in names and ("File", "-") not in names and ("File", "Recent") not in names
    assert a["verdict"].startswith("receives Apple Events")
    assert A.read_all(lambda c, t: (-1, "", ""), "x", ("MENU",)) is None


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except (AssertionError, ValueError, KeyError, TypeError) as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e!r}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
