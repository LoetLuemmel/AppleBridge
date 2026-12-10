#!/usr/bin/env python3
"""Legacy PoC P6: host/rsrc_patch.py and mac_binary_patch (D-036: any program, only a copy, always recorded).

Pins, on the pinned LostSqrt fixture:
  - parse/build round-trips every resource of a real THINK C application;
  - an in-place edit changes exactly its bytes and nothing else in the fork, and is refused a second time;
  - old bytes that do not match, a length change in place, CODE 0, a missing resource are refused;
  - an append (code cave) rebuilds the fork, keeps every other resource, and reports the cave's code offset;
  - the record lands in the manifest with both hashes; mac_binary_patch refuses dest = src and never writes src.
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "host"))
sys.path.insert(0, ROOT)

import aete  # noqa: E402
import code_map as CM  # noqa: E402
import macbinary  # noqa: E402
import rsrc_patch as R  # noqa: E402

BIN = os.path.join(ROOT, "mac/legacy_poc/bin/LostSqrt.bin")
BLOB = open(BIN, "rb").read()
RSRC = macbinary.decode(BLOB)["rsrc"]
FORK = R.parse(RSRC)


def refused(fn, *a):
    try:
        fn(*a)
    except R.PatchError as e:
        return str(e)
    raise AssertionError("not refused")


def test_round_trip_keeps_every_resource():
    b = R.build(FORK)
    for t, lst in FORK["types"]:
        assert aete.extract(b, t) == aete.extract(RSRC, t), t
    again = R.parse(b)
    assert [(t, [(r["id"], r["attrs"], r["name"]) for r in l]) for t, l in again["types"]] == \
           [(t, [(r["id"], r["attrs"], r["name"]) for r in l]) for t, l in FORK["types"]]


def test_in_place_changes_only_its_bytes():
    seg = CM.CodeMap(RSRC).segments[4]
    old = seg.code[0x100:0x104]
    out, done = R.apply(RSRC, [{"code": 4, "offset": "0x100", "old": old.hex(), "new": "4e71 4e71"}])
    diff = [i for i in range(len(RSRC)) if RSRC[i] != out[i]]
    assert len(out) == len(RSRC) and len(diff) <= 4 and diff
    assert CM.CodeMap(out).segments[4].code[0x100:0x104] == bytes.fromhex("4e714e71")
    assert done[0]["rsrc_offset"] == 0x104                  # near segment: 4-byte header
    assert "patched already" in refused(R.apply, out, [{"code": 4, "offset": "0x100", "old": old.hex(),
                                                        "new": "4e714e71"}])


def test_refusals():
    seg = CM.CodeMap(RSRC).segments[4]
    old = seg.code[0x100:0x104].hex()
    assert "keeps the length" in refused(R.apply, RSRC, [{"code": 4, "offset": "0x100", "old": old, "new": "4e71"}])
    assert "jump table" in refused(R.apply, RSRC, [{"code": 0, "offset": "0", "old": "00", "new": "00"}])
    assert "no resource" in refused(R.apply, RSRC, [{"code": 99, "offset": "0", "old": "00", "new": "00"}])
    assert "not hex" in refused(R.apply, RSRC, [{"code": 4, "offset": "0", "old": "zz", "new": "00"}])


def test_append_is_a_code_cave():
    before = dict(aete.extract(RSRC, b"CODE"))
    out, done = R.apply(RSRC, [{"code": 1, "append": "4e71 4e75"}])
    after = dict(aete.extract(out, b"CODE"))
    assert after[1] == before[1] + bytes.fromhex("4e714e75")
    assert all(after[k] == before[k] for k in before if k != 1)
    assert done[0]["offset"] == "0x%X" % (len(before[1]) - 4)
    m = CM.CodeMap(out)
    ins = m.disasm(1).range(len(before[1]) - 4, len(before[1]))
    assert [i.text for i in ins] == ["nop", "rts"]


def test_record_and_file_cli():
    d = tempfile.mkdtemp()
    try:
        man = os.path.join(d, "manifest.json")
        json.dump({"patches": []}, open(man, "w"))
        seg = CM.CodeMap(RSRC).segments[4]
        edits = [{"code": 4, "offset": "0x100", "old": seg.code[0x100:0x102].hex(), "new": "4e71"}]
        out, done, info = R.patch_file(BLOB, edits)
        assert macbinary.decode(out)["name"] == macbinary.decode(BLOB)["name"]
        assert info["sha256_rsrc_before"] == hashlib.sha256(RSRC).hexdigest()
        rec = R.record(info, done, "src", "dest", guest="mbp2013", why="test", manifest=man)
        assert json.load(open(man))["patches"] == [rec]
        assert rec["original_sha256_rsrc"] != rec["result_sha256_rsrc"] and rec["edits"][0]["resource"] == "CODE 4"
        assert R.main([BIN, os.path.join(d, "p.json"), BIN]) == 1        # dest = src refused before reading
    finally:
        shutil.rmtree(d)


def test_content_hash_ignores_the_reserved_header():
    roundtrip = bytearray(RSRC)
    roundtrip[70] ^= 0xFF                                    # what the guest wrote: reserved header bytes only
    assert hashlib.sha256(bytes(roundtrip)).hexdigest() != hashlib.sha256(RSRC).hexdigest()
    assert R.content_sha256(bytes(roundtrip)) == R.content_sha256(RSRC) == R.content_sha256(R.build(FORK))
    seg = CM.CodeMap(RSRC).segments[4]
    out, _ = R.apply(RSRC, [{"code": 4, "offset": "0x100", "old": seg.code[0x100:0x102].hex(), "new": "4e71"}])
    assert R.content_sha256(out) != R.content_sha256(RSRC)


# The two fresh-agent fixes of P6 (docs/evidence/p6_lostsqrt_run*.md), pinned: both apply to the fixture and both
# put a result pointer under sqrt's argument before the jsr to $408E.
RUN1 = [{"code": 4, "offset": "0x5c84", "old": "4ebae4083d40fff0486efff0486efff23f3c200ea9eb",
         "new": "486efff04ebae404600c4e714e714e714e714e714e71"},
        {"code": 4, "offset": "0x5cee", "old": "4fef000c", "new": "4fef0010"}]
RUN2 = [{"code": 4, "offset": "0x5c76",
         "old": "42a72f3c800000002f3c400040004ebae4083d40fff0486efff0486efff23f3c200ea9eb",
         "new": "42a72f3c800000002f3c40004000486efff04ebae404588f4e714e714e714e714e714e71"}]


def test_both_agent_fixes_apply_and_push_the_result_pointer():
    for edits, want in ((RUN1, "cbaa1ead"), (RUN2, "dd53ce4f")):
        out, _ = R.apply(RSRC, edits)
        assert R.content_sha256(out).startswith(want)            # as recorded in the manifest
        ins = CM.CodeMap(out).disasm(4).range(0x5C84, 0x5C8C)
        assert [i.text for i in ins] == ["pea -$10(a6)", "jsr $408e(pc)"]
    import json as _j
    recs = _j.load(open(os.path.join(ROOT, "mac/legacy_poc/manifest.json"), encoding="utf-8"))["patches"]
    assert sum(1 for r in recs if r.get("original_sha256_resources", "").startswith("ee03c93b")) >= 2


def test_mac_binary_patch_refuses_dest_is_src():
    from mcp import tools as T
    r = T.mac_binary_patch("MeinMac:A", [], "meinmac:a")
    assert not r["success"] and "copy" in r["error"]
    src = open(os.path.join(ROOT, "mcp/tools.py"), encoding="utf-8").read()
    body = src[src.index("def mac_binary_patch("):src.index("_OBSERVE_BUILD = ")]
    assert "mac_put_file(res_path, dest)" in body and "mac_put_file(res_path, src)" not in body
    assert '"mac_binary_patch": mac_binary_patch' in src


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    ok = 0
    for t in tests:
        try:
            t()
            ok += 1
            print("ok  ", t.__name__)
        except Exception as e:  # noqa: BLE001
            print("FAIL", t.__name__ + ":", repr(e))
    print(f"{ok}/{len(tests)} passed")
    sys.exit(0 if ok == len(tests) else 1)
