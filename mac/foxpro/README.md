# AETE Viewer (FoxPro 2.5b for the Mac)

Browses the scripting landscape of a guest: all seven tables `host/tools/aete_dbf.py write`
produces. Menu AETE:

- *Programs and their terminology* - linked browses: program -> events, program -> classes -> properties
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

Design rule, measured: **FoxPro refuses Apple Events (-1708) while a program runs.** So the
app sets up its linked BROWSE windows (NOWAIT) and an AETE pad on `_MSYSMENU`, then RETURNS;
the menu calls back with `DO menuhit IN (gc_app)`. FoxPro stays scriptable while it is open.

Traps met while building it:
- `PUBLIC m.x` is a syntax error; declare `PUBLIC x`.
- An error handler must not depend on variables the program sets later: the first error
  then fails inside the handler, and a second run of that build crashed FoxPro silently.
- A source file FoxPro shows in its editor (it opens one at a program error) cannot be
  replaced by WRITEFILE; close the window (Cmd-W) first, and verify the upload succeeded.
