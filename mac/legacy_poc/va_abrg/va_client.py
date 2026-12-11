"""A small client for Visual Architect's patched-in Apple Events (VA ABrg 19+), with the recipes measured on mbp2013.

    from va_client import VA
    va = VA.front()                       # the front editor window ('wins' -> first window after "Tools")
    b = va.crea(4, 30, 104, "OK")         # a titled pane without typing: see crea()
    va.align(360, ["Stat16", b])          # Align Left
    va.cmnd(31)                           # -> 1 (left an undo task) / 0
    va.panes()                            # nams as dicts
    va.make()                             # THINK Project Manager: compile, {"compiled": bool, "errors": [...]}

Run with APPLEBRIDGE_CTRL_PORT (and APPLEBRIDGE_GUEST_SSH for a remote guest) set, as for the other host tools.
What still needs a human-shaped gesture (Generate All's alerts, Build Application) is in README.md, not here."""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
from mcp import tools as T  # noqa: E402

FIELDS = ("name", "class", "h", "v", "width", "height", "selected", "text")


class VAError(RuntimeError):
    def __init__(self, event, status, error):
        super().__init__(f"{event}: {status} {error}")
        self.event, self.status = event, status


def parse_nams(value):
    """nams' reply (a flat list of strings, 8 per pane) -> list of dicts with ints where VA sends numbers."""
    out = []
    for i in range(0, len(value) - len(FIELDS) + 1, len(FIELDS)):
        rec = dict(zip(FIELDS, value[i:i + len(FIELDS)]))
        for k in ("class", "h", "v", "width", "height"):
            rec[k] = int(rec[k])
        rec["selected"] = bool(int(rec["selected"]))
        out.append(rec)
    return out


def quote(s):
    return '"' + s.replace('"', '\\"') + '"'


class VA:
    def __init__(self, window):
        self.window = window

    @staticmethod
    def ae(event, params=None, wait=15):
        r = T.mac_send_apple_event(target_creator="BobF", event_class="ABrg", event_id=event,   # parameters, even an
                                   parameters=params or "'----':null()", wait_seconds=wait)  # empty one: reply_value
        if not r.get("success"):
            raise VAError(event, r.get("status"), r.get("error"))
        return r.get("reply_value")

    @classmethod
    def front(cls):
        w = cls.ae("wins")
        first = [x for x in w if isinstance(x, str) and x != "Tools"][0]   # "Tools" is a floating palette
        return cls(int(w[w.index(first) + 1]))

    def editor_open(self):
        """VA's inline title editor is the gopher while it is open: nams answers -1708 then."""
        try:
            self.ae("nams", wait=5)
            return False
        except VAError as e:
            if e.status == -1708:
                return True
            raise

    def close_editor(self, tries=3):
        for _ in range(tries):
            if not self.editor_open():
                return
            T.mac_key(key="enter")
            time.sleep(0.6)
        raise RuntimeError("VA's title editor did not close")

    def panes(self):
        return parse_nams(self.ae("nams") or [])

    def pane(self, name):
        return next((p for p in self.panes() if p["name"] == name), None)

    def select(self, *names, add=False):
        for i, n in enumerate(names or ("",)):
            extra = ", 'add ':long(1)" if (add or i) and n else ""
            self.ae("selc", f"'----':{quote(n)}{extra}")

    def cmnd(self, number, force=False):
        """-> 1 if the command left a new undo task, 0 if not (v20). Undo after a 0 raises -1708 unless force."""
        extra = ", forc:long(1)" if force else ""
        r = self.ae("cmnd", f"'----':long({number}){extra}")
        return int(r) if r is not None else None

    def align(self, command, names):
        self.select(*names)
        return self.cmnd(command)

    def text(self, name, value):
        self.ae("text", f"'----':long({self.window}), name:{quote(name)}, text:{quote(value)}")

    def move(self, name, dh, dv):
        self.ae("move", f"'----':long({self.window}), name:{quote(name)}, 'dh  ':long({dh}), 'dv  ':long({dv})")

    def size(self, name, dw, dh):
        self.ae("size", f"'----':long({self.window}), name:{quote(name)}, 'dh  ':long({dw}), 'dv  ':long({dh})")

    def fit(self, name):
        """Let VA size a titled pane to its title: Enter opens the title editor on the selected pane, Enter closes it,
        and closing resizes the pane as VA does after typing (measured 2026-12-11; an edit text keeps its size)."""
        self.select(name)
        T.mac_key(key="enter")
        time.sleep(0.6)
        self.close_editor()

    def crea(self, tool, h, v, title=None):
        """A new pane with tool 2..20 at (h, v) -> its identifier. With a title, no typing is involved: the editor
        that tools 2, 4, 5, 6 open is closed with Enter (verified by nams), the title is set with 'text', and fit()
        sizes the pane. An edit text (3) opens no editor (Enter would OPEN one on the selected pane, which is why
        typing after crea 3 went nowhere); its content is set with 'text' and it keeps its size."""
        name = self.ae("crea", f"'----':long({tool}), 'h   ':long({h}), 'v   ':long({v})")
        time.sleep(0.5)
        self.close_editor()
        if title is not None:
            self.text(name, title)
            if tool != 3:
                self.fit(name)
        return name

    def save(self):
        self.ae("save", f"'----':long({self.window})")

    @staticmethod
    def make(wait=300):
        """THINK Project Manager's build of its front project, reading the disk (CFLG 4): the verdict is in the
        reply's own parameters CMPD and CERR (daemon 0.8d84+)."""
        r = T.mac_send_apple_event(target_creator="KAHL", event_class="KAHL", event_id="MAKE",
                                   parameters="'----':obj{want:type(PDOC), form:indx, seld:1, from:null()}, "
                                              "CNFM:false, CFLG:long(4)", wait_seconds=wait)
        if not r.get("success"):
            raise VAError("KAHL/MAKE", r.get("status"), r.get("error"))
        params = r.get("reply_params") or {}
        return {"compiled": bool(params.get("CMPD")), "errors": params.get("CERR") or []}

    def generate_all(self):
        """save, then Generate All (cmnd 303). Hands-free only if THINK Project Manager has the project open and has
        built it once in this state (make()): otherwise VA shows "The wrong THINK Project Manager file is currently
        open..." and then asks for the macro file, both modal (measured 2026-12-11: after one make() on a fresh copy,
        303 answered 0 in under 3 s and rewrote x_CMain.cp, x_CMain.h, MainItems.h, x_CApp.*, main.cp, AppCommands.h)."""
        self.save()
        return self.cmnd(303)


# THINK Project Manager's Project menu on a 1024x768 guest (measured 2026-12-11, mbp2013): title at h 197,
# "Build Application..." at v 187. Its Standard File dialog opens in the project folder with the last name.
TPM_PROJECT_MENU = (197, 187)


def build_application(folder, name, size_r="size.r", wait=120):
    """Build Application in THINK Project Manager (not in its aete; KAHL/RUN started nothing) -> the new file's
    listing. folder is the project folder ("Vol:...:Proj ƒ:"). The old application is deleted first: the Replace
    alert starves the daemon. TPM must be the front process (launch_app it). If size_r exists in the folder, it is
    Rez'ed into the new application (the project's SIZE is 600K; the TCL app needs more)."""
    T.mpw_execute(command=f'Delete -y "{folder}{name}"')
    T.mac_pointer(actions=[{"menu": list(TPM_PROJECT_MENU)}], wait=True)
    time.sleep(2.5)
    T.mac_key(key="return")
    t0 = time.time()
    while time.time() - t0 < wait:
        time.sleep(3)
        files = T.mac_list_files(path=folder).get("files", [])
        app = [f for f in files if f["name"] == name and f["type"] == "APPL" and int(f["size"]) > 0]
        if app:
            break
    else:
        raise RuntimeError("Build Application produced no application")
    time.sleep(3)
    if any(f["name"] == size_r for f in files):
        T.mpw_execute(command=f'Rez -a "{folder}{size_r}" -o "{folder}{name}"')
    return [f for f in T.mac_list_files(path=folder).get("files", []) if f["name"] == name][0]
