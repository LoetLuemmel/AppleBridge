"""host/guest_mem.py, host/tcl_objects.py and VA's state reader, on a synthetic guest memory (2026-12-11).

Pinned here:
  - GuestMem reads whole pages once (a round trip costs the same for 4 B and 4 KB), crosses page edges, falls back
    to an exact read where a page would leave RAM, and fresh() forgets what it read;
  - a method table: n < 0 is an alias; (n+1) pairs of (code, selector); the parent pointer follows; the chain ends
    outside the A5 world;
  - a class's new selectors are those no ancestor lists, and the i-th new virtual its header declares (overrides
    of a parent header dropped) sits at lowest new selector + 2*i, gaps for stripped methods included;
  - selector_users finds the selector whose table points at a jump-table entry (DoCommand -17140 was found so);
  - walk_views follows the subview CLists depth first and reports visibility;
  - VAState reads gGopher's records: identifier, geometry, visibility, selection, a control's title, a text's text.

Run: python3 tests/test_tcl_objects.py
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "host"))
sys.path.insert(0, os.path.join(ROOT, "mac", "legacy_poc", "va_abrg"))
from guest_mem import GuestMem  # noqa: E402
import tcl_objects as TO  # noqa: E402
import va_state  # noqa: E402

RAM = 0x100000
A5 = 0x80000


class Fake:
    def __init__(self):
        self.ram, self.calls = bytearray(RAM), []

    def reader(self, a, n):
        self.calls.append((a, n))
        if a + n > RAM:
            raise RuntimeError("outside RAM")
        return bytes(self.ram[a:a + n])

    def put(self, a, fmt, *v):
        b = struct.pack(">" + fmt, *v)
        self.ram[a:a + len(b)] = b

    def L(self, a, v):
        self.put(a, "I", v & 0xFFFFFFFF)


def test_page_cache():
    f = Fake(); f.L(0x1FFE, 0x11223344); f.L(0x5000, 7)
    m = GuestMem(f.reader)
    assert m.l(0x1FFE) == 0x11223344                 # crosses the $2000 page edge: two pages
    assert len(f.calls) == 2 and all(n == 4096 for _, n in f.calls)
    for a in range(0x1000, 0x3000, 4):
        m.l(a)
    assert len(f.calls) == 2                          # everything else came from the cache
    assert m.round_trips == 2
    m.fresh(); m.l(0x5000)
    assert len(f.calls) == 3


def test_page_past_ram_reads_exactly():
    f = Fake(); f.L(RAM - 4, 0xCAFEBABE)
    m = GuestMem(f.reader, page=0x1800)    # the last page would run 0x800 past RAM
    f.calls.clear()
    assert m.l(RAM - 4) == 0xCAFEBABE                 # the page would leave RAM (refused) -> exact read
    assert f.calls[-1] == (RAM - 4, 4)


def table(f, at, pairs, parent):
    """write a method table: pairs = [(code A5 offset, selector A5 offset)]"""
    f.put(at, "h", len(pairs) - 1)
    for i, (code, sel) in enumerate(pairs):
        f.L(at + 2 + 8 * i, A5 + code); f.L(at + 6 + 8 * i, A5 + sel)
    f.L(at + 2 + 8 * len(pairs), parent)


def chain_fixture():
    f = Fake()
    root, mid, leaf, alias = A5 - 300, A5 - 200, A5 - 100, A5 - 400
    table(f, root, [(0x100, -500), (0x108, -498)], 0)
    table(f, mid, [(0x110, -500), (0x118, -400), (0x120, -398), (0x128, -394)], root)   # -396 stripped
    table(f, leaf, [(0x130, -398), (0x138, -300)], mid)
    f.put(alias, "h", -1); f.L(alias + 2, leaf)
    return f, root, mid, leaf, alias


def test_method_table_and_chain():
    f, root, mid, leaf, alias = chain_fixture()
    m = GuestMem(f.reader)
    t = TO.method_table(m, A5, alias)                 # an alias leads to the real table
    assert t["at"] == leaf and t["methods"] == {-398: 0x130, -300: 0x138} and t["parent"] == mid
    ch = TO.class_chain(m, A5, leaf)
    assert [c["offset"] for c in ch] == [-100, -200, -300]
    assert TO.method_table(m, A5, A5 + 4) is None     # above A5 is not a class


def test_new_selectors_and_names():
    f, root, mid, leaf, alias = chain_fixture()
    ch = TO.class_chain(GuestMem(f.reader), A5, mid)
    new = TO.new_selectors(ch, 0)
    assert new == [-400, -398, -394]                  # -500 is inherited from root
    hdr = """class CMid : public CRoot {
        virtual ~CMid();
        virtual void  IViewTemp(CView *a);        // an override, declared again
        virtual void  SetThing(long x);
        virtual long  GetThing(void);
        virtual void  Unused(void);
        virtual void  Reset(Boolean redraw);
    };"""
    names = TO.header_virtuals(hdr)
    assert names == ["IViewTemp", "SetThing", "GetThing", "Unused", "Reset"]
    got = TO.map_new_methods(new, names, parent_names=["IViewTemp"])
    assert got == [(-400, "SetThing"), (-398, "GetThing"), (-394, "Reset")]    # the gap left by Unused shows


def test_selector_users():
    f, root, mid, leaf, alias = chain_fixture()
    users = TO.selector_users(GuestMem(f.reader), A5, 0x118, span=0x1000)
    assert users == [(-200 + 2 + 8, -400)]


def view(f, h, obj, cls, pid, geo, vis, kids=(), kidslist=None):
    f.L(h, obj); f.L(obj, A5 + cls); f.L(obj + 0x20, pid)
    f.L(obj + 0x2C, geo[0]); f.L(obj + 0x30, geo[1]); f.put(obj + 0x28, "hh", geo[2], geo[3])
    f.ram[obj + 0x1C] = 1 if vis else 0
    if kids:
        lh, lo, ih, items = kidslist
        f.L(obj + 0x18, lh); f.L(lh, lo); f.L(lo + 0xC, len(kids)); f.L(lo + 0x16, ih); f.L(ih, items)
        for i, k in enumerate(kids):
            f.L(items + 4 * i, k)


def test_walk_views():
    f = Fake()
    view(f, 0x10000, 0x20000, -17694, 0, (0, 0, 500, 300), True, kids=(0x10010, 0x10020),
         kidslist=(0x10100, 0x21000, 0x10104, 0x22000))
    view(f, 0x10010, 0x20200, -41550, 1, (40, 80, 100, 30), True)
    view(f, 0x10020, 0x20400, -24692, 2, (40, 30, 200, 23), False)
    vs = TO.walk_views(GuestMem(f.reader), A5, 0x10000)
    assert [(v["depth"], v["class"], v["id"], v["h"], v["width"], v["visible"]) for v in vs] == [
        (0, -17694, 0, 0, 500, 1), (1, -41550, 1, 40, 100, 1), (1, -24692, 2, 40, 200, 0)]


def test_va_state():
    f = Fake()
    gop_h, gop = 0x30000, 0x31000
    f.L(A5 + va_state.G_GOPHER, gop_h); f.L(gop_h, gop)
    f.L(gop + 0xA8, 0x30010); f.L(0x30010, 0x32000); f.L(0x32000 + 0xC, 2); f.L(0x32000 + 0x16, 0x30020)
    f.L(0x30020, 0x33000); f.L(0x33000, 0x30030); f.L(0x33004, 0x30040)
    # class tables: the button's chain reaches CControl, the text's CAbstractText
    table(f, A5 + va_state.CCONTROL, [(0x100, -9000)], 0)
    table(f, A5 + va_state.CABSTRACTTEXT, [(0x108, -9002)], 0)
    table(f, A5 - 41550, [(0x110, -9004)], A5 + va_state.CCONTROL)
    table(f, A5 - 24692, [(0x118, -9006)], A5 + va_state.CABSTRACTTEXT)
    for rh, rec, ph, p, name, sel in ((0x30030, 0x34000, 0x30050, 0x35000, b"Butn3", 1),
                                      (0x30040, 0x34100, 0x30060, 0x36000, b"Stat9", 0)):
        f.L(rh, rec); f.L(rec + 0x14, ph); f.ram[rec + 0x1C] = len(name); f.ram[rec + 0x1D:rec + 0x1D + len(name)] = name
        f.ram[rec + 0x4C] = sel
    view(f, 0x30050, 0x35000, -41550, 1, (40, 80, 100, 30), True)
    view(f, 0x30060, 0x36000, -24692, 2, (40, 30, 200, 23), True)
    f.L(0x35000 + 0x70, 0x30070); f.L(0x30070, 0x37000); f.ram[0x37028] = 2; f.ram[0x37029:0x3702B] = b"OK"
    f.L(0x36000 + 0xAC, 0x30080); f.L(0x30080, 0x38000); f.put(0x38000 + 0x3C, "h", 5); f.L(0x38000 + 0x3E, 0x30090)
    f.L(0x30090, 0x39000); f.ram[0x39000:0x39005] = b"Hello"
    f.L(gop, A5 + va_state.EDITOR)                    # gGopher is the editor (no window given)
    st = va_state.VAState(GuestMem(f.reader), A5)
    ps = st.panes()
    assert [(p["name"], p["id"], p["h"], p["v"], p["selected"], p["text"]) for p in ps] == [
        ("Butn3", 1, 40, 80, True, "OK"), ("Stat9", 2, 40, 30, False, "Hello")]
    assert st.geometry() == {"Butn3": (40, 80, 100, 30), "Stat9": (40, 30, 200, 23)}
    assert st.selected() == ["Butn3"]
    f.ram[0x34000 + 0x4C] = 0
    assert st.selected() == []                        # every call reads afresh


class FakeCMap:
    """one segment holding one method; jump-table entry $2932 points at it"""
    def __init__(self, code):
        import m68k_disasm as M
        self.M, self.code = M, code
        self.segments = {15: type("S", (), {"code": code})()}

    def jt_slot(self, off):
        return (15, 0) if off == 0x2932 else None

    def disasm(self, sid):
        return self.M.Disasm(self.segments[sid].code, 0, self.M.load_traps())


def test_describe_code_lists_traps_and_selectors():
    code = bytes.fromhex("4e560000" "2f2e0008" "a95f" "4eb9ffffa380" "4e5e" "4e75" "4e560000")
    d = TO.describe_code(FakeCMap(code), 0x2932)
    assert d["where"] == "15:0"
    assert d["traps"] == ["_SetControlTitle"], d["traps"]          # the trap names the method
    assert d["calls"] == [-23680]                                   # jsr abs.l $FFFFA380 = selector A5-23680
    assert d["head"][-1] == "rts" and not any("link" in t for t in d["head"][1:])   # stops at its own end
    assert TO.describe_code(FakeCMap(code), 0x1234)["where"] is None


def test_resolve_a5():
    f = Fake()
    wp, oh, obj = 0x40000, 0x40100, 0x41000
    f.L(wp + 0x98, oh); f.L(oh, obj); f.L(obj, A5 - 17694)         # refCon -> object -> its class pointer
    m = GuestMem(f.reader)
    assert TO.resolve_a5(m, "window:0x40000:-17694") == A5
    assert TO.resolve_a5(m, "0x80000") == A5


if __name__ == "__main__":
    n = 0
    for k, v in list(globals().items()):
        if k.startswith("test_") and callable(v):
            v(); n += 1
    print("ok: %d tests" % n)
