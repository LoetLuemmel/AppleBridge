# P7 — Native diagnostics on the real SE/30 (2026-12-10)

Machine: Macintosh SE/30, 68030, 32 MB, System 7.5 (German), 32-bit addressing, no virtual memory; daemon 0.8d82
over MacTCP. Pit at the machine for resets and the bomb box's Restart; every analysis step by the tools.

## First build (the one rehearsed on mbp2013): the SE/30 froze

| Run | ABCore | Result |
|---|---|---|
| key 4 (bus error) | armed | frozen, no dialog |
| key 3 (address error) | armed | frozen, no dialog |
| key 1 (zero divide) | armed | frozen, no dialog |

Cause 1, from the source and THINK Reference ("About Compatibility": the SE and Mac II hardware does not support
`TAS`): the handler's busy flag was taken with `TAS`, which faults there and re-enters the handler.

## Without `TAS`: still frozen

| Run | Result |
|---|---|
| key 4, armed | frozen, no dialog |
| key 1, armed | frozen, no dialog |
| key 1, ABCore never armed (vectors 2-5 the system's) | bomb box: "Ein Systemfehler ist aufgetreten - FaultLab - Division durch 0 (4)" |
| key 1, armed then disarmed (ABCore only hands on) | frozen, no dialog |

Read with `mac_mem_read` (no crash needed): vectors 2-5 after arming = ABCore ($8EAA6); ABCore's originals for them =
$34AD2..$34AD8, the Process Manager's BSR stubs into $34A80. That handler reads its globals from `$B7C`
($1FE9434) and, with the byte at -$50A set ($01), replaces its return address with an entry of the table at -$5C2 and
returns into it. That table: `0008EAA6 0008EAA6 0008EAA6 0008EAA6` — ABCore. Cause 2: ABCore → Process Manager →
ABCore → … for ever.

Fix: a call back for the same frame (stack pointer as at the hand-off, within a tick) goes to the INIT's boot-time
original. Then: key 4, armed → bomb box, as without ABCore.

## The record did not outlive the bomb box

System 7.5 offers only Restart. Slots in the system heap at the same address every boot came back empty: the early
boot reuses that memory. Fix: the slots above a lowered `BufPtr` (64 KB), salvaged by the INIT at the next boot.
Rehearsed on mbp2013 first: a record taken before `mac_reboot` was read after it, flagged `salvaged`, and not again
at the boot after; the daemon saved it to disk.

## The run

ABCore `sha256_resources` 4b29c233…, slots at $1FDE580, flags $E. Each fault: arm, FaultLab key, bomb box, Restart,
`CRASH:READ` + `crash_report` with FaultLab's CODE map.

| Key | Exception | Frame | Located | Instruction |
|---|---|---|---|---|
| 4 | bus error (vector 2) | $B, 92 bytes, fault address $50FFF000 | CODE 4 +$108, routine +$C0; called from CODE 4 +$406, CODE 1 +$30 | `move.w $50fff000,-$17e(a5)` |
| 3 | address error (vector 3) | $B, A0 = $1001, stage B $1003 | CODE 4 +$FC, routine +$C0 | `jmp (a0)` |
| 1 | zero divide (vector 5) | $2 | CODE 4 +$D8, routine +$C0 (the same as on mbp2013) | `divs.w -$180(a5),d0` |

The three records, as the daemon saved them to `Preferences:AppleBridge Crashes:`, are
`tests/fixtures/crash_se30_{bus_error,address_error,zero_divide}.rec`; `tests/test_crash_report.py` locates each in
`FaultLab.bin`.

Left on the SE/30: ABCore (disarmed; it keeps 64 KB above `BufPtr`), daemon 0.8d82, the three crash files.
FaultLab deleted.
