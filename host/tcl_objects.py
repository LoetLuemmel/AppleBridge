"""THINK Class Library objects in a running guest: method tables, class chains, selectors, view trees.

What a Weg-2 patch needs to call a program's own C++ methods (docs/LEGACY_POC.md, D-036), as measured on Visual
Architect 1.0 (Symantec C++ 7, TCL 2.0) on 2026-12-11:

  * An object is a handle; its block starts with its class pointer, an address in the A5 world below A5.
  * A class's method table: a word n. n < 0 makes it an alias, the real table's address follows at +2. Otherwise
    (n+1) pairs follow at +2: the method's code (an A5 address: A5 + its jump-table offset) and its selector
    (A5 + a negative offset). The parent class pointer follows the pairs.
  * A virtual call is `jsr abs.l <selector>`; the dispatcher reads the selector from the call's own operand, so a
    patch must call it the same way (a `jsr d16(a5)` to the selector hung the guest).
  * An overriding method keeps its parent's selector. A class's NEW virtual methods get consecutive selectors,
    step 2, in the order the class's header declares them. Methods the linker stripped leave gaps. That order
    found SetTitle, SetTextString and DoCommand today, each confirmed by the Toolbox traps its code calls.

Library: method_table, class_chain, new_selectors, header_virtuals, map_new_methods, selector_users, walk_views.
CLI (a live guest; --app is a MacBinary of the program, for the jump table and the disassembly):

  tcl_objects.py selectors --guest mbp2013 --app VA.bin --a5 0x67CE5BC --class -36452 \\
                 [--header CAbstractText.h --parent-header CPanorama.h ...] [--levels 3]
  tcl_objects.py who-calls --guest mbp2013 --app VA.bin --a5 0x67CE5BC --jt 0x2932
  tcl_objects.py tree      --guest mbp2013 --a5 0x67CE5BC --handle 0x670B55C

--a5 also takes window:<WindowPtr>:<class offset of the window's class> (a TCL window's refCon is its object;
the object's class pointer is A5 + that offset, -17694 for VA's CWindow). Stdlib only.
"""
import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

A5_WORLD = 0x10000          # class tables and selectors lie within this distance below A5


def _signed(v):
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v & 0x80000000 else v


# ---- method tables ------------------------------------------------------------------------------------------
def method_table(mem, a5, cls):
    """-> {"at": class pointer, "offset": cls - a5, "methods": {selector offset: code (A5 offset)}, "parent": ptr or 0}
    following aliases; None when cls is not a table in the A5 world"""
    seen = 0
    while a5 - A5_WORLD < cls < a5 and seen < 8:
        n = mem.sw(cls)
        if n < 0:
            cls, seen = mem.l(cls + 2), seen + 1
            continue
        if n > 2000:
            return None
        body = mem.rd(cls + 2, (n + 1) * 8)
        methods = {}
        for i in range(n + 1):
            code = int.from_bytes(body[8 * i:8 * i + 4], "big")
            sel = int.from_bytes(body[8 * i + 4:8 * i + 8], "big")
            methods[_signed(sel - a5)] = _signed(code - a5)
        parent = mem.l(cls + 2 + (n + 1) * 8)
        return {"at": cls, "offset": cls - a5, "methods": methods,
                "parent": parent if a5 - A5_WORLD < parent < a5 else 0}
    return None


def class_chain(mem, a5, cls, limit=24):
    """-> [table, its parent's table, ...] up to the root"""
    out = []
    while cls and len(out) < limit:
        t = method_table(mem, a5, cls)
        if t is None:
            break
        out.append(t)
        cls = t["parent"]
    return out


def new_selectors(chain, level=0):
    """selectors that first appear at chain[level]: that class's own new virtual methods, sorted"""
    inherited = set()
    for t in chain[level + 1:]:
        inherited |= set(t["methods"])
    return sorted(s for s in chain[level]["methods"] if s not in inherited)


# ---- headers ------------------------------------------------------------------------------------------------
_VIRTUAL = re.compile(r"^\s*virtual\s+[^;(]*?(~?\w+)\s*\(")


def header_virtuals(text):
    """the virtual methods a TCL header declares, in declaration order (destructor left out)"""
    out = []
    for line in text.replace("\r", "\n").split("\n"):
        m = _VIRTUAL.match(line.split("//")[0])
        if m and not m.group(1).startswith("~") and m.group(1) not in out:
            out.append(m.group(1))
    return out


def map_new_methods(new_sels, header_names, parent_names=()):
    """the class's new selectors -> names: the i-th new virtual (declared here, not in a parent header) sits at
    lowest new selector + 2*i. -> [(selector, name or None)]. A stripped method leaves a gap, which shows."""
    names = [n for n in header_names if n not in set(parent_names)]
    if not new_sels:
        return []
    base = new_sels[0]
    out = []
    for s in new_sels:
        k = (s - base) // 2
        out.append((s, names[k] if 0 <= k < len(names) else None))
    return out


# ---- code -----------------------------------------------------------------------------------------------------
def describe_code(cmap, jt_offset, limit=0x400):
    """a method's code by its jump-table offset -> {"where": "seg:off", "head": [...], "traps": [...], "calls": [...]}
    calls lists the selectors it sends (jsr abs.l with an A5-relative operand), traps its Toolbox calls"""
    slot = cmap.jt_slot(jt_offset)
    if not slot:
        return {"where": None, "head": [], "traps": [], "calls": []}
    seg, off = slot
    ins = cmap.disasm(seg).range(off, min(off + limit, len(cmap.segments[seg].code)))
    body = []
    for k, i in enumerate(ins):
        if k and i.text.startswith("link a6"):
            break
        body.append(i)
        if i.text in ("rts", "jmp (a0)"):
            break
    traps = sorted({i.text.split()[0] for i in body if i.text.startswith("_")})
    calls = []
    for i in body:
        m = re.match(r"jsr \$(ffff[0-9a-f]{4})$", i.text)
        if m:
            calls.append(_signed(int(m.group(1), 16)))
    return {"where": "%d:%x" % (seg, off), "head": [i.text for i in body[:8]], "traps": traps, "calls": calls}


def selector_users(mem, a5, jt_offset, span=0xB000):
    """every class whose table lists the code at A5 + jt_offset -> [(table slot offset, selector offset)].
    The answer to "which virtual method is this function?" (DoCommand: -17140, found this way)"""
    blob = mem.rd(a5 - span, span)
    want = (a5 + jt_offset) & 0xFFFFFFFF
    out = []
    for i in range(0, len(blob) - 8, 2):
        if int.from_bytes(blob[i:i + 4], "big") == want:
            sel = _signed(int.from_bytes(blob[i + 4:i + 8], "big") - a5)
            if -A5_WORLD < sel < 0:
                out.append((i - span, sel))
    return out


# ---- views ----------------------------------------------------------------------------------------------------
def walk_views(mem, a5, handle, depth=0, out=None, limit=400):
    """a TCL view tree, depth first -> [{depth, handle, obj, class, id, h, v, width, height, visible}]
    (CView: +$18 subviews CList, +$1C visible; CPane: +$20 id, +$28/$2A width/height, +$2C/$30 hEncl/vEncl)"""
    out = [] if out is None else out
    obj = mem.deref(handle)
    if not obj or len(out) >= limit:
        return out
    out.append({"depth": depth, "handle": handle, "obj": obj, "class": _signed(mem.l(obj) - a5),
                "id": mem.sl(obj + 0x20), "h": mem.sl(obj + 0x2C), "v": mem.sl(obj + 0x30),
                "width": mem.sw(obj + 0x28), "height": mem.sw(obj + 0x2A), "visible": mem.b(obj + 0x1C)})
    lst = mem.l(obj + 0x18)
    if lst:
        lo = mem.deref(lst)
        n, items = mem.l(lo + 0xC), mem.deref(mem.l(lo + 0x16))
        if 0 < n < 1000 and items:
            kids = mem.rd(items, 4 * n)
            for i in range(n):
                k = int.from_bytes(kids[4 * i:4 * i + 4], "big")
                if k:
                    walk_views(mem, a5, k, depth + 1, out, limit)
    return out


def resolve_a5(mem, spec):
    """--a5: a number, or window:<WindowPtr>:<class offset> (the window's refCon is its TCL object)"""
    if spec.startswith("window:"):
        _, wp, off = spec.split(":")
        obj = mem.deref(mem.l(int(wp, 0) + 0x98))
        return mem.l(obj) - int(off, 0)
    return int(spec, 0)


# ---- CLI ------------------------------------------------------------------------------------------------------
def _main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("selectors", "who-calls", "tree"):
        p = sub.add_parser(name)
        p.add_argument("--guest"); p.add_argument("--port", type=int)
        p.add_argument("--a5", required=True)
        if name != "tree":
            p.add_argument("--app", required=True, help="MacBinary (or resource fork) of the program")
    s = sub.choices["selectors"]
    s.add_argument("--class", dest="cls", required=True, help="class offset from A5 (e.g. -36452) or an address")
    s.add_argument("--levels", type=int, default=2, help="how many chain levels to show in full")
    s.add_argument("--header", help="the class's TCL header: names its new methods by declaration order")
    s.add_argument("--parent-header", action="append", default=[], help="ancestors' headers (overrides drop out)")
    sub.choices["who-calls"].add_argument("--jt", required=True, help="jump-table offset of the code, e.g. 0x2932")
    sub.choices["tree"].add_argument("--handle", required=True, help="a view's handle (a window object's, say)")
    a = ap.parse_args(argv)

    from guest_mem import GuestMem
    mem = GuestMem.connect(guest=a.guest, port=a.port)
    a5 = resolve_a5(mem, a.a5)
    print("A5 $%X" % a5)
    if a.cmd == "tree":
        for v in walk_views(mem, a5, int(a.handle, 0)):
            print("%s%+d id %d (%d,%d) %dx%d%s" % ("  " * v["depth"], v["class"], v["id"], v["h"], v["v"],
                                                  v["width"], v["height"], "" if v["visible"] else " hidden"))
        print("(%d round trips)" % mem.round_trips)
        return 0
    import code_map
    cmap = code_map.CodeMap.from_file(a.app)
    if a.cmd == "who-calls":
        jt = int(a.jt, 0)
        d = describe_code(cmap, jt)
        print("code A5+$%X = %s: %s" % (jt, d["where"], " ; ".join(d["head"][:4])))
        for slot, sel in selector_users(mem, a5, jt):
            print("  table slot A5%+d  selector %d" % (slot, sel))
        print("(%d round trips)" % mem.round_trips)
        return 0
    cls = int(a.cls, 0)
    chain = class_chain(mem, a5, a5 + cls if cls < 0 else cls)
    print("chain: " + " -> ".join("%+d" % t["offset"] for t in chain))
    names = []
    if a.header:
        names = header_virtuals(open(a.header, encoding="mac_roman", errors="replace").read())
    parents = []
    for p in a.parent_header:
        parents += header_virtuals(open(p, encoding="mac_roman", errors="replace").read())
    for level, t in enumerate(chain[:a.levels]):
        new = new_selectors(chain, level)
        named = dict(map_new_methods(new, names, parents)) if level == 0 and names else {}
        print("\nclass %+d: %d methods, %d new" % (t["offset"], len(t["methods"]), len(new)))
        for sel in sorted(t["methods"]):
            d = describe_code(cmap, t["methods"][sel])
            tag = ("new" if sel in new else "ovr")
            nm = named.get(sel) or ""
            extra = (" traps " + ",".join(d["traps"])) if d["traps"] else ""
            extra += (" sends " + ",".join(str(c) for c in d["calls"][:4])) if d["calls"] else ""
            print("  %6d %s %-18s %-9s %s%s" % (sel, tag, nm, d["where"], " ; ".join(d["head"][1:4]), extra))
    print("(%d round trips)" % mem.round_trips)
    return 0


if __name__ == "__main__":
    sys.exit(_main())
