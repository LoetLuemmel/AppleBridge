#!/usr/bin/env python3
"""hang_watch.py — stop and restart a HUNG guest emulator without waiting for anybody (2026-10-04).

Why: a generated program that loops without yielding takes System 7 down with it. The daemon gets no time, so the
bridge goes silent; Force Quit (Cmd-Opt-Esc) is handled inside the event manager the program never calls, so it does
nothing; `mac_shutdown` cannot be delivered. On 2026-10-04 the local guest sat like that at 100 % CPU from 14:28 for
about 1.5 h, fan at full speed, because nothing watched between an agent's turns. The operator's instruction: "Next
time this happens, please also hard-kill BAII yourself" — for the 2013 guest as well, and as part of AppleBridge.
This is the one exception to "never hard-kill Basilisk" (D-004): a HEALTHY guest is never touched.

HUNG means all of these, judged once per INTERVAL by `HangJudge` (a pure state machine, tested without an emulator):
  * the bridge has answered at least once since this emulator process started (a booting guest is silent at high
    CPU too, and is left alone);
  * since then it has been silent — PROCLIST over the control port without "Finder" — for SILENT_S seconds;
  * the emulator process used >= CPU_MIN % CPU at every check in that window (the guests run with `idlewait`: idle is
    3-5 %, so a silent guest at low CPU is a network or host-server problem, not a hang, and killing would not help);
  * the framebuffer did not change in that window, where it can be read (fb-export build) — a changing screen means
    somebody or something is still at work in the guest, e.g. the operator inside a modal dialog that starves the
    daemon. Where the frame cannot be read, this condition is skipped.
A refused control port (host server down) is no evidence at all: the window neither grows nor resets.

Then: TERM, KILL after 10 s, relaunch the bundle, run guest_boot.py (login, alerts, volumes), say what happened, log it.
After a kill the judge waits for the bridge to answer again before it can kill a second time — no kill loop.

DEAD NETWORK HELPER (2026-12-12): on the `etherhelper` backend BasiliskII talks to the NIC through a root child,
`etherhelpertool`. On 2026-12-12 07:43 that child died on dev2019 and stayed a zombie (`<defunct>`): the emulator ran
on at idle CPU, the guest lost its network ("AppleTalk interrupted", the AppleShare volume gone, the daemon never
reconnected), and the watchers said "a dialog is likely". `HelperJudge` reports it, naming the cause. It kills and
relaunches nothing, because a relaunch on `etherhelper` asks for two passwords and cannot run unattended. It looks
only when the emulator's prefs say `ether etherhelper...`. On slirp there is no helper.

Configuration (environment, or host/local.env):
  APPLEBRIDGE_CTRL_PORT         the guest's control port (9001 local, 9011 for the 2013 guest)
  APPLEBRIDGE_GUEST_SSH         unset: the emulator runs on this Mac; user@host: it runs THERE (guest_remote.py)
  APPLEBRIDGE_EMULATOR_APP      the bundle to relaunch, a path on the machine the emulator runs on
                                (for a remote guest: APPLEBRIDGE_GUEST_EMULATOR_APP, so local.env can hold both)
  APPLEBRIDGE_HANG_SILENT_S     default 300      APPLEBRIDGE_HANG_CPU   default 90      APPLEBRIDGE_HANG_INTERVAL  default 60
  APPLEBRIDGE_HANG_LOG          default /tmp/applebridge_hang_watch_<port>.log
  APPLEBRIDGE_NOTIFY_CMD        every crash, kill and relaunch result is also handed to this command, naming the machine
                                (2026-11-17, operator_notify.py: any channel - notification, ntfy, mail, a messenger)
Run:  hang_watch.py            watch forever (the LaunchAgents: install_guests.py, one per guest)
      hang_watch.py --once     one observation, printed — what the judge would see right now"""
import hashlib
import os
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import guest_remote  # noqa: E402
import operator_notify  # noqa: E402


def local_env(key, default=""):
    v = os.environ.get(key)
    if v:
        return v
    try:
        for line in open(os.path.join(HERE, "local.env")):
            if line.strip().startswith(key + "="):
                return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return default


PORT = int(local_env("APPLEBRIDGE_CTRL_PORT", "9001"))
REMOTE = guest_remote.active()
APP = local_env("APPLEBRIDGE_GUEST_EMULATOR_APP" if REMOTE else "APPLEBRIDGE_EMULATOR_APP")
SILENT_S = float(local_env("APPLEBRIDGE_HANG_SILENT_S", "300"))
CPU_MIN = float(local_env("APPLEBRIDGE_HANG_CPU", "90"))
INTERVAL = float(local_env("APPLEBRIDGE_HANG_INTERVAL", "60"))
LOG = local_env("APPLEBRIDGE_HANG_LOG", f"/tmp/applebridge_hang_watch_{PORT}.log")
WHERE = guest_remote.TARGET if REMOTE else "this Mac"


NAME = operator_notify.machine_name()
RELAUNCH_CRASHED = local_env("APPLEBRIDGE_HANG_RELAUNCH_CRASHED", "1") == "1"
CRASH_DIR = "$HOME/Library/Logs/DiagnosticReports"


class HangJudge:
    """observe(pid, answered, cpu, frame, crashed) -> "ok" | "booting" | "quiet" | "silent" | "kill" | "gone" | "relaunch"

    answered: True (PROCLIST shows Finder), False (no answer / no Finder), None (control port refused: no evidence)
    cpu: percent, or None if unknown;  frame: a hash of the framebuffer, or None if it cannot be read
    crashed: only looked at while no emulator process exists - True if a BasiliskII crash report was written since the
             process was last seen alive, False if none, None if the reports cannot be read (no evidence)

    DEAD (2026-11-15): the 2013 guest's emulator died of a SIGSEGV on 2026-11-12 20:08 (a generated program wrote through
    a wild pointer outside the guest's RAM; Basilisk maps guest memory directly, so the host process dies instead of the
    Mac showing a bomb). With no process this judge said "quiet", and the guest stayed dead for 2.5 days. Now: a process
    that had answered and then vanished WITH a new crash report -> "relaunch", once; without a crash report it was quit
    on purpose (operator, guest_boot, a kill above) -> "gone", never relaunched. After a relaunch the next one needs a new
    process that has answered first, as after a kill - no relaunch loop."""

    def __init__(self, silent_s=SILENT_S, cpu_min=CPU_MIN):
        self.silent_s, self.cpu_min = silent_s, cpu_min
        self.pid = None
        self.armed = False          # the bridge answered since this process started
        self.since = None           # start of the current silent, busy, frozen window
        self.frame = None
        self.lost = None            # (pid, last time seen alive) of an ANSWERED process that has vanished
        self.alive_at = None        # last observation with this process alive

    def observe(self, pid, answered, cpu, frame, now=None, crashed=None):
        now = time.time() if now is None else now
        if pid != self.pid:                      # a new emulator process: wait until it has answered once
            if pid is None and self.pid is not None and self.armed:
                self.lost = (self.pid, self.alive_at)
            elif pid is not None:
                self.lost = None
            self.pid, self.armed, self.since, self.frame = pid, False, None, None
        if pid is None:
            if self.lost is None:
                return "quiet"
            if crashed is None:                  # reports unreadable: wait, decide on a later look
                return "quiet"
            self.lost = None                     # decided once per lost process
            return "relaunch" if crashed else "gone"
        self.alive_at = now
        if answered:
            self.armed, self.since, self.frame = True, None, frame
            return "ok"
        if not self.armed:
            return "booting"
        if answered is None:                     # host server down: says nothing about the guest
            return "silent" if self.since is not None else "quiet"
        if cpu is None or cpu < self.cpu_min:    # silent but idle: not a CPU-burning hang
            self.since = None
            return "quiet"
        if frame is not None and self.frame is not None and frame != self.frame:
            self.since, self.frame = None, frame # the screen still changes: something is at work
            return "quiet"
        if frame is not None:
            self.frame = frame
        if self.since is None:
            self.since = now
        if now - self.since >= self.silent_s:
            self.armed, self.since = False, None # after a kill: wait for an answer before the next one
            return "kill"
        return "silent"


DETACHED_S = float(local_env("APPLEBRIDGE_DETACHED_S", "900"))


class DetachJudge:
    """observe(pid, answered) -> "ok" | "detached" (once per episode) | "back" (the guest answers again after a report)

    DETACHED (2026-11-24): on 2026-11-23 17:26 the claudia guest lost its daemon behind a "file server has closed down"
    alert; the emulator kept running at low CPU, so HangJudge rightly said "quiet" - and nobody noticed for 15 hours
    while every job sent there waited 45 min for "no daemon". This judge only REPORTS: the emulator process is alive and
    the host server has said "no daemon connected" on every look for detached_s, booting included (a boot that never
    finishes is the same problem). It never kills (a guest without a daemon may still be in someone's hands). answered
    None is no evidence either way and neither starts nor ends a window: the control port refused (host server down) OR
    a PROCLIST that timed out while the guest was busy with a job (daemon_state)."""

    def __init__(self, detached_s=DETACHED_S):
        self.detached_s = detached_s
        self.pid, self.since, self.reported = None, None, False

    def observe(self, pid, answered, now=None):
        now = time.time() if now is None else now
        if pid != self.pid:                      # a new (or no) emulator process: a new episode
            self.pid, self.since, self.reported = pid, None, False
        if pid is None or answered is None:
            return "ok"
        if answered:
            back = self.reported
            self.since, self.reported = None, False
            return "back" if back else "ok"
        if self.since is None:
            self.since = now
        if not self.reported and now - self.since >= self.detached_s:
            self.reported = True
            return "detached"
        return "ok"


HELPER = "etherhelpertool"


def helper_state(ps_text, emu_pid):
    """`ps -A -o pid=,ppid=,stat=,comm=` -> "alive" | "dead" | "missing" for the emulator's network helper.
    alive: a child whose command ends in etherhelpertool and is not a zombie. dead: no live helper, but a zombie child
    (BasiliskII does not reap it; ps shows it as "<defunct>" or by name). missing: no such child at all."""
    zombie = False
    for line in (ps_text or "").splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4 or not parts[1].isdigit() or int(parts[1]) != emu_pid:
            continue
        stat, comm = parts[2], parts[3].strip()
        if stat.startswith("Z"):
            zombie = True
        elif comm.endswith(HELPER):
            return "alive"
    return "dead" if zombie else "missing"


class HelperJudge:
    """observe(pid, expected, state) -> "ok" | "dead" (once per episode) | "back"

    expected: True if the emulator's prefs choose the etherhelper backend, False if not, None if unreadable.
    state: helper_state(), or None if ps could not be read. A helper is DEAD when it is a zombie, or when it was seen
    alive under this emulator process and has vanished. "missing" before it was ever alive is a launch still waiting
    for its password, not a death. Two looks in a row are needed, so one odd ps reading reports nothing."""

    def __init__(self, looks=2):
        self.looks = looks
        self.pid, self.seen, self.bad, self.reported = None, False, 0, False

    def observe(self, pid, expected, state):
        if pid != self.pid:
            self.pid, self.seen, self.bad, self.reported = pid, False, 0, False
        if pid is None or not expected or state is None:
            return "ok"
        if state == "alive":
            back = self.reported
            self.seen, self.bad, self.reported = True, 0, False
            return "back" if back else "ok"
        if state == "missing" and not self.seen:
            return "ok"
        self.bad += 1
        if self.bad >= self.looks and not self.reported:
            self.reported = True
            return "dead"
        return "ok"


# -- the machine the emulator runs on ----------------------------------------------------------------------------------
def sh(argv, timeout=20):
    """argv on the emulator's machine -> CompletedProcess"""
    if REMOTE:
        return guest_remote.run(argv, timeout=timeout)
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)


def emulator_pid():
    try:
        out = sh(["pgrep", "-x", "BasiliskII"]).stdout.split()
        return int(out[0]) if out else None
    except Exception:
        return None


def emulator_cpu(pid):
    try:
        return float(sh(["ps", "-o", "%cpu=", "-p", str(pid)]).stdout.strip().replace(",", "."))
    except Exception:
        return None


def helper_probe(pid):
    """-> (expected, state) for the emulator's network helper, each None when it cannot be read."""
    try:
        r = sh(["/bin/sh", "-c", "grep -i '^ether' \"$HOME/.basilisk_ii_prefs\"; echo END"])
        lines = (r.stdout or "").split("\n")
        expected = None if "END" not in lines else any(
            ln.split()[1:2] and ln.split()[1].lower().startswith("etherhelper") for ln in lines if ln.strip() != "END")
    except Exception:
        expected = None
    state = None
    if expected:
        try:
            r = sh(["ps", "-A", "-o", "pid=,ppid=,stat=,comm="])
            state = helper_state(r.stdout, pid) if r.returncode == 0 else None
        except Exception:
            state = None
    return expected, state


def frame_hash():
    try:
        import fb_export
        pid, _ = fb_export.check()
        return hashlib.sha1(fb_export.parse_dump(fb_export.request_dump(pid))["pixels"]).hexdigest()
    except Exception:
        return None


NO_DAEMON = b"Mac daemon not connected"     # host_server's refusal while no guest has dialled in
LAST_REPLY = [b""]                          # the reply of the last bridge_answers() call, for daemon_state()


def bridge_answers():
    """True / False / None (control port refused = host server down)

    Probes with PROCLIST/Q, which the daemon keeps off its console (0.8d53+; an
    older daemon ignores the suffix). A host server that predates the /Q route
    hands it to ToolServer and gets no Finder back, so a miss is asked again
    plainly before it counts as silence (2026-11-24)."""
    r = _ask_proclist(b"PROCLIST/Q\n\n")
    return r if r is not False else _ask_proclist(b"PROCLIST\n\n")


def _ask_proclist(req):
    LAST_REPLY[0] = b""
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=5) as s:
            s.settimeout(20)
            s.sendall(req)
            b = b""
            while True:
                d = s.recv(65536)
                if not d:
                    break
                b += d
                LAST_REPLY[0] = b
                if b"Finder" in b:
                    return True
        return False
    except ConnectionRefusedError:
        return None
    except OSError:
        return False


def daemon_state(answered):
    """For DetachJudge: True (answered), False ONLY when the host server explicitly said no daemon is connected, None
    otherwise - a PROCLIST that times out while the guest is busy with a job (2026-11-24: 20 s, queued behind the
    build's own commands) says nothing about the link."""
    if answered:
        return True
    if answered is False and NO_DAEMON in LAST_REPLY[0]:
        return False
    return None


# -- acting ------------------------------------------------------------------------------------------------------------
def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    try:
        open(LOG, "a").write(line + "\n")
    except OSError:
        pass


def say(msg):
    log(msg)
    # one voice at a time, logged (say_locked.sh, 2026-10-24): the installed copy, else the repo's; neither -> plain lockf + say,
    # so a machine without the script still speaks instead of crashing the watcher (2026-10-25)
    sl = next((q for q in (os.path.expanduser("~/Library/Application Support/AppleBridge/say_locked.sh"),
                           os.path.join(os.path.dirname(os.path.abspath(__file__)), "say_locked.sh")) if os.path.exists(q)), None)
    cmd = [sl, os.path.basename(sys.argv[0]) + ":" + os.environ.get("APPLEBRIDGE_CTRL_PORT", "9001"), msg] if sl else ["/usr/bin/lockf", "-k", "/tmp/applebridge_say.lock", "say", "-v", "Anna", msg]
    try: subprocess.run(cmd, capture_output=True)
    except OSError: pass


def notify(msg):
    """a message to the operator naming this machine (operator_notify.py, APPLEBRIDGE_NOTIFY_CMD; never raises)"""
    return operator_notify.notify(msg, log=log, name=NAME)


def crash_report_since(t_alive):
    """True if a BasiliskII crash report (.crash or .ips) on the emulator's machine was written at or after t_alive minus
    one interval (the report appears seconds after the death, which lies between the last alive look and now); False if
    none; None if the folder cannot be read. Epoch mtimes, so the two machines' time zones do not matter."""
    # /bin/sh explicitly: the remote login shell is zsh, which aborts on a glob without a match before END (2026-11-15)
    script = f'for f in {CRASH_DIR}/BasiliskII*.crash {CRASH_DIR}/BasiliskII*.ips; do [ -f "$f" ] && stat -f %m "$f"; done; echo END'
    try:
        r = (guest_remote.shell("/bin/sh -c '" + script + "'", timeout=20) if REMOTE
             else subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True, timeout=20))
    except Exception:
        return None
    lines = (r.stdout or "").split()
    if not lines or lines[-1] != "END":
        return None
    newest = max((int(x) for x in lines[:-1] if x.isdigit()), default=0)
    return newest >= (t_alive or 0) - INTERVAL


def restart(pid):
    guest = "Der Gast auf dem zweiten Mac" if REMOTE else "Der lokale Gast"
    say(f"{guest} hängt seit {int(SILENT_S / 60)} Minuten bei voller Last. Ich beende Basilisk und starte neu.")
    notify(f"Basilisk hing {int(SILENT_S / 60)} Minuten bei voller Last (pid {pid}) - beendet, Neustart läuft.")
    sh(["kill", str(pid)])
    for _ in range(10):
        time.sleep(1)
        if emulator_pid() != pid:
            break
    else:
        log(f"pid {pid} survived TERM - KILL")
        sh(["kill", "-9", str(pid)])
    time.sleep(3)
    relaunch(guest)


def relaunch(guest=None):
    guest = guest or ("Der Gast auf dem zweiten Mac" if REMOTE else "Der lokale Gast")
    if not APP:
        say("Kein Emulatorpfad konfiguriert. Basilisk ist beendet, aber nicht neu gestartet.")
        return
    r = sh(["open", APP], timeout=30)
    if r.returncode == 0:
        # 2026-11-18 (claudia, after `kill -9`): `open` answered 0 and started nothing - LaunchServices still counted the
        # killed bundle as running; guest_boot then waited 7 minutes for a guest that never came. Trust only a process.
        for _ in range(15):
            if emulator_pid(): break
            time.sleep(1)
        else:
            r = subprocess.CompletedProcess(r.args, 1, "", "open answered 0 but no BasiliskII process appeared within 15 s")
    if r.returncode != 0:                        # LaunchServices can answer -600 after a bundle died (2026-10-01)
        log(f"open failed ({(r.stderr or '').strip()}) - starting the binary directly")
        exe = os.path.join(APP, "Contents", "MacOS", "BasiliskII")
        if REMOTE:
            guest_remote.shell(f"nohup {exe!r} >/dev/null 2>&1 </dev/null &", timeout=30)
        else:
            subprocess.Popen([exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    time.sleep(5)
    boot = subprocess.run([sys.executable, os.path.join(HERE, "guest_boot.py")], capture_output=True, text=True,
                          timeout=900, env=dict(os.environ, APPLEBRIDGE_CTRL_PORT=str(PORT)))
    log("guest_boot: " + (boot.stdout.strip().splitlines() or ["(no output)"])[-1])
    back = bridge_answers()
    if back:      # the build tool's own hang guard (xavier-eval project_build, 2026-09-29) refuses every build while its
        # flag exists; on 2026-10-04 it kept refusing for 1.5 h after the guest was back. The flag belongs to the hang
        # this restart has just ended, so it goes with it (kept beside the log, not deleted).
        flag = "/tmp/applebridge_guest_hung" + ("" if PORT == 9001 else f"_{PORT}")
        if os.path.exists(flag):
            os.replace(flag, f"{LOG}.flag-{time.strftime('%Y%m%d-%H%M%S')}")
            log(f"cleared {flag} (the build tool's hang flag for the hang just ended)")
    say(f"{guest} ist wieder da." if back else f"{guest} kommt nach dem Neustart nicht zurück.")
    notify("nach dem Neustart wieder da (guest_boot: " + ((boot.stdout.strip().splitlines() or ["keine Ausgabe"])[-1].strip()[:80]) + ")."
           if back else "kommt nach dem Neustart NICHT zurück - bitte nachsehen.")


def observe_once(judge):
    pid = emulator_pid()
    answered = bridge_answers() if pid else None
    cpu = emulator_cpu(pid) if pid and not answered else None
    frame = frame_hash() if pid and answered is False else None
    crashed = crash_report_since(judge.lost[1]) if pid is None and judge.lost else None
    verdict = judge.observe(pid, answered, cpu, frame, crashed=crashed)
    return verdict, pid, answered, cpu, frame


def main(argv):
    judge = HangJudge(); detach = DetachJudge(); helper = HelperJudge()
    if "--notify-test" in argv:                  # one test message, then exit
        return 0 if notify(" ".join(a for a in argv if a != "--notify-test") or "Testnachricht von hang_watch.") else 1
    if "--once" in argv:
        verdict, pid, answered, cpu, _ = observe_once(judge)
        print((verdict, pid, answered, cpu), "helper (etherhelper?, state):", helper_probe(pid) if pid else None)
        return 0
    log(f"watching the guest on {WHERE}, control port {PORT}: silent {SILENT_S:.0f} s at >= {CPU_MIN:.0f} % CPU -> restart")
    # the first observation, in full, proves the watchdog can SEE from where it runs (launchd: SSH key, fb dump, ps)
    pid = emulator_pid(); fr = frame_hash() if pid else None
    log(f"first look: emulator pid {pid}, cpu {emulator_cpu(pid) if pid else None}, bridge answers {bridge_answers()}, "
        f"frame {'unreadable' if fr is None else 'readable'}, network helper (etherhelper?, state) "
        f"{helper_probe(pid) if pid else None}, relaunch path {APP or 'NOT SET'}")
    while True:
        try:
            verdict, pid, answered, cpu, frame = observe_once(judge)
            hv, hstate = "ok", None
            if pid and verdict != "kill":
                expected, hstate = helper_probe(pid)
                hv = helper.observe(pid, expected, hstate)
            if hv == "dead":
                guest = "Der Gast auf dem zweiten Mac" if REMOTE else "Der lokale Gast"
                log(f"network helper dead: {HELPER} under emulator pid {pid} is {hstate} - the guest has no network")
                say(f"{guest} hat kein Netz mehr: der Netzwerkhelfer von Basilisk ist tot.")
                notify(f"Basilisk läuft (pid {pid}), aber sein Netzwerkhelfer {HELPER} ist {'ein Zombie' if hstate == 'dead' else 'verschwunden'}: "
                       "der Gast hat kein Netz (AppleTalk unterbrochen, AppleShare weg, Daemon ohne Verbindung). Kein Dialog. "
                       "Nur ein Neustart von Basilisk hilft: Special > Shut Down im Gast, dann neu starten (zwei Passwortabfragen).")
            elif hv == "back":
                log(f"network helper alive again under emulator pid {pid}")
                notify(f"Netzwerkhelfer {HELPER} läuft wieder.")
            dv = detach.observe(pid, daemon_state(answered)) if verdict != "kill" else "ok"
            if dv == "detached":
                log(f"detached: emulator pid {pid} alive, the bridge has not answered for {DETACHED_S / 60:.0f} min")
                cause = (f" Ursache: der Netzwerkhelfer {HELPER} ist tot, kein Dialog - nur ein Neustart von Basilisk hilft."
                         if helper.reported else " Bildschirm prüfen (Dialog? z. B. 'file server has closed down'), dann guest_boot.py.")
                notify(f"Gast ohne Verbindung: Basilisk läuft (pid {pid}), aber die Brücke antwortet seit "
                       f"{DETACHED_S / 60:.0f} Minuten nicht. Jobs warten dort ins Leere." + cause)
            elif dv == "back":
                log("the bridge answers again after a detached report")
                notify("Gast wieder verbunden - die Brücke antwortet wieder.")
            if verdict in ("silent", "kill"):
                log(f"{verdict}: pid {pid} cpu {cpu} frame {'unreadable' if frame is None else frame[:8]} "
                    f"for {0 if judge.since is None else time.time() - judge.since:.0f} s")
            if verdict == "kill":
                restart(pid)
            elif verdict == "gone":
                log("the emulator process is gone without a crash report (quit on purpose) - left closed")
            elif verdict == "relaunch":
                if RELAUNCH_CRASHED:
                    guest = "Der Gast auf dem zweiten Mac" if REMOTE else "Der lokale Gast"
                    say(f"{guest}: Basilisk ist abgestürzt. Ich starte neu.")
                    notify("Basilisk ist abgestürzt (neuer Crash-Report in ~/Library/Logs/DiagnosticReports). Neustart läuft. "
                           "Ursache klären: welches Programm lief gerade?")
                    relaunch(guest)
                else:
                    log("the emulator crashed (new crash report) - relaunch disabled (APPLEBRIDGE_HANG_RELAUNCH_CRASHED=0)")
                    notify("Basilisk ist abgestürzt (neuer Crash-Report). Kein automatischer Neustart (abgeschaltet).")
        except Exception as e:                   # the watcher itself must not die of one bad observation
            log(f"observation failed: {e!r}")
        time.sleep(INTERVAL)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
