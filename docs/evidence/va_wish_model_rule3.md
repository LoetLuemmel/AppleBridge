# VA wish route, third model trial: the rule (dated 2026-12-12, before any model call)

Written and committed before the first request to the model, so that what counts cannot move after the results are
in. Results go to [va_wish_model_run3.md](va_wish_model_run3.md); this file is not edited afterwards. A correction
would be a dated amendment below the line.

## Question

Do the Pascal-string helpers in the template lift the untrained 30B? In run 2 ([rule](va_wish_model_rule2.md),
[result](va_wish_model_run2.md)) `qwen3-coder:30b` passed 1 of 6. The operator asked for this rerun on 2026-12-12.
With n = 6 it is descriptive, and run 2 is the only reference.

## What changed since run 2, and nothing else

1. **The template** (commit `dbb63c4`): every `CMain.cp` carries `Cat`, `CatC` and `CatNum`.
2. **The prompt**: the Pascal-string paragraph teaches the helpers and forbids the three faults seen. The line on
   `NumToString`/`StringToNum` adds "(both return nothing)".
3. **The examples**: greeter and counter build their texts with the helpers.
4. **The pipeline**: `va_wish.find_origin` falls back to the window title (commit `15657f4`). In run 2 the 30B had no `error`,
   so this fallback can change none of its verdicts.

## Fixed (as in run 2)

- **Model:** `qwen3-coder:30b` on the Xavier's second Ollama (0.40.16, `127.0.0.1:11435`, through an ssh tunnel).
  Nothing else is resident, and the page cache is dropped before loading. No other job runs on the Xavier.
- **Options:** `num_ctx` 8192, `num_predict` 3000, `temperature` 0.2, `use_mmap` false, `keep_alive` 24h.
- **Wishes, contract and tests:** the six T1 wishes (f01, f03, f04, f05, f06, f19), the same window contract, and the
  fixed tests from `specs/v4`.
- **Rounds:** one draw, plus one repair round after `invalid` or `compile`, and none after `fail`. An `error` is
  repeated once.
- **Pipeline:** `va_wish.run()` at the commit that carries this file, on guest mbp2013.
- **Harness:** `va_model.py` at that commit, run unchanged.

## Counted

- **Primary:** wishes with verdict `pass` after at most one repair round, out of 6.
- **Reported alongside:**
  - `pass` in round 1, and the verdict distribution per round;
  - per wish, the spec, its problems or compile errors, and what the screen showed;
  - whether the handlers use the helpers, and whether any Pascal string is still built by hand.
- Set side by side with run 2's 30B, wish by wish.

## Not decided here

Whether this route is resumed, and in which configuration. That is the operator's decision.
