/*
 * AppleBridge suite version resource.
 *
 * Rez this onto each built app (append):  Rez vers.r -a -o :bin:AppleBridge
 * so the Finder shows a real version in Get Info and the "Version" list column —
 * the classic way to tell builds apart (replacing ad-hoc names like
 * "AppleBridge5"). One 'vers' file stamps the whole suite uniformly.
 *
 * This build: 0.8 development — d87 mounts an AppleShare volume by IP address (AFPMOUNT with an address in
 * the server field builds an AFPXVolMountInfo with an IP+port tag: AFP over TCP, no AppleTalk needed, 2026-12-18); d84 returns a reply's OTHER parameters after its direct one (THINK's KAHL/MAKE answers in 'CMPD'/'CERR', 2026-12-11); d83 dropped the retained screenshot frame when memory runs short (PowerBook Duo); d82 hooked the Apple Event Manager for the ABCore recorder (legacy PoC P5): CORE:ARM
 * with bit 5 writes a JMP over the AE dispatcher's first 8 bytes (shared by every process), clearing it or a shutdown
 * puts them back; Pack8 entries then carry the event installed, received or created (2026-12-10).
 * d81 reads the ABCore crash slots (legacy PoC P4): CRASH:READ answers the newest
 * 1 KB record the INIT's exception handler wrote (vectors 2-7), CORE:ARM with bit 11 re-points a vector something
 * else took over, and every new record is copied to Preferences:AppleBridge Crashes: (2026-12-10).
 * d80 reads the ABCore trace ring (legacy PoC P3): TRACE:READ:<from>:<max> answers the
 * entries the INIT's trap recorder wrote, TRACE:FILTER:<A5> restricts it to one program (2026-12-10).
 * d79 reads the ABCore control block (legacy PoC P2, mac/abcore/): CORE reports the
 * block the boot INIT publishes through Gestalt 'ABcr', CORE:ARM:<hex> / CORE:DISARM set its armed mask (2026-12-10).
 * d78 reads memory for the host's 68k disassembler (legacy PoC P1,
 * docs/LEGACY_POC.md): MEMREAD:<addr>:<len> answers up to 4 KB of RAM or ROM as hex and refuses
 * everything else untouched - on a real 68030 a read of an empty slot is a bus error (2026-12-10).
 * d77 takes a FILE parameter by its path: an AEDESC node 'F' that the daemon
 * resolves with FSMakeFSSpec (and NewAliasMinimal for 'alis') - System 7.6.1's AEM has no TEXT->alias
 * coercion, so Toast's compare could only be sent a hand-built FSSpec of a root-level file (2026-12-10).
 * d73 types without losing keys: PostEvent has no queue-full error, it
 * drops the OLDEST event, and a burst lost characters in silence ("brn fox jumpover"); now the daemon
 * waits for room in the event queue and yields to the front application while typing (2026-12-09).
 * d72 brings ToolServer to the FRONT for a command and hands the front
 * back after (TSFRONT=off: not): a Link in a background ToolServer took 20-37 s, in front 0.4 s - with
 * idlewait the emulator slept through the gaps the front process left (dev2019, 2026-12-09).
 * d71 reads a byte RANGE of a resource fork: READFILE/R:<offset>:<length>:<path>
 * answers in READFILE's own FILE: frame, so the host walks the resource map and fetches one 'aete' instead
 * of the whole file (4 MB in 6.8 s for Photoshop 3.0 on dev2019 just to learn it has none, 2026-12-09).
 * d70 names Apple Events in the console ("AEDESC SplD core/getd 145 B"
 * instead of the hex of their codes), for lesson 12's videos (2026-12-08).
 * d69 adds AEDESC: an Apple Event whose parameters are a descriptor TREE
 * (object specifiers, records, lists, typed values), built by the host from AEBuild-like text, and whose
 * reply comes back as a tree too. AESEND could send only one TEXT direct object, so `get text of window 2`
 * (lesson 11's object model) and THINK C's KAHL/MAKE (a required 'obj ') were out of reach (2026-12-08).
 * d68 passes LIST replies of Apple Events as text in AppleScript's
 * notation, {"Lesson 9", "untitled"}: AESEND used only the typeChar coercion, which fails for a list of
 * two or more with -1700 although Script Editor shows the list (lesson 9's osax, 2026-12-06).
 * d67 gives real Macs a virtual mouse: PTRPLAY:t,h,v,b;... plays a pointer
 * gesture on the REAL pointer from a VBL task in the system heap (mac/src/ptrtask.a), one step per tick, with
 * mouseDown/mouseUp on every button change; PTRSTAT reports progress, PTRSTOP ends it and releases the button.
 * It reaches what a synthetic CLICK cannot on hardware without a host mouse: menus, window drags, scroll arrows,
 * Finder drags (prototype measured on the SE/30 and the G4, 2026-12-05).
 * d66 publishes the traffic counters for other apps: Gestalt 'ABst'
 * returns a block in the system heap (commands, replies, errors, bytes in/out, last round trip, a
 * heartbeat), refreshed from the main loop. The Bridge Status dashboard draws its traffic curve from it
 * (2026-12-04).
 * d65 says WHY a capture was refused: "TOOBIG w= h= depth= rows= bytes=
 * limit=" as the SCREENSHOT2 reply's STDERR and in the Verbose console, from which the host advises fewer
 * colours or a region. Until now the caller got "Screenshot failed" and nothing else; a forum user dropped
 * his screen to 800x600 to make captures work (2026-12-04).
 * d64 raises the screenshot cap from 4 MB to 8 MB (the host's MAX_DECLARED)
 * and applies it to what is copied, so a region of a big screen works: a 1920x768 SheepShaver screen at
 * millions of colours (5.9 MB) refused every capture, a region too. The 4 MB was a partition limit that
 * lost its reason when 0.8d50 moved the buffers to temporary memory (2026-12-04).
 * d63 makes the About box modeless: ShowAboutBox opens a plain window
 * (no longer an item-less dialog), brings the daemon front and returns; AboutService() in the event pump
 * paints it and draws the next frame when it is due; a click or a key closes it. The bridge keeps answering
 * while it is open; in d62 its own loop held the daemon until the click (2026-12-03).
 * d62 gives the About box an animated bridge with traffic: 250 frames
 * at 192x192, only the changed 8x8 tiles per frame, PackBits ('clut'/'ABin'/'ABtm'/'ABbg'/'ABfr' 2010,
 * generated by mac/about/encode_native.py); mono screens and a missing resource set keep the old box (2026-12-03).
 * d61 tells the person at the Mac when a newer release exists: STAT and
 * HELLO report the build (build= / BUILD=), and the new NOTIFY:<text> verb raises a Notification Manager
 * notice (the diamond in the application menu, the alert sound, a small alert) without stopping the
 * event loop. The host decides when (host/update_check.py, once per version and guest) (2026-12-01).
 * d60 lays the one-shot welcome window out like a System 7 alert
 * (HIG: the daemon's own icon at the upper left, Chicago 12 text beside it, a default OK button with
 * its outline in the lower right, a movable-modal frame without a close box) -- still modeless, so the
 * bridge keeps running -- rebuilds the installer against the 0.8d52 prefs code, and adds
 * CHROME=next|system7: the Verbose console in the classic Macintosh frame (scroll bars right and
 * bottom, an arrow at each end, a square thumb), chosen in AppleBridgeConfig, which now also shows
 * the installer's animated logo (2026-12-01).
 * d59 gives the daemon a photographic icon (SE/30 + Bay Bridge, CC BY-SA
 * 2.5, see mac/art/photo-icon/ATTRIBUTION.md) in place of the pixel-art one; no code change (2026-11-30).
 * d58 makes SWAPSELF keep the icon: FSpExchangeFiles swaps the forks but
 * not the Finder info, and WRITEFILE sets no flags, so a self-updated daemon kept the OLD file's flags
 * (no bundle bit -> generic icon). SwapSelf now looks for a 'BNDL' in the staged binary and sets
 * hasBundle on the file under the daemon's name, clearing hasBeenInited (2026-11-30).
 * d57 is d56 plus the daemon's first icon (AppleBridge_icon.r: icl8/ICN#/
 * ics8/ics# + BNDL/FREF for 'ABrg', hand-made in Photoshop 3.0 and ResEdit 2.1.1; no code change). An
 * existing install keeps the generic icon until its desktop is rebuilt (2026-11-30).
 * d56 is d55 plus fix/local-tree-background (built and tested on the
 * Duo as d54, a number main skipped for it): CopyScreen() reads a framebuffer at a 32-bit address
 * ($FC000080 on the Duo Dock, pmVersion 0) under SwapMMUMode(true32b) instead of copying RAM in
 * 24-bit mode, and a TREE typed into the console goes to the background at once (2026-11-29).
 * d55 gives the MacTCP stream a 32 KB receive buffer instead of 8 KB:
 * a multi-megabyte WRITEFILE froze a Macintosh SE/30 every time (pointer alive, nothing else ran)
 * under MacTCP 2.0.4, 2.0.6 and 2.1; the MacTCP Programmer's Guide recommends 16 KB or more for
 * block transfer. With 32 KB the 4.6 MB Toast went through throttled (148 s) and at full speed (52 s).
 * WRITEFILE also writes a resource fork's header last, so a broken transfer leaves an empty fork, not
 * a garbage map. d54 is taken by the unmerged fix/local-tree-background (2026-11-28).
 * d53 gives the liveness polls their own switch: Edit > Ping (Cmd-P)
 * shows or hides PING/STAT and the hub watchdogs' PROCLIST, every 30 s, which before were "detail"
 * lines -- so Show details also flooded the console with them (2026-11-23).
 * d52 makes the Verbose console cheap on a slow Mac: it appends the
 * new lines in their own style instead of rebuilding and restyling the whole field after every
 * command, which cost a 33 MHz PowerBook Duo up to 7.8 s per command (2026-11-22).
 * d51 makes the clipboard work in both directions while another
 * application is in front: CLIPGET takes the front for an instant, as CLIPSET already did, so it
 * reads the front application's scrap instead of the daemon's own (empty) layer, and a successful
 * CLIPSET no longer counts an error (an unbraced else ran NoteErr every time). The front round trip
 * now answers update/activate events while it waits -- swallowed, they stalled the switch back to
 * the Finder (never on 7.0, 10-12 s on the Duo) -- and waits by time, not by iterations. Found while
 * measuring the System 7 floor: 7.0 and 7.0.1 with MacTCP 2.0.6 (2026-11-22).
 * d50 starts the memory diet by MEASURING it: STAT reports heap=,
 * heapfree= and heaplow= (the lowest free heap seen where the big buffers are live), and STAT
 * runs in its own function (its larger buffers tipped ProcessRequest over the 32 KB frame).
 * Screenshot buffers and ToolServer replies come from temporary memory (1,000 K instead of
 * 4,000 K on a 12 MB PowerBook), and at startup it deletes the '... old' files an update left.
 * d49 makes the daemon a reader of the shared prefs, never a
 * writer: its window position moves to a file of its own ("AppleBridge Window"), and it no
 * longer writes a default prefs file. DELETE:/MKDIR: work without ToolServer, LAUNCH failures
 * carry the OSErr, REBOOT answers "Reboot requested", and the footer's error tag expires after
 * ten minutes. All of it found on a PowerBook Duo 230 (2026-11-21).
 * d48 serves n guests from one hub (D-028): TCPPORT= in the
 * prefs picks the port the daemon dials (default 9000), NAME= is reported in the HELLO reply so
 * the hub refuses a guest that landed on another guest's port, and SavePrefs keeps lines it does
 * not understand, so a key survives programs built before it.
 * d47 lets LAUNCH open a document: LAUNCH:<app><TAB><doc>
 * hands the app an 'odoc' event in its launch parameters, so the THINK Project Manager
 * starts on a project instead of on a modal Standard File picker nobody can drive.
 * d46 makes a screenshot cost what it shows. SCREENSHOT2
 * crops to the requested rectangle IN THE GUEST, packs every row with the Toolbox's
 * PackBits, and — when the host names the generation of the frame it already holds —
 * sends only the rows that changed since. The legacy verb streamed the raw 768 KB
 * pixmap for every look, on a slirp link measured at ~200 KB/s: 4.4 s per capture, of
 * which the base64 leg everyone suspected was milliseconds (measured 2026-08-30). The
 * old SCREENSHOT is untouched, so an older host keeps working; the new verb is matched
 * first because the old one is a prefix match that would have swallowed it silently.
 * d33 makes the journaling self-test tell the truth. JGATE
 * reported `armed=0 calls=0 FAIL` for a working driver: it was written against the
 * pre-PR-#69 contract, where dCtlStorage held the driver's call counter. That field is now
 * a POINTER to a daemon-owned state block, and the driver treats a nil pointer as "not
 * prepared, do nothing" — the guard that stops an unprepared driver freezing a tracking
 * loop. So the verb armed a driver it had itself switched off, then read an address as a
 * count. A self-test that fails on a working system sends the next person after the driver
 * instead of after the test. It now does what the other six journal verbs do — allocate the
 * block, point dCtlStorage at it, read oPoll/oCntBtn back — and PASS additionally requires
 * btn > 0, so the driver must have been CALLED rather than merely have left a plausible
 * Button() reading. d32 makes a failure legible. Three verbs shared the tag
 * "cmd fail", so the monitor footer's ERR count named nothing: reading "ERR 2" off the
 * screen told you two commands had failed and gave you no way to learn which, or why,
 * short of reproducing them. NoteErrCode now records the verb and the OSErr — "AESEND
 * -1712" — and the host logs a non-zero STATUS with the daemon's own error text, which it
 * used to discard entirely (the request was logged, the outcome was not, so a failure and
 * a success left the same trace). d31 bounds how long AESEND may block. The verb inherited
 * AE_SCRIPT_TIMEOUT (~5 min) from 'dosc', a figure reasoned about for ToolServer — an
 * application we own and that always answers. AESEND addresses ANY application, and on a
 * cooperative scheduler the one that is not yielding holds the whole guest: a KAHL/RUN on
 * a project that could not link took the emulator down with the disk image open
 * (2026-07-27, R16). The request now carries an optional wait in ticks — 0 sends
 * kAENoReply and cannot block at all, which is the honest choice for the many events whose
 * 'aete' declares reply 'null' — and an omitted field means the interactive default (30 s)
 * rather than five minutes, clamped at 180 s so the daemon always gives up before the host
 * stops listening. 'dosc' keeps its five minutes; long Link/SC builds still need them.
 * d27 adds two small verbs that both came out of using
 * the bridge: DISKINFO[:<vol>] reports size/free per volume via PBHGetVInfo (the sibling
 * of LISTDIR — no ToolServer, so it also answers where none is installed, and it is the
 * question that follows every AFPMOUNT), and MONITOR:0|1 hides/shows the Verbose console
 * over the bridge. The console covers the desktop, which is in the way while the guest's
 * GUI is driven; hiding uses HideWindow, NOT the close box's DisposeWindow, so the log
 * ring and scroll position survive and showing it resumes the same session.
 * d26 adds AFPMOUNT/AFPUNMOUNT, the companion to d25's
 * lookup: having FOUND a file server without the Chooser, mount it without the Chooser
 * too (PBVolumeMount with a hand-built AFPVolMountInfo). Guest or cleartext UAM, no
 * interaction bit (a faceless daemon must never raise a login dialog), and the server's
 * refusal codes are named rather than passed through as bare numbers. SECURITY: the
 * request carries a password in the clear, so the verb's request line is MASKED before
 * it reaches the Verbose console — which keeps a scrollback — and the activity field
 * shows only the verb. d25 adds NBPLOOK, an AppleTalk name lookup: the daemon
 * asks NBP for the entities the Chooser would list (AFPServer / LaserWriter / Workstation,
 * any zone) and streams them back as object/type/zone/net.node.socket. It closes the last
 * "you must drive the GUI for this" gap in discovery — the Chooser's list is built by a
 * modal tracking loop a faceless daemon cannot reach, so answering "which file servers can
 * this Mac see?" used to mean taking over the host's real mouse. AppleTalk being switched
 * off is reported as such instead of as an empty list. d24 makes the Verbose console NAME the missing host.
 * On a failed dial the daemon now logs an ordered checklist (is host_server.py running /
 * is the target IP on the default-route NIC / is the emulator's NIC alive) instead of the
 * bare "connect timeout" line, with the dialled address read from gPrefs.ip. The full
 * block repeats every 8th attempt (~5 min) so a late observer still learns the cause;
 * intervening retries get one line; recovery is announced. Pairs with the host-side fix
 * that stopped a blocking accept() on :9000 from starving the :9001 control port (PR #75).
 * d23 HARDENS MENU (d22 froze the guest on invalid input /
 * repeated driving). Invalid input (unknown title or item) is now a pure READ-ONLY no-op:
 * it opens no journal driver, arms no journal, and calls no MenuSelect, so a typo can
 * never wedge the guest. Valid drives now install the driver lazily (OpenDriver first,
 * OpenResFile only if needed -- no per-call resource-file re-open), save/restore the
 * GrafPort around MenuSelect, and are guarded by the interrupt watchdog. d22 adds
 * MENU:<title>:<item>, by-name menu driving on
 * the daemon's OWN menu bar: resolves the title to a menu (menuLeft from the live menu
 * list) + the item to an index (numeric or by item text), computes the item point, and
 * journal-drives MenuSelect to select + dispatch it. Generalizes JABOUT. Own-menu only
 * (MenuSelect uses the caller's menu list; cross-process is a dead end per JPROBE). d21
 * adds JPROBE, a freeze-safe feasibility spike for
 * cross-process (front-app) menu driving: it arms the journal to feed a menu-bar
 * mouseDown and records whether the BACKGROUND daemon's own WaitNextEvent grabs that
 * event (-> daemon steals its own journal events, cross-process blocked) or it goes
 * elsewhere. Watchdog + raw-Ticks bounded, no modal call. Investigation only — no
 * behaviour change to shipping verbs. d20 fixes JSF's foreground handoff. d19 called
 * SetFrontProcess(self) then entered SFGetFile immediately, but that switch is
 * ASYNCHRONOUS and ModalDialog never yields, so the daemon never truly became front
 * and the modal spun undismissable at 100% CPU. d20 PUMPS WaitNextEvent until
 * GetFrontProcess confirms we ARE front (bounded ~2 s) BEFORE arming the journal +
 * opening the modal, and BAILS before SFGetFile if the switch never lands (so a
 * failed foreground can't peg the CPU). Reply gains front=. d18 added the Time
 * Manager journaling watchdog (JSAFE) + JSF guarded.
 * d10 shows the active transport in the monitor footer
 * (a labelled "NET OT" / "NET MacTCP" / "NET Serial" field, updated live so a NET=
 * hot-swap relabels it within seconds) via a shared ABTransportName() helper, which
 * also fixes STAT's net= field (it used to report Serial as "OT"). d9 adds transport
 * hot-swap (the daemon re-reads the
 * NET= pref every ~5 s and, on a change, tears down the active OT/MacTCP/Serial stack
 * and brings up the new one live — no relaunch; Control-Panel radio flips take effect
 * within seconds). d8 fixes a double-click crash (0.8d7 stamped modifiers on posted mouse events via PPostEvent, faulting the guest on the 2nd click; reverted to plain PostEvent) + host-side crash black-box (last command before a daemon drop is logged as the prime suspect); d7 rounded out synthetic input (named special keys
 * via mac_key `key=` — return/tab/escape/arrows/delete/home/end/pageup/pagedown/
 * f1..f12; double- and triple-click and shift/command-click via mac_click
 * count=/modifiers= and an extended CLICK verb), on top of d6 (monitor telemetry:
 * the Verbose console's footer + STAT report an error counter with a last-error
 * tag and the last command's RX->TX latency as a number and a colour-coded health
 * bar; mac_status surfaces err_count / last_latency_ms / last_error), on top of d5 (clean power-off: SHUTDOWN + mac_shutdown), d4 (bridge-drivable
 * self-update: SWAPSELF + mac_update_daemon), d3 (key-modifier injection + mac_menu),
 * d2 (lossless key injection), protocol v0.2 (HELLO + opt-in auth), the serial
 * transport backend, and v0.7.0 (selectable MacTCP, installer, LISTDIR). Bump the
 * two version bytes + strings here for the next build.
 */

#include "Types.r"

resource 'vers' (1) {
    0x00, 0x80,          /* 0.8.0 in BCD: major=0, minor=8, bugfix=0 */
    development, 0x88,   /* development stage, non-release revision 68 (BCD) */
    verUS,
    "0.8d88",            /* short version -> Finder "Version" column + Get Info */
    "AppleBridge 0.8d88 - TYPES: types a secret, masked in the console"  /* long -> Get Info */
};

resource 'vers' (2) {
    0x00, 0x80,
    development, 0x88,
    verUS,
    "0.8d88",
    "AppleBridge"        /* the shared/suite version line */
};
