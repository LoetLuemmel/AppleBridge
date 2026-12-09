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
