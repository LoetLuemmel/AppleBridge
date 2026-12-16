"""A guest that redials replaces its dead link at once — even with a command in flight.

Measured 2026-12-16 on dev2019: BasiliskII crashed during an ILink at 10:29:28. The
host still waited on that command (240 s budget) and treated the rebooted daemon's
connection as a SECOND daemon, which waits in the backlog; the guest got no HELLO
until 10:33:35. A daemon only dials again when its own link is dead, so a new
connection that names THIS guest in its HELLO ends the old link: the waiting command
fails now, the redial is adopted. Another name is still refused and leaves the
served link alone (the 2026-11-21 Duo with the wrong TCPPORT=).

Real sockets on 127.0.0.1, fake daemons, the real control loop.

Run: python3 tests/test_redial_replaces_dead_link.py   (or via pytest)
"""

import os
import socket
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "host"))
import host_server  # noqa: E402


def _hello_reply(name):
    body = f"ABVERSION:2;FEAT=;NAME={name}"
    return f"STATUS:0\rSTDOUT:{len(body)}\r{body}\rSTDERR:0\r\r".encode("ascii")


class _FakeDaemon:
    """Dials the daemon port and answers every HELLO with its name; can be told
    to stay silent (a dead peer that never closed)."""

    def __init__(self, port, name, answer=True):
        self.sock = socket.create_connection(("127.0.0.1", port))
        self.name, self.answer, self.got = name, answer, []
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                data = self.sock.recv(4096)
            except OSError:
                return
            if not data:
                return
            self.got.append(data)
            if self.answer and data.startswith(b"HELLO:"):
                try:
                    self.sock.sendall(_hello_reply(self.name))
                except OSError:
                    return
            elif self.answer and data.startswith(b"PING"):
                try:
                    self.sock.sendall(b"STATUS:0\rSTDOUT:4\rPONG\rSTDERR:0\r\r")
                except OSError:
                    return

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class _Rig:
    def __init__(self):
        self.saved = (host_server.CONTROL_PORT, host_server.host_config.resolve_control_bind,
                      host_server.log, host_server.with_notes, host_server.GUEST_NAME)
        host_server.GUEST_NAME = "dev2019"
        self.logged = []
        host_server.log = lambda m: self.logged.append(m)
        host_server.with_notes = lambda f: f
        host_server.host_config.resolve_control_bind = lambda: ("127.0.0.1", "test")
        self.srv = host_server.AppleBridgeServer(interface="127.0.0.1", port=0)
        lst = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        lst.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        lst.bind(("127.0.0.1", 0))
        lst.listen(5)
        self.srv.server_socket = lst
        self.port = lst.getsockname()[1]
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        self.ctrl = probe.getsockname()[1]
        probe.close()
        host_server.CONTROL_PORT = self.ctrl

    def start(self):
        threading.Thread(target=host_server.run_control_server, args=(self.srv,), daemon=True).start()
        self.wait(lambda: self.srv.connected, "first daemon never adopted")

    def wait(self, cond, what, secs=8.0):
        end = time.time() + secs
        while time.time() < end:
            if cond():
                return
            time.sleep(0.05)
        raise AssertionError(what + "\n" + "\n".join(self.logged[-15:]))

    def ask(self, cmd, timeout=15.0):
        s = socket.create_connection(("127.0.0.1", self.ctrl), timeout=timeout)
        try:
            s.sendall(cmd.encode() + b"\n")
            s.shutdown(socket.SHUT_WR)
            out = b""
            while True:
                c = s.recv(65536)
                if not c:
                    return out.decode("utf-8", "replace")
                out += c
        finally:
            s.close()

    def close(self):
        (host_server.CONTROL_PORT, host_server.host_config.resolve_control_bind,
         host_server.log, host_server.with_notes, host_server.GUEST_NAME) = self.saved
        for s in (self.srv.client_socket, self.srv.server_socket):
            try:
                s and s.close()
            except OSError:
                pass


def test_redial_during_a_command_ends_the_wait_and_is_adopted():
    rig = _Rig()
    old = _FakeDaemon(rig.port, "dev2019")
    try:
        rig.start()
        gen = rig.srv.link_generation
        old.answer = False                      # the guest "crashed": silent, socket open
        reply = {}
        t0 = time.monotonic()
        t = threading.Thread(target=lambda: reply.update(r=rig.ask("Link -o x y.o")))
        t.start()
        rig.wait(lambda: any(b"Link -o" in g for g in old.got), "command never reached the daemon")
        new = _FakeDaemon(rig.port, "dev2019")  # the rebooted guest dials again
        t.join(12)
        took = time.monotonic() - t0
        assert not t.is_alive(), "the command still waits on the dead link"
        assert took < 10, f"the dead link was held {took:.1f}s"
        rig.wait(lambda: rig.srv.connected and rig.srv.link_generation > gen, "redial not adopted")
        assert any("redialled" in m for m in rig.logged), rig.logged[-10:]
        # The adopted link is the new daemon's: it received the real HELLO.
        rig.wait(lambda: sum(g.startswith(b"HELLO:") for g in new.got) >= 2, "no HELLO on the new link")
        new.close()
    finally:
        old.close()
        rig.close()


def test_redial_while_idle_is_adopted_at_once():
    rig = _Rig()
    old = _FakeDaemon(rig.port, "dev2019")
    try:
        rig.start()
        gen = rig.srv.link_generation
        old.answer = False
        new = _FakeDaemon(rig.port, "dev2019")
        rig.wait(lambda: rig.srv.link_generation > gen and rig.srv.connected, "idle redial not adopted")
        new.close()
    finally:
        old.close()
        rig.close()


def test_another_guest_is_refused_and_the_served_link_stays():
    rig = _Rig()
    old = _FakeDaemon(rig.port, "dev2019")
    try:
        rig.start()
        gen = rig.srv.link_generation
        intruder = _FakeDaemon(rig.port, "duo")
        rig.wait(lambda: any("second daemon" in m for m in rig.logged), "intruder not refused")
        assert rig.srv.connected and rig.srv.link_generation == gen, "the served link was replaced"
        assert "STATUS:0" in rig.ask("MACSTATUS", timeout=8)
        intruder.close()
    finally:
        old.close()
        rig.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
