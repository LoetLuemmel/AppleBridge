#!/usr/bin/env python3
"""Lifecycle probe of the test-bed assessment: restart one guest and time its way back, unattended.

    uv run python host/tools/testbed/lifecycle.py --guest dev2019 [--how reboot|shutdown] [--boot-shepherd]

Sequence: note the link id -> REBOOT (mac_reboot) or SHUTDOWN (mac_shutdown; a guest whose row says
restart=shutdown comes back by its container's restart policy) -> wait until the link drops -> optionally start
host/guest_boot.py (AppleShare login, alerts) -> wait until a NEW link answers STAT. The boot shepherd starts only
after the drop: started earlier it would read the old desktop and the old daemon and report READY at once.
One JSON line per run goes to <outdir>/lifecycle.jsonl: seconds to drop, to reconnect, the shepherd's exit code and
last lines. Nothing here touches the guest beyond the one restart.
"""
import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "host"))


def stat(port):
    import socket
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
            s.sendall(b"MACSTATUS\n\n")
            b = b""
            while True:
                d = s.recv(65536)
                if not d:
                    break
                b += d
    except OSError:
        return {}
    txt = b.decode("mac_roman", "replace").replace("\r", "\n")
    for line in txt.split("\n"):
        if "host_connected=" in line:
            return dict(kv.split("=", 1) for kv in line.split(";") if "=" in kv)
    return {}


def main(guest, how, shepherd, outdir, limit, label=None, operator=None):
    import guests as gt
    g = gt.by_name(gt.load(), guest)
    port = g.ctrl_port
    os.environ["APPLEBRIDGE_CTRL_PORT"] = str(port)
    sys.path.insert(0, REPO)
    from mcp import tools

    before = stat(port)
    if before.get("daemon_responding") != "1":
        sys.exit(f"{guest}: daemon not responding before the test: {before}")
    link0 = f"{before.get('link_epoch')}:{before.get('link_generation')}"
    t0 = time.monotonic()
    # wait_seconds=0: this script measures the drop and the return itself, and starts the shepherd in between
    r = tools.mac_shutdown(wait_seconds=0) if how == "shutdown" else tools.mac_reboot(wait_seconds=0)
    print(f"{guest}: {how} -> {str(r)[:160]}", flush=True)

    t_drop = None
    while time.monotonic() - t0 < 120:
        if stat(port).get("host_connected") != "1":
            t_drop = round(time.monotonic() - t0, 1)
            break
        time.sleep(1)
    print(f"{guest}: link dropped after {t_drop} s", flush=True)

    boot = None
    if shepherd:
        env = dict(os.environ, APPLEBRIDGE_CTRL_PORT=str(port))
        if g.ssh and not g.hardware and not g.local:
            env["APPLEBRIDGE_GUEST_SSH"] = g.ssh
        boot = subprocess.Popen(["/usr/bin/python3", os.path.join(REPO, "host", "guest_boot.py"), str(limit)],
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    t_back, after = None, {}
    while time.monotonic() - t0 < limit:
        after = stat(port)
        link = f"{after.get('link_epoch')}:{after.get('link_generation')}"
        if after.get("daemon_responding") == "1" and link != link0:
            t_back = round(time.monotonic() - t0, 1)
            break
        time.sleep(3)
    boot_rc, boot_tail = None, ""
    if boot:
        try:
            out, _ = boot.communicate(timeout=max(30, limit - (time.monotonic() - t0)))
        except subprocess.TimeoutExpired:
            boot.kill()
            out, _ = boot.communicate()
        boot_rc, boot_tail = boot.returncode, "\n".join((out or "").strip().splitlines()[-4:])
    line = {"guest": label or guest, "how": how, "operator": operator, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "drop_s": t_drop,
            "back_s": t_back, "toolserver": after.get("toolserver"), "shepherd_rc": boot_rc,
            "shepherd_tail": boot_tail}
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "lifecycle.jsonl"), "a") as fh:
        fh.write(json.dumps(line) + "\n")
    print(json.dumps(line, indent=1))
    return 0 if t_back else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--guest", required=True)
    ap.add_argument("--how", choices=("reboot", "shutdown"), default="reboot")
    ap.add_argument("--boot-shepherd", action="store_true")
    ap.add_argument("--limit", type=int, default=480, help="seconds to wait for the bridge to come back")
    ap.add_argument("--label", help="column name in the matrix, e.g. g4-classic")
    ap.add_argument("--operator", help="what the operator had to do during this restart, if anything")
    ap.add_argument("--outdir", default=os.path.join(REPO, "docs", "evidence", "testbed-2026-12"))
    a = ap.parse_args()
    sys.exit(main(a.guest, a.how, a.boot_shepherd, a.outdir, a.limit, a.label, a.operator))
