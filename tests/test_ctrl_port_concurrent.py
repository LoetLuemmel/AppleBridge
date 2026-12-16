"""The control port answers host-side verbs while a long command holds the daemon.

Measured 2026-12-16 on dev2019: `Files -r -f "AppleShare:" | Search /fox/` held the
only control thread for its whole 240 s budget. mac_status — answered host-side,
so it needs nothing from the guest — timed out behind it with Errno 60, and the
MCP layer reported "host_server_running: false" about a host server that was
merely queued. bridge_doctor and mac_host_screenshot, the tools meant for that
moment, waited too.

Real sockets on 127.0.0.1: a fake daemon that receives a command and does not
answer until told to. No guest, no network.

Run: python3 tests/test_ctrl_port_concurrent.py   (or via pytest)
"""

import os
import socket
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "host"))
import host_server  # noqa: E402


def _ask(port, cmd, timeout=5.0):
    """One control request; returns the whole reply (the server closes after it)."""
    s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    try:
        s.sendall(cmd.encode("utf-8") + b"\n")
        s.shutdown(socket.SHUT_WR)
        out = b""
        while True:
            c = s.recv(65536)
            if not c:
                return out.decode("utf-8", errors="replace")
            out += c
    finally:
        s.close()


class _Rig:
    """A server with a connected fake daemon, its control loop on a thread."""

    def __init__(self):
        self.srv = host_server.AppleBridgeServer(interface="127.0.0.1", port=0)
        lst = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        lst.bind(("127.0.0.1", 0))
        lst.listen(1)
        self.srv.server_socket = lst
        self.guest = socket.create_connection(("127.0.0.1", lst.getsockname()[1]))
        self.srv.client_socket, _ = lst.accept()
        self.srv.connected = True

        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        self.ctrl_port = probe.getsockname()[1]
        probe.close()

        self.saved = (host_server.CONTROL_PORT, host_server.host_config.resolve_control_bind,
                      host_server.log, host_server.with_notes, host_server.bridge_doctor)
        host_server.CONTROL_PORT = self.ctrl_port
        host_server.host_config.resolve_control_bind = lambda: ("127.0.0.1", "test")
        self.logged = []
        host_server.log = self.logged.append
        host_server.with_notes = lambda frame: frame
        host_server.bridge_doctor = _FakeDoctor()

        threading.Thread(target=host_server.run_control_server, args=(self.srv,),
                         daemon=True).start()
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                socket.create_connection(("127.0.0.1", self.ctrl_port), timeout=0.2).close()
                return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("control port never came up")

    def daemon_reads_command(self, timeout=5.0):
        """What the fake daemon received (it does not answer)."""
        self.guest.settimeout(timeout)
        return self.guest.recv(4096)

    def daemon_answers(self, text):
        self.guest.sendall(f"STATUS:0\rSTDOUT:{len(text)}\r{text}\rSTDERR:0\r\r".encode("ascii"))

    def close(self):
        (host_server.CONTROL_PORT, host_server.host_config.resolve_control_bind,
         host_server.log, host_server.with_notes, host_server.bridge_doctor) = self.saved
        for s in (self.guest, self.srv.client_socket, self.srv.server_socket):
            try:
                s.close()
            except OSError:
                pass


class _FakeDoctor:
    @staticmethod
    def collect():
        return {"verdict": "ok-in-test"}

    @staticmethod
    def short_reason(_report):
        return None


def test_status_answers_while_a_long_command_holds_the_daemon():
    rig = _Rig()
    try:
        slow = {}
        t = threading.Thread(target=lambda: slow.update(
            reply=_ask(rig.ctrl_port, 'Files -r -f "AppleShare:"', timeout=10)))
        t.start()
        assert b"Files -r" in rig.daemon_reads_command(), "the long command reached the daemon"

        t0 = time.monotonic()
        status = _ask(rig.ctrl_port, "MACSTATUS", timeout=3)
        took = time.monotonic() - t0
        assert took < 2.0, f"MACSTATUS waited {took:.1f}s behind the command in flight"
        assert "host_connected=1" in status, status
        assert "daemon_busy=1" in status and "busy_cmd=Files -r" in status, status
        assert "busy_seconds=" in status, status

        doctor = _ask(rig.ctrl_port, "DOCTOR", timeout=3)
        assert "ok-in-test" in doctor, doctor

        # The busy STAT must not have reached the daemon's stream: only the
        # long command's answer is expected, and it is delivered to its caller.
        rig.guest.settimeout(0.3)
        try:
            stray = rig.guest.recv(4096)
        except socket.timeout:
            stray = b""
        assert stray == b"", f"a status probe interleaved with the command in flight: {stray!r}"

        rig.daemon_answers("MeinMac:hit")
        t.join(5)
        assert "MeinMac:hit" in slow.get("reply", ""), slow
    finally:
        rig.close()


def test_guest_commands_still_run_one_at_a_time_in_order():
    rig = _Rig()
    try:
        replies = {}

        def ask(name, cmd):
            replies[name] = _ask(rig.ctrl_port, cmd, timeout=10)

        a = threading.Thread(target=ask, args=("a", "Echo first"))
        a.start()
        assert b"Echo first" in rig.daemon_reads_command()
        b = threading.Thread(target=ask, args=("b", "Echo second"))
        b.start()
        time.sleep(0.4)
        rig.guest.settimeout(0.2)
        try:
            early = rig.guest.recv(4096)
        except socket.timeout:
            early = b""
        assert early == b"", f"the second command overtook the first: {early!r}"

        rig.daemon_answers("one")
        assert b"Echo second" in rig.daemon_reads_command()
        rig.daemon_answers("two")
        a.join(5)
        b.join(5)
        assert "one" in replies["a"] and "two" in replies["b"], replies
    finally:
        rig.close()


def test_host_side_classification():
    for cmd in ("MACSTATUS", "DOCTOR", "HOSTSHOT", "HOSTSHOT:0:0:10:10",
                "HOSTKEY:cmd-shift-3", "HOSTCLICK:10:20", "HOSTHOLDSHOT:10:5"):
        assert host_server.is_host_side(cmd), cmd
    # HOSTMENU asks the guest (PROCLIST) which program owns the menu bar first.
    for cmd in ("HOSTMENU:1:2:3:4", "Echo hi", "STAT", "PROCLIST/Q", "screenshot", ""):
        assert not host_server.is_host_side(cmd), cmd


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
