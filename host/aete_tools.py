"""aete_tools.py - a guest's scriptable programs as a registry an agent can ask, and as MCP tools on demand.

Phase 4 of the aete roadmap (pit.390er.de, product-planning: "Was koennten wir mit dem Auslesen von AEte
Resourcen mehr erreichen?"): a program that describes itself in an 'aete' becomes a set of typed tools,
without AppleBridge being extended for it. Generating every event of every program at once would be ~5,800
tools across 527 programs on dev2019 - more than an agent can choose from - so there are two steps:

  * the REGISTRY answers questions across all programs (who understands `core/getd`, the object model of one
    program, which programs share a class, which take a script), from the cache mac_app_catalog and
    aete_dbf.py collect keep in ~/.applebridge/terminology/ - no guest is needed to ask;
  * ENABLING one program turns its events into tool definitions: a name, the aete's own description, an input
    schema from the declared types (enumerations become enums), and what is needed to send it. A call turns
    typed JSON arguments into the aedesc notation mac_send_apple_event takes (host/aedesc.py).

Object references are JSON, resolved against the program's own vocabulary (names or 4-char codes):
    {"class": "window", "index": 1}            {"class": "record", "every": true}
    {"class": "database", "name": "Kunden"}    {"class": "field", "name": "Ort", "of": {...}}
    {"class": "record", "id": 17}              {"property": "name", "of": {...}}
    {"class": "record", "whose": {"element": {"class": "cell", "name": "Ort"}, "=": "Muenchen"}, "of": {...}}
or a string, which is taken as aedesc notation as it stands. Pure: no network, no guest.
"""
import json
import time
import os
import re

TERM = os.path.expanduser("~/.applebridge/terminology")
TEXTS = ("TEXT", "ctxt", "cstr", "itxt", "utxt", "styl", "intl")
INTS = ("long", "shor", "magn")
NUMS = ("nmbr", "doub", "sing", "fixd", "exte", "comp")
NAME_MAX = 46            # Claude Code names a tool mcp__applebridge__<name>, at most 64 characters in all

# Classes and properties every object model may use without declaring them (Inside Macintosh: IAC, the Core
# suite), so a reference like {"class": "window", "index": 1} works in a program that lists only its own.
STANDARD_CLASSES = {"application": "capp", "window": "cwin", "document": "docu", "file": "file",
                    "item": "cobj", "text": "ctxt", "character": "cha ", "word": "cwor", "paragraph": "cpar",
                    "line": "clin", "selection": "csel", "insertion point": "cins"}
STANDARD_PROPS = {"name": "pnam", "class": "pcls", "index": "pidx", "bounds": "pbnd", "contents": "pcnt",
                  "selection": "sele", "visible": "pvis", "frontmost": "pisf", "id": "ID  "}


# ---- the registry --------------------------------------------------------------------------------------------

def load(port, term=TERM):
    """-> [program], one per catalogued file with a parsed terminology: path, name, creator, model."""
    cat_path = os.path.join(term, f"catalog-{port}.json")
    det_path = os.path.join(term, f"details-{port}.json")
    if not os.path.exists(det_path):
        return []
    details = json.load(open(det_path))
    files = json.load(open(cat_path)).get("files", {}) if os.path.exists(cat_path) else {}
    out = []
    for path, d in details.items():
        model = d.get("model")
        if not model or not model.get("suites") and not model.get("whole_suites"):
            continue
        entry = (files.get(path) or {}).get("entry") or {}
        out.append({"path": path, "name": path.split(":")[-1], "creator": entry.get("creator") or d.get("creator"),
                    "type": entry.get("type"), "model": model})
    return _with_live(out, port, term)


def live_path(port, term=TERM):
    return os.path.join(term, f"live-{port}.json")


def save_live(port, creator, name, model, term=TERM):
    """Keep what a RUNNING program answered to Get AETE (mac_ae_call): the Finder's file declares 13 events and no
    classes, the running Finder 34 and 31 - and every registry question should see the larger one."""
    p = live_path(port, term)
    try:
        rows = json.load(open(p))
    except (OSError, ValueError):
        rows = {}
    rows[creator] = {"name": name, "model": model, "fetched": time.strftime("%Y-%m-%dT%H:%M:%S")}
    os.makedirs(term, exist_ok=True)
    with open(p + ".tmp", "w") as fh:
        json.dump(rows, fh)
    os.replace(p + ".tmp", p)


def _with_live(programs, port, term):
    """Programs whose creator has a live vocabulary carry it instead of the file's, marked `live`; a running
    program the catalog never saw is added under `live:<creator>`."""
    try:
        rows = json.load(open(live_path(port, term)))
    except (OSError, ValueError):
        return programs
    seen = set()
    for p in programs:
        row = rows.get(p["creator"])
        if row:
            p["model"], p["live"] = row["model"], row["fetched"]
            seen.add(p["creator"])
    for crt, row in rows.items():
        if crt not in seen:
            programs.append({"path": f"live:{crt}", "name": row["name"], "creator": crt, "type": "APPL",
                             "model": row["model"], "live": row["fetched"]})
    return programs


def _local_first(paths):
    """The copy to report: a local volume beats a server volume, a shorter path beats a longer one."""
    return sorted(paths, key=lambda p: (p.startswith("AppleShare:"), len(p), p))[0]


def distinct(programs):
    """One program per creator and name: the same application lies on several volumes."""
    groups = {}
    for p in programs:
        groups.setdefault((p["creator"], p["name"].lower()), []).append(p)
    out = []
    for group in groups.values():
        best = _local_first([g["path"] for g in group])
        prog = next(g for g in group if g["path"] == best)
        out.append(dict(prog, copies=len(group)))
    return sorted(out, key=lambda p: p["name"].lower())


def find(programs, what):
    """Programs matching a creator code (exact), a path (exact) or a name (substring, case ignored)."""
    w = what.strip()
    exact = [p for p in programs if p["path"] == w or (p["creator"] or "") == w]
    if exact:
        return distinct(exact)
    return distinct([p for p in programs if w.lower() in p["name"].lower()])


# Installer VISE ('VIS3') puts the same two suites into every installer it builds - about 50 on dev2019 -
# so "FileMaker Pro" also named the FileMaker Pro 5.0v3 Updater, whose vocabulary is the installer's,
# not FileMaker's (2026-12-10).
INSTALLER_SUITES = {"reqd", "MVis"}


def installer_stub(program):
    """True when a program's whole vocabulary is the Installer VISE one."""
    codes = {s.get("code") for s in program["model"].get("suites", [])}
    return "MVis" in codes and codes <= INSTALLER_SUITES


def pick(programs, what):
    """The ONE program `what` names -> (program or None, every match). A name matching several is narrowed
    to the one whose name it is exactly, then to the one that is not an installer stub."""
    found = find(programs, what)
    if len(found) == 1:
        return found[0], found
    w = what.strip().lower()
    for keep in (lambda p: p["name"].lower() == w, lambda p: not installer_stub(p)):
        narrowed = [p for p in found if keep(p)]
        if len(narrowed) == 1:
            return narrowed[0], found
    return None, found


def _events(model):
    for s in model["suites"]:
        for e in s["events"]:
            yield s, e


def _classes(model):
    for s in model["suites"]:
        for c in s.get("classes", []):
            yield s, c


def _enums(model):
    return {e["code"]: e["values"] for s in model["suites"] for e in s.get("enums", [])}


def who_understands(programs, term):
    """Programs with an event whose code ('core/getd') or name ('get data') is `term`, or a class whose code or
    name is `term`. -> [{program, creator, path, matches}]"""
    t = term.strip().lower()
    out = []
    for p in distinct(programs):
        hits = [f"event {e['name']} ({e['code']})" for _s, e in _events(p["model"])
                if e["code"].lower() == t or e["name"].lower() == t]
        hits += [f"class {c['name']} ({c['code']})" for _s, c in _classes(p["model"])
                 if c["code"].lower() == t or c["name"].lower() == t]
        if hits:
            out.append({"program": p["name"], "creator": p["creator"], "path": p["path"],
                        "matches": sorted(set(hits))})
    return out


def script_doors(programs):
    """Programs that take a script as text: Do Script (misc/dosc) or an event named like it."""
    out = []
    for p in distinct(programs):
        doors = [f"{e['name']} ({e['code']})" for _s, e in _events(p["model"])
                 if e["code"] == "misc/dosc" or re.search(r"\b(do ?script|execute|evaluate|do ?command)\b",
                                                           e["name"], re.I)]
        if doors:
            out.append({"program": p["name"], "creator": p["creator"], "path": p["path"],
                        "doors": sorted(set(doors))})
    return out


def object_model(program):
    """One program's object model: per class its properties (settable or not), elements, and what it inherits."""
    classes = {}
    for _s, c in _classes(program["model"]):
        cur = classes.setdefault(c["code"], {"name": c["name"], "code": c["code"], "properties": [],
                                             "elements": [], "inherits": c.get("inherits")})
        cur["properties"] += [{"name": pr["name"], "code": pr["code"], "type": pr["type"],
                               "settable": pr["writable"]} for pr in c["properties"]
                              if pr["code"] != "c@#^"]
        cur["elements"] += [{"class": el["class"], "by": el["forms"]} for el in c["elements"]]
    names = {code: c["name"] for code, c in classes.items()}
    for c in classes.values():
        for el in c["elements"]:
            el["class_name"] = names.get(el["class"]) or _std_name(el["class"])
    return {"program": program["name"], "creator": program["creator"], "path": program["path"],
            "classes": list(classes.values()),
            "whole_suites": [s["code"] for s in program["model"].get("whole_suites", [])]}


def _std_name(code):
    return next((n for n, c in STANDARD_CLASSES.items() if c == code), None)


# ---- tool definitions ----------------------------------------------------------------------------------------

def slug(text, keep=24):
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return s[:keep].strip("_") or "x"


def default_alias(program):
    """A short tool prefix from the program's name: 'FileMaker Pro 3.0 45127017' -> 'filemaker'."""
    return slug(program["name"].split()[0] if program["name"].split() else program["name"], 14)


def _schema(ptype, values, enum_names, desc):
    s = {"description": desc} if desc else {}
    if values:
        names = [enum_names.get(v) or v.strip() for v in values]
        s.update(type="string", enum=names)
    elif ptype in TEXTS:
        s["type"] = "string"
    elif ptype in INTS:
        s["type"] = "integer"
    elif ptype in NUMS:
        s["type"] = "number"
    elif ptype == "bool":
        s["type"] = "boolean"
    elif ptype == "type":
        s["type"] = "string"
        s["description"] = (desc + " " if desc else "") + "(a class name or 4-character code)"
    else:
        s["description"] = (desc + " " if desc else "") + (
            f"[{ptype}] an object reference as JSON - {{\"class\": ..., \"index\"|\"name\"|\"id\"|\"every\"|"
            "\"whose\": ..., \"of\": {...}}, or {\"property\": ..., \"of\": {...}} - or aedesc notation as a "
            "string; a list for several")
    return s


def tool_specs(program, alias=None, port=None):
    """-> [spec] for one program: {name, description, inputSchema} plus `send`, what a call needs to build."""
    model, creator = program["model"], program["creator"]
    alias = slug(alias, 14) if alias else default_alias(program)
    enums = _enums(model)
    enum_names = {v["code"]: v["name"] for vals in enums.values() for v in vals}
    specs, used = [], set()
    for s, e in _events(model):
        base = f"{alias}_{slug(e['name'])}"
        name = base[:NAME_MAX]
        if name in used:                                  # 'open' in two suites: tell them apart by code
            name = f"{alias}_{slug(e['name'], 14)}_{slug(e['code'].replace('/', '_'), 9)}"[:NAME_MAX]
        if name in used:
            continue
        used.add(name)
        props, required, params = {}, [], []
        d = e.get("direct")
        if d:
            props["direct"] = _schema(d["type"], d.get("values"), enum_names, d.get("desc", ""))
            params.append({"arg": "direct", "key": "----", "type": d["type"], "values": d.get("values"),
                           "name": "direct"})
            if not d["optional"]:
                required.append("direct")
        for p in e.get("named", []):
            arg = slug(p["name"], 30)
            if arg in props:
                arg = f"{arg}_{slug(p['keyword'], 4)}"
            props[arg] = _schema(p["type"], p.get("values"), enum_names, p.get("desc", ""))
            params.append({"arg": arg, "key": p["keyword"], "type": p["type"], "values": p.get("values"),
                           "name": p["name"]})
            if not p["optional"]:
                required.append(arg)
        reply = (e.get("reply") or {}).get("type")
        desc = (e.get("desc") or e["name"]).strip()
        tail = (f" [Apple Event {e['code']} to {program['name']} ({creator}), suite {s['name']}; "
                + (f"returns {reply}" if reply else "declares no reply: check its effect") + "]")
        specs.append({"name": name, "description": (desc + tail)[:1000],
                      "inputSchema": {"type": "object", "properties": props, "required": required},
                      "event": e["name"], "suite": s["name"], "code": e["code"],
                      "send": {"creator": creator, "event_class": e["code"].split("/")[0],
                               "event_id": e["code"].split("/")[1], "params": params, "reply": reply,
                               "program": program["name"], "path": program["path"], "port": port}})
    return specs


# ---- one event by its terms (mac_ae_call, phase 5 of the aete plan) -------------------------------------------

# AppleScript's English for the standard events and keywords. A program's aete may name them otherwise - FileMaker 3
# calls core/getd "get data" and count's kocl "class" (2026-12-10) - while a caller says "get" and "each". Used only
# for a code the program actually declares.
STANDARD_EVENTS = {"get": "core/getd", "set": "core/setd", "count": "core/cnte", "make": "core/crel",
                   "delete": "core/delo", "exists": "core/doex", "close": "core/clos", "save": "core/save",
                   "move": "core/move", "duplicate": "core/clon", "open": "aevt/odoc", "print": "aevt/pdoc",
                   "quit": "aevt/quit", "run": "aevt/oapp", "do script": "misc/dosc"}
STANDARD_KEYWORDS = {"each": "kocl", "new": "kocl", "at": "insh", "with properties": "prdt", "with data": "data",
                     "as": "rtyp", "to": "data", "saving": "savo", "in": "kfil"}


def event_spec(program, event):
    """The spec of one event of `program`, named as a person would: its name ("count"), its code ("core/cnte"), or
    the generated tool's name. -> (spec, candidates): spec None when the name is unknown or ambiguous - 'open' is in
    the Required suite and often again in an application's own one, and guessing between them sends the wrong event."""
    specs = tool_specs(program)
    w = str(event).strip()
    if "/" in w and len(w) == 9:
        hit = [sp for sp in specs if sp["code"] == w]
        if hit:
            return hit[0], hit
    for match in (lambda sp: sp["event"].lower() == w.lower(),
                  lambda sp: slug(sp["event"]) == slug(w),
                  lambda sp: sp["name"] == w):                # a generated tool's whole name, never a tail of it
        hit = [sp for sp in specs if match(sp)]
        if len(hit) > 1 and len({sp["code"] for sp in hit}) == 1:
            # one event listed in two suites - the running Finder has aevt/odoc in the Required and the Standard
            # Suite (mbp2013, 2026-12-10). Not a choice between events: take the entry that declares the most.
            return max(hit, key=lambda sp: len(sp["send"]["params"])), hit
        if len(hit) == 1:
            return hit[0], hit
        if len(hit) > 1:
            return None, hit
    std = STANDARD_EVENTS.get(w.lower())
    hit = [sp for sp in specs if std and sp["code"] == std]
    if hit:
        return hit[0], hit
    req = required_spec(program, std or w)
    if req is not None:
        return req, [req]
    return None, []


# Every System 7 program that takes high-level events must handle these four (IM IAC 4-11); an aete need not
# list them - Netscape 3.04's does not, and quit was refused although Netscape quit at once (2026-12-10).
REQUIRED_SUITE = {"name": "Required Suite", "code": "reqd", "events": [
    {"name": "run", "code": "aevt/oapp", "direct": None, "named": [], "reply": None,
     "desc": "Open the application (the Finder's double-click)."},
    {"name": "open", "code": "aevt/odoc", "named": [], "reply": None,
     "direct": {"type": "alis", "optional": False, "desc": "the file(s) to open: a full Mac path or a list of them"},
     "desc": "Open documents."},
    {"name": "print", "code": "aevt/pdoc", "named": [], "reply": None,
     "direct": {"type": "alis", "optional": False, "desc": "the file(s) to print: a full Mac path or a list of them"},
     "desc": "Print documents."},
    {"name": "quit", "code": "aevt/quit", "direct": None, "named": [], "reply": None,
     "desc": "Quit the application."}]}


def required_spec(program, code):
    """The spec of a Required-suite event (`code` 'aevt/quit' or its name) for a program whose aete does not
    declare it, or None."""
    names = {e["name"]: e["code"] for e in REQUIRED_SUITE["events"]}
    code = names.get(str(code).strip().lower(), str(code).strip())
    if code not in names.values():
        return None
    shell = {"model": {"suites": [REQUIRED_SUITE]}, "creator": program["creator"], "name": program["name"],
             "path": program.get("path")}
    return next(sp for sp in tool_specs(shell) if sp["code"] == code)


def similar_events(program, event):
    """Events whose name shares a word with `event` - suggestions after a miss, not candidates for a guess."""
    words = set(slug(str(event)).split("_"))
    return [sp for sp in tool_specs(program) if words & set(slug(sp["event"]).split("_"))
            or str(event).lower() in sp["event"].lower()]


def arguments(spec):
    """What a call of this event takes, as a caller needs to see it after a refusal."""
    req = set(spec["inputSchema"]["required"])
    out = {}
    for p in spec["send"]["params"]:
        sch = spec["inputSchema"]["properties"].get(p["arg"], {})
        row = {"type": p["type"], "required": p["arg"] in req}
        if sch.get("enum"):
            row["values"] = sch["enum"]
        if sch.get("description"):
            row["desc"] = sch["description"][:160]
        out[p["arg"]] = row
    return out


def normalize_args(spec, args):
    """Accept an argument by its argument name, its own name as the aete spells it ("with data") or its
    4-character keyword; -> the argument names `parameters` expects."""
    by = {}
    for p in spec["send"]["params"]:
        by[p["arg"]] = p["arg"]
        by[slug(p.get("name") or p["arg"], 30)] = p["arg"]
        by[p["key"].strip()] = p["arg"]
        if p["key"] == "----":
            by["direct object"] = by["direct_object"] = "direct"
    for term, key in STANDARD_KEYWORDS.items():
        own = next((p["arg"] for p in spec["send"]["params"] if p["key"] == key), None)
        if own:
            by.setdefault(term, own)
            by.setdefault(slug(term, 30), own)
    out = {}
    for k, v in (args or {}).items():
        out[by.get(k, by.get(slug(str(k), 30), by.get(str(k).strip(), k)))] = v
    return out


# ---- arguments -> aedesc notation ----------------------------------------------------------------------------

def _quote(text):
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _code(c):
    """A 4-char code in notation: bare when plain, quoted otherwise."""
    c = c.ljust(4)[:4]
    return c.rstrip() if re.fullmatch(r"[A-Za-z][A-Za-z0-9]*\s*", c) else "'" + c + "'"


class Vocabulary:
    """Class and property names of one program, for resolving JSON object references."""

    def __init__(self, model):
        self.classes = dict(STANDARD_CLASSES)
        self.props = dict(STANDARD_PROPS)
        self.prop_types = {}                              # property code -> its declared type
        for _s, c in _classes(model):
            self.classes[c["name"].lower()] = c["code"]
            for pr in c["properties"]:
                self.props.setdefault(pr["name"].lower(), pr["code"])
                self.prop_types.setdefault(pr["code"].ljust(4), pr.get("type", ""))
        self.enums = _enums(model)
        self.enum_codes = {v["name"].lower(): v["code"] for vals in self.enums.values() for v in vals}

    def prop_values(self, what):
        """The enumerated values a property declares (its type is an enumeration), or None."""
        try:
            code = self.prop(what).ljust(4)
        except ValueError:
            return None, None
        t = self.prop_types.get(code, "")
        vals = self.enums.get(t) or self.enums.get(t.ljust(4)) or self.enums.get(t.strip())
        return t, ([v["code"] for v in vals] if vals else None)

    def cls(self, what):
        return self._resolve("class", str(what), self.classes)

    def prop(self, what):
        return self._resolve("property", str(what), self.props)

    @staticmethod
    def _resolve(kind, w, table):
        """A name of the vocabulary, a code it declares, or exactly 4 characters. "row" is none of these in
        FileMaker 3 (its class is "record", crow): passed on as a code it would fail on the guest, silently.
        An UPPER-CASE 4-character code is a code even when it folds to a name: "TEXT" is the file type, not the
        class "text" ('ctxt') - ClarisWorks' save `as` "TEXT" wrote a ClarisWorks file instead (2026-12-16)."""
        if len(w) == 4 and w == w.upper() and w != w.lower() and w not in table:
            return w
        if w.lower() in table:
            return table[w.lower()]
        if w.ljust(4) in {c.ljust(4) for c in table.values()} or len(w) == 4:
            return w.ljust(4)
        near = sorted(n for n in table if w.lower() in n or n in w.lower())[:6]
        raise ValueError(f"unknown {kind} {w!r} in this program's vocabulary"
                         + (f" - did you mean {', '.join(near)}?" if near else "")
                         + " (names or 4-character codes)")


SELECTORS = ("index", "name", "id", "every", "whose")


def objref(ref, voc):
    """A JSON object reference -> aedesc notation (an object specifier)."""
    if isinstance(ref, str):
        return ref                                        # notation as it stands
    if not isinstance(ref, dict):
        raise ValueError(f"an object reference is a JSON object or a string, not {ref!r}")
    frm = objref(ref["of"], voc) if ref.get("of") is not None else "null()"
    if "property" in ref:
        return f"obj{{want:type(prop), form:prop, seld:type({_code(voc.prop(ref['property']))}), from:{frm}}}"
    if "class" not in ref:
        raise ValueError("an object reference needs \"class\" (or \"property\")")
    want = _code(voc.cls(ref["class"]))
    # One selector per reference. "every" and "whose" together sent "every record" and dropped the filter
    # without a word (FileMaker 3, dev2019, 2026-12-10: 4 recipes back instead of 2) - refuse instead.
    chosen = [k for k in SELECTORS if k in ref and not (k == "every" and ref[k] is False)]
    if len(chosen) > 1:
        raise ValueError(f"an object reference takes ONE of {', '.join(SELECTORS)}, not {' and '.join(chosen)}"
                         + (" - a whose clause already selects every matching element: leave out every"
                            if {"every", "whose"} <= set(chosen) else ""))
    if ref.get("every"):
        form, seld = "indx", "abso(\u00ab616C6C20\u00bb)"        # 'all ' - the form that worked in FileMaker 3
    elif "index" in ref:
        form, seld = "indx", str(int(ref["index"]))
    elif "name" in ref:
        form, seld = "name", _quote(ref["name"])
    elif "id" in ref:
        form, seld = "ID  ", (str(ref["id"]) if isinstance(ref["id"], int) else _quote(ref["id"]))
    elif "whose" in ref:
        form, seld = "test", whose(ref["whose"], voc)
    else:
        raise ValueError("an object reference needs one of index, name, id, every, whose")
    form = _code(form)
    return f"obj{{want:type({want}), form:{form}, seld:{seld}, from:{frm}}}"


COMPARE = {"=": "=   ", "<": "<   ", ">": ">   ", "<=": "<=  ", ">=": ">=  ", "contains": "cont",
           "begins with": "bgwt", "ends with": "ends"}


def whose(test, voc):
    """A test -> notation. JSON: {"element": {"class": "cell", "name": "Ort"}, "=": "Muenchen"} or
    {"property": "name", "contains": "x"} - the element or property OF EACH candidate (exmn()), one operator of
    COMPARE, the value. A string is notation as it stands (FileMaker 3, 2026-12-09: cmpd + exmn())."""
    if isinstance(test, str):
        return test
    ops = [k for k in test if k in COMPARE]
    if len(ops) != 1:
        raise ValueError(f"a whose test needs exactly one operator of {', '.join(COMPARE)}")
    op = ops[0]
    if "element" in test:
        lhs = objref(dict(test["element"], of="exmn()"), voc)
    elif "property" in test:
        lhs = objref({"property": test["property"], "of": "exmn()"}, voc)
    else:
        raise ValueError("a whose test names an \"element\" or a \"property\" of each candidate")
    rhs = test[op]
    rhs = str(rhs) if isinstance(rhs, int) and not isinstance(rhs, bool) else _quote(rhs)
    return f"cmpd{{relo:enum({_code(COMPARE[op])}), obj1:{lhs}, obj2:{rhs}}}"


FILE_TYPES = {"alis", "fss", "file"}                     # alias, FSSpec, AppleScript's file specification
_NOTATION_STARTS = ("file(", "alias(", "alis(", "fss", "'", "obj{")


def is_path(v):
    """A full Mac path ("Vol:Folder:Name") as a caller writes it - not notation."""
    return (isinstance(v, str) and ":" in v and not v.startswith(":")
            and not v.lstrip().startswith(_NOTATION_STARTS) and "\u00ab" not in v)


def value(v, ptype, values, voc):
    """One argument -> notation, by its declared type."""
    if isinstance(v, list):
        return "[" + ", ".join(value(x, ptype, values, voc) for x in v) + "]"
    if values:
        code = voc.enum_codes.get(str(v).lower())
        if code is None and str(v).ljust(4)[:4] in [c.ljust(4) for c in values]:
            code = str(v).ljust(4)[:4]
        if code is None:
            raise ValueError(f"{v!r} is not one of the declared values")
        return _code(code)
    if ptype == "type":
        return f"type({_code(voc.cls(v))})"
    if (ptype.strip() in FILE_TYPES or ptype == "obj ") and is_path(v):
        # an object reference given as a full path is a file too: the Finder's own "open" (Standard Suite) takes
        # 'obj ', and a bare path is no notation at all - it went out as '----':MeinMac:AppleBridge: (2026-12-10)
        # The daemon resolves the path (0.8d77): System 7.6.1's AEM has no TEXT -> alias coercion. An FSSpec,
        # which the AEM coerces to an alias when the program asks for one (Toast's compare, 2026-12-10), and
        # which may name a file that does not exist yet (a save destination).
        return f"file({_quote(v)})"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return _quote(repr(v))                            # the notation has no reals; the AEM coerces text
    if isinstance(v, dict):
        return objref(v, voc)
    if ptype in TEXTS or ptype in ("****", "null") or ptype in INTS + NUMS:
        return _quote(v)
    return objref(v, voc)                                 # 'obj ', an application class: notation as given


def parameters(spec, args, model):
    """Typed JSON arguments of one call -> the `parameters` string for mac_send_apple_event."""
    voc = Vocabulary(model)
    parts = []
    known = {p["arg"] for p in spec["send"]["params"]}
    extra = set(args) - known
    if extra:
        raise ValueError(f"unknown argument(s): {', '.join(sorted(extra))}")
    target = args.get("direct")
    for p in spec["send"]["params"]:
        if p["arg"] in args and args[p["arg"]] is not None:
            ptype, values = p["type"], p.get("values")
            if (spec["code"] == "core/setd" and p["key"] == "data" and isinstance(target, dict)
                    and "property" in target and ptype.strip() in ("****", "")):
                # set's data is typed '****'; the property says what it takes. Toast's "user interaction" is an
                # enumeration: "not allowed" sent as text was no value it knows (2026-12-10).
                ptype2, values2 = voc.prop_values(target["property"])
                if values2:
                    ptype, values = ptype2, values2
                elif ptype2 and ptype2.strip() in FILE_TYPES:
                    ptype = ptype2
            parts.append(f"{_code(p['key'])}:{value(args[p['arg']], ptype, values, voc)}")
    missing = [r for r in spec["inputSchema"]["required"] if r not in args]
    if missing:
        raise ValueError(f"missing required argument(s): {', '.join(missing)}")
    return ", ".join(parts)


def shared_classes(programs, code_or_name):
    """Programs that declare the same class (by 4-char code or name): the join across programs."""
    t = code_or_name.strip().lower()
    out = []
    for p in distinct(programs):
        hit = [c for _s, c in _classes(p["model"]) if c["code"].lower() == t or c["name"].lower() == t]
        if hit:
            out.append({"program": p["name"], "creator": p["creator"], "class": hit[0]["name"],
                        "code": hit[0]["code"], "properties": len(hit[0]["properties"]),
                        "elements": [e["class"] for e in hit[0]["elements"]]})
    return out


def programs_list(programs, contains=None):
    """One line per distinct scriptable program: name, creator, events, classes, copies."""
    out = []
    for p in distinct(programs):
        if contains and contains.lower() not in p["name"].lower():
            continue
        out.append({"program": p["name"], "creator": p["creator"], "path": p["path"], "copies": p["copies"],
                    "events": sum(1 for _ in _events(p["model"])),
                    "classes": sum(1 for _ in _classes(p["model"]))})
    return out
