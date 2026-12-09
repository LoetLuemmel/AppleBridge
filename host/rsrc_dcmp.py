"""rsrc_dcmp.py - System 7's compressed resources, decompressed on the host.

A resource whose data starts with A8 9F 65 72 is compressed. The Resource
Manager expands it transparently on GetResource; a reader that takes the fork
apart itself - READFILE/R, the aete catalog - gets the packed bytes. Found on
dev2019 (2026-12-09): nine of Apple's scripting additions (Display Dialog,
File Commands, Numerics ...) and Desktop Patterns carry a compressed 'aete'.

Decompressing on the host, not in the daemon, keeps the daemon off the
Resource Manager: FSpOpenResFile on a file that is already open hands back the
running program's own refNum (see mac/src/fileio.c, ReadRangeVerb).

Ported from rsrcfork 1.8.0 by dgelessus (rsrcfork/compress/dcmp0.py, dcmp1.py,
common.py), MIT License, Copyright (c) 2016 dgelessus:

    Permission is hereby granted, free of charge, to any person obtaining a copy
    of this software and associated documentation files (the "Software"), to deal
    in the Software without restriction, including without limitation the rights
    to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
    copies of the Software, and to permit persons to whom the Software is
    furnished to do so, subject to the following conditions:
    The above copyright notice and this permission notice shall be included in
    all copies or substantial portions of the Software.
    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND.

Only "type 8" (header 0x0801) with 'dcmp' 0 and 1 is carried over. "Type 9"
(Desktop Patterns: Apple's 'dcmp' 3; Canvas 3.0: its own 'dcmp' 14) is not
ported: given the decompressor's code (`dcmp_lookup`), rsrc_dcmp_emu runs it in
a 68K emulator, and without that it is refused by name. This module itself
stays stdlib only (D-007).
"""

import struct

__all__ = ["is_compressed", "decompress", "DecompressError", "SIGNATURE"]

SIGNATURE = b"\xa8\x9fer"


class DecompressError(ValueError):
    pass


def is_compressed(data):
    return data[:4] == SIGNATURE


# Fixed two-byte literals, 'dcmp' 0, codes 0x4b..0xfd (rsrcfork's table).
_T0 = (
    b"\x00\x00N\xba\x00\x08Nu\x00\x0c"
    b"N\xad S/\x0ba\x00\x00\x10p\x00/\x00Hn"
    b" P n/.\xff\xfcH\xe7?<\x00\x04\xff\xf8"
    b"/\x0c \x06N\xedNV hN^\x00\x01X\x8f"
    b"O\xef\x00\x02\x00\x18`\x00\xff\xffP\x8fN\x90\x00\x06"
    b"&n\x00\x14\xff\xf4L\xee\x00\n\x00\x0eA\xeeL\xdf"
    b"H\xc0\xff\xf0-@\x00\x120.p\x01/( T"
    b"g\x00\x00 \x00\x1c _\x18\x00&oHx\x00\x16"
    b"A\xfa0<(@r\x00(n \x0cf\x00 k"
    b"/\x07U\x8f\x00(\xff\xfe\xff\xec\"\xd8 \x0b\x00\x0f"
    b"Y\x8f/<\xff\x00\x01\x18\x81\xe1J\x00N\xb0\xff\xe8"
    b"H\xc7\x00\x03\x00\"\x00\x07\x00\x1ag\x06g\x08N\xf9"
    b"\x00$ x\x08\x00f\x04\x00*N\xd00(&_"
    b"g\x04\x000C\xee?\x00 \x1f\x00\x1e\xff\xf6 ."
    b"B\xa7 \x07\xff\xfa`\x02=@\x0c@f\x06\x00&"
    b"-H/\x01p\xff`\x04\x18\x80J@\x00@\x00,"
    b"/\x08\x00\x11\xff\xe4!@&@\xff\xf2BnN\xb9"
    b"=|\x008\x00\r`\x06B. <g\x0c-h"
    b"f\x08J.J\xae\x00.H@\"_\"\x00g\n"
    b"0\x07Bg\x002 (\x00\tHz\x02\x00/+"
    b"\x00\x05\"nf\x02\xe5\x80g\x0ef\n\x00P>\x00"
    b"f\x0c.\x00\xff\xee m @\xff\xe0S@`\x08"
    b"\x04\x80\x00h\x0b|D\x00A\xe8HA"
)
TABLE0 = [_T0[i:i + 2] for i in range(0, len(_T0), 2)]
assert len(TABLE0) == 0xfe - 0x4b

# Fixed two-byte literals, 'dcmp' 1, codes 0xd5..0xfd.
_T1 = (
    b"\x00\x00\x00\x01\x00\x02"
    b"\x00\x03.\x01>\x01\x01\x01\x1e\x01\xff\xff\x0e\x011\x00"
    b"\x11\x12\x01\x0732\x129\xed\x10\x01'#\"\x017"
    b"\x07\x06\x01\x17\x01#\x00\xff\x00/\x07\x0e\xfd<\x015"
    b"\x01\x15\x01\x02\x00\x07\x00>\x05\xd5\x02\x01\x06\x07\x07\x08"
    b"0\x01\x013\x00\x10\x17\x167>67"
)
TABLE1 = [_T1[i:i + 2] for i in range(0, len(_T1), 2)]
assert len(TABLE1) == 0xfe - 0xd5


class _In:
    def __init__(self, b):
        self.b, self.i = b, 0

    def take(self, n):
        if self.i + n > len(self.b):
            raise DecompressError(f"read {n} bytes past the end at {self.i}")
        v = self.b[self.i:self.i + n]
        self.i += n
        return v

    def byte(self):
        return self.take(1)[0]

    def varint(self):
        """The variable-length integer of the 0xfe codes (signed)."""
        h = self.byte()
        if h == 0xff:
            return int.from_bytes(self.take(4), "big", signed=True)
        if h >= 0x80:
            return int.from_bytes(bytes([(h - 0xc0) & 0xff]) + self.take(1), "big", signed=True)
        return int.from_bytes(bytes([h]), "big", signed=True)


def _dcmp0(src):
    out, lit = [], []
    while True:
        b = src.byte()
        if b < 0x20:                                 # literal; >= 0x10 also stored
            n2 = src.byte() if b in (0x00, 0x10) else b & 0xf
            v = src.take(2 * n2)
            if b >= 0x10:
                lit.append(v)
            out.append(v)
        elif b in (0x20, 0x21):                       # back-reference, 2-byte form
            out.append(lit[0x28 + ((b - 0x20) << 8 | src.byte())])
        elif b == 0x22:                               # back-reference, 3-byte form
            out.append(lit[0x28 + int.from_bytes(src.take(2), "big")])
        elif b < 0x4b:                                # back-reference, 1-byte form
            out.append(lit[b - 0x23])
        elif b < 0xfe:                                # fixed table
            out.append(TABLE0[b - 0x4b])
        elif b == 0xfe:
            kind = src.byte()
            if kind == 0x00:                          # segment-loader jump table entries
                seg = src.varint()
                tail = b"?<" + seg.to_bytes(2, "big", signed=False) + b"\xa9\xf0"
                out.append(tail)
                count = src.varint()
                if count <= 0:
                    raise DecompressError("jump table count must be positive")
                cur = src.varint()
                out.append(cur.to_bytes(2, "big", signed=False) + tail)
                for _ in range(1, count):
                    cur = (cur + src.varint() - 6) & 0xffff
                    out.append(cur.to_bytes(2, "big") + tail)
            elif kind in (0x02, 0x03):                # repeat 1 or 2 bytes
                width = 1 if kind == 0x02 else 2
                try:
                    v = src.varint().to_bytes(width, "big", signed=False)
                except OverflowError:
                    raise DecompressError("repeat value out of range") from None
                count = src.varint() + 1
                if count <= 0:
                    raise DecompressError("repeat count must be positive")
                out.append(v * count)
            elif kind == 0x04:                        # 16-bit differences
                first = src.varint()
                out.append(first.to_bytes(2, "big", signed=True))
                cur = first & 0xffff
                for _ in range(src.varint()):
                    cur = (cur + int.from_bytes(src.take(1), "big", signed=True)) & 0xffff
                    out.append(cur.to_bytes(2, "big"))
            elif kind == 0x06:                        # 32-bit differences
                first = src.varint()
                out.append(first.to_bytes(4, "big", signed=True))
                cur = first & 0xffffffff
                for _ in range(src.varint()):
                    cur = (cur + src.varint()) & 0xffffffff
                    out.append(cur.to_bytes(4, "big"))
            else:
                raise DecompressError(f"unknown extended code 0x{kind:02x}")
        elif b == 0xff:
            return b"".join(out)
        else:
            raise DecompressError(f"unknown tag byte 0x{b:02x}")


def _dcmp1(src):
    out, lit = [], []
    while True:
        b = src.byte()
        if b < 0x20:                                  # literal, 1-byte header
            v = src.take((b & 0xf) + 1)
            if b >= 0x10:
                lit.append(v)
            out.append(v)
        elif b < 0xd0:                                # back-reference, 1-byte form
            out.append(lit[b - 0x20])
        elif b in (0xd0, 0xd1):                       # literal, 2-byte header
            v = src.take(src.byte())
            if b == 0xd1:
                lit.append(v)
            out.append(v)
        elif b == 0xd2:                               # back-reference, 2-byte form
            out.append(lit[src.byte() + 0xb0])
        elif 0xd5 <= b < 0xfe:                        # fixed table
            out.append(TABLE1[b - 0xd5])
        elif b == 0xfe:
            kind = src.byte()
            if kind != 0x02:
                raise DecompressError(f"unknown extended code 0x{kind:02x}")
            try:
                v = src.varint().to_bytes(1, "big", signed=False)
            except OverflowError:
                raise DecompressError("repeat value out of range") from None
            out.append(v * (src.varint() + 1))
        elif b == 0xff:
            return b"".join(out)
        else:
            raise DecompressError(f"unknown tag byte 0x{b:02x}")


def type9_dcmp(data):
    """The 'dcmp' id a type-9 compressed resource asks for, else None."""
    if len(data) >= 18 and is_compressed(data) and data[6:8] == b"\x09\x01":
        return struct.unpack(">h", data[12:14])[0]
    return None


def decompress(data, dcmp_lookup=None):
    """Compressed resource data (signature included) -> the original bytes.

    Type 9 needs `dcmp_lookup(id) -> the 'dcmp' resource's bytes or None`: its
    code is run in a 68K emulator (rsrc_dcmp_emu). Checked against the length
    the header declares; a mismatch raises, so a wrong decompression can not
    pass for a short resource."""
    if len(data) < 18 or not is_compressed(data):
        raise DecompressError("not a compressed resource")
    _sig, hlen, ctype, length, rest = struct.unpack(">4sHHI6s", data[:18])
    if hlen != 0x12:
        raise DecompressError(f"header length 0x{hlen:04x}, expected 0x12")
    if ctype == 0x0901:
        dcmp_id = struct.unpack(">h", rest[:2])[0]
        code = dcmp_lookup(dcmp_id) if dcmp_lookup else None
        if not code:
            raise DecompressError(f"type 9 ('dcmp' {dcmp_id}): the decompressor's code was not found")
        import rsrc_dcmp_emu
        out = rsrc_dcmp_emu.run(code, data, DecompressError)
        if len(out) != length:
            raise DecompressError(f"decompressed {len(out)} bytes, header says {length}")
        return out
    if ctype != 0x0801:
        raise DecompressError(f"compression type 0x{ctype:04x} ('dcmp' "
                              f"{struct.unpack('>h', rest[:2])[0]}) not supported")
    _ratio, _expand, dcmp_id, reserved = struct.unpack(">BBhH", rest)
    if reserved:
        raise DecompressError("reserved header field is not zero")
    src = _In(data[18:])
    if dcmp_id == 0:
        out = _dcmp0(src)
        # dcmp 0 writes whole words: an odd declared length drops the last byte.
        if length % 2 and len(out) == length + 1:
            out = out[:-1]
    elif dcmp_id == 1:
        out = _dcmp1(src)
    else:
        raise DecompressError(f"'dcmp' {dcmp_id} not supported")
    if src.i != len(src.b):
        raise DecompressError("data after the end marker")
    if len(out) != length:
        raise DecompressError(f"decompressed {len(out)} bytes, header says {length}")
    return out
