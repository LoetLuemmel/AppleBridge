# VA wish route, third model trial: qwen3-coder:30b with the Pascal-string helpers (2026-12-12, mbp2013)

Rule: [va_wish_model_rule3.md](va_wish_model_rule3.md), committed before the first call (`5cd3232`). The only
change from [run 2](va_wish_model_run2.md) is the template's `Cat`/`CatC`/`CatNum`, the prompt paragraph that
teaches them, and the two examples that use them. Every round is in [va_wish_model_run3/](va_wish_model_run3/).
Screenshots are not tracked.

## Result

**Primary: 2 of 6 pass** after at most one repair round, **both in round 1** (run 2: 1 of 6, none in round 1).

| Wish | Run 2 (no helpers) | **Run 3 (helpers)** | What stopped it in run 3 |
|---|---|---|---|
| f01 Einmaleins | invalid → invalid | invalid → invalid | the result pane has an empty title; round 1 also ran out of the window |
| f03 ggT | fail | **pass** | "ggT: 12", "ggT: 13" |
| f04 Binärzahl | invalid → **pass** | invalid → invalid | the result pane has an empty title (`"title": ""`), and the repair is byte-identical |
| f05 Kreisfläche | compile → fail | compile → compile | `Cat(output, "\rFlaeche: ")`: a C string without `\p` (`char *` to `const unsigned char *`), byte-identical repair |
| f06 Summe bis N | fail | **pass** | "Summe 1 bis N = 55", "… = 5050" |
| f19 Rückwärts | invalid → invalid | invalid → invalid | a static with an empty title and a one-pane `align`, byte-identical repair |

Model time per call: 36–87 s, median 56 s, every reply well under `num_predict` (459–784 tokens).

## What it says

- **The helpers did what they were for.** Every handler that builds a text uses `Cat`/`CatC`/`CatNum`, and none
  builds one by hand any more. `BlockMove` remains only in f03, where it splits the input correctly. Both wishes that
  failed on a hand-built Pascal string in run 2 (f03, f06) now pass in round 1.
- **f04 is lost to a different fault**, a format one. With n = 6 a pass can move between wishes. The fault classes,
  though, have changed completely: none of the four programs that did not pass behaves wrongly. **Three fail the
  validator on a result pane with an empty title**, and one passes a C string to `Cat`.
- **These four are mechanical.** The harness can take all of them: a static without a title gets a placeholder,
  `align` groups with one pane are dropped, and `Cat` can be given a C-string twin or the literal fixed. Before run 3
  the remaining faults were behaviour; now they are format.
- **The repair round still repairs nothing.** 3 of 4 repair replies were byte-identical to round 1, and the fourth
  (f01) kept the same fault.

## Next, if the route goes on

1. **The harness fills an empty static title** (for example with "-") and drops one-pane `align` groups, and the
   validator reports what it changed rather than refusing. With those two changes, f01, f04 and f19 in this run
   would have reached the compiler.
2. **A repair in a fresh conversation**, or none: four trials now show the extended conversation repeating itself.
3. The same six wishes again under a rule of their own, then a larger, frozen wish set if the figure holds.
