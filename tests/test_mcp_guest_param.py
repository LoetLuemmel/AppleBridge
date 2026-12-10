"""The MCP `guest` parameter (D-028 phase 4): one MCP server for every guest of host/guests.conf.

No guests, no table on disk: the table is stubbed and the connection is a fake that records which control port the
call reached. That port is the whole contract - every tool reaches the bridge through get_connection().

Run: python3 tests/test_mcp_guest_param.py
"""

import os
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
from mcp import mac_connection as C, tools as T  # noqa: E402

TABLE = T.guest_table.parse("dev 9000 9001 -\nfar 9010 9011 u@192.0.2.1 /x\n"
                            "c2 9030 9031 u@192.0.2.4 /c2 (docker)  restart=shutdown")


class FakeConn:
    def __init__(self):
        self.ports = []
        self.last_notes = None

    def is_connected(self):
        return True

    def send_command(self, command, timeout=30.0):
        if command == "MACSTATUS":                       # mac_reboot's look at the link, not a command sent
            return 0, "", ""
        self.ports.append(C.current_port())
        return 0, "ok", ""


def with_stubs(fn):
    def run():
        conn, load, handlers = FakeConn(), T.guest_table.load, dict(T.TOOL_HANDLERS)
        T.guest_table.load = lambda path=None: TABLE
        get = T.get_connection
        T.get_connection = lambda: conn
        try:
            fn(conn)
        finally:
            T.guest_table.load, T.get_connection = load, get
            T.TOOL_HANDLERS.clear(); T.TOOL_HANDLERS.update(handlers)
    run.__name__ = fn.__name__
    return run


def test_every_tool_but_the_reference_lookups_takes_a_guest():
    have = {t["name"] for t in T.TOOLS if "guest" in t["inputSchema"].get("properties", {})}
    assert have == {t["name"] for t in T.TOOLS} - T.NO_GUEST_PARAM, sorted(have)
    assert all("guest" not in t["inputSchema"].get("required", []) for t in T.TOOLS), "the parameter is optional"


@with_stubs
def test_a_named_guest_reaches_its_own_control_port_and_only_for_that_call(conn):
    T.call_tool("mpw_execute", {"command": "Echo a", "guest": "far"})
    T.call_tool("mpw_execute", {"command": "Echo b"})
    assert conn.ports == [9011, C.DEFAULT_PORT], conn.ports
    assert C.current_port() == C.DEFAULT_PORT


@with_stubs
def test_the_result_says_which_guest_answered(conn):
    r = T.call_tool("mpw_execute", {"command": "Echo a", "guest": "far"})
    assert r.get("guest") == "far", r
    assert "guest" not in T.call_tool("mpw_execute", {"command": "Echo a"})


@with_stubs
def test_an_unknown_guest_is_an_error_naming_the_table_and_runs_nothing(conn):
    r = T.call_tool("mpw_execute", {"command": "Echo a", "guest": "nobody"})
    assert not r["success"] and "dev, far, c2" in r["error"], r
    assert conn.ports == []


@with_stubs
def test_host_local_tools_are_refused_per_call_for_a_guest_on_another_machine(conn):
    """the ones that act on THIS Mac only (AppleScript, the stack probe, the Route-B trigger) stay refused"""
    called = []
    T.TOOL_HANDLERS["run_applescript"] = lambda **kw: called.append(kw) or {"success": True}
    r = T.call_tool("run_applescript", {"script": "x", "guest": "far"})
    assert r.get("refused") and "'far' runs on another machine" in r["error"] and not called, r
    r = T.call_tool("run_applescript", {"script": "x", "guest": "dev"})
    assert r.get("success") and called == [{"script": "x"}], (r, called)


@with_stubs
def test_gestures_and_frames_of_a_guest_with_ssh_run_on_its_own_machine(conn):
    """host click, menu, screenshot and fb screenshot go to the row's ssh target for that call, then back"""
    seen = []
    for name in T.REMOTE_CAPABLE:
        T.TOOL_HANDLERS[name] = lambda _n=name, **kw: seen.append((_n, T.guest_remote.TARGET)) or {"success": True}
    before = T.guest_remote.TARGET
    r = T.call_tool("mac_host_click", {"x": 1, "y": 1, "guest": "far"})
    assert r.get("success") and r.get("via") == "ssh u@192.0.2.1" and r.get("guest") == "far", r
    assert seen == [("mac_host_click", "u@192.0.2.1")] and T.guest_remote.TARGET == before, (seen, before)
    T.call_tool("mac_fb_screenshot", {"guest": "far"})
    T.call_tool("mac_host_click", {"x": 1, "y": 1, "guest": "dev"})   # the local guest: this Mac, no ssh
    assert seen[1:] == [("mac_fb_screenshot", "u@192.0.2.1"), ("mac_host_click", before)], seen


def test_without_a_table_a_named_guest_is_explained_not_guessed():
    load = T.guest_table.load
    T.guest_table.load = lambda path=None: []
    try:
        r = T.call_tool("mpw_execute", {"command": "Echo a", "guest": "far"})
    finally:
        T.guest_table.load = load
    assert not r["success"] and "single-guest" in r["error"], r


def test_the_reference_lookups_ignore_no_argument_they_do_not_have():
    assert "guest" not in T.TOOL_HANDLERS["mac_toolbox_lookup"].__code__.co_varnames


def test_the_pass_at_k_loop_compiles_on_the_named_guest():
    src = open(os.path.join(ROOT, "mcp", "tools.py")).read()
    body = src[src.index("def mac_generate_compilable"):src.index("TOOL_HANDLERS = {")]
    assert "APPLEBRIDGE_CTRL_PORT=str(current_port())" in body and "env=env" in body


@with_stubs
def test_mac_reboot_is_refused_for_a_guest_marked_restart_shutdown_and_sends_nothing(conn):
    """2026-12-04: a warm restart after an update hung the odroid-c2 container; it must be powered off instead"""
    r = T.call_tool("mac_reboot", {"guest": "c2"})
    assert not r["success"] and r.get("refused") and "mac_shutdown" in r["error"], r
    assert conn.ports == [], conn.ports


@with_stubs
def test_force_reboots_a_restart_shutdown_guest_and_is_not_passed_to_the_handler(conn):
    r = T.call_tool("mac_reboot", {"guest": "c2", "force": True, "wait_seconds": 0})
    assert r["success"] and conn.ports == [9031], (r, conn.ports)
    r = T.call_tool("mac_reboot", {"guest": "far", "force": False, "wait_seconds": 0})      # an ordinary guest: force is harmless
    assert r["success"] and conn.ports == [9031, 9011], (r, conn.ports)


@with_stubs
def test_an_ordinary_guest_reboots_as_before(conn):
    assert T.call_tool("mac_reboot", {"guest": "far", "wait_seconds": 0})["success"] and conn.ports == [9011]


@with_stubs
def test_mac_update_daemon_names_mac_shutdown_as_the_next_step_for_a_restart_shutdown_guest(conn):
    T.TOOL_HANDLERS["mac_update_daemon"] = lambda **kw: {
        "success": True, "next": "call mac_reboot to activate, then verify the daemon's vers"}
    r = T.call_tool("mac_update_daemon", {"guest": "c2", "host_path": "/x"})
    assert "mac_shutdown" in r["next"] and "mac_reboot" not in r["next"] and r["restart"] == "shutdown", r
    r = T.call_tool("mac_update_daemon", {"guest": "far", "host_path": "/x"})
    assert r["next"].startswith("call mac_reboot") and "restart" not in r, r


def test_mac_reboot_declares_force():
    schema = next(t for t in T.TOOLS if t["name"] == "mac_reboot")["inputSchema"]
    assert schema["properties"]["force"]["type"] == "boolean" and "force" not in schema.get("required", [])

def test_boot_option_sets_the_reboot_wait_unless_the_call_gives_one():
    """G4, 2026-12-10: native OS 9 dialled back after ~5 min; mac_reboot called the restart failed at 152 s."""
    g4 = T.guest_table.parse("g4 9090 9091 hw boot=420")[0]
    args = {}
    assert T._restart_policy_refusal("mac_reboot", g4, args) is None and args["wait_seconds"] == 420.0
    args = {"wait_seconds": 30}
    T._restart_policy_refusal("mac_reboot", g4, args)
    assert args["wait_seconds"] == 30
    args = {}
    T._restart_policy_refusal("mac_reboot", TABLE[0], args)
    assert "wait_seconds" not in args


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
