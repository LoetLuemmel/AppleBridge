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

## Checking the result

The build is judged by THINK Project Manager's own reply to `KAHL/MAKE` (`CMPD`, `CERR`; daemon 0.8d84 or later),
not by a status. The behaviour is judged in the running program: the `test` steps click panes at the positions
`nams` reported plus the window's origin, and the window is read back as text. A spec passes when every `expect`
is found.

## Limits

- One window, five pane kinds. Menus beyond VA's defaults, popups, pictures and lists are out of scope here: each
  needs a resource the spec cannot yet describe.
- The template is a copy of the SayHello project on the guest; the pipeline never edits the original.
- The polygon tool (21) is refused by VA's own patch: its tracking loop starves the bridge
  (`mac/legacy_poc/va_abrg/README.md`).
