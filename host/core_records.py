"""ABCore records on the host (legacy PoC P3, docs/LEGACY_POC.md): the CORE report and the 32-byte trace entries.

Pure functions over the daemon's text; no I/O. The mask bits and the trace layout are the INIT's
(mac/abcore/abcinit.a, slot table and Common), pinned against that source by tests/test_core_records.py.
"""
import struct

# mask bit -> (trap word, name); the order of abcinit.a's slot table
TRAPS = [(0xA913, "NewWindow"), (0xA914, "DisposeWindow"), (0xA97C, "GetNewDialog"), (0xA9A0, "GetResource"),
         (0xA93D, "MenuSelect"), (0xA816, "Pack8"), (0xA9F4, "ExitToShell"), (0xA9C9, "SysError"),
         (0xA122, "NewHandle"), (0xA11E, "NewPtr"), (0xAA45, "NewCWindow")]
BITS = {name.lower(): i for i, (_, name) in enumerate(TRAPS)}
BY_WORD = {w: name for w, name in TRAPS}
NEEDS_A5 = {"newhandle", "newptr"}          # recorded only while an A5 filter is set

# Pack8 = the Apple Event Manager; the selector in D0 names the call. Extracted from MPW's AIncludes (AEDataModel.a,
# AppleEvents.a, AEInteraction.a) on mbp2013 2026-12-10 - not from memory, which had five of fifteen wrong.
# Where a Key and a Param call share a selector the Param name is kept.
AE_SELECTORS = {
    0x011E: "AESetInteractionAllowed",
    0x0204: "AEDisposeDesc",
    0x0219: "AEResetTimer",
    0x021A: "AEGetTheCurrentEvent",
    0x021B: "AEProcessAppleEvent",
    0x021D: "AEGetInteractionAllowed",
    0x022B: "AESuspendTheCurrentEvent",
    0x022C: "AESetTheCurrentEvent",
    0x0405: "AEDuplicateDesc",
    0x0407: "AECountItems",
    0x040E: "AEDeleteItem",
    0x0413: "AEDeleteParam",
    0x0441: "AEManagerInfo",
    0x0500: "AEInstallSpecialHandler",
    0x0501: "AERemoveSpecialHandler",
    0x052D: "AEGetSpecialHandler",
    0x0603: "AECoerceDesc",
    0x0609: "AEPutDesc",
    0x0610: "AEPutParamDesc",
    0x061C: "AEInteractWithUser",
    0x0627: "AEPutAttributeDesc",
    0x0706: "AECreateList",
    0x0720: "AERemoveEventHandler",
    0x0723: "AERemoveCoercionHandler",
    0x0812: "AEGetParamDesc",
    0x0818: "AEResumeTheCurrentEvent",
    0x0825: "AECreateDesc",
    0x0826: "AEGetAttributeDesc",
    0x0828: "AESizeOfAttribute",
    0x0829: "AESizeOfParam",
    0x082A: "AESizeOfNthItem",
    0x091F: "AEInstallEventHandler",
    0x0921: "AEGetEventHandler",
    0x0A02: "AECoercePtr",
    0x0A08: "AEPutPtr",
    0x0A0B: "AEGetNthDesc",
    0x0A0F: "AEPutParamPtr",
    0x0A16: "AEPutAttributePtr",
    0x0A22: "AEInstallCoercionHandler",
    0x0B0D: "AEPutArray",
    0x0B14: "AECreateAppleEvent",
    0x0B24: "AEGetCoercionHandler",
    0x0D0C: "AEGetArray",
    0x0D17: "AESend",
    0x0E11: "AEGetParamPtr",
    0x0E15: "AEGetAttributePtr",
    0x100A: "AEGetNthPtr",
}


def mask_for(names):
    """['NewWindow', 'pack8'] or 'all' -> the CORE:ARM mask; raises ValueError naming what is unknown"""
    if names in ("all", ["all"]):
        return (1 << len(TRAPS)) - 1
    unknown = [n for n in names if n.lower() not in BITS]
    if unknown:
        raise ValueError("unknown trap(s) %s; known: %s" % (", ".join(unknown), ", ".join(n for _, n in TRAPS)))
    m = 0
    for n in names:
        m |= 1 << BITS[n.lower()]
    return m


def names_for(mask):
    return [name for i, (_, name) in enumerate(TRAPS) if mask & (1 << i)]


def parse_kv(line):
    """'a=1F;b=0' -> {'a': 0x1f, 'b': 0} (every value is hex)"""
    out = {}
    for kv in line.strip().split(";"):
        if "=" in kv:
            k, v = kv.split("=", 1)
            try:
                out[k] = int(v, 16)
            except ValueError:
                out[k] = v
    return out


def ostype(v):
    b = struct.pack(">I", v & 0xFFFFFFFF)
    return b.decode("mac_roman") if all(32 <= c < 127 for c in b) else "$%08X" % v


# Layout 4 (P5): a Pack8 entry carries the LAST three longs of the call's parameters (the first-pushed ones), and
# AEProcessAppleEvent the EventRecord with its message and where (event class and ID of a high-level event).
AE_EVENT_ARGS = {"AEInstallEventHandler": "installed", "AERemoveEventHandler": "removed",
                 "AEGetEventHandler": "looked up", "AECreateAppleEvent": "created"}


def ae_detail(call, a1, a2, a3):
    """the Apple Event a Pack8 entry is about: {'event': 'aevt/odoc', 'what': 'installed', ...} or {}"""
    if call == "AEProcessAppleEvent":
        return {"event": "%s/%s" % (ostype(a2), ostype(a3)), "what": "received", "detail": "%s/%s" % (ostype(a2), ostype(a3))}
    if call in AE_EVENT_ARGS:                 # (..., class, ID, x) pushed first -> a3 = class, a2 = ID
        out = {"event": "%s/%s" % (ostype(a3), ostype(a2)), "what": AE_EVENT_ARGS[call]}
        out["detail"] = out["event"] + (" handler $%X" % a1 if call != "AECreateAppleEvent" else "")
        return out
    if call == "AESend":
        return {"what": "sent", "detail": "send mode $%X" % a1}
    return {}


def decode_entry(raw):
    """32 bytes -> dict: seq, ticks, trap, call (the trap or the AE call), a5, ret, args, detail"""
    ticks, word, d0, a5, ret, a1, a2, a3, seq = struct.unpack(">IHHIIIIII", raw)
    name = BY_WORD.get(word, "$%04X" % word)
    e = {"seq": seq, "ticks": ticks, "trap": name, "trap_word": "$%04X" % word, "a5": "$%X" % a5,
         "return": "$%X" % ret, "args": ["$%X" % a1, "$%X" % a2, "$%X" % a3], "d0": "$%04X" % d0}
    e["call"] = name
    if name == "Pack8":
        e["call"] = AE_SELECTORS.get(d0, "Pack8 selector $%04X" % d0)
        e.update(ae_detail(e["call"], a1, a2, a3))
    elif name == "GetResource":
        e["detail"] = "%s %d" % (ostype(a1), struct.unpack(">h", struct.pack(">H", a2 & 0xFFFF))[0])
    elif name == "SysError":
        e["detail"] = "error %d" % struct.unpack(">h", struct.pack(">H", d0))[0]
    elif name in ("NewHandle", "NewPtr"):
        e["detail"] = "%d bytes" % a1
    elif name == "MenuSelect":
        e["detail"] = "at (%d,%d)" % (struct.unpack(">h", struct.pack(">H", a1 & 0xFFFF))[0],
                                      struct.unpack(">h", struct.pack(">H", a1 >> 16))[0])
    return e


def parse_trace(text):
    """TRACE:READ reply -> (header dict, [entries oldest first])"""
    lines = [ln for ln in text.replace("\r", "\n").split("\n") if ln.strip()]
    if not lines or "seq=" not in lines[0]:
        raise ValueError("not a TRACE reply: %r" % text[:80])
    entries = [decode_entry(bytes.fromhex(ln.strip())) for ln in lines[1:]]
    return parse_kv(lines[0]), entries
