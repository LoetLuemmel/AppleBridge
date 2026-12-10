#!/usr/bin/env python3
"""crash_report.py — decode an ABCore crash record and say where it happened (legacy PoC P4, docs/LEGACY_POC.md).

The INIT's exception handler (mac/abcore/abcinit.a, `Crash`) writes a 1 KB record for vectors 2-7 and the daemon
hands it out with `CRASH:READ`. This module turns those bytes into registers, the exception frame (decoded by its
format word: a 68020/030 bus error frame's PC is NOT the faulting instruction), the program, and - with the
program's CODE resources (code_map.CodeMap) - the segment, routine and instructions at the PC and at every return
address of the A6 chain.

Segment bases come from the record itself: its copy of the jump table holds, for every loaded segment, entries of
the form `seg.w, JMP abs.l` whose address minus the entry's offset is where the segment's code starts. The 64 code
bytes around the PC confirm it (a near-model segment is not relocated, so its bytes in memory are its bytes on disk).
"""
import struct

import m68k_disasm as M

SLOT = 1024
MAGIC = b"CRSH"
VECTORS = {2: "bus error", 3: "address error", 4: "illegal instruction", 5: "zero divide", 6: "CHK", 7: "TRAPV"}
FRAME_LEN = {0: 8, 1: 8, 2: 12, 3: 12, 4: 16, 7: 60, 9: 20, 0xA: 32, 0xB: 92}
CPUS = {0: "68000", 1: "68010", 2: "68020", 3: "68030", 4: "68040"}
REGS = ["D%d" % i for i in range(8)] + ["A%d" % i for i in range(7)]


def parse_reply(text):
    """CRASH / CRASH:READ reply -> (header dict, record bytes or None)"""
    lines = [l for l in (text or "").replace("\r", "\n").split("\n") if l.strip()]
    if not lines or "crashseq=" not in lines[0]:
        raise ValueError("not a CRASH reply: %r" % (text or "")[:80])
    head = {}
    for kv in lines[0].split(";"):
        if "=" in kv:
            k, v = kv.split("=", 1)
            head[k.strip()] = int(v.strip(), 16)
    hexed = "".join(l.strip() for l in lines[1:])
    rec = bytes.fromhex(hexed) if hexed else None
    if rec is not None and len(rec) != SLOT:
        raise ValueError("a crash record is %d bytes, got %d" % (SLOT, len(rec)))
    return head, rec


def _frame(raw, fmt_word, cpu):
    """decode the exception frame copied at +124 -> dict"""
    fmt, voff = fmt_word >> 12, fmt_word & 0x0FFF
    f = {"format": fmt, "vector_offset": voff, "length": FRAME_LEN.get(fmt)}
    if fmt == 2 and len(raw) >= 12:
        # 68020/030: the address of the instruction that caused it (zero divide, CHK, TRAPV, trace);
        # 68040 address error: the faulting (odd) address
        f["address"] = struct.unpack(">I", raw[8:12])[0]
        f["address_is"] = "fault address" if (cpu == 4 and voff == 12) else "instruction address"
    elif fmt in (0xA, 0xB) and len(raw) >= 0x14:
        f["ssw"] = struct.unpack(">H", raw[0x0A:0x0C])[0]
        f["fault_address"] = struct.unpack(">I", raw[0x10:0x14])[0]
        if fmt == 0xB and len(raw) >= 0x28:
            f["stage_b_address"] = struct.unpack(">I", raw[0x24:0x28])[0]
        f["note"] = "68020/030 bus fault: the frame's PC is where the pipeline stood, not the faulting instruction"
    elif fmt == 7 and len(raw) >= 0x18:
        f["effective_address"] = struct.unpack(">I", raw[0x08:0x0C])[0]
        f["ssw"] = struct.unpack(">H", raw[0x0C:0x0E])[0]
        f["fault_address"] = struct.unpack(">I", raw[0x14:0x18])[0]
    return f


def decode(rec):
    """1 KB record -> dict (no program knowledge needed)"""
    if rec[:4] != MAGIC:
        raise ValueError("no 'CRSH' at the start of the record")
    seq, ticks, fmt_word = struct.unpack(">IIH", rec[4:14])
    cpu, copied = rec[14], rec[15]
    regs = dict(zip(REGS, struct.unpack(">15I", rec[16:76])))
    ssp, sr, pc = struct.unpack(">IHI", rec[76:86])
    mode32 = rec[86] != 0
    # 24-bit mode (an SE/30 ROM, System 7 with 32-bit addressing off): the high byte of an address may carry the
    # Memory Manager's handle flags; the CPU ignores it and so must every comparison here. The INIT masks the same
    # way before it copies (InRange).
    mask = 0xFFFFFFFF if mode32 else 0x00FFFFFF
    a5 = struct.unpack(">I", rec[88:92])[0]
    nlen = min(rec[92], 31)
    name = rec[93:93 + nlen].decode("mac_roman", "replace")
    stack = rec[124:316]
    frame = _frame(stack, fmt_word, cpu)
    flen = frame["length"] or 0
    regs["A7"] = ssp + flen
    vec = (fmt_word & 0x0FFF) // 4
    chain = []
    for k in range(min(struct.unpack(">H", rec[956:958])[0], 8)):
        a6, ret = struct.unpack(">II", rec[892 + 8 * k:900 + 8 * k])
        chain.append({"a6": a6, "return": ret})
    return {"seq": seq, "ticks": ticks, "salvaged": bool(copied & 0x80), "vector": vec, "exception": VECTORS.get(vec, "vector %d" % vec),
            "cpu": CPUS.get(cpu, str(cpu)), "program": name, "a5": a5, "pc": pc, "sr": sr, "mode32": mode32,
            "registers": regs, "frame": frame, "stack_after_frame": stack[flen:flen + 64].hex() if flen else None,
            "addr_mask": mask, "code_at": ((pc & mask) & ~1) - 32 if copied & 1 else None, "code": rec[316:380] if copied & 1 else None,
            "jump_table": rec[380:892] if copied & 2 else None, "a6_chain": chain}


def fault_pc(d):
    """the address that names the faulting instruction best: a format-2 frame's instruction address on a
    68020/030, else the frame's PC"""
    f = d["frame"]
    if f.get("format") == 2 and f.get("address_is") == "instruction address":
        return f["address"]
    return d["pc"]


def segment_bases(cmap, jt_bytes, mask=0xFFFFFFFF):
    """{segment: address of its first code byte past the header} from the record's jump-table copy"""
    bases = {}
    if not jt_bytes:
        return bases
    for i, (a5off, seg, so) in enumerate(cmap.jt):
        at = a5off - 2 - 32                                # the entry's position in the copy, which starts at A5+32
        if seg is None or at < 0 or at + 8 > len(jt_bytes):
            continue
        lseg, jmp, addr = struct.unpack(">HHI", jt_bytes[at:at + 8])
        if jmp == 0x4EF9 and lseg == seg and seg not in bases:
            bases[seg] = (addr & mask) - so
    return bases


def match_code(cmap, code, code_at):
    """find the 64 copied bytes in a segment -> {segment: base} (base = address of its first code byte)"""
    hits = {}
    if not code:
        return hits
    for sid, s in cmap.segments.items():
        k = s.code.find(code)
        if k >= 0 and s.code.find(code, k + 1) < 0:
            hits[sid] = code_at - k
    return hits


def where(cmap, bases, addr, mask=0xFFFFFFFF):
    addr &= mask
    for sid, base in bases.items():
        s = cmap.segments.get(sid)
        if s and base <= addr < base + len(s.code):
            loc = cmap.locate(sid, addr - base)
            return {"segment": sid, "offset": loc["offset"], "routine": loc["routine"], "name": loc["name"],
                    "routine_offset": loc["routine_offset"], "jt_a5": loc["jt_a5"], "code": loc["code"]}
    return None


def report(rec, cmap=None, traps=None):
    """the full report: decode + (with a CodeMap) where the PC and the callers are"""
    d = decode(rec)
    out = dict(d)
    out["code"] = d["code"].hex() if d["code"] else None
    out["jump_table"] = None
    out["registers"] = {k: "$%X" % v for k, v in d["registers"].items()}
    out["pc"] = "$%X" % d["pc"]
    out["a5"] = "$%X" % d["a5"]
    out["fault_pc"] = "$%X" % fault_pc(d)
    if d["code"]:
        # disassemble forward from the PC (the bytes before it may start mid-instruction)
        pc = d["pc"] & d["addr_mask"]
        off = (pc & ~1) - d["code_at"]
        ins = M.disassemble(d["code"][off:], pc & ~1, traps=traps) if 0 <= off < 64 else []
        out["at_pc"] = [str(i) for i in ins[:8]]
    if cmap is None:
        return out
    m = d["addr_mask"]
    bases = segment_bases(cmap, d["jump_table"], m)
    for sid, base in match_code(cmap, d["code"], d["code_at"]).items():
        if sid in bases and bases[sid] != base:
            out.setdefault("warnings", []).append(
                "CODE %d: jump table says $%X, code bytes say $%X" % (sid, bases[sid], base))
        bases.setdefault(sid, base)
    out["segments"] = {sid: "$%X" % b for sid, b in sorted(bases.items())}
    out["where"] = where(cmap, bases, fault_pc(d), m)
    callers = []
    for fr in d["a6_chain"]:
        w = where(cmap, bases, fr["return"], m)
        callers.append({"a6": "$%X" % fr["a6"], "return": "$%X" % fr["return"],
                        "in": None if w is None else {k: w[k] for k in ("segment", "offset", "routine", "name")}})
    out["callers"] = callers
    if out["where"] is None:
        first = next((c for c in callers if c["in"]), None)
        out["note"] = ("the PC is outside the program's loaded code (a trap or ROM): the first frame inside it is "
                       "the caller above") if first else "neither the PC nor any return address lies in the program"
    return out
