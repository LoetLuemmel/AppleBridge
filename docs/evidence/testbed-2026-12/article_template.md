AppleBridge is exercised on a deliberately heterogeneous test bed: three Intel Macs running Basilisk II, a Linux single-board computer running Basilisk II in a container, a real Power Mac G4 in two operating modes, and two real 68030 machines. Each configuration differs from the others in at least one structural respect: the guest's IP stack, the host-side network path, the processor architecture, or the means by which the guest can be observed and driven. Until now, what each machine can and cannot do was distributed across design notes, incident reports and earlier articles, much of it undated. This article replaces that with one measurement: a fixed battery of checks, run against every reachable configuration on the same morning, graded by fixed rules on the German school scale from 1 (very good) to 6 (defective).

## 1. Scope and method

**Configurations.** Run 3 (09:39–09:50) added the PowerBook Duo 230 and run 2 (09:52–10:31) the SE/30, each in its own session because the two share one keyboard, mouse and monitor with the G4. Run 1 (2026-12-05, 08:39–09:12 CET) covered six configurations reachable through the hub: `dev2019`, `mbp2013`, `claudia`, `odroid-c2`, the G4 booted natively into Mac OS 9.2.2 (`g4`), and the same G4 running Mac OS 9.2.2 as the Classic environment of Mac OS X 10.4 (`g4-classic`). The SE/30 and the PowerBook Duo 230 cannot be measured in the same run: both are physical machines whose power, display and input depend on an operator at the desk, the Duo is driven through its dock, and both speak MacTCP rather than Open Transport. They receive individual sessions (run 2: SE/30, run 3: Duo). Both were measured later the same morning; their columns use the same battery and rules, with the rows that need a host pointer graded absent.

**Battery.** `host/tools/testbed/battery.py` runs, per guest and through the bridge only:

1. the ten checks of the System 7 floor test (`host/tools/s7floor/battery.py`, imported unchanged): `STAT`, `DISKINFO`, `LISTDIR`, `PROCLIST`, a text write and read-back, a byte-identical fork-aware binary round trip, a screenshot, a clipboard round trip, `MONITOR` hide/show, and a key event;
2. the command tier: an `Echo` of a fresh nonce through ToolServer;
3. the daemon's own log (`LOG`) and an NBP lookup;
4. timing: a region and a full-frame screenshot, and a 256 KB fork-aware put/get with throughput in both directions;
5. the toolchain: a small MPW tool (`tb.c`, including the usual Toolbox headers) compiled with `SC` and linked with `Link` against `StdCLib`, `IntEnv`, `Interface` and `MacRuntime`, then executed with the nonce as argument; its standard output must come back as `TBPROBE <nonce> 500500`. On a PowerPC guest the same source is additionally built with `MrC` and `PPCLink` and executed. A build counts only when the program runs and its output returns, not when a status code says success;
6. a compile benchmark: the same `SC` compilation five times (and `MrC` five times on PowerPC).

`host/tools/testbed/gui.py` adds the **interactive tier**, the part of the work that a person at the machine would do:

7. *About This Computer* by menu: the Finder is brought to the front, then the Apple menu's first item is chosen with the **real** pointer in one press-drag-release, the window is captured through the bridge and closed with Cmd-W. A menu's tracking loop polls the hardware pointer, so only a real pointer reaches it; the check therefore tests the guest's host-side pointer path (cliclick on the hub or over ssh, xdotool in the C2's container) as well as the menu;
8. a **GUI application compiled on the guest**: `TBGui` (`host/tools/testbed/tbgui.c`, one window with a TextEdit field, Apple/File/Edit/Test menus, and a log file next to the application) is compiled with `SC`, linked as an `APPL`, launched, and driven: text typed into it (`mac_type`), a menu command by Command key (Cmd-M), a menu item chosen by real pointer (Test → Ping), a synthetic click and a real click in the window, a real pointer **move** followed by Cmd-M (the application reports `GetMouse`), and Cmd-Q. Every step must appear in the application's own log, read back through the bridge, with coordinates within 3 pixels of the target; `PROCLIST` must show the process after launch and not after quit.

`host/tools/testbed/lifecycle.py` then restarts each guest once (`mac_reboot`, or `mac_shutdown` for the C2, whose guest table row forbids warm restarts) and measures the time until a **new** link answers `STAT`. On the three Intel guests the boot shepherd (`host/guest_boot.py`) is started after the link drops and handles the AppleShare login.

**Grading.** `host/tools/testbed/grade.py` computes every grade from the recorded values; nothing in the matrix is entered by hand. The rule for each row is printed in section 3. A 6 is qualified: **6D** is a defect, **6A** a capability that is absent by design or by hardware. *n/a* marks a row that cannot apply (a PowerPC build on a 68K machine). The raw records are in `docs/evidence/testbed-2026-12/` (`results.jsonl`, `lifecycle.jsonl`), so every grade can be recomputed.

**Two kinds of input.** *Synthetic* input is posted by the daemon inside the guest (`KEY`, `TYPE`, `CLICK`); it reaches applications but not tracking loops. *Real-pointer* input moves the emulator's (host's) pointer; it reaches everything, but only where a host-side pointer path exists. Real machines have no such path. The two are graded separately.

**Caveat on comparability.** The daemon version was not uniform: 0.8d66 on `dev2019` and the G4, 0.8d64 on `mbp2013` and `odroid-c2`, and 0.8d53 on `claudia` (read from its Verbose console; its `STAT` reply does not yet carry a `build` field). The battery exercises no verb that changed between these versions, but the skew is itself a finding (section 6). The four remote batteries ran concurrently against one hub; `dev2019` ran alone.

## 2. The machines

{{INVENTORY}}

```mermaid
{{MERMAID}}
```

## 3. Results

{{MATRIX}}

```vegalite
{{VEGA}}
```

**Rules** (as implemented in `grade.py`):

{{RULES}}

**Measured basis of each grade:**

{{NOTES}}

## 4. Strengths and gaps per configuration

**dev2019** (hub, Basilisk II on the 2019 MacBook Pro). The reference configuration: every row at 1 except the 68K link time and compile performance (2). It is also the only guest whose screen the hub can drive with its own pointer (`mac_host_click`), and the one with the shortest path to the bridge. Its weakness is not in the matrix: it shares a desk with the operator, and the Thunderbolt Ethernet adapter its `etherhelper` drives failed during the run (section 6).

![About This Computer on dev2019, opened through the Apple menu with the hub's real pointer: System 7.6.1, 124 MB, AppleBridge (12 MB) and ToolServer (7 MB) as the resident processes.](/images/testbed-2026-12-dev2019-about.jpg)

**mbp2013** (MacBook Pro 11,1, macOS 11.7.11). Functionally identical to `dev2019` and the fastest restart of the run (21 s back, unattended, AppleShare login by the shepherd). Compile time is 47 % above the hub's (5× SC in 14.6 s against 9.96 s).

![The same gesture on mbp2013, cliclick driven over ssh from the hub.](/images/testbed-2026-12-mbp2013-about.jpg)

**claudia** (MacBook Pro 11,1, macOS 10.15.8). Every functional row passes; the grade loss is operational. The host had moved from `192.168.3.171` to `.167` by DHCP. The guest itself dials out and connected normally, so nothing in the bridge revealed the move, but the hub's ssh path to the host was dead: the boot shepherd could neither see the screen nor type, and after the restart the AppleShare password had to be entered by the operator (unattended 4, transport 3). The guest table and the claudia agents now point at `.167`.

![claudia, with its Verbose console showing daemon 0.8d53 and the probe traffic of this run.](/images/testbed-2026-12-claudia-about.jpg)

**odroid-c2** (Hardkernel ODROID-C2, 4× Cortex-A53, 2 GB, Armbian trixie). The slowest configuration on every timed row: base checks 14.2 s (others 1.0–4.3 s), upload 97 KB/s, five compilations 58.5 s, the 68K link 42 s. Functionally it passes everything, including the 68K build. Its restart is the weak point: the cold boot after `SHUTDOWN` hung twice (section 5.1).

![odroid-c2: the menu was chosen with xdotool inside the Docker container; the guest reports 128 MB.](/images/testbed-2026-12-odroid-c2-about.jpg)

**g4** (Power Mac G4 Quicksilver, PowerMac3,5, 733 MHz, 512 MB, native Mac OS 9.2.2). The fastest machine in the test bed and the only one with a native PowerPC toolchain: `MrC` 1.2 s, `PPCLink` 0.39 s, and, notably, the **68K** toolchain also works here (`SC` 1.7 s, `Link` 0.46 s) and outperforms every emulator. The GUI application builds and runs here as on the emulators: typing, Command-key menus, synthetic clicks and quitting all pass. Its gaps are structural: there is no host-side pointer, so at measurement no pull-down menu, Standard File list or modal dialog could be reached except by keyboard equivalents; the guest's own virtual mouse (section 5.5) has since opened the Finder's Apple menu (menus 3; the application's pointer checks are still to be repeated that way, mouse 3: synthetic only). As a hardware row it has no hang or dialog watchdog (unattended 3). Its About window in the figure below was opened by the operator.

**g4-classic** (the same G4, Mac OS 9.2.2 as Classic under Mac OS X 10.4). Builds as fast as native, restarts in 27 s (the Classic environment, not the machine), but **AppleTalk is inactive** under Classic, so NBP finds nothing; AppleShare is nevertheless reachable because Tiger's Finder mounts it over AFP/TCP and Classic sees the volume (grade 3, not 6). A full-frame screenshot costs 2.4 s against 0.36 s natively. After the Classic restart a Mac OS X keychain dialog waited on screen (below); it did not block the bridge, but it is a modal an operator must answer. Classic has no Finder of its own and therefore no *About This Computer*; the figure shows Tiger's *About This Mac*, captured over ssh.

![The G4 booted natively into Mac OS 9.2.2: About This Computer, the AppleBridge Verbose console (0.8d66, OT, connected to the hub on 9090) and the AppleBridge folder on Datenhort. Captured through the bridge in 0.85 s.](/images/testbed-2026-12-g4-native-os9-about.jpg)

![The G4 in Mac OS X 10.4 (733 MHz PowerPC G4, 512 MB), with the Classic daemon's Verbose console showing the GUI tier's traffic: TYPE, CLICK, PROCLIST with Classic Support.](/images/testbed-2026-12-g4-classic-tiger-about.jpg)

![The same G4 under Classic after a Classic restart: the bridge is connected (Verbose console), while a Mac OS X keychain dialog asks to unlock PitKeychain for the AppleShare server ApfelNetz.](/images/testbed-2026-12-g4-classic-keychain-after-restart.jpg)

**duo** (PowerBook Duo 230 in its Duo Dock, System 7.1, MacTCP; run 3). Everything the daemon does by itself works: status, listings, fork-aware transfer, clipboard, keyboard input and synthetic clicks, and a restart that comes back unaided in 121 s. Its gaps are the machine's: a command-tier ToolServer with no compiler (the build rows are absent), MacTCP throughput about a tenth of the emulators', no AppleTalk answering, no host pointer, and a full-frame capture that fails intermittently while regions are reliable. It is the configuration for testing what runs on real 68030 hardware, not for building it.

**se30** (Macintosh SE/30, 16 MHz 68030, 32 MB, System 7.5, MacTCP; run 2). The complete classic machine: all sixteen checks, AppleTalk, a full MPW build on the machine and the cheapest screen capture of the test bed. Its price is time, not function: a compile takes close to two minutes, so it is a machine for verifying that a program runs on a real 68030 and for the occasional native build, not for an edit-compile loop. Its build paths need a workaround (a stale `{CIncludes}`/`{Libraries}`), and it produced the only system crash of the assessment (defect 10).

## 5. Structural differences

### 5.1 odroid-c2: a different host network stack

Every other emulated guest sits behind Basilisk II's `etherhelper` with MACNAT: the guest shares the host NIC's MAC address, so it must use a fixed IP outside the DHCP pool (a DHCP lease would land on the host NIC's own address). The C2 does the opposite. BasiliskII runs in Docker (`--network host`, `NET_ADMIN`, `/dev/net/tun`) with `ether tun`; it creates `tun0` in TAP mode, which a systemd-networkd rule attaches to the LAN bridge `br0`. The guest therefore has its own MAC (`fe:fd:00:00:00:07`) and takes a DHCP lease (`.248`).

That openness has a cost on a machine without JIT. The emulated Mac processes every frame in its Ethernet interrupt; under LAN broadcast load (IPv6, SSDP, STP, and since a router change 802.1Q-tagged frames) it stops draining `tun0`, `tx_dropped` climbs, and the daemon hangs at "open endpoint". An nftables `bridge` table on the C2 (`basilisk-tun-filter`) therefore passes only broadcast, AppleTalk and IPv4 towards `tun*` and drops VLAN-tagged frames and IPv6 first. Warm restarts hang at random on this build, which is why its row in `guests.conf` carries `restart=shutdown` and a host-side watchdog (`c2watch`) restarts the container when the daemon stays away for 60 s.

In run 1 this path produced the only real recovery failure. After `mac_shutdown` the container came back, but `tun0` stayed deaf (RX 55, TX 1); `c2watch` restarted the container at 09:01:28, and that boot hung as well (100 % CPU, no answer to the framebuffer-export signal). The operator noticed; a manual `docker restart -t 5` at 09:03:01 brought the bridge back at 09:03:44, 216 s after the shutdown. The restart path therefore works, but not reliably without a human.

### 5.2 g4: real PowerPC, two operating modes

The daemon is a 68K binary. On the G4 it runs under the 68K emulator built into Mac OS 9's nanokernel, with no change, and so does ToolServer's 68K tool set. This configuration refutes an earlier generalisation: on SheepShaver (emulated PowerPC running OS 9's 68K emulator, i.e. double emulation) the large 68K compiler failed silently, and the conclusion was "build 68K software on a 68K guest". On real PowerPC silicon `SC` and `Link` work and are faster than any emulated 68K in the test bed. Native PowerPC code is produced with `MrC` and `PPCLink`; a CFM application must define its own `QDGlobals qd`.

The two modes differ in their network position. Natively, OS 9's Open Transport owns the NIC and has its own address (`.239`), and AppleTalk is active. Under Classic, Open Transport is a client of Mac OS X's stack, shares Tiger's address (`.233`), and AppleTalk is inactive; AppleShare arrives through Tiger's AFP client instead. Classic also brings Mac OS X's user interface into the guest's screen (the keychain dialog) and, as a subsystem, has no autostart unless one is configured.

The G4 is a hardware row of the guest table: the hub runs its host server, but there is no framebuffer export, no host pointer and no hang watchdog, because there is no emulator process to watch. A known host-side defect was avoided rather than exercised: at 1920×1080 the G4's video card pads rows (rowBytes 2048), which the host decoder of full-frame captures does not honour; the screen was set to 1024×768.

### 5.3 The Intel guests: MACNAT and the operator's desk

The three Intel guests are functionally interchangeable; what separates them is their environment. `etherhelper` with MACNAT forces fixed guest addresses, and each host must be reachable over ssh for the boot shepherd, the hang watchdog and framebuffer capture. The two failures on these machines in run 1 were both of that kind: an operator's mouse moving during `mbp2013`'s unattended AppleShare login (the password was typed, the focus was elsewhere), and `claudia`'s host changing address.

### 5.4 PowerBook Duo 230 (run 3) and SE/30 (run 2): MacTCP, no host observation

Both are real 68030 machines on MacTCP rather than Open Transport, both run a German System 7, and neither offers a host-side observation path; everything goes through the daemon. They share one keyboard, mouse and monitor with the G4, which is why each needs its own session.

- **PowerBook Duo 230** (`duo`, ports 9040/9041), measured 2026-12-05 09:39–09:50 in its Duo Dock, driving an external 1152×870 colour monitor. System 7.1 German, MacTCP. It arrived with an older daemon and was brought to 0.8d66 by the bridge's own self-update (`SWAPSELF`), which carried the installer's 1,000 K memory setting over; the restart that activated it came back in 121 s without help (the link only dropped after 79 s, which is how long a PowerBook takes to shut down). Its ToolServer is a **command tier only**: no `SC`, no `Link`. The build rows are therefore *absent* (6A), not defective, and the GUI rows were measured with the same `TBGui` built on `dev2019` and installed through the bridge (graded 3, a workaround). Typing, the Cmd-key menu, the synthetic click and Quit all passed. Throughput over MacTCP is 73 KB/s up and 54 KB/s down, about a tenth of the Open Transport guests. The full-frame screenshot (≈ 290 KB on the wire, 4.9 s) succeeded in two runs and failed in the third, which the daemon itself records as `lasterr=screenshot2`; region capture works throughout. No NBP entities answered, so AppleTalk is graded absent in this configuration.
- **SE/30** (`se30`, ports 9060/9061), measured 2026-12-05 09:52–10:31: 16 MHz 68030, 32 MB, System 7.5 (D1-7.5) German, MacTCP over an Asanté PDS Ethernet card, daemon 0.8d53 at measurement. All sixteen battery checks pass, and it is the only real machine on which AppleTalk answers (three NBP entities). It carries a full MPW tree, but ToolServer's `{CIncludes}` and `{Libraries}` point at folders that do not exist, so the build only works with explicit paths (`-i` for the headers, the `Interfaces&Libraries` folder for the libraries): graded 3, a workaround. One `SC` takes 105 s, five take 534 s, about fifty times the emulators; `Link` by contrast takes 2–9 s, faster than on any Basilisk II guest, which narrows defect 1 below to the emulators. `TBGui` was compiled on the machine itself in 249 s and passed every check it can run without a host pointer. Its 512×342 1-bit screen costs 2.4 KB and 0.55 s per full frame, the cheapest capture in the test bed. A restart came back unattended in 74 s. After the measurement the daemon was updated to 0.8d66 over the bridge (`SWAPSELF`) and came back on the new version in 75 s.

One crash occurred: a **System bomb, ID 3 (illegal instruction)**, at about 10:07, when the operator chose Apple menu → About This Macintosh with the mouse while ToolServer was running `SC`. The same About box opened without trouble after the restart with the machine idle, and the battery then ran its full compile benchmark without incident. It is listed as defect 10.

![The SE/30 through the bridge after the update to 0.8d66: About This Macintosh, opened by the operator at the machine (System 7.5, 32 MB; AppleBridge 12 MB, ToolServer 7 MB), the Verbose console behind it. 512×342, 1 bit, 8 KB on the wire, 0.25 s.](/images/testbed-2026-12-se30-about.jpg)

![PowerBook Duo 230 in its dock, through the bridge (run 3): the daemon's Verbose console shows the MacTCP connection to the hub and the battery's own commands.](/images/testbed-2026-12-duo.jpg)

### 5.5 Menus without a pointer on real hardware (follow-up, 10:40–10:50)

The 6A for *menus by pointer* on the three real machines reads as a hardware limit. It is not. A pull-down menu runs a tracking loop that polls the mouse hardware, so a click posted to the event queue opens nothing; on the emulators the hub moves the emulated mouse instead, and real machines have no such pointer. But the bridge already contains a way round the tracking loop: *Route B*, a boot extension (`ABMenuInit`, 134 bytes) that patches `MenuSelect` system-wide. Armed by the daemon, the patch returns a chosen menu and item at once, without tracking, so the application only has to *call* `MenuSelect`. Until now the call was provoked by a host-pointer click on the emulator's window. On a real Mac, a mouse-down in the menu bar from the event queue is enough, and nothing rewrites the mouse position afterwards as the emulator does.

Measured on the SE/30 with the extension installed: the daemon's synthetic click in the menu bar triggered the patch every time, and `TBGui` executed the injected **Test → Ping** (its log: `MENU 131 2`, `PING`). Menus of an ordinary application are therefore reachable on real hardware without any pointer. The **Finder** is the exception: it received its Apple menu's **About** (menu 1251, item 1, read from its `fmnu` resources) and **Edit → Show Clipboard** (1253, 9) correctly three times and executed neither. The July proof of Route B on the Finder had counted calls, not executed commands. Why the Finder ignores the result is open (defect 11).

The cleaner way does not skip the menu at all; it gives the real machine a **virtual mouse**. The SE/30 has no Cursor Device Manager (Apple's interface for third-party pointing devices; its trap is unimplemented in the 1989 ROM), but the low-memory values a mouse driver writes are enough: position (`MTemp`, `RawMouse`, then `CrsrNew = CrsrCouple`) and button (`MBState`) moved the pointer and made `Button()` report a press. Because the front application does not yield while it tracks a menu, the gesture has to be played at interrupt level: a 128-byte VBL task in the system heap applies one step per tick and posts `mouseDown`/`mouseUp` on each button change, as the driver does. Built on `dev2019` (seconds instead of the SE/30's two minutes), smoke-tested there, then copied to the SE/30: **the Finder's real Apple menu opened *About This Macintosh*** through its own tracking loop, with no host pointer and no injected result.

![About This Macintosh on the SE/30, opened by the virtual mouse: a gesture played by a VBL task (press on the Apple, glide to the first item, release). Captured through the bridge.](/images/testbed-2026-12-se30-virtual-mouse.jpg)

The first attempt bombed the machine (ID 3) before the installing command had even answered. A first suspicion, that the Apple menu must not open while ToolServer is busy, did not survive testing: the same gesture opened the About box cleanly in the middle of a 109-second `SC` compile, and again when started 0.1 s after the installing command, the very condition of the bomb. Two bombs in about eight menu openings remain without a known trigger (defect 10). The same 68K player, assembled natively on the G4 under Mac OS 9.2.2, opened *About This Computer* there as well, through OS 9's 68K emulator and its own Menu Manager. The G4 also has the Cursor Device Manager (in ROM; two pointing devices; `CursorDeviceMoveTo` moved the pointer and back), so on it the official interface is available as an alternative to the low-memory path. A repetition run on the G4 opened and closed *About This Computer* 50 times in a row (gesture, then Cmd-W, each checked against a screen region): 49 of 49 undisturbed rounds were clean, with no crash and no restart; the one failed round was the operator's own mouse in use at the same moment (`aboutloop-g4.jsonl`). The same player also drives the gestures that are tracking loops but not menus: a double-click opened a volume window, a window was dragged 300 pixels by its title bar, a held scroll arrow scrolled a Finder window, and a file was dragged from a window to the desktop and back, the move confirmed in the file system each time.

The clipboard crosses application boundaries on real hardware in both directions: text set from the host was pasted into SimpleText, and text copied in SimpleText reached the host, but only after the application had been switched away from, because a classic application hands its private scrap to the system when it is suspended. A tool that reads the clipboard after a copy must therefore first bring another application to the front. `mac_type` dropped one space in 25 characters during the same test, as it does on the emulators.

**The virtual mouse as a bridge tool (daemon 0.8d67).** The player is now part of the daemon: `PTRPLAY` installs a gesture of up to 64 steps into one system-heap block that is reused for every gesture, `PTRSTAT` reports its progress and `PTRSTOP` ends it and releases the button. The MCP tool `mac_pointer` builds the steps from actions (a menu item, a click or double-click, a drag, a held press, a move) and waits until the gesture has played. All three real machines were brought to 0.8d67 by self-update and driven with it: on the **G4** and the **SE/30** the Finder's Apple menu opened *About*, and the window was dragged by its title bar and closed by a click on its close box; on the **Duo** the same, and in addition the full `TBGui` tier ran with the virtual mouse in place of a host pointer, 9 of 9 checks (Test → Ping by menu, a real click and a pointer move within 3 pixels, read back from the application's log). The grades follow the same rule as on the emulators: the Duo now has 1 for menus and mouse, the SE/30 and the G4 have 3 for menus (About only; their application checks are still to be repeated with the virtual mouse); the G4 under Classic was not re-measured and keeps 6A.

Two lessons from the run. A held button silences the bridge: while the front application tracks the mouse it yields to nobody, the daemon included, so `PTRSTAT` answers only after the release (the gesture itself plays on at interrupt level), and the tool therefore caps a held press at 10 s. And a menu gesture acts on the *front* application: after a restart the daemon's Verbose console is in front, and its Apple menu opens nothing, so the Finder is brought forward first by a click on the desktop. One apparent defect on the Duo, a click on a close box that did nothing, was a target 8 pixels off, estimated from a small crop; an eight-point calibration across the screen (up to x 800, y 580) found pointer and screenshot within one pixel of each other everywhere.

## 6. Defects and open questions

1. **68K `Link` of an MPW tool takes 32–42 s on every Basilisk II guest** while `SC` takes 2–11 s; on the G4 the same link takes 0.46 s. Re-measured on `dev2019` with and without stderr redirection (36.1 s / 35.5 s, status 0). The GUI application links in 5.8 s on the same guest against `Interface.o`, `MacRuntime.o` and `StdCLib.o`; the tool link differs by `IntEnv.o`, which is therefore the first suspect.
2. **Every guest needs `QDGlobals qd` in the application**, the emulators included: the first link of `TBGui` failed with Error 28 "qd" on all six configurations and succeeded once the program defined it. The earlier note that only Universal Interfaces 3.x runtimes (the G4) lack it does not hold for this test bed.
3. **C2 cold boot after `SHUTDOWN` hung twice in succession**, and the watchdog's container restart did not cure it (section 5.1).
4. **A guest host that changes address is not detected.** The bridge stays green because the guest dials out; only the host-side tools fail, silently. `bridge_doctor` or `install_guests.py` should check ssh reachability of every non-hardware row.
5. **Classic:** AppleTalk inactive; a Mac OS X keychain modal after a Classic restart; full-frame capture 6.7× slower than native.
6. **Daemon version skew** across the test bed (0.8d53, 0.8d64, 0.8d66). The Duo and the SE/30 were brought to 0.8d66 over the bridge in runs 3 and 2; `mbp2013`, `claudia` and `odroid-c2` are still to follow.
7. **The hub's Thunderbolt Ethernet adapter failed during the run** (08:55). It is the NIC that `etherhelper` drives for `dev2019` (`en8`); the guest's link dropped until the operator restored the adapter, after which the guest restarted and the shepherd brought it up. After run 1 the operator took `dev2019` down to protect the port; whether the adapter or the emulator's raw-packet path is at fault is open.
8. **No host pointer on the real machines.** Closed for the natively booted machines by the virtual mouse (`mac_pointer`, daemon 0.8d67, section 5.5); still open for the G4 under Classic, which was not re-measured.
9. **The Duo's full-frame capture is intermittent** (two of three runs), while region capture is reliable. Whether this is the 32-bit framebuffer address on the Duo Dock or memory pressure in the 1,000 K partition is open.
10. **SE/30: two System bombs (ID 3) without a known trigger**: once when the operator opened the Apple menu during an `SC` compile (daemon 0.8d53), once at the first run of the freshly copied gesture tool, before it had answered (0.8d66, section 5.5). The obvious common factor, a busy ToolServer, was tested and does not reproduce it: the menu opened cleanly during a compile and right after a command, and a fresh copy of the gesture tool, started at once in the same way as before the second bomb, went through as well. Memory is an unlikely cause: the daemon runs at its built-in 12 MB (this daemon was never sized down by the installer, and on a 32 MB machine it need not be), and 9.8 MB were still free. The daemon's interplay with the menu tracking loop under load remains the open question; the test is worth repeating on 0.8d66.
11. **The Finder does not act on a menu result injected by Route B**, while an ordinary application does (section 5.5). Its in-bar menu IDs, read from the live menu list, are the first thing to check. Each trigger also produced two `MenuSelect` calls, which is not explained.

## 7. Changelog

- **2026-12-05, run 1:** `dev2019`, `mbp2013`, `claudia`, `odroid-c2`, `g4`, `g4-classic` measured and graded, including the interactive tier (About This Computer by real-pointer menu, the TBGui application built and driven on each guest). `se30` and `duo` pending at the time.
- **2026-12-05, run 3:** `duo` (PowerBook Duo 230 in its dock) measured and graded; its daemon updated to 0.8d66 over the bridge first. The build rows are absent on this machine (a command-tier ToolServer), so the GUI rows used a `TBGui` built on `dev2019`. The harness now quotes every guest path (a volume name with spaces, `Duo 120 MB`, broke the first attempt).
- **2026-12-05, run 2:** `se30` measured and graded with daemon 0.8d53 (16/16, the build with path workarounds, the GUI tier built on the machine), then updated to 0.8d66. A System bomb during an `SC` compile, triggered by a menu choice at the machine, is recorded as defect 10. All eight columns are now measured.
- **2026-12-05, follow-up:** Route B on the SE/30 without a host pointer (section 5.5): an application's menu reached, the Finder's not. Then a virtual mouse (a VBL gesture player) opened the Finder's About box on the SE/30 through its real menu.
- **2026-12-05, virtual mouse as a tool:** daemon 0.8d67 (`PTRPLAY`/`PTRSTAT`/`PTRSTOP`, MCP `mac_pointer`) installed on the G4, the SE/30 and the Duo by self-update. Menus by pointer re-graded from 6A: Duo 1 (and mouse 1, the full TBGui tier by virtual mouse), SE/30 and G4 3 (About only). The grading rule now accepts the guest's own virtual mouse as a pointer path.
