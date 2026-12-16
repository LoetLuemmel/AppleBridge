"""FIND (daemon 0.8d86): the catalog search, end to end except the guest.

Why it exists: `Files -r -f "AppleShare:" | Search /fox/` held the bridge for its
whole 240 s budget and dropped it (2026-12-16); PBCatSearch lets the AppleShare
server search and took 12-27 s for the same volume.

The trap this file pins: the first live FIND answered STATUS:0 with empty output
in 0.4 s — the host server had no route yet and passed the verb to ToolServer,
which answers an unknown command with an empty success. So the host route, the
daemon dispatch, the wire request and the reply parser are all checked here.

Run: python3 tests/test_find_verb.py   (or via pytest)
"""

import os
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "host"))
sys.path.insert(0, ROOT)
import host_server  # noqa: E402
from mcp import tools  # noqa: E402

host_server._logf = open(os.devnull, "a")
HOST_SRC = open(host_server.__file__.replace(".pyc", ".py")).read()
MAIN_C = open(os.path.join(ROOT, "mac", "src", "main.c")).read()
FILEIO_C = open(os.path.join(ROOT, "mac", "src", "fileio.c")).read()
HEADER = open(os.path.join(ROOT, "mac", "include", "applebridge.h")).read()


# --- host routing ------------------------------------------------------------
def test_find_is_routed_raw_before_the_mpw_fall_through():
    at = HOST_SRC.index('elif cmd.startswith("FIND:"):')
    assert at < HOST_SRC.index('log(f"cmd: {redact_secrets(cmd)')
    branch = HOST_SRC[at:at + 600]
    assert "send_raw(cmd, timeout=FIND_TIMEOUT)" in branch, "FIND must go raw, not COMMAND-wrapped"


def test_host_waits_longer_than_the_daemon_searches():
    # The daemon stops itself after 40 s and answers PARTIAL; the host must
    # still be listening then, or a partial answer becomes a dropped link.
    assert host_server.FIND_TIMEOUT >= 50
    assert "(40L * 60L)" in FILEIO_C


def test_clients_can_tell_the_route_exists():
    assert "find" in host_server.HOST_FEATURES
    assert "FIND:" in host_server.ROUTED_VERBS


# --- daemon dispatch -----------------------------------------------------------
def test_daemon_dispatches_find_through_the_shared_listdir_branch():
    # Not a block of its own: ProcessRequest is at SC's limit ("Internal error
    # compiling ProcessRequest", measured again 2026-12-16).
    assert '#define PROTO_FIND    "FIND:"' in HEADER
    assert "IsListOrFindVerb(request)" in MAIN_C
    assert "strncmp(request, PROTO_FIND" not in MAIN_C
    parse_at = MAIN_C.index("result = ParseCommand(request")
    assert MAIN_C.index("IsListOrFindVerb(request)") < parse_at
    assert "FD_prefix(request, PROTO_FIND)" in FILEIO_C


def test_daemon_checks_the_volume_can_search():
    assert "bHasCatSearch" in FILEIO_C and "use TREE/F" in FILEIO_C


# --- wire request ----------------------------------------------------------------
def test_request_is_tab_separated_and_trims_empty_tail_fields():
    assert tools._find_request("AppleShare:", "fox") == "FIND:AppleShare:\tfox"
    assert tools._find_request("MeinMac:", "", "APPL") == "FIND:MeinMac:\t\tAPPL"
    assert tools._find_request("MeinMac:", "", "APPL", "", 5) == "FIND:MeinMac:\t\tAPPL\t\t5"
    # A path with an apostrophe and a trailing space survives untouched.
    assert tools._find_request("AppleShare:Pit's SCSI EXTERN Drive :", "x") == \
        "FIND:AppleShare:Pit's SCSI EXTERN Drive :\tx"


def test_request_refuses_what_would_split_a_field():
    for bad in (("A:", "a\tb"), ("A:\r", "x"), ("A:", "x", "TOOLONG")):
        try:
            tools._find_request(*bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad!r}")


def test_tool_needs_something_to_search_for():
    r = tools.mac_find_files("MeinMac:")
    assert r["success"] is False and "name" in r["error"]


# --- reply parser ------------------------------------------------------------------
REPLY = ("AppleShare:FoxPro:\tfldr\t\t0\t3689171905\n"
         "AppleShare:FoxPro:Microsoft FoxPro:FoxHelp.hlp\tHELP\tMSHE\t2069974\t3592630639\n"
         "# 2 matches, 6 calls, 741 ticks\n")


def test_parser_reads_rows_and_summary():
    r = tools._parse_find(REPLY)
    assert r["count"] == 2 and r["complete"] and not r["partial"] and not r["truncated"]
    folder = r["matches"][0]
    assert (folder["path"], folder["type"], folder["creator"], folder["size"]) == \
        ("AppleShare:FoxPro:", "fldr", "", 0)
    assert r["matches"][1]["creator"] == "MSHE" and r["matches"][1]["size"] == 2069974
    assert r["calls"] == 6 and abs(r["seconds"] - 741 / 60.0) < 0.06


def test_parser_reports_cut_results_as_incomplete():
    r = tools._parse_find("MeinMac:a\tAPPL\tx\t1\t1\n# 1 matches, 1 calls, 0 ticks, truncated (max)\n")
    assert r["truncated"] and not r["complete"]
    r = tools._parse_find("# 19 matches, 20 calls, 2491 ticks, PARTIAL (time limit)\r")
    assert r["partial"] and not r["complete"]


def test_a_reply_without_summary_is_not_a_find_reply():
    # The ToolServer fall-through: STATUS:0, empty output. Must not read as
    # "searched, nothing found".
    assert tools._parse_find("")["summary"] == ""


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
