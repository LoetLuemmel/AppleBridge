"""The guest table: n guests, one hub, a daemon/control port pair per guest (D-028).

`host/guests.conf` (machine-specific, untracked — see guests.conf.example) holds one line per guest:

    # name      daemon  control  ssh                           emulator (on that machine)
    dev2019     9000    9001     -                             /Users/…/BasiliskII-ab.app
    mbp2013     9010    9011     pitforster@192.168.3.158      /Users/…/BasiliskII-ab.app

Whitespace-separated; the emulator path is the rest of the line, so it may contain spaces. `ssh = -` is the guest on
the hub itself (one emulator per machine, so at most one such row). Every other row is a guest on another Mac: its
host-server instance refuses the HOST* verbs, which act on the hub's own screen and mouse.

`ssh = hw` is a real Mac — a PowerBook, an SE/30 — that dials the hub itself (2026-11-21, the Duo 230). It has no
emulator to stop and relaunch and no shell to reach, so its row installs the host server only: no hang watch, no dialog
watch (both stop and relaunch an *emulator*; with `ssh = -` they would act on the hub's own Basilisk). Like any guest
off the hub it refuses the HOST* verbs. Its emulator column stays empty.

A row may END with options, `key=value`, after the emulator path (or after `hw`). One so far (2026-12-04):

    restart=shutdown   this guest must not be warm-restarted: `mac_reboot` is refused for it and `mac_update_daemon`
                       says to activate with `mac_shutdown` instead. For a guest whose supervisor cold-starts it after
                       a power-off - the odroid-c2 container (restart policy unless-stopped), where a warm restart
                       hangs (its STOERUNGEN.md, Stoerung 1 and 7) and did again on 2026-12-04 after an update.
    restart=reboot     the default.
    boot=<seconds>     how long `mac_reboot` waits for the daemon to come back when the call gives no wait_seconds
                       (default 150). For a guest that boots slowly: the G4 under native Mac OS 9 took about five
                       minutes to dial back on 2026-12-10, and `mac_reboot` reported a failed restart after 152 s.
    usb=<UDID>         the guest runs on a USB-attached iOS device (PocketShaver on an iPad, 2026-12-18):
                       `mac_host_screenshot` takes that device's screen over USB (host/ios_screen.py) instead of
                       being refused - a picture while the daemon is blocked.
    screen=<W>x<H>     the guest's own screen size, so that USB frame is scaled to guest coordinates (1112x834 on
                       the iPad Pro 10.5).

The row with control port 9001 keeps the labels and log paths of the single-guest setup (`de.390er.applebridge-host`,
`/tmp/applebridge_server.log`), because start_stack.sh, deploy_host.sh, bridge_doctor and the notes all name those.
Every other row gets `…-<name>`.

Pure: no launchd, no network. install_guests.py does the installing.
"""

import os
import re

CONF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guests.conf")
LABEL_PREFIX = "de.390er.applebridge-"
PRIMARY_CTRL_PORT = 9001
# The daemon's NAME= field is 32 bytes with its terminator (mac/include/prefs.h PREFS_NAME_LEN), and the name becomes
# part of launchd labels and file names, so it is kept to characters that are safe in all three.
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,31}$")
KINDS = ("host", "hangwatch", "dialogwatch")
HARDWARE = "hw"     # the ssh column's value for a real Mac: no emulator, no shell, host server only
OPTIONS = {"restart": ("reboot", "shutdown"), "boot": None,   # trailing key=value options and their allowed values
           "usb": re.compile(r"^[0-9A-Fa-f-]{8,40}$"),          # a pattern: the value must match it
           "screen": re.compile(r"^[1-9][0-9]{1,4}x[1-9][0-9]{1,4}$")}
BOOT_RANGE = (30, 1800)                                         # boot=: seconds; None above means "a number"
_OPTION_RE = re.compile(r"\s+([a-z]+)=(\S+)$")


class GuestTableError(ValueError):
    pass


class Guest:
    def __init__(self, name, daemon_port, ctrl_port, ssh, emulator, line, options=None):
        self.name, self.daemon_port, self.ctrl_port = name, daemon_port, ctrl_port
        self.hardware = ssh == HARDWARE
        self.ssh = None if ssh in ("-", HARDWARE) else ssh
        self.emulator, self.line = emulator, line
        self.options = dict(options or {})

    @property
    def restart(self):
        """'reboot' (default) or 'shutdown': how a new daemon is activated on this guest."""
        return self.options.get("restart", "reboot")

    @property
    def boot_seconds(self):
        """How long mac_reboot waits for this guest by default (boot= option), or None for the tool's own default."""
        v = self.options.get("boot")
        return int(v) if v else None

    @property
    def usb_device(self):
        """The UDID of the iOS device this guest runs on, for its screen over USB (usb= option), or None."""
        return self.options.get("usb")

    @property
    def screen_size(self):
        """(width, height) of the guest's screen (screen= option), or None."""
        v = self.options.get("screen")
        return tuple(int(x) for x in v.split("x")) if v else None

    @property
    def local(self):
        """The guest on the hub itself. A real Mac is never local: it is a machine of its own."""
        return self.ssh is None and not self.hardware

    @property
    def kinds(self):
        """The agents this row gets. The two watchdogs restart an emulator, which real hardware does not have."""
        return ("host",) if self.hardware else KINDS

    @property
    def primary(self):
        return self.ctrl_port == PRIMARY_CTRL_PORT

    def label(self, kind):
        """launchd label of this guest's `kind` agent (host / hangwatch / dialogwatch)."""
        base = LABEL_PREFIX + kind
        return base if self.primary else f"{base}-{self.name}"

    def server_log(self):
        return "/tmp/applebridge_server.log" if self.primary else f"/tmp/applebridge_server_{self.name}.log"

    def server_env(self, base=None):
        """Environment of this guest's host_server.py instance: the hub's (`base`, host_config.launchd_environment(),
        i.e. the address and a non-local control bind — never a token) plus this row's own keys."""
        env = dict(base or {})
        env.update({"APPLEBRIDGE_DAEMON_PORT": str(self.daemon_port),
                    "APPLEBRIDGE_CTRL_PORT": str(self.ctrl_port),
                    "APPLEBRIDGE_GUEST_NAME": self.name,
                    "APPLEBRIDGE_LOG": self.server_log()})
        if not self.local:
            env["APPLEBRIDGE_REMOTE_GUEST"] = "1"
        return env

    def watch_env(self, kind):
        """Environment of this guest's hang or dialog watchdog."""
        env = {"APPLEBRIDGE_CTRL_PORT": str(self.ctrl_port)}
        if kind == "hangwatch":
            env["APPLEBRIDGE_HANG_LOG"] = f"/tmp/applebridge_hang_watch_{self.ctrl_port}.log"
        if self.ssh:
            env["APPLEBRIDGE_GUEST_SSH"] = self.ssh
            if kind == "hangwatch" and self.emulator:
                # hang_watch.py reads a remote guest's bundle from this key, the hub's own from APPLEBRIDGE_EMULATOR_APP
                env["APPLEBRIDGE_GUEST_EMULATOR_APP"] = self.emulator
        return env

    def __repr__(self):
        where = "hardware" if self.hardware else f"ssh={self.ssh!r}"
        return f"Guest({self.name!r}, {self.daemon_port}/{self.ctrl_port}, {where})"


def parse(text):
    """-> [Guest] from the table's text; raises GuestTableError naming the line for anything inconsistent."""
    guests, names, ports = [], {}, {}
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip() if not raw.lstrip().startswith("#") else ""
        if not line:
            continue
        parts = line.split(None, 4)
        if len(parts) < 4:
            raise GuestTableError(f"line {n}: need name, daemon port, control port, ssh (and an emulator path): {raw!r}")
        name, dport, cport, ssh = parts[:4]
        rest, options = (" " + parts[4].strip()) if len(parts) > 4 else "", {}
        while True:                                     # options sit at the END; the path before them may have spaces
            m = _OPTION_RE.search(rest)
            if not m:
                break
            key, value = m.groups()
            if key not in OPTIONS:
                raise GuestTableError(f"line {n}: unknown option {key!r} (known: {', '.join(sorted(OPTIONS))})")
            if OPTIONS[key] is None:
                if not value.isdigit() or not BOOT_RANGE[0] <= int(value) <= BOOT_RANGE[1]:
                    raise GuestTableError(f"line {n}: {key}= must be seconds, {BOOT_RANGE[0]}..{BOOT_RANGE[1]}, "
                                          f"got {value!r}")
            elif hasattr(OPTIONS[key], "match"):
                if not OPTIONS[key].match(value):
                    raise GuestTableError(f"line {n}: {key}= must be "
                                          f"{'a device UDID (hex, 8+ characters)' if key == 'usb' else '<width>x<height>'}"
                                          f", got {value!r}")
            elif value not in OPTIONS[key]:
                raise GuestTableError(f"line {n}: {key}= must be one of {', '.join(OPTIONS[key])}, got {value!r}")
            if key in options:
                raise GuestTableError(f"line {n}: option {key!r} given twice")
            options[key] = value
            rest = rest[:m.start()]
        emulator = rest.strip()
        if not NAME_RE.match(name):
            raise GuestTableError(f"line {n}: name {name!r} must be 1-31 of A-Z a-z 0-9 _ - (it becomes NAME= and a label)")
        try:
            d, c = int(dport), int(cport)
        except ValueError:
            raise GuestTableError(f"line {n}: ports must be numbers: {dport!r} {cport!r}")
        for p in (d, c):
            if not 1024 <= p <= 65535:
                raise GuestTableError(f"line {n}: port {p} outside 1024-65535")
        if d == c:
            raise GuestTableError(f"line {n}: daemon and control port are both {d}")
        if name in names:
            raise GuestTableError(f"line {n}: name {name!r} already used on line {names[name]}")
        for p in (d, c):
            if p in ports:
                raise GuestTableError(f"line {n}: port {p} already used on line {ports[p]}")
        if ssh not in ("-", HARDWARE) and "@" not in ssh:
            raise GuestTableError(f"line {n}: ssh must be '-' (this Mac), '{HARDWARE}' (a real Mac) or user@host, "
                                  f"got {ssh!r}")
        if ssh == HARDWARE and emulator:
            raise GuestTableError(f"line {n}: a real Mac ('{HARDWARE}') has no emulator; leave that column empty, "
                                  f"got {emulator!r}")
        names[name] = n
        ports[d] = ports[c] = n
        guests.append(Guest(name, d, c, ssh, emulator, n, options))
    local = [g for g in guests if g.local]
    if len(local) > 1:
        raise GuestTableError("more than one row with ssh '-': one emulator per machine, and the hub is one machine "
                              f"(lines {', '.join(str(g.line) for g in local)})")
    return guests


def load(path=None):
    """-> [Guest] from guests.conf, or [] if there is none (a single-guest setup without a table)."""
    path = path or CONF
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        return parse(fh.read())


def by_name(guests, name):
    for g in guests:
        if g.name == name:
            return g
    raise GuestTableError(f"no guest named {name!r} in the table")


def listener_check(table, bind, lsof_listen):
    """-> [(guest, ok, line)] for every row but the 9001 one, which start_stack.sh checks itself.

    A row's daemon port must listen on the hub's address (a wildcard bind prints as `*` in lsof), its control port
    on any address. start_stack.sh launches only this Mac's emulator; the other guests' instances are launchd agents
    that it used to start without ever looking at them (2026-10-26)."""
    listening = set()
    for line in lsof_listen.splitlines():
        m = re.search(r"(\S+):(\d+)\s+\(LISTEN\)", line)
        if m:
            listening.add((m.group(1), int(m.group(2))))
    shown = "*" if bind in ("", "0.0.0.0") else bind
    out = []
    for g in table:
        if g.primary:
            continue
        missing = []
        if (shown, g.daemon_port) not in listening:
            missing.append(f"{shown}:{g.daemon_port} (daemon)")
        if not any(port == g.ctrl_port for _, port in listening):
            missing.append(f":{g.ctrl_port} (control)")
        if missing:
            out.append((g, False, f"WARN: {g.name} — not listening on {' and '.join(missing)}. "
                                  f"Fix: ./install_guests.py --guest {g.name}; log {g.server_log()}"))
        else:
            out.append((g, True, f"OK — {g.name} on {shown}:{g.daemon_port} (+ control :{g.ctrl_port})"))
    return out


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] == ["--check-listeners"]:      # start_stack.sh step 4: the other rows' instances
        import subprocess
        try:
            table = load()
        except GuestTableError as e:
            sys.exit(f"WARN: guests.conf: {e}")
        lsof = subprocess.run(["lsof", "-nP", "-iTCP", "-sTCP:LISTEN"], capture_output=True, text=True).stdout
        for _, ok, line in listener_check(table, sys.argv[2] if len(sys.argv) > 2 else "", lsof):
            print(line)
        sys.exit(0)
    try:
        table = load(sys.argv[1] if len(sys.argv) > 1 else None)
    except GuestTableError as e:
        sys.exit(f"guests.conf: {e}")
    for g in table:
        print(f"{g.name:12} daemon {g.daemon_port}  control {g.ctrl_port}  "
              f"{'this Mac' if g.local else 'real hardware' if g.hardware else g.ssh:30} {g.label('host')}")
