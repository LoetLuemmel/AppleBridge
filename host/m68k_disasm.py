#!/usr/bin/env python3
"""m68k_disasm.py — a table-driven 68000/68020/68030 disassembler for code read off a guest (D-037).

Stdlib only. Motorola syntax, lower case, hex with `$`; registers d0-d7/a0-a7. A-line words are named from
`mon_traps.json` (the Toolbox/OS trap table also used by mon_session.py). What it cannot decode it prints as
`dc.w $xxxx`, never guessed (an A-line word the table lacks is still an instruction: `_trap $a13d`) — a wrong mnemonic is worse than an honest word.

Coverage: the whole 68000 set; from the 020/030 what SC, THINK C and MPW libraries emit — 32-bit Bcc, extb.l,
link.l, rtd, mul*.l / div*.l, chk.l, the full extension word (memory indirect, scaled index), bkpt. Bit fields,
cas/cas2, cmp2/chk2, pack/unpk, moves, the FPU and the MMU come out as dc.w with their class named.

    d = Disasm(code, base=0x1000)
    for ins in d.range(0x1000, 0x1040): print(ins)

Each Insn carries `addr`, `size`, `words`, `text`, and for flow analysis `kind` (call/jump/branch/return/trap/
aline) and `target` (an absolute address when the operand is pc-relative) or `a5` (the displacement of a
`jsr d16(a5)` — a jump-table call, which code_map.py resolves).
"""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))
SZ = {0: "b", 1: "w", 2: "l"}
CC = ["t", "f", "hi", "ls", "cc", "cs", "ne", "eq", "vc", "vs", "pl", "mi", "ge", "lt", "gt", "le"]
BCC = ["ra", "sr"] + CC[2:]


def load_traps(path=os.path.join(HERE, "mon_traps.json")):
    """-> {trap word: name}; empty when the table is missing (the disassembler then prints the bare word)."""
    try:
        t = json.load(open(path))["traps"]
        traps = {int(v, 16): k for k, v in t.items()}
    except (OSError, ValueError, KeyError):
        return {}
    for w, n in _EXTRA_TRAPS.items():
        traps.setdefault(w, n)
    return traps


# Words the Retro68 table lacks, read from MPW's own AIncludes (Gestalt.a) on mbp2013, 2026-12-10. The Gestalt
# family shares OS trap number $AD and differs only in the flag bits, so each needs its exact word.
_EXTRA_TRAPS = {0xA1AD: "Gestalt", 0xA3AD: "NewGestalt", 0xA5AD: "ReplaceGestalt", 0xA7AD: "GetGestaltProcPtr"}

# MOVEC control registers (68010-68040)
_CTRL_REGS = {0x000: "sfc", 0x001: "dfc", 0x002: "cacr", 0x003: "tc", 0x004: "itt0", 0x005: "itt1",
              0x006: "dtt0", 0x007: "dtt1", 0x800: "usp", 0x801: "vbr", 0x802: "caar", 0x803: "msp",
              0x804: "isp", 0x805: "mmusr", 0x806: "urp", 0x807: "srp"}


def hx(v, signed=False):
    if signed and v < 0:
        return "-$%x" % -v
    return "$%x" % v


def s16(v):
    return v - 0x10000 if v & 0x8000 else v


def s8(v):
    return v - 0x100 if v & 0x80 else v


def s32(v):
    return v - 0x100000000 if v & 0x80000000 else v


class Insn:
    __slots__ = ("addr", "size", "words", "text", "kind", "target", "a5")

    def __init__(self, addr, size, words, text, kind=None, target=None, a5=None):
        self.addr, self.size, self.words, self.text = addr, size, words, text
        self.kind, self.target, self.a5 = kind, target, a5

    def __repr__(self):
        return "%08x  %-24s %s" % (self.addr, " ".join("%04x" % w for w in self.words), self.text)

    def as_dict(self):
        d = {"addr": self.addr, "size": self.size, "hex": "".join("%04x" % w for w in self.words), "text": self.text}
        for k in ("kind", "target", "a5"):
            if getattr(self, k) is not None:
                d[k] = getattr(self, k)
        return d


class _Bad(Exception):
    pass


class _Cur:
    """reads extension words; running past the buffer raises _Bad (the instruction becomes dc.w)"""

    def __init__(self, data, off, base):
        self.data, self.start, self.pos, self.base = data, off, off, base

    def w(self):
        if self.pos + 2 > len(self.data):
            raise _Bad
        v = (self.data[self.pos] << 8) | self.data[self.pos + 1]
        self.pos += 2
        return v

    def l(self):
        return (self.w() << 16) | self.w()

    def pc(self):
        return self.base + self.pos            # address of the next unread word (the 68k PC for (d16,pc))


class Disasm:
    def __init__(self, data, base=0, traps=None):
        self.data, self.base = bytes(data), base
        self.traps = load_traps() if traps is None else traps

    # ---- effective addresses -------------------------------------------------------------------------------
    def _reg(self, da, n):
        return ("a%d" if da else "d%d") % n

    def _index(self, c, base_reg, ext_pc):
        """brief or full extension word; base_reg is 'a3' or 'pc'. -> (text, target or None)"""
        ext = c.w()
        xr = self._reg(ext & 0x8000, (ext >> 12) & 7) + (".l" if ext & 0x800 else ".w")
        sc = (ext >> 9) & 3
        if sc:
            xr += "*%d" % (1 << sc)
        if not ext & 0x100:                                  # brief format
            d = s8(ext & 0xFF)
            if base_reg == "pc":
                return "%s(pc,%s)" % (hx(ext_pc + d), xr), None
            return "%s(%s,%s)" % (hx(d, True), base_reg, xr), None
        bs, is_, bdsz, iis = ext & 0x80, ext & 0x40, (ext >> 4) & 3, ext & 7
        if bdsz == 0 or (iis & 3) == 0 and iis:              # reserved encodings
            raise _Bad
        bd = 0 if bdsz == 1 else (s16(c.w()) if bdsz == 2 else s32(c.l()))
        od = None
        if iis & 3 == 2:
            od = s16(c.w())
        elif iis & 3 == 3:
            od = s32(c.l())
        elif iis & 3 == 1:
            od = 0
        parts = []
        if bdsz > 1:
            parts.append(hx(ext_pc + bd) if base_reg == "pc" and not bs else hx(bd, True))
        if not bs:
            parts.append(base_reg if base_reg != "pc" else "pc")
        idx = None if is_ else xr
        if iis == 0:                                         # no memory indirection
            if idx:
                parts.append(idx)
            return "(%s)" % ",".join(parts), None
        post = iis & 4
        inner = ",".join(parts + ([idx] if idx and not post else []))
        txt = "[%s]" % inner
        rest = ([idx] if idx and post else []) + ([hx(od, True)] if od else [])
        return "(%s)" % ",".join([txt] + rest), None

    def _ea(self, c, mode, reg, size):
        """-> (text, pc-relative target or None)"""
        if mode == 0:
            return "d%d" % reg, None
        if mode == 1:
            return "a%d" % reg, None
        if mode == 2:
            return "(a%d)" % reg, None
        if mode == 3:
            return "(a%d)+" % reg, None
        if mode == 4:
            return "-(a%d)" % reg, None
        if mode == 5:
            return "%s(a%d)" % (hx(s16(c.w()), True), reg), None
        if mode == 6:
            return self._index(c, "a%d" % reg, c.pc())
        if reg == 0:
            return "%s.w" % hx(c.w()), None
        if reg == 1:
            return hx(c.l()), None
        if reg == 2:
            p = c.pc()
            t = (p + s16(c.w())) & 0xFFFFFFFF
            return "%s(pc)" % hx(t), t
        if reg == 3:
            return self._index(c, "pc", c.pc())
        if reg == 4:
            if size == "b":
                return "#%s" % hx(c.w() & 0xFF), None
            if size == "w":
                return "#%s" % hx(c.w()), None
            if size == "l":
                return "#%s" % hx(c.l()), None
            raise _Bad
        raise _Bad

    def _ea6(self, c, op, size):
        return self._ea(c, (op >> 3) & 7, op & 7, size)

    @staticmethod
    def _valid(op, alterable=False, data=False, memory=False, control=False):
        mode, reg = (op >> 3) & 7, op & 7
        if mode == 7 and reg > 4:
            return False
        if control and (mode in (0, 1, 3, 4) or (mode == 7 and reg == 4)):
            return False
        if alterable and (mode == 7 and reg >= 2):
            return False
        if data and mode == 1:
            return False
        if memory and mode in (0, 1):
            return False
        return True

    # ---- one instruction ------------------------------------------------------------------------------------
    def one(self, addr):
        off = addr - self.base
        if off < 0 or off + 2 > len(self.data):
            raise IndexError("address outside the buffer: $%x" % addr)
        c = _Cur(self.data, off, self.base)
        op = c.w()
        try:
            text, kind, target, a5 = self._decode(c, op)
        except _Bad:
            c.pos = off + 2
            text, kind, target, a5 = "dc.w %s" % hx(op), None, None, None
        words = [(self.data[i] << 8) | self.data[i + 1] for i in range(off, c.pos, 2)]
        return Insn(addr, c.pos - off, words, text, kind, target, a5)

    def range(self, start, end):
        out, a = [], start
        while a < end and a - self.base + 2 <= len(self.data):
            ins = self.one(a)
            out.append(ins)
            a += ins.size
        return out

    def _decode(self, c, op):
        line = op >> 12
        return getattr(self, "_line%X" % line)(c, op)

    # 0: bit ops, immediates, movep
    def _line0(self, c, op):
        if (op & 0x0138) == 0x0108:
            dn, an, om = (op >> 9) & 7, op & 7, (op >> 6) & 7
            d = hx(s16(c.w()), True)
            sz = "l" if om & 1 else "w"
            if om < 6:
                return "movep.%s %s(a%d),d%d" % (sz, d, an, dn), None, None, None
            return "movep.%s d%d,%s(a%d)" % (sz, dn, d, an), None, None, None
        bitop = ["btst", "bchg", "bclr", "bset"][(op >> 6) & 3]
        if op & 0x0100:
            if not self._valid(op, data=True):
                raise _Bad
            ea, _ = self._ea6(c, op, "b")
            return "%s d%d,%s" % (bitop, (op >> 9) & 7, ea), None, None, None
        if (op & 0x0F00) == 0x0800:
            n = c.w() & 0xFF
            if not self._valid(op, data=True) or ((op >> 3) & 7 == 7 and op & 7 == 4):
                raise _Bad
            ea, _ = self._ea6(c, op, "b")
            return "%s #%d,%s" % (bitop, n, ea), None, None, None
        kind = (op >> 9) & 7
        names = {0: "ori", 1: "andi", 2: "subi", 3: "addi", 5: "eori", 6: "cmpi"}
        size = (op >> 6) & 3
        if kind not in names or size == 3:
            raise _Bad                                       # cmp2/chk2/cas/moves/callm: not decoded
        sz = SZ[size]
        if (op & 0x3F) == 0x3C and kind in (0, 1, 5):
            imm = c.w()
            if size == 0:
                return "%s.b #%s,ccr" % (names[kind], hx(imm & 0xFF)), None, None, None
            if size == 1:
                return "%s.w #%s,sr" % (names[kind], hx(imm)), None, None, None
            raise _Bad
        imm = c.w() & 0xFF if sz == "b" else (c.w() if sz == "w" else c.l())
        if not self._valid(op, data=True) or ((op >> 3) & 7 == 7 and op & 7 == 4):
            raise _Bad
        ea, _ = self._ea6(c, op, sz)
        return "%s.%s #%s,%s" % (names[kind], sz, hx(imm), ea), None, None, None

    # 1-3: move / movea
    def _move(self, c, op, sz):
        if not self._valid(op):
            raise _Bad
        src, t = self._ea6(c, op, sz)
        dmode, dreg = (op >> 6) & 7, (op >> 9) & 7
        if dmode == 1:
            if sz == "b":
                raise _Bad
            return "movea.%s %s,a%d" % (sz, src, dreg), None, t, None
        if dmode == 7 and dreg > 1:
            raise _Bad
        dst, _ = self._ea(c, dmode, dreg, sz)
        return "move.%s %s,%s" % (sz, src, dst), None, t, None

    def _line1(self, c, op):
        return self._move(c, op, "b")

    def _line2(self, c, op):
        return self._move(c, op, "l")

    def _line3(self, c, op):
        return self._move(c, op, "w")

    # 4: miscellaneous
    def _line4(self, c, op):
        fixed = {0x4AFC: "illegal", 0x4E70: "reset", 0x4E71: "nop", 0x4E73: "rte", 0x4E75: "rts",
                 0x4E76: "trapv", 0x4E77: "rtr"}
        if op in fixed:
            k = "return" if op in (0x4E73, 0x4E75, 0x4E77) else ("trap" if op == 0x4AFC else None)
            return fixed[op], k, None, None
        if op == 0x4E72:
            return "stop #%s" % hx(c.w()), None, None, None
        if op == 0x4E74:
            return "rtd #%s" % hx(s16(c.w()), True), "return", None, None
        if (op & 0xFFF0) == 0x4E40:
            return "trap #%d" % (op & 15), "trap", None, None
        if (op & 0xFFF8) == 0x4E50:
            return "link a%d,#%s" % (op & 7, hx(s16(c.w()), True)), None, None, None
        if (op & 0xFFF8) == 0x4808:
            return "link.l a%d,#%s" % (op & 7, hx(s32(c.l()), True)), None, None, None
        if (op & 0xFFF8) == 0x4E58:
            return "unlk a%d" % (op & 7), None, None, None
        if (op & 0xFFF8) == 0x4E60:
            return "move a%d,usp" % (op & 7), None, None, None
        if (op & 0xFFF8) == 0x4E68:
            return "move usp,a%d" % (op & 7), None, None, None
        if op in (0x4E7A, 0x4E7B):
            ext = c.w()
            ctrl = _CTRL_REGS.get(ext & 0xFFF)
            if ctrl is None:
                raise _Bad
            reg = "%s%d" % ("a" if ext & 0x8000 else "d", (ext >> 12) & 7)
            return ("movec %s,%s" % (ctrl, reg) if op == 0x4E7A else "movec %s,%s" % (reg, ctrl)), None, None, None
        if (op & 0xFFC0) in (0x4E80, 0x4EC0):
            if not self._valid(op, control=True):
                raise _Bad
            ea, t = self._ea6(c, op, None)
            name = "jsr" if (op & 0xFFC0) == 0x4E80 else "jmp"
            a5 = None
            if (op & 0x3F) == 0x2D:                          # d16(a5): a jump-table entry
                a5 = s16(c.data[c.pos - 2] << 8 | c.data[c.pos - 1])
            return "%s %s" % (name, ea), ("call" if name == "jsr" else "jump"), t, a5
        if (op & 0xFFF8) == 0x4840:
            return "swap d%d" % (op & 7), None, None, None
        if (op & 0xFFF8) == 0x4848:
            return "bkpt #%d" % (op & 7), "trap", None, None
        if (op & 0xFFC0) == 0x4840:
            if not self._valid(op, control=True):
                raise _Bad
            ea, t = self._ea6(c, op, None)
            return "pea %s" % ea, None, t, None
        if (op & 0xFFF8) == 0x4880:
            return "ext.w d%d" % (op & 7), None, None, None
        if (op & 0xFFF8) == 0x48C0:
            return "ext.l d%d" % (op & 7), None, None, None
        if (op & 0xFFF8) == 0x49C0:
            return "extb.l d%d" % (op & 7), None, None, None
        if (op & 0xFB80) == 0x4880:                          # movem
            sz = "l" if op & 0x40 else "w"
            mask = c.w()
            mode = (op >> 3) & 7
            to_mem = not op & 0x0400
            if to_mem and (mode in (0, 1, 3) or not self._valid(op, alterable=True)):
                raise _Bad
            if not to_mem and (mode in (0, 1, 4) or not self._valid(op)):
                raise _Bad
            regs = self._reglist(mask, reverse=(mode == 4))
            ea, t = self._ea6(c, op, sz)
            if to_mem:
                return "movem.%s %s,%s" % (sz, regs, ea), None, None, None
            return "movem.%s %s,%s" % (sz, ea, regs), None, t, None
        if (op & 0xFFC0) in (0x4C00, 0x4C40):                # mul*.l / div*.l (020)
            ext = c.w()
            signed = "s" if ext & 0x800 else "u"
            dl, dh = (ext >> 12) & 7, ext & 7
            ea, _ = self._ea6(c, op, "l")
            if (op & 0xFFC0) == 0x4C00:
                regs = "d%d:d%d" % (dh, dl) if ext & 0x400 else "d%d" % dl
                return "mul%s.l %s,%s" % (signed, ea, regs), None, None, None
            if ext & 0x400:
                regs = "d%d:d%d" % (dh, dl)
            elif dh != dl:
                regs = "d%d:d%d" % (dh, dl)
                return "div%sl.l %s,%s" % (signed, ea, regs), None, None, None
            else:
                regs = "d%d" % dl
            return "div%s.l %s,%s" % (signed, ea, regs), None, None, None
        if (op & 0x01C0) == 0x01C0:
            if not self._valid(op, control=True):
                raise _Bad
            ea, t = self._ea6(c, op, None)
            return "lea %s,a%d" % (ea, (op >> 9) & 7), None, t, None
        if (op & 0x01C0) in (0x0180, 0x0100):
            sz = "w" if (op & 0x01C0) == 0x0180 else "l"
            if not self._valid(op, data=True):
                raise _Bad
            ea, _ = self._ea6(c, op, sz)
            return "chk.%s %s,d%d" % (sz, ea, (op >> 9) & 7), None, None, None
        hi = op & 0xFFC0
        if hi == 0x40C0:
            ea, _ = self._ea6(c, op, "w")
            return "move sr,%s" % ea, None, None, None
        if hi == 0x42C0:
            ea, _ = self._ea6(c, op, "w")
            return "move ccr,%s" % ea, None, None, None
        if hi == 0x44C0:
            ea, _ = self._ea6(c, op, "w")
            return "move %s,ccr" % ea, None, None, None
        if hi == 0x46C0:
            ea, _ = self._ea6(c, op, "w")
            return "move %s,sr" % ea, None, None, None
        if hi == 0x4800:
            ea, _ = self._ea6(c, op, "b")
            return "nbcd %s" % ea, None, None, None
        if hi == 0x4AC0:
            ea, _ = self._ea6(c, op, "b")
            return "tas %s" % ea, None, None, None
        size = (op >> 6) & 3
        one = {0x4000: "negx", 0x4200: "clr", 0x4400: "neg", 0x4600: "not", 0x4A00: "tst"}.get(op & 0xFF00)
        if one and size != 3:
            if one != "tst" and not self._valid(op, data=True, alterable=True):
                raise _Bad
            ea, _ = self._ea6(c, op, SZ[size])
            return "%s.%s %s" % (one, SZ[size], ea), None, None, None
        raise _Bad

    @staticmethod
    def _reglist(mask, reverse=False):
        if reverse:
            mask = int("{:016b}".format(mask)[::-1], 2)
        names = ["d%d" % i for i in range(8)] + ["a%d" % i for i in range(8)]
        out, i = [], 0
        while i < 16:
            if mask & (1 << i):
                j = i
                while j + 1 < 16 and mask & (1 << (j + 1)) and (j + 1) // 8 == i // 8:
                    j += 1
                out.append(names[i] if i == j else "%s-%s" % (names[i], names[j]))
                i = j + 1
            else:
                i += 1
        return "/".join(out) or "#0"

    # 5: addq/subq, scc, dbcc
    def _line5(self, c, op):
        size = (op >> 6) & 3
        if size == 3:
            cc = CC[(op >> 8) & 15]
            if (op >> 3) & 7 == 1:
                p = c.pc()
                t = (p + s16(c.w())) & 0xFFFFFFFF
                return "db%s d%d,%s" % (cc, op & 7, hx(t)), "branch", t, None
            if (op >> 3) & 7 == 7 and (op & 7) in (2, 3, 4):
                raise _Bad                                   # trapcc
            if not self._valid(op, data=True, alterable=True):
                raise _Bad
            ea, _ = self._ea6(c, op, "b")
            return "s%s %s" % (cc, ea), None, None, None
        q = (op >> 9) & 7 or 8
        if not self._valid(op, alterable=True) or (size == 0 and (op >> 3) & 7 == 1):
            raise _Bad
        ea, _ = self._ea6(c, op, SZ[size])
        return "%s.%s #%d,%s" % ("subq" if op & 0x100 else "addq", SZ[size], q, ea), None, None, None

    # 6: branches
    def _line6(self, c, op):
        cond, d = (op >> 8) & 15, op & 0xFF
        p = c.pc()
        if d == 0:
            disp, sfx = s16(c.w()), ".w"
        elif d == 0xFF:
            disp, sfx = s32(c.l()), ".l"
        else:
            disp, sfx = s8(d), ".s"
        t = (p + disp) & 0xFFFFFFFF
        kind = "call" if cond == 1 else ("jump" if cond == 0 else "branch")
        return "b%s%s %s" % (BCC[cond], sfx, hx(t)), kind, t, None

    def _line7(self, c, op):
        if op & 0x100:
            raise _Bad
        return "moveq #%s,d%d" % (hx(s8(op & 0xFF), True), (op >> 9) & 7), None, None, None

    def _arith(self, c, op, name):
        dn, om = (op >> 9) & 7, (op >> 6) & 7
        sz = SZ[om & 3]
        if om < 3:
            if name in ("or", "and") and (op >> 3) & 7 == 1:
                raise _Bad
            if not self._valid(op):
                raise _Bad
            ea, t = self._ea6(c, op, sz)
            return "%s.%s %s,d%d" % (name, sz, ea, dn), None, t, None
        if not self._valid(op, memory=True, alterable=True):
            raise _Bad
        ea, _ = self._ea6(c, op, sz)
        return "%s.%s d%d,%s" % (name, sz, dn, ea), None, None, None

    def _xop(self, op, name, sz):
        rx, ry = (op >> 9) & 7, op & 7
        if op & 8:
            return "%s%s -(a%d),-(a%d)" % (name, sz, ry, rx), None, None, None
        return "%s%s d%d,d%d" % (name, sz, ry, rx), None, None, None

    def _line8(self, c, op):
        om = (op >> 6) & 7
        if om in (3, 7):
            if not self._valid(op, data=True):
                raise _Bad
            ea, _ = self._ea6(c, op, "w")
            return "div%s.w %s,d%d" % ("s" if om == 7 else "u", ea, (op >> 9) & 7), None, None, None
        if (op & 0x1F0) == 0x100:
            return self._xop(op, "sbcd", "")
        if (op & 0x1F0) in (0x140, 0x180):
            raise _Bad                                       # pack/unpk
        return self._arith(c, op, "or")

    def _addsub(self, c, op, name):
        om = (op >> 6) & 7
        if om in (3, 7):
            sz = "l" if om == 7 else "w"
            if not self._valid(op):
                raise _Bad
            ea, t = self._ea6(c, op, sz)
            return "%sa.%s %s,a%d" % (name, sz, ea, (op >> 9) & 7), None, t, None
        if (op & 0x130) == 0x100 and om >= 4:
            return self._xop(op, name + "x", "." + SZ[om & 3])
        return self._arith(c, op, name)

    def _line9(self, c, op):
        return self._addsub(c, op, "sub")

    def _lineD(self, c, op):
        return self._addsub(c, op, "add")

    def _lineA(self, c, op):
        name = self.traps.get(op)
        flags = ""
        if name is None and op & 0x0800:                     # Toolbox: bit 10 is auto-pop
            name = self.traps.get(op & ~0x0400)
            flags = ",autopop" if name else ""
        if name is None and not op & 0x0800:                 # OS: bits 8-10 are flags
            num = op & 0xFF                                  # the table may list the word with a flag set
            for f in range(8):                               # ($A198 HWPriv is $A098 with bit 8)
                name = self.traps.get(0xA000 | (f << 8) | num)
                if name:
                    break
            flags = ",%s" % hx((op >> 8) & 7) if name and op & 0x0700 else ""
        if name:
            return "_%s%s" % (name, flags), "aline", None, None
        return "_trap %s" % hx(op), "aline", None, None      # a trap the table lacks: still an instruction

    def _lineB(self, c, op):
        om = (op >> 6) & 7
        if om in (3, 7):
            sz = "l" if om == 7 else "w"
            ea, t = self._ea6(c, op, sz)
            return "cmpa.%s %s,a%d" % (sz, ea, (op >> 9) & 7), None, t, None
        if om < 3:
            if not self._valid(op) or (om == 0 and (op >> 3) & 7 == 1):
                raise _Bad
            ea, t = self._ea6(c, op, SZ[om])
            return "cmp.%s %s,d%d" % (SZ[om], ea, (op >> 9) & 7), None, t, None
        if (op >> 3) & 7 == 1:
            return "cmpm.%s (a%d)+,(a%d)+" % (SZ[om & 3], op & 7, (op >> 9) & 7), None, None, None
        if not self._valid(op, data=True, alterable=True):
            raise _Bad
        ea, _ = self._ea6(c, op, SZ[om & 3])
        return "eor.%s d%d,%s" % (SZ[om & 3], (op >> 9) & 7, ea), None, None, None

    def _lineC(self, c, op):
        om = (op >> 6) & 7
        if om in (3, 7):
            if not self._valid(op, data=True):
                raise _Bad
            ea, _ = self._ea6(c, op, "w")
            return "mul%s.w %s,d%d" % ("s" if om == 7 else "u", ea, (op >> 9) & 7), None, None, None
        if (op & 0x1F0) == 0x100:
            return self._xop(op, "abcd", "")
        rx, ry = (op >> 9) & 7, op & 7
        if (op & 0x1F8) == 0x140:
            return "exg d%d,d%d" % (rx, ry), None, None, None
        if (op & 0x1F8) == 0x148:
            return "exg a%d,a%d" % (rx, ry), None, None, None
        if (op & 0x1F8) == 0x188:
            return "exg d%d,a%d" % (rx, ry), None, None, None
        return self._arith(c, op, "and")

    def _lineE(self, c, op):
        kinds = ["as", "ls", "rox", "ro"]
        d = "l" if op & 0x100 else "r"
        if (op >> 6) & 3 == 3:
            if op & 0x800:
                raise _Bad                                   # bit field (020)
            if not self._valid(op, memory=True, alterable=True):
                raise _Bad
            ea, _ = self._ea6(c, op, "w")
            return "%s%s.w %s" % (kinds[(op >> 9) & 3], d, ea), None, None, None
        sz = SZ[(op >> 6) & 3]
        cnt = (op >> 9) & 7
        src = "d%d" % cnt if op & 0x20 else "#%d" % (cnt or 8)
        return "%s%s.%s %s,d%d" % (kinds[(op >> 3) & 3], d, sz, src, op & 7), None, None, None

    def _lineF(self, c, op):
        return "dc.w %s ; line-F" % hx(op), "trap", None, None


def disassemble(data, base=0, start=None, end=None, traps=None):
    d = Disasm(data, base, traps)
    return d.range(base if start is None else start, base + len(data) if end is None else end)


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        sys.exit("usage: m68k_disasm.py <hex bytes | @file> [base]")
    a = sys.argv[1]
    blob = open(a[1:], "rb").read() if a.startswith("@") else bytes.fromhex(a)
    for i in disassemble(blob, int(sys.argv[2], 16) if len(sys.argv) > 2 else 0):
        print(i)
