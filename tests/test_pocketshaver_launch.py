"""host/tools/pocketshaver_launch.py: the parts that decide, run on canned device output - no iPad, no Xcode.

2026-12-18: PocketShaver on the iPad got JIT by launch-suspended / lldb attach / wait / detach; the guest had to be
shut down first, a locked iPad refused the launch, and jit-log.txt told whether the probe passed.

Run: python3 tests/test_pocketshaver_launch.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "host", "tools"))
sys.path.insert(0, os.path.join(HERE, "..", "host"))
import pocketshaver_launch as L   # noqa: E402
import guests as G                # noqa: E402

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
    PASS += ok
    FAIL += not ok


def test_launch_pid():
    good = json.dumps({"result": {"process": {"processIdentifier": 645}}})
    check("pid from the launch json", L.launch_pid(good) == 645)
    check("no pid in an error json", L.launch_pid(json.dumps({"error": {"code": 1}})) is None)
    check("garbage is None", L.launch_pid("not json") is None)


def test_launch_refusal():
    check("a locked iPad is named", "unlock" in (L.launch_refusal("... RequestDenied ... Locked ...") or ""))
    check("a plain failure has no special reason", L.launch_refusal("something else") is None)


def test_jit_state():
    log = ("08:40:36 debuggerAttached=false\n08:40:36 probe: skipped\n"
           "08:53:32 probe: returned 99 (expected 99)\n08:53:32 iOS code arena ready\n")
    check("the last probe passed", L.jit_state(log) == "ok")
    check("a later failed probe wins", L.jit_state(log + "09:00:00 probe: returned 0 (expected 99)\n") == "failed")
    check("no probe at all", L.jit_state("08:40:36 debuggerAttached=false\n") is None)


LSOF_IPAD = "Python 1 p 7u IPv4 0x1 0t0 TCP 192.168.3.232:9100->192.168.3.120:50315 (ESTABLISHED)\n"


def test_shutdown_first():
    row = G.parse("ipad 9100 9101 hw\n")[0]
    states = [LSOF_IPAD, LSOF_IPAD, ""]          # connected, still connected after SHUTDOWN, then gone
    run = lambda argv: (0, states.pop(0) if states else "")   # noqa: E731
    sent = []
    ok = L.shutdown_guest(row, "192.168.3.120", run=run,
                          send=lambda c, port: sent.append((c, port)) or "STATUS:0\rSTDOUT:8\rShutdown",
                          sleep=lambda s: None)
    check("SHUTDOWN goes to the row's control port, then the link drops", ok and sent == [("SHUTDOWN", 9101)], sent)
    sent.clear()
    ok = L.shutdown_guest(row, "192.168.3.249", run=lambda argv: (0, LSOF_IPAD),
                          send=lambda c, port: sent.append(c), sleep=lambda s: None)
    check("another peer on the port: nothing sent", ok and sent == [], sent)
    ok = L.shutdown_guest(row, "192.168.3.120", run=lambda argv: (0, LSOF_IPAD),
                          send=lambda c, port: "x", wait=4, sleep=lambda s: None)
    check("a link that never drops is reported", ok is False)


def test_no_device_is_refused():
    old = os.environ.pop("APPLEBRIDGE_IPAD_DEVICE", None)
    try:
        check("no device: exit 2, nothing run", L.main([], run=lambda argv, timeout=0: (_ for _ in ()).throw(
            AssertionError("ran " + " ".join(argv)))) == 2)
    finally:
        if old is not None:
            os.environ["APPLEBRIDGE_IPAD_DEVICE"] = old


if __name__ == "__main__":
    for t in (test_launch_pid, test_launch_refusal, test_jit_state, test_shutdown_first, test_no_device_is_refused):
        t()
    print(f"\n{PASS}/{PASS + FAIL} passed")
    sys.exit(1 if FAIL else 0)
