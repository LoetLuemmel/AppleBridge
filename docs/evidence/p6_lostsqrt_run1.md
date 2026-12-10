# P6 evidence, run 1 — LostSqrt fixed from the binary alone (2026-12-10, mbp2013)

**Setup.** A fresh agent with no context got only `LostSqrt.bin` (the pinned fixture), the symptom ("launching it
kills the emulator"), the host tools (`code_map.py`, `m68k_disasm.py`, `rsrc_patch.py`) and the bridge functions. It
was told not to read the design doc, the decisions, the manifest, the tests, the fixture README or git history. It
never launched the original. 15 tool calls, about 2 minutes.

## Its report (condensed, its words)

**The fault (CODE 4 $5C76–$5C98).** The compute routine at CODE 4 $5C64 (run once from the main loop's null
event) calls `sqrt` as if it returned an `int` — the classic missing `#include <math.h>`. The callee at $408E is
THINK C's `sqrt`: it checks x < 0 (errno $21, EDOM), calls $3052 (FSQRTX, Pack4 $0012) and writes 12 bytes
through the pointer at `8(a6)`. So it expects a hidden pointer to a 12-byte long double result, then the 12-byte
argument. The caller pushes none:

```
5C76 42a7              clr.l -(a7)
5C78 2f3c 80000000     move.l #$80000000,-(a7)
5C7E 2f3c 40004000     move.l #$40004000,-(a7)   ; 2.0 as THINK 12-byte ext (exp duplicated)
5C84 4eba e408         jsr sqrt ($408E)          ; <- no result pointer pushed
5C88 3d40 fff0         move.w d0,-$10(a6)        ; treats d0 as an int result
5C8C..5C98             FI2X (Pack4 $200E) -$10 -> -$E
```

`sqrt` therefore uses the argument's first long, $40004000, as its result pointer and writes 12 bytes there:
unmapped, the bus access that kills Basilisk II. Even without the crash the value would be garbage (d0 read as a
16-bit int). The rest is right: ext → single → ext, FMULL by the long 100000 at $5CF6, FTINTX, FX2L, draw.

**The patch** (on a copy; original untouched):

```json
[{"code":4,"offset":"0x5c84","old":"4ebae4083d40fff0486efff0486efff23f3c200ea9eb",
  "new":"486efff04ebae404600c4e714e714e714e714e714e71"},
 {"code":4,"offset":"0x5cee","old":"4fef000c","new":"4fef0010"}]
```

- `486e fff0` `pea -$10(a6)`: the missing result pointer. sqrt writes 12 bytes to -$10..-$5; with the duplicated
  exponent, -$E(a6) holds a valid 10-byte SANE extended — exactly where the following FX2S already reads.
- `4eba e404`: the same `jsr $408E`, 4 bytes later (displacement $408E − $5C8A).
- `600c` `bra.s $5C9A`: skips the wrong `move.w d0` and the FI2X int → ext; `4e71` ×6 fill the dead bytes.
- `4fef 0010`: the caller's stack cleanup 12 → 16 bytes, since it now pushes 16.

**The proof.** The patched copy showed "Wurzel aus 2 (x 100000):" **141421** = √2 × 100000 = 141421.356, rounded
(the single-precision round trip does not change it).

**What cost time.** `code_map.routines()` lists ~190 unnamed entry points in CODE 4, nearly all THINK C ANSI and
console library; `main` was found by its `_InitGraf` sequence at $5F0A, not via the jump table. The disassembler
decodes inline data as instructions (the switch tables at $5EFC/$601E as line-F, the constant at $5CF6 as `ori.b`,
the run-in at $408C hiding sqrt's `link`). Nothing seriously misleading; no tool call failed.

## Record

`mac_binary_patch` wrote `MeinMac:Temp:LostSqrt patched agent1` and appended the record to
`mac/legacy_poc/manifest.json` (resources: `ee03c93b…` → `cbaa1ead…`). Found by the run, not by the patch tool:
the raw resource-fork hash of a file that has been on the guest differs from the fixture's in the fork header's
reserved bytes only, hence the content hash in `rsrc_patch.content_sha256`.
