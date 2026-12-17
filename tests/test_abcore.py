"""ABCore skeleton (legacy PoC P2, mac/abcore/, docs/LEGACY_POC.md), checked at the source level.

The INIT runs at boot with nothing to catch a mistake, so the properties that keep a boot safe are pinned here:
  - Shift/Control and an already-registered 'ABcr' are checked BEFORE anything is allocated;
  - the Gestalt stub is byte-for-byte the daemon's proven InstallStatsGestalt stub, and its LEA lands on the
    control block that follows it (20 bytes on);
  - every control-block offset the INIT writes and the daemon reads is the one the design doc names;
  - the trap words are the ones MPW's own AIncludes give (read on mbp2013 2026-12-10);
  - the daemon looks the block up through Gestalt and checks the magic before it reads or writes a byte;
  - the host routes CORE (or it would fall through to ToolServer and answer STATUS:0 with nothing).

Run: python3 tests/test_abcore.py
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "host"))
import host_server  # noqa: E402

INIT = open(os.path.join(ROOT, "mac", "abcore", "abcinit.a")).read()
VERBS = open(os.path.join(ROOT, "mac", "src", "core_verbs.c")).read()
DOC = open(os.path.join(ROOT, "docs", "LEGACY_POC.md")).read()
MAIN = open(os.path.join(ROOT, "mac", "src", "main.c")).read()


def code_lines():
    """The INIT's instructions in order, comments stripped."""
    out = []
    for ln in INIT.splitlines():
        if ln.startswith("*"):
            continue
        ln = ln.split(";")[0].rstrip()
        if ln.strip():
            out.append(ln)
    return out


def first(pattern):
    for i, ln in enumerate(code_lines()):
        if re.search(pattern, ln):
            return i
    raise AssertionError("not in abcinit.a: " + pattern)


def test_skip_keys_and_second_copy_before_any_allocation():
    alloc = first(r"DC\.W\s+tNewPtrSysClear")
    assert first(r"MOVE\.B\s+KeyMap7,D0") < alloc
    assert first(r"AND\.B\s+#\$09,D0") < alloc               # Shift = bit 0, Control = bit 3 of KeyMap+7
    assert first(r"MOVE\.L\s+#'ABcr',D0") < first(r"DC\.W\s+tGestalt") < alloc
    assert re.search(r"KeyMap7\s+EQU\s+\$17B", INIT)


def test_every_failure_path_ends_in_the_register_restore():
    lines = code_lines()
    entry = first(r"^AbcInit\s+PROC")
    assert " ".join(lines[entry + 1].split()) == "MOVEM.L D0-D2/A0-A2,-(SP)"   # the first thing it does
    bail = first(r"^Bail")
    assert "MOVEM.L (SP)+,D0-D2/A0-A2" in " ".join(lines[bail + 1].split()) and lines[bail + 2].strip() == "RTS"
    branches = [ln for ln in lines if re.search(r"\bB(EQ|NE)(\.[SW])?\s+Bail", ln)]
    assert len(branches) >= 3, branches                       # skip keys, already there, no memory


def test_stub_is_the_daemons_proven_gestalt_stub():
    stub = re.search(r"^\s*DC\.W\s+(\$41FA,.+)$", INIT, re.M).group(1)
    assert INIT.index("$41FA,$0012") > INIT.index("\nBlob") and INIT.index("\nHdr") > INIT.index("$41FA,$0012")
    words = [w.strip().lstrip("$").lower() for w in stub.split(",")]
    m = re.search(r"kStub\[10\]\s*=\s*\{(.+?)\}", MAIN, re.S).group(1)
    daemon = [w.strip()[2:].lower() for w in m.split(",") if w.strip()]
    assert words == daemon, (words, daemon)
    # LEA $12(PC),A0 at offset 0: PC = 2, so the answer is 2 + $12 = 20 = kStubLen, the control block
    assert words[0:2] == ["41fa", "0012"] and re.search(r"kStubLen\s+EQU\s+20", INIT)


def test_trap_words_are_mpws():
    for name, word in (("tGestalt", "A1AD"), ("tNewGestalt", "A3AD"), ("tNewPtrSysClear", "A71E"),
                       ("tBlockMove", "A02E"), ("tHWPriv", "A098")):
        assert re.search(rf"{name}\s+EQU\s+\${word}\b", INIT), name


def doc_offsets():
    block = DOC[DOC.index("## Control block"):DOC.index("## Trace entry")]
    return {m.group(2).strip(): int(m.group(1)) for m in re.finditer(r"^\| (\d+) \| \d+ \| (.+?) \|$", block, re.M)}


def test_offsets_match_the_design_doc():
    d = doc_offsets()
    want = {"ring base": 12, "ring entries": 16, "crash slots base": 32, "VBR at install": 40}
    for field, off in want.items():
        assert d[field] == off, (field, d)
        assert re.search(rf"\b{off}\(A1\)", INIT), (field, off)
    assert d["armed mask (0 at boot)"] == 6 and "(b + 6)" in VERBS
    assert d["layout version"] == 4 and "MOVE.W  #4,4(A1)" in INIT   # 4: + the AE Manager hook (P5)
    flags = [k for k in d if k.startswith("flags")][0]
    assert d[flags] == 44 and "BSET    #0,47(A1)" in INIT and "BSET    #1,47(A1)" in INIT
    for off in (8, 12, 16, 20, 24, 28, 32, 36, 40, 44, 48):  # the daemon reports every long field
        assert f"(b + {off})" in VERBS, off


def test_daemon_checks_gestalt_and_magic_before_touching_the_block():
    body = VERBS[VERBS.index("Boolean CoreVerb("):]
    g = body.index("Gestalt('ABcr', &resp)")
    magic = body.index("!= kCoreMagic")
    write = body.index("*(unsigned short *)(b + 6) = (unsigned short)mask")
    assert g < magic < write
    assert "-5551" in body and "mask > 0xFFFFUL" in body
    assert "#define kCoreMagic 0x41424352L" in VERBS                       # 'ABCR'


def test_the_host_routes_core():
    assert "core" in host_server.HOST_FEATURES
    assert "CORE" in host_server.ROUTED_VERBS
    src = open(os.path.join(ROOT, "host", "host_server.py")).read()
    assert 'elif cmd == "CORE" or cmd.startswith("CORE:")' in src


def test_daemon_dispatch_matches_core_exactly():
    i = MAIN.index('SetActivity("CORE")')
    assert "IsCoreVerb(request, requestLen)" in MAIN[MAIN.rindex("if (", 0, i):i]
    fn = VERBS[VERBS.index("Boolean IsCoreVerb("):VERBS.index("Boolean CoreVerb(")]
    assert "requestLen == 4 || request[4] == ':'" in fn       # not CORELOAD or any other CORE... word
    assert "strncmp(request, PROTO_TRACE, 6)" in fn           # TRACE: (P3) rides the same branch


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except (AssertionError, ValueError, KeyError, IndexError, AttributeError) as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e!r}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)


def test_powerpc_refused_before_any_allocation():
    """Classic on the G4 bombed on the unguarded INIT (error type 7, 2026-12-17): 'sysa' = 2 bails first."""
    alloc = first(r"DC\.W\s+tNewPtrSysClear")
    sysa = first(r"MOVE\.L\s+#'sysa',D0")
    assert first(r"MOVE\.L\s+#'ABcr',D0") < sysa < alloc
    lines = code_lines()
    assert re.search(r"CMPA\.L\s+#2,A0", lines[sysa + 4])
    assert re.search(r"BEQ\s+Bail", lines[sysa + 5])
    assert sysa < first(r"\$4E7A,\$0801")                        # before MOVEC VBR
