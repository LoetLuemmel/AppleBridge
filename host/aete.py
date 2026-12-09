"""aete.py - an application's Apple Event terminology, read from its 'aete' resource.

An 'aete' is the classic Mac's machine-readable interface description: suites of
events (what an application can be TOLD to do, with the parameter types a caller
must be able to build), classes with properties and elements (what it can be
ASKED about), and enumerations (the values a parameter may take). This module
reads it into plain data, so the same parse serves the CLI
(`host/tools/guest_explore.py aete`) and the MCP tool `mac_app_terminology`.

Moved here from guest_explore.py on 2026-12-09 (the aete article in
applebridge/product-planning: "Stufe 1 - Discovery"); before that the parse lived
only inside a CLI and an agent could reach it only by shelling out. Stdlib only,
like the rest of host/ (D-007).

    model(buf)              -> {"suites": [...], "complete": bool}  (JSON-ready)
    parse_aete(buf, align)  -> the older tuple form, kept for guest_explore.py
    parse_aete_classes(buf) -> the older class form, kept likewise
    extract(rsrc, b"aete")  -> [(id, bytes)] out of a resource fork
    resource_types(rsrc)    -> [(type, count)]
"""

__all__ = ["model", "parse_aete", "parse_aete_classes", "verdict", "reach",
           "example_parameters", "extract", "resource_types", "map_entries",
           "AETE_OPTIONAL", "AETE_PROP_WRITABLE"]


# ---- the resource fork -------------------------------------------------------

def resource_types(rsrc):
    """-> [(type, count)] parsed from a classic resource fork's map.

    Format: header gives the map's offset; the map's type list holds one 8-byte
    entry per type (4-byte type, count-1, ref-list offset). Parsed rather than
    searched, so a 'aete' appearing by chance inside CODE cannot masquerade as
    a resource. Returns [] when the fork is absent or unparseable.
    """
    try:
        if len(rsrc) < 16:
            return []
        map_off = int.from_bytes(rsrc[4:8], "big")
        map_len = int.from_bytes(rsrc[12:16], "big")
        if map_off + map_len > len(rsrc) or map_len < 30:
            return []
        m = rsrc[map_off:map_off + map_len]
        type_list_off = int.from_bytes(m[24:26], "big")
        n = int.from_bytes(m[type_list_off:type_list_off + 2], "big") + 1
        out = []
        for i in range(n):
            e = type_list_off + 2 + i * 8
            if e + 8 > len(m):
                break
            code = m[e:e + 4].decode("mac_roman", "replace")
            count = int.from_bytes(m[e + 4:e + 6], "big") + 1
            out.append((code, count))
        return sorted(out)
    except Exception:                                 # noqa: BLE001
        return []


def extract(rsrc, want):
    """-> [(id, bytes)] for one resource type, read out of the map's ref lists.

    Needed because the interesting resource is rarely the whole fork: an `aete`
    is a few hundred bytes inside half a megabyte of CODE and artwork.
    """
    out = []
    try:
        data_off = int.from_bytes(rsrc[0:4], "big")
        map_off = int.from_bytes(rsrc[4:8], "big")
        m = rsrc[map_off:]
        type_list_off = int.from_bytes(m[24:26], "big")
        n = int.from_bytes(m[type_list_off:type_list_off + 2], "big") + 1
        for i in range(n):
            e = type_list_off + 2 + i * 8
            if m[e:e + 4] != want:
                continue
            count = int.from_bytes(m[e + 4:e + 6], "big") + 1
            ref_off = type_list_off + int.from_bytes(m[e + 6:e + 8], "big")
            for j in range(count):
                r = ref_off + j * 12
                rid = int.from_bytes(m[r:r + 2], "big", signed=True)
                doff = int.from_bytes(m[r + 5:r + 8], "big")
                start = data_off + doff
                ln = int.from_bytes(rsrc[start:start + 4], "big")
                out.append((rid, rsrc[start + 4:start + 4 + ln]))
    except Exception:                                 # noqa: BLE001
        pass
    return out


def map_entries(m):
    """-> {type: [(id, data_offset)]} from a resource MAP alone (not the fork).

    For a reader that fetches the fork in ranges (READFILE/R, daemon 0.8d71):
    the 16-byte fork header gives the map's offset and length, this reads the
    map, and each data_offset is relative to the header's data offset - where
    the resource's 4-byte length and then its bytes begin.
    """
    out = {}
    type_list_off = int.from_bytes(m[24:26], "big")
    n = int.from_bytes(m[type_list_off:type_list_off + 2], "big") + 1
    for i in range(n):
        e = type_list_off + 2 + i * 8
        if e + 8 > len(m):
            break
        code = m[e:e + 4].decode("mac_roman", "replace")
        count = int.from_bytes(m[e + 4:e + 6], "big") + 1
        ref_off = type_list_off + int.from_bytes(m[e + 6:e + 8], "big")
        refs = []
        for j in range(count):
            r = ref_off + j * 12
            if r + 12 > len(m):
                break
            refs.append((int.from_bytes(m[r:r + 2], "big", signed=True),
                         int.from_bytes(m[r + 5:r + 8], "big")))
        out[code] = refs
    return out


# ---- the aete's packed layout ------------------------------------------------

class _Cur:
    """Byte cursor for the aete's packed layout."""

    def __init__(self, buf):
        self.b, self.i = buf, 0

    def _need(self, n):
        if self.i + n > len(self.b):
            raise EOFError("aete: read past end")

    def _even(self):
        # Strings are packed, but a numeric field starts on an even boundary —
        # Rez's alignment rule. Getting this wrong shifts everything after the
        # first empty description by one byte and the terminology turns to
        # noise, which is what "could not parse" was.
        if self.i % 2:
            self.i += 1

    def u16(self):
        self._even(); self._need(2)
        v = int.from_bytes(self.b[self.i:self.i + 2], "big"); self.i += 2; return v

    def ostype(self):
        self._even(); self._need(4)
        v = self.b[self.i:self.i + 4].decode("mac_roman", "replace"); self.i += 4; return v

    def pstr(self, align):
        self._need(1)
        n = self.b[self.i]
        self._need(1 + n)
        s = self.b[self.i + 1:self.i + 1 + n]
        self.i += 1 + n
        if align and self.i % 2:
            self.i += 1
        return s.decode("mac_roman", "replace")


# The one flag bit that decides whether an event can be built at all.
#
# An `aete` parameter carries a flags word, and bit 15 (0x8000) means OPTIONAL.
# Read off the THINK Project Manager's own terminology by the parallel session
# on 2026-08-05 and cross-checked at four independent places in the same
# resource: `create` has file mandatory and at/with/model optional, `set` has
# `to` mandatory. That is what makes it a reading rather than a guess.
AETE_OPTIONAL = 0x8000

# Property flags word: bit 12 (0x1000) set = read/write (Rez's `readWrite`),
# measured on SplashDemo's 'aete' (2026-12-08): name/text/bounds readWrite,
# index readOnly.
AETE_PROP_WRITABLE = 0x1000


def _param(kind, ptype, desc, flags):
    return {"kind": kind, "type": ptype, "desc": desc, "flags": flags,
            "optional": bool(flags & AETE_OPTIONAL)}


def _walk(buf, align):
    """-> [suite dict]. Tolerant: a vocabulary read halfway beats a refusal.

    Each suite: name, desc, code, declared (events the suite claims), events
    (parsed), classes, comparisons, enums, and `cut` when parsing stopped inside
    it. A stop inside the events ends the walk, as the original did; classes are
    kept once their own section has been read whole.
    """
    c = _Cur(buf)
    c.u16(); c.u16(); c.u16()                        # version, language, script
    suites = []
    for _ in range(c.u16()):
        s = {"name": c.pstr(align), "desc": c.pstr(align)}
        s["code"] = c.ostype(); c.u16(); c.u16()     # suite id, level, version
        s.update(declared=c.u16(), events=[], classes=[], comparisons=[],
                 enums=[], cut=False)
        suites.append(s)
        try:
            for _ in range(s["declared"]):
                ev = c.pstr(align); ed = c.pstr(align)
                cls, eid = c.ostype(), c.ostype()
                if not (cls.isprintable() and eid.isprintable()):
                    raise ValueError("implausible event code")
                # The reply type, the direct parameter and the named parameters
                # were READ AND DISCARDED until 2026-08-05, and they are the
                # fields that carry the answer: everything above them says what
                # an application UNDERSTANDS; only these say what a caller must
                # be able to BUILD.
                rt, rd, rf = c.ostype(), c.pstr(align), c.u16()
                dt, dd, df = c.ostype(), c.pstr(align), c.u16()
                named = []
                for _ in range(c.u16()):
                    pn = c.pstr(align); pk = c.ostype()
                    pt = c.ostype(); pd = c.pstr(align); pf = c.u16()
                    named.append(dict(_param("named", pt, pd, pf), name=pn, keyword=pk))
                s["events"].append({"name": ev, "class": cls, "id": eid, "desc": ed,
                                    "reply": _param("reply", rt, rd, rf),
                                    "direct": _param("direct", dt, dd, df),
                                    "named": named})
        except (EOFError, IndexError, ValueError):
            s["cut"] = True
            break

        # The rest of the suite has to be read to reach the next one. Not
        # optional: the FIRST suite is usually the Required Suite with NO events,
        # so a parser that stops there reports nothing at all.
        try:
            classes = []
            for _ in range(c.u16()):                 # classes
                cn = c.pstr(align); cc = c.ostype(); cd = c.pstr(align)
                props, elems = [], []
                for _ in range(c.u16()):             # properties
                    pn = c.pstr(align); pc = c.ostype(); pt = c.ostype()
                    pd = c.pstr(align); pf = c.u16()
                    props.append((pn, pc, pt, pd, bool(pf & AETE_PROP_WRITABLE)))
                for _ in range(c.u16()):             # elements
                    ec = c.ostype()
                    elems.append((ec, [c.ostype() for _ in range(c.u16())]))   # key forms
                classes.append({"name": cn, "code": cc, "desc": cd,
                                "properties": props, "elements": elems})
            s["classes"] = classes
            # Rez packs every array element `wide array ... align word`: an
            # element starts on an even boundary. Events and properties end in a
            # flags word, so that never shows; comparisons and enumerators end
            # in a Pascal string (the description), so after an odd one there
            # is a fill byte. Missed until the Finder Scripting Extension's
            # `vwby` enumeration (dev2019, 2026-12-09) - the first real aete
            # here with enumerators - stopped the walk.
            for _ in range(c.u16()):                 # comparisons
                s["comparisons"].append({"name": c.pstr(align), "code": c.ostype(),
                                         "desc": c.pstr(align)})
                c._even()
            for _ in range(c.u16()):                 # enumerations
                code = c.ostype()
                items = []
                for _ in range(c.u16()):             # enumerators
                    items.append({"name": c.pstr(align), "code": c.ostype(),
                                  "desc": c.pstr(align)})
                    c._even()
                s["enums"].append({"code": code, "items": items})
        except (EOFError, IndexError, ValueError):
            s["cut"] = True
            break
    return suites


# ---- the older forms, kept for guest_explore.py and its tests ------------------

def parse_aete(buf, align):
    """-> [(suite, desc, [(name, class, id, description, signature)], declared)]
    or None if it looks wrong.

    `align` covers the one ambiguity in the layout — whether Pascal strings are
    padded to even boundaries.
    """
    try:
        suites = _walk(buf, align)
    except (EOFError, IndexError, ValueError):
        return None                                  # wrong alignment guess
    out = [(s["name"], s["desc"],
            [(e["name"], e["class"], e["id"], e["desc"],
              {"reply": e["reply"], "direct": e["direct"], "named": e["named"]})
             for e in s["events"]],
            s["declared"]) for s in suites]
    if not any(ev for _, _, ev, _ in out):
        return None
    return out


def parse_aete_classes(buf, align=False):
    """-> [(suite, [{name, code, desc, properties: [(name, code, type, desc, writable)],
    elements: [(class, [key forms])]}])], or None.

    The half of the terminology an OBJECT-MODEL client needs: `get text of
    window "Notes"` is built from a class code (cwin), a property code (ctxt)
    and a key form (name), and none of them is in the events.
    """
    try:
        suites = _walk(buf, align)
    except (EOFError, IndexError, ValueError):
        return None
    out = [(s["name"], s["classes"]) for s in suites if s["classes"]]
    return out or None


# ---- judgements ----------------------------------------------------------------

_TEXTS = ("TEXT", "ctxt", "cstr", "itxt", "utxt")


def reach(sig):
    """'aesend' | 'aedesc': the cheaper verb that can build this event.

    AESEND sends a `typeChar` direct object and nothing else; AEDESC (daemon
    0.8d69) sends any descriptor. Every event declared in an aete can be built
    with AEDESC, so the question is only which verb it needs.
    """
    d = sig["direct"]
    if any(not p["optional"] for p in sig["named"]):
        return "aedesc"
    if d["type"] == "null" or d["optional"] or d["type"] in _TEXTS:
        return "aesend"
    return "aedesc"


def verdict(sig):
    """Can this event be built with the tools in this repo? -> one sentence.

    Honest limit, measured 2026-08-05: this reads the DECLARATION. A THINK C
    `KAHL/MAKE` whose direct parameter is declared mandatory built a project
    anyway when sent without one. So a "no" here means "not according to the
    terminology", which is a reason to be careful and not a proof of refusal.
    """
    d = sig["direct"]
    if d["type"] == "null":
        return "AESEND-reachable (no direct parameter)"
    if d["optional"]:
        return f"AESEND-reachable (direct {d['type']} is optional)"
    if d["type"] in _TEXTS[:3]:
        return f"AESEND-reachable (direct {d['type']} is text)"
    return (f"NOT constructible with AESEND: direct {d['type']} is required "
            "and AESEND sends only typeChar - reachable with AEDESC "
            "(mac_send_apple_event parameters=..., daemon 0.8d69)")


def _placeholder(ptype, enums, cls="????"):
    """A value of `ptype` in aedesc notation: a template for the caller to fill.
    `cls` is a class the application declares, so an object specifier points at
    something it knows rather than at '????'."""
    t = ptype.rstrip(" ") or ptype
    if ptype in _TEXTS:
        return '"…"'
    if ptype in ("long", "shor", "magn", "nmbr"):
        return "0"
    if ptype == "bool":
        return "true"
    if ptype == "type":
        return f"type({cls})"
    if ptype == "obj ":
        return f"obj{{want:type({cls}), form:indx, seld:1, from:null()}}"
    if ptype in ("qdrt",):
        return "qdrt([0, 0, 100, 100])"
    if ptype == "reco":
        return "{}"
    if ptype in enums and enums[ptype]:
        return enums[ptype][0]["code"].rstrip(" ") or "'" + enums[ptype][0]["code"] + "'"
    if ptype in ("****", "null"):
        return '"…"'
    return f"'{ptype}'(«»)" if not t.isalnum() else f"{t}(«»)"


def example_parameters(event, enums=None, cls="????"):
    """-> aedesc notation for `mac_send_apple_event(parameters=...)`, or "".

    Required parameters only, each with a placeholder of its declared type: a
    template, not a call that will do something sensible as it stands.
    """
    enums = enums or {}
    parts = []
    d = event["direct"]
    if d["type"] != "null" and not d["optional"]:
        parts.append("'----':" + _placeholder(d["type"], enums, cls))
    for p in event["named"]:
        if not p["optional"]:
            parts.append(f"{p['keyword'].rstrip(' ') or repr(p['keyword'])}:"
                         + _placeholder(p["type"], enums, cls))
    return ", ".join(parts)


# ---- the JSON model --------------------------------------------------------------

def model(buf, full=True):
    """-> {"suites": [...], "complete": bool, "align": bool}, or None.

    The terminology as plain data. Each event carries `code` ('class/id'), its
    signature, `reach` (which verb builds it) and `example` (aedesc notation
    with placeholders). Enumerations are resolved where a parameter's type
    names one. `full=False` drops descriptions and the signature detail.
    """
    empty = None
    for align in (False, True):
        try:
            suites = _walk(buf, align)
        except (EOFError, IndexError, ValueError):
            continue
        if any(s["events"] or s["classes"] for s in suites):
            break
        if (empty is None and suites and not any(s["cut"] for s in suites)
                and all(s["code"].isprintable() for s in suites)):
            empty = (align, suites)
    else:
        # Read whole and declaring nothing - a Required Suite with no events
        # (Acrobat Reader 3.01, DropStuff 5.5, dev2019): a vocabulary that says
        # "the four required events and no more". An answer, not a parse error.
        if empty is None:
            return None
        align, suites = empty

    enums = {e["code"]: e["items"] for s in suites for e in s["enums"]}
    # The class a template points at: one the application declares
    # (SplashDemo: cwin, THINK Project Manager: PDOC), never '????' when it has any.
    app_elems = [ec for s in suites for cl in s["classes"] if cl["code"] == "capp"
                 for ec, _forms in cl["elements"]]
    own = [cl["code"] for s in suites for cl in s["classes"] if cl["code"] != "capp"]
    # Prefer a class everybody knows: the Finder lists `dsut` (accessory
    # suitcase) first, and a template aimed at one helps nobody.
    common = [c for c in ("cwin", "docu", "cobj", "file") if c in app_elems or c in own]
    cls = (common or app_elems or own or ["????"])[0]
    out = []
    for s in suites:
        evs = []
        for e in s["events"]:
            sig = {"reply": e["reply"], "direct": e["direct"], "named": e["named"]}
            ev = {"name": e["name"], "code": f"{e['class']}/{e['id']}",
                  "reach": reach(sig), "example": example_parameters(e, enums, cls)}
            if full:
                ev["desc"] = e["desc"]
                ev["direct"] = None if e["direct"]["type"] == "null" else {
                    "type": e["direct"]["type"], "optional": e["direct"]["optional"],
                    "desc": e["direct"]["desc"]}
                ev["reply"] = None if e["reply"]["type"] == "null" else {
                    "type": e["reply"]["type"], "desc": e["reply"]["desc"]}
                ev["named"] = [{"keyword": p["keyword"], "name": p["name"],
                                "type": p["type"], "optional": p["optional"],
                                "desc": p["desc"]} for p in e["named"]]
                for p in [ev["direct"], *ev["named"]]:
                    if p and p["type"] in enums:
                        p["values"] = [i["code"] for i in enums[p["type"]]]
            evs.append(ev)
        classes = []
        for cl in s["classes"]:
            # The plural entry (`windows`, every property 'c@#!') has no terms of its own.
            if cl["elements"] == [] and cl["properties"] and \
                    all(p[1] == "c@#!" for p in cl["properties"]):
                continue
            entry = {"name": cl["name"], "code": cl["code"],
                     "properties": [{"name": pn, "code": pc, "type": pt, "writable": rw,
                                     **({"desc": pd} if full else {})}
                                    for pn, pc, pt, pd, rw in cl["properties"]
                                    if pc != "c@#!"],
                     "elements": [{"class": ec, "forms": forms}
                                  for ec, forms in cl["elements"]]}
            inherits = [pt for pn, pc, pt, pd, rw in cl["properties"] if pc == "c@#^"]
            if inherits:
                entry["inherits"] = inherits[0]
            if full:
                entry["desc"] = cl["desc"]
            classes.append(entry)
        suite = {"name": s["name"], "code": s["code"], "events": evs}
        if full:
            suite["desc"] = s["desc"]
        if classes:
            suite["classes"] = classes
        if s["enums"]:
            suite["enums"] = [{"code": e["code"],
                               "values": [{"code": i["code"], "name": i["name"]}
                                          for i in e["items"]]} for e in s["enums"]]
        if s["comparisons"] and full:
            suite["comparisons"] = s["comparisons"]
        if len(s["events"]) != s["declared"]:
            suite["events_declared"] = s["declared"]
        out.append(suite)
    complete = not any(s["cut"] for s in suites)
    # A suite listed with no terms of its own is NOT empty: Inside Macintosh:
    # IAC ch. 8 - the program supports that whole standard suite, and the
    # scripting component takes its terms from 'aeut'. Visual Architect's
    # template lists reqd/core/misc/TEXT that way, and TCL 2.0 answers them
    # (Mac-59, count windows -> 3, 2026-12-09).
    whole = [{"code": s["code"], "name": s["name"]} for s in suites
             if not (s["events"] or s["classes"] or s["enums"] or s["comparisons"])]
    return {"suites": out, "complete": complete, "align": align, "whole_suites": whole}
