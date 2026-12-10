"""The ABCore trace recorder (legacy PoC P3): the INIT's slot table and Common, the daemon's TRACE verb, the host
decoder (host/core_records.py) and mac_trace.

Pinned here:
  - the INIT's slot table (trap word, mask bit, kind) is exactly core_records.TRAPS, in order, and kNTraps counts it;
  - Common's stack offsets: before the SR push GetResource's type is at 30(SP); after it the type is at 32(SP), the
    id at 30(SP), the return address at 26(SP) - one wrong offset records the wrong thing in every entry;
  - Common returns through the real address in the slot with the caller's A0 restored, and calls no trap;
  - the Apple Event selectors are MPW's (spot checks against AEDataModel.a / AppleEvents.a / AEInteraction.a);
  - a TRACE reply decodes; mac_trace arms the default set (no NewHandle/NewPtr), refuses an old daemon or host.

Run: python3 tests/test_core_records.py
"""
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "host"))
import core_records as C  # noqa: E402
from mcp import tools as T  # noqa: E402

INIT = open(os.path.join(ROOT, "mac", "abcore", "abcinit.a")).read()
VERBS = open(os.path.join(ROOT, "mac", "src", "core_verbs.c")).read()


def common():
    return INIT[INIT.index("\nCommon\n"):INIT.index("* ---- one stub per trap")]


def test_slot_table_is_the_decoders():
    slots = re.findall(r"^Sl\w+\s+DC\.W\s+\$([0-9A-F]{4}),(\d+),(\d+),St\w+-Blob", INIT, re.M)
    assert [(int(w, 16), int(bit)) for w, bit, _ in slots] == [(w, i) for i, (w, _) in enumerate(C.TRAPS)]
    kinds = {C.TRAPS[int(bit)][1]: int(k) for _, bit, k in slots}
    assert kinds["GetResource"] == 4 and kinds["NewHandle"] == 3 and kinds["NewPtr"] == 3
    assert kinds["Pack8"] == 8                         # kKindAE: the last three parameter longs (P5)
    assert all(k == 0 for n, k in kinds.items() if n not in ("GetResource", "NewHandle", "NewPtr", "Pack8"))
    assert "kKindLate" not in INIT          # re-heading from an application cannot be global (2026-12-10)
    assert re.search(r"^SlNewCWin\s+DC\.W.*\n\s+DC\.L\s+0\s*\n\s+DC\.W\s+0\b", INIT, re.M)   # 0-terminated
    assert re.search(rf"kNTraps\s+EQU\s+{len(slots)}\b", INIT)
    for name in re.findall(r"^Sl(\w+)\s+DC\.W", INIT, re.M):            # every slot has its stub, and back
        assert re.search(rf"^St{name}\s+MOVE\.L\s+A0,-\(SP\)\s*\n\s+LEA\s+Sl{name}\(PC\),A0\s*\n\s+BRA\s+Common", INIT, re.M), name


def test_common_offsets():
    c = common()
    filt = c[c.index("\nFiltered\n"):c.index("\nRecord\n")]
    rec = c[c.index("\nRecord\n"):]
    assert "MOVEM.L D0-D2/A1-A2,-(SP)" in c                          # 20 bytes over the stub's A0
    assert "MOVE.L  30(SP),D1" in filt                                 # type, before SR is pushed
    assert rec.index("MOVE    SR,-(SP)") < rec.index("MOVE.L  26(SP),(A2)+")
    assert "MOVE.L  32(SP),(A2)+" in rec and "MOVE.W  30(SP),(A2)+" in rec   # type, id after the SR push
    assert "MOVE.W  4(SP),(A2)+" in rec                                # the caller's D0.w (saved D0 at 2(SP))
    assert "MOVE.L  22(SP),(A2)+" in rec                               # the caller's A0 (above the 20-byte MOVEM)


def test_common_returns_through_the_real_trap_and_calls_none():
    c = common()
    tail = c[c.index("\nOut\n"):]
    assert [ln.split(";")[0].strip() for ln in tail.strip().splitlines()[1:6]] == [
        "MOVEM.L (SP)+,D0-D2/A1-A2", "MOVE.L  8(A0),-(SP)", "MOVEA.L 4(SP),A0", "MOVE.L  (SP)+,(SP)", "RTS"]
    assert not re.search(r"DC\.W\s+t\w+|_[A-Z]\w+\s*$", c, re.M)       # no trap inside the recorder
    assert "ORI     #$0700,SR" in c and "MOVE    (SP)+,SR" in c


def test_patches_keep_the_real_address_before_going_live():
    loop = INIT[INIT.index("\nPatchOne\n"):INIT.index("\nPatchNext\n")]
    for get, setw in (("tGetToolTrap", "tSetToolTrap"), ("tGetOSTrap", "tSetOSTrap")):
        assert loop.index(get) < loop.index("MOVE.L  A0,8(A1)", loop.index(get)) < loop.index(setw)
    assert INIT.index("DC.W    tHWPriv") < INIT.index("PatchOne")    # flushed before the first jump into the blob


def test_ae_selectors_are_mpws():
    for sel, name in ((0x091F, "AEInstallEventHandler"), (0x021B, "AEProcessAppleEvent"), (0x0D17, "AESend"),
                      (0x0B14, "AECreateAppleEvent"), (0x0812, "AEGetParamDesc"), (0x0204, "AEDisposeDesc")):
        assert C.AE_SELECTORS[sel] == name, (hex(sel), C.AE_SELECTORS.get(sel))


def entry(word, d0=0, a5=0x7B4495C, ret=0x7AE1238, args=(0, 0, 0), seq=1, ticks=100):
    return struct.pack(">IHHIIIIII", ticks, word, d0, a5, ret, *args, seq)


def test_decode():
    e = C.decode_entry(entry(0xA816, d0=0x091F))
    assert e["trap"] == "Pack8" and e["call"] == "AEInstallEventHandler" and e["a5"] == "$7B4495C"
    e = C.decode_entry(entry(0xA9A0, args=(0x444C4F47, 0xFFFF, 0)))
    assert e["call"] == "GetResource" and e["detail"] == "DLOG -1"
    e = C.decode_entry(entry(0xA9C9, d0=0xFFFF))
    assert e["detail"] == "error -1"
    e = C.decode_entry(entry(0xA93D, args=(0x00140064, 0, 0)))
    assert e["detail"] == "at (100,20)"                                 # Point = v (high word), h (low word)


def test_parse_trace():
    text = "seq=2;head=2;entries=100;dropped=0;armed=FF;a5filter=0\r" + entry(0xA913, seq=1).hex().upper() + "\r" \
        + entry(0xA914, seq=2).hex().upper() + "\r"
    head, es = C.parse_trace(text)
    assert head["entries"] == 256 and head["armed"] == 0xFF and [e["seq"] for e in es] == [1, 2]
    assert [e["trap"] for e in es] == ["NewWindow", "DisposeWindow"]


def test_masks():
    assert C.mask_for(["NewWindow", "pack8"]) == 0x21 and C.mask_for("all") == 0x7FF
    assert C.names_for(0x21) == ["NewWindow", "Pack8"]
    try:
        C.mask_for(["NewWindoe"])
        raise AssertionError("an unknown name must be refused")
    except ValueError as e:
        assert "NewWindoe" in str(e)


def test_daemon_trace_verb():
    body = VERBS[VERBS.index("Boolean TraceVerb("):]
    assert body.index("CoreBlock(conn)") < body.index("ring = *(unsigned char **)(b + 12)")
    assert "#define kTraceMaxOut 128L" in VERBS and "max = kTraceMaxOut" in body
    assert "*(unsigned long *)(b + 36) = v" in body                    # FILTER writes the A5 filter
    assert "if (seq == 0 || seq <= from) continue" in body


def test_daemon_does_not_rehead_from_an_application():
    assert "ReheadLate" not in VERBS and "SetToolTrapAddress" not in VERBS and "0xE00UL" not in VERBS


def test_every_routed_verb_branch_answers_its_own_reply():
    """host_server's verb chain: a branch that sends a verb must also set `out`, or the control port answers the
    PREVIOUS command's reply. P2 inserted the CORE branch between MEMREAD's two lines and so cut MEMREAD's `out`
    off; TRACE then went live without one too (found 2026-12-10: TRACE:READ answered PROCLIST's text)."""
    src = open(os.path.join(ROOT, "host", "host_server.py")).read().splitlines()
    bad, i = [], 0
    while i < len(src):
        m = re.match(r"^(\s*)(?:if|elif) cmd\b", src[i])
        if not m:
            i += 1
            continue
        ind, j = len(m.group(1)), i + 1
        while j < len(src) and (not src[j].strip() or len(src[j]) - len(src[j].lstrip()) > ind):
            j += 1
        body = src[i + 1:j]
        if any("server.send_raw(" in ln for ln in body) and not any(re.match(r"\s*out\s*=", ln) for ln in body):
            bad.append("%d: %s" % (i + 1, src[i].strip()[:70]))
        i += 1
    assert not bad, bad


DAEMON_A5 = 0x7B22B78


class Guest:
    def __init__(self, build="0.8d80", hostfeat="cliptype,setclock,memread,core,trace"):
        self.build, self.hostfeat, self.sent, self.armed, self.launched = build, hostfeat, [], 0, False

    def is_connected(self):
        return True

    def send_command(self, command, timeout=30.0):
        if command == "MACSTATUS":
            return 0, f"host_connected=1;hostfeat={self.hostfeat};build={self.build}", ""
        self.sent.append(command)
        if command.startswith("CORE:ARM:"):
            self.armed = int(command[9:], 16)
        if command.startswith("CORE"):
            return 0, f"block=4154;version=2;armed={self.armed:X};seq=1;ring=198200;entries=100;head=1;dropped=0;" \
                      "crashseq=0;slots=19A200;a5filter=0;vbr=0;flags=2;orig=4200\r", ""
        if command.startswith("TRACE:READ:"):
            if self.launched:          # the daemon loads CODE 0 under its own A5, then the app's CODE 1 under its A5
                return 0, "seq=2;head=2;entries=100;dropped=0;armed=8;a5filter=0\r" \
                    + entry(0xA9A0, a5=DAEMON_A5, args=(0x434F4445, 0, 0), seq=1).hex() + "\r" \
                    + entry(0xA9A0, a5=0x67E4120, args=(0x434F4445, 1, 0), seq=2).hex() + "\r", ""
            return 0, "seq=1;head=1;entries=100;dropped=0;armed=FF;a5filter=0\r" + entry(0xA913).hex() + "\r", ""
        if command.startswith("MEMREAD:904:4"):
            return 0, "addr=904;len=4;mmu=32;ramtop=7C00000;rom=40800000:100000\r%08X\r" % DAEMON_A5, ""
        if command.startswith("LAUNCH:"):
            self.launched = True
        return 0, "", ""


def run(guest, **kw):
    keep = T.get_connection
    T.get_connection = lambda: guest
    try:
        return T.mac_trace(**kw)
    finally:
        T.get_connection = keep


def test_mac_trace_arms_the_default_set_and_reads():
    g = Guest()
    r = run(g, action="arm")
    assert r["success"] and "CORE:ARM:4FF" in g.sent and "NewHandle" not in r["armed"], r
    r = run(g, action="arm", traps=["NewWindow"], a5="$7B4495C")
    assert g.sent[-3:-1] == ["TRACE:FILTER:7B4495C", "CORE:ARM:1"], g.sent
    r = run(g, action="read")
    assert r["success"] and r["entries"][0]["trap"] == "NewWindow" and r["next_from"] == 1, r


def test_mac_trace_app_launches_and_filters_on_its_a5():
    g = Guest()
    r = run(g, action="arm", app="MeinMac:SimpleText", traps=["NewCWindow"])
    assert r["success"], r
    i = g.sent.index("LAUNCH:MeinMac:SimpleText")
    assert g.sent[i - 1] == "CORE:ARM:8"                         # GetResource only, for the launch
    assert "TRACE:FILTER:67E4120" in g.sent[i:]                  # the app's A5, not the daemon's
    assert g.sent.index("TRACE:FILTER:67E4120") < g.sent.index("CORE:ARM:400")


def test_mac_trace_refuses_old_daemon_and_host():
    r = run(Guest(build="0.8d79"), action="status")
    assert not r["success"] and "0.8d80" in r["error"]
    g = Guest(hostfeat="cliptype,setclock,memread,core")
    r = run(g, action="status")
    assert not r["success"] and not g.sent


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except (AssertionError, ValueError, KeyError, IndexError, AttributeError) as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e!r}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
