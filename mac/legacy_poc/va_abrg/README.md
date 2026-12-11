# Visual Architect gets Apple Events (Weg 2, D-036)

Visual Architect 1.0 (Symantec C++ 7, creator `BobF`) has no `aete` and answers every object-model event with
-1708. `build_patch.py` writes a 68k code cave that gives it four events of its own, dispatched by the AE Manager
like any other:

| Event | Parameters | Reply |
|---|---|---|
| `ABrg/wins` | none | per visible window: title, WindowPtr, refCon |
| `ABrg/pans` | none | per TCL window: title, then per view (depth first): depth, class−A5, pane id, hEncl, vEncl, width, height |
| `ABrg/move` | `'----'` WindowPtr, `pane` id, `'dh  '`, `'dv  '` (all `long`) | none. -1728 if there is no such window or pane |
| `ABrg/size` | the same; `dh`/`dv` change the width and height | none. -1728 as above |

```
/usr/bin/python3 build_patch.py VA.bin [-d]     # -> patch.json (+ disassembly with -d)
mac_binary_patch(src=<Visual Architect>, dest=<a copy>, edits=<patch.json>)
```

`asm_lib.py` is the small assembler the builder uses: words, labels, and short and word branches.
Measurements and the reasoning behind each step: [docs/LEGACY_POC.md](../../../docs/LEGACY_POC.md),
section "Demonstrator 3".

`move` and `size` change the live panes, and VA saves the live panes. They do not mark the document as changed,
though: "Save" stays disabled until an ordinary edit is made.
