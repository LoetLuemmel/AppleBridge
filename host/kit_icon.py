"""The kit volume's own icon: the daemon's icon on the "AppleBridge Kit" disk in the guest's Finder.

System 7 draws a custom volume icon when two things hold (2026-11-30):
  1. the volume's ROOT folder has kHasCustomIcon (0x0400) in its Finder flags, and
  2. an invisible file named "Icon\\r" in the root carries the icon family with ID -16455
     ('icl8'/'ICN#'/'ics8'/'ics#').

hfsutils can copy the file in (`hcopy -m` of a MacBinary) but cannot set a FOLDER's Finder flags, so
root_custom_icon() patches the root folder's catalog record in the unmounted image. Both kit builders
use this (install_bridge.export_guest_kit and tools/build_release_kit.py).

The icon data is read from mac/AppleBridge_icon.r, the daemon's own icon source, so the kit and the
daemon cannot drift apart. The artwork is CC BY-SA 2.5 (mac/art/photo-icon/ATTRIBUTION.md).
"""
import os
import re
import struct

import macbinary

ICON_FILE = "Icon\r"
CUSTOM_ICON_ID = -16455
HAS_CUSTOM_ICON = 0x0400
INVISIBLE = 0x4000
FAMILY = ("icl8", "ICN#", "ics8", "ics#")
ICON_R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mac", "AppleBridge_icon.r")


def icon_family(path=ICON_R, rid=128):
    """{type: bytes} for the icon family in a Rez source with plain `data 'TYPE' (ID) { $"..." };` blocks."""
    text = open(path, encoding="utf-8", errors="replace").read()
    out = {}
    for t in FAMILY:
        m = re.search(r"data\s+'%s'\s*\(\s*%d\b[^)]*\)\s*\{(.*?)\};" % (re.escape(t), rid), text, re.S)
        if not m:
            raise ValueError("no 'data %s (%d)' in %s" % (t, rid, path))
        body = re.sub(r"/\*.*?\*/", "", m.group(1), flags=re.S)
        out[t] = bytes.fromhex("".join(re.findall(r'\$"([0-9A-Fa-f\s]*)"', body)).replace(" ", "")
                               .replace("\t", "").replace("\n", ""))
    sizes = {"icl8": 1024, "ICN#": 256, "ics8": 256, "ics#": 64}
    for t, n in sizes.items():
        if len(out[t]) != n:
            raise ValueError("%s is %d bytes, expected %d" % (t, len(out[t]), n))
    return out


def resource_fork(resources, rid=CUSTOM_ICON_ID):
    """A minimal classic resource fork: one resource of each type, all with ID `rid`, no names."""
    types = list(resources)
    data = b""
    offsets = {}
    for t in types:
        offsets[t] = len(data)
        data += struct.pack(">I", len(resources[t])) + resources[t]
    typelist_len = 2 + 8 * len(types)
    refs = b""
    typelist = struct.pack(">h", len(types) - 1)
    for k, t in enumerate(types):
        typelist += t.encode("mac_roman") + struct.pack(">hH", 0, typelist_len + 12 * k)
        refs += struct.pack(">hhI", rid, -1, offsets[t] & 0xFFFFFF) + b"\0\0\0\0"
    map_len = 28 + typelist_len + len(refs)
    head = struct.pack(">IIII", 256, 256 + len(data), len(data), map_len)
    rmap = head + b"\0" * 6 + struct.pack(">HHH", 0, 28, map_len) + typelist + refs
    return head + b"\0" * 240 + data + rmap


def icon_file_macbinary(path=ICON_R):
    """The invisible "Icon\\r" file as MacBinary, ready for `hcopy -m <blob> :`."""
    return macbinary.encode(b"", resource_fork(icon_family(path)), name=ICON_FILE,
                            type_="icon", creator="MACS", flags=INVISIBLE)


def root_custom_icon(image, volume):
    """The image with kHasCustomIcon set on the root folder of HFS volume `volume`, or None if not found.

    The root folder's catalog record has the key (parID 1, volume name) and is a folder record (type 1)
    whose dirID is 2; its DInfo.frFlags sits 30 bytes into the record. Searched as bytes in the whole
    image, so it needs no B-tree walk - and the three checks make a false hit practically impossible.
    """
    name = volume.encode("mac_roman")
    keylen = 1 + 4 + 1 + len(name)
    img = bytearray(image)
    # hfsutils counts the pad byte in the key length when the name length is even (0x19, not 0x18, for an
    # 18-character name - "AppleBridge 0.8d63", 2026-12-03), so both forms are accepted.
    for kl in (keylen, keylen + 1):
        key = bytes([kl, 0]) + struct.pack(">I", 1) + bytes([len(name)]) + name
        rec_off = kl + 1 + ((kl + 1) & 1)              # key length byte + key, padded to even
        at = img.find(key)
        while at >= 0:
            r = at + rec_off
            if img[r] == 1 and struct.unpack_from(">I", img, r + 6)[0] == 2:
                flags = struct.unpack_from(">H", img, r + 30)[0] | HAS_CUSTOM_ICON
                struct.pack_into(">H", img, r + 30, flags)
                return bytes(img)
            at = img.find(key, at + 1)
    return None
