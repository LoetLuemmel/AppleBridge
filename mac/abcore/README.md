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

then restart (`mac_reboot`). After the boot `CORE` answers `block=…;version=3;armed=0;…`. The INIT is 1.8 KB; about
1.2 KB stay resident in the system heap (Gestalt stub, control block, recorder, eleven stubs and their slots, the
exception handler and its vector table)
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

## The exception capture: arm it before the crash

`CORE:ARM` with bit 11 (`mac_crash_report(action="arm")`) takes bus error, address error, illegal instruction, zero
divide, CHK and TRAPV into a 1 KB record (two slots; layout in [docs/LEGACY_POC.md](../../docs/LEGACY_POC.md)) and
passes every exception on unchanged. The Process Manager takes vectors 2-5 after the INITs; arming re-points them,
so arm before the crash, not after. `mac_crash_report(action="read", app="<Mac path>")` names the segment, routine and
instruction; every record is also saved to `Preferences:AppleBridge Crashes:`.

Measured on mbp2013 (2026-12-10) with FaultLab: key 1 (zero divide) -> CODE 4 +$D8 `divs.w` in the routine at $C0,
callers CODE 4 +$406 and CODE 1 +$30; key 2 (illegal) -> CODE 4 +$EA. Basilisk II raises no address error and no bus
error, so keys 3 and 4 show their real class only on real hardware; key 5 ends FaultLab without any CPU exception.

A Shutdown Manager procedure disarms the capture and puts every vector back as the INIT found it: without it a
restart with the capture armed hung the guest, once in the shutdown and once at the first extension of the next boot.

## Observing Apple Events (layout 4)

Pack8's trap entry belongs to the Apple Event Manager after boot, so bit 5 does not patch the trap table: the daemon
writes a `JMP` to ABCore's Pack8 stub over the first 8 bytes of the AE Manager's dispatcher, which every process
shares, and only if those bytes are the `cmpi.b #lim,d0; bcc.w` it knows (another AE Manager: refused, `aehook=0`).
Clearing bit 5 and every shutdown put the bytes back. `mac_app_analyze(program, observe_seconds=N)` uses it to
launch a program and compare what it declares with what it installs and receives (docs/LEGACY_POC.md, D-038).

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
