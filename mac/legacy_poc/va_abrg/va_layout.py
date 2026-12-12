"""Build a layout spec's window in Visual Architect on a fresh project copy, and check it with nams (V1, D-039).

    from va_layout import Project
    with Project("VAW1") as p:              # copy of SayHello ƒ, TPM + VA open on it, the Main view in front
        names = p.apply(spec)                 # {spec id: VA identifier}
        problems = p.verify(spec, names)      # [] when the window is what the spec says

Or from the shell: va_layout.py spec.json [--keep]   (APPLEBRIDGE_CTRL_PORT selects the guest, e.g. 9011)

The order matters and was measured on mbp2013 (2026-12-12): THINK Project Manager must have the project open BEFORE
VA opens its document, or VA shows "THINK Project Manager is not running" (modal; Return dismisses it). VA opens the
document's view list at the top left; a double-click on its first row ("Main") opens the view editor. On the way
out VA is quit before its folder is deleted: a quit sent to VA with unsaved changes in the background waits until
it comes to the front (README.md).
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import va_client as V  # noqa: E402
import va_code as C    # noqa: E402
import va_spec as S    # noqa: E402

T = V.T

DEV = "MeinMac:Development:Symantec C++ for Macintosh:"
TEMPLATE = DEV + "SayHello ƒ"
VA_APP = DEV + "VA ABrg 20"
TPM_APP = DEV + "THINK Project Manager"
PROJECT_FILE = "SayHello.π"
VA_DOC = "Visual Architect.rsrc"
VIEW_LIST_FIRST_ROW = (22, 51)      # the "Main" row of VA's view list window, at its default place

# nams reports the pane's class as its offset from A5 (README.md, 2026-12-11).
CLASS = {"static": -24692, "edit": -39874, "check": -41402, "button": -41550}


def _wait(cond, timeout=20, step=0.7):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = cond()
        if r:
            return r
        time.sleep(step)
    return None


def _windows():
    try:
        w = V.VA.ae("wins", wait=5)
    except V.VAError:
        return []
    return [x for x in w if isinstance(x, str)]


class Project:
    """A throwaway copy of the template project, open in TPM and in VA, its Main view in front."""

    def __init__(self, name, keep=False):
        self.folder = f"{DEV}{name} ƒ:"
        self.keep = keep
        self.va = None

    # -- lifecycle ---------------------------------------------------------------------------------------------
    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def open(self):
        T.mpw_execute(command=f'Delete -y "{self.folder[:-1]}"', timeout=60)
        T.mpw_execute(command=f'Duplicate -y "{TEMPLATE}" "{self.folder[:-1]}"', timeout=180)
        files = {f["name"] for f in T.mac_list_files(path=self.folder).get("files", [])}
        if PROJECT_FILE not in files or VA_DOC not in files:
            raise RuntimeError(f"the copy is incomplete: {sorted(files)}")
        r = T.launch_app(path=TPM_APP, document=self.folder + PROJECT_FILE, settle_seconds=6)
        if not r.get("success"):
            raise RuntimeError(f"THINK Project Manager did not open the project: {r}")
        r = T.launch_app(path=VA_APP, document=self.folder + VA_DOC, settle_seconds=6)
        if not r.get("success"):
            raise RuntimeError(f"Visual Architect did not open its document: {r}")
        # VA's "THINK Project Manager is not running" alert comes up on most opens (TPM is still loading the
        # project); behind it VA lists no windows. Six seconds, not twenty, before Return (measured 2026-12-12).
        if VA_DOC not in (_wait(lambda: VA_DOC in _windows() and _windows(), timeout=6) or []):
            T.mac_key(key="return")          # an alert in front of the document (TPM check): dismiss, look again
            if not _wait(lambda: VA_DOC in _windows()):
                raise RuntimeError(f"VA shows no view list; windows: {_windows()}")
        if "Main" not in _windows():
            T.mac_pointer(actions=[{"click": list(VIEW_LIST_FIRST_ROW), "count": 2}], wait=True)
            if not _wait(lambda: "Main" in _windows()):
                raise RuntimeError(f"the Main view did not open; windows: {_windows()}")
        self.va = V.VA.front()
        return self

    def close(self):
        for creator in ("BobF", "KAHL"):
            # a plain quit: VA refuses one with a saveOptions parameter (-1708, 2026-12-12); apply() has saved
            T.mac_send_apple_event(target_creator=creator, event_class="aevt", event_id="quit", wait_seconds=20)
        time.sleep(3)
        if not self.keep:
            T.mpw_execute(command=f'Delete -y "{self.folder[:-1]}"', timeout=60)

    # -- the layout --------------------------------------------------------------------------------------------
    def clear(self):
        if self.va.panes():
            self.va.cmnd(23)                 # Select All
            self.va.cmnd(21)                 # Clear
        left = self.va.panes()
        if left:
            raise RuntimeError(f"the view is not empty after Clear: {[p['name'] for p in left]}")

    def apply(self, spec):
        """Build spec's panes in the empty view -> {spec id: VA identifier}. Refuses an invalid spec."""
        problems = S.validate(spec)
        if problems:
            raise ValueError("invalid spec: " + "; ".join(problems))
        self.clear()
        names = {}
        for pane in spec["panes"]:
            kind = pane["kind"]
            title = pane.get("title") if kind != "edit" else pane.get("text", "")
            name = self.va.crea(S.KINDS[kind], pane["h"], pane["v"], title)
            names[pane["id"]] = name
            cur = self.va.pane(name)
            # crea snaps to VA's grid (an edit text asked for at v 18 landed at 16, 2026-12-12): move it exactly
            if (cur["h"], cur["v"]) != (pane["h"], pane["v"]):
                self.va.move(name, pane["h"] - cur["h"], pane["v"] - cur["v"])
            want_w, want_h = pane.get("w"), pane.get("height")
            if want_w or want_h:
                cur = self.va.pane(name)
                dw = (want_w - cur["width"]) if want_w else 0
                dh = (want_h - cur["height"]) if want_h else 0
                if dw or dh:
                    self.va.size(name, dw, dh)
        for a in spec.get("align", []) or []:
            self.va.align(S.ALIGN[a["edge"]], [names[i] for i in a["panes"]])
        self.va.select("")
        self.va.save()
        return names

    def verify(self, spec, names):
        return verify(spec, names, self.va.panes())

    # -- code (V2) ---------------------------------------------------------------------------------------------
    def read_text(self, rel):
        local = os.path.join(os.environ.get("TMPDIR", "/tmp"), "va_" + rel.replace(":", "_"))
        r = T.mac_get_file(mac_path=self.folder + rel, host_path=local, format="data")
        if not r.get("success"):
            raise RuntimeError(f"cannot read {rel}: {r.get('error')}")
        with open(local, "rb") as f:
            return f.read().decode("mac_roman").replace("\r", "\n")

    def generate(self):
        """make() once (on a fresh copy it takes the two prompts out of Generate All, README.md), then Generate
        All -> x_CMain.h's pointers {VA identifier: class}."""
        t0 = time.time()
        first = self.va.make()
        if not first["compiled"]:
            raise RuntimeError(f"the template does not compile: {first['errors'][:3]}")
        r = self.va.generate_all()
        h = self.read_text("Source:x_CMain.h")
        return C.parse_pointers(h), {"make_s": round(time.time() - t0, 1), "generate": r}

    def write_user_class(self, spec, names, pointers):
        h, cp, linemap = C.generate(spec, names, pointers)
        for rel, text in (("Source:CMain.h", h), ("Source:CMain.cp", cp)):
            r = T.mac_write_file(path=self.folder + rel, content=text, type="TEXT", creator="KAHL")
            if not r.get("success"):
                raise RuntimeError(f"cannot write {rel}: {r.get('error')}")
        return linemap

    def compile(self, linemap):
        """KAHL/MAKE on the project as it is on disk -> {"compiled", "errors" (mapped to the spec), "seconds"}."""
        t0 = time.time()
        r = self.va.make()
        return {"compiled": r["compiled"], "errors": C.map_errors(r["errors"], linemap),
                "seconds": round(time.time() - t0, 1)}


def verify(spec, names, panes):
    """Compare nams' panes with the spec -> list of problems. Positions are checked as written unless the pane takes
    part in an alignment, where the aligned edge must be equal across the group instead."""
    by = {p["name"]: p for p in panes}
    problems = []
    if len(panes) != len(spec["panes"]):
        problems.append(f"{len(panes)} panes in the view, {len(spec['panes'])} in the spec")
    aligned = {}
    for a in spec.get("align", []) or []:
        for i in a["panes"]:
            aligned.setdefault(i, set()).add(a["edge"])
    for pane in spec["panes"]:
        pid = pane["id"]
        got = by.get(names.get(pid, ""))
        if got is None:
            problems.append(f"{pid}: no pane {names.get(pid)!r} in the view")
            continue
        want_class = CLASS.get(pane["kind"])
        if want_class is not None and got["class"] != want_class:
            problems.append(f"{pid}: class {got['class']}, a {pane['kind']} is {want_class}")
        want_text = pane.get("text", "") if pane["kind"] == "edit" else pane.get("title")
        if want_text is not None and got["text"] != want_text:
            problems.append(f"{pid}: text {got['text']!r}, the spec says {want_text!r}")
        edges = aligned.get(pid, set())
        if not edges & {"left", "right"} and got["h"] != pane["h"]:
            problems.append(f"{pid}: h {got['h']}, the spec says {pane['h']}")
        if not edges & {"top", "bottom"} and got["v"] != pane["v"]:
            problems.append(f"{pid}: v {got['v']}, the spec says {pane['v']}")
        if pane.get("w") and got["width"] != pane["w"]:
            problems.append(f"{pid}: width {got['width']}, the spec says {pane['w']}")
        if pane.get("height") and got["height"] != pane["height"]:
            problems.append(f"{pid}: height {got['height']}, the spec says {pane['height']}")
    edge_of = {"left": lambda p: p["h"], "top": lambda p: p["v"],
               "right": lambda p: p["h"] + p["width"], "bottom": lambda p: p["v"] + p["height"]}
    for a in spec.get("align", []) or []:
        vals = {edge_of[a["edge"]](by[names[i]]) for i in a["panes"] if names.get(i) in by}
        if len(vals) > 1:
            problems.append(f"align {a['edge']} {a['panes']}: edges at {sorted(vals)}")
    return problems


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        print("usage: va_layout.py spec.json [--keep]", file=sys.stderr)
        return 2
    with open(args[0], encoding="utf-8") as f:
        spec = json.load(f)
    name = "VAW " + spec["name"][:20]
    t0 = time.time()
    with Project(name, keep="--keep" in argv) as p:
        names = p.apply(spec)
        problems = p.verify(spec, names)
        panes = p.va.panes()
    out = {"spec": spec["name"], "names": names, "problems": problems, "panes": panes,
           "seconds": round(time.time() - t0, 1)}
    print(json.dumps(out))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
