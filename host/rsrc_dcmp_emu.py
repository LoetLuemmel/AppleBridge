"""rsrc_dcmp_emu.py - a 'type 9' compressed resource, expanded by running its own 'dcmp' on the host.

System 7's type-9 compression names a decompressor by id; the Resource Manager runs that
'dcmp' resource - 68K code - from the open resource files, the program's own first, then the
System file. Nobody has documented 'dcmp' 3 (Apple's, in the System file: Desktop Patterns)
or a vendor's private one (Canvas 3.0 ships 'dcmp' 14). Instead of porting each, this module
runs the guest's own code in Unicorn, a 68K emulator, on the packed bytes.

Measured on dev2019, 2026-12-09: Desktop Patterns' 'aete' (dcmp 3) -> 150 bytes, Canvas 3.0's
(dcmp 14) -> 3,314 bytes, each exactly the declared length and a complete 'aete'.

The calling convention, read from 'dcmp' 3 and confirmed by both decompressors unchanged:
  - the code begins with three words; the SECOND is the offset of the decompress entry
    ('dcmp' 3: 0x20, 'dcmp' 14: 0x0A)
  - Pascal convention: a 2-byte result slot, then three pointers pushed left to right:
    the packed data (after the header), the destination, the resource's header
  - no traps: only memory, plus two scratch longwords in low memory ($0B36/$0B3A)
The result is accepted only if the code returned to the caller within the instruction budget.
The output is read back at exactly the declared length, so - unlike type 8 - a length check
cannot catch a wrong decompression here: what does is the parse that follows (an 'aete' that
does not parse is marked parsed: false in the catalog, never dropped).

Unicorn is OPTIONAL: imported only here, and its absence is a DecompressError, so a host
without it keeps reading everything except type 9 (the host server stays stdlib, D-007).
"""

import struct

__all__ = ["run", "available"]

_BUDGET = 50_000_000          # instructions; Canvas's 3 KB took 31,207


def available():
    try:
        import unicorn  # noqa: F401
        return True
    except ImportError:
        return False


def run(code, data, error=ValueError, budget=_BUDGET):
    """code: the 'dcmp' resource; data: the compressed resource (signature included)."""
    try:
        from unicorn import Uc, UC_ARCH_M68K, UC_MODE_BIG_ENDIAN, UcError, UC_HOOK_CODE
        from unicorn.m68k_const import UC_M68K_REG_A7, UC_M68K_REG_PC, UC_CPU_M68K_M68020
    except ImportError:
        raise error("type 9 needs the 68K emulator Unicorn (uv add unicorn / pip install unicorn)") from None
    if len(code) < 8:
        raise error("'dcmp' code too short")
    hlen = struct.unpack(">H", data[4:6])[0]
    length = struct.unpack(">I", data[8:12])[0]
    entry = struct.unpack(">H", code[2:4])[0]
    if entry >= len(code):
        raise error(f"'dcmp' entry 0x{entry:x} outside its {len(code)} bytes")
    CODE, RET, STACK, SRC = 0x10000, 0xFFF0, 0xF0000, 0x100000
    if len(code) > STACK - CODE - 0x10000:
        raise error("'dcmp' code too large")
    dst = (SRC + len(data) + 0x1FFF) & ~0xFFF
    size = (dst + length + 0x10000 + 0xFFFF) & ~0xFFFF
    mu = Uc(UC_ARCH_M68K, UC_MODE_BIG_ENDIAN)
    mu.ctl_set_cpu_model(UC_CPU_M68K_M68020)
    mu.mem_map(0, size)
    mu.mem_write(CODE, bytes(code))
    mu.mem_write(SRC, bytes(data))
    mu.mem_write(RET, b"\x4e\x71" * 8)                         # NOPs to land on
    sp = STACK - 2                                              # function result slot
    for v in (SRC + hlen, dst, SRC):                            # left to right
        sp -= 4
        mu.mem_write(sp, struct.pack(">I", v))
    sp -= 4
    mu.mem_write(sp, struct.pack(">I", RET))
    mu.reg_write(UC_M68K_REG_A7, sp)
    steps = [0]

    def count(uc, _addr, _size, _user):
        steps[0] += 1
        if steps[0] > budget:
            uc.emu_stop()

    mu.hook_add(UC_HOOK_CODE, count)
    try:
        mu.emu_start(CODE + entry, RET)
    except UcError as e:
        raise error(f"'dcmp' faulted: {e} at pc 0x{mu.reg_read(UC_M68K_REG_PC):x}") from None
    if mu.reg_read(UC_M68K_REG_PC) != RET:
        raise error(f"'dcmp' did not return within {budget} instructions")
    return bytes(mu.mem_read(dst, length))
