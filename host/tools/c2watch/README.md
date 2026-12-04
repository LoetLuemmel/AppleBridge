# c2watch — keeps the odroid-c2 guest reachable

`c2_watch.py` runs on the hub as the LaunchAgent `de.390er.c2watch`, from a copy in
`~/Library/Application Support/AppleBridge/c2watch/` (this file is the source; copy it there after a change and
`launchctl kickstart -k gui/$(id -u)/de.390er.c2watch`). `hang_watch.py` does not fit this guest: it relaunches
emulator bundles on this Mac, while odroid-c2 is a Basilisk II in a Docker container on the C2 (`pit@192.168.3.4`).

What it does, and why each rule exists, is in the module docstring. In short (2026-11-24):

- **Dead daemon** (the host server answers "Mac daemon not connected" for 150 s) → restart the container.
- **Deaf tun0** (guest sends, bridge delivers nothing — `ip -s link show tun0`: RX grows, TX stays at ~1 or
  `dropped` climbs) → after 60 s re-attach tun0 to `br0` as root in the container; restart only if that fails.
  Random on about every second container start that day; independent of how the container was stopped.
  **Measured 12:34 the same day: the re-attach did NOT cure it** (`tx 1 -> 1`) - tun0 was on `br0` and forwarding,
  as in every deaf case so far. So the re-attach is tried only when tun0 is NOT on `br0` in forwarding state
  (checked first); otherwise the watch goes straight to the restart.
- **Clean restarts**: `docker restart` alone hard-kills Basilisk 10 s after SIGTERM, while System 7 is still asking
  "Are you sure you want to shut down?". The watch CLICKS the dialog's Shut Down button (not Return: with the
  AppleBridge console in front, Return went into its command line) and waits for the guest to power off.

- **Evidence first**: before every restart the guest's screen is saved on the C2 as
  `~/basilisk/data/fb/before_<stamp>_restart.bin` (last 20; `host/fb_export.py` reads them).

Log: `/tmp/c2_watch.log`. One probe by hand: `/usr/bin/python3 c2_watch.py --once`.

## Pause it for anything slow (2026-12-04)

A desktop rebuild, an installer's first boot or any long cold start keeps the daemon away for minutes — which the
watch cannot tell from a dead daemon. On 2026-12-04 it restarted the container in the middle of a desktop rebuild,
and the next boot hung for good (100 % CPU, ignored SIGTERM, needed a hard `docker restart`). Pause it first:

    /usr/bin/python3 c2_watch.py --pause 30m     # 90s / 30m / 2h / 45 (= minutes); at most 4 h
    /usr/bin/python3 c2_watch.py --status
    /usr/bin/python3 c2_watch.py --resume

The pause is a file, `~/.applebridge/c2watch.pause`, holding the time it ends; the running agent reads it every
cycle, so nothing needs restarting. It always ends by itself (a forgotten pause would switch the guard off), and
the time the daemon was away during a pause does not count once it ends.

The guest table marks this guest `restart=shutdown` (`host/guests.conf.example`): `mac_reboot` is refused for it and
`mac_update_daemon` says to activate with `mac_shutdown` — its restart policy cold-starts it, and a warm restart
hangs it (STOERUNGEN.md on the C2, Stoerung 1 and 7; again on 2026-12-04).
