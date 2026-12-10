#!/usr/bin/env python3
"""Legacy PoC P5: declared vs observed (host/behaviour_diff.py), the AE Manager hook (ABCore layout 4,
mac/abcore/abcinit.a + mac/src/core_verbs.c) and mac_app_analyze(observe_seconds=).

Pins:
  - a REAL trace of SimpleText's launch on mbp2013 (2026-12-10) decodes to the four required handlers, oapp received
    and one window - D-032's finding, without a probe event;
  - the INIT's AE argument offsets: the LAST three parameter longs, so AEInstallEventHandler gives handler, ID, class;
  - wildcard handlers cover what they match (Script Editor's ****/****);
  - the daemon hooks only the exact `cmpi.b #lim,d0 ; bcc.w` prologue, writes the opcode last, and undoes it on
    disarm; ShutProc puts the bytes back;
  - _observe restores the previous mask and filter and reports loss by sequence gaps, not by `dropped`.
"""
import os
import re
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "host"))
sys.path.insert(0, ROOT)

import behaviour_diff as B  # noqa: E402
import core_records as C  # noqa: E402

INIT = open(os.path.join(ROOT, "mac/abcore/abcinit.a"), encoding="utf-8").read()
VERBS = open(os.path.join(ROOT, "mac/src/core_verbs.c"), encoding="utf-8").read()
TOOLS = open(os.path.join(ROOT, "mcp/tools.py"), encoding="utf-8").read()
FIX = open(os.path.join(ROOT, "tests/fixtures/trace_simpletext_launch_mbp2013.txt"), encoding="utf-8").read()

SIMPLETEXT = {"apple_events": True, "dictionary": None, "aedt": [],
              "menus": [{"id": i} for i in range(128, 136)]}


def entry(word, d0, a1, a2, a3, seq=1, a5=0x1000):
    return C.decode_entry(struct.pack(">IHHIIIIII", 0, word, d0, a5, 0, a1, a2, a3, seq))


def ost(s):
    return struct.unpack(">I", s.encode("mac_roman"))[0]


def test_real_simpletext_launch():
    _, es = C.parse_trace(FIX)
    d = B.diff(SIMPLETEXT, es)
    ev = d["events"]
    assert ev["required_installed"] == list(B.REQUIRED)
    assert ev["installed_undeclared"] == [] and ev["wildcard_handlers"] == []
    assert ev["received"] == ["aevt/oapp"]
    assert d["resources"]["windows_opened"] == 1 and 128 in d["resources"]["menus_loaded"]
    assert d["findings"] == ["handles the required events only (aevt/oapp, aevt/odoc, aevt/pdoc, aevt/quit) "
                             "and nothing more"]


def test_install_entry_reads_handler_id_class():
    e = entry(0xA816, 0x091F, 0x67E41B2, ost("odoc"), ost("aevt"))
    assert e["call"] == "AEInstallEventHandler" and e["event"] == "aevt/odoc" and e["what"] == "installed"
    e = entry(0xA816, 0x0B14, 0, ost("dosc"), ost("misc"))
    assert e["call"] == "AECreateAppleEvent" and e["event"] == "misc/dosc"
    e = entry(0xA816, 0x021B, 0x1234, ost("aevt"), ost("oapp"))      # EventRecord, message, where
    assert e["event"] == "aevt/oapp" and e["what"] == "received"


def test_init_takes_the_last_three_parameter_longs():
    body = INIT[INIT.index("\nAEArgs"):INIT.index("\nRegArgs\n")]
    assert "CMP.B   #$1B,5(SP)" in body                       # AEProcessAppleEvent's selector low byte
    assert "MOVE.L  2(A0),(A2)+" in body and "MOVE.L  10(A0),(A2)+" in body   # message, where
    assert "MOVE.B  4(SP),D0" in body and "SUB.W   #12,D0" in body  # words*2 - 12 = offset of the third-last long
    # AEInstallEventHandler: 9 words; stack top: isSys.w@30 refcon@32 handler@36 ID@40 class@44
    off = 9 * 2 - 12
    assert (30 + off, 34 + off, 38 + off) == (36, 40, 44)
    # AECreateAppleEvent: 11 words; result@30 transID@34 returnID.w@38 target@40 ID@44 class@48
    off = 11 * 2 - 12
    assert (34 + off, 38 + off) == (44, 48)
    assert re.search(r"SlPack8\s+DC\.W\s+\$A816,5,8,", INIT)      # kind 8 = kKindAE
    assert "kKindAE         EQU     3" in INIT


def test_wildcard_covers_what_it_matches():
    a = {"apple_events": True, "dictionary": None, "menus": [],
         "aedt": [{"code": "aevt/oapp"}, {"code": "ToyS/rec0"}]}
    es = [entry(0xA816, 0x091F, 1, ost("****"), ost("****"), seq=1),
          entry(0xA816, 0x091F, 2, ost("gdut"), ost("ascr"), seq=2)]
    ev = B.diff(a, es)["events"]
    assert ev["wildcard_handlers"] == ["****/****"]
    assert "ToyS/rec0" in ev["covered_by_wildcard"] and ev["required_missing"] == []
    assert ev["declared_never_installed"] == [] and ev["installed_undeclared"] == ["ascr/gdut"]
    assert B._matches("core/****", "core/getd") and not B._matches("core/****", "aevt/odoc")


def test_nothing_recorded_says_so():
    assert B.diff(SIMPLETEXT, [])["findings"][0].startswith("nothing recorded")


FILEMAKER = {"apple_events": True, "aedt": [], "menus": [],
             "dictionary": {"declared_events": ["aevt/odoc", "aevt/pdoc", "aevt/quit", "core/getd"]}}


def _fm_without_oapp():
    # FileMaker 3 on dev2019, 2026-12-10: its oapp install fell into a lost stretch; quit/odoc/pdoc/getd were seen
    return [entry(0xA816, 0x091F, 1, ost(i), ost(c), seq=n) for n, (c, i) in
            enumerate([("aevt", "quit"), ("aevt", "odoc"), ("aevt", "pdoc"), ("core", "getd")], 10)]


def test_absence_is_a_finding_only_when_nothing_was_lost():
    ev = B.diff(FILEMAKER, _fm_without_oapp())["events"]
    assert ev["required_missing"] == ["aevt/oapp"] and "not_seen_entries_lost" not in ev


def test_lost_entries_turn_missing_into_not_seen():
    d = B.diff(FILEMAKER, _fm_without_oapp(), incomplete=True)
    ev = d["events"]
    assert ev["required_missing"] == [] and ev["declared_never_installed"] == []
    assert ev["not_seen_entries_lost"] == ["aevt/oapp"]
    assert any("not evidence" in f for f in d["findings"])


def test_a_handler_removed_after_use_was_installed_not_missing():
    # FileMaker 3 on dev2019 with the 1024-entry ring, nothing lost: oapp installed (4776), received (4963),
    # removed (4967). The diff had subtracted the removal and called the required handler missing.
    es = [entry(0xA816, 0x091F, 1, ost(i), ost("aevt"), seq=n)
          for n, i in enumerate(["oapp", "quit", "odoc", "pdoc"], 1)]
    es.append(entry(0xA816, 0x021B, 0x1234, ost("aevt"), ost("oapp"), seq=5))
    es.append(entry(0xA816, 0x0720, 1, ost("oapp"), ost("aevt"), seq=6))
    assert es[-1]["what"] == "removed", es[-1]
    d = B.diff(FILEMAKER, es)
    ev = d["events"]
    assert ev["required_missing"] == [] and ev["required_installed"] == list(B.REQUIRED)
    assert ev["removed_after_install"] == ["aevt/oapp"] and ev["received"] == ["aevt/oapp"]
    assert any("removes its handler" in f for f in d["findings"])


def test_only_a_gap_reaching_the_program_makes_the_picture_incomplete():
    assert not B.may_hold_own([(100, 178)], 3157)          # lost before the program's first read entry
    assert B.may_hold_own([(3150, 3157)], 3157)             # right before it: may be its own first calls
    assert B.may_hold_own([(3200, 3280)], 3157)             # while it ran
    assert not B.may_hold_own([(1, 9)], None) and not B.may_hold_own([], 5)


def test_daemon_hooks_only_the_known_prologue_and_undoes_it():
    hook = VERBS[VERBS.index("static long AEHook("):VERBS.index("static void AEUnhook(")]
    assert "d[0] != 0x0C || d[1] != 0x00 || d[2] != 0x00 || d[4] != 0x64 || d[5] != 0x00" in hook
    # the JMP opcode is written LAST, then the cache is flushed
    assert hook.index("*(unsigned long *)(d + 2) = stub") < hook.index("*(unsigned short *)d = 0x4EF9")
    assert hook.index("*(unsigned short *)d = 0x4EF9") < hook.index("FlushInstructionCache()")
    unhook = VERBS[VERBS.index("static void AEUnhook("):]
    assert "BlockMoveData(t + 4, d, 8)" in unhook[:400]
    arm = VERBS[VERBS.index("if (mask & kAEBit)"):][:200]
    assert "mask &= ~kAEBit" in arm and "else AEUnhook(b)" in arm
    assert "AEUnhook(b);" in VERBS[VERBS.index('"CORE:DISARM"'):][:200]
    assert "*(unsigned short *)(b + 4) < 4" in VERBS                # layout 4 or no hook


def test_aetab_layout_matches_the_init():
    tab = INIT[INIT.index("AETab       DC.L"):INIT.index("AETramp\n")]
    sizes = [4 if "DC.L" in ln else 8 if "0,0,0,0" in ln else 2 for ln in tab.splitlines() if "DC." in ln]
    assert sizes == [4, 8, 4, 4, 2]                                 # +0 +4 +12 +16 +20, trampoline at +22
    assert "return vt != NULL ? vt + 52 : NULL" in VERBS             # VecTab 4 + 24 originals + 24 InitOrig
    assert "(t + 22)" in VERBS
    sp = INIT[INIT.index("\nShutProc\n"):INIT.index("\nSpDone")]
    assert "LEA     AETab(PC),A0" in sp and "MOVE.L  4(A0),(A1)" in sp and "MOVE.L  8(A0),4(A1)" in sp


def test_observe_restores_and_counts_gaps():
    body = TOOLS[TOOLS.index("def _observe("):TOOLS.index("def mac_app_analyze(")]
    fin = body[body.index("finally:"):]
    assert 'TRACE:FILTER:%X" % prior_filter' in fin and "prior_mask" in fin
    assert "lost = sum(" in body and '"dropped"' not in body
    assert "_OBSERVE_BUILD = (0, 8, 82)" in TOOLS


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
