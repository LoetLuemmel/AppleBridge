# VA wish route, measurement run 1 (2026-12-12, mbp2013)

The question was whether a dialog-shaped wish, written as a layout spec (D-039, `docs/VA_WISH.md`), turns into a
running System 7 program, checked by its behaviour, without a human. The author of the specs is Claude, not the
Mission 2 model. This run measures the **route**, not a generator: what it costs, and where it breaks when the
spec is right.

## The wishes

Six of the twenty T1 wishes (`xavier-eval/runs_2026-10-04_vision/plans_t1`), chosen because each fits one window:
an input, a button, and a result. The specs are in `mac/legacy_poc/va_abrg/specs/v4/`.

| Spec | T1 | Wish (abridged) | Checked |
|---|---|---|---|
| `f01_einmaleins` | f01 | the times table for a number 1–10 | "= 63", "= 70" for 7; "= 27", "= 30" for 3 |
| `f03_ggt` | f03 | the greatest common divisor of two numbers | "ggT: 12" (84 36), "ggT: 13" (91 65) |
| `f04_binaer` | f04 | a decimal number in binary | "1101" (13), "11111111" (255) |
| `f05_kreis` | f05 | circumference and area to two decimals | "62.83", "314.16" (r 10); "31.42", "78.54" (r 5) |
| `f06_summe` | f06 | the sum 1..N | "= 55" (10), "= 5050" (100) |
| `f19_rueckwaerts` | f19 | a sentence reversed | "dnoM", "24 dnoM" (Mond 42); "entoR" (Rotne) |

The T1 tests were adapted in two ways, and these change what is compared:
- **Return became a click on OK.** T1 programs are typed-key windows; this route builds a dialog, so a test step
  clicks the field, types, and clicks OK.
- **An expectation has three characters or more.** Vision does not read a single character, so T1's "63" became
  "= 63". The value checked is the same.

Left out: f07 (clicks in window halves, not panes), f20 (it updates on every keystroke, and the spec has no
key handler), and the drawing and timer wishes (no pane shows them).

## Result

**Run 5, the counted run, on the code as merged:** **6/6 pass**, no human input, nothing left
running and no copy left on the guest after any run.

| Spec | Verdict | Layout | Code (2× `KAHL/MAKE`) | Build | Total |
|---|---|---|---|---|---|
| `f01_einmaleins` | pass | 31.9 s | 105.7 s | 125.8 s | 148.4 s |
| `f03_ggt` | pass | 32.6 s | 106.8 s | 128.7 s | 147.9 s |
| `f04_binaer` | pass | 31.3 s | 105.3 s | 125.6 s | 146.9 s |
| `f05_kreis` | pass | 34.5 s | 108.3 s | 128.5 s | 150.7 s |
| `f06_summe` | pass | 32.4 s | 105.6 s | 126.5 s | 146.2 s |
| `f19_rueckwaerts` | pass | 31.4 s | 105.0 s | 124.7 s | 146.5 s |

(The phase columns are cumulative times since the start.)

Each run takes about 2½ minutes: layout ≈ 31 s, code to a clean `KAHL/MAKE` ≈ 74 s, Build Application ≈ 20 s, and
the test ≈ 20–25 s. Not one spec needed a second compile. That says more about Claude writing TCL from a header
reading than about the route.

## How it got there: five runs, four pipeline defects

| Run | Pass | What failed, and the fix |
|---|---|---|
| 1 | 2/6 | After each pass the program stayed open. Typing had made its form "dirty", and Quit waited on "Save changes?". The open program held its folder busy, so the next run found no copy. Separately, f01's window was not found: "OK" read as "0K", and "Zahl:" read at 0.3. Fixes: Cmd-Q only to a started program; a second, enlarged read of the window corner. |
| 2 | 5/6 | f01 showed the right table, but Vision read "10 н 7 =70" at 0.3: spacing is arbitrary and confidence comes in 0.3/0.5/1.0. Fix: blanks do not count, and 0.3 is enough *inside the program's own window*. |
| 3 | 6/6 | All passed, but the quit was wrong. `SetAskToSave(FALSE)`, the first cure, means "save without asking", so an untitled form opened Save As. The next run's Return, meant for VA's alert, pressed Save; that also cost 45 s per run. Fix: `CMain::Close` clears `dirty`. |
| 4 | 3/6 | One control-server timeout on a screenshot: f03 errored after its first check passed, and f04/f05 failed in 3.9 s each while the bridge was out. Fix: a screenshot is retried. Nothing was wrong with the programs. |
| 5 | 6/6 | The code as merged. Every program quit without asking, and the layout time stayed at ~31 s from the first run to the last. |

Each defect was the pipeline's. No verdict blamed a correct program for a fault of its own, and the one real
`fail` in V3 (Greeter's alert shows `^0` only) was a wrong spec, reported as a `fail`.

## What this hands to Mission 2

- The route accepts a spec and returns `pass`/`fail`/`compile`/`layout`/`invalid`/`error`, plus the compile
  errors mapped to the handler that caused them (`va_code.map_errors`). That return is the interface a
  generator would be trained against.
- The open question is not the route but the author. Can the Mission 2 model write a valid spec, and TCL handlers
  that compile, from the wish alone? The spec language is small: five pane kinds, `members`, `init`, one handler
  per clickable pane, and a test.
- Costs to plan for: about 2½ minutes per attempt on one guest, which is roughly the T1 path's build-and-run time.
  The template copy is 11.5 MB, and `Duplicate` took 31 s once (09:30) where it usually takes ~5.
