#!/usr/bin/env python3
"""AppleBridgeConfig re-reads the shared prefs before every write (R14, 2026-12-18).

The panel stays open as long as anyone likes; meanwhile the daemon writes
WIN=/CONSOLE=, AppleBridge CP writes APP=/CHROME=, a host edits the file. Saving
the copy read at launch put all of that back - on the Duo TCPPORT=/NAME=/APP=
were lost that way. The installer, which reads and writes in one breath, instead
says so when a Mac had no prefs at all (the other half of the Duo loss).
"""
import os
import re
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CONFIG = open(os.path.join(ROOT, "mac", "config", "config.c"), encoding="mac_roman").read()
INSTALLER = open(os.path.join(ROOT, "mac", "installer", "installer.c"), encoding="mac_roman").read()


def test_every_save_is_preceded_by_a_fresh_read():
    saves = [m.start() for m in re.finditer(r"SavePrefs\(&gPrefs\)", CONFIG)]
    assert len(saves) == 9, len(saves)
    for pos in saves:
        # the nearest FreshPrefs() or SavePrefs before this save must be a FreshPrefs()
        before = CONFIG[:pos]
        fresh, prev_save = before.rfind("FreshPrefs();"), before.rfind("SavePrefs(&gPrefs)")
        line = CONFIG.count("\n", 0, pos) + 1
        assert fresh > prev_save, f"config.c:{line} saves without re-reading first"


def test_fresh_read_starts_from_defaults_and_keeps_memory_on_failure():
    body = CONFIG[CONFIG.index("static void FreshPrefs(void)"):][:300]
    assert "PrefsDefaults(&fresh);" in body and "if (LoadPrefs(&fresh)) { gPrefs = fresh; FillHelperList(); }" in body
    assert CONFIG.index("static void FreshPrefs(void)") < CONFIG.index("static void AddHelperApp(void)")


def test_helper_removal_goes_by_name():
    body = CONFIG[CONFIG.index("static void RemoveHelperApp(void)"):][:1200]
    assert "strcmp(gPrefs.apps[row], victim)" in body
    assert body.index("mystrcpy(victim, gPrefs.apps[row]);") < body.index("FreshPrefs();")


def test_installer_says_when_this_mac_had_no_prefs():
    assert "gHadPrefs = LoadPrefs(&gPrefs);" in INSTALLER
    assert "This Mac had no AppleBridge Prefs" in INSTALLER
    msg = re.search(r'"This Mac had no AppleBridge Prefs[^"]*"\s*"[^"]*"', INSTALLER).group(0)
    text = "".join(re.findall(r'"([^"]*)"', msg))
    assert len(text) < 160, len(text)          # gStatus2 is char[160]


def test_installer_looks_for_an_older_copy_only_without_prefs():
    assert "if (!gHadPrefs) gOlderPrefs = LoadOlderPrefs(&gPrefs);" in INSTALLER
    body = INSTALLER[INSTALLER.index("static const char *LoadOlderPrefs"):][:900]
    assert "kTrashFolderType" in body and "kDesktopFolderType" in body
    assert "kDontCreateFolder" in body
    # only READ: no delete, rename or move of the copy found
    assert not re.search(r"FSpDelete|FSpRename|FSpCatMove|SavePrefs", body)
    # the kit is read FIRST, so an older copy of this Mac's own prefs overrides it
    assert INSTALLER.index("LoadPrefsFrom(&gPrefs, &kitPrefs)") < INSTALLER.index("LoadOlderPrefs(&gPrefs);")
    longest = len("No AppleBridge Prefs in the Preferences folder: the copy "
                  "on the desktop" " was used, and left there.")
    assert longest < 160, longest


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
