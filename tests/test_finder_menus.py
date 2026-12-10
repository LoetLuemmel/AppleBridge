"""host/finder_menus.py: the Finder's menus by name, as the run-time ids it dispatches (Route B, defect 11).

The byte layouts are the measured ones: Finder 7.5 DE on the SE/30 (`fmnu`, live command table read with MEMREAD)
and Finder 9.2.2 on the G4 (`fmn2`), both 2026-12-10. Every expected id below was fired at the real machine and the
Finder acted on it (About, Show Clipboard, Close).

Run: python3 tests/test_finder_menus.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "host"))
import finder_menus as F  # noqa: E402


def _pstr(s):
    b = bytes([len(s)]) + s.encode("mac_roman")
    return b + (b"\0" if len(b) & 1 else b"")


def fmnu(rid, title, items):
    """items: (command, flags, key, name) - the Finder 7.x layout."""
    body = struct.pack(">HHII", 1, len(items) + 1, rid, 0) + _pstr(title)
    for cmd, flags, key, name in items:
        rec = cmd.encode() + struct.pack(">HBB", flags, ord(key) if key else 0, 0) + bytes([len(name)]) + name.encode("mac_roman")
        body += rec + (b"\0" if len(rec) & 1 else b"")
    return body


def fmn2(number, title, items):
    body = struct.pack(">HHIII", 1, len(items) + 1, number, 0, 0) + _pstr(title)
    for cmd, flags, key, name in items:
        rec = cmd.encode() + b"\0\0\0\0" + struct.pack(">HBB", flags, ord(key) if key else 0, 0) + bytes([len(name)]) + name.encode("mac_roman")
        body += rec + (b"\0" if len(rec) & 1 else b"")
    return body


# Literal bytes from the Finder 7.5 DE (fmnu 1251, the Apple menu: About's name is a run-time placeholder "p").
APPLE_75 = bytes.fromhex("00010003000004e300000000011461626f758005000001707878783000000000012d")
# Literal bytes from Finder 9.2.2 (fmn2 522).
APPLE_9 = bytes.fromhex("00010003000002030000000000000000011461626f7500000000810400001341626f75742054686973"
                        "20436f6d7075746572") + bytes.fromhex("787878300000000000000000012d")


def test_literal_resources_parse():
    a = F.parse(APPLE_75, "fmnu")
    assert a["number"] == 1251 and a["title"] == "\x14"
    assert [(i["item"], i["command"], i["name"]) for i in a["items"]] == [(1, "abou", "p"), (2, "xxx0", "-")]
    b = F.parse(APPLE_9, "fmn2")
    assert b["number"] == 0x203 and b["items"][0]["name"] == "About This Computer"


def _finder9():
    res = {"fmn2": [
        (522, None, APPLE_9),
        (523, None, fmn2(0x204, "File", [("cfol", 0xC006, "N", "New Folder"), ("sope", 0, "O", "Open"),
                                         ("spri", 0, "P", "Print"), ("mvts", 0, None, "Move To Trash"),
                                         ("clos", 0, "W", "Close Window")])),
        (524, None, fmn2(0x205, "Edit", [("undo", 0, "Z", "Undo"), ("xxx0", 0, None, "-"), ("cut ", 0, "X", "Cut"),
                                         ("copy", 0, "C", "Copy"), ("past", 0, "V", "Paste"), ("cler", 0, None, "Clear"),
                                         ("sela", 0, "A", "Select All"), ("shcl", 0, None, "Show Clipboard")])),
        (529, None, fmn2(0x203, "\x14", [("abou", 0, None, "Simple Finder About")])),   # a second set: ignored
    ]}
    return F.menus(res)


def test_finder9_ids_come_from_the_fmn2_header():
    kind, menus = _finder9()
    assert kind == "fmn2" and [m["menu_id"] for m in menus] == [256, 257, 258]
    hit = lambda **q: [(m["menu_id"], i["item"]) for m, i in F.find(menus, **q)]
    assert hit(command="abou") == [(256, 1)]                       # About This Computer, G4
    assert hit(name="show clipboard") == [(258, 8)]                # opened the clipboard, G4
    assert hit(title="File", name="Close Window") == [(257, 5)]    # closed it, G4


def _finder75():
    res = {"fmnu": [
        (1251, None, APPLE_75),
        (1252, None, fmnu(1252, "Ablage", [("new ", 0xC006, "N", "Neuer Ordner"), ("sope", 0x1006, "O", "Öffnen"),
                                           ("spri", 0x1002, "P", "Drucken"), ("clos", 0xC006, "W", "Schließen")])),
        (1253, None, fmnu(1253, "Bearbeiten", [("undo", 0, "Z", "Widerrufen"), ("xxx0", 0, None, "-"),
                                               ("cut ", 0, "X", "Ausschneiden"), ("copy", 0, "C", "Kopieren"),
                                               ("past", 0, "V", "Einsetzen"), ("cler", 0, None, "Löschen"),
                                               ("sela", 0, "A", "Alles auswählen"), ("xxx0", 0, None, "-"),
                                               ("shcl", 0, None, "Zwischenablage")])),
        (1255, None, fmnu(1255, "Spezial", [("clea", 0, None, "Aufräumen"), ("empt", 0, None, "Papierkorb entleeren"),
                                            ("xxx0", 0, None, "-"), ("seje", 0, "E", "Auswerfen"),
                                            ("sera", 0, None, "Volume löschen"), ("xxx0", 0, None, "-"),
                                            ("rest", 0x8100, None, "Neustart"), ("shut", 0x8104, None, "S")])),
        (1256, None, fmnu(1256, "Etikett", [("sscl", 0, None, "Ohne")])),
        (11030, None, fmnu(11030, "", [("abcd", 0, None, "popup")])),     # a popup menu: no title, not in the bar
    ]}
    return F.menus(res)


def _partition(table):
    """A fake Finder partition holding the live table's entries at their measured offsets (4CC +6, result +$12)."""
    out = bytearray(b"\xEE" * 64)
    for (menu, item), cmd in table.items():
        ent = bytearray(0x1C)
        ent[6:10] = cmd.encode()
        ent[0x12:0x16] = struct.pack(">I", menu << 16 | item)
        out += ent
    return bytes(out)


# The live table as read off the SE/30 (subset): Etikett is 260 and Spezial 261 although fmnu 1255 is Spezial.
LIVE_75 = {(256, 1): "abou", (257, 1): "new ", (257, 4): "clos", (258, 1): "undo", (258, 9): "shcl",
           (260, 1): "sscl", (261, 1): "clea", (261, 7): "rest", (261, 8): "shut"}


def test_finder75_ids_come_from_the_live_table_not_the_resource_order():
    kind, menus = _finder75()
    assert kind == "fmnu" and [m["resource"] for m in menus] == [1251, 1252, 1253, 1255, 1256]
    F.bind(menus, F.live_table(_partition(LIVE_75)))
    by_title = {m["title"]: m["menu_id"] for m in menus}
    assert by_title == {"\x14": 256, "Ablage": 257, "Bearbeiten": 258, "Spezial": 261, "Etikett": 260}, by_title
    hit = lambda **q: [(m["menu_id"], i["item"]) for m, i in F.find(menus, **q)]
    assert hit(command="abou") == [(256, 1)]                        # opened About This Macintosh, SE/30
    assert hit(name="Zwischenablage") == [(258, 9)]                 # opened the clipboard, SE/30
    assert hit(title="ablage", name="schließen") == [(257, 4)]      # closed both, SE/30
    assert hit(command="shut") == [(261, 8)]                        # never fired: the name is a placeholder
    assert hit(title="apple", command="abou") == [(256, 1)]


def test_a_menu_without_live_evidence_stays_unknown():
    kind, menus = _finder75()
    F.bind(menus, F.live_table(_partition({(256, 1): "abou"})))
    assert [m["menu_id"] for m in menus if m["title"] == "Ablage"] == [None]


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)
