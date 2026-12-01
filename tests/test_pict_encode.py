"""The splash-lesson PICT encoder (host/tools/pict_encode.py, 2026-12-01).

QuickDraw itself is the real judge (the lesson drew this exact encoder's output with
GetPicture/DrawPicture on System 7.6.1); these checks pin the structure so a later edit
cannot silently produce a picture DrawPicture refuses. Stdlib only - no Pillow needed.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "host", "tools"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "host"))
import pict_encode as P          # noqa: E402
from gif_to_rez import unpackbits_row   # noqa: E402


def _pict(w=300, h=4):
    pixels = bytes((x + y) % 7 for y in range(h) for x in range(w))
    return P.encode(pixels, P.system_palette(), w, h), pixels


def test_header_frame_and_version_2():
    data, _ = _pict()
    size, t, l, b, r = struct.unpack(">Hhhhh", data[:10])
    assert size == len(data) & 0xFFFF
    assert (t, l, b, r) == (0, 0, 4, 300)
    assert data[10:14] == b"\x00\x11\x02\xff", "VersionOp + version 2"
    assert data[14:16] == b"\x0c\x00", "extended v2 header op"


def test_ends_with_end_of_picture_on_a_word_boundary():
    for w in (199, 200, 300):
        data, _ = _pict(w, 3)
        assert data.endswith(b"\x00\xff")
        assert (len(data) - 10) % 2 == 0, "opcodes must stay word-aligned"


def test_rows_unpack_to_the_pixels():
    w, h = 300, 4
    data, pixels = _pict(w, h)
    i = data.index(b"\x00\x98") + 2
    i += 2 + 8 + 2 + 2 + 4 + 4 + 4 + 2 + 2 + 2 + 2 + 4 + 4 + 4      # PixMap minus baseAddr
    i += 8 + 256 * 8                                                 # ColorTable
    i += 8 + 8 + 2                                                   # src, dst, mode
    out = bytearray()
    for _ in range(h):
        n = struct.unpack(">H", data[i:i + 2])[0]                    # rowBytes > 250: word counts
        row, _ = unpackbits_row(data[i + 2:i + 2 + n], 0, w)
        out += row
        i += 2 + n
    assert bytes(out) == pixels


def test_system_palette_is_white_first_black_last():
    pal = P.system_palette()
    assert len(pal) == 256 and pal[0] == (255, 255, 255) and pal[255] == (0, 0, 0)


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
