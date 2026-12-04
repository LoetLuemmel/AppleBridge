"""c2watch's pause (2026-12-04): a desktop rebuild kept the odroid-c2 daemon away for minutes, the watch restarted the
container mid-rebuild, and the next boot hung for good. A pause file stops every restart until it ends.

Pure: a temporary pause file, no network, no ssh. Run: python3 tests/test_c2_watch.py
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "host", "tools", "c2watch"))
import c2_watch as W  # noqa: E402


def _path():
    return os.path.join(tempfile.mkdtemp(), "sub", "c2watch.pause")


def test_no_file_means_no_pause():
    assert W.pause_left(_path(), now=1000) == 0


def test_a_pause_counts_down_and_ends_by_itself_removing_its_file():
    p = _path()
    W.pause(600, p, now=1000)
    assert W.pause_left(p, now=1000) == 600 and W.pause_left(p, now=1500) == 100
    assert W.pause_left(p, now=1600) == 0 and not os.path.exists(p)


def test_no_pause_outlasts_the_maximum_whatever_the_file_says():
    p = _path()
    os.makedirs(os.path.dirname(p))
    open(p, "w").write("99999999999\n")
    assert W.pause_left(p, now=1000) == W.PAUSE_MAX_S
    W.pause(10 * W.PAUSE_MAX_S, p, now=1000)
    assert W.pause_left(p, now=1000) == W.PAUSE_MAX_S


def test_an_unreadable_file_pauses_nothing_and_is_removed():
    p = _path()
    os.makedirs(os.path.dirname(p))
    open(p, "w").write("tomorrow\n")
    assert W.pause_left(p, now=1000) == 0 and not os.path.exists(p)


def test_resume_lifts_a_pause_and_says_whether_there_was_one():
    p = _path()
    W.pause(600, p, now=1000)
    assert W.resume(p) and W.pause_left(p, now=1000) == 0 and not W.resume(p)


def test_durations_take_units_and_bare_minutes_and_refuse_nonsense():
    assert W.parse_duration("90s") == 90 and W.parse_duration("30m") == 1800
    assert W.parse_duration("2h") == 7200 and W.parse_duration("45") == 2700
    for bad in ("0", "5h", "abc", "-3m"):
        try:
            W.parse_duration(bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad!r}")


def test_the_main_loop_checks_the_pause_before_it_probes():
    src = open(W.__file__).read()
    loop = src[src.index("    while True:\n        left = pause_left()"):]
    assert loop.index("pause_left()") < loop.index("st = probe()")
    assert "dead_since = True, None" in loop, "time away during a pause must not count as evidence"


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
