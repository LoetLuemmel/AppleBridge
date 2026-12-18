#!/usr/bin/env python3
"""'<leaf> old' copies are removed: by the installer when closed, by the daemon at start (2026-12-18).

The installer renames four files aside when they are in use (ClearDestination):
daemon, watchdog, config and the journaling driver. Before, only the daemon
removed them, at its next start, and only three; an "AppleBridge old" started
by hand on the Duo cost the prefs their TCPPORT=/NAME=.
"""
import os
import re
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
INST = open(os.path.join(ROOT, "mac", "installer", "installer.c"), encoding="mac_roman").read()
FILEIO = open(os.path.join(ROOT, "mac", "src", "fileio.c"), encoding="mac_roman").read()


def leaves_set_aside_by_installer():
    """Every leaf that goes through CopyBinary (and so ClearDestination)."""
    loop = re.search(r"kLeaves\[3\] = \{([^}]*)\}", INST).group(1)
    names = re.findall(r"LEAF_\w+", loop)
    names += re.findall(r"CopyBinary\(srcV, srcD, dstV, dstD, (LEAF_\w+)\)", INST)
    return set(names)


def test_installer_removes_every_aside_copy():
    body = INST[INST.index("static void RemoveAsideCopies"):][:900]
    listed = set(re.findall(r"LEAF_\w+", re.search(r"kAside\[4\] = \{([^}]*)\}", body).group(1)))
    assert leaves_set_aside_by_installer() <= listed, leaves_set_aside_by_installer() - listed
    assert "RemoveAsideCopies(dstV, dstD);" in INST
    assert INST.index("static void AsideName") < INST.index("static void RemoveAsideCopies")


def test_daemon_removes_every_aside_copy_at_start():
    defines = dict(re.findall(r'#define (LEAF_\w+)\s+"([^"]+)"', INST))
    body = FILEIO[FILEIO.index("short RemoveOldBinaries(void)"):][:1500]
    others = re.findall(r'"([^"]+ old)"', body)
    n = int(re.search(r"kOthers\[(\d)\]", body).group(1))
    assert len(others) == n and f"k < {n}" in body
    for leaf in leaves_set_aside_by_installer() - {"LEAF_DAEMON"}:   # the daemon: MakeSibling(self, " old")
        assert defines[leaf] + " old" in others, defines[leaf]


def test_log_reports_what_is_left():
    assert "still open - the daemon removes them at its next start" in INST


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t(); print(f"ok   {t.__name__}")
        except Exception as e:
            failed += 1; print(f"FAIL {t.__name__}: {e!r}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
