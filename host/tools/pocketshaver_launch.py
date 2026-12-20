#!/usr/bin/env python3
"""(Re)start PocketShaver on an iPad with JIT, from this Mac over USB - no StikDebug on the device.

iOS lets a process map executable memory only once it has been debugged (CS_DEBUGGED). From a Mac that is simply:
launch the app suspended, attach Xcode's lldb, wait until the attach has settled, detach. The flag survives the
detach on iPadOS 17 (measured 2026-12-18, PocketShaver 1.0b20-jit on an iPad Pro 10.5). Detach too early and lldb
takes the app down with it - hence the wait.

    host/tools/pocketshaver_launch.py --device <devicectl id>                 # shut the guest down, relaunch with JIT
    host/tools/pocketshaver_launch.py --device <id> --guest ipad --peer 192.168.3.120
    host/tools/pocketshaver_launch.py --device <id> --no-jit                  # plain relaunch

Before the relaunch, if --guest names a row of host/guests.conf whose daemon port is connected to --peer, the guest
gets a clean SHUTDOWN first and the tool waits for the link to drop: terminating the app under a running Mac OS is a
hard power-off for the guest. After the launch it copies Documents/jit-log.txt off the device and reports whether
PocketShaver's JIT probe passed. Mac OS then has to be booted on the iPad by hand (PocketShaver's start screen).
The app is started with PS_STDIO_FILE=Documents/stdio-log.txt, so what it prints to stderr (for example the
illegal-instruction dump) is kept; fetch it with `xcrun devicectl device copy from ... --source Documents/stdio-log.txt`.

Notes from the first day: the iPad must be unlocked (devicectl answers "Locked" otherwise) and is best left with
Auto-Lock "Never" - iOS suspends the app with the screen, and the guest drops off the bridge. The host-folder volume
`Unix` only appears after a cold start of the app, not after Special > Restart inside Mac OS. The device id is
`xcrun devicectl list devices` (column Identifier); APPLEBRIDGE_IPAD_DEVICE may hold it.

Stdlib only; needs Xcode's command line tools (xcrun devicectl, xcrun lldb).
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

BUNDLE = "de.sealog.pocketshaver"
ATTACH_SECONDS = 20          # the wait between attach and detach; shorter took the app down (2026-12-18)
JIT_OK = "probe: returned 99"


def _run(argv, timeout=300):
    r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def launch_pid(launch_json_text):
    """PID from `devicectl device process launch --json-output`, or None."""
    try:
        return int(json.loads(launch_json_text)["result"]["process"]["processIdentifier"])
    except (ValueError, KeyError, TypeError):
        return None


def launch_refusal(output):
    """A readable reason when devicectl refused the launch, or None."""
    if "Locked" in (output or ""):
        return "the iPad is locked - unlock it (and set Auto-Lock to Never) and run again"
    if "RequestDenied" in (output or ""):
        return "the launch was denied by the device: " + output.strip()[-300:]
    return None


def jit_state(log_text):
    """'ok' when the last JIT probe in jit-log.txt passed, 'failed' when it ran and did not, None when absent."""
    probes = [l for l in (log_text or "").splitlines() if "probe:" in l]
    if not probes:
        return None
    return "ok" if JIT_OK in probes[-1] else "failed"


def peer_connected(daemon_port, peer, run=_run):
    _rc, out = run(["lsof", "-nP", f"-iTCP:{int(daemon_port)}", "-sTCP:ESTABLISHED"])
    return f"->{peer}:" in (out or "")


def shutdown_guest(row, peer, run=_run, send=None, wait=60, sleep=time.sleep):
    """Clean SHUTDOWN of the guest on `row` if `peer` holds its link; True once the link is gone (or was not there)."""
    if not peer_connected(row.daemon_port, peer, run=run):
        print(f"{row.name}: {peer} is not on daemon port {row.daemon_port} - no shutdown sent")
        return True
    if send is None:
        from send_command import send_command as send
    print(f"{row.name}: SHUTDOWN -> {send('SHUTDOWN', port=row.ctrl_port).strip()[:60]!r}")
    for _ in range(int(wait / 2)):
        sleep(2)
        if not peer_connected(row.daemon_port, peer, run=run):
            sleep(5)                 # Mac OS closes its files after the link drops
            return True
    return False


def main(argv=None, run=_run):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--device", default=os.environ.get("APPLEBRIDGE_IPAD_DEVICE"),
                    help="devicectl device id (or APPLEBRIDGE_IPAD_DEVICE)")
    ap.add_argument("--bundle", default=BUNDLE)
    ap.add_argument("--no-jit", action="store_true", help="relaunch without attaching the debugger")
    ap.add_argument("--stdio-file", default="Documents/stdio-log.txt",
                    help="the app's stdout/stderr go to this file in its container (PS_STDIO_FILE; "
                         "relative to the app's home); '' leaves them unredirected")
    ap.add_argument("--guest", help="row of guests.conf to shut down first")
    ap.add_argument("--peer", help="the guest's address as the host sees it (required with --guest)")
    a = ap.parse_args(argv)
    if not a.device:
        print("no device: pass --device or set APPLEBRIDGE_IPAD_DEVICE (xcrun devicectl list devices)", file=sys.stderr)
        return 2
    if a.guest:
        if not a.peer:
            print("--guest needs --peer", file=sys.stderr)
            return 2
        import guests as G
        try:
            row = G.by_name(G.load(), a.guest)
        except G.GuestTableError as e:
            print(f"guests.conf: {e}", file=sys.stderr)
            return 2
        if not shutdown_guest(row, a.peer, run=run):
            print(f"{row.name}: the link did not drop after SHUTDOWN - not killing a running Mac OS", file=sys.stderr)
            return 1

    with tempfile.TemporaryDirectory() as tmp:
        out_json = os.path.join(tmp, "launch.json")
        argv_launch = ["xcrun", "devicectl", "device", "process", "launch", "--device", a.device,
                       "--terminate-existing", "--json-output", out_json]
        if a.stdio_file:
            # Diagnostics the app prints to stderr (e.g. the illegal-instruction dump with PC,
            # registers and code) are lost without a console; this keeps them on the device.
            argv_launch += ["--environment-variables", json.dumps({"PS_STDIO_FILE": a.stdio_file})]
        if not a.no_jit:
            argv_launch.append("--start-stopped")
        rc, out = run(argv_launch + [a.bundle])
        reason = launch_refusal(out)
        pid = launch_pid(open(out_json).read()) if os.path.exists(out_json) else None
        if rc != 0 or pid is None:
            print("launch failed: " + (reason or out.strip()[-400:]), file=sys.stderr)
            return 1
        print(f"launched {a.bundle} as pid {pid}" + ("" if a.no_jit else " (suspended)"))
        if a.no_jit:
            return 0
        rc, out = run(["xcrun", "lldb", "--batch", "-o", f"device select {a.device}",
                       "-o", f"device process attach --pid {pid}",
                       "-o", f"script import time; time.sleep({ATTACH_SECONDS})", "-o", "process detach"],
                      timeout=ATTACH_SECONDS + 120)
        if "detached" not in out:
            print("lldb did not detach cleanly:\n" + out.strip()[-600:], file=sys.stderr)
            return 1
        time.sleep(5)
        log_path = os.path.join(tmp, "jit-log.txt")
        run(["xcrun", "devicectl", "device", "copy", "from", "--device", a.device, "--domain-type",
             "appDataContainer", "--domain-identifier", a.bundle, "--source", "Documents/jit-log.txt",
             "--destination", log_path])
        state = jit_state(open(log_path, errors="replace").read()) if os.path.exists(log_path) else None
    if state == "ok":
        print("JIT probe passed - boot Mac OS on the iPad")
        return 0
    print("JIT probe " + ("FAILED" if state == "failed" else "not found in jit-log.txt")
          + " - is the JIT compiler switched on in PocketShaver's Advanced settings?", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
