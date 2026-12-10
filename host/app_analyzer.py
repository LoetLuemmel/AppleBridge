"""What a program without a dictionary can still be made to do - phase 8 of the aete plan (2026-12-10).

2,159 of the 2,514 applications on dev2019 carry no 'aete' (the catalog, 2026-12-10): SimpleText, ResEdit,
Photoshop 2.5 and 3.0, Note Pad. For those, three layers below the dictionary are readable without touching
the program's code:

  1. SIZE   - is it high-level-event aware at all? Without the flag the Process Manager delivers it no
              Apple Event: nothing below can reach it except the menus.
  2. aedt   - MacApp's table from event (class, id) to command number: events the program HANDLES whether
              or not a dictionary says so (the article's "Extension" stage, statically).
  3. MENU / MBAR - every command a user can choose, with its menu id, item number and Command key: the
              route a wrapper takes - mac_menu(key=...) for a Command key, mac_menu_front(menu_id, item)
              (Route B) for the rest. mac_menu_front took numbers only; this is the by-name half it lacked.

Undeclared-but-handled events are also found dynamically (probe_events): an event the program has no handler
for answers errAEEventNotHandled (-1708) from the Apple Event Manager itself; anything else means a handler
ran. Only events that cannot change anything are probed - see SAFE_PROBES.

stdlib only (D-007).
"""
import aete
import aete_registry as R

HLE_AWARE = 0x0040          # SIZE flags: isHighLevelEventAware (IM Processes 1-55)
SIZE_FLAGS = (("acceptSuspendResumeEvents", 0x4000), ("canBackground", 0x1000),
              ("doesActivateOnFGSwitch", 0x0800), ("onlyBackground", 0x0400), ("getFrontClicks", 0x0200),
              ("is32BitCompatible", 0x0080), ("isHighLevelEventAware", HLE_AWARE),
              ("localAndRemoteHLEvents", 0x0020), ("isStationeryAware", 0x0010))
APPLE = "\uf8ff"               # the Apple menu's title, character $14 of Chicago
COMPRESSED = b"\xa8\x9f\x65\x72"
HIER = 0x1B                 # an item whose key is $1B has a submenu; its mark byte is the submenu's id

# Events probed by probe_events: without a direct object none of them can act, and none of them opens,
# quits, closes, saves, prints, creates or deletes. Measured on dev2019 (2026-12-10) what had to go:
# 'aevt'/'oapp' to a running SimpleText opened a new window; Note Pad handled 'aevt'/'odoc' (-1701) and then
# QUIT; 'ascr'/'gdte' is answered by AppleScript's system handler for every program (-192 for "no aete"), so
# it says nothing about the program. A system-wide handler (an osax) answers for every program too: an event
# class served by one is not probed.
SAFE_PROBES = (
    ("core", "getd", "get"),
    ("core", "setd", "set"),
    ("core", "cnte", "count"),
    ("core", "doex", "exists"),
    ("core", "gtei", "get event info"),
    ("misc", "dosc", "do script"),
    ("misc", "eval", "evaluate"),
)
CONTROL = ("zzzz", "zzzz")     # no program has a handler for it: what "not handled" looks like here
NOT_HANDLED = (-1708, -1717)   # errAEEventNotHandled, errAEHandlerNotFound


def read_all(send, path, wanted):
    """-> (meta, {type: [(id, name, bytes)]}, [(type, count)]) or None; every resource of each wanted type.
    The map is read once; names come from the map's name list."""
    got = R._range(send, path, 0, 16)
    if got is None:
        return None
    meta, head = got
    if len(head) < 16:
        return meta, {}, []
    data_off, map_off, _dl, map_len = (int.from_bytes(head[i:i + 4], "big") for i in (0, 4, 8, 12))
    got = R._range(send, path, map_off, map_len)
    if got is None or len(got[1]) != map_len:
        return None
    m = got[1]
    entries = aete.map_entries(m)
    names = _names(m)
    find = R._dcmp_finder(send, path, entries, data_off)
    out = {}
    for t in wanted:
        for rid, doff in entries.get(t, []):
            raw = R._resource_at(send, path, data_off + doff)
            out.setdefault(t, []).append((rid, names.get((t, rid)), R.expand(raw, find) if raw else None))
    return meta, out, sorted((t, len(v)) for t, v in entries.items())


def _names(m):
    """{(type, id): name} from a resource map's reference and name lists."""
    out = {}
    tl = int.from_bytes(m[24:26], "big")
    nl = int.from_bytes(m[26:28], "big")
    n = int.from_bytes(m[tl:tl + 2], "big") + 1
    for i in range(n):
        e = tl + 2 + i * 8
        if e + 8 > len(m):
            break
        code = m[e:e + 4].decode("mac_roman", "replace")
        count = int.from_bytes(m[e + 4:e + 6], "big") + 1
        ref = tl + int.from_bytes(m[e + 6:e + 8], "big")
        for j in range(count):
            r = ref + j * 12
            if r + 12 > len(m):
                break
            rid = int.from_bytes(m[r:r + 2], "big", signed=True)
            noff = int.from_bytes(m[r + 2:r + 4], "big")
            if noff != 0xFFFF and nl + noff < len(m):
                ln = m[nl + noff]
                out[(code, rid)] = m[nl + noff + 1:nl + noff + 1 + ln].decode("mac_roman", "replace")
    return out


def parse_size(b):
    if not b or len(b) < 2:
        return None
    f = int.from_bytes(b[:2], "big")
    out = {name: bool(f & bit) for name, bit in SIZE_FLAGS}
    if len(b) >= 10:
        out["preferred_kb"] = int.from_bytes(b[2:6], "big") // 1024
        out["minimum_kb"] = int.from_bytes(b[6:10], "big") // 1024
    return out


def parse_menu(b):
    """'MENU' -> {id, title, items: [{item, name, key, enabled, submenu}]}; separators are kept (name '-')."""
    if not b or len(b) < 15:
        return None
    mid = int.from_bytes(b[0:2], "big", signed=True)
    enable = int.from_bytes(b[10:14], "big")
    tl = b[14]
    title = b[15:15 + tl].decode("mac_roman", "replace")
    p, items, n = 15 + tl, [], 0
    while p < len(b) and b[p] != 0:
        ln = b[p]
        name = b[p + 1:p + 1 + ln].decode("mac_roman", "replace")
        p += 1 + ln
        if p + 4 > len(b):
            break
        _icon, key, mark, _style = b[p], b[p + 1], b[p + 2], b[p + 3]
        p += 4
        n += 1
        it = {"item": n, "name": name, "enabled": bool(enable & 1) and (n > 31 or bool(enable & (1 << n)))}
        if key == HIER:
            it["submenu"] = mark
        elif 32 < key < 127:
            it["key"] = chr(key)
        items.append(it)
    return {"id": mid, "title": APPLE if title == "\x14" else title, "items": items}


def parse_mbar(b):
    if not b or len(b) < 2:
        return []
    n = int.from_bytes(b[:2], "big")
    return [int.from_bytes(b[2 + 2 * i:4 + 2 * i], "big", signed=True) for i in range(n) if 4 + 2 * i <= len(b)]


def parse_aedt(b):
    """MacApp 'aedt': 12-byte records (event class, event id, command number), no count word."""
    if not b:
        return []
    out = []
    for i in range(0, len(b) - len(b) % 12, 12):
        cls, eid = b[i:i + 4].decode("mac_roman", "replace"), b[i + 4:i + 8].decode("mac_roman", "replace")
        out.append({"code": f"{cls}/{eid}", "command": int.from_bytes(b[i + 8:i + 12], "big", signed=True)})
    return out


def menus(res):
    """MENU + MBAR -> the menu bar in order (MBAR's), then any other MENU (submenus, popups)."""
    parsed = {}
    for rid, _n, b in res.get("MENU", []):
        m = parse_menu(b)
        if m:
            parsed[m["id"]] = m
    order = parse_mbar(res["MBAR"][0][2]) if res.get("MBAR") else []
    bar = [parsed[i] for i in order if i in parsed]
    rest = [m for i, m in sorted(parsed.items()) if i not in order]
    for m in bar:
        m["in_menu_bar"] = True
    return bar + rest


def route(menu, item):
    """How to choose one menu item from outside: the Command key if there is one, else Route B."""
    if item.get("key"):
        return {"tool": "mac_menu", "args": {"key": item["key"].lower()},
                "needs": "the program frontmost (launch_app / a click on its window)"}
    return {"tool": "mac_menu_front", "args": {"menu_id": menu["id"], "item": item["item"]},
            "needs": "the ABMenuInit extension installed (Route B) and the program frontmost; local emulator"}


def _norm(s):
    return (s or "").replace("\u2026", "").replace("...", "").strip().lower()


def find_items(menu_list, title, name):
    """Menu items by item text and (optionally) menu title, case and a trailing '\u2026'/'...' ignored.
    -> [(menu, item)]; more than one means ambiguous (ResEdit has two 'Color' menus and three 'Size')."""
    out = []
    for m in menu_list:
        if title and _norm(m["title"]) != _norm(title) and not (_norm(title) == "apple" and m["title"] == APPLE):
            continue
        for it in m["items"]:
            if _norm(it["name"]) == _norm(name):
                out.append((m, it))
    return out


def analyze(send, path):
    """-> the layers of one program, or {'error': ...}."""
    got = read_all(send, path, ("SIZE", "MENU", "MBAR", "aedt", "aete", "scsz"))
    if got is None:
        return {"error": "the daemon cannot read files in ranges (READFILE/R, 0.8d71)"}
    meta, res, types = got
    sizes = {rid: parse_size(b) for rid, _n, b in res.get("SIZE", [])}
    size = sizes.get(-1) or next(iter(sizes.values()), None)
    hle = bool(size and size.get("isHighLevelEventAware"))
    undecoded = [f"{t} {rid}" for t, lst in res.items() for rid, _n, b in lst if b and b[:4] == COMPRESSED]
    m = menus(res)
    for mm in m:
        if not mm["items"]:
            mm["runtime"] = "empty in the file: the program fills it at run time (fonts, windows, voices)"
    aedt = [e for _r, _n, b in res.get("aedt", []) for e in parse_aedt(b)]
    declared = []
    for _r, _n, b in res.get("aete", []):
        try:
            for s in aete.model(b)["suites"]:
                declared += [e["code"] for e in s["events"]]
        except Exception:                          # a malformed aete is reported by its own tools
            pass
    commands = [{"menu": mm["title"], "item": it["name"], **({"key": it["key"]} if it.get("key") else {}),
                 "route": route(mm, it)}
                for mm in m for it in mm["items"]
                if it["name"] not in ("-", "") and not it["name"].startswith("-") and not it.get("submenu")]
    return {"path": path, "type": meta.get("type"), "creator": meta.get("creator"),
            "resource_types": types, "size": size, "apple_events": hle,
            "dictionary": {"declared_events": sorted(set(declared)),
                           "dynamic": bool(res.get("scsz"))} if res.get("aete") or res.get("scsz") else None,
            "aedt": aedt, "menus": m, "menu_commands": commands,
            "menu_bar_known": bool(res.get("MBAR")),
            **({"undecoded": undecoded, "undecoded_why": "compressed with a 'dcmp' type 9: decoding runs it in "
                "Unicorn (the MCP server has it: uv run --with unicorn)"} if undecoded else {}),
            "verdict": verdict(hle, bool(declared), bool(aedt), len(commands))}


def verdict(hle, declared, aedt, n_menu):
    if declared:
        return "scriptable: it has a dictionary - mac_app_terminology / mac_ae_call"
    if hle and aedt:
        return "handles Apple Events without a dictionary: the aedt lists them - call them by code (mac_ae_call)"
    if hle:
        return ("receives Apple Events but declares none: probe_events finds what it handles; "
                f"its {n_menu} menu commands are reachable by name")
    return (f"deaf to Apple Events (SIZE without isHighLevelEventAware): only its {n_menu} menu commands "
            "reach it")


TIMEOUT, NO_PROCESS = -1712, -600


def classify_probe(status):
    """An AESEND outcome -> 'handled' | 'not handled' | 'no answer' | 'not running'."""
    if status in NOT_HANDLED:
        return "not handled"
    if status == TIMEOUT or status is None:
        return "no answer"
    if status == NO_PROCESS:
        return "not running"
    return "handled"


def probe_events(send_event, declared=()):
    """send_event(cls, id) -> status. The control first: a program that does not answer IT (busy in a modal,
    or deaf whatever its SIZE says - ResEdit 2.1.1 on dev2019, 2026-12-10) is reported as such and nothing
    else is sent. -> {control, events: [{code, name, outcome, status, declared}], undeclared_handled}"""
    c = send_event(*CONTROL)
    out = {"control": classify_probe(c), "control_status": c, "events": []}
    if out["control"] != "not handled":
        out["stopped"] = {"no answer": "the program does not answer an event it cannot have a handler for: "
                                       "busy in a modal dialog, or deaf to Apple Events whatever its SIZE says",
                          "not running": "the program is not running: launch_app first",
                          "handled": "the program answers even a nonsense event: it has a wildcard handler, "
                                     "and a probe cannot tell its handlers apart"}[out["control"]]
        return out
    for cls, eid, name in SAFE_PROBES:
        st = send_event(cls, eid)
        o = classify_probe(st)
        out["events"].append({"code": f"{cls}/{eid}", "name": name, "outcome": o, "status": st,
                              "declared": f"{cls}/{eid}" in declared})
        if o in ("not running", "no answer"):
            out["stopped"] = f"{cls}/{eid}: {o} - the program changed state; later events not sent"
            break
    out["undeclared_handled"] = [e["code"] for e in out["events"] if e["outcome"] == "handled" and not e["declared"]]
    return out
