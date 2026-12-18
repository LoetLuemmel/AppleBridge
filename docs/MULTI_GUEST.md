# Many guests: one hub, one address, a port pair per guest

Design for running **n BasiliskII guests** (target: 10 and more) against one AppleBridge hub. It replaces the
two-guest arrangement of 2026-10-01 (a second host-server instance on a second address of the dev Mac), which
D-027 retired together with every alias. Status of the work lives on the ledger, not here.

## Rules this design starts from

- **One emulator per machine** (operator, 2026-10-26). A guest is identified with the Mac it runs on; two
  emulators on one machine are out of scope and stay unmeasured. This keeps every per-machine mechanism
  (real mouse over ssh, framebuffer export, hang/dialog watchdogs, the boot shepherd) one-to-one.
- **The host address is a real, router-reserved address — never an alias** (D-027). On the hub that is Wi-Fi's
  own `.232`; there is exactly one of it, so guests cannot be told apart by address.
- **A guest cannot reach a server on its own machine over `etherhelper`** (D-015, hairpin), and the guests
  need AppleTalk (AppleShare volumes), so they keep `etherhelper` on their own machine's NIC and dial the hub.
  Every host server therefore runs on the hub.

## Topology

```
 guest machine k (one BasiliskII, etherhelper on its own NIC)
   daemon  ──TCP──▶  hub .232 : <daemon port of k>      host_server instance k
                                                          control  127.0.0.1 : <control port of k>
 Claude / MCP / wish runs  ──▶  control port of k  (one per guest, as 9001 and 9011 are today)
```

One `host_server.py` **process per guest**, each with its own daemon port and its own control port, all bound
to the hub's one address. The process code does not change shape: it already serves exactly one daemon, and
the second-instance mechanism (`APPLEBRIDGE_CTRL_PORT`, `APPLEBRIDGE_LOG`, `APPLEBRIDGE_REMOTE_GUEST`) already
exists. What is new is that the **daemon port** becomes configurable on both ends.

### Why a process per guest, not one server for all

| | process per guest (chosen) | one multiplexing server |
|---|---|---|
| host code | unchanged in shape; ports from the environment | ~70 single-link sites in 2 736 lines rebuilt (heartbeat, reconnect, streaming, locks) |
| fault isolation | a wedged link or a crash takes down one guest | one fault reaches every guest |
| guest identity | the port | a name in HELLO, required, since slirp guests share one source address |
| cost | n processes and n launchd agents (each a few MB) | one process |

At 10–20 guests the process count is not a burden; the rebuild and the shared fate are.

## The guest table

One untracked, machine-specific file on the hub, `host/guests.conf` (shipped as `host/guests.conf.example`;
R1: no addresses in tracked runtime files). One line per guest:

```
# name      daemon  control  ssh                           emulator (on that machine)
dev2019     9000    9001     -                             /Users/…/Basilisk/BasiliskII-ab.app
mbp2013     9010    9011     pitforster@192.168.3.158      /Users/…/BasiliskII/BasiliskII-ab.app
claudia     9020    9021     test@192.168.3.167            /Users/test/Documents/BAII/BasiliskII/BasiliskII-ab.app
odroid-c2   9030    9031     pit@192.168.3.4               /home/pit/basilisk (docker: basilisk-odroid-c2)
```

**Guest addresses** (the guests' own Open Transport TCP/IP, set *Manually*; the addresses the hub log shows in
`Mac connected from (…)`):

| guest | machine | guest IP | network backend |
|---|---|---|---|
| dev2019 | dev2019 (hub, `.232`) | `192.168.3.244` | `etherhelper` |
| mbp2013 | MacBook Pro 2013 (`.158`) | `192.168.3.245` | `etherhelper` |
| claudia | Claudia's MacBook Pro (`.167`, account `test`) | **none on the LAN**: DHCP from slirp (`10.0.2.15`); the hub sees the host's `.167` | `slirp` (since 2026-12-12; before: `etherhelper`, fixed `.246`) |
| odroid-c2 | ODROID-C2, Linux/arm64 (`.4`) | **DHCP** from the router (seen: `192.168.3.56`) | `ether tun`, bridged to the LAN |

**Do not choose a fixed address because it does not answer a ping.** On 2026-11-08 odroid-c2 was set to
`.247`, the next number after `.246`. `.247` did not answer a ping then, but it belonged to another LAN device
(MAC `44:e4:ee:ce:81:7c`, AirPlay on port 7000, nginx on port 80). That device was asleep, or the router
handed out the address later. Open Transport then reported *"Another device … is using the same IP address"*.
The daemon lost its heartbeat again and again, and in the end OT shut the interface down. A fixed guest
address has to come from the router: a reservation, or a range outside the DHCP pool. Do not guess it. The
daemon dials the hub and the hub identifies the guest by name, so AppleBridge itself never needs a fixed
guest address.

odroid-c2 therefore uses DHCP. Its MAC is `fe:fd:00:00:00:07`: under `ether tun`, BasiliskII builds the MAC
from its PID, and inside the container that PID is always 7. The MAC is therefore stable, so a router
reservation for it is possible if a fixed address is ever wanted.

**The `etherhelper` guests stay on fixed addresses: DHCP works there, but it hands out the wrong address.**
On 2026-11-08 the dev2019 guest was switched to *Using DHCP Server*. The router answered, and the guest got
`192.168.3.154`, which is **`en8`'s own address**, the NIC that `etherhelper` drives. The likely cause: under
`etherhelper` the guest sits behind Basilisk's MACNAT, so the router sees `en8`'s MAC
(`00:0c:6c:0b:0e:ad`) and not a MAC of the guest's own. Host and guest then share one IP. The daemon
reconnected from `.154` and AppleShare stayed mounted, so nothing failed visibly, but the address was taken
twice. The guest was set back to *Manually* `.244`. Expect the same on every `etherhelper` guest (mbp2013).
The rule: **Linux guests on `ether tun` have their own MAC and can use DHCP. macOS guests on
`etherhelper` do not have their own MAC and need a fixed address outside the DHCP pool.**

**A guest on `slirp` needs no LAN address at all** (claudia, since 2026-12-12). On 2026-12-12 claudia's fixed
`.246` collided again: the router had handed `.246` by DHCP to another machine on the LAN (Mac Pro, MAC
`9c:35:eb:ee:da:e6`), because `.246` lies inside the DHCP pool. The fix without touching the router:
`ether slirp` in the account's `~/.basilisk_ii_prefs` (backup `~/.basilisk_ii_prefs.bak-etherhelper-20261212`)
and *Using DHCP Server* in the guest's TCP/IP control panel; slirp hands out `10.0.2.15`. The daemon dials
out through slirp's NAT, so the hub shows the guest's **host** address (`.167`) in `Mac connected from (…)`;
`Echo` and `Date` over control port 9021 answered at once. slirp also needs no `etherhelpertool` and therefore
no passwords at launch, which makes unattended relaunches possible. Prefer slirp for a new macOS guest unless
it must be reachable *from* the LAN (slirp is outbound only).

### The Linux guest (odroid-c2, since 2026-11-08)

BasiliskII (macemu fork, `fb-export` branch, built for arm64 without JIT) runs in Docker on the C2.
The display is Xvfb, input is `xdotool`, and screenshots come from the `fb-export` dump. VNC is TigerVNC
`X0tigervnc` on `127.0.0.1:5900`, reached through an ssh tunnel. The Debian `x0vncserver` wrapper is not
used: after a client disconnected, it killed the display.

- **AppleTalk works**: the AppleShare volumes mount at boot. On Linux the guest is bridged instead of
  using `etherhelper`. The prefs say `ether tun`. BasiliskII creates `tun0` (TAP mode), and a
  systemd-networkd rule on the host (`Name=tun*` → `Bridge=br0`) puts it into the LAN bridge `br0`,
  which also holds the C2's own address. The `etherconfig` script is a no-op, because iproute2 drops
  file capabilities when it does not run as root.
- **Rights**: the container uses `--network host`, `--cap-add NET_ADMIN` and `--device /dev/net/tun`.
  BasiliskII runs as an unprivileged user with `setcap cap_net_admin+ep`. As root it starts its threads
  with `SCHED_FIFO`, which the container refuses, and the container crash-loops.
- **Firewall**: Docker sets `FORWARD DROP` and loads `br_netfilter`, so bridged guest traffic needs
  `ufw route allow in on br0 out on br0`.
- **Keep LAN multicast away from the guest, or it freezes.** The bridge hands the guest everything the LAN
  floods: about 15 frames/s here, almost all mDNS/Bonjour (`01:00:5e:00:00:fb`, `33:33:00:00:00:fb`) plus
  IPv6, SSDP and STP. The emulated Mac on the C2 (no JIT) processes each frame in its Ethernet interrupt.
  Under that load it stops draining `tun0`: the guest sends a few frames and then nothing, `tx_dropped`
  on `tun0` climbs into the thousands, and the daemon hangs at `connect: open endpoint`, together with
  the whole emulator. Measured on 2026-11-08 with everything else unchanged: without the filter the guest
  hung (1889 frames dropped, no HELLO after 150 s); with it the guest said HELLO after 21 s with 0 frames
  dropped. It had run unfiltered earlier that morning, while the LAN was quiet, which is why this hides.
  The fix is an nftables `bridge` table on the host. Towards `tun*` it passes broadcast, AppleTalk
  multicast (`09:00:07:…`) and unicast, and drops every other multicast. It lives in
  `/etc/nftables.d/basilisk-tun-filter.nft` and is loaded at boot by `basilisk-tun-filter.service`. The
  drop counters (`nft list table bridge basilisk_tun_filter`) show it working: 651 frames kept away within
  a minute of boot.
  Two more rules come first in both chains since 2026-11-20: towards `tun*`, drop **802.1Q-tagged frames**
  and **IPv6**. After the router was hardened the guest also received VLAN-tagged frames (1518 bytes for
  a full frame) and IPv6, and it stopped draining `tun0` a few frames after boot again.
  `host/linux_guest/tun_filter_vlan.sh` adds them (backup first, idempotent) and
  `host/linux_guest/tun_capture.sh` shows what still reaches the guest: the filter's drop counters, the
  `tun0` counters, and the top MACs and EtherTypes of a short `tcpdump`. Both run from the hub over ssh
  and need sudo on the C2.
- **DHCP from the router works** on this backend, and the guest uses it. See the guest address table
  above for why it is not set to a fixed address.
- **Watchdogs**: `hangwatch` and `dialogwatch` are macOS-only (`cliclick`/`osascript`). Their agents for
  this row are installed but disabled. Only the host agent runs.
- **Gestures and host screenshots (2026-11-08)**: the hub runs `cliclick`, `osascript`, `screencapture` and
  `sips` *on the guest's machine* over SSH (`guest_remote.py`). The first THINK wish on the C2 failed with
  `osascript: command not found`. `host/linux_guest/ab_linux_shim.py` now answers to all four names on the C2:
  - `cliclick` becomes an `xdotool` chain run with `docker exec` in the container;
  - `osascript` handles exactly the scripts the hub sends: window geometry, frontmost, raise, and Cmd-Q;
  - `screencapture` takes the frame from the `fb-export` dump;
  - `sips` handles the size query.

  Any other form exits 1 with "unsupported". `host/linux_guest/install.sh user@host` installs it with no sudo:
  - `~/.applebridge/` holds the config, a `lib/` folder, and a copy of the emulator binary for the
    `fb-export` marker check;
  - `cliclick` is linked into `~/Documents/BasiliskII/tools/`;
  - the other three are linked into `~/.applebridge/bin`, which a line at the **top** of `~/.bashrc` puts on
    the PATH.

  `fb_export.py` reads `~/.applebridge/fb_dump` on the guest, if present, for the dump path. It resolves the
  bare binary name that Linux `ps` returns in `~/.applebridge`. Mac guests have neither, so nothing changes
  for them. **Keys**: off macOS, BasiliskII swaps Option and Command (`swap_opt_cmd` defaults to true), so
  Command is X11 `alt`. Results:
  - wish `Fakultaet` (S14) built on odroid-c2 and passed 4/4 tests in 209 s;
  - `project_build.host_cmd_q`'s osascript Cmd-Q quit a launched SimpleText (PROCLIST before/after).

- **The hub's MCP server drives them too (2026-11-09).** With `guest` set to a row that has an ssh target,
  `mac_fb_screenshot`, `mac_host_click`, `mac_host_menu`, `mac_host_type`, `mac_host_move` and `mac_host_screenshot` run on that guest's own machine
  through `guest_remote.py` for the duration of the call; the result says `via: ssh user@host`. They were refused
  before, which left remote guests with the bridge screenshot (blind while a menu or modal dialog tracks) and with
  no way to reach a menu item without a shortcut or a modal button. `mac_menu_front`, `run_applescript` and
  `bridge_doctor` act on the hub alone and stay refused. The guest's screen size for the title-bar arithmetic
  comes from `~/.basilisk_ii_prefs` on its machine (the default 1024x768 where there is none, as on the C2).
  Measured on odroid-c2 from the hub: a framebuffer screenshot 0.19 s once the SSH master is up (0.31 s cold,
  bridge screenshot 0.56 s), a host click 1.3 s.

- **Port pairs by convention, explicit in the table:** guest k gets `9000+10k` (daemon) and `9001+10k`
  (control). This keeps today's `9000/9001` for the first guest and `9011` for the 2013's control port. Ten
  guests use 9000–9091. The table, not the rule, is authoritative; the installer refuses duplicates.
- `ssh = -` marks the guest on the hub itself. Every other row is a guest on another Mac; its instance runs
  with `APPLEBRIDGE_REMOTE_GUEST=1`, which refuses the `HOST*` verbs (they act on the hub's own screen).
- `ssh = hw` marks **a real Mac** — a PowerBook, an SE/30 — that dials the hub over its own network card
  (2026-11-21, a PowerBook Duo 230). Its row installs the **host server only**: the hang and dialog watchdogs
  stop and relaunch an *emulator*, and a real Mac has none to relaunch and no shell to reach. Its instance also
  runs with `APPLEBRIDGE_REMOTE_GUEST=1`, and the MCP server treats it as a guest off the hub. The emulator
  column stays empty (the parser refuses a path there). It does not count as the hub's one emulator.
- A row may **end with options**, `key=value`, after the emulator path (or after `hw`); unknown keys and values
  are refused. The one option, `restart=shutdown`, marks a guest that must not be warm-restarted: `mac_reboot`
  is refused for it (`force: true` overrides) and `mac_update_daemon` names `mac_shutdown` as the step that
  activates a new daemon. It exists for a guest whose supervisor cold-starts it after a power-off — the
  odroid-c2 container — and that hangs on a warm restart (2026-12-04). The default is `restart=reboot`.
- `name` is the guest's identity everywhere: launchd labels (`de.390er.applebridge-host-<name>`,
  `…-hangwatch-<name>`, `…-dialogwatch-<name>`), log files (`/tmp/applebridge_server_<name>.log`), the wish
  runs' guest list, and the identity check below. **Except the row with control port 9001**, which keeps the
  single-guest names (`de.390er.applebridge-host`, `/tmp/applebridge_server.log`): `start_stack.sh`,
  `deploy_host.sh`, `bridge_doctor` and every note name those, and a rename would break them for no gain.

The table **replaces** the `APPLEBRIDGE_REMOTE_*` and `APPLEBRIDGE_LOCAL_GUEST_*` keys in `local.env` and
`install_remote_guest_service.sh`; `local.env` keeps what is about the hub (`APPLEBRIDGE_HOST_IP`, the AFP
password, alert targets).

### A guest on an iPad (PocketShaver, since 2026-12-18)

PocketShaver (SheepShaver for iOS/iPadOS, Mac OS 8.6-9.0.4) on an iPad is a `hw` row: the host server only, no
watchers - there is no emulator process on this Mac to watch or restart.

```
ipad        9100    9101     hw  usb=<the iPad's UDID> screen=1112x834
```

- **Network:** PocketShaver's slirp NAT. Guest TCP/IP manual `10.0.2.15`, router `10.0.2.2`, DNS `10.0.2.3`; the
  daemon dials the hub's own address, the host server sees the iPad's LAN address. No AppleTalk, so `NBPLOOK`
  has nothing to find. AppleShare works by address through the Chooser (*Server IP Address…*) only: `AFPMOUNT` by IP
  (0.8d87) opens no TCP connection under PocketShaver's slirp — nor does the Chooser's own alias — although the same
  record mounts under SheepShaver (2026-12-18, cause unknown).
- **JIT and (re)start:** `host/tools/pocketshaver_launch.py --device <id> --guest ipad --peer <iPad ip>` shuts the
  guest down cleanly, relaunches the app suspended, attaches and detaches lldb (JIT needs a debugged process), and
  checks PocketShaver's `jit-log.txt`. Mac OS is then booted by hand on the iPad. It works without the USB cable too: `devicectl` reaches a
  paired iPad over Wi-Fi (`coredevice.local`), and the whole relaunch, lldb included, took 40 s that way (2026-12-18).
- **Without the cable** the bridge itself is unaffected (it runs over Wi-Fi and slirp anyway); only the USB picture
  below fails, after ~33 s. The iPad does not charge then, with Auto-Lock off.
- **Keep the iPad awake:** iOS suspends the app with the screen; the guest drops off the bridge and an AppleShare
  session is lost (2026-12-18, twice). Auto-Lock *Never* while it works.
- **`Unix` only after a cold start:** the host-folder volume (the app's Documents folder, not this Mac's share) is
  missing after *Special → Restart* inside Mac OS; relaunch the app instead.
- **A picture while the guest is blocked (2026-12-18):** with the iPad on USB, `usb=` and `screen=` make
  `mac_host_screenshot` take the iPad's own screen over USB (`host/ios_screen.py`, the QuickTime road through
  CoreMediaIO: no root, no daemon; ~5 s; the 1600x1200 frame scaled to the guest's 1112x834, so `region` is in guest
  coordinates; the reply says `via: usb`). `idevicescreenshot` fails on iPadOS 17 ("Invalid service"), and
  pymobiledevice3 needs a root tunnel. The UDID is `idevice_id -l`'s. After a capture the iPad is off the device list
  for a few seconds, and a process that searches during that gap keeps it off (measured 2026-12-18: back-to-back
  captures alternated ok / miss). So the first look is 4 s, a miss is followed by 8 s with no process, then a full
  20 s search: a capture right after another takes ~20-25 s instead of failing, one with a pause before it ~5 s.
- **The other host-side tools do not apply:** `mac_host_click`/`menu`/`type`/`move` drive this Mac's emulator window
  and there is none; a menu is reached with `mac_pointer`'s `menu` gesture.
- **A front app's menu without aiming (Route B, 2026-12-18):** put `ABMenuInit` (`mac/journal/msinit.a`, 449 bytes)
  into *Systemordner:Systemerweiterungen* and restart; `MSINSTALL` adopts the boot patch. `mac_menu_front` then
  dispatches an item with the daemon's synthetic menu-bar click — no menu opens, no pixel is aimed. With the Finder in
  front (click the desktop first): `mac_menu_front(guest="ipad", command="abou", program="Macintosh
  HD:Systemordner:Finder")` opened *Über diesen Computer*, `command="clos"` closed it. `program=` is needed because
  the Finder is not in the guest's catalog cache; `name=` works too (resolved from the Finder's `fmn2`).

## Daemon changes

1. **`TCPPORT=` in AppleBridge Prefs** — the port the daemon dials (`PORT=` is taken: it selects the serial
   port). Absent ⇒ `9000`, so every existing guest keeps working unchanged. `BRIDGE_PORT` becomes the default,
   not the only value; `ABConnect` and the status line take the configured port.
2. **`NAME=` in AppleBridge Prefs, reported in the HELLO reply** — the guest's name from the table.
3. **`SavePrefs` keeps lines it does not understand.** Today it rebuilds the file from its struct, and four
   programs compile `prefs.c` (daemon, AppleBridgeConfig, watchdog `ABwd`, installer). Any of them built
   before this change would silently drop `TCPPORT=` on its next save, and that guest would fall back to 9000
   — onto the first guest's server — without an error. Carrying unknown lines through makes every future key
   survive older binaries; the four programs are rebuilt together once, and from then on the problem is gone.
4. A changed `TCPPORT=` takes effect at the next connect (the same re-read that adopts `NET=`); a running link
   is not torn down for it.

The port and name are written into a powered-off image with the existing seeding path
(`install_bridge.py --seed-guest-prefs`, generalised from `IP=` to the three keys), or set in AppleBridgeConfig.

## Identity check (why the name is needed although the port identifies the guest)

A guest with a wrong port — a stale prefs file, an old binary that dropped `TCPPORT=`, a cloned image — reaches
**another guest's** server and is served as that guest with full health. The same trap was recorded for
addresses on 2026-07-29: with two hosts listening on :9000 on one LAN, a guest with the wrong `IP=` connects to the
other machine and reports full health — the "reports success, does nothing" class. So each instance knows the name its row expects (`APPLEBRIDGE_GUEST_NAME`), and:

- the daemon's HELLO reply carries `NAME=`; a mismatch **refuses the link** and logs both names;
- a daemon that reports no name (an old build) is accepted with a warning, so the migration is gradual;
- `bridge_doctor` reports the expected and the observed name per guest.

The check cannot separate two guests that carry the **same** name. On 2026-12-18 the iPad booted a copy of the
SheepShaver disk: both dialled 9080 as `sheepshaver` and took the link from each other every few seconds, and a
command sent "to the iPad" ran on whichever guest held it. A copied disk therefore gets its own identity before it
runs next to its original: `install_guests.py` prints the `TCPPORT=`/`NAME=` each row's guest must carry, and
`host/tools/guest_prefs.py <row> --peer <ip> [--via <row it dials now>]` writes them - only after `lsof` shows that
peer on the daemon port it talks through.

## Host changes

- `host_server.py`: `HOST_PORT` from `APPLEBRIDGE_DAEMON_PORT` (default 9000); expected name from
  `APPLEBRIDGE_GUEST_NAME`; the HELLO parse reads `NAME=`.
- **`host/install_guests.py`** reads the table and writes, per row, the host-server, hang-watch and
  dialog-watch agents with that row's environment; rows removed from the table have their agents booted out.
  It replaces `install_host_service.sh`'s single agent, `install_remote_guest_service.sh`, and the per-port
  logic in `install_hang_watch.sh` / `install_dialog_watch.sh`.
- `deploy_host.sh` restarts every instance in the table (today: the first, plus the remote one if present).
- `start_stack.sh` checks every instance listens on its daemon port; it still launches only the hub's own
  emulator (one per machine — the other machines start their own).
- `bridge_doctor`: one section per guest (listener, peer, expected/observed name); `DAEMON_PORT` and
  `CONTROL_PORT` from the row.
- Consumers that hold a guest list read the table: `xavier-eval/wunsch_build.py` (`GUESTS`, today a fixed
  `local`/`remote` pair), the boot shepherd and the watchdogs (per row).

## MCP

Today one MCP server serves one control port; the 2013 needed a second, locally registered server. At ten guests
that becomes ten servers. The tools gain an optional **`guest`** parameter resolved through the table (default:
the first row, so every existing call is unchanged); the `REMOTE_GUEST` refusals apply per call instead of per
server. This is a phase of its own — the bridge does not depend on it.

## Phases, each with its acceptance test

1. **Port and name in the daemon; port in the host.** `TCPPORT=`/`NAME=`, `SavePrefs` round-trip, HELLO
   `NAME=`; `APPLEBRIDGE_DAEMON_PORT`/`APPLEBRIDGE_GUEST_NAME` in the server. *Accept:* the hub's own guest,
   seeded with `TCPPORT=9010`, connects to an instance on `.232:9010`; with a wrong `NAME=` the link is
   refused and both names are logged; an untouched guest without the keys still connects on 9000; saving
   prefs in the rebuilt AppleBridgeConfig keeps a foreign test key.
2. **The table and the generated agents.** `guests.conf`, `install_guests.py`, migration of `local.env`.
   *Accept:* two rows (hub + 2013) come up from the table alone after a reboot of the hub, both answer `Echo`
   on their control ports, removing a row removes its agents.
3. **Consumers.** doctor per guest, `start_stack.sh`, `deploy_host.sh`, the wish runs' `GUESTS`.
   *Accept:* a wish run on the second guest addressed by name; the doctor names a guest that dials the wrong port.
4. **MCP `guest` parameter.** *Accept:* one MCP server drives two guests; a `HOST*` tool on a remote row is refused.

## Decision

Accepted as **D-028** in `DECISIONS.md` (2026-10-26), with the evidence, the alternatives and the falsifier.
