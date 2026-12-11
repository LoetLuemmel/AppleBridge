"""Visual Architect's view editor as VA itself sees it: one record per pane (docs/LEGACY_POC.md, 2026-12-11).

The view editor is the view of class A5-31644 in the window's tree (usually also gGopher, A5-21066, but not while
an inline text editor or a dialog has the focus). Its record list (+$A8, a TCL CList: +$C count, +$16 items)
holds a record per pane: +$14 the pane's handle, +$18 a long, +$1C the identifier (Pstring, "Stat9"), +$3C/+$44 two
rects, +$4C the selection flag. The pane: +$1C visible (an undone Duplicate/Clear hides its panes for Redo),
+$28/+$2A width/height, +$2C/+$30 hEncl/vEncl, +$70 a control's ControlHandle, +$AC a text's TEHandle.

    st = VAState.connect(guest="mbp2013", window=<Main's WindowPtr>)   # A5 from the window's class (CWindow -17694)
    st.panes()      -> [{"name", "class", "id", "h", "v", "width", "height", "visible", "selected", "text"}] fresh
    st.geometry()   -> {name: (h, v, width, height)} of the visible panes
    st.selected()   -> [names]

One snapshot costs a handful of MEMREAD page reads (host/guest_mem.py), not one round trip per field.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "host"))
from guest_mem import GuestMem  # noqa: E402

G_GOPHER = -21066
EDITOR = -31644
CWINDOW = -17694
CCONTROL, CABSTRACTTEXT = -23662, -36452
PANE_INFO = -44198   # -> object, +$14 -> handle of 12-byte entries {id, pane handle, info handle}; info +$20 = identifier


class VAState:
    def __init__(self, mem, a5, window=None):
        self.mem, self.a5, self.window = mem, a5, window

    @classmethod
    def connect(cls, window, guest=None, port=None):
        mem = GuestMem.connect(guest=guest, port=port)
        obj = mem.deref(mem.l(window + 0x98))            # a TCL window's refCon is its object
        return cls(mem, mem.l(obj) - CWINDOW, window)

    def editor(self):
        """the view editor's handle: from the window's view tree, else gGopher if it is one"""
        m = self.mem
        if self.window:
            from tcl_objects import walk_views
            for v in walk_views(m, self.a5, m.l(self.window + 0x98)):
                if v["class"] == EDITOR:
                    return v["handle"]
        g = m.l(self.a5 + G_GOPHER)
        return g if g and m.l(m.deref(g)) == self.a5 + EDITOR else 0

    def gopher_class(self):
        self.mem.fresh()
        g = self.mem.l(self.a5 + G_GOPHER)
        return self.mem.l(self.mem.deref(g)) - self.a5 if g else None

    def _is(self, cls_ptr, wanted, levels=14):
        m = self.mem
        while cls_ptr and levels:
            if cls_ptr == self.a5 + wanted:
                return True
            n = m.sw(cls_ptr)
            cls_ptr = m.l(cls_ptr + 2) if n < 0 else m.l(cls_ptr + 2 + (n + 1) * 8)
            levels -= 1
        return False

    def _text(self, pane_obj, cls_ptr):
        m = self.mem
        if self._is(cls_ptr, CCONTROL):
            ch = m.l(pane_obj + 0x70)
            return m.pstr(m.deref(ch) + 0x28) if ch else None          # ControlRecord contrlTitle
        if self._is(cls_ptr, CABSTRACTTEXT):
            te = m.l(pane_obj + 0xAC)
            if te:
                t = m.deref(te)
                n, h = m.sw(t + 0x3C), m.l(t + 0x3E)                    # teLength, hText
                return m.rd(m.deref(h), n).decode("mac_roman") if h and 0 <= n < 32768 else ""
        return None

    def panes(self):
        m = self.mem
        m.fresh()
        g = self.editor()
        if not g:
            return []
        lst = m.l(m.deref(g) + 0xA8)
        if not lst:
            return []
        lo = m.deref(lst)
        n, items = m.l(lo + 0xC), m.deref(m.l(lo + 0x16))
        names = self._identifiers({m.l(m.deref(m.l(items + 4 * i)) + 0x14) for i in range(n if 0 <= n < 1000 else 0)})
        out = []
        for i in range(n if 0 <= n < 1000 else 0):
            rec = m.deref(m.l(items + 4 * i))
            ph = m.l(rec + 0x14)
            p = m.deref(ph)
            if not p:
                continue
            cls_ptr = m.l(p)
            out.append({"name": names.get(ph) or m.pstr(rec + 0x1C), "class": cls_ptr - self.a5, "id": m.sl(p + 0x20),
                        "h": m.sl(p + 0x2C), "v": m.sl(p + 0x30), "width": m.sw(p + 0x28), "height": m.sw(p + 0x2A),
                        "visible": bool(m.b(p + 0x1C)), "selected": bool(m.b(rec + 0x4C)),
                        "text": self._text(p, cls_ptr), "handle": ph})
        return out

    def _identifiers(self, panes):
        """pane handle -> identifier from VA's pane info table: the name Identifier (331) and the inspector write,
        and the one VA saves. The editor record's +$1C is only rebuilt from it when the document is opened again."""
        m = self.mem
        out = {}
        o = m.l(self.a5 + PANE_INFO)
        th = m.l(m.deref(o) + 0x14) if o else 0
        t = m.deref(th) if th else 0
        if not t:
            return out
        size = m.l(t - 8) - 12 - (m.b(t - 9) & 0x0F)   # 32-bit heap header: physical size, minus itself and the correction
        for e in range(t, t + min(size, 12 * 2000) - 11, 12):
            ph, ih = m.l(e + 4), m.l(e + 8)
            info = m.deref(ih) if ph in panes and ih else 0
            if info and m.b(info + 0x20):
                out[ph] = m.pstr(info + 0x20)
        return out

    def geometry(self):
        return {p["name"]: (p["h"], p["v"], p["width"], p["height"]) for p in self.panes() if p["visible"]}

    def selected(self):
        return [p["name"] for p in self.panes() if p["visible"] and p["selected"]]


if __name__ == "__main__":
    import argparse
    import time
    ap = argparse.ArgumentParser(description="print VA's view editor state")
    ap.add_argument("--guest"); ap.add_argument("--port", type=int); ap.add_argument("--window", required=True)
    a = ap.parse_args()
    st = VAState.connect(int(a.window, 0), guest=a.guest, port=a.port)
    t = time.time()
    for p in st.panes():
        print("%-8s %+6d id %d (%d,%d) %dx%d%s%s %r" % (p["name"], p["class"], p["id"], p["h"], p["v"], p["width"],
              p["height"], "" if p["visible"] else " hidden", " selected" if p["selected"] else "", p["text"]))
    print("%.2f s, %d round trips" % (time.time() - t, st.mem.round_trips))
