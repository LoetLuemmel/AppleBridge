# AppleBridgeConfig

A small foreground control-panel app for the **faceless** AppleBridge daemon
(creator `'ABrg'`, `onlyBackground` — no window of its own). The daemon is meant
to run continuously, so this app is where a human configures and supervises it.

![AppleBridgeConfig 0.8d87](../../docs/images/config-panel-0.8d87.png)

On a 512×342 screen (the real SE/30), the same program as two pages:

![Compact, page Connection](../../docs/images/config-panel-compact-1-0.8d87.png) ![Compact, page More](../../docs/images/config-panel-compact-2-0.8d87.png)

## What it does

The window follows the System 7 Human Interface Guidelines (0.8d60): a banner with the
suite's animated logo, then titled groups, Chicago 12 for labels and controls, Geneva 9
for notes, and no button row — each action sits beside what it acts on, and the window
closes with its close box or **File ▸ Quit**.

- **Status** — a light and a sentence: whether the daemon is running (walks
  `GetNextProcess` for creator `'ABrg'`). Below it the checkbox **Start AppleBridge when
  this Mac starts up** drops (or deletes) an alias to the *watchdog* in the System
  Folder's **Startup Items**, so the daemon launches at boot. The daemon in turn
  chain-launches its helper apps (ToolServer first), so a single Startup Items entry is
  enough.
- **Host** — the **Host address** field with a **Set** button (Return and ⌘S do the
  same), writing `IP=` to the shared prefs. This is the one value a kit cannot be
  shipped with, and the label says *whose* address it is on purpose: it is **the
  host's**, not the guest's, and the two appear within three lines of each other in
  every set-up text. A released kit ships the slirp constant `10.0.2.2`, which means
  whichever host runs the emulator; this field is how you change it when the bridge
  server lives on a different machine. The note below the field shows what Set did.
  Below it, **Port** and **Name** write `TCPPORT=` and `NAME=` (2026-12-18): a second
  guest must dial its own port and say its own name from the hub's guest table (D-028),
  or it dials 9000 and takes the first guest's link. Empty Port means 9000. Set saves all
  three or none: the address must be four numbers (a.b.c.d) or empty, the port 1-65535,
  the name at most 31 letters, digits, `-`, `_`, `.`, and a port other than 9000 needs a name
  (the host serves a nameless daemon with only a warning, so a nameless guest on another's port
  would be served as that guest). Tab
  and Shift-Tab move between the fields, so a guest set up from outside (keys, no clicks)
  can fill all three. Port and name take effect at the daemon's next start. The installer
  already carries both from the kit's prefs.
- **Small screens** (2026-12-18) — the full window is 492 high. Where it does not fit
  (512×342 SE/30 or PowerBook 100, 640×400 Duo, 640×480), the banner goes and the groups
  split over two pages behind **Connection** / **More** radios at the top: Status, Host and
  Network on the first, Console Look, Hung Applications and Helpers on the second, 290 high
  each. Chosen once at start from `screenBits`; a large screen shows the one-page window as
  before. A `-d FORCE_COMPACT` build shows the compact layout on any screen, for testing.
- **Network** — three radios (**Open Transport** / **MacTCP** / **Serial**), written as
  `NET=OT` / `NET=MacTCP` / `NET=Serial`. Open Transport is the default; MacTCP is the
  lighter, pre-OT-capable backend; **Serial** reaches Ethernet-less machines over the
  modem/printer port. `NET=` hot-swaps in the running daemon.
- **Port / Speed** (dimmed unless **Serial** is selected) —
  **Modem (A)** / **Printer (B)** → `PORT=A` / `PORT=B`, and **9600** / **19200** / **38400** / **57600** →
  `BAUD=`. 9600 is the default, safe first-contact rate. **The host must be set to the
  same baud** (`APPLEBRIDGE_BAUD=`) — there is no autobaud. These two are read at
  startup, so they take effect on the daemon's next launch.
- **Console Look** — two radios (**System 7** / **NeXT**), written as
  `CHROME=system7` (or no line: NeXT is the default). They pick the frame of the
  daemon's Verbose console: **NeXT** is the beveled gray look of 0.8d52 (scroller on the
  left, both arrows together at the bottom); **System 7** is the classic Macintosh one —
  scroll bars at the right and bottom with an arrow at each end, a square thumb on the
  50 % gray track, 1-pixel black frames (0.8d60). It is independent of
  `CONSOLE=classic|dark`, which colours only the text area, and it **takes effect within
  seconds**: the running daemon re-reads the prefs and redraws its window. The daemon
  only reads `CHROME=`; this panel and AppleBridge CP write it.
- **Hung Applications** — a checkbox, **Quit a hung application after**, and three radios (**30 s** /
  **60 s** / **120 s**), written as `HANGKILL=<seconds>` (unticked: the key is dropped, the switch is off).
  The daemon re-reads it within ~5 s and arms or disarms its dead-man switch, which Force-Quits a front
  application that has stopped the machine multitasking for that long (`mac/hangkill/README.md`). Off by
  default: an application that legitimately computes that long without yielding would be ended too.
- **Helper Applications** — a list (one row per `APP=` line, its file name) with
  **Add…** and **Remove** beside it. Add… explains what it wants, then opens Standard
  File and refuses AppleBridge's own programs and anything that is not an application;
  Remove deletes the selected line.
- **Menus** — **Apple ▸ About AppleBridge Config…** (version and copyright), **File ▸
  Close / Quit**, and **Edit** (Cut, Copy, Paste, Clear) for the address field and for
  desk accessories.

![The Verbose console in the System 7 look](../../docs/images/daemon-verbose-0.8d60-system7.png)

Keys the daemon itself writes into the same file (no field in the config app):
`WIN=` (the Verbose window's position), `CONSOLE=classic|dark` (the half-moon button
or **View → Night mode**) and, set by hand, `FONT=<name> <size>` for the console log
(e.g. `FONT=Geneva 9`, `FONT=Courier 10`; without it Monaco 9). The daemon re-reads
the file every few seconds and applies `CONSOLE=`/`FONT=` live (0.8d52). Until 0.8d51
`WIN=` lived in a separate `AppleBridge Window` file; 0.8d52 merges it in and deletes it.

There are intentionally **no Launch/Stop Daemon buttons**: the daemon is a
continuously-running service. Start it via autostart (or the Finder); it is not
designed to be stopped and restarted from the UI.

## How autostart works

Ticking **Start AppleBridge when this Mac starts up** creates a real Finder alias file named **AppleBridge Watchdog**
in `System Folder:Startup Items:` pointing at the *watchdog* binary (see
`../watchdog/`). The watchdog — not the daemon — is the boot entry, because it owns
the daemon's lifecycle:

```
boot ─▶ Startup Items: AppleBridge Watchdog ─▶ launches AppleBridge (daemon)
                                                   └─▶ chain-launches ToolServer
```

1. `NewAlias` builds an alias record to the watchdog's `FSSpec`.
2. `FSpCreateResFile` makes the alias file (type `APPL`, creator `'ABwd'`).
3. The alias record is added as an `'alis'` resource and written.
4. The file's `kIsAlias` Finder flag is set so the Finder resolves it at boot.

At startup the Finder launches everything in Startup Items, resolving the alias and
launching the watchdog faceless; the watchdog finds no daemon and launches it, and
the daemon chain-launches its helpers (ToolServer) from the prefs.

### Manual placement (fallback)

If you'd rather not use the checkbox, make the alias by hand: select
`:bin:AppleBridgeWatchdog` in the Finder, **File ▸ Make Alias**, then drag the alias
into `System Folder:Startup Items:`. Same result.

## Build

Run inside MPW from the AppleBridge project folder (`MeinMac:MPW:AppleBridge:`),
after the daemon's `:obj:prefs.c.o` and `:obj:mystring.c.o` have been built:

```mpw
Directory MeinMac:MPW:AppleBridge:
Execute :config:BuildConfig.emu      # SC + Link + Rez + SetFile -c 'ABcf'
```

The build Rez's `installer_logo.r` (from `../installer/`) onto the panel too, for the logo;
it has to sit in the project folder beside `config_res.r`, as it does for the installer.

Produces `:bin:AppleBridgeConfig` (type `APPL`, creator `'ABcf'`). No Open
Transport — it talks to the daemon only through the prefs file and the Startup
Items alias.
