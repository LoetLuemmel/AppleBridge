# Visual Architect as the wish pipeline's generator

The wish pipeline of Mission 2 has a model write a System 7 program. In the slot route the model fills the gaps of
a fixed QuickDraw scaffold, and its failures cluster in the *window paradigm*: the event loop, update events,
controls and their hit-testing. Visual Architect (VA) generates exactly that part, as THINK C++ code on the TCL,
and since D-036 it can be driven entirely by Apple Events (`mac/legacy_poc/va_abrg/README.md`). This document
describes a route in which the author writes only a **layout** and the **behaviour of a few handlers**, and
everything else comes from VA and from this pipeline. Decision: D-039.

## The route

```
wish ──author──▶ layout spec (JSON) ──va_spec.py──▶ valid?
                                        │
             va_layout.py (Apple Events to VA on a fresh project copy, checked with nams)
                                        │
             Generate All (cmnd 303): window, panes, pointers fMain_<VA id>, DoCommand
                                        │
             user class written from the spec: handlers, command wiring, id aliases
                                        │
             KAHL/MAKE (CMPD/CERR) ── error mapped back to the handler that caused it
                                        │
             Build Application, Rez SIZE, launch, click panes, read the window ──▶ verdict
```

## The layout spec

One window (the template project's `Main` view), at most twelve panes. Validated by
`mac/legacy_poc/va_abrg/va_spec.py`; examples in `mac/legacy_poc/va_abrg/specs/`.

| Field | Meaning |
|---|---|
| `name` | the application's name (1–31 letters, digits, spaces) |
| `wish` | the sentence the spec was written for (kept with the spec, not used to build) |
| `panes[]` | `id` (C identifier), `kind` (`static`, `edit`, `button`, `radio`, `check`), `title` (every kind but `edit`), `text` (`edit` only), `h`, `v` (window coordinates), optional `w`, `height` |
| `align[]` | `edge` (`left`, `right`, `top`, `bottom`) and two or more pane ids: VA's Align commands 360–363 |
| `members` | C++ declarations added to the user class (`long count;`) |
| `init` | C++ run once when the window exists |
| `handlers` | pane id → C++ body, run when that control is clicked; only `button`, `radio` and `check` send a click |
| `test[]` | the behavioural check: `{"click": id}`, `{"type": text}` (into the focused edit text), `{"expect": text}` (must appear in the window) |

Handler code names panes by their spec id: `fMain_field->GetTextString(name)`. VA names its pointers after its own
identifiers (`fMain_Edit17`), so the user class maps one to the other with a `#define` per pane. Renaming the panes
inside VA (command 331) would need the Identifier dialog typed character by character; the alias costs one line.

The validator refuses what would break the guest rather than the build: an endless loop, a `Button()` spin,
`WaitNextEvent` or `GetNextEvent` in a handler (the TCL event loop owns the queue and must keep yielding, or the
daemon starves), and `ExitToShell`. It also refuses a pane outside the window, a handler on a pane that sends no
click, unbalanced braces, and characters MacRoman cannot hold.

## Building the layout

`mac/legacy_poc/va_abrg/va_layout.py` copies the template project (SayHello) to a throwaway folder, opens it in THINK
Project Manager **first** and then in VA (the other order makes VA show "THINK Project Manager is not running", a
modal alert), opens the `Main` view with one double-click on VA's view list, clears it and builds the spec's panes
with `crea`, `text`, `move`, `size` and the Align commands. `crea` snaps to VA's grid (an edit text asked for at v 18
landed at 16), so every pane is moved to its exact position afterwards. `verify()` compares the result with `nams`:
class, text, position (for an aligned pane the group's common edge) and any size the spec gives.

Measured on mbp2013 on 2026-12-12: the three example specs came out exact, in 29–34 s each including the copy,
both launches and the clean-up. VA refuses `quit` with a `saveOptions` parameter (−1708); a plain `quit` after
`save` ends it.

## Where handler code goes

VA rewrites the `x_` files and `MainItems.h` on every Generate All; the user files (`CMain.cp`, `CMain.h`) are
written once and then left to the programmer. The pipeline therefore writes **only the user files**, in full, from
the spec:

- each control with a handler gets a command number of its own, from 2001 in pane order (`va_spec.commands`); VA's
  commands start at 512 and the TCL's lie below, so the ranges cannot meet;
- the user class sets that number as the control's click command once the window exists, overrides `DoCommand`,
  and passes every other number on to `x_CMain::DoCommand`;
- the handler bodies become one method each, so a compiler error's line number names the handler it came from.

VA's own command table (the Commands dialog, 350) is not used: it is a modal editor with no Apple Event path, and
the user class reaches the same result without it.

The generator is `mac/legacy_poc/va_abrg/va_code.py`. It reads the pointer block of the freshly generated
`x_CMain.h`, writes the user class, and keeps a line map from every generated line of a handler, of `init` and of
`members` back to that part of the spec. `map_errors` uses it to turn THINK Project Manager's `CERR` entries into
problems that name the part: on mbp2013 (2026-12-12) an undefined identifier placed in Counter's `reset` handler
came back as `handlers.reset`, `CMain.cp` line 76, "undefined identifier 'undefinedThing'". An error outside the
spec's code maps to no part, which marks it as the pipeline's fault rather than the author's.

The TCL calls a handler may rely on were checked against the TCL 2.0 headers on the guest: `CButton::SetClickCmd`
(a `CCheckBox` is a `CButton`), `CCheckBox::IsChecked`, `CDialogText::GetTextString` and
`CAbstractText::SetTextString`.

Every generated `CMain.cp` also carries three Pascal-string helpers, so a handler never builds a string by hand:
`Cat(s, t)` appends a Pascal string, `CatC(s, c)` one character, and `CatNum(s, n)` a `long` in decimal. `s[0] = 0`
empties `s`. They are file-level `static` functions on the line after `extern gApplication`, which was blank, so
no generated line moves. A spec that still declares its own `Cat`/`CatC`/`CatNum` as members keeps working, because
inside a method the member is found first. The reason is the model trials: in 4 of the 6 programs of the untrained
models that ran and showed a wrong result, the fault was building a Pascal string by hand
([evidence/va_wish_model_run2.md](evidence/va_wish_model_run2.md)). The model prompt (`va_model.SYSTEM`) and its
two string-building examples (greeter, counter) use the helpers.

Measured on mbp2013 (2026-12-12): the first `KAHL/MAKE` of a fresh copy takes about 32 s and makes the following
Generate All hands-free (answer 0); compiling the generated user class takes 32–41 s.

## Checking the result

The build is judged by THINK Project Manager's own reply to `KAHL/MAKE` (`CMPD`, `CERR`; daemon 0.8d84 or later),
not by a status. The behaviour is judged in the running program: the `test` steps click panes at the positions
`nams` reported plus the window's origin, and the screen is read back as text. A spec passes when every `expect`
is found.

`mac/legacy_poc/va_abrg/va_wish.py` runs the whole route for one spec and prints one verdict: `pass`, `fail` (a
test step not met), `compile`, `layout`, `invalid` (the spec), or `error` (the pipeline). After the second
`KAHL/MAKE` it quits VA, brings THINK Project Manager to the front for Build Application
(`va_client.build_application`, which also Rez'es the project's `size.r`), quits it, and starts the program.

- **Finding the window.** The bridge's window list is the daemon's own, so the program's window is found on
  screen. Vision OCR (`host/ocr/ocr_boxes.swift`, built on first use into `~/.applebridge/bin/`) reads the screen,
  and the centre of a button's title is the centre of that button's pane, so the window's content origin is that
  point minus the pane's centre in window coordinates; failing a button, a static text's left edge and first line
  do the same. When the full screen gives no unambiguous title, the corner where a new window opens is read again,
  enlarged ("OK" read "0K" and "Zahl:" at 0.3 on the full screen, "Zahl:" at 1.00 in the enlarged corner). An
  unread or ambiguous title gives no origin, never a guess.
- **Clicking.** A TCL control tracks the real pointer, so clicks go through the virtual mouse (`mac_pointer`): a
  check box on its box, anything else in its centre.
- **Reading.** The program's window is read as a crop of its own: small Chicago text reads far better that way
  ("Hello, World!" at confidence 1.00 in the crop, "fHello, worid!" on the full screen). The rest of the screen
  counts only where it changed since the program started, which is where an alert appears; the desktop's own labels
  never count (an expected "3" was once met by the disk icon "Apprentice 3"). A text passes at a confidence of 0.5
  or more. `{"key": "return"}` dismisses an alert.
- **Three characters at least.** Vision does not read a single character on its own, not in a tight crop and not
  at 10x: a counter's "3" and "0" were never read. The validator therefore refuses an `expect` shorter than three
  characters, and a spec shows a value with a label ("Count: 3").

- **Quitting.** The generated `CMain::Close` clears CDirector's `dirty` flag, because the window is a form and not
  a file. Without that, typing into an edit field marks the document dirty, and Quit asks "Save changes before
  quitting?". Nobody answers, so the program stays open, holds its folder busy, and the next run finds no copy to
  work in. In the first V4 run every run after a pass failed for that reason. `SetAskToSave(FALSE)` is *not* the
  cure: it means "save without asking", and an untitled document then opens Save As. Cmd-Q goes only to a program
  that was started, after it has been brought to the front.

The template's alert 128 shows `^0` only. The first Greeter spec passed three strings to `ParamText` and expected
"Hello, World!"; the run read "Hello," and answered `fail`, which was right: the spec, not the pipeline, was wrong.

The first measurement, six T1 wishes, is in [evidence/va_wish_run1.md](evidence/va_wish_run1.md). The first model trial (qwen14-s20b1 as the author, 0/6) is in [evidence/va_wish_model_run1.md](evidence/va_wish_model_run1.md), under the rule [evidence/va_wish_model_rule.md](evidence/va_wish_model_rule.md). The second trial, two untrained models (qwen3-coder:30b and qwen2.5-coder:32b), runs under [evidence/va_wish_model_rule2.md](evidence/va_wish_model_rule2.md); its result is in [evidence/va_wish_model_run2.md](evidence/va_wish_model_run2.md). The third, the 30B again with the template's Pascal-string helpers, runs under [evidence/va_wish_model_rule3.md](evidence/va_wish_model_rule3.md); its result is in [evidence/va_wish_model_run3.md](evidence/va_wish_model_run3.md).

## Limits

- One window, five pane kinds. Menus beyond VA's defaults, popups, pictures and lists are out of scope here: each
  needs a resource the spec cannot yet describe.
- The template is a copy of the SayHello project on the guest; the pipeline never edits the original.
- The polygon tool (21) is refused by VA's own patch: its tracking loop starves the bridge
  (`mac/legacy_poc/va_abrg/README.md`).
