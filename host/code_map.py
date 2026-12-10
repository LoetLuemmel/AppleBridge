#!/usr/bin/env python3
"""code_map.py — where is an address in a classic 68k application? (legacy PoC P1, docs/LEGACY_POC.md)

Reads a program's CODE resources from its resource fork (or a MacBinary): CODE 0's jump table, each CODE n's
header, routine starts and MacsBug names, and answers `locate(segment, offset)` with the routine around it, its
jump-table slot and the instructions near it. With the segment load addresses a running guest reports (or a crash
record holds), `locate_runtime(addr, bases)` does the same for an absolute address.

Routine starts are, in order of trust: a MacsBug name's routine (the name follows its last instruction), a jump-table
target, a `link a6` that follows a return, and a pc-relative `bsr`/`jsr` target. THINK C builds carry no MacsBug
names (D-030), so the last three are usually what there is.

    m = CodeMap.from_file("LostSqrt.bin")
    m.locate(4, 0x1c2)          # -> {"segment": 4, "offset": 0x1c2, "routine": 0x1a0, "name": None, "jt": ...}
"""
import struct

import aete
import macbinary
import m68k_disasm as M

SEG_HDR = 4                       # near-model CODE n header: first jump-table offset, entry count
FAR_HDR = 0x28                    # -model far: $FFFF, 0, then offsets of the A5/segment relocation info


class Segment:
    def __init__(self, sid, data):
        self.id, self.raw = sid, data
        self.far = len(data) >= 4 and data[0:2] == b"\xff\xff"
        self.hdr = FAR_HDR if self.far else SEG_HDR
        if self.far:
            self.jt_first, self.jt_count = struct.unpack(">II", data[4:12])
        else:
            self.jt_first, self.jt_count = struct.unpack(">HH", data[0:4])
        self.code = data[self.hdr:]


class CodeMap:
    def __init__(self, rsrc, traps=None):
        self.traps = M.load_traps() if traps is None else traps
        self.segments = {}
        for sid, data in aete.extract(rsrc, b"CODE"):
            if sid == 0:
                self._code0(data)
            else:
                self.segments[sid] = Segment(sid, data)
        if not hasattr(self, "jt"):
            raise ValueError("no CODE 0: not a 68k application")
        self._routines = {}

    @classmethod
    def from_file(cls, path, traps=None):
        blob = open(path, "rb").read()
        if macbinary.looks_like_macbinary(blob):
            blob = macbinary.decode(blob)["rsrc"]
        return cls(blob, traps)

    # ---- CODE 0: the jump table -----------------------------------------------------------------------------
    def _code0(self, d):
        self.above_a5, self.below_a5, jt_size, self.jt_off = struct.unpack(">IIII", d[:16])
        self.jt = []                                       # [(a5 offset of the entry, segment, offset in segment)]
        body = d[16:16 + jt_size]
        far = False
        for i in range(0, len(body) - 7, 8):
            off, mv, seg, trap = struct.unpack(">HHHH", body[i:i + 8])
            if body[i:i + 8] == b"\x00\x00\xff\xff\x00\x00\x00\x00":
                far = True                                 # -model far: the far entries follow this separator
                self.jt.append((self.jt_off + i + 2, None, None))
            elif far and mv == 0xA9F0:                     # far entry: segment, _LoadSeg, 32-bit offset counted from
                # the resource start (header included; measured on the 0.8d78 daemon: raw+$30 is the entry) -> code offset
                self.jt.append((self.jt_off + i + 2, off, struct.unpack(">I", body[i + 4:i + 8])[0] - FAR_HDR))
            elif mv == 0x3F3C and trap == 0xA9F0:         # unloaded near entry: offset, move.w #seg,-(sp), _LoadSeg
                self.jt.append((self.jt_off + i + 2, seg, off))
            else:
                self.jt.append((self.jt_off + i + 2, None, None))

    def jt_slot(self, a5):
        """the jump-table entry a `jsr a5(a5)` calls -> (segment, offset) or None"""
        for off, seg, so in self.jt:
            if off == a5 and seg is not None:
                return seg, so
        return None

    # ---- routines ------------------------------------------------------------------------------------------
    def disasm(self, sid):
        s = self.segments[sid]
        return M.Disasm(s.code, 0, self.traps)

    def routines(self, sid):
        """-> sorted [(offset, name or None)] of routine starts in segment `sid` (offsets past the header)"""
        if sid in self._routines:
            return self._routines[sid]
        s = self.segments[sid]
        starts, names = set(), {}
        for _, seg, so in self.jt:
            if seg == sid:
                starts.add(so)
        ins = self.disasm(sid).range(0, len(s.code))
        prev_ret = True
        for k, i in enumerate(ins):
            if i.words[0] == 0x4E56 and prev_ret:          # link a6 after a return (or at the top)
                starts.add(i.addr)
            if i.kind == "call" and i.target is not None and 0 <= i.target < len(s.code):
                starts.add(i.target)
            if i.kind == "return":
                nm, nxt = self._macsbug_name(s.code, i.addr + i.size)
                if nm:
                    names[nm] = i.addr                      # the routine ENDS here; its start is the previous start
            prev_ret = i.kind in ("return", "jump")
        out = sorted(starts)
        named = {}
        for nm, end in names.items():
            st = max([a for a in out if a <= end], default=None)
            if st is not None:
                named[st] = nm
        self._routines[sid] = [(a, named.get(a)) for a in out]
        return self._routines[sid]

    @staticmethod
    def _macsbug_name(code, at):
        """a MacsBug symbol after a return: variable ($80+len, name) or fixed 8/16 chars with bit 7 on the first"""
        if at >= len(code):
            return None, at
        b = code[at]
        if 0x80 < b < 0xA0:
            n = b - 0x80
            nm = code[at + 1:at + 1 + n]
            if len(nm) == n and all(32 < c < 127 for c in nm):
                return nm.decode("ascii"), at + 1 + n
        elif 0xA0 < b < 0xFF and (b & 0x7F) >= 0x20:
            ln = 16 if at + 1 < len(code) and code[at + 1] & 0x80 else 8
            nm = bytes([code[at] & 0x7F, code[at + 1] & 0x7F]) + code[at + 2:at + ln]
            if len(nm) == ln and all(32 <= c < 127 for c in nm):
                return nm.decode("ascii").rstrip(), at + ln
        return None, at

    # ---- locate --------------------------------------------------------------------------------------------
    def locate(self, sid, offset, context=4):
        """`offset` counts from the start of the segment's code (past its header) -> dict"""
        if sid not in self.segments:
            raise KeyError("no CODE %d" % sid)
        rs = self.routines(sid)
        st = max([r for r in rs if r[0] <= offset], default=(None, None))
        jt = [off for off, seg, so in self.jt if seg == sid and so == st[0]]
        d = self.disasm(sid)
        near = []
        if st[0] is not None:
            for i in d.range(st[0], min(len(self.segments[sid].code), offset + 2 * 16)):
                near.append(i)
                if i.addr > offset and len([n for n in near if n.addr > offset]) >= context:
                    break
            near = [n for n in near if n.addr >= offset - 6 * context] or near
        return {"segment": sid, "offset": offset, "routine": st[0], "name": st[1],
                "routine_offset": None if st[0] is None else offset - st[0],
                "jt_a5": jt[0] if jt else None,
                "code": [dict(n.as_dict(), here=(n.addr == offset)) for n in near]}

    def locate_runtime(self, addr, bases):
        """`bases` = {segment: address of its first CODE byte in memory (the resource's master pointer)}"""
        for sid, base in bases.items():
            s = self.segments.get(sid)
            if s and base <= addr < base + len(s.raw):
                return self.locate(sid, addr - base - s.hdr)
        return None

    def calls(self, sid):
        """every call in a segment, resolved: -> [(offset, text, (segment, offset) or None)]"""
        out = []
        for i in self.disasm(sid).range(0, len(self.segments[sid].code)):
            if i.kind == "call":
                tgt = self.jt_slot(i.a5) if i.a5 is not None else ((sid, i.target) if i.target is not None else None)
                out.append((i.addr, i.text, tgt))
        return out

    def summary(self):
        return {"above_a5": self.above_a5, "below_a5": self.below_a5, "jt_entries": len(self.jt),
                "segments": {sid: {"bytes": len(s.code), "far": s.far, "routines": len(self.routines(sid))}
                             for sid, s in sorted(self.segments.items())}}


if __name__ == "__main__":
    import json, sys
    if len(sys.argv) < 2:
        sys.exit("usage: code_map.py <app.bin|rsrc> [segment offset_hex]")
    m = CodeMap.from_file(sys.argv[1])
    if len(sys.argv) >= 4:
        print(json.dumps(m.locate(int(sys.argv[2]), int(sys.argv[3], 16)), indent=1))
    else:
        print(json.dumps(m.summary(), indent=1))
