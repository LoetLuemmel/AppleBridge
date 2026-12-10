"""mac_set_clock / SETCLOCK (daemon 0.8d75, 2026-12-10).

The Duo's PRAM had lost the time (2026-11-22): it said 2 January 1904 and dated every file it
wrote that way, and setting it over the bridge took a copied MPW tool run through ToolServer.
Pinned here:
  - the host sends its LOCAL time as Mac seconds (since 1904, no time zone - the Mac keeps none);
  - an older daemon is never sent SETCLOCK: it would hand the verb to ToolServer, which answers
    STATUS:0 with nothing - a set clock that was never set;
  - the reply's numbers are read unsigned: 2026 is past 2^31 seconds since 1904;
  - a clock that does not read what was set is not a success.

Run: python3 tests/test_set_clock.py
"""
import calendar
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "host"))
from mcp import tools as T  # noqa: E402
import host_server  # noqa: E402


class Guest:
    def __init__(self, build="0.8d75", clock=3_000_000_000, sticks=True, hostfeat="cliptype,setclock"):
        self.build, self.clock, self.sticks, self.sent, self.hostfeat = build, clock, sticks, [], hostfeat

    def is_connected(self):
        return True

    def send_command(self, command, timeout=30.0):
        if command == "MACSTATUS":
            return 0, f"host_connected=1;hostfeat={self.hostfeat};build={self.build}", ""
        self.sent.append(command)
        if command.startswith("SETCLOCK:"):
            was, arg = self.clock, command[len("SETCLOCK:"):]
            if arg and self.sticks:
                self.clock = int(arg)
            extra = ";err=0" if arg else ""
            return 0, f"was={was};now={self.clock}{extra}", ""
        return 0, "", ""


def run(guest, **kw):
    keep = T.get_connection
    T.get_connection = lambda: guest
    try:
        return T.mac_set_clock(**kw)
    finally:
        T.get_connection = keep


def test_the_host_time_becomes_local_mac_seconds():
    t = 1_765_000_000.0                                  # an instant; its local wall clock decides the answer
    lt = time.localtime(t)
    wall = calendar.timegm(lt)                           # the local wall-clock time, read as if it were UTC
    assert T._mac_now(t) == wall + T.MAC_EPOCH_OFFSET
    assert T._mac_time_text(T._mac_now(t)) == time.strftime("%Y-%m-%d %H:%M:%S", lt)
    assert T._mac_time_text(0) == "1904-01-01 00:00:00"


def test_a_guest_stuck_in_1904_is_set_and_the_drift_reported():
    g = Guest(clock=86400)                               # 2 January 1904, the Duo
    r = run(g)
    assert r["success"] and r["guest_was"].startswith("1904-01-02"), r
    assert r["drift_seconds"] < -3_000_000_000 and g.sent[0].startswith("SETCLOCK:3")
    assert abs(g.clock - T._mac_now()) <= 2


def test_read_only_sends_no_number():
    g = Guest()
    r = run(g, read_only=True)
    assert r["success"] and g.sent == ["SETCLOCK:"] and "set_to" not in r and g.clock == 3_000_000_000


def test_an_older_daemon_is_never_sent_setclock():
    g = Guest(build="0.8d74")
    r = run(g)
    assert not r["success"] and "0.8d75" in r["error"] and g.sent == []



def test_a_new_daemon_behind_an_old_host_server_is_not_sent_setclock():
    # the Duo, 2026-12-10: daemon 0.8d75, its agent still the old host server -> an empty STATUS:0 from ToolServer
    g = Guest(hostfeat="cliptype")
    r = run(g)
    assert not r["success"] and "host server" in r["error"] and g.sent == [], r


def test_the_host_server_announces_what_it_routes():
    assert {"cliptype", "setclock"} <= set(host_server.HOST_FEATURES)

def test_a_clock_that_does_not_take_the_time_is_not_a_success():
    r = run(Guest(sticks=False), seconds=3_500_000_000)
    assert not r["success"] and "after setting" in r["error"], r



def test_basilisk_refusing_another_time_is_explained():
    class Basilisk(Guest):                               # dev2019, 2026-12-10: SetDateTime(2031) -> -86
        def send_command(self, command, timeout=30.0):
            if command.startswith("SETCLOCK:") and command != "SETCLOCK:":
                self.sent.append(command)
                return -86, f"was={self.clock};now={self.clock};err=-86", ""
            return super().send_command(command, timeout)
    r = run(Basilisk(), seconds=3_500_000_000)
    assert not r["success"] and "clkWrErr" in r["error"] and "Basilisk" in r["error"], r

def test_seconds_outside_the_mac_range_are_refused():
    g = Guest()
    assert not run(g, seconds=2 ** 32)["success"] and g.sent == []


def test_the_verb_is_routed_on_the_host():
    assert host_server.looks_like_verb("SETCLOCK:3850000000") or "SETCLOCK:" in host_server.ROUTED_VERBS


def test_the_daemon_prints_the_clock_unsigned():
    src = open(os.path.join(ROOT, "mac", "src", "main.c"), encoding="mac_roman").read()
    body = src[src.index("static Boolean SetClockVerb("):src.index("static void StatVerb(")]
    assert re.search(r"StatUDec\(b, was\)", body) and re.search(r"StatUDec\(b, now\)", body)
    assert "SetDateTime(secs)" in body


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except (AssertionError, ValueError, KeyError) as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e!r}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
