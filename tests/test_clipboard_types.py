"""The picture clipboard (daemon 0.8d74, 2026-12-10): CLIPGET:<type> / CLIPSET:<type>:<len>.

What is pinned here:
  - an OLDER daemon is never sent a typed form. It would not refuse it: CLIPGET:PICT falls
    through to ToolServer and answers STATUS:0 with nothing, and CLIPSET:PICT:<n> parses as a
    zero-length TEXT and EMPTIES the clipboard. A text over 8 KB was cut in silence.
  - text read through CLIPGET:TEXT keeps its final CR, which the plain reply parser strips
    (measured live: 'abc\\r' came back 'abc').
  - the host route cuts a binary STDOUT by its declared length, CR and LF bytes included.
  - every literal reply in the daemon declares the length it carries. 'PutScrap error' is 14
    bytes and was declared 13 until 0.8d74 - an off-by-one that leaves a byte on a persistent
    link for the next reply to read as its own.

Run: python3 tests/test_clipboard_types.py
"""
import base64
import glob
import os
import re
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "host"))
from mcp import tools as T  # noqa: E402
import host_server  # noqa: E402


class Guest:
    def __init__(self, build, replies=None, hostfeat="cliptype,setclock"):
        self.build, self.sent, self.replies, self.hostfeat = build, [], replies or {}, hostfeat

    def is_connected(self):
        return True

    def send_command(self, command, timeout=30.0):
        if command == "MACSTATUS":
            return 0, f"host_connected=1;hostfeat={self.hostfeat};build={self.build}", ""
        self.sent.append(command)
        for prefix, reply in self.replies.items():
            if command.startswith(prefix):
                return reply
        return 0, "ClipSet f=1 b=1 t=5", ""


def with_guest(guest, fn, *a, **kw):
    keep = T.get_connection
    T.get_connection = lambda: guest
    try:
        return fn(*a, **kw)
    finally:
        T.get_connection = keep


def test_an_older_daemon_is_never_sent_a_typed_form():
    g = Guest("0.8d73")
    r = with_guest(g, T.mac_clipboard_get, type="PICT")
    assert not r["success"] and "0.8d74" in r["error"] and g.sent == [], (r, g.sent)
    pict = os.path.join(tempfile.mkdtemp(), "p.pict")
    open(pict, "wb").write(struct.pack(">H", 20) + struct.pack(">hhhh", 0, 0, 1, 1) + b"\x00\x11\x02\xff" + bytes(10))
    r = with_guest(g, T.mac_clipboard_set, host_path=pict)
    assert not r["success"] and g.sent == [], (r, g.sent)



def test_a_new_daemon_behind_an_old_host_server_is_not_sent_a_typed_form():
    # an old CLIPSET route decodes CLIPSET:PICT:<b64> as base64 TEXT, colon and all: junk on the clipboard
    g = Guest("0.8d74", hostfeat="")
    r = with_guest(g, T.mac_clipboard_get, type="PICT")
    assert not r["success"] and "host server" in r["error"] and g.sent == [], (r, g.sent)
    plain = Guest("0.8d74", {"CLIPGET": (0, "abc", "")}, hostfeat="")
    assert with_guest(plain, T.mac_clipboard_get)["text"] == "abc" and plain.sent == ["CLIPGET"]

def test_an_older_daemon_refuses_a_long_text_instead_of_cutting_it():
    g = Guest("0.8d73")
    r = with_guest(g, T.mac_clipboard_set, text="x" * 9000)
    assert not r["success"] and g.sent == []
    assert with_guest(g, T.mac_clipboard_set, text="short")["success"] and g.sent[0].startswith("CLIPSET:")


def test_a_picture_goes_out_typed_and_comes_back_as_a_file_with_a_preview():
    sys.path.insert(0, os.path.join(ROOT, "host", "tools"))
    import pict_encode
    pict = pict_encode.encode(bytes(range(12)) * 2, [(i, i, i) for i in range(256)], 6, 4)
    d = tempfile.mkdtemp()
    src = os.path.join(d, "in.pict")
    open(src, "wb").write(bytes(512) + pict)                 # a PICT FILE: the header is dropped on the way
    g = Guest("0.8d74", {"CLIPGET:PICT": (0, base64.b64encode(pict).decode(), "")})
    r = with_guest(g, T.mac_clipboard_set, host_path=src)
    assert r["success"] and r["frame"] == {"width": 6, "height": 4}
    assert g.sent[-1] == "CLIPSET:PICT:" + base64.b64encode(pict).decode()
    out = os.path.join(d, "out.pict")
    r = with_guest(g, T.mac_clipboard_get, type="PICT", host_path=out)
    assert r["success"] and r["bytes"] == len(pict) and open(out, "rb").read() == bytes(512) + pict
    assert os.path.exists(r["png"]) and r["depth"] == 8


def test_text_read_on_a_new_daemon_keeps_its_final_cr():
    g = Guest("0.8d74", {"CLIPGET:TEXT": (0, base64.b64encode(b"abc\r").decode(), "")})
    assert with_guest(g, T.mac_clipboard_get)["text"] == "abc\r"


def test_an_empty_scrap_of_a_type_is_said_not_saved():
    g = Guest("0.8d74", {"CLIPGET:PICT": (0, "", "")})
    r = with_guest(g, T.mac_clipboard_get, type="PICT")
    assert r["success"] and r["empty"] and "no 'PICT'" in r["note"]


def test_the_png_size_is_read_so_a_picture_is_not_squeezed_square():
    p = os.path.join(tempfile.mkdtemp(), "a.png")
    open(p, "wb").write(b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 160, 120))
    assert T._image_size(p) == (160, 120)


def test_the_host_cuts_a_binary_stdout_by_its_declared_length():
    payload = bytes(range(256)) + b"\r\r\n\n"
    text = (b"STATUS:0\rSTDOUT:" + str(len(payload)).encode() + b"\r" + payload + b"\rSTDERR:0\r\r").decode("mac_roman")
    assert host_server.frame_stdout_bytes(text) == (0, payload)
    assert host_server.frame_stdout_bytes("garbage") == (None, b"")


def test_every_literal_reply_in_the_daemon_declares_its_own_length():
    bad = []
    for f in glob.glob(os.path.join(ROOT, "mac", "src", "*.c")):
        src = open(f, encoding="mac_roman").read()
        for m in re.finditer(r'(STDOUT|STDERR):(\d+)\\r([^"\\]*)\\r', src):
            n, body = int(m.group(2)), m.group(3)
            if n and n != len(body):
                bad.append(f"{os.path.basename(f)}:{src[:m.start()].count(chr(10)) + 1} declares {n}, carries "
                           f"{len(body)}: {body!r}")
    assert not bad, bad


def test_the_literal_check_can_fail():
    m = re.search(r'(STDOUT|STDERR):(\d+)\\r([^"\\]*)\\r', r'"STATUS:-1\rSTDOUT:0\rSTDERR:13\rPutScrap error\r\r"')
    assert int(m.group(2)) != len(m.group(3))


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except (AssertionError, ValueError, KeyError) as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e!r}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
