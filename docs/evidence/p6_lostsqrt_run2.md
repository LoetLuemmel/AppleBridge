# P6 evidence, run 2 — LostSqrt fixed from the binary alone (2026-12-10, mbp2013)

**Setup.** Run 1's brief, unchanged, given to a second fresh agent with its own copy of `LostSqrt.bin`. The guest
was cleared of run 1's copies first, so the agent could not find them. It never launched the original.
12 tool calls, about 2 minutes.

## Its report (condensed, its words)

**The fault (CODE 4 $5C76).** The fault is in the idle routine at $5C64. `main` ($5F0A) calls it on a null event, and
a flag at −$D0(a5) makes it run once. It calls the library `sqrt` at CODE 4 $408E. That `sqrt` uses THINK C's
double-return convention: the caller passes a pointer to the result buffer at 8(a6), and the argument sits at
$C(a6).
- **The callee** compares the argument with 0. If it is negative, it sets errno 33 and clears 12 bytes at
  `*8(a6)`. Otherwise it calls $3052 (SANE `FSQRTX`, `_Pack4 #$0012`) and copies 12 bytes through `8(a6)`.
- **The caller** pushes the 12-byte 2.0 and then `jsr $408e(pc)` with no result pointer. It then reads
  `move.w d0,-$10(a6)` as an int and converts that int to extended.
- So `sqrt` takes the argument's first long, $40004000, as its result address and writes 12 bytes to unmapped
  memory, which kills Basilisk II. This is the missing `#include <math.h>` again: the compiler assumed `int sqrt()`.

The rest of the chain is sound: through single and back, ×100000 (the long at $5CF6), round to an integer, to a
long, then NumToString. It confirmed the double layout `[exp][exp copy][8-byte mantissa]` at $3064
(`move.w 2(a0),(a0)`).

**The patch** (one edit, 36 bytes, same length):

```json
{"code": 4, "offset": "0x5c76",
 "old": "42a72f3c800000002f3c400040004ebae4083d40fff0486efff0486efff23f3c200ea9eb",
 "new": "42a72f3c800000002f3c40004000486efff04ebae404588f4e714e714e714e714e714e71"}
```

| Bytes | Instruction | Why |
|---|---|---|
| `42a7 2f3c80000000 2f3c40004000` | the three argument pushes | the argument 2.0, unchanged |
| `486e fff0` | `pea -$10(a6)` | the missing result pointer; −$E then holds the SANE extended the next `_Pack4` reads |
| `4eba e404` | `jsr $408E` | the displacement recomputed for the new address |
| `588f` | `addq.l #4,a7` | drops the extra pointer, so the stack depth is what $5CE2/$5CEE expect |
| `4e71` ×6 | `nop` | over the old `move.w d0` and the int → extended conversion |

**The proof.** `MeinMac:Temp:LostSqrt patched agent2` showed "Wurzel aus 2 (x 100000):" **141421**, which is
√2 × 100000 rounded. The emulator stayed up.

**What cost time.** Very little. The disassembler starts $408E one word early, inside a zero constant, so the agent
read the raw words to find the `link`. `routines()` names nothing, so it found `main` through the event loop.

## Two runs, two different correct patches

Both runs found the same fault at the same place. They handled the stack differently:
- **Run 1** left the extra 4 bytes on the stack and changed the caller's cleanup (`lea $c(a7)` → `$10`).
- **Run 2** popped the pointer right after the call.

Both results show 141421. Both are recorded in `mac/legacy_poc/manifest.json`. The resources hash `ee03c93b…`
before both patches and differs after (`cbaa1ead…` for run 1, `dd53ce4f…` for run 2).
