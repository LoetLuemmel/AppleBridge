"""mac_mem_read / MEMREAD (daemon 0.8d78, legacy PoC P1, docs/LEGACY_POC.md, 2026-12-10).

Pinned here:
  - an older daemon, or a new daemon behind an old host server, is never sent MEMREAD: either would hand the verb
    to ToolServer, which answers STATUS:0 with nothing - a read that read nothing;
  - the host server routes the verb and announces it (hostfeat=memread);
  - the daemon's reply (a header line, then hex) is decoded and checked for length; a refusal keeps its reason;
  - more than 4 KB goes as several round trips; deref reads the pointer first; strip24 masks a master pointer;
  - low-memory globals resolve by name, and disassembly uses the read address as its base;
  - the daemon source refuses everything outside RAM (Gestalt RAM size) and ROM BEFORE touching it.

Run: python3 tests/test_mem_read.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "host"))
from mcp import tools as T  # noqa: E402
import host_server  # noqa: E402

MEMTOP = 0x02000000


class Guest:
    """a fake guest whose RAM is a function of the address (byte = low 8 bits), with a pointer at $904"""

    def __init__(self, build="0.8d78", hostfeat="cliptype,setclock,memread"):
        self.build, self.hostfeat, self.sent = build, hostfeat, []

    def is_connected(self):
        return True

    def byte(self, a):
        if 0x904 <= a < 0x908:                            # CurrentA5 -> $00123400
            return (0x00123400 >> (8 * (0x907 - a))) & 0xFF
        return a & 0xFF

    def send_command(self, command, timeout=30.0):
        if command == "MACSTATUS":
            return 0, f"host_connected=1;hostfeat={self.hostfeat};build={self.build}", ""
        self.sent.append(command)
        if command.startswith("MEMREAD:"):
            a, n = (int(x, 16) for x in command[8:].split(":"))
            if a + n > MEMTOP:
                return -50, "", "outside RAM and ROM - refused, a read there can bus-error"
            data = bytes(self.byte(a + i) for i in range(n))
            return 0, f"addr={a:X};len={n:X};mmu=32;ramtop={MEMTOP:X};rom=40800000:100000\r{data.hex().upper()}\r", ""
        return 0, "", ""


def run(guest, **kw):
    keep = T.get_connection
    T.get_connection = lambda: guest
    try:
        return T.mac_mem_read(**kw)
    finally:
        T.get_connection = keep


def test_an_older_daemon_is_never_sent_memread():
    g = Guest(build="0.8d77")
    r = run(g, address=0x1000)
    assert not r["success"] and "0.8d78" in r["error"] and g.sent == [], r


def test_a_new_daemon_behind_an_old_host_server_is_not_sent_memread():
    g = Guest(hostfeat="cliptype,setclock")
    r = run(g, address=0x1000)
    assert not r["success"] and "host server" in r["error"] and g.sent == [], r


def test_the_host_server_routes_and_announces_memread():
    assert "memread" in host_server.HOST_FEATURES
    assert "MEMREAD:" in host_server.ROUTED_VERBS
    src = open(os.path.join(ROOT, "host", "host_server.py")).read()
    assert 'elif cmd.startswith("MEMREAD:")' in src


def test_bytes_come_back_decoded():
    r = run(Guest(), address="$1000", length=16)
    assert r["success"] and r["hex"] == bytes(range(16)).hex() and r["address"] == "$1000", r
    assert r["mmu"] == "32" and r["ramtop"] == "$2000000" and "ascii" in r


def test_a_refusal_keeps_the_daemons_reason():
    r = run(Guest(), address=MEMTOP - 2, length=16)
    assert not r["success"] and "bus-error" in r["error"], r


def test_more_than_4k_is_several_round_trips():
    g = Guest()
    r = run(g, address=0x10000, length=10000)
    assert r["success"] and r["length"] == 10000
    assert [c.split(":")[2] for c in g.sent] == ["1000", "1000", "710"]
    assert r["hex"][-2:] == "%02x" % ((0x10000 + 9999) & 0xFF)


def test_globals_by_name_and_deref():
    g = Guest()
    r = run(g, address="CurrentA5", length=4)
    assert r["hex"] == "00123400" and g.sent[-1] == "MEMREAD:904:4"
    r = run(g, address="CurrentA5", deref=True, length=8)
    assert r["success"] and r["address"] == "$123400" and r["pointer_at"] == "$904"
    assert g.sent[-1] == "MEMREAD:123400:8"


def test_strip24_masks_a_master_pointer():
    g = Guest()
    r = run(g, address=0x80123456, strip24=True, length=2)
    assert r["success"] and r["address"] == "$123456" and g.sent[-1] == "MEMREAD:123456:2", r


def test_unknown_names_are_refused_with_the_list():
    r = run(Guest(), address="NoSuchGlobal")
    assert not r["success"] and "currenta5" in r["globals"]


def test_disassembly_uses_the_read_address():
    class Code(Guest):
        def byte(self, a):
            return bytes.fromhex("4e56fff44e5e4e75")[(a - 0x2000) % 8]
    r = run(Code(), address=0x2000, length=8, disassemble=True)
    assert r["disassembly"][0].startswith("00002000") and r["disassembly"][0].endswith("link a6,#-$c")
    assert r["disassembly"][-1].endswith("rts")


def test_the_daemon_checks_the_range_before_reading():
    src = open(os.path.join(ROOT, "mac", "src", "core_verbs.c")).read()
    refuse = src.index("outside RAM and ROM")
    read = src.index("BlockMoveData((Ptr)addr")
    assert refuse < read, "the range check must come before the read"
    assert "kMemReadMax 4096L" in src and "gestaltLogicalRAMSize" in src and "LMGetROMBase()" in src
    assert "MemReadVerb(conn, request, requestLen)" in open(os.path.join(ROOT, "mac", "src", "main.c")).read()


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except (AssertionError, ValueError, KeyError) as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e!r}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
