"""The Verbose console's LISTDIR table (daemon 0.8d76, 2026-12-10).

Each tab used to become two spaces, so every column began wherever the field before it ended, and
the date was raw seconds since 1904. Pinned here: the header's columns are the ones ListDirRow pads
to - a header that drifts from its rows is the same ragged table again.

Run: python3 tests/test_listdir_console_columns.py
"""
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
SRC = open(os.path.join(ROOT, "mac", "src", "main.c"), encoding="mac_roman").read()


def _row_fn():
    return SRC[SRC.index("static short ListDirRow("):SRC.index("static void LocalShow(")]


def test_the_header_matches_the_row_columns():
    header = re.search(r'StatusMessage\("(Name +Type +Crtr +Size +Modified)"\)', SRC).group(1)
    pads = [int(n) for n in re.findall(r"ColPad\(line, &q, (\d+)\)", _row_fn())]
    size_w = int(re.search(r"ColNum\(line, &q, n, (\d+), 0\)", _row_fn()).group(1))
    type_col, crtr_col, size_col = pads[0], pads[1], pads[2]
    assert header.index("Type") == type_col and header.index("Crtr") == crtr_col, (header, pads)
    assert header.index("Size") + 4 == size_col + size_w, "Size must end where the right-aligned sizes end"
    assert pads[3] == size_col + size_w, "a folder's empty size must end in the same column"
    assert header.index("Modified") == size_col + size_w + 2


def test_rows_are_not_tab_expanded_any_more():
    assert "ListDirRow(row, rl, line" in SRC and "SecondsToDate(n, &d)" in _row_fn()


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except (AssertionError, AttributeError, ValueError) as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e!r}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
