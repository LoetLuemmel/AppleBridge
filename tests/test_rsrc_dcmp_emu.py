"""Type-9 compressed resources: the decompressor's own 68K code, run in an emulator.

The real decompressors ('dcmp' 3 from the System file, Canvas 3.0's 'dcmp' 14)
are Apple's and Deneba's code and stay out of this public repository; they were
checked live on dev2019 on 2026-12-09 (Desktop Patterns 150 B, Canvas 3,314 B,
both complete 'aete's). Here a 30-byte decompressor written for the test - it
copies - follows the same calling convention, so what is tested is the harness:
entry word, parameter order, return, budget, length check, and the refusals.

Needs Unicorn (uv run --with unicorn); without it the emulator tests are skipped
and only the refusals run - which is also what a host without Unicorn does.

Run: uv run --with unicorn python tests/test_rsrc_dcmp_emu.py
"""
import os
import struct
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(_ROOT, "host"))
import rsrc_dcmp  # noqa: E402
import rsrc_dcmp_emu  # noqa: E402

# Header: three words, the second the decompress entry (0x0008). At 6: RTS.
# Entry, Pascal convention, sp+4 = header, sp+8 = destination, sp+12 = packed data:
#   movea.l 4(sp),a0 / move.l 8(a0),d0 / movea.l 8(sp),a1 / movea.l 12(sp),a2
#   loop: tst.l d0 / beq.s done / move.b (a2)+,(a1)+ / subq.l #1,d0 / bra.s loop
#   done: movea.l (sp)+,a0 / lea 12(sp),sp / jmp (a0)
COPY = bytes.fromhex("0006 0008 0006 4e75"
                     "206f 0004 2028 0008 226f 0008 246f 000c"
                     "4a80 6706 12da 5380 60f6"
                     "205f 4fef 000c 4ed0")
# Same header, entry: bra.s * - never returns.
SPIN = bytes.fromhex("0006 0008 0006 4e75 60fe")


def packed(payload, dcmp_id=99, length=None):
    length = len(payload) if length is None else length
    return (b"\xa8\x9fer" + struct.pack(">HBBI", 0x12, 9, 1, length)
            + struct.pack(">hI", dcmp_id, 0) + payload)


def test_type9_names_its_decompressor():
    assert rsrc_dcmp.type9_dcmp(packed(b"abc", 3)) == 3
    assert rsrc_dcmp.type9_dcmp(packed(b"abc", 14)) == 14
    assert rsrc_dcmp.type9_dcmp(b"\xa8\x9fer" + bytes.fromhex("0012 0801") + bytes(10)) is None


def test_type9_without_its_code_is_refused_by_name():
    for lookup in (None, lambda i: None):
        try:
            rsrc_dcmp.decompress(packed(b"abc", 3), lookup)
        except rsrc_dcmp.DecompressError as e:
            assert "'dcmp' 3" in str(e)
        else:
            raise AssertionError("decompressed without the decompressor")


def test_the_decompressor_is_looked_up_own_fork_first_then_the_system():
    import aete_registry as R
    asked = []

    def send(cmd, _t):
        asked.append(cmd)
        if cmd == "DISKINFO":
            return 0, "MeinMac\t-1\t1\t1\nAppleShare\t-2\t1\t1\n", ""
        return -1, "", "no such file"            # every System file read fails
    find = R.dcmp_finder(send, {14: b"OWN"})
    assert find(14) == b"OWN" and asked == []    # the program's own: no guest traffic
    assert find(3) is None                       # not in the fork, no System file
    reads = [c for c in asked if c != "DISKINFO"]
    assert reads and all("MeinMac:" in c and ":System" in c for c in reads), asked


def _need_unicorn():
    if not rsrc_dcmp_emu.available():
        print("     (skipped: Unicorn not installed)")
        return False
    return True


def test_the_harness_runs_a_decompressor_with_the_real_convention():
    if not _need_unicorn():
        return
    payload = bytes(range(256)) * 3 + b"aete"
    asked = []
    out = rsrc_dcmp.decompress(packed(payload), lambda i: asked.append(i) or COPY)
    assert out == payload and asked == [99]


def test_a_decompressor_that_never_returns_is_stopped():
    if not _need_unicorn():
        return
    try:
        rsrc_dcmp_emu.run(SPIN, packed(b"abc"), rsrc_dcmp.DecompressError, budget=10_000)
    except rsrc_dcmp.DecompressError as e:
        assert "did not return" in str(e)
    else:
        raise AssertionError("a spinning decompressor passed")


def test_for_type_9_the_length_check_proves_nothing():
    # The emulator reads back exactly the declared length, whatever the code wrote:
    # a header promising 10 bytes over a 3-byte payload still "decompresses" to 10.
    # So for type 9 the checks that count are "it returned" and, after, that the
    # resource parses (the catalog marks one that does not as parsed: false).
    if not _need_unicorn():
        return
    out = rsrc_dcmp_emu.run(COPY, packed(b"abc", length=10), rsrc_dcmp.DecompressError)
    assert len(out) == 10 and out[:3] == b"abc"


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except Exception as e:                       # noqa: BLE001
            failed += 1
            print(f"FAIL {t.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
