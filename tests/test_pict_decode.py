"""host/pict_decode.py: the image inside a PICT, because macOS 15 no longer renders one.

Measured 2026-12-10: `sips -s format png` on an 8-bit PICT from host/tools/pict_encode.py
answered with a 64x48 image of ONE colour. The picture clipboard (CLIPGET:PICT, 0.8d74)
needs a reader of its own. These tests build pictures the three ways a clipboard sees
them - 8-bit PackBitsRect (the encoder, as ResEdit pastes), a 1-bit BitMap, 32-bit
DirectBits packed by component (as Photoshop pastes) - and read the pixels back.

Run: python3 tests/test_pict_decode.py
"""
import os
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "host"))
sys.path.insert(0, os.path.join(HERE, "..", "host", "tools"))
import pict_decode as P  # noqa: E402
import pict_encode  # noqa: E402
from gif_to_rez import packbits_row  # noqa: E402


def png_pixels(png):
    """(width, height, colour type, rows of raw bytes) of a PNG this project wrote (filter 0 on every row)."""
    o, idat, plte = 8, b"", b""
    while o < len(png):
        n = struct.unpack(">I", png[o:o + 4])[0]
        tag, body = png[o + 4:o + 8], png[o + 8:o + 8 + n]
        if tag == b"IHDR":
            w, h, depth, ctype = struct.unpack(">IIBB", body[:10])
        elif tag == b"IDAT":
            idat += body
        elif tag == b"PLTE":
            plte = body
        o += 12 + n
    raw = zlib.decompress(idat)
    stride = len(raw) // h
    rows = [raw[y * stride + 1:(y + 1) * stride] for y in range(h)]
    return w, h, ctype, depth, rows, plte


def test_an_8_bit_packbits_picture_reads_back_pixel_for_pixel():
    w, h = 20, 7
    pal = [(i, 255 - i, (i * 7) % 256) for i in range(256)]
    pixels = bytes((x * 13 + y * 31) % 256 for y in range(h) for x in range(w))
    pict = pict_encode.encode(pixels, pal, w, h)
    r = P.decode(pict)
    assert (r["width"], r["height"], r["depth"]) == (w, h, 8), r
    pw, ph, ctype, depth, rows, plte = png_pixels(r["png"])
    assert (pw, ph, ctype, depth) == (w, h, 3, 8)
    assert b"".join(row[:w] for row in rows) == pixels
    assert plte[3 * 200:3 * 201] == bytes(pal[200])


def test_a_pict_file_header_is_skipped_and_a_bare_picture_kept():
    pict = pict_encode.encode(bytes(16), [(0, 0, 0)] * 256, 4, 4)
    assert P.strip_file_header(bytes(512) + pict) == pict
    assert P.strip_file_header(pict) == pict
    assert P.frame(pict) == (0, 0, 4, 4)


def _frame(t, l, b, r):
    return struct.pack(">hhhh", t, l, b, r)


def test_a_1_bit_bitmap_is_black_on_white():
    w, h, rb = 16, 3, 2
    rows = [b"\xff\x00", b"\x0f\xf0", b"\x00\x01"]
    fr = _frame(0, 0, h, w)
    ops = struct.pack(">HH", 0x0011, 0x02FF) + struct.pack(">H", 0x0090) + struct.pack(">H", rb) + fr
    ops += fr + fr + struct.pack(">h", 0) + b"".join(rows) + struct.pack(">H", 0x00FF)
    body = fr + ops
    pict = struct.pack(">H", len(body) + 2) + body
    r = P.decode(pict)
    pw, ph, ctype, depth, out, plte = png_pixels(r["png"])
    assert (pw, ph, depth) == (w, h, 1) and out == rows and plte[:6] == bytes((255, 255, 255, 0, 0, 0))


def test_a_32_bit_direct_picture_packed_by_component_reads_back():
    w, h = 9, 4
    px = [((x * 20) % 256, (y * 60) % 256, (x * y * 5) % 256) for y in range(h) for x in range(w)]
    fr = _frame(0, 0, h, w)
    ops = struct.pack(">HH", 0x0011, 0x02FF) + struct.pack(">H", 0x009A) + b"\x00\x00\x00\xff"
    ops += struct.pack(">H", (w * 4) | 0x8000) + fr
    ops += struct.pack(">hhIIIhhhhIII", 0, 4, 0, 0x480000, 0x480000, 16, 32, 3, 8, 0, 0, 0)
    ops += fr + fr + struct.pack(">h", 0)
    for y in range(h):
        row = px[y * w:(y + 1) * w]
        planes = bytes(p[0] for p in row) + bytes(p[1] for p in row) + bytes(p[2] for p in row)
        packed = packbits_row(planes)
        ops += struct.pack(">H", len(packed)) + packed if w * 4 > 250 else struct.pack(">B", len(packed)) + packed
    if len(ops) % 2:
        ops += b"\0"
    ops += struct.pack(">H", 0x00FF)
    body = fr + ops
    pict = struct.pack(">H", (len(body) + 2) & 0xFFFF) + body
    r = P.decode(pict)
    assert (r["width"], r["height"], r["depth"]) == (w, h, 32), r
    pw, ph, ctype, depth, rows, _ = png_pixels(r["png"])
    assert ctype == 2 and b"".join(rows) == b"".join(bytes(p) for p in px)


def test_a_picture_without_a_bitmap_says_so():
    fr = _frame(0, 0, 10, 10)
    body = fr + struct.pack(">HH", 0x0011, 0x02FF) + struct.pack(">H", 0x0031) + fr + struct.pack(">H", 0x00FF)
    try:
        P.decode(struct.pack(">H", len(body) + 2) + body + bytes(40))
    except ValueError as e:
        assert "no bitmap" in str(e)
    else:
        raise AssertionError("a picture of shapes only decoded to an image")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except (AssertionError, ValueError) as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e!r}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
