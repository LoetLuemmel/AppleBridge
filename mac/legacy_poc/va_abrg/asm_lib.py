def L(s): return struct.unpack(">I", s.encode("mac_roman"))[0]
PACK8 = 0xA816
class Asm:
    def __init__(s): s.out = []; s.lab = {}; s.fix = []
    def w(s, *ws): s.out += [x & 0xffff for x in ws]
    def l(s, v): s.w(v >> 16, v)
    def here(s): return 2 * len(s.out)
    def label(s, n): assert n not in s.lab, n; s.lab[n] = s.here()
    def bs(s, op, n): s.fix.append(("s", len(s.out), n, s.here() + 2)); s.w(op << 8)
    def pc16(s, op, n): s.w(op); s.fix.append(("w", len(s.out), n, s.here())); s.w(0)
    def bra(s, n): s.pc16(0x6000, n)
    def done(s):
        for k, i, n, base in s.fix:
            d = s.lab[n] - base
            if k == "s": assert -128 <= d <= 127 and d != 0, (n, d); s.out[i] |= d & 0xff
            else: assert -32768 <= d <= 32767; s.out[i] = d & 0xffff
        return b"".join(struct.pack(">H", x) for x in s.out)
def create_list(a, done):
    a.w(0x4267, 0x42A7, 0x42A7, 0x4227, 0x486E, 0xFFF8, 0x303C, 0x0706, PACK8, 0x361F)
    a.pc16(0x6600, done)                 # bne.w done
def finish(a, p):
    a.w(0x206E, 0x000C, 0x0C90); a.l(L("null")); a.bs(0x67, p + "disp")
    a.w(0x4267, 0x2F08, 0x2F3C); a.l(L("----"))
    a.w(0x486E, 0xFFF8, 0x303C, 0x0610, PACK8, 0x548F)
    a.label(p + "disp"); a.w(0x4267, 0x486E, 0xFFF8, 0x303C, 0x0204, PACK8, 0x548F)
    a.label(p + "done"); a.w(0x3D43, 0x0014, 0x4CDF, 0x1CF8, 0x4E5E, 0x205F, 0x4FEF, 0x000C, 0x4ED0)
