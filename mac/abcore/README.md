# ABCore — the in-guest half of the 68k layer

A boot extension (`INIT`, creator `'ABcr'`) that publishes the control block of
[docs/LEGACY_POC.md](../../docs/LEGACY_POC.md) through Gestalt `'ABcr'`. The daemon reads and arms it with
`CORE`, `CORE:ARM:<hex>` and `CORE:DISARM`. Decisions: D-035 (it records and never stops the machine).

| File | |
|---|---|
| `abcinit.a` | the INIT: allocates the block, ring and crash slots in the system heap, registers the Gestalt selector |
| `BuildABCore.emu` | MPW build script: `Asm -model far`, `Link -rt INIT=0 -ra =resSysHeap,resLocked` |
| `wedge.a` | a deliberately broken INIT (`bra.s *`) for proving the recovery path; never install it elsewhere |

## Install

```
Duplicate -y :bin:ABCore "MeinMac:System Folder:Extensions:ABCore"
```

then restart (`mac_reboot`). After the boot `CORE` answers `block=…;version=1;armed=0;…`. The INIT is 202 bytes; it
allocates 84 bytes for the stub and control block and 10 KB for the ring and crash slots (measured on mbp2013: ten
clean boots in a row, 2026-12-10). Before the boot, or
with the extension missing, it answers `-5551`.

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
