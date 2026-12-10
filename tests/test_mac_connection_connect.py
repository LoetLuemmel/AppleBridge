"""MacConnection.connect() must not hold a socket the control port would wait on.

The control port serves one client at a time and reads each with a timeout
(6 s in host_server.py). connect() used to keep an idle socket open; the server
accepted it first, sat in that timeout, and only then read the command that
send_command had sent on its own fresh socket: 6.1 s per connect() +
send_command, measured 2026-12-10 on two guests. A one-at-a-time server with a
short read timeout stands in for the control port here.

Run: python3 tests/test_mac_connection_connect.py
"""

import os
import socket
import sys
import threading
import time

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
from mcp import mac_connection as C  # noqa: E402

READ_TIMEOUT = 1.5


def _one_at_a_time_server():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)

    def loop():
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            conn.settimeout(READ_TIMEOUT)
            data = b""
            try:
                while b"\n\n" not in data:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    data += chunk
            except socket.timeout:
                pass
            if b"PING" in data:
                conn.sendall(b"STATUS:0\rSTDOUT:4\rPONG\rSTDERR:0\r\r")
            conn.close()

    threading.Thread(target=loop, daemon=True).start()
    return srv


def test_connect_then_command_does_not_wait_for_the_servers_read_timeout():
    srv = _one_at_a_time_server()
    try:
        m = C.MacConnection(host="127.0.0.1", port=srv.getsockname()[1])
        assert m.connect() is True
        t0 = time.monotonic()
        status, out, _ = m.send_command("PING", timeout=10)
        took = time.monotonic() - t0
        assert (status, out) == (0, "PONG"), (status, out)
        assert took < READ_TIMEOUT / 2, f"command waited {took:.2f}s behind an idle socket"
    finally:
        srv.close()


def test_connect_reports_a_port_nobody_listens_on():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    assert C.MacConnection(host="127.0.0.1", port=port).connect() is False


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"ok   {name}")
        except AssertionError as e:
            failed += 1
            print(f"FAIL {name}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
