#!/usr/bin/env python3
"""mac_type(secret=True) and the TYPES: verb (daemon 0.8d88, 2026-12-18).

A TYPE: line put an AppleShare password typed into the Chooser into the host log
in clear (eight lines on the iPad guest's log, found and redacted 2026-12-18).
TYPES: types the same way; the host log, the daemon's console and the tool's
reply show TYPES:*** / *** only.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT, os.path.join(ROOT, "host")]
import host_server  # noqa: E402

host_server._logf = open(os.devnull, "a")
from mcp import tools  # noqa: E402

SECRET = "hunter2"


def test_redact_masks_a_typed_secret():
    assert host_server.redact_secrets("TYPES:" + SECRET) == "TYPES:***"
    assert host_server.redact_secrets("TYPE:hello") == "TYPE:hello"      # ordinary typing stays readable


def test_host_routes_and_advertises_it():
    assert "TYPES:" in host_server.ROUTED_VERBS
    assert "typesecret" in host_server.HOST_FEATURES
    src = open(os.path.join(ROOT, "host", "host_server.py")).read()
    assert 'cmd.startswith("TYPES:")' in src


def test_no_log_line_writes_a_raw_command():
    """Every log line that shows the request goes through redact_secrets - the
    'refused' and 'rejected' lines did not, and logged a TYPE: payload whole."""
    src = open(os.path.join(ROOT, "host", "host_server.py")).read()
    # {cmd[:6]} (a parse error's verb prefix) shows "TYPES:" and nothing after it
    raw = [m for m in re.findall(r'log\(f"[^"]*\{cmd\[:(\d+)\]', src) if int(m) > 6]
    assert raw == [], raw


def _stub(build, feat, sent):
    tools._daemon_build = lambda: build
    tools._host_has = lambda f: feat
    tools._inject = lambda verb, label: (sent.append(verb), {"success": True, **label})[1]
    tools.time = __import__("time")


def test_secret_rides_types_and_is_never_echoed():
    sent = []
    _stub("0.8d88", True, sent)
    r = tools.mac_type(SECRET + "\r", secret=True)
    assert r["success"] and r["text"] == "***"
    assert sent[0] == "TYPES:" + SECRET and sent[1] == "KEY:13:36"
    assert SECRET not in repr(r)


def test_old_daemon_or_host_is_refused_without_typing():
    for build, feat in (("0.8d87", True), ("0.8d88", False)):
        sent = []
        _stub(build, feat, sent)
        r = tools.mac_type(SECRET, secret=True)
        assert not r["success"] and sent == [], (build, feat)
        assert SECRET not in repr(r)


def test_plain_typing_unchanged():
    sent = []
    _stub("0.8d70", False, sent)
    r = tools.mac_type("abc")
    assert r["success"] and sent == ["TYPE:abc"] and r["text"] == "abc"


def test_daemon_masks_its_console_and_checks_types_first():
    src = open(os.path.join(ROOT, "mac", "src", "main.c"), encoding="mac_roman").read()
    assert re.search(r"strncmp\(request, PROTO_TYPES, strlen\(PROTO_TYPES\)\) == 0\) mask = 0;", src)
    # one 4-byte compare routes both (ProcessRequest is at SC's size limit); TypeVerb picks the offset
    assert "strncmp(request, PROTO_TYPE, 4) == 0" in src
    assert "(request[4] == 'S') ? (long)strlen(PROTO_TYPES) : (long)strlen(PROTO_TYPE)" in src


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
