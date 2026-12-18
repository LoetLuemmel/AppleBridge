#!/usr/bin/env python3
"""AppleBridgeConfig's host / port / name checks (mac/config/config.c, 2026-12-18).

The three fields decide where a guest dials and who it says it is. The daemon's
own reader of IP= (ParseIPAddress in transport.c) never complains — "192.168.3"
becomes 0.192.168.3 and is dialled silently — so the panel is the only place a
typo can be caught. The checks are plain C with no Toolbox call, so they are cut
out of config.c verbatim and compiled with the host's cc, like AF_ParseIP in
test_afp_mount.py.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

CONFIG_C = os.path.join(os.path.dirname(__file__), "..", "mac", "config", "config.c")


def _src():
    return open(CONFIG_C, encoding="mac_roman").read()


def _cut(src, signature):
    m = re.search(re.escape(signature) + r".*?\n}\n", src, re.S)
    assert m, f"{signature} not found in config.c"
    return m.group(0)


def _run(func, cases):
    """-> one output line per case, or None without a host cc."""
    cc = shutil.which("cc")
    if cc is None:
        return None
    src = _src()
    body = _cut(src, "static long ParsePort(") + _cut(src, "static Boolean IPOK(")
    harness = (
        "#include <stdio.h>\ntypedef unsigned char Boolean;\n#define true 1\n#define false 0\n"
        + body +
        "int main(int c, char **v) { int i; for (i = 1; i < c; i++)\n"
        f"  printf(\"%ld\\n\", (long){func}(v[i])); return 0; }}\n")
    with tempfile.TemporaryDirectory() as d:
        c_path, exe = os.path.join(d, "t.c"), os.path.join(d, "t")
        open(c_path, "w").write(harness)
        subprocess.run([cc, "-w", "-o", exe, c_path], check=True)
        out = subprocess.run([exe] + list(cases), check=True, capture_output=True, text=True).stdout
    return out.split()


def test_address_takes_exactly_what_the_daemon_parses():
    good = ["", "192.168.3.232", "10.0.2.2", "0.0.0.0", "255.255.255.255"]
    bad = ["192.168.3", "192.168.3.256", "1.2.3.4.5", "a.b.c.d", "192..3.4", ".1.2.3",
           "1.2.3.", "1234.1.1.1", "host.local", "192.168.3.232,9000"]
    got = _run("IPOK", good + bad)
    if got is None:
        return
    assert got == ["1"] * len(good) + ["0"] * len(bad), list(zip(good + bad, got))


def test_port_empty_means_default_and_range_is_enforced():
    cases = {"": 0, "9000": 9000, "9060": 9060, "65535": 65535,
             "0": -1, "65536": -1, "70000": -1, "90a": -1, "-1": -1, "123456": -1}
    got = _run("ParsePort", cases)
    if got is None:
        return
    assert [int(x) for x in got] == list(cases.values()), list(zip(cases, got))


def test_save_refuses_a_nameless_guest_on_its_own_port():
    """The host serves a NAMELESS daemon with only a warning (old daemons), so a
    nameless guest on another guest's port would be served as that guest."""
    body = _cut(_src(), "static void SaveHostIP(")
    assert re.search(r"port != 0 && port != 9000 && nameText\[0\] == 0", body)
    # every refusal returns before anything is written
    assert body.index("needed with a port") < body.index("SavePrefs(")
    assert body.index("at most 31 characters") < body.index("SavePrefs(")
    assert body.index("IPOK(buf)") < body.index("SavePrefs(")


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
