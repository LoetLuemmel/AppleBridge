# VA wish route, first model trial: the rule (dated 2026-12-12, before any model call)

Written and committed before the first request to the model, so that what counts cannot move after the results are
in. Results go to [va_wish_model_run1.md](va_wish_model_run1.md); this file is not edited afterwards. A correction
would be a dated amendment below the line.

## Question

Can the Mission 2 student write a layout spec, with TCL handlers that compile and behave, from the wish alone? The
route itself is measured (6/6 with specs written by Claude, [va_wish_run1.md](va_wish_run1.md)). This trial is a
feasibility probe of the **author**. With n = 6 it is descriptive and makes **no comparison** with the T1 route.

## Fixed

- **Model:** `qwen14-s20b1` (the operator's choice, 2026-12-12) on the Xavier's Ollama (`192.168.3.75:11434`).
  Options as `codegen.ollama_chat` sends them for a local model: `num_ctx` 8192, `num_predict` 3000, `temperature`
  0.2, `use_mmap` false, `keep_alive` 24h. One request at a time, and no other job on the Xavier while it runs.
- **Wishes:** the six of run 1: T1 f01, f03, f04, f05, f06 and f19. The model gets the T1 `wunsch`, `window_content`
  and `interaction` verbatim, plus the window contract below.
- **The contract** (the same for every wish, because the test drives the program by pane ids):
  - an edit field `field`, a button `ok` with the title `OK`, and a static text `result` that shows the answer;
  - a click on OK replaces Return;
  - the shown text follows `window_content`.

  Any further panes and all geometry, titles, members and handler code are the model's.
- **The test is not the model's.** It is the test from `mac/legacy_poc/va_abrg/specs/v4/<wish>.json`, unchanged
  since run 1, and it replaces whatever test the model writes. A spec that lacks `field`, `ok` or `result`
  fails validation as `invalid`.
- **Prompt:** the spec format, the TCL calls a handler may use (with `docs/VA_WISH.md` as the source), and the three
  V3 examples (`specs/greeter.json`, `counter.json`, `options.json`). None of them is a T1 wish. The prompt is
  stored with the results.
- **Rounds:** one draw (round 1). If the verdict is `invalid` or `compile`, **one** repair round (round 2): the
  same conversation plus the validator's problems, or the compile errors mapped to their handler
  (`va_code.map_errors`). There is no repair after `fail`, because a wrong answer gets no hint.
- **Pipeline:** `va_wish.run()` at commit `2714335` (main), guest mbp2013.

## Counted

- **Primary:** the number of wishes with verdict `pass` after at most one repair round, out of 6.
- **Reported alongside:**
  - `pass` in round 1;
  - the verdict distribution per round (`invalid`, `layout`, `compile`, `fail`, `pass`, `error`);
  - per wish, the spec the model wrote, its problems or compile errors, and what the screen showed.
- **`error`** (the pipeline's or the bridge's fault) is repeated once with the same model output. A second `error`
  is reported as `error` and counts as not passed.
- **JSON extraction:** the first ```` ```json ```` block of the reply, or else the first balanced `{...}`. A reply
  without a parsable object counts as `invalid`, with the parser's message as its problem.

## Not decided here

Whether this route goes into the Mission 2 pipeline. That needs a larger, frozen wish set and a rule of its own.

---

**Amendment 2026-12-12, after the run, wording only:** the pipeline line named the version by its pull request (#394).
It now names the same version by its commit, `2714335`, because the repository's doc check refuses progress wording
in this folder. Nothing that counts changed.
