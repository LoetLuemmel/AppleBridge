"""The aete knowledge graph: relations ACROSS a guest's scriptable programs (phase 6 of the aete plan).

Design: docs/AETE_KNOWLEDGE_GRAPH.md. Built from the registry cache (aete_tools.load), stdlib only
(D-007), no guest traffic. A class CODE is a concept's identity and a name is local to a program:
FileMaker 3's "layout" is the 'ctbl' other programs call "table" (dev2019, 2026-12-10).

Three questions:
  concept(programs, term)       one concept across programs: names, containers, contents, reach
  path(program, target)         application -> class in one program, as a JSON object reference
  handoffs(programs, a, b)      A's event returns type T, B's event takes T - specific types first
"""
from collections import deque

import aete_tools as A

# Types that say nothing about what flows: an object specifier of any class, a blank code, none.
WILDCARDS = {"obj ", "    ", "null", "reco"}
# '****' ("anything") is kept, at a lower confidence: FileMaker 3's get data declares it and returned text live
# (2026-12-10) - without it the main path between object-model programs (get data -> set data) would vanish.
ANY = "****"
# Types a '****' on the other side is matched against: data worth handing over, not counters and flags.
ANY_MATCHES = ("alis", "fss ", "file", "PICT", "styl", "TEXT", "ctxt", "itxt", "utxt", "cstr", "list")
CONFIDENCE = ("declared", "one side open", "open")
# How much a matching type says about a hand-off: a file reference or a picture more than a number.
SPECIFIC = {"alis": 0, "fss ": 0, "file": 0, "PICT": 0, "styl": 1, "TEXT": 2, "ctxt": 2, "itxt": 2, "utxt": 2,
            "cstr": 2, "list": 3, "long": 4, "shor": 4, "doub": 4, "exte": 4, "magn": 4, "bool": 5, "enum": 5}
ROOT = "capp"


def _program_classes(program):
    """code -> {name, elements: [(code, forms)], inherits} for one program; a class declared twice (in two
    suites) is merged."""
    out = {}
    for _s, c in A._classes(program["model"]):
        cur = out.setdefault(c["code"], {"name": c["name"], "elements": [], "inherits": None})
        for el in c["elements"]:
            if all(el["class"] != e[0] for e in cur["elements"]):
                cur["elements"].append((el["class"], list(el["forms"])))
        inh = c.get("inherits") or next((pr["type"] for pr in c["properties"] if pr["code"] == "c@#^"), None)
        cur["inherits"] = cur["inherits"] or inh
    return out


def _elements(classes, code, seen=None):
    """A class's elements including those it inherits (the 'c@#^' parent's, transitively)."""
    seen = seen or set()
    if code in seen or code not in classes:
        return []
    seen.add(code)
    own = list(classes[code]["elements"])
    parent = classes[code]["inherits"]
    for el in _elements(classes, parent, seen) if parent else []:
        if all(el[0] != e[0] for e in own):
            own.append(el)
    return own


def _name(classes, code):
    return (classes.get(code) or {}).get("name") or A._std_name(code) or code


# ---- path ------------------------------------------------------------------------------------------------------

def path(program, target):
    """The shortest containment path from the application to `target` (name or code) in one program.
    -> {"steps": [{class, code, by}], "reference": JSON object reference, "alternatives": n} or raises ValueError.
    Programs without an application class reach their top classes from the application implicitly."""
    classes = _program_classes(program)
    voc = A.Vocabulary(program["model"])
    goal = voc.cls(target)
    tops = [ROOT] if ROOT in classes else []
    if not tops:                                      # no 'capp': the classes nobody contains are the top
        contained = {e[0] for c in classes for e in _elements(classes, c)}
        tops = [c for c in classes if c not in contained]
    if goal in tops:
        return {"steps": [], "reference": "null()" if goal == ROOT else {"class": _name(classes, goal), "index": 1},
                "alternatives": 0}
    # breadth-first over (class, via) from the application; every shortest path counted
    start = [(None, t) for t in tops] if ROOT not in classes else [(ROOT, ROOT)]
    prev, dist, count = {}, {}, {}
    q = deque()
    for _p, t in start:
        dist[t], count[t] = 0, 1
        q.append(t)
        if t != ROOT:
            prev[t] = (None, ["indx", "name"])
    while q:
        cur = q.popleft()
        for code, forms in _elements(classes, cur):
            if code not in dist:
                dist[code], count[code], prev[code] = dist[cur] + 1, count[cur], (cur, forms)
                q.append(code)
            elif dist[code] == dist[cur] + 1:
                count[code] += count[cur]
    if goal not in dist:
        raise ValueError(f"{_name(classes, goal)!r} ({goal}) is not reachable from the application in "
                         f"{program['name']}'s object model")
    steps, cur = [], goal
    while cur is not None and cur != ROOT:
        parent, forms = prev[cur]
        steps.append({"class": _name(classes, cur), "code": cur, "by": forms})
        cur = parent
    steps.reverse()
    ref = None
    for st in steps:
        key = {"index": 1} if "indx" in st["by"] or not st["by"] else (
            {"name": "<name>"} if "name" in st["by"] else {"id": "<id>"} if "ID  " in st["by"] else {"index": 1})
        ref = {"class": st["class"], **key, **({"of": ref} if ref else {})}
    return {"steps": steps, "reference": ref, "alternatives": count[goal] - 1}


# ---- concept ---------------------------------------------------------------------------------------------------

def concept(programs, term):
    """One concept (a class code, or a name any program gives it) across the programs that declare it."""
    t = term.strip()
    progs = A.distinct(programs)
    codes = set()
    for p in progs:
        for code, c in _program_classes(p).items():
            if code.strip().lower() == t.lower().strip() or c["name"].lower() == t.lower() or (
                    len(t) == 4 and code == t):
                codes.add(code)
    rows = []
    for code in sorted(codes):
        names, decl = {}, []
        for p in progs:
            classes = _program_classes(p)
            if code not in classes:
                continue
            names.setdefault(classes[code]["name"], []).append(p["creator"])
            try:
                reach = " > ".join(s["class"] for s in path(p, code)["steps"]) or "the application"
            except ValueError:
                reach = None
            containers = sorted({_name(classes, c) for c in classes if any(e[0] == code
                                                                          for e in _elements(classes, c))})
            decl.append({"program": p["name"], "creator": p["creator"], "name": classes[code]["name"],
                         "contains": [_name(classes, e[0]) for e in _elements(classes, code)],
                         "contained_in": containers, "reach": reach})
        rows.append({"code": code, "programs": len(decl), "names": {n: len(c) for n, c in names.items()},
                     "declared_by": decl})
    return rows


# ---- hand-offs -------------------------------------------------------------------------------------------------

# Roles. A '****' match means something only where the sending event READS data and the receiving argument TAKES
# data: FileMaker's do menu declares a '****' reply and "matched" Word's save ... in (2026-12-10) - noise.
READERS = {"core/getd", "core/dsiz", "misc/copy"}
READ_WORDS = ("get", "read", "copy", "export", "find", "search", "fetch", "list")
WRITERS = {("core/setd", "data"), ("core/crel", "data"), ("core/crel", "prdt"), ("aevt/odoc", "----"),
           ("aevt/pdoc", "----"), ("core/save", "kfil"), ("misc/past", "----"), ("misc/dosc", "----")}
WRITE_WORDS = ("data", "with data", "to", "text", "contents", "with properties", "file", "in")


def _reads(name, code):
    return code in READERS or name.lower().split()[0] in READ_WORDS if name.split() else False


def _writes(name, code, key, arg):
    return (code, key.strip() or key) in WRITERS or (code, key) in WRITERS or str(arg).lower() in WRITE_WORDS


def _signatures(program):
    """-> (produces, consumes): [(type, event name, code, reads)] and
    [(type, event name, code, argument, writes)]."""
    produces, consumes = [], []
    for _s, e in A._events(program["model"]):
        r = (e.get("reply") or {}).get("type")
        if r and r not in WILDCARDS:
            produces.append((r, e["name"], e["code"], _reads(e["name"], e["code"])))
        d = e.get("direct")
        if d and d["type"] not in WILDCARDS:
            consumes.append((d["type"], e["name"], e["code"], "direct", _writes(e["name"], e["code"], "----", "")))
        for p in e.get("named", []):
            if p["type"] not in WILDCARDS:
                consumes.append((p["type"], e["name"], e["code"], p["name"],
                                 _writes(e["name"], e["code"], p["keyword"], p["name"])))
    return produces, consumes


def handoffs(programs, source, target, limit=40):
    """What `source` can hand to `target`: (source's event returns T, target's event takes T), the most specific
    types first. Declared types only - a hypothesis until a call answers."""
    a, fa = A.pick(programs, source)
    b, fb = A.pick(programs, target)
    for prog, found, what in ((a, fa, source), (b, fb, target)):
        if prog is None:
            raise ValueError(f"{len(found)} programs match {what!r} - name one by creator code or path")
    produces, _ = _signatures(a)
    _, consumes = _signatures(b)
    out = []
    for t, name, code, reads in produces:
        for ct, cname, ccode, arg, writes in consumes:
            if t == ct and t != ANY:
                level, shown = 0, t
            elif (t == ANY and ct in ANY_MATCHES or ct == ANY and t in ANY_MATCHES) and (reads or writes):
                level, shown = 1, ct if t == ANY else t
            elif t == ANY and ct == ANY and reads and writes:
                level, shown = 2, ANY
            else:
                continue
            role = (0 if reads else 1) + (0 if writes else 1)     # a reader into a writer first
            out.append({"type": shown, "confidence": CONFIDENCE[level], "from": {"event": name, "code": code},
                        "to": {"event": cname, "code": ccode, "argument": arg}, "_rank": (level, role)})
    out.sort(key=lambda r: (r["_rank"][1], r["_rank"][0], SPECIFIC.get(r["type"], 3), r["type"],
                            r["from"]["event"], r["to"]["event"]))
    seen, uniq = set(), []
    for r in out:
        k = (r["type"], r["from"]["code"], r["to"]["code"], r["to"]["argument"])
        if k not in seen:
            seen.add(k)
            uniq.append({x: v for x, v in r.items() if x != "_rank"})
    by_level = {c: sum(1 for r in uniq if r["confidence"] == c) for c in CONFIDENCE}
    return {"from": {"program": a["name"], "creator": a["creator"]},
            "to": {"program": b["name"], "creator": b["creator"]},
            "types": sorted({r["type"] for r in uniq}, key=lambda t: (SPECIFIC.get(t, 3), t)),
            "count": len(uniq), "by_confidence": by_level, "handoffs": uniq[:limit]}
