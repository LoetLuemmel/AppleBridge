# Visual Architect gets Apple Events (Weg 2, D-036)

Visual Architect 1.0 (Symantec C++ 7, creator `BobF`) has no `aete` and answers every object-model event with
-1708. `build_patch.py` writes a 68k code cave that gives it five events of its own, dispatched by the AE Manager
like any other:

| Event | Parameters | Reply |
|---|---|---|
| `ABrg/wins` | none | per visible window: title, WindowPtr, refCon |
| `ABrg/pans` | none | per TCL window: title, then per view (depth first): depth, class−A5, pane id, hEncl, vEncl, width, height |
| `ABrg/move` | `'----'` WindowPtr, `pane` id, `'dh  '`, `'dv  '` (all `long`) | none. -1728 if there is no such window or pane |
| `ABrg/size` | the same; `dh`/`dv` change the width and height | none. -1728 as above |
| `ABrg/save` | `'----'` WindowPtr of any of the document's windows | none. -1728 not a document window, -43 no file yet (never the Save As dialog), -10000 the save failed |
| `ABrg/text` | `'----'` WindowPtr, `pane` id (`long`), `text` (string, up to 255 characters) | none. -1728 no such window or pane, -1708 the pane has no text (neither a control nor a text pane) |

```
/usr/bin/python3 build_patch.py VA.bin [-d]     # -> patch.json (+ disassembly with -d)
mac_binary_patch(src=<Visual Architect>, dest=<a copy>, edits=<patch.json>)
```

`asm_lib.py` is the small assembler the builder uses: words, labels, and short and word branches.
Measurements and the reasoning behind each step: [docs/LEGACY_POC.md](../../../docs/LEGACY_POC.md),
section "Demonstrator 3".

`move` and `size` mark the window's view editor as changed, as a mouse edit does, so `save` writes them into the
file. VA's own Save menu item still stays disabled after them, because that follows the document's flag, not the
editor's.

`move` and `size` also adjust VA's own editor record of the pane (since v10). The inspector, the hit test and
later mouse drags therefore see the new place, so Apple Events and the mouse can take turns on one layout.

`bench_gui_vs_ae.py` runs one layout task 10× through the GUI and 10× by Apple Event. Result on mbp2013,
2026-12-11 (`bench_2026-12-11.json`): both 10/10 pixel-exact; GUI 7.6 s per run, Apple Events 0.77 s.
