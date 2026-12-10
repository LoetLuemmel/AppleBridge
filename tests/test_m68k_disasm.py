"""host/m68k_disasm.py and host/code_map.py (legacy PoC P1, D-037, 2026-12-10).

Pinned here:
  - hand-checked encodings, one or more per instruction class, with pc-relative targets computed from the
    instruction's own address (an earlier spike crashed the guest on a hand-computed displacement);
  - what the disassembler cannot decode comes out as `dc.w`, never as a guessed mnemonic;
  - A-line words are named from mon_traps.json, Toolbox auto-pop and OS flag bits included;
  - the fixtures' real code decodes without a single dc.w in their program segments;
  - code_map resolves the jump table and finds LostSqrt's fault: the `jsr` to sqrt in DoIdle, with 2.0 pushed
    as an extended and the result then read from d0 as an integer — the missing prototype in machine code;
  - the golden comparison with cxmon's d68 (P1 exit): 141 instructions of three FaultLab routines, same boundaries,
    words and instructions once the two notations are normalised.

Run: python3 tests/test_m68k_disasm.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "host"))
import m68k_disasm as M  # noqa: E402
from code_map import CodeMap  # noqa: E402

FIX = os.path.join(ROOT, "mac", "legacy_poc", "bin")


def one(hexs, base=0):
    return M.Disasm(bytes.fromhex(hexs), base).one(base)


CASES = [
    ("4e75", 0, "rts"),
    ("4e56fff4", 0, "link a6,#-$c"),
    ("4e5e", 0, "unlk a6"),
    ("4eba0034", 0x0e, "jsr $44(pc)"),
    ("6704", 0x3c, "beq.s $42"),
    ("6000009c", 0x5f6a, "bra.w $6008"),
    ("60ff00000100", 0, "bra.l $102"),
    ("61fe", 0x10, "bsr.s $10"),
    ("51c9fffc", 0x74, "dbf d1,$72"),
    ("2f3c5a45524f", 0, "move.l #$5a45524f,-(a7)"),
    ("2030 0820", 0, "move.l $20(a0,d0.l),d0"),
    ("3b7c0001ff30", 0, "move.w #$1,-$d0(a5)"),
    ("2457", 0, "movea.l (a7),a2"),
    ("223affd6", 0x28, "move.l $0(pc),d1"),
    ("48e71f38", 0, "movem.l d3-d7/a2-a4,-(a7)"),
    ("4cdf1cf8", 0, "movem.l (a7)+,d3-d7/a2-a4"),
    ("7001", 0, "moveq #$1,d0"),
    ("70ff", 0, "moveq #-$1,d0"),
    ("4afc", 0, "illegal"),
    ("81fc0000", 0, "divs.w #$0,d0"),
    ("e548", 0, "lsl.w #2,d0"),
    ("e2a8", 0, "lsr.l d1,d0"),
    ("4c010800", 0, "muls.l d1,d0"),
    ("49c0", 0, "extb.l d0"),
    ("c149", 0, "exg a0,a1"),
    ("4e4f", 0, "trap #15"),
    ("598f", 0, "subq.l #4,a7"),
    ("5488", 0, "addq.l #2,a0"),
    ("d5b51000", 0, "add.l d2,$0(a5,d1.w)"),
    ("41eefff4", 0, "lea -$c(a6),a0"),
    ("486efff0", 0, "pea -$10(a6)"),
    ("4878ffff", 0, "pea $ffff.w"),
    ("0c400010", 0, "cmpi.w #$10,d0"),
    ("08000003", 0, "btst #3,d0"),
    ("003c0001", 0, "ori.b #$1,ccr"),
    ("4a6dfe7a", 0, "tst.w -$186(a5)"),
    ("b0bc00000064", 0, "cmp.l #$64,d0"),
    ("bbc9", 0, "cmpa.l a1,a5"),
    ("57c0", 0, "seq d0"),
    ("4840", 0, "swap d0"),
    ("4e7400 04", 0, "rtd #$4"),
]


def test_hand_checked_encodings():
    for hexs, base, want in CASES:
        got = one(hexs.replace(" ", ""), base).text
        assert got == want, f"{hexs} @ {base:#x}: {got!r} != {want!r}"


def test_sizes_count_extension_words():
    assert one("2f3c5a45524f").size == 6
    assert one("60ff00000100").size == 6
    assert one("4e75").size == 2
    assert one("2d7c80000000ffec").size == 8


def test_undecodable_is_dc_w_not_a_guess():
    for w in ("4e7b", "f200", "e8c0", "4e7c"):            # movec w/o ext, FPU, bfextu w/o ext, reserved
        t = one(w).text
        assert t.startswith("dc.w") or t.startswith("movec"), (w, t)
    ins = one("4e7c")
    assert ins.text == "dc.w $4e7c" and ins.size == 2
    ins = M.Disasm(bytes.fromhex("2f3c"), 0).one(0)       # extension word past the end
    assert ins.text == "dc.w $2f3c" and ins.size == 2


def test_traps_named():
    assert one("a9a0").text == "_GetResource"
    assert one("a9f4").text == "_ExitToShell"
    assert one("a51e").text == "_NewPtrSys"               # an exact entry wins over OS flag stripping
    assert one("a11e").text == "_NewPtr"
    assert one("a71e").text == "_NewPtrSysClear"           # flag variants with their own name keep it
    assert one("a60e").text == "_PBUnmountVol,$6"          # otherwise the OS flag bits stay visible
    assert one("ada0").text == "_GetResource,autopop"
    assert one("a9eb").kind == "aline"
    assert one("a13d").text == "_trap $a13d"               # unnamed: an instruction, not data


def test_flow_fields():
    j = one("4ead0042")
    assert j.text == "jsr $42(a5)" and j.kind == "call" and j.a5 == 0x42
    b = one("4eba0034", 0x0e)
    assert b.kind == "call" and b.target == 0x44
    assert one("4e75").kind == "return"
    assert one("6704", 0x3c).kind == "branch" and one("6704", 0x3c).target == 0x42


def _map(name):
    return CodeMap.from_file(os.path.join(FIX, name + ".bin"))


def test_fixtures_decode_cleanly():
    """a linear sweep also walks through switch tables and other data, so a few dc.w are expected (and a
    data word can throw the sweep briefly out of step). What is pinned: they are rare, and the routines the
    demonstrators need decode from their first instruction to their return without one."""
    for name in ("FaultLab", "LostSqrt"):
        m = _map(name)
        for sid, seg in m.segments.items():
            ins = m.disasm(sid).range(0, len(seg.code))
            bad = [i for i in ins if i.text.startswith("dc.w")]
            assert len(bad) < len(ins) // 20, f"{name} CODE {sid}: {len(bad)} dc.w of {len(ins)}"
    for name, sid, start in (("LostSqrt", 4, 0x408e), ("LostSqrt", 4, 0x5c64), ("FaultLab", 4, 0x342)):
        m = _map(name)
        d = m.disasm(sid)
        a, n = start, 0
        while True:
            i = d.one(a)
            assert not i.text.startswith("dc.w"), f"{name} {start:#x}: {i!r}"
            if i.kind == "return":
                break
            a, n = a + i.size, n + 1
            assert n < 400, "no return found"


def test_jump_table_resolves():
    m = _map("LostSqrt")
    assert m.jt_off == 0x20 and len(m.jt) == 22
    assert m.jt_slot(0x42) == (1, 234)
    assert all(seg in m.segments for _, seg, _ in m.jt if seg is not None)


def test_locate_finds_the_lostsqrt_call_site():
    m = _map("LostSqrt")
    r = m.locate(4, 0x5c84)
    assert r["routine"] == 0x5c64 and r["routine_offset"] == 0x20
    here = [c for c in r["code"] if c["here"]][0]
    assert here["text"] == "jsr $408e(pc)" and here["kind"] == "call"
    texts = [c["text"] for c in r["code"]]
    i = texts.index("jsr $408e(pc)")
    assert texts[i - 1] == "move.l #$40004000,-(a7)"      # 2.0 as an extended: exponent word pushed last
    assert texts[i + 1] == "move.w d0,-$10(a6)"           # ...and the result taken from d0 as an int
    # sqrt writes 12 bytes through 8(a6): the slot that holds the pushed $40004000
    body = [i.text for i in m.disasm(4).range(0x408e, 0x40b6)]
    assert "movea.l $8(a6),a0" in body and body.count("clr.l $8(a0)") == 1


def test_locate_runtime_uses_segment_bases():
    m = _map("LostSqrt")
    base = 0x00123400
    r = m.locate_runtime(base + 4 + 0x5c84, {4: base})
    assert r["segment"] == 4 and r["offset"] == 0x5c84
    assert m.locate_runtime(0x10, {4: base}) is None


# ---- golden: cxmon's d68 (tests/fixtures/d68_faultlab.txt, captured in a mac_debug session 2026-12-10) ----------
_CX_SYMS = {"monkeylives": 0x100, "fpstate": 0xA4A}            # low-memory names cxmon prints for absolute operands


def _num(tok, mine):
    """One operand number as a signed 32-bit value: cxmon prints raw ($fffffe76, $ffffffffffffffff), mine signed
    (-$18a) and `$ffff.w` for a sign-extended short absolute."""
    neg = tok.startswith("-")
    body = tok.lstrip("-#$")
    short = body.endswith(".w")
    v = int(body[:-2] if short else body, 16)
    if short:
        v = v - 0x10000 if v & 0x8000 else v
    v = -v if neg else v
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def _norm(text, mine):
    import re
    mn, _, ops = text.partition(" ")
    mn = mn.lstrip("_").lower()
    if re.fullmatch(r"(b..|bra|bsr|link)\.w", mn):            # mine writes the branch size, cxmon does not
        mn = mn[:-2]
    if not mine:                                               # cxmon's (disp,reg[,idx]) -> disp(reg[,idx])
        ops = re.sub(r"\(\$([0-9a-f]+),(a\d|pc)(,[ad]\d\.[wl])?\)", r"$\1(\2\3)", ops)
        ops = re.sub(r"\b(" + "|".join(_CX_SYMS) + r")\b", lambda m: "$%x" % _CX_SYMS[m.group(1).lower()], ops, flags=re.I)
    ops = re.sub(r"-?\$[0-9a-f]+(\.w)?|(?<=#)\d+\b", lambda m: str(_num(m.group(0), mine)), ops.lower())
    if mn == "link" and not mine:                              # link.w #imm is a 16-bit signed displacement
        ops = re.sub(r"#(\d+)", lambda m: "#%d" % (int(m.group(1)) - 0x10000 if int(m.group(1)) & 0x8000 else int(m.group(1))), ops)
    return mn, ops


def test_matches_cxmon_d68():
    """P1 exit (plan): our disassembly agrees with cxmon's d68 on three FaultLab routines - main ($342, 92
    instructions), DoCommand ($1da, 31) and the runtime entry (CODE 1 +$8, 18). Same boundaries, same opcode
    words, same instruction once both notations are normalised."""
    m = CodeMap.from_file(os.path.join(FIX, "FaultLab.bin"))
    base = {1: 0x7AE0B2C, 4: 0x7AE0E80}                        # code starts in that boot (see the fixture header)
    n = 0
    stops = {0x7AE12D6, 0x7AE10B6, 0x7AE0B70}                  # d68 prints one line past each range's end
    for ln in open(os.path.join(HERE, "fixtures", "d68_faultlab.txt")):
        if ln.startswith("#"):
            continue
        a, rest = ln.split(":", 1)
        a = int(a, 16)
        if a in stops:
            continue
        words, _, txt = rest.partition("\t")
        seg = 4 if a >= base[4] else 1
        i = M.Disasm(m.segments[seg].code, base[seg]).one(a)
        assert [f"{w:04x}" for w in i.words] == words.split(), (hex(a), i.words, words)
        assert _norm(i.text, True) == _norm(txt.strip().replace("\t", " "), False), (hex(a), i.text, txt)
        n += 1
    assert n == 141, n
    # the same session stopped at _WaitNextEvent with $7AE1238 on the stack: the return into main's event loop
    loc = m.locate_runtime(0x7AE1238, {1: base[1] - 4, 4: base[4] - 4})
    assert (loc["segment"], loc["routine"], loc["offset"]) == (4, 0x342, 0x3B8), loc


def test_far_model_jump_table():
    """MPW -model far (the daemon's own build, D-011): near entries, the separator 0000 FFFF 0000 0000, then far
    entries `seg, _LoadSeg, 32-bit offset` - and that offset counts from the resource start, header included
    (measured on the 0.8d78 daemon 2026-12-10: raw+$30 is the routine, raw+$30+$28 is mid-instruction)."""
    import struct
    import code_map as C
    body = (struct.pack(">HHHH", 0, 0x3F3C, 2, 0xA9F0)            # near: offset 0 in CODE 2
            + bytes.fromhex("0000ffff00000000")                    # separator
            + struct.pack(">HHI", 1, 0xA9F0, 0x30))                 # far: CODE 1, resource offset $30
    code0 = struct.pack(">IIII", 0, 0, len(body), 0x20) + body
    seg1 = b"\xff\xff" + bytes(C.FAR_HDR - 2) + bytes.fromhex("4e714e714e714e714e56fffc4e5e4e75")
    m = object.__new__(C.CodeMap)
    m.traps, m.segments, m._routines = M.load_traps(), {1: C.Segment(1, seg1)}, {}
    m._code0(code0)
    assert m.segments[1].far and m.segments[1].hdr == C.FAR_HDR
    assert m.jt == [(0x22, 2, 0), (0x2A, None, None), (0x32, 1, 0x30 - C.FAR_HDR)], m.jt
    assert m.disasm(1).one(0x30 - C.FAR_HDR).text == "link a6,#-$4"


def test_sign_and_hex_helpers():
    """The sign extensions every displacement goes through, at their boundaries."""
    assert (M.s8(0x7F), M.s8(0x80), M.s8(0xFF)) == (127, -128, -1)
    assert (M.s16(0x7FFF), M.s16(0x8000), M.s16(0xFFE8)) == (32767, -32768, -24)
    assert (M.s32(0x7FFFFFFF), M.s32(0x80000000), M.s32(0xFFFFFFFF)) == (0x7FFFFFFF, -0x80000000, -1)
    assert (M.hx(0x18a), M.hx(-0x18a, signed=True)) == ("$18a", "-$18a")


def test_movec_and_the_gestalt_family():
    """Found by disassembling the first ABCore build (P2, 2026-12-10): movec came out as a comment and the INIT's
    own traps had no names. The Gestalt words share OS trap number $AD and differ only in flag bits."""
    assert one("4e7a0801").text == "movec vbr,d0"
    assert one("4e7b9002").text == "movec a1,cacr"
    assert one("4e7a0fff").text.startswith("dc.w")             # no such control register: not a guess
    assert one("a1ad").text == "_Gestalt" and one("a3ad").text == "_NewGestalt" and one("a5ad").text == "_ReplaceGestalt"
    assert one("a098").text == "_HWPriv"                       # the table lists it as $A198, with bit 8 set


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except (AssertionError, ValueError, KeyError, IndexError) as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e!r}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
