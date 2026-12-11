# Visual Architect by Apple Event: live demo on mbp2013 (2026-12-11)

Visual Architect 1.0 (THINK/Symantec C++ 7, no source code) was driven only through the Apple Events patched into
it (copy `VA ABrg 20`, D-036, events in `mac/legacy_poc/va_abrg/README.md`). Every step ran on a fresh copy of the
SayHello project (`VABench ƒ` / `VADemo ƒ`), and both copies were deleted afterwards. The dead-man switch
(`HANGKILL=60`) was armed throughout and never fired.

## Part 1: benchmark, GUI agent against Apple Events

`mac/legacy_poc/va_abrg/bench_gui_vs_ae.py` runs one layout task: move the button by +40/+20, the text by 0/+30,
make the button 20 px wider, save. Each run is checked pixel-exactly against `pans`, and every second run goes back
to the start. The GUI path drives the pane inspector with the virtual mouse and the keyboard, as a careful GUI agent
would. The AE path uses `move`, `size` and `save`. Raw data: `bench.json`.

| Method | Runs | Correct | Median | Mean | Min | Max | Misses |
|---|---|---|---|---|---|---|---|
| GUI (inspector, mouse + keys) | 10 | 10 | 7.43 s | 7.36 s | 6.93 s | 7.58 s | 0 |
| Apple Events | 10 | 10 | 0.72 s | 0.72 s | 0.66 s | 0.77 s | 0 |

The Apple Events are **about 10× faster**, and both paths were exact every time.

| | |
|---|---|
| `00_bench_start_and_end.png` | start position, and also the end of each round (the runs go there and back) |
| `01_bench_gui_forward.png` | after one forward run on the GUI path |
| `02_bench_ae_forward.png` | after one forward run with Apple Events: the same result |

## Part 2: from layout to code

The view was emptied with `cmnd 23` (Select All) and `cmnd 21` (Clear), and the dialog was built by `crea`. Times
are per step, measured on the host and including the waits for the inline editor.

| Step | Event | Time | Answer |
|---|---|---|---|
| Select All, Clear | `cmnd 23`, `cmnd 21` | 0.28 s, 0.12 s | `0`, `1` (v20: Clear left an undo task) |
| Static Text "Name:" | `crea 2` + `mac_type` + Enter | 3.59 s | `"Stat16"` |
| Edit Text | `crea 3` + Enter ×2 | 5.06 s | `"Edit17"` |
| Check Box "Remember me" | `crea 6` + `mac_type` + Enter | 3.82 s | `"Chek18"` |
| Button "OK" | `crea 4` + `mac_type` + Enter | 3.40 s | `"Butn19"` |
| Edit text content | `text` name `Edit17` = "Your name" | 0.30 s | ok |
| Align Top (Name: + edit field) | `selc` + `selc add`, `cmnd 362` | 0.22 s + 0.17 s | `1` |
| Align Left (Name:, check box, button) | `selc` + 2× `selc add`, `cmnd 360` | 0.38 s + 0.10 s | `1` |
| Bold, 12 pt on "Name:" | `selc`, `cmnd 31`, `cmnd -(121<<16\|3)` | 0.23 + 0.17 + 0.15 s | `1`, `1` |
| Widen the edit field | `size` `Edit17` dh +40 | 0.31 s | ok |
| Save | `save` | 0.44 s | ok |
| Generate All | `cmnd 303` + one click on the TPM alert + choosing the macro file | VA answered again 2.7 s after the macro file was chosen | 6 files rewritten |

`03_dialog_built_by_crea.png` shows the dialog after `crea`. `04_aligned_bold_size.png` shows it after aligning, Bold,
the size change and the wider field.

### `nams` after step 2 (identifier, class, h, v, width, height, selected, text)

```
{"Stat16", "-24692", "28", "20", "47", "31", "0", "Name:",
 "Edit17", "-39874", "108", "20", "104", "17", "0", "Your name",
 "Chek18", "-41402", "28", "64", "112", "16", "0", "Remember me",
 "Butn19", "-41550", "28", "104", "59", "20", "0", "OK"}
```

(-24692 CStaticText, -39874 CDialogText, -41402 CCheckBox, -41550 CButton: class offsets from A5.)

### Generate All

`05_generate_tpm_check.png`: VA's check ("The wrong THINK Project Manager file is currently open…") yields, and one
`mac_pointer` click on OK (567,254) answered it. Because `VA ABrg 20` had never generated before, VA then asked for
the macro file. That Standard File dialog was answered by keyboard: the folder name typed in one `mac_type` (typed
character by character, the type-ahead started over), Return, `GenerateTCLApp`, Return.
`06_after_generate_all.png` shows the screen afterwards. Rewritten in `Source:`: `x_CMain.cp`, `x_CMain.h`,
`MainItems.h`, `x_CApp.cp`, `x_CApp.h`, `main.cp`, `AppCommands.h`.

`MainItems.h`:
```cpp
	kMain_Stat16 = 1,
	kMain_Stat16ID = 1L,
	kMain_Edit17 = 2,
	kMain_Edit17ID = 2L,
	kMain_Chek18 = 3,
	kMain_Chek18ID = 536870915L,
	kMain_Butn19 = 4,
	kMain_Butn19ID = 4L,
```

`x_CMain.h`:
```cpp
										// Pointers to panes in window
	CStaticText	*fMain_Stat16;
	CDialogText	*fMain_Edit17;
	CCheckBox	*fMain_Chek18;
	CButton	*fMain_Butn19;
```

`x_CMain.cp`:
```cpp
  fMain_Stat16 = (CStaticText*) itsWindow->FindViewByID(kMain_Stat16ID);
  ASSERT(member(fMain_Stat16, CStaticText));

  fMain_Edit17 = (CDialogText*) itsWindow->FindViewByID(kMain_Edit17ID);
  ASSERT(member(fMain_Edit17, CDialogText));

  fMain_Chek18 = (CCheckBox*) itsWindow->FindViewByID(kMain_Chek18ID);
  ASSERT(member(fMain_Chek18, CCheckBox));

  fMain_Butn19 = (CButton*) itsWindow->FindViewByID(kMain_Butn19ID);
  ASSERT(member(fMain_Butn19, CButton));
```

The check box ID 536870915 is 0x20000003: pane 3 with bit 29 set. VA writes it that way, and the cause was not investigated.

## What happened along the way

- **The static text also opens the inline editor** (the README says so; an earlier version of the demo script did not
  wait for it). The first attempt typed the edit field's title into the static text, and `crea 3` was refused with
  −1708 because the editor was still the gopher. The script now waits after `crea` and presses Enter until `nams`
  answers again.
- **The edit text needed two Enters, and its typed title was lost.** Its content was then set with `text`. Recorded
  in `mac/legacy_poc/va_abrg/README.md`.
- **Known traps avoided:** no polygon, `save` before 303, no Undo after Style/Font, the TPM alert answered by click.
- **Tidy-up:** VA and THINK Project Manager were quit (nothing left unsaved), and both demo copies were deleted.
