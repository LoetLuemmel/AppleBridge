# ABCore — the in-guest half of the 68k layer

A boot extension (`INIT`, creator `'ABcr'`) that publishes the control block of
[docs/LEGACY_POC.md](../../docs/LEGACY_POC.md) through Gestalt `'ABcr'` and head-patches eleven traps for the trace
recorder. The daemon reads and arms it with `CORE`, `CORE:ARM:<hex>` and `CORE:DISARM`, reads the ring with
`TRACE:READ:<from>:<max>` and restricts it to one program with `TRACE:FILTER:<A5>`; the MCP tool is `mac_trace`.
Decisions: D-035 (it records and never stops the machine).

| File | |
|---|---|
| `abcinit.a` | the INIT: allocates the block, ring and crash slots in the system heap, registers the Gestalt selector |
| `BuildABCore.emu` | MPW build script: `Asm -model far`, `Link -rt INIT=0 -ra =resSysHeap,resLocked` |
| `wedge.a` | a deliberately broken INIT (`bra.s *`) for proving the recovery path; never install it elsewhere |
| `trapbench.c` | MPW tool: the cost per call of the patches (GetResource in a loop, best of N rounds, in ticks) |

## Install

```
Duplicate -y :bin:ABCore "MeinMac:System Folder:Extensions:ABCore"
```

then restart (`mac_reboot`). After the boot `CORE` answers `block=…;version=2;armed=0;…`. The INIT is 844 bytes; it
leaves 578 bytes resident in the system heap (Gestalt stub, control block, recorder, eleven stubs and their slots)
and allocates 10 KB for the ring and crash slots. Before the boot, or with the extension missing, `CORE` answers
`-5551`.

## The recorder: what it costs, what it cannot see

Measured on mbp2013 (Basilisk II, 2026-12-10) with `trapbench`, 300,000 `GetResource('CODE', 1)` - a call that
itself costs 2.3 µs - against 40.8 ticks without ABCore: disarmed 42 ticks (+0.07 µs a call), armed with the A5 filter
on another program 43 (+0.12 µs), armed recording every call 48 (+0.4 µs). A program makes tens to hundreds of such
calls a second, so the share of its time is far below a percent; 40 bridge round trips while armed recorded nothing.

Three of the eleven slots see almost nothing on System 7.6.1: Pack8, ExitToShell and SysError are replaced after the
INITs (by the Apple Event Manager, the Process Manager and the System) instead of chained. They cannot be re-attached
later from the daemon: a trap patch set by an application belongs to that application, and a direct write into the
trap table is undone at the next process switch (both measured the same day). MenuSelect and GetNewDialog are patched
again by Route B (`ABMenuInit`) and the dialog patch (`AppleBridgeDlgINIT`), which load after ABCore and chain to it:
with all three installed, a real menu choice reached ABCore through Route B unarmed, and Route B armed plus the dialog
walk drove and read SimpleText's Page Setup dialog while ABCore recorded its `GetNewDialog`, `DLOG` and window.

## Skipping it at boot

Hold **Shift** (all extensions are skipped, System 7's own rule) or **Control** (only ABCore is skipped) while the
Mac starts.

## Recovery when it wedges the boot

* **Emulator:** shut the guest down (`mac_shutdown`; if it hangs at boot, the hang watchdog stops it), then on the
  machine that holds the disk image:

  ```sh
  hmount "<disk image>"
  hdel ":System Folder:Extensions:ABCore"
  humount
  ```

  and start the emulator again. On mbp2013 hfsutils is in `~/hfsutils/bin`.

  Proven once on mbp2013 (2026-12-10) with `wedge.a`, an INIT that is nothing but `bra.s *`: the boot stopped at
  "Starting Up…" with the first extension icons drawn, the emulator at 101 % CPU, its window unchanged and the bridge
  silent - the hang watchdog's own picture, so pause it first (`launchctl bootout gui/$UID/de.390er.applebridge-hangwatch-<guest>`)
  or it relaunches into the same wedge. **The wedged emulator ignored TERM and needed KILL** (a spinning 68K never
  reaches the event loop that would handle the signal). `hdel` then removed the wedge, the relaunch booted with
  ABCore still installed, and `CORE` answered at once. Put the watchdog back with `launchctl bootstrap`.
* **Real hardware:** start with Shift held, drag `ABCore` out of the Extensions folder, restart.
