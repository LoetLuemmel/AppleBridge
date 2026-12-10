"""pict_decode.py - the image inside a classic-Mac 'PICT', as a PNG. Stdlib only.

Made for the picture clipboard (CLIPGET:PICT, daemon 0.8d74, 2026-12-10). macOS 15 no
longer renders PICT: `sips -s format png` answers with a blank image of the right size,
so the host needs its own reader to show what is on the guest clipboard.

A PICT is a list of QuickDraw opcodes. A pasted picture - Photoshop, ResEdit, a screen
shot - is in practice ONE bitmap opcode after a short header, and that is what this
decodes:
  $0090 BitsRect   $0091 BitsRgn   $0098 PackBitsRect   $0099 PackBitsRgn   1/2/4/8 bit
  $009A DirectBitsRect   $009B DirectBitsRgn                                16/32 bit
Lines, text and the rest of QuickDraw are not drawn: the reader looks for the first
bitmap opcode, checks its record for sense, and says what it did NOT draw instead of
guessing. Layouts: Inside Macintosh: Imaging With QuickDraw, appendix A (PICT opcodes)
and chapter 4 (PixMap, the pixel-data packing types).
"""
import struct

from screenshot_decode import unpack_bits, raw_to_png, raw_to_png_indexed, _png_chunk

FILE_HEADER = 512                      # a PICT FILE starts with 512 bytes the picture does not use
BITMAP_OPS = {0x0090, 0x0091, 0x0098, 0x0099}
DIRECT_OPS = {0x009A, 0x009B}


def strip_file_header(data):
    """The picture of a PICT file or of a bare 'PICT' resource / scrap: drops the 512-byte file header when there is
    one. A picture's opcodes start after picSize(2)+picFrame(8) with the version opcode - at 10, or at 522 in a file."""
    version = (b"\x00\x11", b"\x11\x01")
    if data[10:12] in version:
        return data
    if data[FILE_HEADER + 10:FILE_HEADER + 12] in version:
        return data[FILE_HEADER:]
    return data


def frame(pict):
    """(top, left, bottom, right) of the picture."""
    return struct.unpack(">hhhh", pict[2:10])


def _rect(b, o):
    t, l, bo, r = struct.unpack(">hhhh", b[o:o + 8])
    return (t, l, bo, r), o + 8


def _rows(b, o, rows, row_bytes, word_packing=False):
    """Pixel rows: unpacked when rowBytes < 8, else each row PackBits-packed behind a byte count (rowBytes <= 250)
    or a word count. word_packing: packType 3 (16-bit pixels), where a count means WORDS."""
    if row_bytes < 8:
        n = rows * row_bytes
        return b[o:o + n], o + n
    out = bytearray()
    for _ in range(rows):
        if row_bytes > 250:
            plen = struct.unpack(">H", b[o:o + 2])[0]
            o += 2
        else:
            plen = b[o]
            o += 1
        chunk = b[o:o + plen]
        if word_packing:
            out += _unpack_words(chunk, row_bytes)
        else:
            row, _end = unpack_bits(chunk, 0, row_bytes)
            out += row
        o += plen
    return bytes(out), o


def _unpack_words(src, expected):
    """PackBits counted in 16-bit words (packType 3)."""
    out, i = bytearray(), 0
    while len(out) < expected and i < len(src):
        c = src[i]
        i += 1
        if c < 128:
            n = (c + 1) * 2
            out += src[i:i + n]
            i += n
        elif c > 128:
            out += src[i:i + 2] * (257 - c)
            i += 2
    if len(out) != expected:
        raise ValueError(f"word-packed row decoded to {len(out)} bytes, expected {expected}")
    return bytes(out)


def _skip_region(b, o):
    return o + struct.unpack(">H", b[o:o + 2])[0]


def _find_bitmap(pict):
    """Offset and opcode of the first plausible bitmap opcode (word-aligned, v2 opcodes are)."""
    for o in range(12, len(pict) - 30, 2):
        op = struct.unpack(">H", pict[o:o + 2])[0]
        if op in BITMAP_OPS:
            rb = struct.unpack(">H", pict[o + 2:o + 4])[0]
            (t, l, bo, r), _ = _rect(pict, o + 4)
            if 0 < (rb & 0x3FFF) < 0x4000 and bo > t and r > l and (rb & 0x3FFF) * 8 >= (r - l):
                return o, op
        elif op in DIRECT_OPS and pict[o + 2:o + 6] == b"\x00\x00\x00\xff":
            return o, op
    return None, None


def decode(data):
    """-> dict(width, height, depth, png) of the picture's first bitmap, or raise ValueError saying why not."""
    pict = strip_file_header(data)
    if len(pict) < 12:
        raise ValueError("too short to be a picture")
    o, op = _find_bitmap(pict)
    if o is None:
        raise ValueError("no bitmap opcode in this picture (it is drawn from lines, shapes or text, which this "
                         "reader does not draw)")
    o += 2
    if op in DIRECT_OPS:
        o += 4                                            # baseAddr, always $000000FF
    rb = struct.unpack(">H", pict[o:o + 2])[0]
    o += 2
    is_pixmap = bool(rb & 0x8000)
    row_bytes = rb & 0x3FFF
    bounds, o = _rect(pict, o)
    width, height = bounds[3] - bounds[1], bounds[2] - bounds[0]
    clut, depth, pack_type, cmp_count = b"", 1, 0, 1
    if is_pixmap:
        (pm_version, pack_type, pack_size, h_res, v_res, pixel_type, depth, cmp_count, cmp_size,
         plane_bytes, pm_table, pm_reserved) = struct.unpack(">hhIIIhhhhIII", pict[o:o + 36])
        o += 36
        if op in BITMAP_OPS:
            seed, flags, size = struct.unpack(">IHH", pict[o:o + 8])
            o += 8
            entries = bytearray(3 * 256)
            for k in range(size + 1):
                idx, r, g, b = struct.unpack(">HHHH", pict[o:o + 8])
                o += 8
                if flags & 0x8000:                         # device table: entries in order, ignore the value
                    idx = k
                if idx < 256:
                    entries[idx * 3:idx * 3 + 3] = bytes((r >> 8, g >> 8, b >> 8))
            clut = bytes(entries)
    _src, o = _rect(pict, o)
    _dst, o = _rect(pict, o)
    o += 2                                                # transfer mode
    if op in (0x0091, 0x0099, 0x009B):
        o = _skip_region(pict, o)

    if op in BITMAP_OPS:
        if depth not in (1, 2, 4, 8):
            raise ValueError(f"indexed picture of depth {depth}")
        pixels, _ = _rows(pict, o, height, row_bytes)
        if not is_pixmap:
            clut = bytes((255, 255, 255, 0, 0, 0))        # a 1-bit BitMap: 0 white, 1 black
        png = raw_to_png_indexed(width, height, depth, row_bytes, clut, pixels)
        return {"width": width, "height": height, "depth": depth, "png": png}

    if depth == 16:
        pixels, _ = _rows(pict, o, height, row_bytes, word_packing=(pack_type in (0, 3) and row_bytes >= 8))
        return {"width": width, "height": height, "depth": 16,
                "png": raw_to_png(width, height, 16, row_bytes, b"", pixels)}
    if depth != 32:
        raise ValueError(f"direct picture of depth {depth}")
    rgb = bytearray()
    if pack_type == 1 or row_bytes < 8:                   # unpacked: xRGB per pixel
        raw, _ = _rows(pict, o, height, row_bytes)
        for y in range(height):
            row = raw[y * row_bytes:(y + 1) * row_bytes]
            for x in range(width):
                rgb += row[x * 4 + 1:x * 4 + 4]
    elif pack_type == 2:                                  # alpha dropped: RGB per pixel, unpacked
        n = width * 3
        for y in range(height):
            rgb += pict[o:o + n]
            o += n
    else:                                                 # 4 (and the default 0): each row PackBits, by component
        comps = cmp_count if cmp_count in (3, 4) else 3
        planes, _ = _rows(pict, o, height, width * comps)
        for y in range(height):
            row = planes[y * width * comps:(y + 1) * width * comps]
            first = (comps - 3) * width                   # an alpha plane comes first and is skipped
            r, g, b = row[first:first + width], row[first + width:first + 2 * width], row[first + 2 * width:]
            for x in range(width):
                rgb += bytes((r[x], g[x], b[x]))
    return {"width": width, "height": height, "depth": 32, "png": _rgb_png(width, height, bytes(rgb))}


def _rgb_png(width, height, rgb):
    import zlib
    stride = width * 3
    raw = b"".join(b"\x00" + rgb[y * stride:(y + 1) * stride] for y in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", zlib.compress(raw, 6))
            + _png_chunk(b"IEND", b""))
