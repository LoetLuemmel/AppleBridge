"""The test-bed grade matrix must follow its rules, and must not invent a grade it did not measure.

The matrix is published (pit.390er.de, applebridge section, 2026-12-05), so a grade has to be derivable from
results.jsonl + lifecycle.jsonl by the rule printed next to it. These tests pin the rules at their edges and the
three ways a column could come out better than it was: a restart nobody ran ("-", not 1), a restart the operator
rescued (never better than 3/4), and a missing PowerPC row on a 68K machine (n/a, not 6).
"""
import json
import os
import sys
import tempfile
import unittest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(_ROOT, "host", "tools", "testbed"))
import grade  # noqa: E402

PASS = {"ok": True, "evidence": ""}
ALL = ("status", "diskinfo", "listdir", "proclist", "write+read", "put+get", "screenshot", "clipboard", "monitor",
       "key", "echo", "verbose_log", "nbp", "shot_region", "transfer_256k", "build68k")


def run(guest="dev2019", arch="68k", **metrics):
    m = {"base_seconds": 1.0, "echo_s": 0.06, "nbp_entities": 3, "region_shot_s": 0.06, "full_shot_s": 0.38,
         "put_kbs": 800.0, "get_kbs": 483.0, "sc_s": 2.2, "link68k_s": 32.2, "build68k_workaround": False,
         "sc5_s": 9.96, "stat": {"net": "OT"}}
    m.update(metrics)
    res = {n: dict(PASS) for n in ALL}
    if arch == "ppc":
        res["buildppc"] = dict(PASS)
    return {"guest": guest, "arch": arch, "results": res, "metrics": m}


def life(back=21.3, rc=0, how="reboot", operator=None):
    return {"guest": "x", "how": how, "back_s": back, "shepherd_rc": rc, "operator": operator}


class Rules(unittest.TestCase):
    def test_a_measured_dev2019_line(self):
        g = grade.grade("dev2019", run(), life())
        self.assertEqual(g["build68k"][0], 2)          # Link 32 s: works, but over the 5 s line
        self.assertEqual(g["buildppc"][0], "n/a")      # a 68K machine cannot fail a PowerPC row
        self.assertEqual(g["perf"][0], 2)
        self.assertEqual(g["transfer"][0], 1)
        self.assertEqual(g["lifecycle"][0], 1)
        self.assertEqual(g["unattended"][0], 1)

    def test_no_restart_run_is_not_a_grade(self):
        g = grade.grade("dev2019", run(), None)
        self.assertEqual(g["lifecycle"][0], "-")

    def test_operator_rescue_caps_unattended_and_transport(self):
        g = grade.grade("claudia", run("claudia"), life(back=140, rc=1))
        self.assertEqual(g["unattended"][0], 4)
        self.assertGreaterEqual(g["transport"][0], 3)

    def test_did_not_come_back(self):
        g = grade.grade("dev2019", run(), life(back=None))
        self.assertEqual(g["lifecycle"][0], 5)
        self.assertEqual(g["transport"][0], 5)

    def test_shutdown_only_restart_is_at_best_2(self):
        g = grade.grade("odroid-c2", run("odroid-c2"), life(back=30, how="shutdown"))
        self.assertEqual(g["lifecycle"][0], 2)

    def test_hw_row_without_watchdogs(self):
        g = grade.grade("g4", run("g4", "ppc", sc5_s=5.6, link68k_s=0.46), life(back=54, rc=None))
        self.assertEqual(g["unattended"][0], 3)
        self.assertEqual(g["menus"][0], "6A")          # no real-pointer path on the G4: menus unreachable
        self.assertEqual(g["mouse"][0], "-")           # GUI tier not run in this fixture
        self.assertEqual(g["buildppc"][0], 1)
        self.assertEqual(g["build68k"][0], 1)

    def test_failures_are_marked_as_defects(self):
        r = run()
        r["results"]["clipboard"] = {"ok": False, "evidence": ""}
        r["results"]["build68k"] = {"ok": False, "evidence": "Link Error 28"}
        g = grade.grade("dev2019", r, life())
        self.assertEqual(g["clipboard"][0], "6D")
        self.assertEqual(g["build68k"][0], "6D")

    def test_no_appletalk_is_absent_not_defective(self):
        g = grade.grade("dev2019", run(nbp_entities=0), life())
        self.assertEqual(g["appletalk"][0], "6A")

    def test_appleshare_without_nbp_is_a_workaround(self):
        """G4 under Classic, 2026-12-05: AppleTalk inactive, yet Tiger's Finder had AppleShare mounted over AFP/TCP
        and Classic saw it as a volume. That is a working path with a limit, not an absence."""
        r = run(nbp_entities=0)
        r["results"]["diskinfo"] = {"ok": True, "evidence": "Datenhort\t-1\t1\t1\nAppleShare\t-102\t1\t1\n"}
        self.assertEqual(grade.grade("g4", r, life())["appletalk"][0], 3)

    def test_slow_link_thresholds(self):
        self.assertEqual(grade.grade("odroid-c2", run(put_kbs=96.6, get_kbs=228.6), life())["transfer"][0], 3)
        self.assertEqual(grade.grade("odroid-c2", run(sc5_s=58.5), life())["perf"][0], 4)
        self.assertEqual(grade.grade("odroid-c2", run(base_seconds=14.2), life())["transport"][0], 2)


APP_ALL = ("gui_build", "gui_launch", "gui_typing", "gui_menu_key", "gui_menu_pointer", "gui_click_synthetic",
           "gui_click_pointer", "gui_mouse_move", "gui_quit")


class GuiRows(unittest.TestCase):
    def gui(self, *failing, about=True):
        return {"app": {n: {"ok": n not in failing, "evidence": ""} for n in APP_ALL},
                "about": {"opened": about, "closed": about}, "gui_build_s": 17.6}

    def test_full_pass_with_pointer(self):
        g = grade.grade("dev2019", run(), life(), self.gui())
        self.assertEqual([g[k][0] for k in ("guiapp", "keyboard", "menus", "mouse")], [1, 1, 1, 1])

    def test_one_pointer_menu_missing_is_3(self):
        g = grade.grade("dev2019", run(), life(), self.gui(about=False))
        self.assertEqual(g["menus"][0], 3)

    def test_synthetic_only_machine(self):
        """G4 under Classic, 2026-12-05: everything without a host pointer passed; the pointer rows are absent."""
        gui = self.gui("gui_menu_pointer", "gui_click_pointer", "gui_mouse_move")
        g = grade.grade("g4-classic", run("g4", "ppc"), life(), gui)
        self.assertEqual(g["menus"][0], "6A")
        self.assertEqual(g["mouse"][0], 3)
        self.assertEqual(g["guiapp"][0], 1)

    def test_virtual_mouse_reaches_the_finder_menu_on_real_hardware(self):
        """SE/30, Duo, G4, 2026-12-05: no host pointer, but mac_pointer (0.8d67) opened and closed About."""
        gui = self.gui("gui_menu_pointer", "gui_click_pointer", "gui_mouse_move")
        gui["about"]["pointer"] = "virtual mouse (mac_pointer, daemon 0.8d67)"
        g = grade.grade("se30", run("se30"), life(), gui)
        self.assertEqual(g["menus"][0], 3)
        self.assertIn("virtual mouse", g["menus"][1])
        self.assertEqual(g["mouse"][0], 3)                       # the app's pointer checks were not run that way
        gui["about"]["pointer"] = "the operator"                 # anything else is still no pointer path
        self.assertEqual(grade.grade("se30", run("se30"), life(), gui)["menus"][0], "6A")

    def test_virtual_mouse_full_app_pass_is_1(self):
        """Duo, 2026-12-05: TBGui Test > Ping, a real click and a move all by mac_pointer, plus About."""
        gui = self.gui()
        gui["app"]["gui_menu_pointer"]["evidence"] = "real pointer: Test > Ping (virtual mouse)"
        gui["about"]["pointer"] = "virtual mouse (mac_pointer, daemon 0.8d67)"
        g = grade.grade("duo", run("duo"), life(), gui)
        self.assertEqual((g["menus"][0], g["mouse"][0]), (1, 1))

    def test_include_path_workaround_is_3(self):
        """The SE/30's ToolServer answers a {CIncludes} that does not exist; a build that needs -i is a workaround."""
        gui = self.gui()
        gui["sc_flags"] = '-i "Hard Disk 2048:MPW:Interfaces&Libraries:Interfaces:CIncludes:"'
        self.assertEqual(grade.grade("se30", run("se30"), life(), gui)["guiapp"][0], 3)

    def test_no_compiler_is_absent_and_a_prebuilt_app_is_3(self):
        """PowerBook Duo, 2026-12-05: its ToolServer has no SC. The build rows are absent, not defective; TBGui built
        on dev2019 and installed still measures the GUI rows, graded as a workaround."""
        r = run("duo", build68k_absent=True)
        r["results"]["build68k"] = {"ok": False, "evidence": "no SC"}
        g = grade.grade("duo", r, life())
        self.assertEqual(g["build68k"][0], "6A")
        self.assertEqual(g["guiapp"][0], "-")
        gui = self.gui("gui_menu_pointer", "gui_click_pointer", "gui_mouse_move")
        gui["gui_prebuilt"] = True
        g = grade.grade("duo", r, life(), gui)
        self.assertEqual(g["guiapp"][0], 3)
        self.assertEqual(g["keyboard"][0], 1)
        gui = {"app": {"gui_build": {"ok": False, "evidence": ""}}, "about": None, "gui_absent": True}
        self.assertEqual(grade.grade("duo", r, life(), gui)["guiapp"][0], "6A")

    def test_a_missed_real_click_is_a_defect(self):
        g = grade.grade("claudia", run("claudia"), life(), self.gui("gui_click_pointer"))
        self.assertEqual(g["mouse"][0], "6D")


class Files(unittest.TestCase):
    def test_newest_line_wins_and_columns_keep_their_order(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "results.jsonl"), "w") as fh:
                for r in (run("g4", "ppc"), run("dev2019"), run("dev2019", sc5_s=40.0)):
                    fh.write(json.dumps(r) + "\n")
            cols, g = grade.matrix(d, ["dev2019", "mbp2013", "g4"])
            self.assertEqual(cols, ["dev2019", "g4"])
            self.assertEqual(g["dev2019"]["perf"][0], 4)
            md = grade.markdown(cols, g, ["se30"])
            self.assertIn("| Compile performance | 4 | 2 | pending |", md)

    def test_every_row_has_a_rule(self):
        self.assertEqual({k for k, _ in grade.ROWS}, set(grade.RULES))


class SmallScreen(unittest.TestCase):
    """The About check clicked (1000, 720) to bring the Finder front; on the SE/30's 512x342 screen that point
    does not exist, so the About box never opened (2026-12-10). A small screen gets its own points, on screen."""

    def test_small_screen_points_lie_on_the_screen(self):
        import gui
        for w, h in ((512, 342), (640, 480), (640, 400)):
            (x, y), (rx, ry, rw, rh) = gui.small_screen_points(w, h)
            self.assertTrue(0 <= x < w and 0 <= y < h)
            self.assertTrue(rx >= 0 and ry >= 0 and rx + rw <= w and ry + rh <= h)
        self.assertGreaterEqual(1152, gui.SMALL_W)   # the Duo/Basilisk size keeps the fixed corner


if __name__ == "__main__":
    unittest.main()
