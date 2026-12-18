---
name: applebridge-gui-driving
description: "Drive the AppleBridge guest's GUI: synthetic input (mac_type/mac_key/mac_click), key codes and modifiers, menus and modal dialogs, the journaling driver, real-mouse host gestures (mac_host_click/menu/screenshot, guest_input.py), the DISKINFO/MONITOR verbs and AppleShare mounting (NBPLOOK/AFPMOUNT). Load before clicking, typing or opening menus in the guest, or mounting a volume."
---

# Driving the guest GUI

*Moved verbatim out of the root `CLAUDE.md` (2026-11-01) so it loads only when needed; the always-apply rules stay in the root file.*

## Driving the guest
- **Synthetic input** — `mac_type` / `mac_key` / `mac_click` post into the OS event queue, delivered to the **front** app. The daemon stamps `evtQModifiers` via `PPostEvent` *and* holds the low-memory `KeyMap` bits, so Command shortcuts reach the front app's `MenuKey`.
- **A key-down message has two halves**, and applications disagree about which one to trust: the low byte is the character, the next byte the **physical key**. `mac_key`/`mac_menu` derive the key code from the character (`_CHAR_KEYCODES`); `key_code` overrides, and `APPLEBRIDGE_KEY_LAYOUT=de` swaps Y/Z for a QWERTZ `KCHR`. **Never probe key injection with Cmd-A** — `a` *is* key code 0, so that test passes even when the code is wrong. That blind spot hid a defect for three weeks. See `docs/INPUT_MODIFIERS_AND_MENUS.md`, [[applebridge-input-modifiers-menu]].
- **A screenshot costs what it shows** (2026-08-30): `SCREENSHOT2` crops, PackBits-packs and XOR-deltas in the daemon, so a screenshot→click→screenshot loop pays ~0.15 s per look after a 0.45 s first frame on a link (enc 3, Up predictor, measured in THINK C against the real framebuffer: PackBits alone 1.39:1, with the Up predictor 13.6:1). If `mac_screenshot` reports `encoding: raw` or takes 4–5 s again, an old daemon is answering or the launchd host copy predates `deploy_host.sh` — the first five measurements after the swap looked exactly like that, with no error anywhere. `ProcessRequest` in `main.c` sits at the 68K 32 KB frame edge: a verb with real locals gets its own function (`docs/OPERATING_NOTES.md`, 2026-08-30).
- **`launch_app(path, document=…)`** (0.8d47) hands the app an `'odoc'` in its launch parameters: the THINK Project Manager opens straight onto a project instead of its modal picker; wire form `LAUNCH:<app><TAB><doc>`.
- **Tracking loops poll the hardware pointer**, so no synthetic click reaches a menu, a Standard File list, or a modal dialog. Two ways round it: the **journaling `DRVR`** on the daemon's own menus, or the host's real mouse (see *Driving the guest's real mouse* below).
- **Journaling driver** (`mac/journal/ABJournal.a`) — drives the daemon's **own** menu bar and modals: `JMENU` (popups), `JABOUT`, `MENU:<title>:<item>` by name, `JSF` for modal Standard File, plus `JSAFE`, an interrupt-time Time Manager watchdog that zeroes `JournalFlag` to recover a modal spinning at 100 %. **The mechanism that makes `JSF` work:** `SetFrontProcess(self)` is *asynchronous* and `ModalDialog` never yields, so the daemon pumps `WaitNextEvent` until `GetFrontProcess` confirms it is truly front — and **bails before opening the modal** if the switch never lands, because a failed foreground would peg the CPU. A spike (`JPROBE`) proved reaching an **arbitrary front app** is a dead end: `MenuSelect` uses the caller's menu list. Foreign shortcut-less menus stay host-`cliclick`-only. `docs/JOURNALING_MENU_BY_NAME.md`, [[applebridge-journaling-driver-feasibility]].
- **`mac_menu_front`** reaches a *front* app's menu by numeric id through the Route-B `MenuSelect` trap patch installed by a boot INIT (local Basilisk via the host pointer; real hardware via the daemon's own click). **The Finder takes its run-time IDs, 256 + bar position** (About = 256,1), never its `fmnu` resource IDs; with the Finder in front give `name=` or `command=` (4CC, e.g. `shcl`) and the tool resolves them: `docs/OPERATING_NOTES.md`, 2026-12-10.

## Volume info & the monitor window
```bash
printf 'DISKINFO\n\n' | nc localhost 9001              # every mounted volume
printf 'DISKINFO:AppleShare\n\n' | nc localhost 9001   # one, by name
printf 'MONITOR:0\n\n' | nc localhost 9001             # hide the Verbose console
printf 'MONITOR:1\n\n' | nc localhost 9001             # show it again
```
`DISKINFO` answers `name\tvRefNum\ttotalBytes\tfreeBytes` from `PBHGetVInfo` — no ToolServer, so it also works where none is installed, and it is the question that follows every `AFPMOUNT`. **A volume name must carry a trailing colon**: without one the File Manager reads it as a *file* on the default volume and quietly answers about **that** volume instead (`DISKINFO:AppleShare` reported `MeinMac` until fixed); both verbs normalise either spelling.

`MONITOR:0/1` gets the console out of the way while the guest's GUI is driven. Hiding uses `HideWindow`, not the close box's teardown, so **commands keep being logged while hidden** and the history is there when it returns. *Known cosmetic limitation:* after `MONITOR:1` the title bar stays blank until the window is clicked — a background application's window is never activated by `ShowWindow`/`SelectWindow`, and seven approaches (incl. `PaintOne`, `SetWTitle`, `HiliteWindow`, a full rebuild) did not paint it. Do **not** "fix" it with `MoveWindow`: that call takes the *structure* origin while the port gives the *content* origin, so nudging the window walks it up one title-bar height per show until the bar disappears under the menu bar.

The daemon's **Apple menu now opens desk accessories and control panels** (`OpenDeskAcc`). Before that it drew the entries but picking one did nothing at all — which is also why the Chooser could not be opened from the daemon.

## AppleShare without the Chooser
Two verbs on the control port (no ToolServer, no GUI):

```bash
printf 'NBPLOOK:=\n\n' | nc localhost 9001                      # who is out there
printf 'AFPMOUNT:*:ApfelNetz:AppleShare:::1\n\n' | nc localhost 9001   # guest mount
printf 'AFPMOUNT:*:<srv>:<vol>:<user>:<pw>:2\n\n' | nc localhost 9001  # cleartext login
printf 'AFPMOUNT:*:192.168.3.101:AppleShare:<user>:<pw>:2\n\n' | nc localhost 9101  # by IP (AFP/TCP)
```

`AFPMOUNT:<zone>:<server>:<volume>:<user>:<password>[:<uam>]` builds an `AFPVolMountInfo` and calls `PBVolumeMount`; `uam` is `1` (guest) or `2` (cleartext, default). Both verified live against a netatalk server (which *does* offer cleartext). Replies `<volume>\t<vRefNum>` — read the name back, a duplicate gets renamed by the server. Named errors: `-5062` already mounted, `-5023` login rejected (wrong password **or** cleartext refused), `-47` volume busy.

**By IP address (0.8d87):** put an IPv4 address in the server field, `a.b.c.d` or `a.b.c.d,port` (default 548), and the daemon builds an `AFPXVolMountInfo` with one IP+port tag instead: AFP over TCP, **no AppleTalk needed**. It is the only headless route on a guest without AppleTalk (PocketShaver on slirp: its Chooser can only do "Server IP Address…"). Needs AppleShare client 3.7+ (Gestalt `'afps'` bit 29); an older client gets a plain refusal instead of a misleading server error. The parser is strict on purpose — `Server 2.0` stays a name; `tests/test_afp_mount.py` compiles the daemon's own parser to pin it. **Measured 2026-12-18:** SheepShaver (OS 9, etherhelper) takes the record and talks to the server over TCP; System 7.6.1's client 3.6.3 has no TCP and is refused by the Gestalt check. **PocketShaver on slirp: `PBVolumeMount` by IP opens no TCP connection at all** (server-side `ss` stays empty; -5016 after 30–60 s) — Apple's own record from the Chooser's alias fails the same way, so it is not the record; cause unknown. There the Chooser's "Server IP Address…" is the route (driven via TYPE/KEY, see the iPad notes). Never issue `PBVolumeMount` ASYNC (`$A660`) from a tool and spin on `ioResult`: it froze the PocketShaver guest solid.

- **The password is in the clear** — nothing else fits in the mount record. It is masked in the daemon's Verbose console (`…:AppleShare:***`), the host logs only `AFPMOUNT <server>:<volume>`, and a *mistyped* AFP verb is redacted before the fall-through logger sees it. Don't undo any of those.
- **`AFPUNMOUNT:<volume>` usually returns `-47`** with the Finder running: it opens the volume's desktop database on mount, so files are always "open". The reliable unmount is Finder → **Put Away** (`mac_host_click` the volume icon + `mac_key y modifiers=[command]`).
- A verb with no host route is **not** an error: it falls through to ToolServer, which swallows it and answers `STATUS:0` with empty output. If a new verb "works but does nothing", check `host_server.py`'s dispatch first — and read `mac_verbose_log`, where `initAE / found=TS / send=0` gives it away.

## Driving the guest's real mouse (local emulator only)
**The operator's stop key: Esc on the host keyboard** (2026-11-30). While a `guest_input.Session` is open, a thread polls Esc every 20 ms (`CGEventSourceKeyState`, no event tap); a press cuts the running `cliclick` off, releases the button and the modifiers where the pointer is, and raises `OperatorStop` — the MCP tools return `operator_stop: true`. **Do not retry after a stop: ask the operator.** Measured live: stopped 0.35 s after a real Esc. A synthetic Esc (System Events `key code 53`) does NOT trigger it. Esc also reaches the front app (the guest). Off: `APPLEBRIDGE_ESC_STOP=0`; inert for a remote guest and a dry run.

Menus, Standard File lists and other **modal tracking loops poll the hardware pointer**, so synthetic `mac_click` never reaches them. Use **`host/guest_input.py`**, which takes **guest** coordinates (what a screenshot shows) and handles the host mapping itself:

```bash
host/guest_input.py geometry                     # origin, title bar, live mapping
host/guest_input.py click 300 472                # click the desktop -> Finder frontmost
host/guest_input.py menu 18 9 70 112             # Apple menu -> Chooser, ONE gesture
host/guest_input.py shot out.png --region 250,80,560,420
```

It exists because each of these bit once: it **refuses** to click when the emulator is not frontmost (a stray click landed in the host's browser), it re-reads the window origin **before every gesture** (the window moved 448,128 → 605,104 mid-session), it keeps a menu's press→drag→release in a **single** `cliclick` call (a menu held open across two screenshots starved the daemon into `OTSnd err=-3158` + a 30 s reconnect), and `shot` captures **host-side** because the daemon cannot answer while a tracking loop owns the machine. Out-of-guest coordinates are refused outright.

**The real keyboard, too (2026-12-01): `mac_host_type`.** Synthetic keystrokes (`mac_type`/`mac_key`) do not reach every dialog: in the THINK Project Manager's Standard File "Name new project:" field they came back `Typed` and the field stayed empty. `mac_host_type(text=…, key=…, modifiers=…)` presses the host's own keys with the emulator in front — printable ASCII only, characters beyond it the Mac way (π = text `p` + `modifiers: ["option"]`), never Esc (the operator's stop key). The guest sees physical keys and its own layout decides the characters (y/z arrived correctly on dev2019; its layout is GERMAN, so … is Option-period), so check the field by a shot. **Named keys** (`key`: return, tab, backspace = delete, arrows …) go through System Events `key code`, because cliclick's `kp:` never reached Basilisk II (lesson 2); home/end land in a classic TextEdit field as a box character. CLI: `guest_input.py type "text" --key return --hold alt`. **`mac_host_menu` looks once more** after a menu bar gesture: a title still highlighted means the release was lost (seen twice), and it releases the button at the item (`released_open_menu`). **`mac_host_move(x, y)`** parks the pointer without clicking — for clean documentation shots; **`mac_fb_screenshot(save_path=…)`** writes the PNG to a host file and leaves the image out of the reply unless `return_image` is set.

The same three gestures are exposed as MCP tools — **`mac_host_click`**, **`mac_host_menu`**, **`mac_host_screenshot`** — and the coordinates come straight off a **`mac_screenshot`** image: that capture *is* the guest framebuffer, so its pixels are guest coordinates 1:1, no conversion. The loop is *screenshot → read the target's pixel position → call the tool → screenshot again to confirm*. Verified end-to-end: Chooser opened, AppleShare selected from coordinates read off the previous capture, bridge untouched throughout. A refusal (off-screen point, emulator not frontmost) comes back as `success: false` — no gesture happened, which is the safe outcome. **`mac_host_menu` needs the item's position known in advance**: a menu may not be held open to look around (that starves the daemon), so read the item coordinates from an earlier capture of that same menu.
