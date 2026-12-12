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
| `ABrg/cmnd` | `'----'` a TCL command number (`long`): Clear 21, Duplicate 320, Undo/Redo 16, Select All 23, Bring To Front 327, Align 360–369, Place 590–597, Fit 570–576 … (the numbers follow `#` in VA's `MENU` items); optional `'forc'` (long) for an Undo the guard would refuse | `'----'` 1 if it left a new undo task, 0 if not (v20). Undo right after a 0: −1708 + `'errs'`. Goes where the menu sends it (`gGopher`), with VA's own Undo. -1708 no gopher. A command that opens a modal dialog runs it inside the event |
| `ABrg/selc` | `'----'` a pane's identifier (string); `""` deselects all; `'add '` (`long`, not 0) keeps the others selected | none. That visible pane alone (with `add `: as well) is selected in the front editor. -1728 no visible pane of that name |
| `ABrg/crea` | `'----'` tool number (`long`), `'h   '`, `'v   '` (`long`, window coordinates) | the new pane's identifier, e.g. `"Edit13"`. -1708 not the view editor in front, or a tool outside 2–20 |
| `ABrg/nams` | none | per visible pane of the front view editor: identifier, class−A5, h, v, width, height, selected (0/1), text (a control's title or a text pane's text, else `""`). -1708 not the view editor in front |

**Tools for `crea`** (the tool palette, by number): 2 static text, 3 edit text, 4 button, 5 radio button, 6 check
box, 7 popup menu, 8 icon, 9 picture, 10 scroll bar, 11 icon button, 12 picture button, 13 table, 14 subview,
15 panorama, 16/19 line, 17/20 rectangle, 18 round rectangle. A static text, button, radio button or check box opens
VA's inline title editor: type the title (`mac_type`) and press Enter (`mac_key enter`); until then the editor is
the gopher and `nams`/`crea` answer -1708. An edit text (3) opens **no** editor: it is only selected, typed
characters go nowhere, and Enter on a selected pane *opens* the editor (Enter again closes it, keeping its text).
**Titles need no typing:**
1. Close the editor with Enter until `nams` answers again.
2. Set the title with `text`.
3. Select the pane and press Enter twice; closing the editor makes VA size the pane to its title (an edit text keeps
   its size).

This was exact 12/12 on mbp2013 (2026-12-11). `va_client.py` does it: `VA.crea(tool, h, v, title)`. **Tool 21, the polygon, is refused**: its drawing loop polls the mouse
without yielding while VA is in front, so the bridge starves, and neither a double-click nor a click on the start
point ended it (2026-12-11); only a restart of the guest did.

**Command numbers for `cmnd`**, from VA's `MENU` resources and tested on mbp2013 (2026-12-11). Each command was
checked against a framebuffer hash and `nams`, before it ran, after it ran and after Undo:

| Family | Numbers | Tested by AE |
|---|---|---|
| File | New 2, Open 3, Close 4, Save 5, Save As 6, Revert 7, Page Setup 8, Print 9, Quit 1, Preferences 301, Set Generate File 306 | Close 4 closes the front window (an inspector, for example). The rest open dialogs; `save` covers Save |
| Edit | Undo/Redo 16, Cut 18, Copy 19, Paste 20, Clear 21, Duplicate 320, Select All 23, New Item 344 | Cut, Clear, Duplicate and Select All act and are undone |
| Edit, dialogs | Application 335, Balloon Help 322, Classes 343, Commands 350, Menu Bar 351, Menus 352 | open their editors |
| View | View Info 349, New View 354, Open View 345, Delete View 347, Set Default Command 334, Try Out 348 | not tested (dialogs or a mode switch) |
| Pane | Pane Info 326, ScrollPane Info 336, Color 321, Bring To Front 327, Send To Back 328, Set Button Group 600, Identifier 331 | 326 opens the inspector window, which does not block, and `cmnd` 4 closes it. For 331 see below. 327/328 make no visible change without overlapping panes |
| Style | Plain 30, Bold 31, Italic 32, Underline 33, Outline 34, Shadow 35, Condensed 36, Extended 37 | 31–37 act and are undone |
| Font, Size | `#-1` items: −(menu<<16 \| item), Font menu 120, Size menu 121 (item 1 = 9 pt … 8 = 48 pt) | Size −(121<<16\|5) and Font −(120<<16\|2) act. The pane resizes to fit the text, and **Undo restores the font but not the size**, which has to be put back with `size` |
| Align | Left 360, Right 361, Top 362, Bottom 363, L-R Center 364, T-B Center 365, Baselines 366, With Grid 367, Center in View 368/369 | act on several panes (`selc` + `add `) and are undone |
| Options | Honor Grid 400, Lazy Select 402, Show Item Numbers 403, Show Position 404, Show Button Groups 405 | toggles: send twice. 403 and 405 are visible |
| Generate | Generate 300, Generate All 303, Bring Up To Date 304, Run 305 | see below |

**Place (590–597) and Fit (570–576) do nothing.** Their menus (125, 126) are attached to no menu of the menu bar
(MBAR 1 lists 1, 2, 3, 5, 17, 14, 401, 6, 18, and the only submenus are 127, 120, 121, 122 and 124), and every
number answers 0 without changing anything. Pattern (500–544), penMode (550–557) and the other `#` numbers above
2000 belong to popup menus inside dialogs, not to commands.

**Undo after a command that did nothing undoes the command before it.** A test that sends Undo blindly unravels
the layout step by step. Send Undo only when the command visibly changed something. A run that did this left VA
spinning at 101 % in front of the bridge, and the emulator had to be restarted. 405 on its own was harmless.

**Since v20 the bridge guards against this.** VA keeps its undo task in the document (class A5−43756, found up the
supervisor chain +$C from gGopher): +$28 is the task, +$2C the "undone" flag. `cmnd` now answers `'----'` = 1 when the
command left a new task there (or was Undo/Redo itself), and 0 when it changed nothing undoable. Undo (16) right after
a 0 is refused with −1708 and a reason in `'errs'`, as long as the document still holds the task the no-op saw.
`'forc'` (long, not 0) undoes anyway, and any later task (a menu command, `crea`) lifts the refusal. Measured on
mbp2013 (2026-12-11):
- Bold answers 1. Place 590 answers 0, and the Undo after it is refused while Bold stays.
- `forc` undoes Bold, and the next 16 redoes it.
- Show Button Groups 405 answers 0: it is a toggle, not a task, so the Undo after it is refused too.
- `crea` lifts the refusal, and Undo removes the new pane. Duplicate answers 1 and is undone.
- Style 30–37 and Align 360–369 each answered 1 and were undone.

**Style changes resize the pane as well, not only Font and Size,** and Undo restores the style but not always the
size: after Outline, Shadow, Condensed or Extended plus Undo, Stat9 kept a different width or height (e.g. 135×27
instead of 119×23). Align 360–369 is undone exactly. A client that needs the old geometry reads it with `nams`
before the command and puts it back with `size` after Undo.

**Identifier 331** opens a modal dialog that yields, so the bridge stays up. Type the new name one character at a
time (`mac_type` per character) and click OK with `mac_pointer`; Return closes the dialog without applying the
name. The new identifier lands in a per-pane info block (class name at +$00, identifier at +$20), **not** in the
editor record's +$1C. The info blocks are reached through a table: the object at A5−44198, its +$14 a handle of
12-byte entries {id, pane handle, info handle}, one per pane of the document. The info block is what VA saves; +$1C
is only rebuilt from it when the document is opened again. Since v19 every name lookup (`nams`, `selc`, `move`,
`size`, `text`) reads the info block first and falls back to +$1C for a pane without an entry or with an empty
identifier. A renamed pane therefore answers to its new name at once, and the old name answers −1728. `va_state.py`
reads the same table. Measured on mbp2013 (2026-12-11):
- Butn3 → OkButton by 331: `nams` lists OkButton; `selc`, `move` and `size` by OkButton act; by Butn3 they answer −1728.
- `save`, quit and reopen: +$1C now also says OkButton.
- Stat9 → Greeting while open: `nams` and `va_state.py` agree at once.

v19 also fixes a v12 bug in `selc`: the −1728 code was loaded between the test and its branch, so the load cleared
the Z flag, and an unknown name silently deselected everything and answered 0. It now answers −1728 and changes
nothing.

**Hands-free Generate All (2026-12-11):** with the project open in THINK Project Manager, compile it once with
`KAHL/MAKE` (`VA.make()`), then 303 answers 0 without the "wrong THINK Project Manager file" alert and without the
macro-file dialog. A fresh copy that TPM had not compiled showed both every time. Then `KAHL/MAKE` compiles
(`CMPD`/`CERR` in the reply). `KAHL/RUN` started nothing. *Build Application…* is reached through the Project menu
with `mac_pointer` (`build_application()` in `va_client.py`; delete the old application first, and `Rez -a size.r`
afterwards). The whole path, layout to a running program, is in `docs/demo/va_2026-12-11/README.md`.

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
