"""
AppleBridge Mac Connection
Connects to MacintoshBridgeHost server on localhost.
"""

import contextlib
import contextvars
import os
import socket
import subprocess
import time
import sys
from typing import Optional, Tuple

# Default configuration
DEFAULT_HOST = "localhost"
# 9001 = the guest on THIS Mac. A second MCP server for a guest on another machine (2026-10-01) points at that guest's
# host-server instance through the environment, e.g. APPLEBRIDGE_CTRL_PORT=9011 in .mcp.json.
DEFAULT_PORT = int(os.environ.get("APPLEBRIDGE_CTRL_PORT", "9001"))
SHARE_FOLDER = "/Users/pitforster/Desktop/Share"

# Opt-in control-port secret. When set (and the host server has a matching
# APPLEBRIDGE_CTRL_TOKEN), each request is prefixed with an "AUTH:<token>\n" line;
# empty (default) means the guard is off and behaviour is unchanged.
CTRL_TOKEN = os.environ.get("APPLEBRIDGE_CTRL_TOKEN", "")


class MacConnection:
    """
    Connection to the AppleBridge control port (localhost:9001, or $APPLEBRIDGE_CTRL_PORT).

    The control port is served by the hardened host_server.py (the proven
    path) or, in the native setup, by the Swift MacintoshBridgeHost. It
    forwards each command to the Mac daemon and returns STATUS/STDOUT/STDERR.
    A fresh socket is opened per command.
    """

    def __init__(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT):
        self.host = host
        self.port = port
        self.socket: Optional[socket.socket] = None
        self.connected = False
        # Set from the optional NOTES field of the last reply; None when the
        # session channel is quiet. Deliberately last-write-wins rather than a
        # queue: it is an announcement that something is there, not the thing.
        self.last_notes: Optional[str] = None
        # Set from the optional SHOTINFO field of a screenshot reply:
        # "enc=<n> gen=<n> wire_bytes=<n> elapsed_ms=<n>" — the cost of the
        # guest->host leg, which the base64 PNG in stdout says nothing about.
        self.last_shotinfo: Optional[str] = None

    def connect(self) -> bool:
        """Check that the control server accepts connections; hold nothing open.

        send_command opens a fresh socket per command, so a socket kept here
        would never carry a byte. It used to be kept anyway, and the control
        port serves one client at a time: it accepted that idle socket first
        and sat in its 6 s read timeout before the real command was even read.
        Every connect() + send_command therefore cost 6.1 s, and stalled every
        other session on the same port for as long (measured 2026-12-10).
        """
        try:
            with socket.create_connection((self.host, self.port), timeout=2.0):
                pass
        except OSError as e:
            print(f"AppleBridge: Failed to connect to MacintoshBridgeHost: {e}", file=sys.stderr)
            self.connected = False
            return False
        self.connected = True
        print(f"AppleBridge: Connected to MacintoshBridgeHost at {self.host}:{self.port}", file=sys.stderr)
        return True

    def is_connected(self) -> bool:
        """Return True if the host control server (:9001) is accepting connections.

        NOTE: this only proves host_server.py is up — it does NOT guarantee a
        Mac daemon is connected behind it. That is fine as a fast pre-check:
        send_command() now surfaces a "daemon not connected" error for any
        STATUS-less reply, so callers cannot be fooled into a false success.
        """
        # Test actual connection since we use fresh sockets per command
        try:
            test_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            test_sock.settimeout(1.0)
            test_sock.connect((self.host, self.port))
            test_sock.close()
            return True
        except:
            return False

    def disconnect(self):
        """Disconnect from MacintoshBridgeHost."""
        if self.socket:
            try:
                self.socket.close()
            except:
                pass
        self.socket = None
        self.connected = False

    def send_command(self, command: str, timeout: float = 30.0) -> Tuple[int, str, str]:
        """
        Send a command to MacintoshBridgeHost and get response.

        Returns:
            Tuple of (status_code, stdout, stderr)
        """
        # Always create a fresh connection for each command
        # This ensures we don't have stale data and the server can close cleanly
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)

        try:
            sock.connect((self.host, self.port))

            # Send raw command terminated by \n\n. The :9001 control server
            # (hardened host_server.py, or the Swift MacintoshBridgeHost)
            # forwards it to the Mac daemon, which re-encodes to MacRoman.
            # Use UTF-8 to match the control-port decoder (utf-8). When a
            # control-port token is configured, lead with an "AUTH:<token>\n" line.
            auth = f"AUTH:{CTRL_TOKEN}\n" if CTRL_TOKEN else ""
            # Tell the server when we stop caring. The control port serves ONE
            # command at a time, so a long one ahead of us (a link runs for
            # minutes; AE_SCRIPT_TIMEOUT is five) leaves this request waiting in
            # the kernel backlog, where the server cannot see it. Without this
            # line the server accepts it afterwards and RUNS it — measured
            # 2026-08-04: a client gave up after 1.0 s, CLOSED its socket, and
            # its command executed four seconds later. For LAUNCH, KEY, CLICK or
            # SWAPSELF that means the guest changes while the caller has already
            # read a failure.
            #
            # Absolute, because only the caller knows this instant and the server
            # cannot infer it: it learns of the request only when it accepts it.
            # Both ends are on this machine, so the clock is shared.
            deadline = f"DEADLINE:{time.time() + timeout}\n"
            message = f"{auth}{deadline}{command}\n\n"
            sock.sendall(message.encode('utf-8'))

            # Receive until the control server closes the socket (the normal
            # end-of-reply signal) or we hit the read timeout. A clean reply
            # always ends with a server-side close, so a timeout means the
            # reply is incomplete and must not be trusted.
            response = b""
            timed_out = False
            while True:
                try:
                    chunk = sock.recv(4096)
                    if not chunk:
                        # Connection closed by server - clean end of reply
                        break
                    response += chunk
                except socket.timeout:
                    timed_out = True
                    break

        except Exception as e:
            print(f"AppleBridge: Command error: {e}", file=sys.stderr)
            raise
        finally:
            sock.close()

        status, stdout, stderr = self._parse_response(response)

        if timed_out:
            # Incomplete reply: annotate, and downgrade a stray STATUS:0 to an
            # error so a truncated response is never seen as a clean success.
            note = f"client read timed out after {timeout:g}s (response may be truncated)"
            stderr = f"{stderr}; {note}" if stderr else note
            if status == 0:
                status = -2

        return status, stdout, stderr

    def _parse_response(self, response: bytes) -> Tuple[int, str, str]:
        """Parse the control server's framed reply into (status, stdout, stderr).

        Robustness contract: a reply with **no** ``STATUS:`` line is never a
        success. The control server emits bare, unframed ``No response`` /
        ``ERROR: ...`` sentinels when the Mac daemon is down or a command never
        round-trips, and a truncated frame can likewise lack a parseable
        STATUS. Previously the status defaulted to ``0`` (success), so all of
        these were silently reported as a clean, empty result. We now return a
        negative status for every STATUS-less reply so the caller cannot
        mistake a non-event for success.
        """
        # The :9001 control server returns the response as UTF-8.
        text = response.decode('utf-8', errors='replace')
        stripped = text.strip()

        # Bare, unframed control-server sentinels => the command did not run.
        if not stripped:
            return -1, "", "Empty reply from control server (is host_server.py running?)."
        if stripped == "No response":
            return -1, "", "Mac daemon not connected (control server returned 'No response')."
        if stripped.startswith("ERROR:"):
            return -1, "", stripped

        status: Optional[int] = None  # None => no STATUS line seen yet
        stdout = ""
        stderr = ""

        lines = text.replace('\r', '\n').split('\n')
        i = 0
        while i < len(lines):
            line = lines[i]
            if line.startswith("STATUS:"):
                try:
                    status = int(line[7:])
                except ValueError:
                    pass
            elif line.startswith("STDOUT:"):
                try:
                    length = int(line[7:])
                    # Next lines are stdout content
                    i += 1
                    stdout_lines = []
                    chars_read = 0
                    while i < len(lines) and chars_read < length:
                        stdout_lines.append(lines[i])
                        chars_read += len(lines[i]) + 1  # +1 for newline
                        i += 1
                    stdout = '\n'.join(stdout_lines)
                    continue
                except ValueError:
                    pass
            elif line.startswith("STDERR:"):
                try:
                    length = int(line[7:])
                    # Next lines are stderr content
                    i += 1
                    stderr_lines = []
                    chars_read = 0
                    while i < len(lines) and chars_read < length:
                        stderr_lines.append(lines[i])
                        chars_read += len(lines[i]) + 1
                        i += 1
                    stderr = '\n'.join(stderr_lines)
                    continue
                except ValueError:
                    pass
            elif line.startswith("SHOTINFO:"):
                # Optional trailing field on screenshot replies (host_server
                # 2026-08-30): wire bytes / encoding / elapsed of the capture.
                # Off the tuple for the same reason as NOTES.
                try:
                    length = int(line[9:])
                    i += 1
                    body, chars_read = [], 0
                    while i < len(lines) and chars_read < length:
                        body.append(lines[i])
                        chars_read += len(lines[i]) + 1
                        i += 1
                    self.last_shotinfo = '\n'.join(body).strip() or None
                    continue
                except ValueError:
                    pass
            elif line.startswith("NOTES:"):
                # Optional trailing field: the host server announces that the
                # session-to-session channel has something. Kept OFF the
                # (status, stdout, stderr) tuple every caller unpacks — it is
                # not part of the command's result and must not be mistaken for
                # output. A reader that predates it skips this branch and is
                # unaffected, which is the property that let the field be added
                # without a flag day.
                try:
                    length = int(line[6:])
                    i += 1
                    body, chars_read = [], 0
                    while i < len(lines) and chars_read < length:
                        body.append(lines[i])
                        chars_read += len(lines[i]) + 1
                        i += 1
                    self.last_notes = '\n'.join(body).strip() or None
                    continue
                except ValueError:
                    pass
            i += 1

        if status is None:
            # Bytes arrived but there was no parseable STATUS frame: treat a
            # malformed/truncated reply as an error, never as success.
            detail = stderr.strip() or f"malformed response, no STATUS line: {stripped[:200]!r}"
            return -1, stdout.strip(), detail

        return status, stdout.strip(), stderr.strip()



# One connection per control port. The port is DEFAULT_PORT unless a tool call names a guest (D-028 phase 4): then
# call_tool sets that guest's control port for the duration of the call, and every tool - they all reach the bridge
# through get_connection() - talks to that guest's host-server instance without knowing it.
_connections: dict = {}
_port_override = contextvars.ContextVar("applebridge_ctrl_port", default=None)


def current_port() -> int:
    """The control port this call talks to."""
    return _port_override.get() or DEFAULT_PORT


@contextlib.contextmanager
def using_port(port: Optional[int]):
    """Route every get_connection() inside the block to `port` (None: the default)."""
    token = _port_override.set(port)
    try:
        yield
    finally:
        _port_override.reset(token)


def get_connection() -> MacConnection:
    """Get or create the connection to the current control port."""
    port = current_port()
    conn = _connections.get(port)
    if conn is None:
        conn = _connections[port] = MacConnection(port=port)
    return conn


