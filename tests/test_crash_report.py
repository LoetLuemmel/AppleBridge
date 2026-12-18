"""ABCore exception capture (legacy PoC P4): the INIT's handler and vector table, the daemon's CRASH verb, the host
decoder (host/crash_report.py) and mac_crash_report.

Pinned here:
  - the record the INIT writes and the decoder reads are the same layout (offsets 76 SSP, 80 SR, 82 PC, 88 A5, 92 name,
    124 frame + stack, 316 code, 380 jump table, 892 A6 chain, 956 count) - checked against a REAL record captured on
    mbp2013 (FaultLab key 1, 2026-12-10: zero divide at CODE 4 +$D8, `divs.w`);
  - the chain into the original handler: the frame's format word at 18(SP), VecTab-4 indexed by the vector offset,
    the original in the room at 4(SP) - one wrong offset sends every exception of the machine to the wrong place;
  - the shutdown procedure exists, is installed with ShutDwnInstall, disarms and restores the boot-time originals
    (a restart with the capture armed hung mbp2013 before it);
  - the RAM top comes from Gestalt, not MemTop (MemTop read $BA00800 at INIT time: past RAM and ROM);
  - the daemon routes CRASH through IsCoreVerb and re-hooks on bit 11; the host routes CRASH;
  - mac_crash_report arms bit 11 on top of the trace bits and refuses an old daemon or host.

Run: python3 tests/test_crash_report.py
"""
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "host"))
import code_map  # noqa: E402
import crash_report as C  # noqa: E402
from mcp import tools as T  # noqa: E402

INIT = open(os.path.join(ROOT, "mac", "abcore", "abcinit.a")).read()
VERBS = open(os.path.join(ROOT, "mac", "src", "core_verbs.c")).read()
HOST = open(os.path.join(ROOT, "host", "host_server.py")).read()
REPLY = open(os.path.join(HERE, "fixtures", "crash_zero_divide_mbp2013.txt")).read()
FAULTLAB = os.path.join(ROOT, "mac", "legacy_poc", "bin", "FaultLab.bin")


def block(label, end):
    i = re.search(r"\n" + label + r"[ \t\n]", INIT).start()
    return INIT[i:INIT.index("\n" + end, i + 1)]


def test_real_record_decodes():
    head, rec = C.parse_reply(REPLY)
    assert head["crashseq"] == 1 and head["record"] == 1 and head["hooked"] == 0xFC
    d = C.decode(rec)
    assert d["exception"] == "zero divide" and d["vector"] == 5 and d["cpu"] == "68030"
    assert d["program"] == "FaultLab" and d["a5"] == 0x67E42A0
    assert d["frame"]["format"] == 2 and d["frame"]["address"] == 0x678089C
    assert d["registers"]["A7"] == d["registers"]["A6"]          # link a6,#0: the frame sits right below A6
    assert C.fault_pc(d) == 0x678089C and d["pc"] == 0x67808A0


def test_real_record_locates_the_divide():
    _, rec = C.parse_reply(REPLY)
    r = C.report(rec, code_map.CodeMap.from_file(FAULTLAB))
    w = r["where"]
    assert (w["segment"], w["offset"], w["routine"]) == (4, 0xD8, 0xC0), w
    here = [c for c in w["code"] if c["here"]]
    assert here and here[0]["text"].startswith("divs.w"), here
    assert [c["in"]["segment"] for c in r["callers"]] == [4, 1]
    assert r["segments"] == {1: "$6780470", 4: "$67807C4"} and "warnings" not in r


def test_synthetic_frames():
    rec = bytearray(C.SLOT)
    rec[0:4] = b"CRSH"
    struct.pack_into(">IIH", rec, 4, 7, 100, 0xB008)              # 68030 long bus fault, vector 2
    rec[14] = 3
    struct.pack_into(">IHI", rec, 76, 0x1000, 0x2000, 0x4000)
    struct.pack_into(">I", rec, 124 + 0x10, 0x50FFF000)          # data cycle fault address
    d = C.decode(bytes(rec))
    assert d["exception"] == "bus error" and d["frame"]["fault_address"] == 0x50FFF000
    assert d["registers"]["A7"] == 0x1000 + 92 and C.fault_pc(d) == 0x4000
    struct.pack_into(">H", rec, 12, 0x0010)                       # format 0, illegal instruction
    d = C.decode(bytes(rec))
    assert d["exception"] == "illegal instruction" and d["registers"]["A7"] == 0x1000 + 8


def test_handler_chains_through_the_format_word():
    ch = block("Chain", "* D0 = address")
    for line in ("SUBQ.L  #4,SP", "MOVE.L  D0,-(SP)", "MOVE.W  18(SP),D0", "AND.W   #$0FFF,D0",
                 "LEA     VecTab-4(PC),A0", "MOVE.L  0(A0,D0.W),4(SP)", "MOVE.L  (SP)+,D0",
                 "MOVEA.L 4(SP),A0", "MOVE.L  (SP)+,(SP)", "RTS"):
        assert line in ch, line
    assert not re.search(r"DC\.W\s+\$A", ch)                      # no trap on the way out


def test_handler_record_offsets_match_the_decoder():
    cr = block("Crash", "Chain")
    assert "BTST    #3,6(A0)" in cr                                # mask bit 11
    assert "TST.B   60(A0)" in cr and "ST      60(A0)" in cr and "LEA     64(SP),A3" in cr
    for off in ("+76", "+80", "+82", "+86", "+88", "+92", "+124", "+316", "+380", "+892", "+956"):
        assert off in cr, off
    assert "MOVE.L  56(SP),D0" in cr                               # A6 as the program had it
    assert not re.search(r"DC\.W\s+t[A-Z]", cr)                    # no trap inside the handler


def test_a_call_back_for_the_same_frame_goes_to_the_boot_original():
    # System 7.5's Process Manager keeps this handler as its "previous" one and calls it back; Chain must not
    # send the same fault round again (the real SE/30 froze on every fault, 2026-12-10).
    entry = block("Crash", "Take")
    assert entry.index("CMPA.L  (A0),SP") < entry.index("BTST    #3,6(A0)")   # before anything is recorded
    assert "SUB.L   4(A0),D0" in entry and "BLS     Again" in entry           # same SP and within a tick
    ch = block("Chain", "* Again")
    assert "MOVE.L  SP,(A0)" in ch and "ADDQ.L  #8,(A0)" in ch and "MOVE.L  Ticks,4(A0)" in ch
    ag = block("Again", "* D0 = address")
    assert "CLR.L   (A0)" in ag and "LEA     InitOrig-8(PC),A0" in ag
    assert "\nChainSP     DC.L    0" in INIT and "\nChainTk     DC.L    0" in INIT
    assert INIT.index("\nChainTk") < INIT.index("\nVecTab")        # VecTab + 52 stays the daemon's AETab


def test_the_boot_keeps_a_record_from_before_the_restart():
    # System 7.5's bomb box offers only Restart: the record must outlive it (the real SE/30, 2026-12-10).
    sv = block("Salv", "NoData")
    area = INIT[INIT.index("* Salvage. On System 7.5"):INIT.index("\nSalv ")]
    assert "MOVE.L  D0,BufPtr" in area and "SUB.L   #kSalvGap,D0" in area   # above a lowered BufPtr, not in the heap
    assert "CMP.L   HeapEnd,D1" in area and "MOVE.L  D1,ApplLimit" in area  # the boot heap stays below it
    assert "MOVE.L  SP,D1\n        CMP.L   D0,D1\n        BHS.S   NoData" in area  # and the stack is not in it
    assert "CMPI.L  #'CRSH',(A0)" in sv and "BSET    #7,15(A0)" in sv
    assert "BTST    #7,15(A0)" in sv                          # kept once only
    assert "MOVE.L  D0,28(A1)" in sv                          # the sequence number goes on from the highest kept
    rec = bytearray(1024)
    rec[:4] = b"CRSH"; rec[4:8] = (7).to_bytes(4, "big"); rec[12:14] = (0x0014).to_bytes(2, "big")
    rec[15] = 0x80
    assert C.decode(bytes(rec))["salvaged"] is True


def test_no_tas_anywhere_in_abcore():
    # THINK Reference, "About Compatibility": SE and Mac II hardware has no read-modify-write cycle. A TAS in
    # the crash handler faulted and re-entered the handler for ever: the real SE/30 froze on every fault while
    # Basilisk ran it fine (2026-12-10).
    for line in INIT.splitlines():
        code = line.split(";")[0]
        assert not re.match(r"^\S*\s+TAS(\.B)?\s", code), line


def test_shutdown_procedure_restores_the_boot_originals():
    sp = block("ShutProc", "* ---- slot table")
    assert "BCLR    #3,6(A0)" in sp and "LEA     InitOrig(PC),A1" in sp
    assert "MOVE.L  0(A0,D2.W),20(A1,D2.W)" in INIT                # InitOrig = VecTab + 28 + (V - 8)
    assert "PEA     ShutProc-Blob(A2)" in INIT and "DC.W    tShutDown" in INIT


def test_ram_top_from_gestalt_not_memtop():
    assert "MemTop" not in INIT.split("Blob\n")[0].replace("Not MemTop", "")
    assert "MOVE.L  D1,kStubLen+52(A2)" in INIT


def test_daemon_and_host_route_crash():
    assert "strncmp(request, PROTO_CRASH, 5)" in VERBS and "return CrashVerb(" in VERBS
    assert "if (mask & kCrashBit) (void)CrashHook(b);" in VERBS
    assert '"CRASH")' in HOST and 'elif cmd == "CRASH" or cmd.startswith("CRASH:"):' in HOST
    assert '"crash"' in HOST.split("HOST_FEATURES = ", 1)[1].split(")", 1)[0]


class Guest:
    def __init__(self, build="0.8d81", hostfeat="cliptype,setclock,memread,core,trace,crash", armed=0x41F):
        self.build, self.hostfeat, self.sent, self.armed = build, hostfeat, [], armed

    def is_connected(self):
        return True

    def send_command(self, command, timeout=30.0):
        if command == "MACSTATUS":
            return 0, f"host_connected=1;hostfeat={self.hostfeat};build={self.build}", ""
        self.sent.append(command)
        if command.startswith("CORE:ARM:"):
            self.armed = int(command[9:], 16)
        if command.startswith("CORE"):
            return 0, f"block=4154;version=3;armed={self.armed:X};seq=1\r", ""
        if command.startswith("CRASH:READ"):
            return 0, REPLY.replace("\n", "\r"), ""
        if command == "CRASH":
            return 0, "crashseq=1;read=0;saved=1;armed=1;hooked=FC;flags=6\r", ""
        return 0, "", ""


def run(guest, **kw):
    keep = T.get_connection
    T.get_connection = lambda: guest
    try:
        return T.mac_crash_report(**kw)
    finally:
        T.get_connection = keep


def test_mac_crash_report_arm_keeps_trace_bits():
    g = Guest()
    assert run(g, action="arm")["success"]
    assert "CORE:ARM:C1F" in g.sent, g.sent
    assert run(g, action="disarm")["success"] and g.sent[-2] == "CORE:ARM:41F", g.sent


def test_mac_crash_report_read_with_app_file():
    r = run(Guest(), action="read", app_file=FAULTLAB)
    assert r["success"] and r["exception"] == "zero divide" and r["where"]["offset"] == 0xD8, r
    s = run(Guest(), action="status")
    assert s["success"] and len(s["vectors_hooked"]) == 6 and s["crashes"] == 1


def test_mac_crash_report_refuses_old_daemon_and_host():
    r = run(Guest(build="0.8d80"), action="status")
    assert not r["success"] and "0.8d81" in r["error"]
    g = Guest(hostfeat="cliptype,setclock,memread,core,trace")
    assert not run(g, action="status")["success"] and not g.sent



def test_24bit_record_masks_the_flag_byte():
    """An SE/30 in 24-bit mode: the PC, the jump-table addresses and the return addresses may carry handle flags in
    the high byte. The same real record, with MMU32Bit = 0 and $C0 flags on every code address, must locate the same."""
    import code_map
    head, rec = C.parse_reply(open(os.path.join(ROOT, "tests/fixtures/crash_zero_divide_mbp2013.txt")).read())
    rec = bytearray(rec)
    cm = code_map.CodeMap.from_file(os.path.join(ROOT, "mac/legacy_poc/bin/FaultLab.bin"))
    plain = C.report(bytes(rec), cm)
    d = C.decode(bytes(rec))
    if not d["mode32"]:
        return
    rec[86] = 0
    flag = lambda v: (v & 0x00FFFFFF) | 0xC0000000
    struct.pack_into(">I", rec, 82, flag(d["pc"]))
    jt = bytearray(rec[380:892])
    for k in range(0, len(jt) - 7, 8):
        if jt[k + 2:k + 4] == b"\x4e\xf9":
            struct.pack_into(">I", jt, k + 4, flag(struct.unpack(">I", jt[k + 4:k + 8])[0]))
    rec[380:892] = jt
    for k in range(struct.unpack(">H", rec[956:958])[0]):
        r = struct.unpack(">I", rec[896 + 8 * k:900 + 8 * k])[0]
        struct.pack_into(">I", rec, 896 + 8 * k, flag(r))
    flagged = C.report(bytes(rec), cm)
    assert flagged["mode32"] is False and flagged["where"]["segment"] == plain["where"]["segment"] == 4
    assert flagged["where"]["offset"] == plain["where"]["offset"]
    assert [c["in"] for c in flagged["callers"]] == [c["in"] for c in plain["callers"]]
    assert "$C0" in flagged["pc"]



def _se30_raw(name):
    return open(os.path.join(HERE, "fixtures", "crash_se30_%s.rec" % name), "rb").read()


def _se30(name):
    return C.decode(_se30_raw(name))


def test_real_se30_bus_error_long_frame():
    # The real SE/30 (68030, System 7.5), FaultLab key 4, read after the bomb box's Restart (2026-12-10).
    d = _se30("bus_error")
    assert d["exception"] == "bus error" and d["cpu"] == "68030" and d["salvaged"] and d["mode32"]
    assert d["frame"]["format"] == 0xB and d["frame"]["length"] == 92
    assert d["frame"]["fault_address"] == 0x50FFF000


def test_real_se30_address_error_and_zero_divide():
    a = _se30("address_error")
    assert a["exception"] == "address error" and a["frame"]["format"] == 0xB and a["registers"]["A0"] == 0x1001
    z = _se30("zero_divide")
    assert z["exception"] == "zero divide" and z["frame"]["format"] == 2


def test_real_se30_records_locate_in_faultlab():
    cmap = code_map.CodeMap.from_file(FAULTLAB)
    for name, off, text in (("bus_error", 0x108, "move.w $50fff000"), ("address_error", 0xFC, "jmp (a0)"),
                            ("zero_divide", 0xD8, "divs.w")):
        w = C.report(_se30_raw(name), cmap)["where"]
        assert (w["segment"], w["offset"]) == (4, off), name
        assert any(c["here"] and text in c["text"] for c in w["code"]), name

if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except (AssertionError, ValueError, KeyError, IndexError, AttributeError, TypeError) as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e!r}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
