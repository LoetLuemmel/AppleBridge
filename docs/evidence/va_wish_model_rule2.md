# VA wish route, second model trial: the rule (dated 2026-12-12, before any model call)

Written and committed before the first request to either model, so that what counts cannot move after the results are
in. Results go to [va_wish_model_run2.md](va_wish_model_run2.md); this file is not edited afterwards. A correction
would be a dated amendment below the line.

## Question

Does a larger, untrained model write the layout spec better than the trained 14B did? The first trial
([rule](va_wish_model_rule.md), [result](va_wish_model_run1.md)) gave `qwen14-s20b1` 0 of 6. This trial runs the same
six wishes, unchanged in every other respect, with two untrained models. The operator asked for it on 2026-12-12.
With n = 6 per model it is descriptive: the three models are set side by side, and no test decides between them.

## Fixed

- **Models**, both untrained, run one after the other in this order:
  1. **`qwen3-coder:30b`** (Qwen3-Coder-30B-A3B, MoE, Q4_K_M), the wish service's page model since 2026-11-19;
  2. **`qwen2.5-coder:32b`** (Qwen2.5-Coder-32B-Instruct, dense, Q4_K_M, the official GGUF from Qwen, sha256
     `4d64b316…d085`, imported on 2026-12-12 with the sampling defaults of the 30B's Modelfile).

  Both run on the Xavier's second Ollama (0.40.16, `127.0.0.1:11435`, reached through an ssh tunnel). Only one model is
  loaded at a time. Before each model is loaded, the page cache is dropped and nothing is resident in either Ollama.
  No other job runs on the Xavier.
- **Everything else as in the first rule.** The harness is `mac/legacy_poc/va_abrg/va_model.py` at the commit that
  carries this file, changed only so that it reads its endpoint and model from the environment, as it already does.
  Options are identical to run 1: `num_ctx` 8192, `num_predict` 3000, `temperature` 0.2, `use_mmap` false,
  `keep_alive` 24h. The system prompt and the three examples are unchanged. The same six T1 wishes (f01, f03, f04,
  f05, f06, f19) and the same window contract apply. The fixed test comes from `specs/v4`. There is one draw and one
  repair round after `invalid` or `compile`, and none after `fail`. An `error` is repeated once. The pipeline is
  `va_wish.run()` on guest mbp2013.
- **No harness change from the run 1 report's next steps** goes in (ids with `_`, clamping, JSON re-ask, Toolbox
  facts, title anchor). Each of those would be a variable of its own.

## Counted

- **Primary, per model:** wishes with verdict `pass` after at most one repair round, out of 6.
- **Reported alongside:** `pass` in round 1; the verdict distribution per round; per wish the spec, its problems or
  compile errors, and what the screen showed; time per model call.
- The table in the report puts both models next to `qwen14-s20b1` from run 1. That run was on the same day, with the
  same harness and the same guest.

## Not decided here

Whether this route goes into the Mission 2 pipeline, and whether the 32B replaces the 30B anywhere. Either needs a rule
of its own.
