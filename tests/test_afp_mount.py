"""Tests for the host half of AFPMOUNT/AFPUNMOUNT — routing and secret hygiene.

An AFPMOUNT request carries a password in the clear (the AFP mount record has
nowhere else to put it), so the two things that must never regress are: the verb
is ROUTED (an unrouted verb falls through to the MPW path, which logs the whole
request verbatim — that is how a real password would reach a long-lived log
file), and nothing that IS logged contains the password.

Both failure modes are invisible in a live run: the mount still works, and the
leak only shows up later in a log file. Hence tests rather than trust.

Run: python3 tests/test_afp_mount.py   (or via pytest)
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "host"))
import host_server  # noqa: E402

host_server._logf = open(os.devnull, "a")

SECRET = "s3cret-pw"
MOUNT = f"AFPMOUNT:*:ApfelNetz:AppleShare:pit:{SECRET}:2"


# --- redact_secrets: the fall-through logger's guard ------------------------
def test_afp_request_is_masked_from_the_user_field_on():
    assert host_server.redact_secrets(MOUNT) == "AFPMOUNT:*:ApfelNetz:AppleShare:***"


def test_masking_keys_off_the_afp_prefix_not_the_exact_verb():
    # A MISTYPED verb is exactly what reaches the verbatim logger, since the
    # routed spellings never get there.
    out = host_server.redact_secrets(f"AFPMNT:*:Srv:Vol:user:{SECRET}")
    assert SECRET not in out
    assert out.endswith(":***")


def test_short_afp_request_without_credentials_is_left_alone():
    assert host_server.redact_secrets("AFPMOUNT:*:Srv:Vol") == "AFPMOUNT:*:Srv:Vol"


def test_non_afp_commands_are_never_touched():
    for cmd in ["Volumes -l", "Echo a:b:c:d:e", "LISTDIR:MeinMac:AppleBridge:"]:
        assert host_server.redact_secrets(cmd) == cmd


def test_unmount_has_no_secret_to_hide():
    assert host_server.redact_secrets("AFPUNMOUNT:AppleShare") == "AFPUNMOUNT:AppleShare"


# --- afp_log_label: what actually reaches the log ---------------------------
def test_mount_label_names_where_not_who():
    label = host_server.afp_log_label(MOUNT)
    assert label == "AFPMOUNT ApfelNetz:AppleShare"
    assert SECRET not in label
    assert "pit" not in label          # the user name is not log material either


def test_mount_label_survives_a_truncated_request():
    assert host_server.afp_log_label("AFPMOUNT:*") == "AFPMOUNT ?"


def test_unmount_label_names_the_volume():
    assert host_server.afp_log_label("AFPUNMOUNT:AppleShare") == "AFPUNMOUNT AppleShare"


def test_label_never_returns_the_whole_request():
    for cmd in [MOUNT, "AFPMOUNT:*:S:V:u:p", "AFPMOUNT:*:S:V:u:p:1"]:
        assert SECRET not in host_server.afp_log_label(cmd)
        assert host_server.afp_log_label(cmd) != cmd


# --- routing: the bug that cost this session --------------------------------
def test_afp_verbs_are_routed_before_the_mpw_fall_through():
    """An unrouted AFP verb is silently executed as an MPW command.

    That is not a loud failure: ToolServer swallows the unknown command and
    answers STATUS:0 with empty output, so the caller sees "success" while
    nothing was mounted — and the request (password included) lands in the log
    verbatim. Pin that both verbs have their own branch, ahead of the generic
    one.
    """
    with open(host_server.__file__.replace(".pyc", ".py")) as fh:
        src = fh.read()
    mount_at = src.index('cmd.startswith("AFPMOUNT:")')
    unmount_at = src.index('cmd.startswith("AFPUNMOUNT:")')
    fallthrough_at = src.index('log(f"cmd: {redact_secrets(cmd)')
    assert mount_at < fallthrough_at
    assert unmount_at < fallthrough_at


def test_mount_gets_a_timeout_above_a_server_login():
    # Mounting does an AppleTalk lookup + login + volume open; the 15 s default
    # would report a timeout on a healthy but slow server.
    assert host_server.AFP_TIMEOUT >= 30.0


# --- AFP over TCP (0.8d87): an address in the server field -------------------
IP_MOUNT = f"AFPMOUNT:*:192.168.3.101,548:AppleShare:pit:{SECRET}:2"


def test_ip_mount_label_names_the_address_and_volume_only():
    label = host_server.afp_log_label(IP_MOUNT)
    assert label == "AFPMOUNT 192.168.3.101,548:AppleShare"
    assert SECRET not in label


def test_ip_mount_is_masked_by_the_fall_through_guard():
    assert SECRET not in host_server.redact_secrets(IP_MOUNT)


AFP_C = os.path.join(os.path.dirname(__file__), "..", "mac", "src", "afp.c")


def _parse_ip_on_host(cases):
    """Compile the daemon's own AF_ParseIP with the host's cc and run it.

    The parser decides whether a server field is an ADDRESS (AFP over TCP) or a
    NAME (NBP over AppleTalk). Too loose, and a server called "Server 2.0" is
    dialled as an address; too strict, and an address is looked up by NBP and
    fails with "no such server" on a guest without AppleTalk. The function is
    plain C with no Toolbox call, so it is cut out of afp.c verbatim rather
    than re-implemented here.
    """
    cc = shutil.which("cc")
    if cc is None:
        return None
    src = open(AFP_C, encoding="mac_roman").read()
    m = re.search(r"static Boolean AF_ParseIP\(.*?\n}\n", src, re.S)
    assert m, "AF_ParseIP not found in afp.c"
    harness = (
        "#include <stdio.h>\n#include <string.h>\n"
        "typedef unsigned char Boolean;\n#define true 1\n#define false 0\n"
        "#define AFP_TCP_PORT 548\n" + m.group(0) + "\n"
        "int main(int c, char **v) { int i; for (i = 1; i < c; i++) {\n"
        "  unsigned char ip[4]; unsigned short port;\n"
        "  if (AF_ParseIP(v[i], ip, &port))\n"
        "    printf(\"%d.%d.%d.%d/%u\\n\", ip[0], ip[1], ip[2], ip[3], port);\n"
        "  else printf(\"name\\n\"); } return 0; }\n")
    with tempfile.TemporaryDirectory() as d:
        c_path, exe = os.path.join(d, "p.c"), os.path.join(d, "p")
        open(c_path, "w").write(harness)
        subprocess.run([cc, "-o", exe, c_path], check=True)
        out = subprocess.run([exe] + list(cases), check=True,
                             capture_output=True, text=True).stdout
    return out.split()


def test_server_field_parser_tells_addresses_from_names():
    cases = {
        "192.168.3.101": "192.168.3.101/548",
        "192.168.3.101,10548": "192.168.3.101/10548",
        "10.0.2.2": "10.0.2.2/548",
        "ApfelNetz": "name",
        "Server 2.0": "name",
        "1.2.3": "name",
        "1.2.3.4.5": "name",
        "256.1.1.1": "name",
        "1.2.3.4,": "name",
        "1.2.3.4,0": "name",
        "1.2.3.4,70000": "name",
        "1.2.3.4 ": "name",
        "1..3.4": "name",
        "0001.2.3.4": "name",
    }
    got = _parse_ip_on_host(cases.keys())
    if got is None:
        return                      # no C compiler on this host: nothing to run
    assert dict(zip(cases.keys(), got)) == cases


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
