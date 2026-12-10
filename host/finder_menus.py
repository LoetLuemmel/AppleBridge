"""The Finder's menus, by name, as the menu IDs it actually dispatches (Route B, 2026-12-10).

The Finder has no MENU resources. Finder 7.x builds its menus from `fmnu`, Finder 8/9 from `fmn2`, and both put them
in the menu bar under RUN-TIME IDs, 256 + the menu's position in the bar. After MenuSelect the Finder looks the result
up by that run-time ID and drops anything else without a sound, so an injected resource ID is received and ignored
(defect 11). How each Finder's run-time ID is found:

* `fmn2` (Finder 9.2.2, G4, measured): the resource header carries a menu number, $203 Apple, $204 File, $205 Edit,
  $206 View, $207 Window, $208 Special, in bar order - run-time ID = 256 + (number - $203). (256,1) opened About
  This Computer, (258,8) the clipboard, (257,5) closed it.
* `fmnu` (Finder 7.5 DE, SE/30, measured): the header numbers ($4E3..$4E8) do NOT follow the bar (Spezial $4E7 sits
  right of Etikett $4E8), so the run-time ID comes from the Finder's live command table, read with MEMREAD:
  `$1C`-byte entries, command 4CC at +6, menu result (menu << 16 | item) at +$12.

Some Finder 7.5 names are filled in at run time and the resource holds a placeholder (About is "p", Ausschalten
"S"): the command 4CC is the reliable key there (`abou`, `shut`).

Item numbers are the positions in the resource in both cases (checked against the live table: `clos` 4, `shcl` 9,
`rest` 7, `shut` 8 on the SE/30). Pure: bytes in, dicts out; the reading is done by mcp/tools.py.
"""

import re
import struct

FMN2_APPLE = 0x203          # fmn2 header number of the Apple menu; the bar follows in order
FIRST_RUNTIME_ID = 256
SEPARATOR = re.compile(r"^xx[x0-9][0-9x]$")      # 'xxx0', 'xx33', 'xxx8' ... are separators/placeholders
_CMD = re.compile(rb"[a-z][a-z0-9 ]{3}")


def parse(data, kind):
    """One `fmnu` or `fmn2` resource -> {'number', 'title', 'items': [{'item', 'command', 'name', 'key'}]}."""
    if len(data) < 14:
        raise ValueError("too short for a Finder menu resource")
    number = struct.unpack(">I", data[4:8])[0]
    p = 12 if kind == "fmnu" else 16
    tl = data[p]
    title = data[p + 1:p + 1 + tl].decode("mac_roman")
    p += 1 + tl
    p += p & 1
    items = []
    while p + 8 <= len(data):
        cmd = data[p:p + 4]
        p += 4 + (4 if kind == "fmn2" else 0)
        key = data[p + 2]
        p += 4
        nl = data[p] if p < len(data) else 0
        name = data[p + 1:p + 1 + nl].decode("mac_roman")
        p += 1 + nl
        p += p & 1
        items.append({"item": len(items) + 1, "command": cmd.decode("mac_roman"), "name": name,
                      "key": chr(key) if 32 < key < 127 else None})
    return {"number": number, "title": title, "items": items}


def menus(resources):
    """{type: [(id, name, bytes)]} (app_analyzer.read_all) -> (kind, [menu]) for the Finder's menu bar menus.
    Only header numbers that look like bar menus are kept (fmnu: the id itself; fmn2: $203..$20F); of several
    `fmn2` sets (Simple Finder has its own) the lowest resource ID per number wins."""
    if resources.get("fmn2"):
        kind, out = "fmn2", {}
        for rid, _n, data in sorted(resources["fmn2"]):
            try:
                m = parse(data, "fmn2")
            except (ValueError, IndexError):
                continue
            if FMN2_APPLE <= m["number"] <= FMN2_APPLE + 12 and m["number"] not in out:
                out[m["number"]] = dict(m, resource=rid, menu_id=FIRST_RUNTIME_ID + m["number"] - FMN2_APPLE)
        return kind, [out[k] for k in sorted(out)]
    if resources.get("fmnu"):
        out = []
        for rid, _n, data in sorted(resources["fmnu"]):
            try:
                m = parse(data, "fmnu")
            except (ValueError, IndexError):
                continue
            if m["number"] == rid and m["title"]:      # bar menus: own id in the header and a title; popups lack one
                out.append(dict(m, resource=rid, menu_id=None))
        return "fmnu", out
    return None, []


def live_table(partition):
    """The Finder 7.x run-time command table out of its partition bytes -> {command: {(menu, item), ...}}.
    Entries are found by shape: a lower-case 4CC whose menu result 12 bytes on has a menu of 256..271."""
    table = {}
    for m in _CMD.finditer(partition):
        i = m.start()
        if i < 6 or i + 0x10 > len(partition):
            continue
        mr = struct.unpack(">I", partition[i + 0xC:i + 0x10])[0]
        menu, item = mr >> 16, mr & 0xFFFF
        if FIRST_RUNTIME_ID <= menu < FIRST_RUNTIME_ID + 16 and 0 < item < 64:
            table.setdefault(m.group().decode(), set()).add((menu, item))
    return table


def bind(menu_list, table):
    """fmnu menus get their run-time ID from the live table: the menu all of its distinctive commands agree on,
    at their own item numbers. A menu with no such command (Inhalt is filled at run time) stays None."""
    for m in menu_list:
        votes = {}
        for it in m["items"]:
            if SEPARATOR.match(it["command"]):
                continue
            for menu, item in table.get(it["command"], ()):
                if item == it["item"]:
                    votes[menu] = votes.get(menu, 0) + 1
        if votes:
            best = max(votes.values())
            winners = [k for k, v in votes.items() if v == best]
            m["menu_id"] = winners[0] if len(winners) == 1 else None
    return menu_list


def _norm(s):
    return (s or "").strip().rstrip(".…").strip().lower()


def find(menu_list, title=None, name=None, command=None):
    """-> [(menu, item)] matching by item name and/or command 4CC, optionally within a menu title.
    The Apple menu's title is the apple character: title 'apple' names it."""
    out = []
    for m in menu_list:
        if title and _norm(m["title"]) != _norm(title) and not (_norm(title) == "apple" and m["title"] == "\x14"):
            continue
        for it in m["items"]:
            if SEPARATOR.match(it["command"]):
                continue
            if command and it["command"] != command:
                continue
            if name and _norm(it["name"]) != _norm(name):
                continue
            out.append((m, it))
    return out
