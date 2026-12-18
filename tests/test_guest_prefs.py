"""host/tools/guest_prefs.py: a guest's TCPPORT=/NAME= is written only after the peer on the line is checked.

2026-12-18: the iPad booted a copy of the SheepShaver disk; both guests dialled 9080 as `sheepshaver`, and a prefs
write meant for the iPad landed on the Mac. Everything here runs on canned replies - no guest, no lsof.

Run: python3 tests/test_guest_prefs.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "host", "tools"))
sys.path.insert(0, os.path.join(HERE, "..", "host"))
import guest_prefs as P   # noqa: E402
import install_guests     # noqa: E402
import guests as G        # noqa: E402

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
    PASS += ok
    FAIL += not ok


PREFS = "# AppleBridge Preferences\rIP=192.168.3.232\rTCPPORT=9080\rNAME=sheepshaver\rVERBOSE=1\r"
LSOF_IPAD = ("COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME\n"
             "Python 1 p 7u IPv4 0x1 0t0 TCP 192.168.3.232:9080->192.168.3.120:50315 (ESTABLISHED)\n")
LSOF_MAC = LSOF_IPAD.replace("192.168.3.120", "192.168.3.249")
TABLE = "sheepshaver 9080 9081 hw\nipad 9100 9101 hw\n"


def ok_reply(text):
    return f"STATUS:0\rSTDOUT:{len(text)}\r{text}STDERR:0\r\r"


def test_rewrite():
    new = P.rewrite_prefs(PREFS, 9100, "ipad")
    check("TCPPORT and NAME replaced", P.identity(new) == {"TCPPORT": "9100", "NAME": "ipad"}, new)
    check("other lines kept, CR line ends", "IP=192.168.3.232\r" in new and "VERBOSE=1\r" in new and "\n" not in new,
          repr(new))
    check("missing keys are appended", P.identity(P.rewrite_prefs("IP=1.2.3.4\r", 9100, "ipad"))
          == {"TCPPORT": "9100", "NAME": "ipad"})


def test_reply_parsing():
    check("stdout of a good reply", P.reply_stdout(ok_reply("abc\r")) == "abc\r")
    check("a failure is None", P.reply_stdout("STATUS:-1\rSTDOUT:0\rSTDERR:5\rerror\r\r") is None)


def test_peer_check():
    run = lambda argv: (0, LSOF_IPAD)   # noqa: E731
    check("the expected peer is found", P.peer_connected(9080, "192.168.3.120", run=run))
    check("another peer is not", not P.peer_connected(9080, "192.168.3.249", run=run))


def _table():
    fd, path = tempfile.mkstemp(suffix=".conf")
    os.write(fd, TABLE.encode())
    os.close(fd)
    return path


class Guest:
    """A fake control port: answers Echo/Catenate/WRITEFILE and records what was written."""
    def __init__(self):
        self.prefs, self.ports, self.writes = PREFS, [], 0

    def __call__(self, command, port=9001):
        self.ports.append(port)
        if command.startswith("Echo"):
            return ok_reply("Macintosh HD:Systemordner:\r")
        if command.startswith("Catenate"):
            return ok_reply(self.prefs)
        if command.startswith("WRITEFILE:"):
            import base64
            self.writes += 1
            self.prefs = base64.b64decode(command.split(":")[4]).decode("mac_roman")
            return ok_reply("written\r")
        return "STATUS:-1\rSTDOUT:0\rSTDERR:0\r\r"


def test_refuses_the_wrong_peer():
    g, path = Guest(), _table()
    rc = P.main(["ipad", "--via", "sheepshaver", "--peer", "192.168.3.120", "--table", path], send=g,
                run=lambda argv: (0, LSOF_MAC))
    check("wrong peer on the line: refused, nothing sent", rc == 1 and g.ports == [], (rc, g.ports))


def test_dry_run_writes_nothing():
    g, path = Guest(), _table()
    rc = P.main(["ipad", "--via", "sheepshaver", "--peer", "192.168.3.120", "--table", path, "--dry-run"], send=g,
                run=lambda argv: (0, LSOF_IPAD))
    check("dry run: read through the via row's control port, no write", rc == 0 and g.writes == 0
          and set(g.ports) == {9081}, (rc, g.writes, g.ports))


def test_write_and_verify():
    g, path = Guest(), _table()
    rc = P.main(["ipad", "--via", "sheepshaver", "--peer", "192.168.3.120", "--table", path], send=g,
                run=lambda argv: (0, LSOF_IPAD))
    check("written once and read back", rc == 0 and g.writes == 1
          and P.identity(g.prefs) == {"TCPPORT": "9100", "NAME": "ipad"}, (rc, g.writes, g.prefs))


def test_installer_hint():
    row = G.parse(TABLE)[1]
    hint = install_guests.identity_hint(row)
    check("install_guests names the row's identity and the tool", "TCPPORT=9100 NAME=ipad" in hint
          and "guest_prefs.py ipad" in hint, hint)


if __name__ == "__main__":
    for t in (test_rewrite, test_reply_parsing, test_peer_check, test_refuses_the_wrong_peer,
              test_dry_run_writes_nothing, test_write_and_verify, test_installer_hint):
        t()
    print(f"\n{PASS}/{PASS + FAIL} passed")
    sys.exit(1 if FAIL else 0)
