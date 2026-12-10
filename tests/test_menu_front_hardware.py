"""mac_menu_front on real hardware: a `hw` row is routed to the daemon's own click, not refused.

Route B (the ABMenuInit boot INIT's global MenuSelect patch) returns the armed item WITHOUT the tracking loop, so
the front application only has to CALL MenuSelect. On a real Mac there is no host pointer, but a mouse-down in the
menu bar from the event queue is enough for that (2026-12-05, the SE/30: the About box was graded "absent" only
because the trigger was host-only). These tests pin the routing and the verbs; the live proof is on the machine.

Run: python3 tests/test_menu_front_hardware.py   (or via pytest)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from test_input_modifiers import _load_tools  # noqa: E402

tools = _load_tools()


class _Row:
    def __init__(self, hardware, local=False):
        self.name, self.ctrl_port, self.ssh = "se30", 9061, None
        self.hardware, self.local, self.restart = hardware, local, "reboot"


def _run(row, **args):
    """call_tool with a stubbed guest table and daemon; returns (result, verbs sent)."""
    sent, hits = [], {"n": 0}

    def inject(verb, label):
        sent.append(verb)
        if verb.startswith("CLICK:"):
            hits["n"] += 1                      # the click made the front app call MenuSelect
        if verb == "MSREAD":
            return {"success": True, "message": f"blk=00004140 armed=0 calls={hits['n']} hits={hits['n']} "
                                                f"lastRes=00800001"}
        return {"success": True, "message": "ok"}

    saved = tools._inject, tools.resolve_guest, tools.time.sleep
    tools._inject, tools.resolve_guest, tools.time.sleep = inject, (lambda n: (row, None)), (lambda s: None)
    try:
        return tools.call_tool("mac_menu_front", dict(args, guest="se30")), sent
    finally:
        tools._inject, tools.resolve_guest, tools.time.sleep = saved


def test_hardware_row_is_not_refused_and_clicks_through_the_daemon():
    r, sent = _run(_Row(hardware=True), menu_id=128, item=1)
    assert not r.get("refused"), r
    assert r["trigger"] == "synthetic"
    assert "MSINSTALL" in sent and "MSDRIVE:128:1" in sent
    assert "CLICK:45:10" in sent                       # a menu-bar click, through the daemon
    assert r["success"] and r["fired"] and r["last_result_hex"] == "00800001"


def test_a_remote_emulator_row_is_still_refused():
    """A Basilisk on another Mac has a host pointer there; this Mac's cliclick would hit the wrong window."""
    r, sent = _run(_Row(hardware=False), menu_id=128, item=1)
    assert r.get("refused"), r
    assert not sent


def test_a_finder_fmnu_id_is_refused_with_the_run_time_id():
    """SE/30, 2026-12-10: (1251, 1) fired and the Finder ignored it; (256, 1) opened About This Macintosh."""
    saved = tools._proclist, tools.get_connection
    tools._proclist = lambda c: [("Finder", "FNDR", "MACS", True), ("AppleBridge", "APPL", "ABrg", False)]
    tools.get_connection = lambda: None
    try:
        r, sent = _run(_Row(hardware=True), menu_id=1251, item=1)
    finally:
        tools._proclist, tools.get_connection = saved
    assert not r["success"] and "256" in r["error"], r
    assert not any(v.startswith("MSDRIVE") for v in sent)


def test_a_high_id_in_another_program_still_fires():
    saved = tools._proclist, tools.get_connection
    tools._proclist = lambda c: [("TBGui", "APPL", "TBgi", True)]
    tools.get_connection = lambda: None
    try:
        r, sent = _run(_Row(hardware=True), menu_id=1251, item=1)
    finally:
        tools._proclist, tools.get_connection = saved
    assert "MSDRIVE:1251:1" in sent, r



if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)
