# VA wish route, second model trial: two untrained models (2026-12-12, mbp2013)

Rule: [va_wish_model_rule2.md](va_wish_model_rule2.md), committed before the first call (`78324c2`). The harness,
prompt, options, wishes, contract and tests are those of [run 1](va_wish_model_run1.md). Every round (request, reply,
spec, verdict) and the system prompt: [va_wish_model_run2/](va_wish_model_run2/). Screenshots are not tracked
(`*.png` is ignored); what they show is described below.

## Result

| | `qwen14-s20b1` (run 1, trained) | **`qwen3-coder:30b`** (untrained, MoE) | **`qwen2.5-coder:32b`** (untrained, dense) |
|---|---|---|---|
| **Pass after ≤ 1 repair (primary)** | 0 / 6 | **1 / 6** | **1 / 6** |
| Pass in round 1 | 0 | 0 | 1 |
| Model time per call, median | 89 s | 53 s | 231 s |
| Writing speed | – | ≈ 28 tok/s | 3.9 tok/s |

The pass is the same wish for both, **f04 Binärzahl**. With n = 6 the two untrained models cannot be told apart, and
neither can either one from the trained 14B.

### Per wish (the verdict of each round)

| Wish | s20b1 (run 1) | 30B | 32B |
|---|---|---|---|
| f01 Einmaleins | invalid → fail | invalid → invalid | compile → compile |
| f03 ggT | compile → compile | fail | error |
| f04 Binärzahl | invalid → invalid | invalid → **pass** | **pass** |
| f05 Kreisfläche | invalid → invalid | compile → fail | fail |
| f06 Summe bis N | compile → compile | fail | fail |
| f19 Rückwärts | invalid → error | invalid → invalid | error |

### What stopped each program

**qwen3-coder:30b**
- f01: round 1 ran into a loop (`line[171] = ' '; line[172] = ' '; …`) until `num_predict` 3000. Round 2 had a static
  text with no title.
- f03: the program ran. "84 36" gave "ggT: 12", but "91 65" gave "ggT: 65". It cuts the input by writing `'\0'`
  into a Pascal string, so the length byte is never changed.
- f04: round 1 had a static with no title. The repair passed both tests (1101, 11111111).
- f05: round 1 called `pow`, which has no prototype. The repair compiled but showed "Umfang: 000.26": the digits are
  emitted in reverse, and the scale is wrong.
- f06: shows "Summe 1 bis N =<006HD/F$0". `BlockMove("\pSumme 1 bis N = ", output, 17)` overwrites the number that
  `NumToString` had just written.
- f19: a static with no title and an `align` group with one pane. **Round 2 was byte-identical to round 1.**

**qwen2.5-coder:32b**
- f01: `cannot implicitly convert from char * to unsigned char *`. **Round 2 was byte-identical to round 1.**
- f03, f19: `error`, the window was not found, twice each (the rule's repeat). The start screenshot shows a correct
  window: an edit field, an OK button and "ggT: -". The pipeline anchors on a pane title. "OK" has two characters,
  which Vision does not read, and the static was read neither as "ggT: -" nor as "-". See *Pipeline finding*.
- f04: passed in round 1.
- f05: shows "Umfang:06.080, Flaeche: 031.01". `NumToString` writes into the middle of a Pascal string, which
  overwrites the running string's length.
- f06: shows "Summe 1 bis N = 00", the same `BlockMove` over the number as the 30B.

## What it says

- **Size buys correctness of form, not of behaviour.** In its last rounds the trained 14B lost two wishes to the spec
  format, two to a Toolbox fact (`StringToNum` returns nothing), one to behaviour and one to the window anchor. Neither untrained model made that Toolbox mistake. The 30B's
  last rounds compiled 4 of the 4 specs that reached the compiler, the 32B's 5 of 6. The programs then fail on
  **behaviour**, and mostly on the same thing in all three models: **building a Pascal string**. A `"\p…"` literal
  copied with its length byte, `NumToString` writing over the string it is meant to extend, `'\0'` taken as a length.
  That is one Toolbox idiom, and the route asks for it in nearly every handler.
- **The repair round does not repair.** Across the three models, a repair turn returned **byte-identical** text three
  times (s20b1 f04, 30B f19, 32B f01), although the prompt grew by 500 to 900 tokens of feedback. In all, 1 of the
  11 repair rounds led to a pass.
- **The 30B is the practical choice of the two.** It has the same result as the 32B at about a quarter of the time per
  call and seven times the writing speed. The 32B's 3.9 tok/s means four to six minutes per call on the Xavier.

## Pipeline finding, and an exploratory recheck (not counted)

Two of the 32B's six programs came back as `error` with their window drawn correctly. Run 1's f19 had the same cause.
The fix is the window's own title bar, "AppleBridge Demo 1". In 8 of 8 program starts from runs 1 and 2 it was read
at confidence 1.0, and the origin found from a button or static lay at (−262, +7) from the centre of its box, within
±3 pixels. `va_wish.find_origin` now uses it as the **last** resort, after button and static titles, so no verdict
that used to find its window changes (pinned in `tests/test_va_wish.py`).

The three stored `error` specs were run again with that fix, with the same specs and no model call. **This is
exploratory and changes no count above:**

| Spec | Verdict with the title anchor | Screen |
|---|---|---|
| 32B f03 ggT | `fail` | "ggT: 5" for 84 36, "ggT: 1" for 91 65 |
| 32B f19 Rückwärts | **`pass`** | "dnoM", "24 dnoM", "entoR" (3 of 3) |
| s20b1 f19 Rückwärts (run 1, round 2) | `fail` | "Mond 42", then "Mond 42Rotne": appended, not reversed |

Read with the fixed pipeline, the 32B would have 2 of 6, the 30B stays at 1 of 6, and s20b1 at 0 of 6. Each figure is
still within what n = 6 cannot separate.

## Next, if the route is resumed

1. **The Pascal-string idiom in the prompt**, or better, as two helpers in the user-class template (`Cat(Str255,
   ConstStr255Param)` and `CatNum(Str255, long)`, which Claude's own specs in run 1 used). Then the handler never
   builds a string by hand. That idiom is the fault in 4 of the 6 programs of the untrained models that ran and showed a wrong result.
2. **The mechanical spec faults in the harness**: a static with no title gets one, `align` groups with one pane are
   dropped, and an unparsable JSON reply is asked again with the parser's position.
3. **A repair that is not ignored**: a fresh conversation with the faulty spec and the finding, rather than the same
   conversation extended. Today's byte-identical repeats suggest the model treats its own earlier answer as settled.
4. Then the same six wishes with the 30B, under a rule of its own.
