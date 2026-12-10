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
| 24 | 4 | dropped entries |
| 28 | 4 | crash sequence number |
| 32 | 4 | crash slots base |
| 36 | 4 | A5 filter (0 = every process) |
| 40 | 4 | VBR at install |
| 44 | 4 | flags: virtual memory on, 32-bit addressing, vectors hooked |
| 48 | 4 | table of the original trap and vector addresses |
| 52 | 12 | reserved |

## Trace entry (32 bytes)

| Offset | Size | Field |
|---|---|---|
| 0 | 4 | Ticks |
| 4 | 2 | trap word |
| 6 | 2 | the caller's D0, low word (the Pack8 selector names the Apple Event call; SysError's error) |
| 8 | 4 | CurrentA5 (which program) |
| 12 | 4 | return address (for an OS trap: inside the dispatcher) |
| 16 | 12 | three arguments: the first three stack longs; GetResource the type and the id; an OS trap D0, A0, D1 |
| 28 | 4 | sequence number (1, 2, …; 0 = an empty slot) |

Mask bits, one per trap (`CORE:ARM`): 0 NewWindow, 1 DisposeWindow, 2 GetNewDialog, 3 GetResource (only DLOG, ALRT,
MENU, CODE), 4 MenuSelect, 5 Pack8, 6 ExitToShell, 7 SysError, 8 NewHandle, 9 NewPtr, 10 NewCWindow. NewHandle and
NewPtr record only while an A5 filter is set. Pack8, ExitToShell and SysError are replaced after boot (by the Apple
Event Manager, the Process Manager and the System, none chaining back), so they record only calls made before that;
re-heading them from the daemon cannot work, because the Process Manager makes an application's trap patch private to
that application and undoes direct table writes at the next switch (measured 2026-12-10). Recording other programs'
Apple Event calls needs a hook in place before the Process Manager's baseline - an open design point for P5.

## Crash record

Taken on vectors 2–7 (bus error, address error, illegal instruction, zero divide, CHK, TRAPV) — never line-A; line-F
only behind its own bit (the 68882 uses it). With virtual memory on, vector 2 belongs to the VM and is left alone; a
bus error is then seen only by the SysError patch. The handler saves D0–D7, A0–A7, SR, PC, the exception frame by its
format word, 64 bytes of stack, 64 bytes of code around the PC, CurrentA5, `CurApName` and the first 512 bytes of the
jump table, then jumps to the original handler, so the system's own bomb or "unexpectedly quit" still happens. It calls
no trap. Two slots. The daemon, which usually survives an application's crash, sees the crash sequence number change
and copies the record to `Preferences:AppleBridge Crashes:`.

## Verbs

| Verb | Answer |
|---|---|
| `MEMREAD:<addr>:<len>` | hex of up to 4096 bytes of RAM (up to Gestalt's RAM size: `MemTop` is not the top of RAM under System 7) or ROM; anything else refused before it is touched. No prefs switch: whoever reaches the bridge can already run any ToolServer command, so a read-only view adds no exposure |
| `CORE` | presence, version, mask, counters, flags |
| `CORE:ARM:<mask hex>` / `CORE:DISARM` | set or clear patch bits, then the same report as `CORE`; `-5551` when the extension is not loaded |
| `TRACE:READ:<from>:<max>` | records after a sequence number, oldest first, at most 128 (both numbers hex, like every field of the reply) |
| `TRACE:FILTER:<A5>` | restrict to one process |
| `CRASH:READ[:CLEAR]` | the newest unread crash record |

## Safety rules

* Shipped disarmed; Shift or Control held at boot skips the install.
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

## Patching (D-036)

Any program may be patched, under three rules: only a **copy** is written, never the original; every patch is
**recorded** in `manifest.json` under `patches` (the original's SHA-256, the patch as offset/old bytes/new bytes per
resource, the result's SHA-256, guest, date); and it runs on an **emulator** guest before real hardware. The manifest
is a record, not a list of what may be patched: `rsrc_patch.py` refuses a patch whose old bytes do not match the file
(wrong version), not a file it has not seen before.

What the fixtures do **without** the recorder, measured on `mbp2013` (2026-12-10), sets the baseline the layer has to
beat. FaultLab keys 1, 2, 3 and 5 each end the program silently: no alert, no error code, and the daemon keeps
answering, so the agent learns only that a window has gone. LostSqrt kills the emulator process itself: Basilisk II
maps guest memory directly, so the write through the stray pointer lands outside guest RAM in host memory (SIGSEGV in
the emulated `MOVE.W`). This class of fault cannot be recorded inside an emulated guest at all. On Basilisk II it
belongs to cxmon (D-030). On a real 68030 the same write is an ordinary bus error, which ABCore records. That makes
LostSqrt part of the SE/30 proof as well as the binary-engineering one.
