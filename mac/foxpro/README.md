# AETE Viewer (FoxPro 2.5b for the Mac)

Browses the scripting landscape of a guest: all seven tables `host/tools/aete_dbf.py write`
produces. It opens in the **tabbed view**: one window, a row of push buttons as tabs (Programs,
Events, Classes, Properties, Object model, Vocabulary; the active one greyed) and one list box as
the page. Pick a program on the Programs tab (double-click, or just switch tabs), and the other
tabs follow it. Typing a letter jumps to the first program with it (the list box does that by
itself; the list is sorted without regard to case so it lands right). **Close**, Escape or 90 s
without input end the view - measured 92 s from start to FoxPro taking Apple Events again.

Menu AETE:

- *Tabbed view* - reopens the above
- *Four-pane view* - linked browses: program -> events, program -> classes -> properties
- *Object model of the selected program* - ELEMS and INHERITS as one list, class names from CODES
  ("Application contains Document, reached by indx name rang test"; "IP address inherits from
  address specification")
- *Who understands ...?*, *Shared vocabulary*, *Script doors (Do Script)*, *About the catalog*

Every procedure can also be called from outside while the viewer is open, e.g. by Do Script:
`SELECT progs`, `LOCATE FOR prog_id = 2305`, `DO objmodel IN "…:AETE Viewer.app"`.

Built on dev2019 on 2026-12-09 entirely through Apple Events (`misc/dosc`, Do Script):

    COMPILE "MeinMac:Microsoft FoxPro:aeteview.prg"
    BUILD PROJECT "MeinMac:Microsoft FoxPro:aeteview.pjx" FROM "MeinMac:Microsoft FoxPro:aeteview.prg"
    BUILD APP "MeinMac:Microsoft FoxPro:AETE Viewer.app" FROM "MeinMac:Microsoft FoxPro:aeteview.pjx"

The source is UTF-8/LF here; convert with `host/encoding_convert.py to-mac` and send it as
type `F+PR`, creator `FOXX`. The `.app` needs FoxPro itself (it is not a standalone program);
double-click it, or `DO "…:AETE Viewer.app"`. It looks for the tables in its own folder.

Design rule, measured: **FoxPro refuses Apple Events (-1708) while a program runs.** The
four-pane view therefore sets up its BROWSE windows (NOWAIT) and an AETE pad on `_MSYSMENU`,
then RETURNS; the menu calls back with `DO menuhit IN (gc_app)`. The tabbed view needs a READ
for its buttons and so holds FoxPro while it is open - hence the Close button and the idle timeout.

Traps met while building it:
- `PUBLIC m.x` is a syntax error; declare `PUBLIC x`.
- An error handler must not depend on variables the program sets later: the first error
  then fails inside the handler. (FoxPro disappeared twice during this work; at least one of
  the two was the operator quitting it, so no crash is claimed.)
- **Do not name an array `aT`**: `AT()` is a string function and FoxPro accepts brackets for a
  call, so `aT[i, 1]` became `AT(i, 1)` - error 11 on every row of a 524-row loop, which held
  FoxPro for minutes. The error handler now stops the program after 20 errors.
- **A BROWSE page inside a READ ends the READ at once** (`WONTOP()` was the browse) and leaves
  dead buttons; the tab pages are list boxes, which are READ-native.
- **A BROWSE ... NOWAIT evaluates its WHEN clause later, at command level**, where the app's own
  functions are not found ("File 'pickprog.prg' does not exist").
- **The close box does not end a READ CYCLE**: the window goes, the READ stays, and FoxPro
  refuses every Apple Event; Escape, a terminating button (`@*HT`) or TIMEOUT end it.
- A source file FoxPro shows in its editor (it opens one at a program error) cannot be
  replaced by WRITEFILE; close the window (Cmd-W) first, and verify the upload succeeded.

## The catalog into FileMaker (`fm_merge.prg`)

Hands the event catalog from FoxPro to FileMaker Pro 3.0, where it becomes a database of its own
(`MeinMac:FileMaker 3.0:AETE Katalog`, 5,781 events of 321 programs, dev2019, 2026-12-10). Steps:

1. FoxPro, by Do Script - the join, programs with a dictionary only:

       SELECT p.name AS program, p.type AS ptype, p.creator, e.suitename, e.event, e.code, e.direct,
         e.reply, e.named FROM progs p, events e WHERE p.prog_id = e.prog_id AND p.kind = "aete"
         ORDER BY 1, 5 INTO TABLE "MeinMac:Microsoft FoxPro:AETEDEMO.DBF"

2. `COMPILE` then `DO "MeinMac:Microsoft FoxPro:fm_merge.prg"` - writes `AETE.mer` into the
   FileMaker folder. FoxPro must be the FRONT program: in the background it barely runs.
3. `SetFile -t TEXT -c FMP3` on `AETE.mer`; in FileMaker Cmd-O, Format **Serienbrief** (real mouse:
   the popup is a tracking loop), open, name the converted file. Then everything else is Apple
   Events (`mac_ae_call` count/get/whose/create/set/sort/delete).

Why a merge file, measured:
- FileMaker 3 (German) has **no dBASE import** - the Format popup offers Tab, Komma, SYLK, DIF, WKS,
  BASIC, Serienbrief and DAM. An odoc'd file it does not know is always read as text: garbage.
- The merge separator of the German version is **`;`**; with `,` every line lands in ONE field.
- The field-name line must be **unquoted**, or the names come out as `_"Programm"`.
- No Apple Event of FileMaker 3 creates a database or defines a field, so step 3 needs the mouse.
- FoxPro runs the **cached** compiled program after the .prg changed: `COMPILE` first.
- `count` with a `whose` clause returns ALL records in FileMaker 3; get the filtered list instead.
