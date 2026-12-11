# Visual Architect gets Apple Events (Weg 2, D-036)

Visual Architect 1.0 (Symantec C++ 7, creator `BobF`) has no `aete` and answers every object-model event with
-1708. `build_patch.py` writes a 68k code cave that gives it ten events of its own, dispatched by the AE Manager
like any other:

| Event | Parameters | Reply |
|---|---|---|
| `ABrg/wins` | none | per visible window: title, WindowPtr, refCon |
| `ABrg/pans` | none | per TCL window: title, then per view (depth first): depth, class−A5, pane id, hEncl, vEncl, width, height |
| `ABrg/move` | `'----'` WindowPtr, the pane as `name` (its identifier, e.g. `"Stat9"`) or `pane` id, `'dh  '`, `'dv  '` (`long`) | none. -1728 if there is no such window or pane |
| `ABrg/size` | the same; `dh`/`dv` change the width and height | none. -1728 as above |
| `ABrg/save` | `'----'` WindowPtr of any of the document's windows | none. -1728 not a document window, -43 no file yet (never the Save As dialog), -10000 the save failed |
| `ABrg/text` | `'----'` WindowPtr, `name` or `pane`, `text` (string, up to 255 characters) | none. -1728 no such window or pane, -1708 the pane has no text (neither a control nor a text pane) |
| `ABrg/cmnd` | `'----'` a TCL command number (`long`): Clear 21, Duplicate 320, Undo/Redo 16, Select All 23, Bring To Front 327, Align 360–369, Place 590–597, Fit 570–576 … (the numbers follow `#` in VA's `MENU` items) | none. Goes where the menu sends it (`gGopher`), with VA's own Undo. -1708 no gopher. A command that opens a modal dialog runs it inside the event |
| `ABrg/selc` | `'----'` a pane's identifier (string); `""` deselects all; `'add '` (`long`, not 0) keeps the others selected | none. That visible pane alone (with `add `: as well) is selected in the front editor. -1728 no visible pane of that name |
| `ABrg/crea` | `'----'` tool number (`long`), `'h   '`, `'v   '` (`long`, window coordinates) | the new pane's identifier, e.g. `"Edit13"`. -1708 not the view editor in front, or a tool outside 2–20 |
| `ABrg/nams` | none | per visible pane of the front view editor: identifier, class−A5, h, v, width, height, selected (0/1), text (a control's title or a text pane's text, else `""`). -1708 not the view editor in front |

**Tools for `crea`** (the tool palette, by number): 2 static text, 3 edit text, 4 button, 5 radio button, 6 check
box, 7 popup menu, 8 icon, 9 picture, 10 scroll bar, 11 icon button, 12 picture button, 13 table, 14 subview,
15 panorama, 16/19 line, 17/20 rectangle, 18 round rectangle. A static text, button, radio button or check box opens
VA's inline title editor: type the title (`mac_type`) and press Enter (`mac_key enter`); until then the editor is
the gopher and `nams`/`crea` answer -1708. **Tool 21, the polygon, is refused**: its drawing loop polls the mouse
without yielding while VA is in front, so the bridge starves, and neither a double-click nor a click on the start
point ended it (2026-12-11); only a restart of the guest did.

**Generating code** is `cmnd` 303 (Generate All). Save first (`save`), or VA asks "Project must be saved" in an
alert that does not yield, and the bridge drops until someone presses Return on the emulator's host. With THINK
Project Manager running and the project open, VA still asks "The wrong THINK Project Manager file is currently
open…": that alert yields, so `mac_pointer` clicks its OK (567,254 on mbp2013). The first run asks for the macro
file (`Visual Architect Macro Files:GenerateTCLApp`); VA remembers it. `cmnd` 304 (Bring Up To Date) changed no file
here.

**Address panes by `name`.** The TCL id that `pane` takes is not a stable key: Duplicate copies it, and VA renumbers
the ids by load order when the file is reopened. The identifier (the inspector's *Identifier* field) is unique and
survives saving. `pane` still works for files whose ids are known.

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
