"""hang_watch.py kills an emulator only when the guest is HUNG (2026-10-04: the local guest sat at 100 % CPU for 1.5 h
after a generated program stopped yielding). The decision is a pure state machine; every reason NOT to kill is checked
here, because a wrong kill of a healthy guest risks its disk image (D-004)."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); HOST = os.path.join(os.path.dirname(HERE), "host"); sys.path.insert(0, HOST)
import hang_watch as HW
PASS = FAIL = 0
def check(name, ok, detail=""):
    global PASS, FAIL
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {detail}")); PASS += ok; FAIL += not ok

def run(steps, silent_s=300, cpu_min=90):
    """steps: (pid, answered, cpu, frame) one per minute -> the verdicts"""
    j = HW.HangJudge(silent_s, cpu_min)
    return [j.observe(p, a, c, f, now=i * 60) for i, (p, a, c, f) in enumerate(steps)]

hung = [(1, True, 5, None)] + [(1, False, 100, "x")] * 6
v = run(hung)
check("answered, then silent at full CPU with a frozen screen for 5 min -> kill", v[-1] == "kill" and v.count("kill") == 1, v)
check("not before the window is full", "kill" not in v[:-1], v)
v = run([(1, False, 100, "x")] * 10)
check("a guest that never answered since launch (booting) is never killed", set(v) == {"booting"}, v)
v = run([(1, True, 5, None)] + [(1, False, 4, "x")] * 10)
check("silent but idle (network / daemon down, CPU low) -> no kill", "kill" not in v, v)
v = run([(1, True, 5, None)] + [(1, False, 100, f"f{i}") for i in range(10)])
check("silent at full CPU but the screen keeps changing (someone at work) -> no kill", "kill" not in v, v)
v = run([(1, True, 5, None)] + [(1, False, 100, None)] * 6)
check("frame unreadable: silence + CPU alone decide", v[-1] == "kill", v)
v = run([(1, True, 5, None)] + [(1, False, 100, "x")] * 3 + [(1, True, 50, None)] + [(1, False, 100, "x")] * 3)
check("an answer in between restarts the window", "kill" not in v, v)
v = run([(1, True, 5, None)] + [(1, False, 100, "x")] * 3 + [(1, False, 20, "x")] + [(1, False, 100, "x")] * 3)
check("one idle check in between restarts the window", "kill" not in v, v)
v = run([(1, True, 5, None)] + [(1, None, None, None)] * 10)
check("control port refused (host server down) is no evidence -> no kill", "kill" not in v, v)
v = run(hung + [(1, False, 100, "x")] * 10)
check("after a kill: no second kill until the bridge has answered again", v.count("kill") == 1, v)
v = run([(1, True, 5, None)] + [(1, False, 100, "x")] * 3 + [(2, False, 100, "x")] * 10)
check("a new emulator process starts unarmed (relaunched, booting)", "kill" not in v, v)
v = run([(None, None, None, None)] * 5)
check("no emulator running -> quiet", set(v) == {"quiet"}, v)

# DEAD (2026-11-15): the process vanished. steps: (pid, answered, cpu, frame, crashed) - crashed only matters without a pid
def run_dead(steps):
    j = HW.HangJudge(300, 90)
    return [j.observe(p, a, c, f, now=i * 60, crashed=k) for i, (p, a, c, f, k) in enumerate(steps)]
up = [(1, True, 5, None, None)] * 2
v = run_dead(up + [(None, None, None, None, True)] * 5)
check("answered, then vanished WITH a crash report -> relaunch, exactly once", v[2] == "relaunch" and v.count("relaunch") == 1, v)
v = run_dead(up + [(None, None, None, None, False)] * 5)
check("vanished WITHOUT a crash report (quit on purpose) -> gone, never relaunch", "relaunch" not in v and v.count("gone") == 1, v)
v = run_dead(up + [(None, None, None, None, None)] * 2 + [(None, None, None, None, True)])
check("crash reports unreadable -> wait, decide on a later look", v[2:4] == ["quiet", "quiet"] and v[4] == "relaunch", v)
v = run_dead([(1, False, 100, "x", None)] * 3 + [(None, None, None, None, True)] * 3)
check("a process that never answered (crashed while booting) -> no relaunch (no loop)", "relaunch" not in v, v)
v = run_dead(up + [(None, None, None, None, True)] + [(2, False, 100, "x", None)] * 2 + [(None, None, None, None, True)] * 3)
check("relaunched process dies again before answering -> no second relaunch", v.count("relaunch") == 1, v)
v = run_dead(up + [(None, None, None, None, True)] + [(2, True, 5, None, None)] * 2 + [(None, None, None, None, True)] * 2)
check("relaunched process answered, then crashed again -> a second relaunch is allowed", v.count("relaunch") == 2, v)
v = run_dead(up + [(1, False, 100, "x", None)] * 6 + [(None, None, None, None, True)] * 3)
check("after the watcher's own kill (unarmed) the vanished process is not relaunched a second time", v.count("kill") == 1 and "relaunch" not in v, v)
v = run_dead([(None, None, None, None, True)] * 4)
check("watcher started with the emulator already dead (old crash) -> quiet, no relaunch", set(v) == {"quiet"}, v)

# DETACHED (2026-11-24): emulator alive, daemon gone (claudia 2026-11-23 17:26, 15 h unnoticed) -> one report, never a kill
def run_det(steps, detached_s=900):
    """steps: (pid, answered) one per minute -> the DetachJudge verdicts"""
    j = HW.DetachJudge(detached_s)
    return [j.observe(p, a, now=i * 60) for i, (p, a) in enumerate(steps)]

v = run_det([(1, True)] + [(1, False)] * 20)
check("detached: alive, no answer for 15 min -> one report at minute 15", v.count("detached") == 1 and v.index("detached") == 16, v)
v = run_det([(1, True)] + [(1, False)] * 14)
check("detached: not before the window is full", "detached" not in v, v)
v = run_det([(1, True)] + [(1, False)] * 20 + [(1, True)] + [(1, False)] * 20)
check("detached: the guest answers again -> 'back', a later loss is reported again", v.count("back") == 1 and v.count("detached") == 2, v)
v = run_det([(1, True)] + [(1, False)] * 10 + [(1, True)] + [(1, False)] * 10)
check("detached: one answer in between restarts the window", "detached" not in v, v)
v = run_det([(1, False)] * 20)
check("detached: a boot that never answers is reported too", v.count("detached") == 1, v)
v = run_det([(1, True)] + [(1, None)] * 30)
check("detached: control port refused (host server down) is no evidence", set(v) == {"ok"}, v)
v = run_det([(1, True)] + [(1, False)] * 10 + [(2, False)] * 10)
check("detached: a new emulator process starts a new window", "detached" not in v, v)
v = run_det([(None, None)] * 30)
check("detached: no emulator running -> nothing to report (HangJudge's case)", set(v) == {"ok"}, v)
v = run_det([(1, True)] + [(1, False)] * 20 + [(1, True)] * 3)
check("detached: 'back' is said once, then ok", v[-3:] == ["back", "ok", "ok"], v)
v = run_det([(1, True)] + [(1, False)] * 5 + [(1, None)] * 20 + [(1, False)])
check("detached: busy timeouts (None) neither start nor end a window", v.count("detached") == 1 and v[-1] == "detached", v)

# daemon_state: only the host server's explicit refusal means "no daemon"; a busy guest's PROCLIST timeout is no evidence
HW.LAST_REPLY[0] = b"STATUS:-1\rSTDOUT:0\rSTDERR:80\rMac daemon not connected - the emulator has not dialled in. \r\r"
check("daemon_state: explicit 'not connected' refusal -> False", HW.daemon_state(False) is False)
HW.LAST_REPLY[0] = b""
check("daemon_state: timeout while the guest is busy (empty reply) -> None", HW.daemon_state(False) is None)
HW.LAST_REPLY[0] = b"STATUS:0\rSTDOUT:12\rMPW Shell\r"
check("daemon_state: a reply without Finder -> None (no evidence)", HW.daemon_state(False) is None)
check("daemon_state: answered -> True", HW.daemon_state(True) is True)
check("daemon_state: control port refused -> None", HW.daemon_state(None) is None)

# DEAD NETWORK HELPER (2026-12-12): dev2019's etherhelpertool died and stayed a zombie; the guest had no network.
# ps lines exactly as macOS prints them (`ps -A -o pid=,ppid=,stat=,comm=`): the live one and the zombie of 2026-12-12.
LIVE = ("10753     1 S    /Users/p/Basilisk/BasiliskII-ab.app/Contents/MacOS/BasiliskII\n"
        "10764 10753 S    /Users/p/Basilisk/BasiliskII-ab.app/Contents/Resources/etherhelpertool\n")
ZOMBIE = ("4490     1 S    /Users/p/Basilisk/BasiliskII-ab.app/Contents/MacOS/BasiliskII\n"
          " 4507  4490 Z    <defunct>\n")
check("helper_state: a live etherhelpertool child -> alive", HW.helper_state(LIVE, 10753) == "alive")
check("helper_state: a zombie child (<defunct>) -> dead", HW.helper_state(ZOMBIE, 4490) == "dead")
check("helper_state: no child at all -> missing", HW.helper_state(LIVE, 4490) == "missing")
check("helper_state: another process's helper does not count", HW.helper_state(LIVE.replace(" 10753 S", " 99 S"), 10753) == "missing")

def run_helper(steps):
    """steps: (pid, expected, state) one per look -> the verdicts"""
    j = HW.HelperJudge()
    return [j.observe(p, e, st) for p, e, st in steps]
v = run_helper([(1, True, "alive")] * 2 + [(1, True, "dead")] * 5)
check("helper: alive, then a zombie on two looks -> dead, reported once", v.count("dead") == 1 and v[3] == "dead", v)
v = run_helper([(1, True, "alive"), (1, True, "dead"), (1, True, "alive")])
check("helper: one odd look reports nothing", "dead" not in v, v)
v = run_helper([(1, True, "missing")] * 10)
check("helper: missing since launch (password still pending) is not a death", "dead" not in v, v)
v = run_helper([(1, True, "alive")] + [(1, True, "missing")] * 2)
check("helper: seen alive, then vanished -> dead", v[-1] == "dead", v)
v = run_helper([(1, True, "dead")] * 2)
check("helper: a zombie counts even if never seen alive", v[-1] == "dead", v)
v = run_helper([(1, False, "dead")] * 5 + [(1, None, "dead")] * 5)
check("helper: slirp (not expected) or unreadable prefs -> never reported", set(v) == {"ok"}, v)
v = run_helper([(1, True, "alive")] + [(1, True, "dead")] * 3 + [(2, True, "missing")] * 3 + [(2, True, "alive")])
check("helper: a relaunched emulator starts a new episode (no stale 'back')", v.count("dead") == 1 and "back" not in v, v)
v = run_helper([(1, True, "alive")] + [(1, True, "dead")] * 2 + [(1, True, "alive")] * 2)
check("helper: 'back' once when the same emulator's helper lives again", v[-2:] == ["back", "ok"], v)
v = run_helper([(1, True, "alive")] + [(1, True, None)] * 5)
check("helper: ps unreadable is no evidence", set(v) == {"ok"}, v)

print(f"\n{PASS} passed, {FAIL} failed"); sys.exit(1 if FAIL else 0)
