"""The user class of a VA project, written from a layout spec (V2, D-039).

VA's Generate All writes x_CMain.h/.cp with one pointer per pane, named after VA's identifier
(`CButton *fMain_Butn12;`). This module writes the two user files VA leaves alone, CMain.h and CMain.cp:

  - one method per handler, `Do_<id>()`, with the spec's body;
  - `DoCommand` dispatching the spec's command numbers (va_spec.commands) and passing every other one on;
  - `MakeNewContents` setting each handled control's click command, then running the spec's `init`;
  - one `#define fMain_<id> fMain_<VA identifier>` per pane, so the handler code names panes by spec id;
  - three Pascal-string helpers, Cat (append a Pascal string), CatC (append a character) and CatNum (append a
    number), so a handler never builds a string by hand.

`linemap` records which generated lines belong to which part of the spec, and `map_errors` turns THINK Project
Manager's CERR entries ({file, line, message}) into problems that name that part.

TCL calls the handlers may use, checked against the TCL 2.0 headers on mbp2013 (2026-12-12): CButton::SetClickCmd,
CCheckBox::IsChecked (CCheckBox is a CButton), CDialogText::GetTextString, CAbstractText::SetTextString.
stdlib only.
"""
import re

import va_spec as S

POINTER = re.compile(r"^\s*(C[A-Za-z0-9_]+)\s*\*\s*fMain_([A-Za-z0-9_]+)\s*;", re.M)

INCLUDES = ["CMain.h", "MainItems.h"]
SYS_INCLUDES = ["CApplication.h", "CWindow.h", "CButton.h", "CCheckBox.h", "CDialogText.h", "CStaticText.h"]


# Pascal-string helpers every handler may call (2026-12-12, after model run 2): in 4 of the 6 programs of the untrained
# models that ran and showed a wrong result, the fault was building a Pascal string by hand (a "\\p..." literal
# BlockMoved with its length byte, NumToString writing over the running string, '\\0' taken as a length). Claude's
# specs in run 1 carried the same three functions as members. File-level and static, so a spec that still declares
# its own Cat/CatC/CatNum as members keeps working (the member is found first inside a method). One line, in the
# blank line after `extern gApplication`, so no generated line moves (the line map and the recorded evidence).
PSTRING_HELPERS = (
    "/* Pascal-string helpers (template): */ "
    "static void Cat(Str255 d, const unsigned char *s) { short i; for (i = 1; i <= s[0] && d[0] < 255; i++) d[++d[0]] = s[i]; } "
    "static void CatC(Str255 d, char c) { if (d[0] < 255) d[++d[0]] = c; } "
    "static void CatNum(Str255 d, long n) { Str255 t; NumToString(n, t); Cat(d, t); }")


def parse_pointers(x_cmain_h):
    """x_CMain.h's text -> {VA identifier: TCL class}."""
    return {name: cls for cls, name in POINTER.findall(x_cmain_h)}


def _indent(body, tabs=1):
    return "\n".join(("\t" * tabs + line) if line.strip() else "" for line in body.strip("\n").split("\n"))


class _Writer:
    def __init__(self):
        self.lines, self.map = [], []

    def add(self, text, part=None):
        for line in text.split("\n"):
            self.lines.append(line)
            if part:
                self.map.append((len(self.lines), part))

    def text(self):
        return "\n".join(self.lines) + "\n"


def generate(spec, names, pointers):
    """-> (CMain.h text, CMain.cp text, linemap). linemap: {"CMain.h": {line: part}, "CMain.cp": {...}}, a part
    being "handlers.<id>", "members" or "init". Raises ValueError when a pane has no pointer in x_CMain.h."""
    cmds = S.commands(spec)
    missing = [pid for pid, n in names.items() if n not in pointers]
    if missing:
        raise ValueError(f"no pointer in x_CMain.h for {missing} ({sorted(pointers)})")

    h = _Writer()
    h.add("/* CMain.h - written from the layout spec \"%s\" by va_code.py (D-039). */\n" % spec["name"])
    h.add("#pragma once\n\n#include \"x_CMain.h\"\n")
    h.add("class CMain : public x_CMain\n{\npublic:\n\tTCL_DECLARE_CLASS\n")
    h.add("\tvoid\tICMain(void);")
    h.add("\tvirtual\tvoid\tMakeNewContents(void);")
    h.add("\tvirtual\tvoid\tContentsToWindow(void);")
    h.add("\tvirtual\tvoid\tWindowToContents(void);")
    # Close on the same line, so the lines below (and the members' line map) do not move.
    h.add("\tvirtual\tvoid\tDoCommand(long theCommand);\tvirtual\tBoolean\tClose(Boolean quitting);\n")
    h.add("protected:")
    for pid in cmds:
        h.add(f"\tvoid\tDo_{pid}(void);")
    if spec.get("members", "").strip():
        h.add(_indent(spec["members"]), "members")
    h.add("};\n\n#define CMainFType 'TEXT'")

    c = _Writer()
    c.add("/* CMain.cp - written from the layout spec \"%s\" by va_code.py (D-039).\n" % spec["name"])
    if spec.get("wish"):
        c.add("   Wish: %s\n" % spec["wish"].replace("*/", "* /"))
    c.add("*/\n")
    for inc in INCLUDES:
        c.add(f'#include "{inc}"')
    for inc in SYS_INCLUDES:
        c.add(f"#include <{inc}>")
    c.add("\nextern\tCApplication\t*gApplication;\n" + PSTRING_HELPERS)
    c.add("\t/* the panes by their spec ids */")
    for pane in spec["panes"]:
        c.add(f"#define fMain_{pane['id']}\tfMain_{names[pane['id']]}")
    c.add("")
    for pid, n in cmds.items():
        c.add(f"#define cmd_{pid}\t{n}L")
    c.add("\nTCL_DEFINE_CLASS_M1(CMain, x_CMain);\n")
    c.add("void CMain::ICMain()\n{\n\tIx_CMain();\n}\n")
    c.add("void CMain::MakeNewContents()\n{")
    for pid in cmds:
        c.add(f"\tfMain_{pid}->SetClickCmd(cmd_{pid});")
    if spec.get("init", "").strip():
        c.add("\t{", "init")
        c.add(_indent(spec["init"], 2), "init")
        c.add("\t}", "init")
    c.add("}\n")
    c.add("void CMain::ContentsToWindow()\n{\n}\n")
    c.add("void CMain::WindowToContents()\n{\n}\n")
    c.add("void CMain::DoCommand(long theCommand)\n{\n\tswitch (theCommand)\n\t{")
    for pid in cmds:
        c.add(f"\t\tcase cmd_{pid}:\n\t\t\tDo_{pid}();\n\t\t\tbreak;")
    c.add("\t\tdefault:\n\t\t\tx_CMain::DoCommand(theCommand);\n\t}\n}\n")
    for pid in cmds:
        c.add(f"void CMain::Do_{pid}()\n{{", f"handlers.{pid}")
        c.add(_indent(spec["handlers"][pid]), f"handlers.{pid}")
        c.add("}\n", f"handlers.{pid}")
    # The window is a form, not a file. Typing into an edit field sets CDirector's dirty flag, and Quit then asked
    # "Save changes?"; nobody answered, so the program stayed open and held its folder busy (V4, mbp2013,
    # 2026-12-12). SetAskToSave(FALSE) is no cure: it means "save without asking" and opens Save As for an untitled
    # document. Last in the file, so no line above moves.
    c.add("Boolean CMain::Close(Boolean quitting)\n{\n\tdirty = FALSE;\t/* a form: nothing to save */\n"
          "\treturn x_CMain::Close(quitting);\n}")
    return h.text(), c.text(), {"CMain.h": dict(h.map), "CMain.cp": dict(c.map)}


def map_errors(errors, linemap):
    """CERR entries -> [{"part", "file", "line", "message"}]; part is None for an error outside the spec's code
    (then the pipeline, not the author, is at fault)."""
    out = []
    for e in errors or []:
        f = str(e.get("file", "")).split(":")[-1]
        line = e.get("line")
        part = linemap.get(f, {}).get(line) if isinstance(line, int) else None
        out.append({"part": part, "file": f, "line": line, "message": e.get("message", "")})
    return out
