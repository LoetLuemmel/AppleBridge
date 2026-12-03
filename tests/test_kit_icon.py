"""The kit volume's own icon (host/kit_icon.py): the Icon file, its resource fork, the root-folder flag."""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "host"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "host", "tools"))
import kit_icon      # noqa: E402
import macbinary     # noqa: E402
import rsrc_extract  # noqa: E402


def test_the_family_comes_from_the_daemons_own_icon_source():
    # One source, so the kit and the daemon cannot drift apart.
    fam = kit_icon.icon_family()
    assert {t: len(d) for t, d in fam.items()} == {"icl8": 1024, "ICN#": 256, "ics8": 256, "ics#": 64}


def test_the_fork_holds_the_family_as_custom_icon_resources():
    # Read back with the project's independent resource-map reader, not with the writer's own logic.
    fam = kit_icon.icon_family()
    items = rsrc_extract.resources(kit_icon.resource_fork(fam))
    assert sorted(i["type"] for i in items) == sorted(fam)
    assert all(i["id"] == -16455 for i in items)
    assert all(i["data"] == fam[i["type"]] for i in items)


def test_the_icon_file_is_invisible_and_named_icon_return():
    mb = kit_icon.icon_file_macbinary()
    assert mb[2:2 + mb[1]] == b"Icon\r"
    assert mb[65:73] == b"iconMACS"
    assert mb[73] & 0x40, "not invisible: the Finder would show an 'Icon' file on the kit"
    assert macbinary.decode(mb)["rsrc"] == kit_icon.resource_fork(kit_icon.icon_family())


def _catalog_with_root(volume, dir_id=2, rtype=1, pad_counted=False):
    name = volume.encode("mac_roman")
    keylen = 6 + len(name)
    pad = (keylen + 1) & 1
    key = bytes([keylen + (pad if pad_counted else 0), 0]) + struct.pack(">I", 1) + bytes([len(name)]) + name
    key += b"\0" * pad
    rec = bytes([rtype, 0]) + struct.pack(">HHI", 0, 3, dir_id) + b"\0" * 12 + b"\0" * 8 + b"\x00\x00" + b"\0" * 46
    return b"\xAA" * 512 + key + rec + b"\xAA" * 512, 512 + len(key) + 30


def test_the_root_folder_gets_the_custom_icon_flag():
    img, at = _catalog_with_root("AppleBridge Kit")
    out = kit_icon.root_custom_icon(img, "AppleBridge Kit")
    assert struct.unpack_from(">H", out, at)[0] == 0x0400
    assert len(out) == len(img) and out[:at] == img[:at] and out[at + 2:] == img[at + 2:]


def test_an_even_length_name_is_padded_like_hfs_pads_it():
    img, at = _catalog_with_root("AppleBridge 0.8d59")
    out = kit_icon.root_custom_icon(img, "AppleBridge 0.8d59")
    assert struct.unpack_from(">H", out, at)[0] == 0x0400


def test_an_even_length_name_whose_pad_byte_is_counted_in_the_key_length():
    # hfsutils writes key length 0x19 for an 18-character name: the pad byte counted (AppleBridge 0.8d63, 2026-12-03).
    img, at = _catalog_with_root("AppleBridge 0.8d63", pad_counted=True)
    out = kit_icon.root_custom_icon(img, "AppleBridge 0.8d63")
    assert out is not None and struct.unpack_from(">H", out, at)[0] == 0x0400


def test_a_record_that_is_not_the_root_folder_is_left_alone():
    # Same key, but a file record or another folder ID: no write, and the caller hears about it.
    for kw in ({"dir_id": 17}, {"rtype": 2}):
        img, _ = _catalog_with_root("AppleBridge Kit", **kw)
        assert kit_icon.root_custom_icon(img, "AppleBridge Kit") is None
    assert kit_icon.root_custom_icon(b"z" * 1000, "AppleBridge Kit") is None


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
