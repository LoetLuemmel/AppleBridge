"""`success: true` must come from the lower layer's answer, not from silence.

An outside comment on the loop draft (2026-08-05) asked one searchable question
of the whole tool surface:

    Where does a `success: true` arise from the ABSENCE of an exception rather
    than from an answer of the layer below?

Three instances of that class had turned up that day by accident — a discarded
`keyErrorNumber`, `STATUS:0` mistaken for a successful build, a missing file
read as an empty one. This is the fourth, and the first found by *looking*.

`mac_reboot` and `mac_shutdown` read `status` and threw it away. A dropped
connection is genuine evidence there — the guest is going down, so the socket
must die — but a REPLY with a non-zero status is the opposite: the daemon
answered, and it said no.

The second half of this file is the audit itself, kept as a test so the question
gets asked again on every run instead of once in a comment.

Run: python3 tests/test_success_from_a_reply.py   (or via pytest)
"""

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..")))
sys.path.insert(0, os.path.join(HERE, "..", "host"))
from mcp import tools  # noqa: E402

TOOLS_SRC = os.path.join(HERE, "..", "mcp", "tools.py")

# Verbs whose reply the caller cannot second-guess, so their handler MUST branch
# on the status it was given. Extend this list when a verb joins them; that is
# cheaper than rediscovering the class a fifth time.
STATUS_BEARING = ("mac_reboot", "mac_shutdown")


class FakeConn:
    def __init__(self, reply):
        self.reply = reply
        self.sent = []

    def is_connected(self):
        return True

    def send_command(self, command, timeout=30.0):
        self.sent.append(command)
        return self.reply


def call(fn, reply, **kw):
    tools.get_connection = lambda: FakeConn(reply)
    return fn(**kw)


# --- the defect -------------------------------------------------------------
def test_a_refused_reboot_is_not_a_success():
    r = call(tools.mac_reboot, (-1, "", "REBOOT refused"))
    assert r["success"] is False, r
    assert "refused" in (r.get("error") or "")


def test_a_refused_shutdown_is_not_a_success():
    r = call(tools.mac_shutdown, (-1, "", ""))
    assert r["success"] is False, r
    assert "SHUTDOWN" in (r.get("error") or "")


def test_an_accepted_reboot_is_still_a_success():
    """The other half. Reporting failure for a reboot that worked would be the
    same mistake pointing the other way."""
    assert call(tools.mac_reboot, (0, "Reboot", ""), wait_seconds=0)["success"] is True


def test_a_dropped_connection_is_still_evidence_of_a_reboot():
    """A dead socket is exactly what a restart looks like from here — this is
    the one place where the absence of an answer IS the answer, and it must not
    be swept away with the rest."""
    class Dying(FakeConn):
        def send_command(self, command, timeout=30.0):
            raise OSError("connection reset")
    tools.get_connection = lambda: Dying(None)
    r = tools.mac_reboot(wait_seconds=0)
    assert r["success"] is True and "dropped" in r["message"]



# --- a request is not a restart (ledger: the Duo, 2026-11) -------------------
class Guest:
    """The control port as the host server answers it: REBOOT/SHUTDOWN, and MACSTATUS from a scripted history -
    one (connected, link_generation, uptime) per look; the last one repeats."""

    def __init__(self, history, reply=(0, "Reboot requested", "")):
        self.history, self.reply, self.looks = list(history), reply, 0

    def is_connected(self):
        return True

    def send_command(self, command, timeout=30.0):
        if command != "MACSTATUS":
            return self.reply
        up, gen, uptime = self.history[min(self.looks, len(self.history) - 1)]
        self.looks += 1
        return 0, f"host_connected={int(up)};link_epoch=ab12;link_generation={gen};uptime={uptime}", ""


def run_with(history, fn, **kw):
    clock = [0.0]
    run_with.g = Guest(history)
    tools.get_connection = lambda: run_with.g
    keep = tools._sleep, tools._clock
    tools._sleep = lambda s: clock.__setitem__(0, clock[0] + s)
    tools._clock = lambda: clock[0]
    try:
        return fn(**kw)
    finally:
        tools._sleep, tools._clock = keep
        del run_with.g


def test_a_reboot_is_confirmed_by_a_new_daemon_on_a_new_link():
    # before: link 4, daemon up for an hour; then down; then link 5 with a daemon 30 s old
    r = run_with([(1, 4, 3600), (0, 4, 3600), (0, 4, 3600), (1, 5, 30)], tools.mac_reboot, wait_seconds=150)
    assert r["success"] and r["confirmed"] and r["link_id"] == "ab12:5" and r["daemon_uptime_seconds"] == 30, r


def test_a_cancelled_restart_is_not_a_success():
    # the Duo case from the other side: the link never drops, the same daemon keeps answering
    r = run_with([(1, 4, 3600 + i * 3) for i in range(80)], tools.mac_reboot, wait_seconds=30)
    assert not r["success"] and "did not go down" in r["error"], r


def test_a_guest_that_goes_down_and_stays_away_is_not_a_success():
    r = run_with([(1, 4, 3600), (0, 4, 3600)], tools.mac_reboot, wait_seconds=30)
    assert not r["success"] and "no new daemon came back" in r["error"], r


def test_a_redial_by_the_same_daemon_is_not_a_restart():
    # a new link, but the daemon's uptime kept growing: the network dropped, the Mac did not restart
    r = run_with([(1, 4, 3600), (0, 4, 3600), (1, 5, 3640)], tools.mac_reboot, wait_seconds=30)
    assert not r["success"] and not r["confirmed"], r
    assert not tools._restart_evidence({"up": True, "link_id": "e:4", "uptime": 3600},
                                       {"up": True, "link_id": "e:5", "uptime": 3640}, 40)


def test_a_shutdown_is_confirmed_when_the_link_goes_down_and_refused_when_it_stays():
    r = run_with([(1, 4, 3600), (1, 4, 3603), (0, 4, 3603)], tools.mac_shutdown, wait_seconds=60)
    assert r["success"] and r["confirmed"], r
    r = run_with([(1, 4, 3600)], tools.mac_shutdown, wait_seconds=20)
    assert not r["success"] and "still connected" in r["error"], r


def test_the_link_helpers_read_macstatus():
    run_with.g = Guest([(1, 7, 12)])
    tools.get_connection = lambda: run_with.g
    try:
        assert tools._link() == {"up": True, "link_id": "ab12:7", "uptime": 12}
    finally:
        del run_with.g
    keep = tools._sleep, tools._clock
    tools._sleep, tools._clock = (lambda s: None), (lambda: 0.0)
    try:
        run_with.g = Guest([(0, 7, 12)])
        tools.get_connection = lambda: run_with.g
        w = tools._await_link({"up": True, "link_id": "ab12:7", "uptime": 12}, 10, "down")
        assert w["seen"] and w["went_down"]
    finally:
        tools._sleep, tools._clock = keep
        del run_with.g

# --- the audit, kept as a test so it is asked again -------------------------
def _functions_returning_success_true(src):
    """-> {name: body} for every tool handler that can answer success: True."""
    out = {}
    for chunk in re.split(r"\ndef ", src)[1:]:
        name = chunk.split("(")[0]
        if '"success": True' in chunk:
            out[name] = chunk
    return out


def test_every_verb_that_gets_a_status_branches_on_it():
    """The audit question, asked mechanically.

    Deliberately narrow: it checks the handlers that send a verb AND are known
    to receive a meaningful status. A blanket rule over every tool would be
    noise — `mac_build` verifies by `Exists` rather than by status, and calling
    that a defect is how a guard earns its way to being switched off.
    """
    src = open(TOOLS_SRC, encoding="utf-8").read()
    bodies = _functions_returning_success_true(src)
    missing = []
    for name in STATUS_BEARING:
        body = bodies.get(name, "")
        if not re.search(r"if\s+status\s*!=\s*0", body):
            missing.append(name)
    assert not missing, f"answer a status and ignore it: {missing}"


def test_the_audit_can_fail():
    """A guard only ever seen passing is untested. This proves the matcher does
    catch a handler that ignores its status."""
    fake = {"mac_reboot": 'def mac_reboot():\n    return {"success": True}\n'}
    assert not re.search(r"if\s+status\s*!=\s*0", fake["mac_reboot"])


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
