"""launch_app: a failure names its result code; a "Launched" is checked against PROCLIST.

"Launched" only says the Process Manager accepted the program. Canvas 3.0 on
dev2019 (2026-12-09) was "Launched" and quit by itself over a time limit, and the
tool reported success. Now it reads the process list a moment later.

Run: python3 tests/test_launch_app.py
"""
import os
import sys
import types

_MCP = os.path.join(os.path.dirname(__file__), "..", "mcp")
sys.path.insert(0, _MCP)


def _load_tools():
    stub = types.ModuleType("mac_connection")
    stub.get_connection = lambda: None
    stub.MacConnection = object
    sys.modules["mac_connection"] = stub
    path = os.path.join(_MCP, "tools.py")
    src = open(path, encoding="utf-8").read().replace(
        "from .mac_connection import get_connection", "from mac_connection import get_connection")
    mod = types.ModuleType("abtools_launch")
    mod.__file__ = os.path.abspath(path)
    exec(compile(src, path, "exec"), mod.__dict__)
    return mod


tools = _load_tools()

BASE = [("Finder", "FNDR", "MACS", True), ("AppleBridge", "APPL", "ABrg", False),
        ("ToolServer", "APPL", "MPSX", False)]


def rows(procs):
    return "\r".join(f"{n}\t{t}\t{c}\t0\t8192\t1\t2\t3\t{1 if f else 0}" for n, t, c, f in procs) + "\r"


class FakeConn:
    def __init__(self, launch, lists):
        self.launch = launch          # (status, stdout, stderr)
        self.lists = list(lists)      # PROCLIST answers, in order
        self.sent = []

    def is_connected(self):
        return True

    def send_command(self, cmd, timeout=30.0):
        self.sent.append(cmd)
        if cmd.startswith("LAUNCH:"):
            return self.launch
        if cmd == "PROCLIST":
            return (0, rows(self.lists.pop(0)), "")
        return (0, "", "")


def run(conn, path="MeinMac:Apps:Canvas", **kw):
    tools.get_connection = lambda: conn
    return tools.launch_app(path, settle_seconds=kw.pop("settle_seconds", 0.01), **kw)


def test_a_failure_names_its_code():
    tools.mac_send_apple_event = lambda *a, **k: {"success": False, "error": "Mac not connected"}
    r = run(FakeConn((-1, "", "Launch failed -1727"), [BASE]))
    assert r["success"] is False and r["os_error"] == -1727
    assert "not an application" in r["error"], r["error"]
    assert r["finder_fallback"] == "Mac not connected", r
    r = run(FakeConn((-1, "", "Launch failed -43"), [BASE]))
    assert r["os_error"] == -43 and "file not found" in r["error"]


def test_an_unknown_code_keeps_the_daemons_text():
    r = run(FakeConn((-1, "", "Launch failed -9999"), [BASE]))
    assert r["os_error"] == -9999 and r["error"] == "Launch failed -9999"


def test_a_program_still_running_is_reported_in_front():
    after = [(n, t, c, False) for n, t, c, _ in BASE] + [("Canvas™ 3.0", "APPL", "DAD2", True)]
    r = run(FakeConn((0, "Launched", ""), [BASE, after]))
    assert r["success"] is True and r["running"] is True
    assert r["process"] == "Canvas™ 3.0" and r["front"] == "Canvas™ 3.0"


def test_a_program_that_quits_at_once_is_not_a_success():
    r = run(FakeConn((0, "Launched", ""), [BASE, BASE]))
    assert r["success"] is False and r["running"] is False and r["quit_after_launch"] is True
    assert "quit on its own" in r["error"]


def test_a_program_already_running_is_brought_to_front():
    r = run(FakeConn((0, "Launched", ""), [BASE, BASE]), path="MeinMac:MPW:ToolServer")
    assert r["success"] is True and r["already_running"] is True and r["process"] == "ToolServer"


def test_settle_zero_does_not_look():
    conn = FakeConn((0, "Launched", ""), [])
    r = run(conn, settle_seconds=0)
    assert r["success"] is True and "running" not in r
    assert conn.sent == ["LAUNCH:MeinMac:Apps:Canvas"]


def test_a_desk_accessory_opens_through_the_finder():
    """2026-12-18: LAUNCH of the Chooser ('dfil') failed -1727 on PocketShaver; a Finder odoc opened it."""
    sent = []
    def fake_ae(creator, cls, eid, **kw):
        sent.append((creator, cls, eid, kw.get("parameters"), kw.get("expect_reply")))
        return {"success": True, "status": 0}
    tools.mac_send_apple_event = fake_ae
    path = "Macintosh HD:Systemordner:Apple-Menü:Auswahl"
    r = run(FakeConn((-1, "", "Launch failed -1727"), [BASE]), path=path)
    assert r["success"] is True and r["via"] == "finder_odoc" and r["confirmed"] is False, r
    assert sent == [("MACS", "aevt", "odoc", '----:alias("%s")' % path, False)], sent


def test_other_codes_do_not_touch_the_finder():
    sent = []
    tools.mac_send_apple_event = lambda *a, **k: sent.append(a) or {"success": True}
    r = run(FakeConn((-1, "", "Launch failed -43"), [BASE]))
    assert r["success"] is False and sent == [], (r, sent)
    r = run(FakeConn((-1, "", "Launch failed -1727"), [BASE]), path='Disk:odd"name')
    assert r["success"] is False and sent == [] and "double quote" in r["finder_fallback"], r


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except Exception as e:                       # noqa: BLE001
            failed += 1
            print(f"FAIL {t.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
