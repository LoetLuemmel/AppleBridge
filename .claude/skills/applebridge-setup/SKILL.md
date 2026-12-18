---
name: applebridge-setup
description: "Set up AppleBridge on a new host (install_bridge.py, slirp branch) and add, change or clone a guest (guests.conf, install_guests.py, TCPPORT=/NAME=). Load for a first install, a new guest, or a guest that is refused or on the wrong port."
---

# Installing a host and adding guests

*Moved verbatim out of the root `CLAUDE.md` (2026-11-01) so it loads only when needed; the always-apply rules stay in the root file.*

## First install
**On a machine that has never run it:** `cd host && ./install_bridge.py --dry-run`, then without the flag. It configures the **slirp** branch and nothing else (D-018): it discovers the emulator bundle, writes `ether slirp`, generates `host/local.env` with **no** host address (slirp needs the `0.0.0.0` bind), installs the launchd agent, and prints the guest-side values — labelled by *whose* address each one is, which is the R5 trap. The guest's TCP/IP step is now **one dropdown**: slirp answers DHCP and supplies all four values including the name server (measured 2026-07-28), so the field that gets left empty cannot be. It **refuses** a host already running `etherhelper` rather than converting it (`--force-slirp` overrides), and refuses to touch prefs while an emulator is running. `--seed-guest-prefs <image.dmg>` writes `IP=` into a powered-off image (bytes + CR endings, every other key preserved). **No AppleTalk on that branch** — that is the stated cost, not a fault, and `bridge_doctor` reports a configured slirp host as INFO for the same reason.

## Many guests, one hub
**Many guests, one hub (D-028, 2026-10-26).** Every guest runs on its own Mac (one emulator per machine) and dials
this Mac's one address `.232` on its own **daemon port**; this Mac runs one `host_server.py` per guest on its own
**control port**. Both come from one table, `host/guests.conf` (untracked; `guests.conf.example`, `docs/MULTI_GUEST.md`):
`./install_guests.py` writes host server + hang watch + dialog watch per row and removes agents of rows that are gone
(re-run after every edit; `deploy_host.sh` syncs code, not configuration). A full run restarts **every** guest's
agents and drops their live links — for one new or changed row use `--guest <name>` (2026-10-26). The guest's side is `TCPPORT=` and `NAME=` in
its AppleBridge Prefs (daemon 0.8d48+) — typed into AppleBridgeConfig's **Port** and **Name** fields since 2026-12-18 (PR #422), no text editing; an instance **refuses a guest reporting another name** (`HELLO: REFUSED`), so a
guest on the wrong port cannot be served as another guest. The 9001 row keeps the single-guest label and log; other rows
get `…-<name>` (`/tmp/applebridge_server_<name>.log`). A guest on another Mac runs with `APPLEBRIDGE_REMOTE_GUEST=1`
and **refuses every `HOST*` verb** — they act on this Mac's own screen and mouse. Host scripts take the guest by control port
(`APPLEBRIDGE_CTRL_PORT`, `APPLEBRIDGE_GUEST_SSH`). **MCP: one server for every guest** (D-028 phase 4, 2026-10-26) —
every guest-reaching tool takes an optional `guest` (a row name: `mac_screenshot(guest="claudia")`), talks to that
row's control port for that one call and says `guest` in its result; omitted, it is this server's own guest. Tools that
act on this Mac's own screen/mouse/stack are refused per call for a guest on another machine. The older second server
(`applebridge-remote`, `APPLEBRIDGE_CTRL_PORT=9011`, registered locally) still works but is no longer needed. Cloning
a guest for it: change the clone's own TCP/IP address too, not only `IP=` in AppleBridge Prefs — two guests with one
address shut each other's TCP/IP down.
