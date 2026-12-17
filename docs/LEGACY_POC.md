# The 68k layer: a proof of concept for AI-assisted legacy system engineering

Design reference for the assembler layer (D-035, D-036, D-037). It says what the pieces are and how they talk;
it journals no progress — status lives on the ledger (D-006).

## Why

AETE shows an agent what a program **declares**; instrumentation below the Toolbox shows what it **does**
(planning articles "Was kann der Assembler-Ansatz …" and "Was wäre das Mehr, der Vorteil?",
`applebridge/product-planning`, 2026-12-08). The layer is worth its cost only if three demonstrators work:

| Demonstrator | Criterion |
|---|---|
| Semantic Discovery | a program is opened up and driven automatically, and its declared vocabulary is compared with what it actually does at run time |
| Binary Engineering | a fault in a program without source is located and fixed — any program, patched only as a copy (D-036); demonstrated on our own lost-source fixtures |
| Native Diagnostics | a crash on a real SE/30 is analysed with no human at a debugger |

## Where things run

| Guest | Role |
|---|---|
| `mbp2013` | workshop: builds, every repeated crash test |
| `dev2019` | reference: `mac_debug` (cxmon) checks the recorder's captures and the host disassembler |
| `se30` | final proof, with the exact binaries the workshop proved (pinned by SHA-256) |

## Pieces

```
host                                   guest
mac_mem_read      ──MEMREAD──▶  daemon  core_verbs.c ──▶ RAM / ROM (read only)
mac_trace         ──TRACE────▶  daemon  ──Gestalt 'ABcr'──▶ ABCore block ◀── trap head patches
mac_crash_report  ──CRASH────▶  daemon  ──────────────────▶ crash slots  ◀── exception vectors 2–7
m68k_disasm.py · code_map.py · core_records.py · crash_report.py · behaviour_diff.py · rsrc_patch.py
```

* **ABCore** — a boot extension (INIT `'ABcr'`, `mac/abcore/`) built on the boot-INIT idiom of `mac/journal/msinit.a`:
  it embeds its payload, copies it into the system heap with `NewPtrSys`, flushes the caches, and publishes the
  block through Gestalt `'ABcr'` (register-based `NewGestalt`, as the MenuLED INIT). It installs its patches and
  vectors at boot and **arms nothing**: every patch is transparent until the daemon sets its bit.
* **The daemon** reads and arms the block through new verbs in `mac/src/core_verbs.c` (each in its own function:
  `ProcessRequest` is at its frame limit). Every verb needs a host route (`host/host_server.py`), or it falls through
  to ToolServer and answers `STATUS:0` with nothing.
* **The host** decodes records, disassembles (D-037), maps addresses to segments and routines, and joins the trace
  with the AETE model.

## Control block (Gestalt `'ABcr'`)

| Offset | Size | Field |
|---|---|---|
| 0 | 4 | magic `'ABCR'` |
| 4 | 2 | layout version |
| 6 | 2 | armed mask (0 at boot) |
| 8 | 4 | trace sequence number |
| 12 | 4 | ring base |
| 16 | 4 | ring entries |
| 20 | 4 | ring head |
| 24 | 4 | overwritten entries: every wrap of the ring counts, read or not (a lost entry is a gap in the sequence numbers) |
| 28 | 4 | crash sequence number |
| 32 | 4 | crash slots base |
| 36 | 4 | A5 filter (0 = every process) |
| 40 | 4 | VBR at install |
| 44 | 4 | flags: bit 0 virtual memory on, bit 1 32-bit addressing, bit 2 vectors hooked, bit 3 crash slots above BufPtr (they outlive a warm restart) |
| 48 | 4 | the trap slot table (trap, bit, kind, stub, real address) |
| 52 | 4 | top of RAM, the larger of Gestalt's physical and logical size (layout 3) |
| 56 | 4 | vector table: the handler's address, then the originals of vectors 2–7, then the originals as the INIT found them |
| 60 | 1 | busy: set while the handler writes a record |
| 61 | 1 | vectors the INIT hooked, one bit per vector number |
| 62 | 2 | reserved |

## Trace entry (32 bytes)

| Offset | Size | Field |
|---|---|---|
| 0 | 4 | Ticks |
| 4 | 2 | trap word |
| 6 | 2 | the caller's D0, low word (the Pack8 selector names the Apple Event call; SysError's error) |
| 8 | 4 | CurrentA5 (which program) |
| 12 | 4 | return address (for an OS trap: inside the dispatcher) |
| 16 | 12 | three arguments: the first three stack longs; GetResource the type and the id; an OS trap D0, A0, D1; Pack8 (layout 4) the LAST three parameter longs, which for AEInstallEventHandler / AERemoveEventHandler are handler, event ID, event class and for AECreateAppleEvent target, ID, class; AEProcessAppleEvent the EventRecord, its message (class) and its where (ID) |
| 28 | 4 | sequence number (1, 2, …; 0 = an empty slot) |

Mask bits, one per trap (`CORE:ARM`): 0 NewWindow, 1 DisposeWindow, 2 GetNewDialog, 3 GetResource (only DLOG, ALRT,
MENU, CODE), 4 MenuSelect, 5 Pack8, 6 ExitToShell, 7 SysError, 8 NewHandle, 9 NewPtr, 10 NewCWindow; bit 11 is the
exception capture (below). NewHandle and
NewPtr record only while an A5 filter is set. Pack8, ExitToShell and SysError are replaced after boot (by the Apple
Event Manager, the Process Manager and the System, none chaining back), so they record only calls made before that;
re-heading them from the daemon cannot work, because the Process Manager makes an application's trap patch private to
that application and undoes direct table writes at the next switch (measured 2026-12-10).

**Cost and company.** Measured on mbp2013 with `mac/abcore/trapbench.c` (300,000 `GetResource('CODE', 1)`, a call
of 2.3 µs; 40.8 ticks without ABCore): disarmed +0.07 µs a call, armed with the A5 filter on another program
+0.12 µs, armed recording every call +0.4 µs — far below a percent of a program's time. MenuSelect and GetNewDialog
are patched again by Route B (`ABMenuInit`) and the dialog patch (`AppleBridgeDlgINIT`), which load after ABCore and
chain to it: with all three installed, a real menu choice and a Route B-driven dialog walk both still worked while
ABCore recorded them.

**The Apple Event Manager hook (layout 4, daemon 0.8d82, D-038).** Not the trap table but the AE Manager's
dispatcher CODE, which every process shares: arming bit 5 makes the daemon write `JMP <ABCore's Pack8 stub>; NOP`
over the dispatcher's first 8 bytes - only when they are exactly `cmpi.b #lim,d0; bcc.w out`, otherwise bit 5 stays
clear and `aehook=0` says so - and point the Pack8 slot at a trampoline that does those two instructions and goes on.
Clearing bit 5 (`CORE:ARM` without it, `CORE:DISARM`) and the shutdown procedure put the 8 bytes back. `CORE` reports
`aehook=<dispatcher address>` while hooked. Measured on mbp2013 (System 7.6.1): SimpleText, Script Editor and Note
Pad recorded from their launch, ToolServer receiving the daemon's `misc/dosc`; three armed warm restarts clean.

## Declared vs observed (P5)

`mac_app_analyze(program, observe_seconds=N)` launches a program that is not running, records from its first
instruction (GetResource, Pack8, MenuSelect, GetNewDialog, the windows, ExitToShell), finds its A5 from its first
CODE load, filters to it, and after N seconds puts the previous mask and filter back. `host/behaviour_diff.py` joins
the entries with the file's model (SIZE, `aete`, `aedt`, MENU): handlers declared and installed, declared and never
installed, installed and declared nowhere, the required four, wildcard handlers and what they cover, events
received, created and sent, menus, dialogs and code loaded, windows. A lost entry is a gap in the sequence numbers
(the block's overwrite counter counts every wrap, read or not). No probe event is sent: the program shows its
handlers by installing them.

Measured on mbp2013 (2026-12-10), each program launched under the recorder:

| Program | Files say | Observed |
|---|---|---|
| SimpleText | SIZE aware, no `aete`, no `aedt` | the four required handlers, nothing more; `oapp` received; one window (D-032's probe result, without a probe) |
| Script Editor | `aedt`: the four required + `ascr/recd`, `ToyS/rec0`, `log1`, `log0` | one `****/****` handler covering all eight, plus `ascr/gdut` and `low /evnt` declared nowhere; sends `ascr/gdut` itself |
| Note Pad | no `aete`, no `aedt` | the four required plus 13 Core Suite handlers declared nowhere: `clon clos cnte crel delo doex dsiz getd gtei move qobj save setd` |

The probe of D-032 found none of Note Pad's thirteen: it sends only events that cannot act, and `clos`/`save`
can.

## Crash record

Taken on vectors 2–7 (bus error, address error, illegal instruction, zero divide, CHK, TRAPV) while mask bit 11 is
armed — never line-A or line-F. One handler serves all six: the frame's format word (68010 and up) names the vector,
and so the original to go on to; on a 68000 nothing is hooked. With virtual memory on, vector 2 belongs to the VM and
is left alone. The handler calls no trap, copies memory only inside [$400, top of RAM), and enters the original
handler with the frame and every register as the exception left them, so the system's own bomb or "unexpectedly quit"
still happens. A fault inside the handler gives up that one record (busy byte, set with `TST.B`/`ST`: SE and Mac II
hardware has no read-modify-write cycle, so a `TAS` there faults and re-enters the handler for ever). Two 1 KB slots,
odd crash numbers in the second, above a lowered `BufPtr` so that they outlive a warm restart (below):

| Offset | Size | Field |
|---|---|---|
| 0 | 4 | `'CRSH'` |
| 4 | 4 | crash sequence number |
| 8 | 4 | Ticks |
| 12 | 2 | the frame's format word (format, vector offset) |
| 14 | 1 | CPU (`CPUFlag`: 0 = 68000 … 4 = 68040) |
| 15 | 1 | copied: bit 0 code, bit 1 jump table; bit 7 kept from before this boot (salvaged) |
| 16 | 60 | D0–D7, A0–A6 as the program had them |
| 76 | 4 | the stack pointer at the exception (= the frame; A7 = it + the frame's length) |
| 80 | 2 + 4 | SR, PC from the frame |
| 86 | 1 | `MMU32Bit` (0 = 24-bit) |
| 88 | 4 | CurrentA5 |
| 92 | 32 | `CurApName` |
| 124 | 192 | from the frame on: the frame, then the stack above it |
| 316 | 64 | code from PC − 32 (even), when in RAM |
| 380 | 512 | the jump table, A5 + 32 on |
| 892 | 64 | the A6 chain: up to eight (frame pointer, return address) pairs |
| 956 | 2 | pairs taken |

The host decodes the frame by its format: on a 68020/030 a format-2 frame (zero divide, CHK, TRAPV) carries the
address of the faulting instruction, and a bus-fault frame ($A/$B) the fault address — its PC is where the pipeline
stood, not the faulting instruction. Segment bases come from the record's own jump table (a loaded entry is
`seg.w, JMP abs.l`), confirmed by finding the 64 code bytes in the program's CODE.

**After boot the Process Manager takes vectors 2–5** (its own table, which works out the vector from a BSR's return
address), leaving 6 and 7 to ABCore. `CORE:ARM` with bit 11 therefore re-points every vector that no longer leads to
the handler and keeps what was there as the original: arm *before* the crash. Shutdown: a Shutdown Manager procedure,
called at every stage, disarms the capture and gives every vector the INIT's boot-time original back. Without it two
restarts hung mbp2013 (2026-12-10): once in the shutdown, the handler chaining to Process Manager code that was being
torn down, and once at the first extension of the next boot, because a warm restart keeps RAM and a vector still
pointed into the previous boot's system heap.

**The Process Manager calls ABCore back.** System 7.5's Process Manager keeps what it found in vectors 2–5 — ABCore,
hooked at boot — as its "previous" handlers, and with its flag at −$50A of its globals set it hands every fault on to
them. Once `CORE:ARM` has made the Process Manager's stubs ABCore's original, the two called each other for ever:
the real SE/30 froze without a dialog on every fault, armed or not, while the same fault with ABCore out of the path
gave the bomb box (2026-12-10). So a call back for the same frame (the same stack pointer, within a tick) goes on to
the INIT's boot-time original, where the Process Manager's "previous" would have gone without ABCore.

**Salvage.** On System 7.5 an application's fault ends in the bomb box, whose only way on is Restart: the daemon never
runs between the record and the restart. The slots therefore lie above `BufPtr`: the INIT lowers it by 64 KB and puts
them at the bottom of what it took (not when the stack lies there or the boot heap reaches it; then they stay in the
system heap and flag bit 3 is clear). A warm restart keeps RAM and computes the same `BufPtr`, and the INIT keeps a
slot that holds a record not kept before, marks it (+15 bit 7) and lets the crash number go on from it; the daemon
then saves it to disk as usual. Slots in the system heap do not survive this: the early boot reuses that memory
before the INIT runs (SE/30, the same address every boot, nothing kept). At INIT time the stack and the boot heap lie
far below `BufPtr` (mbp2013: SP $5CF8B16, `ApplLimit` $5CF2B1A, `BufPtr` $7BEC800).

The daemon, which survives an application's crash, polls the crash sequence number once a second and copies every
new record to `Preferences:AppleBridge Crashes:Crash <seq> <ticks>` (1 KB, type `'ABcx'`), so it outlives a restart.

**Under Basilisk II the CPU raises no address error and no bus error** (measured on mbp2013 2026-12-10: FaultLab's
`jmp` to $1001 ran on from $1000 into low memory until an illegal word): those two classes show on real hardware
only.

## Verbs

| Verb | Answer |
|---|---|
| `MEMREAD:<addr>:<len>` | hex of up to 4096 bytes of RAM (up to Gestalt's RAM size: `MemTop` is not the top of RAM under System 7) or ROM; anything else refused before it is touched. No prefs switch: whoever reaches the bridge can already run any ToolServer command, so a read-only view adds no exposure |
| `CORE` | presence, version, mask, counters, flags |
| `CORE:ARM:<mask hex>` / `CORE:DISARM` | set or clear patch bits, then the same report as `CORE`; `-5551` when the extension is not loaded |
| `TRACE:READ:<from>:<max>` | records after a sequence number, oldest first, at most 128 (both numbers hex, like every field of the reply) |
| `TRACE:FILTER:<A5>` | restrict to one process |
| `CRASH` | crash count, the last read and the last saved, armed, the vectors that lead to the handler |
| `CRASH:READ[:CLEAR\|:<seq>]` | the same, then the newest record (or number `<seq>`, while a slot holds it) as 16 lines of 128 hex digits; CLEAR marks it read |

## The SE/30 run (P7)

The SE/30 runs only what mbp2013 ran: `mac/legacy_poc/bin/ABCore.bin` and `FaultLab.bin`, pinned in the manifest
under `se30_payload` by their resource hashes, and a daemon of 0.8d82 or later. The order of the steps:
1. **Check.** `mac_status(guest="se30")` and the daemon version; if it is older, `mac_update_daemon` with the 0.8d82
   binary (its SIZE is carried over on a small Mac).
2. **Install.** `mac_put_file` ABCore into the Extensions folder (German System 7.5: `Systemordner:Systemerweiterungen:`),
   FaultLab into a scratch folder; restart.
3. **Look.** `CORE`: version 4, the flags (virtual memory? 24-bit?), `hooked=`. With VM on, vector 2 stays the VM's
   and a bus error is not captured, so the report says so rather than guess.
4. **Crash.** Arm the capture, then FaultLab key 4 (bus error), key 3 (address error), key 1 (zero divide), one per
   launch. Each ends in the bomb box (System 7.5); after its Restart, `mac_crash_report(action="read", app=...)`
   reads the record from the slots above `BufPtr` (`salvaged: true`). Flag bit 3 clear means no salvage area: the
   record is then lost at the restart.
5. **Leave.** Disarm; ABCore may stay installed (it ships disarmed) or be removed.

**Recovery card.** The machine is real: no hang watchdog, no image to edit. If a boot hangs at ABCore's icon, hold
**Shift** from the chime on (extensions off) and drag ABCore out of the Extensions folder. If a crash leaves a bomb
box, its Restart button (or the programmer's switch) is the way out. A person stands by for both; the analysis
itself is the tools' alone. The host side reads 24-bit records with the high byte masked, as the INIT does.

**What the real machine added** (2026-12-10, evidence in `docs/evidence/p7_se30_run.md`): two faults the emulator
cannot show — `TAS` and the Process Manager's call back, both above — and the bomb box that makes the salvage
necessary. The records of all three faults are in `tests/fixtures/crash_se30_*.rec`.

## Safety rules

* Shipped disarmed; Shift or Control held at boot skips the install.
* 68k Macs only: on a PowerPC Mac (Gestalt `'sysa'` = 2) ABCore does not install itself. Under Classic (Mac OS 9.2.2
  in Mac OS X 10.4 on the G4) the unguarded INIT bombed the Classic startup with error type 7, a privilege
  violation: `MOVEC VBR` (and the recorder's `MOVE SR`) are not allowed where Classic runs extensions
  (2026-12-17). Without it `MEMREAD` still works there; the AE Manager hook would refuse anyway (Pack8 begins
  `cmpi.w #$5e,d0`, not the 7.6.1 prologue). Natively booted Mac OS 9.2.2 on the same G4 starts clean with the
  guarded build in Extensions and publishes no `'ABcr'`. The unguarded INIT bombs there too, with the same error
  type 7 (2026-12-17): the PowerPC 68k emulator does not run extensions in supervisor mode, Classic or not. A 68k
  layer for PowerPC Macs would need no `MOVEC`, no `MOVE SR` and no vectors of its own.
* Bounded everything: ring and slots fixed at boot, reads at most 4 KB, no allocation at interrupt time.
* No trap calls inside a patch or a handler; registers saved and restored; 24- and 32-bit addressing alike
  (`StripAddress`).
* The SE/30 runs only binaries the workshop proved, byte for byte, and only after the operator has been told.
* Recovery from an extension that wedges the boot: remove it from the image with hfsutils (emulator, emulator
  stopped), or Shift-boot and remove it (real hardware).

## Fixtures (D-036)

`mac/legacy_poc/` holds the demonstration binaries (MacBinary), pinned in `manifest.json` by the SHA-256 of their
resource fork; their sources are kept outside this repository on purpose. `LostSqrt` calls `sqrt` without its prototype (the WurzelRegler fault of D-030);
`FaultLab` raises one fault class per key (1 zero divide, 2 illegal instruction, 3 odd jump address, 4 bus error —
real hardware only, 5 an overrun into a function pointer, so the crash is not where the bug is).

* On Basilisk II LostSqrt's wild write leaves guest RAM and kills the emulator process itself (host SIGSEGV), so
  only cxmon or real hardware sees the fault; FaultLab's key 4 may kill the emulator too.
* Deploy a fixture with `mac_put_file` (MacBinary), never over the copy a test is running.

## Patching (D-036)

Any program may be patched, under three rules: only a **copy** is written, never the original; every patch is
**recorded** in `manifest.json` under `patches` (the original's SHA-256, the patch as offset/old bytes/new bytes per
resource, the result's SHA-256, guest, date); and it runs on an **emulator** guest before real hardware. The manifest
is a record, not a list of what may be patched: `rsrc_patch.py` refuses a patch whose old bytes do not match the file
(wrong version), not a file it has not seen before.

`host/rsrc_patch.py` does the patching and `mac_binary_patch(src, edits, dest)` runs it on a guest:
- **An edit** names a CODE segment and an offset as `code_map` prints it, past the segment header. Its `new` bytes
  are as long as its `old`, and the edit changes only those bytes of the fork.
- **`append`** adds a code cave at the end of a segment and rebuilds the fork from its map.
- **The record** holds two hashes per side: the raw fork's and `content_sha256`, a hash over the resources
  themselves. A file that has been on a guest has system bytes written into the fork header's reserved area: on
  mbp2013, LostSqrt's raw hash changed while every resource stayed identical. So the content hash is the one that
  identifies a version.

**Demonstrator 2, measured 2026-12-10 on mbp2013:** two fresh agents, each given only `LostSqrt.bin` and the
symptom, found the fault from the binary alone, patched a copy and showed √2 × 100000 = 141421. Each took about
2 minutes and 12–15 tool calls. The fault: `sqrt` at CODE 4 $408E expects a hidden result pointer beneath its
12-byte argument, and the caller at $5C84 pushes none, so `sqrt` writes through the argument's first long
($40004000). The two runs fixed the stack in two different, correct ways: [run 1](evidence/p6_lostsqrt_run1.md),
[run 2](evidence/p6_lostsqrt_run2.md). Both patches are in the manifest.

**Demonstrator 3, measured 2026-12-11 on mbp2013: new Apple Events in a program without source.** Visual Architect
(VA, creator `BobF`) is the tool the training runs drive by mouse. It has no `aete`; Get AETE answers -192, and every
object-model probe answers -1708. Its one `AEInstallEventHandler` call (a wildcard `'****'/'****'`, CODE 22 $5442) is
the hook. Six bytes there become `jsr cave(pc); nop`. The cave, appended to CODE 22, copies its handlers into a
`NewPtr` block (segments may unload), installs `'ABrg'/'wins'`, `'pans'` and `'move'`, and then performs the
instruction it replaced. Builder and table of events: `mac/legacy_poc/va_abrg/`.

- **Reading.** TCL 2.0 objects are handles, and a window's refCon is its window object. `pans` walks the view tree
  with the field offsets from the TCL source (`itsSubviews` +$18, pane id +$20, size +$28, enclosure position +$2C).
  It returned SayHello's Main window exactly: the button, id 1, at (29,84), size 119×40.
- **Writing.** `move` must not do the moving itself. It calls the pane's own `Offset(dh, dv, TRUE)`. A *direct*
  call (v4, the jump-table entry of `CPane::Offset`) moved the TCL record, but a `CButton` overrides `Offset` to move
  its Control Manager control too, so the screen showed only a blank.
- **The dispatcher trap.** Symantec C++ calls a virtual method with `jsr abs.l`, and its dispatcher reads the
  *selector* from the four bytes before the return address. v5 used `jsr d16(a5)`, so the dispatcher saw `4EAD B31C`
  as the selector, never found it, and hung the guest at 100 % CPU (hang_watch restarted it after 5 minutes). v6
  writes A5−$4CE4 into the operand of a real `jsr abs.l` when the handlers are installed.
- **Result (v6).** `move(pane 1, +60, +30)` redraws the button at (89,114) and `pans` reads the same position.
  Moving back by (−60, −30) restores it. An unknown pane answers -1728, and VA runs on.
- **Resizing (v7, same day).** `ABrg/size` is the same handler entered with refcon 1. It calls the pane's virtual
  `ChangeSize(&{0, 0, dv, dh}, TRUE)`; the selector is A5−$4CE2, found by walking the button's method-table chain
  (count, then (code, selector) pairs, then the superclass) to the entry whose code is `CPane::ChangeSize` (JT
  A5+$426A). `size(pane 1, +40, +20)` redrew the button at 159×60 with its title re-centred, and `pans` read 159×60.
- **Saving (v8–v9).** `ABrg/save` walks from the window's object up the supervisor chain (+$C) to VA's document
  (class A5−43756). It calls the document's virtual `DoSave()`, whose selector A5−23014 (−$59E6) was found by a
  fingerprint: TCL's `CDocument` declares `DoSave`, `DoSaveAs` and `DoRevert` in sequence, with bodies return
  FALSE, return FALSE and empty. A document without a file answers −43, because VA's `DoSave` would otherwise open
  Save As.
- **What gets saved.** v8 wrote the file, but the reopened file had the old layout. VA writes a view only if its
  view editor (the window's director, class A5−32380, flag +$33) is marked as changed, which a mouse edit does and
  an AE `move` did not. This is why the earlier v7 test (AE move, then a mouse edit, then Cmd-S) did keep the move.
  Since v9, `move` and `size` call the director's virtual `SetChanged(TRUE)` (A5−$5A88). Measured on mbp2013 with no
  mouse at all: `move` +100/+20, `size` +30/0, `save`, quit, reopen, and `pans` read the button at (129,104),
  149×40. VA's own Save menu item stays disabled, because it follows the document's flag, not the editor's.
- **GUI against Apple Events (2026-12-11, mbp2013, `va_abrg/bench_gui_vs_ae.py`).** One layout task: the button
  +40/+20 and 20 px wider, the title text 30 px down, save; then the inverse. Ten runs each, correctness read from
  `pans` to the pixel. The GUI agent selects a pane with one virtual-mouse click, opens Pane ▸ Pane Info… through
  the menu, types the values and saves with Cmd-S, checking the front window before it types. Result: GUI 10/10
  correct, mean 7.6 s per run (7.2–8.4); Apple Events 10/10 correct, mean 0.77 s (0.68–0.87), about ten times
  faster. Getting the GUI path to that point cost most of the session. Free drags land short: asked +40/+20, got
  +32/+16. The hit area of the text is its glyphs, not its frame. A double-click 10 ticks after a selecting click
  opens the inspector instead of dragging. Pane Info's Cmd-I is taken by Style ▸ Italic, so the shortcut italicised
  the button title. The Apple Events needed none of this.
- **VA's editor record (v10, 2026-12-11).** The benchmark found that after an AE `move` the text was still selected,
  and shown in the inspector, at its old place. VA's view editor keeps its own record of every pane (class
  A5−31844, a list at the enclosure's `+$A8`; each record points back to its pane at `+$14` and holds two rects at
  `+$3C` and `+$44`). The hit test and the inspector read the record, and a mouse drag computes the pane's new
  place from it and then sets the pane. So the button was stale too: it only looked right, because a control
  answers its own clicks. A later drag put it back at its old place plus the drag. Since v10, `move` and `size`
  adjust the record as well. Measured on mbp2013:
  - after `move` text +30, `move` button +40/+20 and `size` button +20, each record equals its pane;
  - the inspector selects the text at its new place and shows Top 50;
  - a mouse drag right after moves both panes from there (+0/+32, +32/+16);
  - `save`, quit and reopen give exactly that mixed layout.
- **Text (v11, 2026-12-11).** `ABrg/text` calls the pane's own setter. Which one depends on the pane's class
  chain: a control (CControl, A5−23662) gets `SetTitle` (selector A5−23680), a text pane (CAbstractText,
  A5−36452) gets `SetTextString` (A5−36542). Both selectors were found by declaration order: the 7th new method of
  CControl, whose neighbour calls `_GetControlTitle`, and the 1st new method of CAbstractText, which hands the
  string's length and bytes to `SetTextPtr`. VA keeps no copy of the text in its editor record (an inspector edit
  changed only the pane's TERec), so only the director is marked as changed. Measured on mbp2013:
  - the button reads "Click me" on screen and the text pane holds "Set by Apple Event" (inspector `hText`);
  - an unknown pane answers −1728, a pane without text −1708;
  - `save`, quit and reopen keep both.

  One whole layout task by Apple Event alone took 7 events and 1.10 s: set the text, widen it to 200 and place it
  at (40,30); retitle the button, size it 100×30 and place it at (40,80); save. Reopening the file shows exactly
  that layout. A pane that was still selected keeps its old selection frame on screen until VA redraws it; this is
  display only, as the pane and the record are right.
- **Commands, selection and names (v12–v14, 2026-12-11).** Instead of one event per menu command, `ABrg/cmnd` sends
  any TCL command number to `gGopher` (A5−21066) through its virtual `DoCommand` (A5−17140). VA's own Edit-menu Apple
  Events already do the same (CODE 22 +562a…). The command does its own Undo and changed-flag bookkeeping. VA's Undo
  keeps the panes of an undone Duplicate or Clear hidden (CView `visible`, +$1C) for Redo; the next command frees them.
  `ABrg/selc` selects one pane through VA's own `Select(Boolean)` (JT A5+$293A), found as the setter of the record's
  flag at +$4C. Two measurements moved the key from the TCL id to VA's identifier (record +$1C): Duplicate copies the
  id, and a reopen renumbers all ids by load order (Stat9 went from 5 to 2). So `move`/`size`/`text` now take `name`
  as well. "New Item" (344) belongs to the menu and class editors; a new pane is made by duplicating one of its kind.
  Measured on mbp2013, by Apple Event alone and by name:
  - delete three stray empty texts (`selc` + Clear) and duplicate a text and a button, then delete the button copy;
  - retitle "OK" and "Cancel", label the copy "Name:", size and place all three, deselect, `save`: 16 events, each
    0.09–0.18 s, all answering 0;
  - quit needs no dialog, and the reopened file has exactly that layout;
  - an unknown name answers −1728, and the old `pane` id still works.

- **New panes, a pane list and code generation (v15–v18, 2026-12-11).** `ABrg/crea` stands in for the tool palette:
  it writes the tool number into the editor's tool word (+$A4) and calls the editor's virtual `DoClick`
  (A5−18184) with a synthetic click at (h, v), so VA builds the pane its own way. It answers the new record's
  identifier. Tools 2–20 each made their pane in 0.1–0.3 s. The polygon (tool 21) is refused: its drawing loop polls
  `OSEventAvail` without yielding while VA is in front, which starved the bridge. A double-click did not end it,
  and neither did a click on the start point; the guest had to be restarted. `ABrg/nams` lists the front editor's
  visible panes by identifier, with class, geometry, selection and text, read through each pane's own `GetTitle`
  (A5−23678) or `GetTextHandle` (A5−36536). A client therefore no longer needs RAM access to address panes by name:
  one event, 0.12 s. `selc` gained `'add '`, so Align and its relatives (360–369) can act on several panes. Measured
  on mbp2013:
  - Align Right moved Stat11 to Stat9's right edge, and Undo put it back.
  - A text field made with `crea` 3 (Edit13) and Generate All (`cmnd` 303) produced `CDialogText *fMain_Edit13` and
    `kMain_Edit13` in the generated sources.
  - Removing it again (`selc` + Clear), restoring the title, `save` and 303 regenerated all seven files in about
    5 s. The bridge stayed up, and one yielding alert (the TPM project check) was clicked with `mac_pointer`.

  Two alerts do not yield and drop the bridge: the polygon loop, and "Project must be saved", which shows when 303
  runs on an unsaved document. The second is avoided by sending `save` first.

- **The command table (part A, 2026-12-11).** All `#` numbers of VA's `MENU` resources were sorted by whether the
  menu bar reaches them, and one or more members of each family were tested by `cmnd`. Each command was checked by a
  framebuffer hash and `nams` before it ran, after it ran and after Undo; the table is in
  `mac/legacy_poc/va_abrg/README.md`. Style, Size, Font, Align, Edit and the Options toggles act, and all but Size
  and Font are undone exactly. Place and Fit are orphans: their menus hang in no menu of the menu bar, and the
  commands do nothing. Three traps:
  - Undo after a no-op undoes the command before it. A blind test run unravelled the layout this way and ended
    with VA spinning in front of the bridge, so the emulator had to be restarted.
  - A font change resizes the pane to fit its text, and Undo restores only the font.
  - Renaming through Identifier (331) updates a per-pane info block, not the editor record's +$1C copy that the
    name-addressed events read.

- **Renamed panes keep answering (v19, 2026-12-11).** Identifier (331) writes the new name into VA's per-pane info
  block (reached from A5−44198 → +$14, entries {id, pane handle, info handle}, identifier at +$20). That block is what VA
  saves, and the editor record's +$1C copy is only rebuilt from it when the document is opened again. Every
  name-addressed event now resolves through the info block, so a pane renamed by 331 answers to its new name at once
  (Butn3 → OkButton: `selc`, `move` and `size` act, and the old name answers −1728). The same build fixes `selc`
  answering 0 for an unknown name, which was a v12 flag bug that also deselected everything.

- **The Undo trap is guarded (v20, 2026-12-11).** VA's undo task lives in the document (A5−43756): +$28 the task,
  +$2C undone. `cmnd` answers 1 when the command left a new task, 0 when it did not. Undo right after a 0 is refused
  (−1708, reason in `'errs'`, `'forc'` overrides), because it would revert the command before it. The trap that
  once left VA spinning in front of the bridge is now an error message. With the new answer bit, Style 30–37 and
  Align 360–369 were swept member by member: all act and are undone. Style also resizes the pane, and Undo does not
  always put the size back (like Font and Size).

What the fixtures do **without** the recorder, measured on `mbp2013` (2026-12-10), sets the baseline the layer has to
beat. FaultLab keys 1, 2, 3 and 5 each end the program silently: no alert, no error code, and the daemon keeps
answering, so the agent learns only that a window has gone. LostSqrt kills the emulator process itself: Basilisk II
maps guest memory directly, so the write through the stray pointer lands outside guest RAM in host memory (SIGSEGV in
the emulated `MOVE.W`). This class of fault cannot be recorded inside an emulated guest at all. On Basilisk II it
belongs to cxmon (D-030). On a real 68030 the same write is an ordinary bus error, which ABCore records. That makes
LostSqrt part of the SE/30 proof as well as the binary-engineering one.
