#!/usr/bin/env python3
"""net_helper.py — is the emulator's network helper alive? (2026-12-12)

On the `etherhelper` backend BasiliskII reaches the NIC through a root child, `etherhelpertool`. On 2026-12-12 07:43
that child died on dev2019 and stayed a zombie (`<defunct>`; BasiliskII does not reap it). The emulator ran on at
idle CPU, and the guest lost its network: "AppleTalk interrupted", the AppleShare volume gone, the daemon never
reconnected. To the watchers that looked like a modal dialog. Both watchers ask this module instead of guessing:
hang_watch.py reports the death (HelperJudge), and dialog_watch.py stops calling it a dialog.

The helper is looked for only when the emulator's prefs (~/.basilisk_ii_prefs on the machine it runs on) choose
`ether etherhelper...`; on slirp there is none. A guest on another Mac: APPLEBRIDGE_GUEST_SSH, as everywhere.
stdlib only."""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import guest_remote  # noqa: E402

HELPER = "etherhelpertool"


def helper_state(ps_text, emu_pid):
    """`ps -A -o pid=,ppid=,stat=,comm=` -> "alive" | "dead" | "missing" for the emulator's network helper.
    alive: a child whose command ends in etherhelpertool and is not a zombie. dead: no live helper, but a zombie child
    (ps shows it as "<defunct>" or by name). missing: no such child at all."""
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


def uses_etherhelper(prefs_text):
    """The prefs' text -> True if an `ether` line chooses the etherhelper backend."""
    for line in (prefs_text or "").splitlines():
        words = line.split()
        if len(words) >= 2 and words[0].lower() == "ether" and words[1].lower().startswith("etherhelper"):
            return True
    return False


def _run(argv, timeout=20):
    if guest_remote.active():
        return guest_remote.run(argv, timeout=timeout)
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)


def _text(r):
    out = r.stdout
    return out if isinstance(out, str) else (out or b"").decode("utf-8", "replace")


def probe(emu_pid=None):
    """-> (expected, state): expected True/False (etherhelper backend?) or None if the prefs cannot be read; state
    helper_state() or None if not expected, no emulator runs, or ps cannot be read. Never raises."""
    try:
        r = _run(["/bin/sh", "-c", "cat \"$HOME/.basilisk_ii_prefs\"; echo; echo END"])
        text = _text(r)
        if "END" not in text.split():
            return None, None
        expected = uses_etherhelper(text)
    except Exception:
        return None, None
    if not expected:
        return expected, None
    try:
        if emu_pid is None:
            out = _text(_run(["pgrep", "-x", "BasiliskII"])).split()
            emu_pid = int(out[0]) if out else None
        if emu_pid is None:
            return expected, None
        r = _run(["ps", "-A", "-o", "pid=,ppid=,stat=,comm="])
        return expected, (helper_state(_text(r), emu_pid) if r.returncode == 0 else None)
    except Exception:
        return expected, None


if __name__ == "__main__":
    print(probe())
