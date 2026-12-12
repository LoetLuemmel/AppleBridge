# VA wish route, first model trial: qwen14-s20b1 (2026-12-12, mbp2013)

Rule: [va_wish_model_rule.md](va_wish_model_rule.md), committed before the first call (`93c1ac8`). Harness:
`mac/legacy_poc/va_abrg/va_model.py`. The six T1 wish texts, verbatim: `specs/v4/t1_wishes.json`. Every round (request, reply, spec, verdict) and the system prompt: [va_wish_model_run1/](va_wish_model_run1/). Screenshots are not tracked (`*.png` is ignored); what they show is described below.

## Result

**Primary: 0 of 6 pass** after at most one repair round. **Round 1: 0 of 6.**

| Wish | Round 1 | Round 2 | What stopped it |
|---|---|---|---|
| f01 Einmaleins | `invalid` | `fail` | Round 1: the result pane ends outside the window (v 90 + height 140 > 200). Round 2 compiled and ran, but the window showed "□1 □x □=" and "7": the handler copies Pascal literals with their length byte (`BlockMove("\px ", …)`) and overwrites each line with the next. |
| f03 ggT | `compile` | `compile` | `StringToNum(s, &n) == noErr`: `StringToNum` returns nothing ("voids have no value", `handlers.ok`). The repair removed the second error (`';' expected`) and kept this one. |
| f04 Binärzahl | `invalid` | `invalid` | The reply is not JSON: `"\0"` inside a JSON string, the C habit of a terminating zero (`BlockMove("\p-\0", msg, 2)`). The same error at the same character in both rounds. |
| f05 Kreisfläche | `invalid` | `invalid` | Pane ids with an underscore (`label_radius`, then `radius_label`), against "letters and digits" in the prompt and in the validator's answer. |
| f06 Summe bis N | `compile` | `compile` | As f03: `StringToNum(...) == noErr`, in both rounds. |
| f19 Rückwärts | `invalid` | `error` | Round 1: a static text with an empty title. Round 2 compiled, and its handler reads correct. But the window was not found twice (the rule's repeat). The screenshot shows the OK button without its face, only its bottom edge, and the result pane is blank (" "). No title of three or more characters could anchor the window. |

**By kind of fault** (the last round of each wish):
- the model's knowledge of the Toolbox: 2 (`StringToNum` has no result);
- the spec format: 2 (a JSON escape, ids with an underscore);
- the program's behaviour: 1 (Pascal strings built wrong);
- unresolved: 1 (f19: the pipeline found no window, and the button was not drawn as laid out).

**The repair round repaired nothing.** In 4 of 5 the reported problem came back unchanged, word for word in f04.
The one change (f01 → a valid geometry) led to a program that ran and showed the wrong text.

The model took 57–182 s per call (the first call loaded the model). The prompt was 2,325 tokens, well inside
`num_ctx` 8192; no reply hit `num_predict`. Each build that ran took about 2 minutes.

## What it says

- The route did its job. Every verdict names the place: the validator's sentence, the handler a compile error
  belongs to (`handlers.ok`, line 63/67), and a screenshot of what ran. Nothing failed silently.
- The student is not yet an author for this route. Its faults lie *before* the window: TCL/Toolbox facts
  (`StringToNum`), C habits in a JSON string (`\0`), and the spec's own rules (ids, geometry, empty titles). These
  are the fault classes Mission 2 knows from the T1 route (facts, not reasoning; see the revised training strategy).
  The trained s20b1 has never seen TCL or this format.
- Feeding errors back alone does not help. The repair turn repeated its error in 4 of 5 cases at temperature 0.2.

## Pipeline finding

f19's window: the contract makes the button's title "OK", two characters, which Vision does not read reliably. A
model that leaves its result pane blank leaves no anchor at all. The window's title bar ("AppleBridge Demo 1", read
at confidence 1.00 on every screenshot) would anchor every program regardless of what the author writes. The OK
button drawn without its face is not explained: the spec puts it at (180, 60) under an edit field at (20, 20), and
VA's `nams` agreed with the positions.

## Next, each under a rule of its own

1. **The harness takes the mechanical faults:** allow `_` in ids (the `#define` alias would carry it), refuse a
   pane outside the window by clamping its height, and ask again on unparsable JSON with the parser's position.
2. **Facts in the prompt, or the lookup:** `StringToNum` returns nothing; a Pascal literal's first byte is its
   length. Or the `mac_toolbox_lookup` answer for every Toolbox call the reply uses, as the T1 route's reference
   check does.
3. **Anchor on the window title** in `va_wish.find_origin`.
4. Then the same six wishes again, with s20b1 and the untrained `qwen14-base` side by side.
