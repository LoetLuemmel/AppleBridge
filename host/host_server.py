#!/usr/bin/env python3
"""
AppleBridge Host Server (hardened)

Mac daemon connects OUT to this server on <configured host IP>:9000 (reversed
architecture due to NAT). Local control clients (send_command.py, build.py,
the MCP layer) connect to localhost:9001 and get one command executed per
connection.

Hardening over the original (host-only, no 68k daemon changes):
  * Accept-LOOP: bind :9000 / :9001 once, then re-accept the Mac daemon
    automatically whenever it drops. No more manual server restarts — the
    daemon's 30s auto-reconnect is picked up on its own.
  * Disconnect detection: a dead Mac socket is distinguished from a command
    timeout; on disconnect we close the socket and wait for re-accept.
  * Anti-desync drain: stale/late bytes (e.g. a Link reply that arrived after
    its timeout) are discarded before the next command, so responses can't
    shift by one frame.
  * Adaptive timeouts: long for Link/SC/Asm/Make/DumpFile, short otherwise.
  * Structured, unbuffered logging to stderr + /tmp/applebridge_server.log.

NOTE: the daemon dials the IP= in its own prefs. Large responses
(>64 KB, up to a 4 MB cap) are now streamed by the daemon from a dynamically
allocated handle and read here by their declared STDOUT:<len> (length-framing,
already content-agnostic) — no per-response size limit on this side.
"""
import base64
import errno
import hmac
import datetime
import json
import os
import queue
import re
import select
import socket
import sys
import threading
import time

import screenshot_decode  # stdlib-only raw-pixmap -> PNG (runs under /usr/bin/python3)
import macbinary          # stdlib-only fork split/join for READFILE packaging
try:
    import bridge_doctor  # stdlib-only cross-layer stack diagnosis (DOCTOR verb)
except ImportError:       # deployed copy predating the module: degrade, don't die
    bridge_doctor = None
try:
    import guest_input    # drive the guest's REAL mouse (HOSTCLICK/HOSTMENU verbs)
except ImportError:       # deployed copy predating the module: degrade, don't die
    guest_input = None
try:                      # ask the SYSTEM for a screenshot (we may not take one)
    import system_shot
except Exception:         # pragma: no cover
    system_shot = None

try:                      # session-to-session channel, for the MACSTATUS counters
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
    import notes
except Exception:         # deployed copy predating it, or an unreadable channel
    notes = None

import host_config                 # where the host's own address comes from (R1)
import update_check                # "a newer AppleBridge exists" -> NOTIFY (0.8d61)

# Resolved, never hardcoded: APPLEBRIDGE_HOST_IP -> host/local.env -> 0.0.0.0.
# A literal here was correct on exactly one machine and produced an unreadable
# Errno 49 everywhere else. See host_config.py and docs/INSTALLER_REQUIREMENTS.md.
HOST_INTERFACE, HOST_INTERFACE_SOURCE = host_config.resolve_host_ip()
# n guests, one hub (D-028, 2026-10-26): each guest dials its own daemon port, set in its prefs (TCPPORT=) and here.
# 9000 stays the default, so a single-guest setup and every daemon without TCPPORT= are unchanged.
HOST_PORT = int(os.environ.get("APPLEBRIDGE_DAEMON_PORT", "9000"))   # Mac daemon connects to this
# The name this instance's guest must report in its HELLO reply (NAME= in its prefs). A guest on the wrong port
# would otherwise be served as another guest while every indicator reads healthy (D-028). Empty = no check.
GUEST_NAME = os.environ.get("APPLEBRIDGE_GUEST_NAME", "").strip()
# A second instance serves a guest on ANOTHER machine (2026-10-01: the 2013 MacBook's guest dialled a second address of
# this Mac — its single Wi-Fi NIC cannot reach a server on the 2013 itself, D-015; that address must be real, D-027). Each instance needs its own control port
# and log; the defaults are the one-instance values every client assumes.
CONTROL_PORT = int(os.environ.get("APPLEBRIDGE_CTRL_PORT", "9001"))   # local control clients connect to this
LOG_PATH = os.environ.get("APPLEBRIDGE_LOG", "/tmp/applebridge_server.log")
# The HOST* verbs act on THIS Mac (its real mouse, its screen, its emulator window). For a guest that runs elsewhere
# they would click the LOCAL guest instead — so such an instance refuses them.
REMOTE_GUEST = os.environ.get("APPLEBRIDGE_REMOTE_GUEST", "") == "1"

# Adaptive timeouts (seconds), chosen by the command's first token.
# Includes the large-output readers (catenate/files/print) so big file reads
# and listings get the long transfer budget instead of truncating at 15s —
# mac_read_file uses Catenate and mac_list_files uses Files.
LONG_CMDS = {
    "link", "ilink", "sc", "scpp", "asm", "make",
    "dumpobj", "dumpfile", "rez", "derez", "lib", "duplicate",
    "catenate", "files", "print",
}
DEFAULT_TIMEOUT = 15.0
FIND_TIMEOUT = 60.0    # FIND (0.8d86): the daemon answers within ~40 s, partial if need be
TREE_TIMEOUT = 120.0   # TREE, walked in the guest (0.8d53): the daemon answers
                       # within ~45 s (plain: stops; /D: goes on in the background)
LONG_TIMEOUT = 240.0   # multi-MB transfers (large DumpFile/Catenate) over OT
WRITEFILE_SLICE = 65536    # put_file sends its frame in slices of this size ...
WRITEFILE_STALL_S = 60.0   # ... and gives up when one slice cannot leave in this long (the daemon's own stall clock is 30 s)
SCREENSHOT_TIMEOUT = 30.0   # full-screen pixmap transfer + decode
# NBP always runs its full retry window before answering (it cannot know when
# the last reply has arrived), so the daemon needs ~3 s of protocol time before
# it sends anything. Budget well above that so a busy zone can't look like a
# timeout.
NBP_TIMEOUT = 20.0
# Mounting talks to a file server over AppleTalk (name lookup, login, volume
# open), so it needs more room than a local File Manager call.
AFP_TIMEOUT = 45.0

# AESEND addresses ANY application, not just the ToolServer we own, so the wait
# is bounded on both sides and the DAEMON's bound is the shorter one — it is the
# side that must let the guest go. These two mirror AE_SEND_DEFAULT_TIMEOUT and
# AE_SEND_MAX_TIMEOUT in mac/include/applebridge.h; tests/test_native_verbs.py
# checks they still agree.
AE_SEND_DEFAULT_TIMEOUT_TICKS = 1800    # 30 s — the daemon's default when we send no bound
AE_SEND_MAX_TIMEOUT_TICKS = 10800       # 180 s — the daemon clamps to this; asking for more is a lie
AE_SEND_READ_MARGIN = 15.0              # seconds of round-trip room on top of the daemon's bound

# Resynchronisation after an abandoned read. The daemon link is PERSISTENT, so a
# timed-out read does not merely fail its own command: the rest of that reply is
# still coming, and the next command reads it instead of its own answer. Every
# reply after that is one behind, which surfaces as nonsense — a LISTDIR that
# returns ten bytes, a screenshot answered by STATUS:-1, a WRITEFILE reporting
# "Invalid command format". Measured on a Macintosh SE/30, 2026-07-28: 117
# unparseable requests reached the daemon in one three-minute window.
#
# The old `_drain()` was non-blocking, so it removed only what had ALREADY
# arrived and missed exactly the reply still in flight. After an abandoned read
# the drain therefore WAITS for the late bytes, discards them, and says whose
# reply they were. If they keep coming past the budget the link is dropped
# instead: a stream that cannot be realigned gives every later command a wrong
# answer, and the daemon redials with a clean one within about a minute.
# Opt-in frame tracing: APPLEBRIDGE_FRAME_DEBUG=1 logs every recv boundary and
# the length-framed breakdown of each reply. Added because the SE/30's desync
# left ten bytes behind with NO timeout logged, and the ordinary log could not
# say which branch of the reader had returned early — "the log gives no hint" is
# the point at which instrumentation stops being optional.
FRAME_DEBUG = os.environ.get("APPLEBRIDGE_FRAME_DEBUG") == "1"

RESYNC_QUIET = 0.4      # seconds of silence that mean the late reply has all arrived
RESYNC_BUDGET = 3.0     # seconds to spend realigning before dropping the link
# A late reply that has not even STARTED may mean the daemon has not read the
# request yet. Raw verbs travel without a terminator and the daemon takes one
# request per recv, so the next request would land in the same buffer and the
# daemon would see one unknown verb: "STAT" + "CORE" read as "STATCORE", one
# "Invalid command format" for two requests, and the CORE caller got it.
# Measured three times on a Macintosh SE/30 right after a reboot, 2026-12-10
# (the daemon chain-launching ToolServer read the STAT ~7 s after it was sent).
# So before anything new is sent, wait this long for the first late byte; if
# none comes the link is dropped and the daemon redials with a clean stream.
RESYNC_FIRST_BYTE = 8.0

# Application-level heartbeat (design: /applebridge/designing-an-application-level-heartbeat/).
# The host is the ACTIVE party: during idle it PINGs the daemon every
# HEARTBEAT_INTERVAL s so the daemon's passive last-RX watchdog stays fed and so
# the host itself notices a dead/replaced daemon connection (the MACNAT path does
# not reliably deliver FIN/RST). The daemon's watchdog threshold (~30 s) must stay
# well above this interval. A missing PONG is read-bounded by HEARTBEAT_TIMEOUT;
# HEARTBEAT_MAX_MISS consecutive misses tear the connection down so the loop
# re-accepts (e.g. the daemon reconnected with a fresh socket).
HEARTBEAT_INTERVAL = 10.0   # seconds of link idle before emitting a PING
HEARTBEAT_TIMEOUT = 4.0     # bounded read for the PONG (must not hang the loop)
HEARTBEAT_MAX_MISS = 2      # consecutive unanswered PINGs -> declare disconnected

# How long one pass of the control loop waits for a Mac daemon to turn up before
# going back to serving :9001. Short enough that the control port keeps its ~1 s
# responsiveness while the emulator is down, long enough not to spin the CPU.
MAC_ACCEPT_POLL = 0.5

# --- Protocol v0.2 (see docs/PROTOCOL_v0.2.md) -------------------------------
# Version negotiation + bounded reads ship HOST-side first and are fully
# backward compatible: the currently deployed v0.1 daemon answers the HELLO
# probe with an ordinary "Invalid command format" framed error (no ABVERSION),
# which we read as "legacy peer" and then behave exactly as before.
#
# Auth (the token + digest below) is DORMANT in this PR: the plumbing and its
# unit tests are here, but no daemon verifies it yet, and the host neither
# checks the daemon's PROOF nor sends AUTH2 — that is PR3. When AUTH_TOKEN is
# set we do send a real nonce in HELLO so a future v0.2 daemon can prove the
# token, but nothing gates command flow on it here.
AB_PROTOCOL_VERSION = 2
HELLO_TIMEOUT = 4.0
# A retry gets a longer bound: the first attempt may simply have been
# outrun by a 68030 over MacTCP, where a reply after 4 s is normal.
HELLO_RETRY_FACTOR = 3
# Reject any peer-declared payload length above this BEFORE reading/allocating,
# so a corrupt or hostile length can neither hang a reader nor exhaust memory.
# Matches the guest's MAX_FILE_BYTES / MAX_DYNAMIC_RESPONSE ceilings.
MAX_DECLARED = 8 * 1024 * 1024
# Cap a single control-port (:9001) request; generous enough for a base64'd
# mac_put_file, bounded so a local client can't stream unbounded into memory.
MAX_CTRL_REQUEST = 12 * 1024 * 1024
# Opt-in shared secret: auth runs only when BOTH sides set one. Read from the
# environment, never a file in the TCC-protected repo. Empty -> auth skipped.
AUTH_TOKEN = os.environ.get("APPLEBRIDGE_TOKEN", "").encode("utf-8")

# Opt-in guard for the LOCAL control port (:9001) — a separate trust boundary from
# the wire auth above (which guards the daemon<->host link). The port is loopback-
# only, so this defends against *other local processes/users* on the same host. When
# APPLEBRIDGE_CTRL_TOKEN is set, a control client must prefix its request with an
# "AUTH:<token>\n" line; when unset (default) the port is open and behaviour is
# unchanged. Independent of APPLEBRIDGE_TOKEN so either boundary can be guarded alone.
CTRL_TOKEN = os.environ.get("APPLEBRIDGE_CTRL_TOKEN", "").encode("utf-8")

# --- Serial transport (Phase 5 reach; see docs/SERIAL_TRANSPORT.md) ----------
# When APPLEBRIDGE_SERIAL names a device, the host serves the daemon over a serial
# line instead of the TCP :9000 accept — for Ethernet-less machines and the pty
# test harness. The :9001 control port and all framing/dispatch are unchanged.
SERIAL_DEVICE = os.environ.get("APPLEBRIDGE_SERIAL") or None
SERIAL_BAUD = int(os.environ.get("APPLEBRIDGE_BAUD", "9600"))
# Optional send pacing for a guest whose serial input buffer is small (see
# SerialConn.sendall). 0 = disabled: one write, full line rate.
SERIAL_CHUNK = int(os.environ.get("APPLEBRIDGE_SERIAL_CHUNK", "0"))
SERIAL_GAP = float(os.environ.get("APPLEBRIDGE_SERIAL_GAP", "0.015"))

# Opened by main(), not at import: every program that imports this module - the test suite, a tool reusing a helper -
# used to append to the RUNNING server's log. Test fixtures wrote "Mac disconnected: screenshot delta without base" into
# /tmp/applebridge_server.log nine times on 2026-10-26 and were read as a real link drop; bridge_doctor reads the last
# HELLO name from that same file. Until main() runs, log() goes to stderr only.
_logf = None


def frame_stdout_bytes(text):
    """(status, stdout bytes) of a framed response decoded as MacRoman, or (None, b"") for anything else.

    STDOUT is cut by its DECLARED length, never by a terminator: a picture is binary and holds every byte value,
    CR and LF included. MacRoman maps all 256 bytes one to one, so encoding the text again gives the bytes the
    daemon sent (CLIPGET:<type>, 0.8d74)."""
    def _line(s, i):
        cr, lf = s.find("\r", i), s.find("\n", i)
        ends = [x for x in (cr, lf) if x >= 0]
        j = min(ends) if ends else len(s)
        return s[i:j], j + 1
    if not text or not text.startswith("STATUS:"):
        return None, b""
    head, i = _line(text, 0)
    out_hdr, i = _line(text, i)
    try:
        status = int(head.split(":", 1)[1].strip())
        n = int(out_hdr.split(":", 1)[1].strip() or 0)
    except (ValueError, IndexError):
        return None, b""
    return status, text[i:i + n].encode("mac_roman")


def _framed_failure(text):
    """'<status> <stderr>' if a framed response reports failure, else None.

    The response frame carries both the code and the daemon's own explanation,
    and until 0.8d31 the host discarded both — a failed command was visible in
    the log only as a request with no matching outcome. Returns None for a
    success or for anything that is not a STATUS frame, so callers can log
    unconditionally without adding noise to the normal path.
    """
    # Line endings are NOT uniform inside one frame: classic-Mac C maps '\n' to
    # CR and '\r' to LF, so the daemon emits STATUS/STDOUT terminated by CR and
    # STDERR's length by LF. Splitting on CR alone found the code and silently
    # dropped the explanation — which is the half worth logging.
    def _split1(s):
        cr, lf = s.find("\r"), s.find("\n")
        i = min(x for x in (cr, lf) if x >= 0) if (cr >= 0 or lf >= 0) else -1
        return (s, "") if i < 0 else (s[:i], s[i + 1:])

    if not text.startswith("STATUS:"):
        return None
    head, rest = _split1(text)
    try:
        status = int(head.split(":", 1)[1].strip())
    except (ValueError, IndexError):
        return None
    if status == 0:
        return None
    detail = ""
    if "STDERR:" in rest:
        nstr, body = _split1(rest.split("STDERR:", 1)[1])
        try:
            n = int(nstr.strip())
        except ValueError:
            n = 0
        if n > 0:
            detail = body[:n]
    return f"STATUS:{status}" + (f" {detail.strip()[:160]}" if detail else "")


# The control-port verbs, derived ONCE so the hint below cannot drift from the
# dispatch above it. A hint that lists the wrong verbs is worse than none: it
# reads as authoritative and sends the caller somewhere else again.
def guest_front_app(server, ask=None):
    """Which application owns the GUEST's menu bar right now. -> name or None.

    A different question from the host's frontmost app, and confusing the two
    cost the parallel session a measurement on 2026-08-05: `HOSTMENU` brings the
    EMULATOR forward (so the host side was right), but inside the guest the
    front application was the Finder, not the THINK Project Manager. The gesture
    hit the correct window and the wrong program's menu bar — and opened a Finder
    window on MeinMac instead of a project.

    Its own summary: *check the foreground before every mouse gesture, do not
    assume it*. That check has to be asked of the guest, and `PROCLIST` already
    answers it — the last column is the front flag.
    """
    # send_RAW, not send_command. A native daemon verb goes raw; send_command
    # wraps it in `COMMAND:`, which is the MPW path — so "PROCLIST" was handed
    # to ToolServer, which swallowed it and answered STATUS:0 with an empty
    # body. The guard then reported "(None does)" and would have refused a
    # CORRECT expectation just as readily.
    #
    # Same shape as the two AESEND dialects the parallel session hit the same
    # day: one string, two senders, two meanings — and the wrong one fails
    # QUIETLY, because an unrouted verb is a perfectly good MPW no-op.
    reply = (ask or server.send_raw)("PROCLIST/Q")   # /Q: a probe, not shown on the console
    if not reply:
        log("guest_front_app: PROCLIST returned nothing")
        return None
    body = reply.replace("\r", "\n")
    for line in body.split("\n"):
        parts = line.split("\t")
        if len(parts) >= 9 and parts[8].strip() == "1":
            return parts[0].strip()
    # Say WHY nothing was found. The first version returned a bare None, and the
    # refusal it produced read "(None does)" — which names no cause and would
    # reject a CORRECT expectation just as readily. A guard that cannot say what
    # it saw is a guard nobody can debug.
    log(f"guest_front_app: no front flag in {len(reply)}B reply: {reply[:120]!r}")
    return None


def hostshot_reply(region=None, capture=None, read=None):
    """The host screen as a framed base64 PNG, or a framed refusal.

    Split out of the dispatch so it can be tested without a socket, and so the
    ONE thing that must never happen here is visible in one place: a capture
    that produced nothing must not come back as an empty success. `screencapture`
    exits 0 and writes a perfectly valid file even when it saw no windows, so
    "the command worked" is not evidence — the same class as `Exists` answering
    true after a failed link.

    `region` is in GUEST coordinates; guest_input maps it. Both injectable, so
    the tests never touch the real screen.
    """
    import tempfile
    if guest_input is None:
        msg = "guest_input is not importable on this host"
        return f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(msg)}\r{msg}\r\r"
    path = os.path.join(tempfile.gettempdir(), "applebridge_hostshot.png")
    try:
        if capture is not None:
            capture(path, region)
        elif system_shot is not None:
            # THE point of this verb, and the reason it works at all now.
            # `guest_input.capture` runs screencapture in THIS process, and a
            # background process has no window server connection: measured
            # 2026-08-05, it returns the desktop picture with every window
            # missing, exit 0, right dimensions, and no permission fixes it.
            # `system_shot` posts the system hotkey instead and lets macOS's own
            # screenshot component do the work — input reaches the visible
            # session from here even though capture does not.
            shot, shared, share_why = system_shot.capture("applebridge_hostshot.png")
            log(f"HOSTSHOT share: {shared or ('NOT written — ' + str(share_why))}")
            png = (read or _read_bytes)(shot)
            log(f"HOSTSHOT via system hotkey -> {shot}")
            b64 = base64.b64encode(png).decode("ascii") if png else ""
            if not png:
                m = "the system screenshot produced no bytes"
                return f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(m)}\r{m}\r\r"
            return f"STATUS:0\rSTDOUT:{len(b64)}\r{b64}\rSTDERR:0\r\r"
        else:
            guest_input.capture(path, region)
        png = (read or _read_bytes)(path)
    except Exception as exc:                       # refusal or capture failure
        msg = f"host screenshot failed: {exc}"
        log(f"HOSTSHOT failed: {exc}")
        return f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(msg)}\r{msg}\r\r"
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    if not png:
        # Nothing on disk is not "an empty screen", it is a failed capture.
        msg = "host screenshot produced no bytes"
        log("HOSTSHOT: capture produced no bytes")
        return f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(msg)}\r{msg}\r\r"
    b64 = base64.b64encode(png).decode("ascii")
    log(f"HOSTSHOT -> {len(png)}B PNG ({len(b64)}B base64)"
        + (f" region={region}" if region else ""))
    return f"STATUS:0\rSTDOUT:{len(b64)}\r{b64}\rSTDERR:0\r\r"


def _read_bytes(path):
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return b""


# Capabilities a client must not assume from the daemon build alone (MACSTATUS hostfeat=).
HOST_FEATURES = ("cliptype", "setclock", "memread", "core", "trace", "find", "crash", "typesecret")

ROUTED_VERBS = ("PING", "STATUS-via-mac_status", "DISKINFO", "LISTDIR", "MONITOR",
                "HOSTSHOT", "HOSTKEY:", "KEYSTAT",
                "PROCLIST", "SCREENSHOT", "NBPLOOK", "AFPMOUNT", "AFPUNMOUNT",
                "CLIPGET", "CLIPSET", "LAUNCH:", "QUIT:", "KEY:", "TYPE:", "TYPES:",
                "CLICK:", "REBOOT", "SHUTDOWN", "SWAPSELF", "QUITDAEMON",
                "DELETE:", "MKDIR:", "TREE:", "TREE/", "NOTIFY:", "SETCLOCK:",
                "PTRPLAY:", "PTRSTAT", "PTRSTOP", "MEMREAD:", "CORE", "TRACE:", "HANGKILL",
                "FIND:", "CRASH")


def looks_like_verb(cmd):
    """True for a single ALL-CAPS token, i.e. something typed AS a verb.

    Deliberately narrow: an MPW command line (`Files -l :bin:`, `SC main.c`)
    has spaces and lower case, so it never trips this. `MENUTREE`, `STAT` and
    `STATUS` all do — which is the whole point.
    """
    head = (cmd or "").split(":", 1)[0].strip()
    return bool(head) and head.isupper() and " " not in head and head.isalnum()


def redact_secrets(text):
    """Mask the password in an AFP-shaped request before it is logged.

    AFPMOUNT carries `zone:server:volume:user:password[:uam]`, so everything
    from the 4th colon on is sensitive. Matching on the "AFP" prefix rather
    than the exact verb is deliberate: the routed verbs never reach the verbatim
    logger, so what DOES arrive here is a typo — exactly the case that would
    otherwise write a real password into a long-lived log file.
    """
    # TYPES: is TYPE: for a secret (a password typed into a dialog, 2026-12-18): nothing after the verb is logged.
    if text.startswith("TYPES:"):
        return "TYPES:***"
    if not text.startswith("AFP"):
        return text
    parts = text.split(":")
    if len(parts) <= 4:
        return text
    return ":".join(parts[:4]) + ":***"


def afp_log_label(cmd):
    """The log line for an AFP verb — never the request itself.

    AFPMOUNT's 5th field is a password, so the label names only WHERE the mount
    goes (server:volume). Keeping this a function rather than an f-string in the
    dispatcher is what makes it testable: a regression here writes credentials
    into a long-lived log file, which no live test would notice.
    """
    f = cmd.split(":")
    if cmd.startswith("AFPMOUNT:"):
        return "AFPMOUNT " + (":".join(f[2:4]) if len(f) > 3 else "?")
    if cmd.startswith("AFPUNMOUNT:"):
        return "AFPUNMOUNT " + cmd[len("AFPUNMOUNT:"):]
    return cmd.split()[0] if cmd else "?"


class SerialConn:
    """A socket-like wrapper over a raw serial fd, so AppleBridgeServer can drive a
    serial daemon link with the exact recv / sendall / settimeout / setblocking /
    close surface it already uses for TCP. Raw 8-N-1 at the chosen baud; select()
    supplies the timeout and non-blocking semantics the framing readers expect.
    stdlib-only (os + termios + select), matching the host's no-dependency rule."""

    def __init__(self, device, baud):
        self.device = device
        self._timeout = None
        self._blocking = True
        self.fd = os.open(device, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        self._configure(baud)

    def _configure(self, baud):
        import termios
        speed = getattr(termios, "B%d" % baud, None)
        if speed is None:
            raise ValueError("unsupported baud %r" % baud)
        a = termios.tcgetattr(self.fd)   # [iflag, oflag, cflag, lflag, ispeed, ospeed, cc]
        a[0] = 0                          # iflag: raw (no CR/LF xlate, no flow ctl)
        a[1] = 0                          # oflag: raw
        a[3] = 0                          # lflag: raw (no echo, no canonical mode)
        cflag = a[2]
        cflag &= ~(termios.PARENB | termios.CSTOPB | termios.CSIZE)
        cflag |= termios.CS8 | termios.CREAD | termios.CLOCAL   # 8-N-1, rx on, ignore modem lines
        a[2] = cflag
        a[4] = speed                      # ispeed
        a[5] = speed                      # ospeed
        a[6][termios.VMIN] = 0
        a[6][termios.VTIME] = 0
        termios.tcsetattr(self.fd, termios.TCSANOW, a)
        try:
            termios.tcflush(self.fd, termios.TCIOFLUSH)
        except OSError:
            pass

    def settimeout(self, t):
        self._timeout = t

    def setblocking(self, flag):
        self._blocking = bool(flag)

    def recv(self, n):
        """Match socket.recv: bytes on data, b'' if the peer/pty closed. Raises
        BlockingIOError when non-blocking and idle (so _drain sees a healthy idle
        link) and socket.timeout when a bounded blocking read expires."""
        if not self._blocking:
            r, _, _ = select.select([self.fd], [], [], 0)
            if not r:
                raise BlockingIOError()
            return os.read(self.fd, n)
        deadline = None if self._timeout is None else time.monotonic() + self._timeout
        while True:
            wait = None if deadline is None else max(0.0, deadline - time.monotonic())
            r, _, _ = select.select([self.fd], [], [], wait)
            if not r:
                raise socket.timeout()
            try:
                return os.read(self.fd, n)
            except BlockingIOError:
                continue

    def sendall(self, data):
        """Write, optionally PACED so the guest's input buffer cannot overrun.

        The classic Serial Manager's default input buffer is 64 bytes. A guest
        that has not installed a bigger one (every daemon before 0.8d28) loses
        bytes SILENTLY when the host streams a large payload at line rate — an
        8 KB file arrived with the right length and the wrong contents. The host
        is the only party that can throttle, so a paced write is what lets a
        FIXED daemon be deployed over a link that is still broken.

        Off by default (chunk 0 = one write, full speed). Set
        APPLEBRIDGE_SERIAL_CHUNK (bytes) and APPLEBRIDGE_SERIAL_GAP (seconds) to
        enable — e.g. 64 / 0.015 keeps a 64-byte-buffer guest fed just under
        wire rate at 57600."""
        mv = memoryview(data)
        chunk = SERIAL_CHUNK
        while mv:
            _, w, _ = select.select([], [self.fd], [], self._timeout)
            if not w:
                raise socket.timeout()
            piece = mv[:chunk] if chunk else mv
            try:
                sent = os.write(self.fd, piece)
            except BlockingIOError:
                continue
            mv = mv[sent:]
            if chunk and mv and SERIAL_GAP:
                time.sleep(SERIAL_GAP)     # let the guest drain before the next burst

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


def fnv1a64(data):
    """FNV-1a 64-bit hash -> 16 lowercase hex chars. Small and table-free, so
    the 68K daemon can compute the identical value in a few lines of C. This is
    the auth digest primitive (obfuscation-grade, docs/PROTOCOL_v0.2.md §2); the
    ab_digest() seam lets a compact SHA-1 replace it later with no wire change."""
    h = 0xcbf29ce484222325
    for b in bytes(data):
        h ^= b
        h = (h * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return f"{h:016x}"


def ab_digest(nonce, token):
    """Auth proof = H(nonce || token), nonce/token as bytes -> 16 hex chars."""
    return fnv1a64(bytes(nonce) + bytes(token))


# The three things an absent ABVERSION can mean. Collapsing them is what made a
# slow peer look like an old one: see classify_hello_reply.
HELLO_V2, HELLO_LEGACY, HELLO_SILENT, HELLO_STALE = "v2", "legacy", "silent", "stale"


def classify_hello_reply(resp):
    """Which of FOUR things happened, not which of two.

    `parse_hello_reply` answers "v1" for anything without an `ABVERSION:` token,
    which folds three different events into one verdict:

      * a genuine v0.1 daemon, which replies `Invalid command format`
      * NO reply inside the deadline
      * somebody ELSE's reply — the link is a frame behind

    On real hardware the third one happens routinely and is the reason this
    exists. The host sends a priming PING after accept and deliberately discards
    its reply, because the first packet over a fresh connection is often corrupt.
    But if that PING *times out* rather than being read, nothing is discarded:
    the reply is still in flight, `_drain()` finds nothing to remove, and the
    HELLO read then collects `STATUS:0…PONG…` — no ABVERSION, so "legacy v1".

    Observed on a Macintosh SE/30 over MacTCP, 2026-07-28: the same daemon that
    had negotiated **v2** minutes earlier was reported legacy on the next
    connect. A version verdict that depends on timing is not a verdict.

    It is not cosmetic. With a token configured the host requires v2 + FEAT=auth
    and drops the link otherwise, fail-closed — so authentication on that machine
    would have looped forever while the log blamed an old daemon.
    """
    if not resp:
        return HELLO_SILENT
    if "ABVERSION:" in resp:
        return HELLO_V2
    if "Invalid command format" in resp:
        return HELLO_LEGACY
    return HELLO_STALE


def parse_hello_reply(resp):
    """Parse a daemon HELLO reply -> (version, feat_set, nonce, proof).

    A v0.2 daemon advertises 'ABVERSION:<n>;FEAT=<csv>;NONCE=<hex>;PROOF=<hex>'
    inside the STDOUT of an ordinary STATUS frame. Anything without an
    'ABVERSION:' token -> (1, set(), '', '') i.e. a legacy (v0.1) peer."""
    if not resp:
        return (1, set(), "", "")
    idx = resp.find("ABVERSION:")
    if idx < 0:
        return (1, set(), "", "")
    line = resp[idx:]
    for term in ("\r", "\n"):
        c = line.find(term)
        if c >= 0:
            line = line[:c]
    version, feat, nonce, proof = 1, set(), "", ""
    for f in line.split(";"):
        if f.startswith("ABVERSION:"):
            try:
                version = int(f[len("ABVERSION:"):])
            except ValueError:
                version = 1
        elif f.startswith("FEAT="):
            feat = set(x for x in f[len("FEAT="):].split(",") if x)
        elif f.startswith("NONCE="):
            nonce = f[len("NONCE="):]
        elif f.startswith("PROOF="):
            proof = f[len("PROOF="):]
    return (version, feat, nonce, proof)


def parse_hello_build(resp):
    """-> the build a daemon reports in its HELLO reply (';BUILD=0.8d61', daemon 0.8d61+), or '' if none."""
    idx = (resp or "").find("ABVERSION:")
    if idx < 0:
        return ""
    line = resp[idx:].split("\r")[0].split("\n")[0]
    for f in line.split(";"):
        if f.startswith("BUILD="):
            return f[len("BUILD="):].strip()
    return ""


def update_check_enabled():
    """APPLEBRIDGE_UPDATE_CHECK from the environment, else host/local.env; on by default."""
    if "APPLEBRIDGE_UPDATE_CHECK" in os.environ:
        return update_check.enabled()
    return update_check.enabled(host_config.read_local_env())


def parse_hello_name(resp):
    """-> the guest name a daemon reports in its HELLO reply (';NAME=<name>', daemon 0.8d48+), or '' if none.

    Kept apart from parse_hello_reply so its 4-tuple - and every caller - stays as it is."""
    idx = (resp or "").find("ABVERSION:")
    if idx < 0:
        return ""
    line = resp[idx:].split("\r")[0].split("\n")[0]
    for f in line.split(";"):
        if f.startswith("NAME="):
            return f[len("NAME="):].strip()
    return ""


def name_verdict(expected, reported):
    """-> 'ok' | 'unchecked' | 'nameless' | 'mismatch' for a guest's HELLO name against its row (D-028).

    nameless = a daemon too old to report a name: accepted with a warning, so guests can be migrated one at a time."""
    if not expected:
        return "unchecked"
    if not reported:
        return "nameless"
    return "ok" if reported == expected else "mismatch"


def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, file=sys.stderr, flush=True)
    if _logf is not None:
        try:
            _logf.write(line + "\n")
        except Exception:
            pass


def not_connected_message(remote, guest_name, doctor):
    """The reply to a verb sent while no daemon is linked: name the layer that is ACTUALLY broken.

    The old fixed paragraph always blamed the Ethernet adapter, which misleads whenever the cause is a disabled
    launchd job, a slirp backend, a duplicated .154 alias - or simply a guest that has not finished booting.
    A REMOTE guest (a `hw` row: real Mac, or an emulator on another device) gets no local diagnosis at all:
    bridge_doctor and the BasiliskII/etherhelpertool hint describe THIS Mac's emulator, so for PocketShaver on
    the iPad they pointed at a program that was never involved (2026-12-18)."""
    if remote:
        who = f"guest {guest_name!r}" if guest_name else "the guest"
        return (f"Mac daemon not connected - {who} runs on other hardware (a real Mac, or an emulator on another "
                "device such as PocketShaver on an iPad) and has not dialled in. Check that it is running and "
                "fully booted, that its TCP/IP reaches this host, and that IP= and TCPPORT= in its AppleBridge "
                "Prefs name this host and this daemon port. An open menu or a modal dialog in the guest also "
                "stalls the daemon until dismissed.")
    reason = None
    if doctor is not None:
        try:
            reason = doctor.short_reason(doctor.collect())
        except Exception as e:
            log(f"doctor probe failed: {e}")
    msg = "Mac daemon not connected - the emulator has not dialled in. "
    msg += (reason if reason else
            "Check BasiliskII is running AND that its etherhelpertool child is alive (pgrep -fl etherhelpertool).")
    return msg + " Run bridge_doctor for the full cross-layer report."


def build_stamp():
    """Identify the running copy, so drift between the repo and the deployed
    launchd copy is visible in the log (the repo lives under ~/Documents, which
    is TCC-protected, so launchd must run a deployed copy — deploy_host.sh keeps
    it in sync and writes the .deploy_stamp read here)."""
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        mtime = time.strftime("%Y-%m-%d %H:%M:%S",
                              time.localtime(os.path.getmtime(os.path.abspath(__file__))))
    except OSError:
        mtime = "?"
    stamp = ""
    try:
        with open(os.path.join(here, ".deploy_stamp")) as f:
            stamp = " deploy=" + f.read().strip()
    except OSError:
        pass
    return f"running from {here} (mtime {mtime}){stamp}"


def timeout_for(command):
    """How long to wait for this command line — the longest budget any verb in
    it warrants.

    It used to read the FIRST token only, which is wrong for the compound lines
    this bridge is actually driven with. `Directory "…"; Rez … ; SetFile …` was
    classified as `Directory` — 15 s — so a `Rez` that needs the 240 s budget
    was abandoned mid-reply. Twice on 2026-07-28 that surfaced as
    `command timeout after 15s` followed by `drained N stale bytes`, and the
    caller was told "Mac daemon not connected" about a command that had in fact
    completed: the guest was fine, the host simply stopped listening. Being told
    a successful command failed is the more expensive direction of this error,
    because the obvious response is to run it again.

    Splitting on `;` alone would not do: MPW also separates with newline — CR
    over the wire — and with `&&` / `||`.

    Only each segment's FIRST token is tested, so a long-command name appearing
    as an argument (`Echo "rez"`) does not inflate the budget. Erring long is
    cheap anyway: the timeout is an upper bound, not a delay.
    """
    for seg in re.split(r"[;\r\n]|&&|\|\|", command):
        tok = seg.strip().lstrip("(").split(None, 1)
        if tok and tok[0].lower() in LONG_CMDS:
            return LONG_TIMEOUT
    return DEFAULT_TIMEOUT


def _region_row_bytes(width_px, depth):
    """rowBytes of a guest-cropped region: pixels packed, no slack — the daemon
    writes cropped rows contiguously (screenshot.c, CaptureScreenshot2)."""
    return (width_px * depth + 7) // 8


_DEPTH_NAMES = {32: "millions of colours", 16: "thousands of colours", 8: "256 colours",
                4: "16 colours", 2: "4 colours", 1: "black and white"}


def too_large_advice(err):
    """The daemon's size refusal (0.8d65: "TOOBIG w=1920 h=1080 depth=32 rows=1080 bytes=8294400
    limit=8388608") -> one sentence saying what to change, or None for any other error.

    The advice is for whoever reads the tool result: on the guest nobody may be watching, and a modal dialog
    there would starve the daemon. A forum user dropped his screen to 800x600 because captures failed with
    nothing but "Screenshot failed" (2026-12-04). Sizes use the full-width row a capture copies, so a
    shallower depth is estimated as bytes * new/old -- what the Monitors control panel would give."""
    if not err or not err.startswith("TOOBIG"):
        return None
    try:
        v = dict(tok.split("=", 1) for tok in err.split()[1:])
        w, h, depth, rows = int(v["w"]), int(v["h"]), int(v["depth"]), int(v["rows"])
        size, limit = int(v["bytes"]), int(v["limit"])
    except (KeyError, ValueError):
        return None
    mb = lambda n: f"{n / 1048576:.1f} MB"
    depth_name = _DEPTH_NAMES.get(depth, f"{depth}-bit")
    what = (f"the screen ({w}x{h}, {depth_name})" if rows >= h
            else f"a region {rows} rows tall of the {w}x{h} screen ({depth_name})")
    fits = [f"{_DEPTH_NAMES[d]} ({mb(size * d // depth)})" for d in (16, 8) if d < depth and size * d // depth <= limit]
    rows_ok = limit // max(size // max(rows, 1), 1)
    hints = []
    if fits:
        hints.append("set the guest's Monitors control panel to " + " or ".join(fits))
    hints.append(f"capture a region at most {rows_ok} rows tall")
    return (f"Screenshot refused: {what} is {mb(size)}, the limit is {mb(limit)}. To capture it, "
            + ", or ".join(hints) + ".")


def screenshot_png(shot, region=None):
    """Decode a request_screenshot() dict to PNG bytes (or None).

    `region` optionally crops to (x, y, w, h) screen pixels. A shot the guest
    already cropped (v2) carries the region's pixels at (0, 0), so the crop is
    only applied when the pixmap is the full screen. Indexed depths take the
    slice-copy path (`raw_to_png_indexed`, ~4 ms for 1024x768); 16/32-bit still
    go through the per-pixel truecolor encoder."""
    if not shot:
        return None
    if shot.get("region_origin") is not None:
        region = None
    elif region is None:
        region = shot.get("region")
    fn = screenshot_decode.raw_to_png_indexed if shot["depth"] <= 8 else screenshot_decode.raw_to_png
    return fn(shot["width"], shot["height"], shot["depth"],
              shot["row_bytes"], shot["clut"], shot["pixels"], region=region)



def _mirror_scrap_to_host_pasteboard(data, runner=None):
    """After a CLIPSET, put the same text on the HOST pasteboard as plain text.

    Basilisk II keeps the guest scrap and the host pasteboard in step through
    trap patches: its PutScrap hook copies what the daemon wrote to the host as
    RTF + text, and any guest application's GetScrap re-imports the host
    pasteboard when it changed. Measured 2026-08-30: the re-import of what the
    hook itself had written came back EMPTY (scrap size 0, GetScrap -102), so a
    front application saw nothing after mac_clipboard_set -- while a plain
    string put on the host pasteboard with pbcopy was imported fine and the
    same application fetched the URL it carried. So the host side finishes the
    job: the newest host pasteboard content becomes the plain text, and the
    next GetScrap anywhere in the guest gets it. macOS + pbcopy only; a no-op
    elsewhere (the guest scrap itself is still written by the daemon). Bytes
    are MacRoman on the wire; the pasteboard wants UTF-8.
    """
    import shutil
    import subprocess
    import sys
    if sys.platform != "darwin" or not data:
        return False
    run = runner or subprocess.run
    if runner is None and not shutil.which("pbcopy"):
        return False
    try:
        text = data.decode("mac_roman", errors="replace").replace("\r", "\n")
        run(["pbcopy"], input=text.encode("utf-8"), check=False, timeout=5)
        return True
    except Exception as e:                                   # noqa: BLE001
        log(f"CLIPSET host mirror failed: {e}")
        return False

class AppleBridgeServer:
    def __init__(self, interface=HOST_INTERFACE, port=HOST_PORT,
                 serial_dev=None, serial_baud=SERIAL_BAUD):
        self.interface = interface
        self.port = port
        # A client cannot otherwise tell that a reconnect happened: uptime, rx, tx
        # and err are all cumulative for the daemon PROCESS, so after a redial
        # they simply continue (err=117 included, observed on the SE/30
        # 2026-07-28). So an identifier issued before a reconnect is
        # indistinguishable from one issued after, and "your job belonged to a
        # link that no longer exists" is a statement the bridge cannot make.
        #
        # link_generation counts accepted daemon links. It is paired with an
        # EPOCH because a bare counter restarts at 1 with the host server, which
        # would make generation 3 of today collide with generation 3 of an hour
        # ago — a value that looks continuous and is not, which is the failure
        # this project keeps finding in itself. Epoch differs => different host
        # process => any identifier from before is void, without comparing counts.
        self.link_epoch = os.urandom(4).hex()
        self.link_generation = 0
        # Label of the command whose reply we stopped waiting for, or None. This
        # is also the instrumentation that was missing: the drain used to report
        # how many bytes it discarded but never what had left them there, which
        # is why a desync read as random verb failure.
        self.desynced = None
        self.serial_dev = serial_dev      # None => TCP :9000; else a serial device path
        self.serial_baud = serial_baud
        self.client_socket = None
        self.server_socket = None
        self.connected = False
        self.pending_client = None   # a redial of the same guest, adopted by accept_mac
        self.peer_version = 1     # negotiated protocol version (1 = legacy v0.1)
        self.peer_feat = set()    # capability tokens advertised by a v0.2 daemon
        self.peer_name = ""      # NAME= the daemon reported in HELLO (0.8d48+, D-028); '' = none
        self.peer_build = ""     # BUILD= the daemon reported in HELLO (0.8d61+); '' = an older daemon
        self.pending_notice = None   # (text, build) for NOTIFY, set by the update check thread
        self.authed = True        # command flow permitted (False only mid-auth-fail)
        # Crash black-box: the last verb/command handed to the daemon + when. If the
        # daemon drops right after (a guest fault killing the emulator), we log which
        # command preceded it -> the prime suspect. Cleared on a clean response.
        self.last_command = None
        self.last_command_time = 0.0
        # Screenshot v2 state (IMAGE2: region + PackBits + row delta, daemon
        # 0.8d46+). `shot_v2` is None until the first capture on a link tells
        # us which verb the daemon speaks; `shot_prev` is the last FULL frame
        # received (dict with gen + pixels) and is the base a delta applies to.
        # Both are keyed on the link id: a reconnected daemon has an empty
        # retained frame and gen 0, so a base from the old link is void.
        self.shot_v2 = None
        self.shot_prev = None
        self.shot_error = None      # the daemon's reason for the last refused capture (0.8d65: TOOBIG ...)
        self.shot_link = None

    def _note_command(self, desc):
        """Record the command about to be sent, for crash correlation. Heartbeats
        (PING/STAT) are skipped so the black-box keeps the last REAL command even
        when a ping fires between it and the drop."""
        if desc and desc[:4] in ("PING", "STAT"):
            return
        self.last_command = (desc[:120] if desc else desc)
        self.last_command_time = time.time()

    def _clear_command(self):
        """A clean response arrived -> the last command did not crash the daemon."""
        self.last_command = None

    def bind_listen(self):
        """Bind and listen on :9000 once (kept open across re-accepts). In serial
        mode there is no TCP listener — the daemon link is the serial device."""
        if self.serial_dev:
            log(f"Serial mode: {self.serial_dev} @ {self.serial_baud} baud "
                f"(no :9000 TCP listener)")
            return
        self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self.server_socket.bind((self.interface, self.port))
        except OSError as e:
            # EADDRNOTAVAIL is the fresh-machine failure: a configured address
            # that no interface carries. The bare errno names neither, so say
            # both before re-raising (R1).
            if e.errno == errno.EADDRNOTAVAIL:
                for line in host_config.explain_bind_failure(self.interface).splitlines():
                    log(line)
            raise
        self.server_socket.listen(1)
        log(f"Listening on {self.interface}:{self.port} (waiting for Mac daemon)")
        log(f"  host address from: {HOST_INTERFACE_SOURCE}")
        if self.interface == host_config.BIND_ALL:
            # Bound to everything, so the guest's IP= is the open question —
            # answer it here rather than leaving it to be guessed.
            hint = host_config.describe_reachability()
            if hint:
                log(f"  {hint}")

    def accept_mac(self, timeout=None):
        """Wait for a Mac daemon to connect; (re)assign client_socket.

        `timeout=None` blocks until a daemon arrives (the interactive/TTY path).
        A float POLLS for at most that many seconds and returns None if nobody
        turned up — which is what run_control_server uses, so that a missing
        daemon can never wedge the control port (:9001). Blocking here used to
        mean mac_status and every other MCP tool hung with no reply for as long
        as the emulator was down, i.e. exactly when diagnostics matter most.

        Serial has no accept — open the device and treat it as the link.
        """
        if self.serial_dev:
            while True:
                try:
                    self.client_socket = SerialConn(self.serial_dev, self.serial_baud)
                    self.connected = True
                    self.link_generation += 1
                    log(f"Serial link open on {self.serial_dev} "
                        f"(link {self.link_epoch}:{self.link_generation})")
                    return self.serial_dev
                except (OSError, ValueError) as e:
                    if timeout is not None:
                        # Polling caller: report "not yet" instead of sleeping on
                        # its thread, so it can go serve the control port.
                        return None
                    log(f"serial open failed ({e}); retrying in 3s")
                    time.sleep(3)
        pending, self.pending_client = getattr(self, "pending_client", None), None
        if pending is not None:
            self.client_socket, addr = pending      # the guest's redial, taken by refuse_extra_daemons
        else:
            self.server_socket.settimeout(timeout)
            try:
                self.client_socket, addr = self.server_socket.accept()
            except socket.timeout:
                return None
            finally:
                self.server_socket.settimeout(None)
        self.connected = True
        self.desynced = None          # a fresh stream is aligned by definition
        self.link_generation += 1
        log(f"Mac connected from {addr} (link {self.link_epoch}:{self.link_generation})")
        return addr

    def _probe_name(self, sock, timeout=4.0):
        """Ask a not-yet-adopted daemon connection who it is: one HELLO without
        a nonce (stateless on the daemon), its NAME= read back. "" when it does
        not answer in time or reports none. Its own socket, so it never touches
        the link a command may be waiting on; the reply is read whole, so the
        stream is aligned for the real HELLO after adoption."""
        try:
            sock.settimeout(timeout)
            sock.sendall(f"HELLO:{AB_PROTOCOL_VERSION}:\n".encode("ascii"))
            buf, deadline = b"", time.monotonic() + timeout
            while time.monotonic() < deadline:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                buf += chunk
                k = buf.find(b"STDERR:")
                if k >= 0 and (buf.endswith(b"\r\r") or buf.endswith(b"\n\n")) and len(buf) > k + 8:
                    break
            return parse_hello_name(buf.decode("mac_roman", errors="replace"))
        except (OSError, ValueError):
            return ""
        finally:
            try:
                sock.settimeout(None)
            except OSError:
                pass

    def refuse_extra_daemons(self, busy=False):
        """While a daemon is connected, take any FURTHER connection on the daemon
        port, say whose it was, and close it. -> how many were refused.

        The listener is accept()ed only while no daemon is connected, so a second
        daemon dialling the same port used to wait in the kernel backlog: its
        connect succeeded (the OS completes the handshake), it saw no HELLO, and
        it timed out with "no reply from host" while this server logged nothing.
        The dead connection then sat there until the first daemon dropped and was
        accepted hours later, already closed. Measured 2026-11-21: a PowerBook Duo
        whose prefs lacked TCPPORT= dialled the dev guest's 9000, reported
        SYNC-OK and then a timeout; at 16:17:38, when that guest restarted, the
        server "connected" the Duo's morning attempt and found it closed. Refusing
        at once turns that into an immediate disconnect on the guest and one log
        line here that names the address and the likely cause.

        A connection whose HELLO reports THIS guest's name (the guest table's,
        or the name the current link reported) is not a second daemon but the
        guest redialling: a daemon dials again only when
        its own link is dead (a crash, a reboot, its watchdog). Refusing it kept
        the guest out until the host noticed on its own — measured 2026-12-16,
        BasiliskII crashed during an ILink at 10:29:28, the host held the dead
        link for the rest of the link's 240 s budget, and the rebooted daemon
        got no HELLO until 10:33:35. Now the redial is kept as `pending_client`
        and the dead link is ended: at once when the daemon socket is idle, and
        with `busy` (a command holds it on the worker thread) by shutting the
        socket down, which wakes that thread's recv with an error instead of
        letting it wait out its timeout. accept_mac then adopts the redial."""
        if self.serial_dev or self.server_socket is None or not self.connected:
            return 0
        refused = 0
        while True:
            try:
                ready, _, _ = select.select([self.server_socket], [], [], 0)
            except (OSError, ValueError):
                return refused
            if not ready:
                return refused
            try:
                extra, addr = self.server_socket.accept()
            except OSError:
                return refused
            try:
                peer = self.client_socket.getpeername()[:2]
                current = "%s:%s" % peer
            except (OSError, AttributeError, TypeError):
                peer, current = None, "another guest"
            mine = GUEST_NAME or getattr(self, "peer_name", "")
            name = self._probe_name(extra) if (mine and self.pending_client is None) else ""
            if name and name == mine:
                log(f"guest {name!r} redialled from {addr[0]}:{addr[1]} while its link {current} was "
                    f"still held - that link is dead; ending it"
                    + (" (a command was in flight: it fails now instead of at its timeout)" if busy else ""))
                self.pending_client = (extra, addr)
                if busy:
                    try:
                        self.client_socket.shutdown(socket.SHUT_RDWR)   # wakes the worker's recv
                    except (OSError, AttributeError):
                        pass
                else:
                    self._mark_disconnected("the guest redialled")
                return refused
            log(f"second daemon from {addr[0]}:{addr[1]} refused: port {self.port} is serving "
                f"{current} (guest {GUEST_NAME!r}) - check that machine's TCPPORT= in AppleBridge Prefs")
            try:
                extra.close()
            except OSError:
                pass
            refused += 1

    def _mark_disconnected(self, reason):
        # Idempotent: callers of _drain() follow a False with their own generic
        # "drain detected closed socket", which would replace a specific reason
        # (an unrecoverable desync, say) with a vague one in the log.
        if not self.connected and self.client_socket is None:
            return
        log(f"Mac disconnected: {reason}")
        # Crash correlation: if a command was in flight, name it. A drop within a
        # couple of seconds of sending is the classic "this verb faulted the guest
        # and took the emulator down" signature — the single most useful clue.
        if self.last_command is not None:
            dt = time.time() - self.last_command_time
            if dt < 5.0:
                log(f"  >> last command before drop ({dt:.2f}s ago): {self.last_command!r} "
                    f"— PRIME SUSPECT for the disconnect/crash")
            else:
                log(f"  (last command was {dt:.1f}s ago: {self.last_command!r})")
        self.connected = False
        if self.client_socket:
            try:
                self.client_socket.close()
            except OSError:
                pass
            self.client_socket = None

    def _drain(self):
        """Discard any stale/late bytes before a new command (anti-desync).

        Returns True if the socket is still alive, False if the peer closed.
        """
        if not self.client_socket:
            return False
        # After an abandoned read, wait for the late reply rather than sweeping
        # only what has already landed — that sweep is what missed it before.
        resync = self.desynced
        # The budget and the quiet window start with the first late byte; until
        # it comes, the wait is bounded by RESYNC_FIRST_BYTE instead.
        first_byte_by = time.monotonic() + RESYNC_FIRST_BYTE if resync else None
        deadline = quiet_until = None
        discarded = 0
        alive = True
        try:
            self.client_socket.setblocking(False)
            while True:
                try:
                    chunk = self.client_socket.recv(65536)
                except BlockingIOError:
                    if not resync:
                        break      # nothing pending -> healthy idle socket
                    now = time.monotonic()
                    if quiet_until is None:
                        if now >= first_byte_by:
                            # Not one byte of the late reply: the daemon may
                            # still hold the request unread, and whatever is
                            # sent next would merge with it (RESYNC_FIRST_BYTE).
                            self._mark_disconnected(
                                f"no reply to {resync!r} even "
                                f"{RESYNC_FIRST_BYTE:.0f}s after its timeout; the "
                                f"daemon may not have read it, and a new request "
                                f"would merge with it — dropped so the daemon "
                                f"redials with a clean stream")
                            self.desynced = None
                            return False
                        time.sleep(0.02)
                        continue
                    if now >= quiet_until:
                        break      # silent long enough: the late reply is all in
                    if now >= deadline:
                        # Still arriving after the whole budget. This stream
                        # cannot be realigned, and continuing would give every
                        # later command somebody else's answer.
                        self._mark_disconnected(
                            f"link out of step after {resync!r} and still "
                            f"streaming after {RESYNC_BUDGET:.0f}s "
                            f"({discarded}B discarded); dropped so the daemon "
                            f"redials with a clean stream")
                        self.desynced = None
                        return False
                    time.sleep(0.02)
                    continue
                except OSError:
                    alive = False
                    break
                if not chunk:
                    alive = False  # peer closed
                    break
                discarded += len(chunk)
                if resync:
                    # The budget must be checked HERE too. Checking it only in
                    # the "nothing pending" branch means a peer that keeps
                    # sending is never tested against the deadline at all — an
                    # unbounded loop, which is how this was first written and
                    # what hung the test that now covers it.
                    if deadline is None:
                        deadline = time.monotonic() + RESYNC_BUDGET
                    if time.monotonic() >= deadline:
                        self._mark_disconnected(
                            f"link out of step after {resync!r} and still "
                            f"streaming after {RESYNC_BUDGET:.0f}s "
                            f"({discarded}B discarded); dropped so the daemon "
                            f"redials with a clean stream")
                        self.desynced = None
                        return False
                    quiet_until = time.monotonic() + RESYNC_QUIET
                    log(f"resync: discarded {len(chunk)}B left by {resync!r}")
                else:
                    log(f"drained {len(chunk)} stale bytes (anti-desync)")
        finally:
            try:
                if self.client_socket:
                    self.client_socket.setblocking(True)
            except OSError:
                alive = False
        if resync and alive:
            log(f"resync: link realigned after {resync!r} "
                f"({discarded}B discarded)" if discarded
                else f"resync: nothing arrived after {resync!r}; link looks aligned")
            self.desynced = None
        return alive

    def send_command(self, command):
        """Send a command to the Mac, return the raw response string (or None)."""
        if not self.connected or not self.client_socket:
            return None

        if not self._drain():
            self._mark_disconnected("drain detected closed socket")
            return None

        encoded = command.encode("mac_roman", errors="replace")
        header = f"COMMAND:{len(encoded)}\n".encode("ascii")
        self._note_command(command)
        try:
            self.client_socket.sendall(header + encoded)
        except OSError as e:
            self._mark_disconnected(f"send failed: {e}")
            return None

        to = timeout_for(command)
        return self._read_framed_response(to, label=command)

    def _read_framed_response(self, to, label=""):
        """Read ONE daemon response (a request must have just been sent).

        The daemon's SendCommandResult streams:
          STATUS:<code>\\r STDOUT:<olen>\\r <olen bytes>\\r STDERR:<elen>\\r <elen bytes>\\r \\r
        Reading STDOUT by its DECLARED length avoids stopping early at a blank
        line inside the output. Non-STATUS responses (IMAGE) fall back to the
        legacy terminator read. Shared by send_command and send_apple_event."""
        buf = bytearray()

        fills = []

        def _fill():
            chunk = self.client_socket.recv(65536)   # large reads for MB-scale stdout
            if not chunk:
                raise ConnectionError("peer closed mid-response")
            if FRAME_DEBUG:
                fills.append(len(chunk))
                log(f"  [frame] recv {len(chunk)}B {chunk[:48]!r}")
            buf.extend(chunk)

        def _read_line():
            pos = 0
            while True:
                while pos < len(buf):
                    if buf[pos] in (13, 10):        # \r or \n
                        line = bytes(buf[:pos])
                        # One terminator byte, never a "paired" one: what
                        # follows a header line is the payload, and a payload
                        # may start with the other EOL character. Taking it
                        # left the read one byte short, waiting for good.
                        del buf[:pos + 1]
                        return line
                    pos += 1
                _fill()

        def _read_exact(n):
            while len(buf) < n:
                _fill()
            data = bytes(buf[:n])
            del buf[:n]
            return data

        def _read_until_terminator():
            while True:
                b = bytes(buf)
                if b"\n\n" in b or b"\r\r" in b or b"\r\n\r\n" in b:
                    data = bytes(buf)
                    buf.clear()
                    return data
                _fill()

        raw = None
        outcome = "framed"
        try:
            self.client_socket.settimeout(to)
            while len(buf) < 7:                      # enough to recognise "STATUS:"
                _fill()
            if bytes(buf[:7]) == b"STATUS:":
                status_line = _read_line()           # b"STATUS:<code>"
                out_hdr = _read_line()               # b"STDOUT:<olen>"
                try:
                    olen = int(out_hdr.split(b":", 1)[1].strip() or b"0")
                except (ValueError, IndexError):
                    olen = -1
                if olen > MAX_DECLARED:
                    # A corrupt/hostile declared length: drop rather than read it.
                    log(f"declared STDOUT length {olen} exceeds cap {MAX_DECLARED};"
                        f" dropping link")
                    self._mark_disconnected("oversized declared STDOUT length")
                    return None
                if olen >= 0:
                    stdout = _read_exact(olen)       # exact — no false early stop
                    # STDERR is length-framed too, and reading it by TERMINATOR
                    # SEARCH was the defect. The daemon emits each piece as its
                    # own send:
                    #   STATUS:<c>| STDOUT:<n>| [<n bytes>|] STDERR:<m>| [<m bytes>|] |
                    # so on a fragmented link they arrive as separate recv()s.
                    # The search could then return before the STDERR section had
                    # arrived, leaving it in the socket — and the link is
                    # PERSISTENT, so the next command read those leftovers and
                    # every reply after was one behind.
                    #
                    # Measured on a Macintosh SE/30, 2026-07-28: a DISKINFO whose
                    # 142-byte payload was consumed correctly returned only ONE
                    # further byte, abandoning `STDERR:0||` — exactly the ten
                    # bytes the following LISTDIR then read as its own reply.
                    # Basilisk never showed it because the whole frame lands in
                    # one recv there. This is the project's own documented rule
                    # ("read by declared length, not by terminator") applied to
                    # the half that was still guessing.
                    rest = b""
                    if olen > 0:
                        rest += _read_line() + b"\r"      # trailer after the payload
                    err_hdr = _read_line()
                    rest += err_hdr + b"\r"
                    try:
                        elen = int(err_hdr.split(b":", 1)[1].strip() or b"0")
                    except (ValueError, IndexError):
                        elen = -1
                    if 0 <= elen <= MAX_DECLARED:
                        if elen > 0:
                            rest += _read_exact(elen) + _read_line() + b"\r"
                        rest += _read_line()              # end marker
                    else:
                        # Not a STDERR header we understand: fall back rather
                        # than read a length we did not parse.
                        rest += _read_until_terminator()
                    raw = status_line + b"\r" + out_hdr + b"\r" + stdout + rest
                    if FRAME_DEBUG:
                        log(f"  [frame] olen={olen} stdout={len(stdout)}B "
                            f"err_hdr={err_hdr!r} elen={elen} rest={len(rest)}B "
                            f"{rest[:48]!r} buf_left={len(buf)}B fills={fills}")
                else:
                    rest = _read_until_terminator()
                    raw = status_line + b"\r" + out_hdr + b"\r" + rest
            else:
                outcome = "terminator"               # non-STATUS (IMAGE etc.): legacy read
                raw = _read_until_terminator()
        except socket.timeout:
            outcome = "timeout"
            log(f"command timeout after {to:.0f}s: {str(label)[:48]!r}")
            # The remainder of this reply is still in flight on a persistent
            # link. Record it so the next drain realigns instead of handing the
            # leftovers to whatever command comes next.
            self.desynced = str(label)[:48] or "unlabelled read"
            raw = bytes(buf) if buf else None
        except (OSError, ConnectionError) as e:
            outcome = "closed"
            self._mark_disconnected(f"recv error: {e}")
            raw = bytes(buf) if buf else None
        finally:
            try:
                if self.client_socket:
                    self.client_socket.settimeout(None)
            except OSError:
                pass

        if raw is None:
            return None
        if len(raw) > 1000 or outcome != "framed":
            log(f"recv {len(raw)}B outcome={outcome} req={str(label)[:32]!r}")
        if FRAME_DEBUG:
            try:
                self.client_socket.setblocking(False)
                extra = b""
                while True:
                    try:
                        c = self.client_socket.recv(65536)
                    except (BlockingIOError, InterruptedError):
                        break
                    if not c:
                        break
                    extra += c
                if extra:
                    log(f"  [frame] *** {len(extra)}B STILL IN THE SOCKET after "
                        f"{str(label)[:24]!r}: {extra[:64]!r} — the next command "
                        f"would read this as its own reply")
                    buf.extend(extra)     # put it back into the frame we return
            except OSError:
                pass
            finally:
                try:
                    self.client_socket.setblocking(True)
                except OSError:
                    pass
        text = bytes(raw).decode("mac_roman", errors="replace")
        # A FAILING command left no trace here at all: the request was logged,
        # the response was not, so the log showed a verb going out and nothing
        # coming back — indistinguishable from a verb that worked. Log the
        # status and the daemon's own error text whenever it is not 0, which is
        # rare enough to stay quiet and is the line you want when it is not.
        failure = _framed_failure(text)
        if failure:
            log(f"{label or 'command'} failed: {failure}")
        return text

    def send_apple_event(self, target_hex, class_hex, id_hex, do_bytes,
                         wait_ticks=None, verb="AESEND"):
        """AESEND: send an arbitrary Apple Event (event class/ID) to the app with
        the given creator signature, with an optional text direct object, and
        return the daemon's STATUS reply (the AE reply text rides STDOUT). The
        OSTypes go as 8-hex; the direct object is length-framed raw bytes.

        `wait_ticks` bounds how long the DAEMON may block inside AESend, which is
        how long the guest is unavailable to everything else — on a cooperative
        scheduler an application that does not yield takes the machine with it.
        None leaves the daemon's own interactive default in force; 0 sends the
        event kAENoReply, which is correct whenever the target's vocabulary
        declares the reply 'null'.

        Our read timeout is derived from that bound rather than fixed at
        LONG_TIMEOUT, so the daemon is always the side that gives up first: if
        the host abandoned the read while the daemon was still waiting, we would
        report a timeout about a guest that is still starving."""
        if not self.connected or not self.client_socket:
            return None
        if not self._drain():
            self._mark_disconnected("drain detected closed socket")
            return None
        suffix = "" if wait_ticks is None else f":{int(wait_ticks)}"
        # verb AEDESC (0.8d69) has the same frame: its payload is a descriptor
        # tree (host/aedesc.py) instead of the text of a direct object.
        header = (f"{verb}:{target_hex}:{class_hex}:{id_hex}:"
                  f"{len(do_bytes)}{suffix}\n").encode("ascii")
        try:
            self.client_socket.sendall(header + do_bytes)
        except OSError as e:
            self._mark_disconnected(f"send failed: {e}")
            return None
        log(f"{verb} target={target_hex} class={class_hex} id={id_hex} "
            f"do={len(do_bytes)}B wait={'default' if wait_ticks is None else wait_ticks}")
        return self._read_framed_response(self._ae_read_timeout(wait_ticks),
                                          label=verb)

    @staticmethod
    def _ae_read_timeout(wait_ticks):
        """Seconds to wait for an AESEND reply: the daemon's own bound plus room
        for the round trip, never more than LONG_TIMEOUT."""
        if wait_ticks is None:
            ticks = AE_SEND_DEFAULT_TIMEOUT_TICKS
        else:
            ticks = max(0, int(wait_ticks))
        return min(LONG_TIMEOUT, ticks / 60.0 + AE_SEND_READ_MARGIN)

    def clipboard_get(self, scrap_type=None):
        """CLIPGET: return the guest's TEXT scrap (clipboard) reply frame; CLIPGET:<type> another scrap type
        (daemon 0.8d74), e.g. 'PICT'."""
        if not self.connected or not self.client_socket:
            return None
        if not self._drain():
            self._mark_disconnected("drain detected closed socket")
            return None
        verb = "CLIPGET" if not scrap_type else f"CLIPGET:{scrap_type}"
        try:
            self.client_socket.sendall(verb.encode("mac_roman"))
        except OSError as e:
            self._mark_disconnected(f"send failed: {e}")
            return None
        return self._read_framed_response(DEFAULT_TIMEOUT, label="CLIPGET")

    def list_dir(self, mac_path):
        """LISTDIR:<path>: native directory listing from the daemon (PBGetCatInfo,
        no ToolServer). Returns the STATUS/STDOUT framed reply; STDOUT is one
        tab-separated line per entry (name\\ttype\\tcreator\\tsize\\tmodSecs)."""
        if not self.connected or not self.client_socket:
            return None
        if not self._drain():
            self._mark_disconnected("drain detected closed socket")
            return None
        try:
            self.client_socket.sendall(("LISTDIR:" + mac_path).encode("mac_roman",
                                                                      errors="replace"))
        except OSError as e:
            self._mark_disconnected(f"send failed: {e}")
            return None
        log(f"LISTDIR {mac_path!r}")
        return self._read_framed_response(DEFAULT_TIMEOUT, label="LISTDIR")

    def nbp_lookup(self, args):
        """NBPLOOK[:type[:zone[:object]]]: AppleTalk name lookup on the guest.

        STDOUT is one entity per line: object\\ttype\\tzone\\tnet.node.socket.
        The daemon's lookup runs its full NBP retry window (~3 s) before it can
        answer — that is protocol, not a stall — so this gets its own timeout
        above the retry budget instead of the 15 s default's implicit slack.
        """
        if not self.connected or not self.client_socket:
            return None
        if not self._drain():
            self._mark_disconnected("drain detected closed socket")
            return None
        verb = "NBPLOOK" + (":" + args if args else "")
        try:
            self.client_socket.sendall(verb.encode("mac_roman", errors="replace"))
        except OSError as e:
            self._mark_disconnected(f"send failed: {e}")
            return None
        log(f"NBPLOOK {args!r}")
        return self._read_framed_response(NBP_TIMEOUT, label="NBPLOOK")

    def afp_verb(self, verb, log_label):
        """AFPMOUNT/AFPUNMOUNT: mount or unmount an AppleShare volume.

        `log_label` is logged INSTEAD of the verb: an AFPMOUNT request carries a
        password in the clear, and this log file is long-lived. Mounting talks
        to a server over AppleTalk, so it gets the long timeout rather than the
        15 s default.
        """
        if not self.connected or not self.client_socket:
            return None
        if not self._drain():
            self._mark_disconnected("drain detected closed socket")
            return None
        try:
            self.client_socket.sendall(verb.encode("mac_roman", errors="replace"))
        except OSError as e:
            self._mark_disconnected(f"send failed: {e}")
            return None
        log(log_label)
        return self._read_framed_response(AFP_TIMEOUT, label=log_label.split()[0])

    def clipboard_set(self, data, scrap_type=None):
        """CLIPSET: replace the guest TEXT scrap. Length-framed raw bytes. CLIPSET:<type>:<len> another scrap type
        (daemon 0.8d74), e.g. 'PICT' - the daemon reads the bytes into a Handle of their own, past 8 KB."""
        if not self.connected or not self.client_socket:
            return None
        if not self._drain():
            self._mark_disconnected("drain detected closed socket")
            return None
        if scrap_type and scrap_type != "TEXT":
            header = f"CLIPSET:{scrap_type}:{len(data)}\n".encode("mac_roman")
        else:
            header = f"CLIPSET:{len(data)}\n".encode("ascii")
        try:
            self.client_socket.sendall(header + data)
        except OSError as e:
            self._mark_disconnected(f"send failed: {e}")
            return None
        log(f"CLIPSET {scrap_type or 'TEXT'} {len(data)}B")
        reply = self._read_framed_response(LONG_TIMEOUT if len(data) > 65536 else DEFAULT_TIMEOUT, label="CLIPSET")
        if not scrap_type or scrap_type == "TEXT":
            _mirror_scrap_to_host_pasteboard(data)
        return reply

    def send_raw(self, data, timeout=DEFAULT_TIMEOUT):
        """Send a RAW verb (PING / LAUNCH:<path>) — no COMMAND: wrapper.

        The daemon's verb dispatch (ProcessRequest) matches the raw request
        bytes, exactly like SCREENSHOT. Returns the raw response string.
        `timeout` bounds the response read (short for heartbeats).
        """
        if not self.connected or not self.client_socket:
            return None
        if not self._drain():
            self._mark_disconnected("drain detected closed socket")
            return None
        self._note_command(data)
        try:
            self.client_socket.sendall(data.encode("mac_roman", errors="replace"))
        except OSError as e:
            self._mark_disconnected(f"send failed: {e}")
            return None

        # Read by DECLARED LENGTH, not by terminator scan. This used to loop on
        # recv until the buffer contained "\n\n"/"\r\r" — and that pair occurs
        # INSIDE a normal reply, because the payload's final line ends with a
        # separator and the frame adds another one straight after it. The scan
        # therefore stopped before the STDERR section, which stayed in the
        # socket; the link is persistent, so the NEXT command read those
        # leftovers as its own reply and everything after was a frame behind.
        #
        # It only bites on a fragmented link. The daemon streams each piece as
        # its own ABSend (protocol.c), so on a slow peer they arrive as separate
        # recv()s and the loop breaks with the tail still unread. On Basilisk the
        # whole frame lands in ONE recv, so the break happens after everything is
        # already buffered and nothing is left — which is why this survived so
        # long and only ever appeared on real hardware.
        #
        # Measured on a Macintosh SE/30, 2026-07-28: DISKINFO with five mounted
        # volumes left exactly `STDERR:0\n\n` — ten bytes — and the following
        # LISTDIR returned them as its answer. `request_log` immediately below
        # already reads by declared length and says why; send_raw never got the
        # lesson.
        return self._read_framed_response(timeout, label=data)

    def request_log(self, max_bytes=0, timeout=DEFAULT_TIMEOUT):
        """Fetch the daemon's Verbose console ring as text via the LOG verb.

        Reads the reply BY DECLARED LENGTH rather than by terminator: the log body
        carries CR line separators (and blank lines), so send_raw's ``\\r\\r`` /
        ``\\n\\n`` terminator scan would truncate it. Parses ``STDOUT:<n><sep>``,
        then reads exactly ``n`` body bytes. Returns the log text, or None.
        ``max_bytes`` (>0) asks the daemon for only the last N bytes.
        """
        if not self.connected or not self.client_socket:
            return None
        if not self._drain():
            self._mark_disconnected("drain detected closed socket")
            return None
        verb = f"LOG:{int(max_bytes)}" if max_bytes else "LOG"
        self._note_command(verb)
        try:
            self.client_socket.sendall(verb.encode("mac_roman", errors="replace"))
        except OSError as e:
            self._mark_disconnected(f"send failed: {e}")
            return None

        buf = bytearray()
        n = None            # declared STDOUT length, once parsed
        body_start = None   # index of the first body byte
        try:
            self.client_socket.settimeout(timeout)
            while True:
                if n is None:                       # still hunting the header
                    k = buf.find(b"STDOUT:")
                    if k >= 0:
                        d = k + 7
                        while d < len(buf) and 0x30 <= buf[d] <= 0x39:
                            d += 1
                        if d < len(buf):            # the separator byte has arrived
                            try:
                                n = int(buf[k + 7:d])
                                body_start = d + 1  # skip exactly ONE separator
                            except ValueError:
                                n = None
                if (n is not None and body_start is not None
                        and len(buf) >= body_start + n):
                    break
                chunk = self.client_socket.recv(4096)
                if not chunk:
                    self._mark_disconnected("recv 0 (peer closed mid-LOG)")
                    break
                buf += chunk
        except socket.timeout:
            log(f"LOG verb timeout: got {len(buf)}B")
        except OSError as e:
            self._mark_disconnected(f"recv error during LOG: {e}")
            return None
        finally:
            try:
                if self.client_socket:
                    self.client_socket.settimeout(None)
            except OSError:
                pass

        if n is None or body_start is None:
            return None
        return bytes(buf[body_start:body_start + n]).decode("mac_roman",
                                                            errors="replace")

    def heartbeat(self):
        """Send one liveness PING with a short bounded read. Returns True if the
        daemon answered with ANY bytes — content is deliberately not validated, so
        a possibly-corrupt first packet after a reconnect still counts as 'alive'
        (we only care that the peer is responsive). Returns False on no reply; the
        caller counts consecutive misses before tearing the connection down."""
        if not self.connected or not self.client_socket:
            return False
        resp = self.send_raw("PING", timeout=HEARTBEAT_TIMEOUT)
        return resp is not None

    def start_update_check(self):
        """Ask (in the background) whether a newer release exists for this daemon.

        Only the GitHub lookup runs in the thread. The NOTIFY itself is sent by
        the main loop on an idle tick (deliver_notice), because this link has no
        lock: a second thread writing to the socket would interleave with a
        command and every reply after it would be a frame behind. A daemon
        before 0.8d61 reports no BUILD= and is not told - it would not know the
        verb, and an unknown verb falls through to ToolServer and "succeeds"."""
        if not self.peer_build or not update_check_enabled():
            return
        build, guest = self.peer_build, GUEST_NAME

        def work():
            try:
                self.pending_notice = update_check.pending_notice(guest, build)
            except Exception as e:          # never let a lookup take the server down
                log(f"update check failed: {e}")
        threading.Thread(target=work, name="update-check", daemon=True).start()

    def deliver_notice(self):
        """Send a pending NOTIFY (main loop only). Remembered as told only when
        the daemon confirms; otherwise the next connect tries again."""
        notice, self.pending_notice = self.pending_notice, None
        if not notice or not self.connected:
            return
        text, build = notice
        resp = self.send_raw(f"NOTIFY:{text}")
        if resp and resp.startswith("STATUS:0"):
            update_check.mark_notified(GUEST_NAME, build)
            log(f"update notice: told the guest that AppleBridge {build} is available "
                f"(it runs {self.peer_build})")
        else:
            log(f"update notice: NOTIFY not confirmed ({(resp or 'no reply')[:60]!r}); will try again")

    def negotiate_version(self):
        """HELLO probe right after (re)connect: agree a protocol version and,
        when a token is configured, complete the mutual auth handshake. Sets
        self.peer_version, self.peer_feat and self.authed.

        No token (AUTH_TOKEN empty) -> auth is skipped; a v0.1 daemon ('Invalid
        command format', no ABVERSION) or a silent peer falls back to v1 with the
        link intact. This is the default zero-config behaviour, unchanged.

        Token configured (opt-in auth, docs/PROTOCOL_v0.2.md §2) -> we FAIL CLOSED:
          1. Require peer v2 with FEAT=auth, else drop (won't run unauthenticated).
          2. Verify the daemon's PROOF = H(hostNonce || token) — proves the daemon
             knows the token (stops a rogue daemon feeding us bad data).
          3. Send AUTH2 = H(daemonNonce || token) — proves WE know it (unlocks the
             daemon's command gate). Drop unless the daemon acks STATUS:0.
        Any mismatch drops the link (the daemon then reconnects and retries); a
        genuinely wrong token loops, which is the correct fail-closed posture."""
        self.peer_version = 1
        self.peer_feat = set()
        self.peer_name = ""
        self.peer_build = ""
        self.authed = not AUTH_TOKEN     # no token => auth not required => open
        if not self.connected or not self.client_socket:
            return
        host_nonce = os.urandom(8).hex() if AUTH_TOKEN else ""
        hello = f"HELLO:{AB_PROTOCOL_VERSION}:{host_nonce}\n"
        if not self._drain():
            self._mark_disconnected("drain detected closed socket")
            return
        try:
            self.client_socket.sendall(hello.encode("ascii"))
        except OSError as e:
            self._mark_disconnected(f"HELLO send failed: {e}")
            return
        # Read, classify, and RETRY when the answer is not an answer. A stale
        # frame means the link is behind, not that the peer is old; silence means
        # we did not wait long enough, not that the peer is old. Neither is
        # evidence about a version, so neither is allowed to decide one.
        resp = self._read_framed_response(HELLO_TIMEOUT, label="HELLO")
        kind = classify_hello_reply(resp)
        if kind == HELLO_SILENT and self.connected:
            # Silence: keep reading, send nothing. A second HELLO would land in
            # the same daemon buffer as an unread first one (RESYNC_FIRST_BYTE).
            log("HELLO: silent reply — waiting longer for it before judging the version")
            resp = self._read_framed_response(HELLO_TIMEOUT * HELLO_RETRY_FACTOR,
                                              label="HELLO(retry)")
            if resp:
                self.desynced = None     # the late reply was read whole: aligned
            kind = classify_hello_reply(resp)
        if kind == HELLO_STALE and self.connected:
            log(f"HELLO: {kind} reply "
                + (f"({(resp or '')[:24]!r}) " if kind == HELLO_STALE else "")
                + "— draining and retrying once before judging the version")
            if not self._drain():
                self._mark_disconnected("drain detected closed socket")
                return
            try:
                self.client_socket.sendall(hello.encode("ascii"))
            except OSError as e:
                self._mark_disconnected(f"HELLO resend failed: {e}")
                return
            resp = self._read_framed_response(HELLO_TIMEOUT * HELLO_RETRY_FACTOR,
                                              label="HELLO(retry)")
            kind = classify_hello_reply(resp)
            if kind == HELLO_STALE:
                # Two frames out of step: this link cannot be trusted for
                # anything, and every command after would read the wrong reply.
                # Dropping it is the only honest recovery — the daemon
                # reconnects and we start from a clean stream.
                self._mark_disconnected("HELLO still out of step; link desynced")
                log("HELLO: link is desynchronised (a reply behind); dropped so "
                    "the daemon reconnects with a clean stream")
                return
        version, feat, daemon_nonce, daemon_proof = parse_hello_reply(resp or "")
        self.peer_version = min(AB_PROTOCOL_VERSION, version)
        self.peer_feat = feat
        self.peer_name = parse_hello_name(resp or "")
        verdict = name_verdict(GUEST_NAME, self.peer_name)
        if verdict == "mismatch":
            # Refuse rather than serve the wrong guest: a stale prefs file, a cloned image or an old binary that dropped
            # TCPPORT= lands a guest on another guest's port, and it would report full health there (D-028).
            self._mark_disconnected(f"guest name mismatch: expected {GUEST_NAME!r}, got {self.peer_name!r}")
            log(f"HELLO: REFUSED - this instance (:{self.port}) serves guest {GUEST_NAME!r}, but the daemon reports "
                f"NAME={self.peer_name!r}. Fix TCPPORT= / NAME= in that guest's AppleBridge Prefs or the guest table.")
            return
        if verdict == "nameless":
            log(f"HELLO: guest reports no NAME= (daemon older than 0.8d48?) - accepted as {GUEST_NAME!r} UNVERIFIED")
        self.peer_build = parse_hello_build(resp or "")
        self.start_update_check()

        if not AUTH_TOKEN:
            if self.peer_version >= 2:
                log(f"HELLO: negotiated protocol v{self.peer_version} "
                    f"feat={sorted(self.peer_feat)} name={self.peer_name or '-'}"
                    + (f" (expected {GUEST_NAME})" if GUEST_NAME else ""))
            elif kind == HELLO_LEGACY:
                log("HELLO: peer answered as v0.1 (Invalid command format) — "
                    "legacy, proceeding without negotiation")
            else:
                # Say what we know: nothing. The old line claimed the peer was
                # legacy, which is a statement about the daemon made from a
                # timeout on the host.
                log("HELLO: no usable reply after a retry — ASSUMING v1. This is "
                    "an assumption, not an observation; a slow peer looks the "
                    "same from here.")
            return

        # --- auth required (a token is configured): fail closed on any problem.
        if self.peer_version < 2 or "auth" not in feat:
            self._mark_disconnected("auth required but peer lacks it")
            log("auth required but peer does not offer it; link dropped")
            return
        want = ab_digest(host_nonce.encode("ascii"), AUTH_TOKEN)
        if not daemon_proof or not hmac.compare_digest(daemon_proof, want):
            self._mark_disconnected("daemon auth proof mismatch")
            log("daemon PROOF mismatch (wrong token / rogue daemon); link dropped")
            return
        our_proof = ab_digest(daemon_nonce.encode("ascii"), AUTH_TOKEN)
        try:
            self.client_socket.sendall(f"AUTH2:{our_proof}\n".encode("ascii"))
        except OSError as e:
            self._mark_disconnected(f"AUTH2 send failed: {e}")
            return
        ack = self._read_framed_response(HELLO_TIMEOUT, label="AUTH2")
        if not ack or not ack.startswith("STATUS:0"):
            self._mark_disconnected("daemon rejected AUTH2")
            log("daemon rejected AUTH2 (wrong token?); link dropped")
            return
        self.authed = True
        log(f"HELLO: negotiated protocol v{self.peer_version} + auth OK")

    def request_screenshot(self, region=None, delta=True):
        """Request a screenshot. Returns a dict with the decoded pixmap parts:

            {width, height, depth, row_bytes, clut: bytes, pixels: bytes,
             region: (x, y, w, h) or None, enc, gen, wire_bytes}

        or None on failure. Two wire formats:

        v2 (daemon 0.8d46+), tried first:
            SCREENSHOT2:<x>:<y>:<w>:<h>:<flags>:<baseGen>   ->
            IMAGE2:<w>:<h>:<depth>:<rowBytes>:<clutCount>:<rx>:<ry>:<rw>:<rh>:<enc>:<gen>:<dataSize>\\n
            <CLUT><payload>
        where the guest crops to the region BEFORE the transfer, packs each row
        with PackBits (enc 1), and — when the host names the generation it holds
        and asks for the full screen — sends only the rows that changed since
        (enc 2). The 768 KB raw pixmap that cost ~4 s over slirp becomes tens of
        KB, or a few hundred bytes when nothing moved (measured 2026-08-30).

        legacy, used when the daemon answers the v2 verb with its "Invalid
        command format" frame (remembered per link):
            IMAGE:<w>:<h>:<depth>:<rowBytes>:<clutCount>:<dataSize>\\n
            <clutCount*3 CLUT bytes><dataSize pixel bytes>
        Read length-framed — the same content-agnostic approach as commands.
        """
        if not self.connected or not self.client_socket:
            return None
        link = (self.link_epoch, self.link_generation)
        if self.shot_link != link:
            self.shot_link = link
            self.shot_v2 = None
            self.shot_prev = None
        self.shot_error = None
        if self.shot_v2 is not False:
            shot = self._request_screenshot_v2(region, delta)
            if shot is not None or self.shot_v2 is not False:
                return shot
            # fell through: the daemon does not speak v2 -> legacy, once per link
        shot = self._request_screenshot_legacy()
        if shot is not None and region is not None:
            shot["region"] = tuple(region)   # crop host-side, as before
        return shot

    def _request_screenshot_v2(self, region, delta):
        """The IMAGE2 exchange. Sets self.shot_v2 False (and returns None) when
        the daemon rejects the verb, so the caller can fall back exactly once."""
        if not self._drain():
            self._mark_disconnected("drain detected closed socket")
            return None
        if region is not None:
            rx, ry, rw, rh = (int(v) for v in region)
            if rw <= 0 or rh <= 0:
                return None
        else:
            rx, ry, rw, rh = 0, 0, 0, 0
        full = region is None
        base_gen = 0
        flags = 1 | 4                               # PackBits rows, Up-predicted (enc 3)
        if delta and full and self.shot_prev is not None:
            flags |= 2
            base_gen = self.shot_prev["gen"]
        verb = f"SCREENSHOT2:{rx}:{ry}:{rw}:{rh}:{flags}:{base_gen}"
        try:
            self.client_socket.sendall(verb.encode("mac_roman"))
        except OSError as e:
            self._mark_disconnected(f"send failed: {e}")
            return None

        buf = bytearray()
        wire = [0]

        def _fill():
            chunk = self.client_socket.recv(65536)
            if not chunk:
                raise ConnectionError("peer closed during screenshot")
            buf.extend(chunk)
            wire[0] += len(chunk)

        def _read_line():
            while True:
                cr = buf.find(b"\r")
                lf = buf.find(b"\n")
                idx = min([x for x in (cr, lf) if x >= 0], default=-1)
                if idx >= 0:
                    line = bytes(buf[:idx])
                    del buf[:idx + 1]
                    return line
                _fill()

        def _read_exact(n):
            while len(buf) < n:
                _fill()
            data = bytes(buf[:n])
            del buf[:n]
            return data

        def _swallow_status_frame(first_line):
            """Consume the rest of a STATUS frame whose first line we hold, so
            the wire stays in step. Returns the STDERR text."""
            # Two encoders write this frame: SendCommandResult skips the data
            # block entirely at STDOUT:0, the hand-written rejection frames emit
            # an empty one. Walk lines to STDERR (empties tolerated), then read
            # exactly what is due — never one line more, since a read past the
            # frame blocks on a live socket until the 30 s timeout.
            err = b""
            for _ in range(8):
                line = _read_line()
                if line.startswith(b"STDERR:"):
                    break
                if line.startswith(b"STDOUT:"):
                    n = int(line.split(b":")[1])
                    if n > 0:
                        _read_exact(n); _read_line()
            else:
                raise ValueError("STATUS frame without STDERR")
            n = int(line.split(b":")[1])
            if n > 0:
                err = _read_exact(n); _read_line()
            _read_line()                             # end marker
            return err.decode("mac_roman", "replace")

        try:
            self.client_socket.settimeout(SCREENSHOT_TIMEOUT)
            header = _read_line()
            if header.startswith(b"STATUS:"):
                err = _swallow_status_frame(header)
                if "Invalid command" in err:
                    log("screenshot: daemon predates IMAGE2 -> legacy SCREENSHOT for this link")
                    self.shot_v2 = False
                else:
                    log(f"screenshot v2: daemon error {err!r}")
                    self.shot_error = err.strip()
                return None
            if not header.startswith(b"IMAGE2:"):
                log(f"screenshot v2: unexpected header {header[:48]!r}")
                self._mark_disconnected("screenshot v2 header desync")
                return None
            parts = header.split(b":")
            if len(parts) < 13:
                log(f"screenshot v2: malformed header {header[:64]!r}")
                self._mark_disconnected("screenshot v2 malformed header")
                return None
            w, h, depth, rb, cc, ox, oy, ow, oh, enc, gen, ds = (int(parts[i]) for i in range(1, 13))
            if not (0 <= ds <= MAX_DECLARED) or not (0 <= cc <= 256) or enc not in (0, 1, 2, 3):
                log(f"screenshot v2 declared out of range data={ds} clut={cc} enc={enc}; dropping link")
                self._mark_disconnected("screenshot oversized declared length")
                return None
            clut = _read_exact(cc * 3) if cc > 0 else b""
            payload = _read_exact(ds)
            self.shot_v2 = True
        except socket.timeout:
            # The request is still in the daemon's receive buffer, unanswered.
            # Keeping the link means the NEXT request lands behind it and the
            # daemon reads both as one line ("PINGSTATSCREENSHOT2:…" in its
            # console, 2026-08-30, a greedy foreground app starving it for
            # 76 s): every later verb then fails until the link is dropped.
            # Drop it now; the daemon redials with a clean stream.
            log(f"screenshot v2 read timeout after {SCREENSHOT_TIMEOUT}s; got {len(buf)}B — dropping link so the daemon redials clean")
            self._mark_disconnected("screenshot timeout; the unanswered request would desync the next one")
            return None
        except ValueError as e:
            log(f"screenshot v2 read error: {e}; got {len(buf)}B")
            return None
        except (OSError, ConnectionError) as e:
            self._mark_disconnected(f"recv error during screenshot: {e}")
            return None
        finally:
            try:
                if self.client_socket:
                    self.client_socket.settimeout(None)
            except OSError:
                pass

        # Decode the payload into a plain pixmap (whole frame or the region).
        try:
            is_full = (ox == 0 and oy == 0 and ow == w and oh == h)
            if enc == 2:
                prev = self.shot_prev
                if prev is None or not is_full or prev["gen"] != gen - 1 \
                        or (prev["width"], prev["height"], prev["depth"], prev["row_bytes"]) != (w, h, depth, rb):
                    log(f"screenshot v2: delta gen={gen} without a matching base; dropping link")
                    self._mark_disconnected("screenshot delta without base")
                    return None
                runs = screenshot_decode.parse_delta(payload, rb, packed=True)
                pixels = screenshot_decode.apply_delta(prev["pixels"], rb, h, runs)
                changed = sum(len(d) // rb for _, d in runs)
                log(f"screenshot v2 {w}x{h} depth={depth} enc=2 gen={gen} rows_changed={changed} wire={wire[0]}B")
            else:
                # enc 0/1/3 rows travel at the image width, full frame or not
                # (screenshot.c emits subRB); only a delta uses rowBytes. A card
                # that pads its rows (G4 1920x1080x8: rowBytes 2048) made every
                # full frame fail until 2026-12-04, so widen it back to rb.
                sub_rb = _region_row_bytes(ow, depth)
                pixels = screenshot_decode.decode_rows(enc, payload, oh, sub_rb)
                if is_full:
                    pixels = screenshot_decode.pad_rows(pixels, oh, sub_rb, rb)
                log(f"screenshot v2 {w}x{h} depth={depth} region={ox},{oy},{ow},{oh} enc={enc} gen={gen} wire={wire[0]}B")
        except ValueError as e:
            log(f"screenshot v2 decode failed: {e}")
            return None

        if is_full:
            pixels_rb = rb
            shot = {"width": w, "height": h, "depth": depth, "row_bytes": rb,
                    "clut": clut, "pixels": pixels, "region": None}
            if gen > 0:
                self.shot_prev = {"gen": gen, "width": w, "height": h, "depth": depth,
                                  "row_bytes": rb, "pixels": pixels}
        else:
            # The guest already cropped: hand back a pixmap of the region's size.
            shot = {"width": ow, "height": oh, "depth": depth, "row_bytes": _region_row_bytes(ow, depth),
                    "clut": clut, "pixels": pixels, "region": None,
                    "region_origin": (ox, oy)}
        shot.update({"enc": enc, "gen": gen, "wire_bytes": wire[0]})
        return shot

    def _request_screenshot_legacy(self):
        """The original IMAGE exchange (daemon < 0.8d46): whole screen, raw."""
        if not self.connected or not self.client_socket:
            return None
        if not self._drain():
            self._mark_disconnected("drain detected closed socket")
            return None
        try:
            self.client_socket.sendall("SCREENSHOT".encode("mac_roman"))
        except OSError as e:
            self._mark_disconnected(f"send failed: {e}")
            return None

        buf = bytearray()

        def _fill():
            chunk = self.client_socket.recv(65536)
            if not chunk:
                raise ConnectionError("peer closed during screenshot")
            buf.extend(chunk)

        def _read_line():
            # The daemon terminates the header with CR (0x0D) — classic-Mac C
            # maps '\n' to CR — so accept either CR or LF as the line end.
            while True:
                cr = buf.find(b"\r")
                lf = buf.find(b"\n")
                idx = min([x for x in (cr, lf) if x >= 0], default=-1)
                if idx >= 0:
                    line = bytes(buf[:idx])
                    del buf[:idx + 1]
                    return line
                _fill()

        def _read_exact(n):
            while len(buf) < n:
                _fill()
            data = bytes(buf[:n])
            del buf[:n]
            return data

        try:
            self.client_socket.settimeout(SCREENSHOT_TIMEOUT)
            header = _read_line()
            if not header.startswith(b"IMAGE:"):
                # Daemon reported an error (e.g. capture failed) as a STATUS frame.
                log(f"screenshot: non-IMAGE response {header[:48]!r}")
                return None
            parts = header.split(b":")
            if len(parts) < 7:
                log(f"screenshot: malformed header {header[:48]!r}")
                return None
            w, h, depth, rb, cc, ds = (int(parts[i]) for i in range(1, 7))
            if not (0 <= ds <= MAX_DECLARED) or not (0 <= cc <= 256):
                # Untrustworthy header: reading it would desync the wire.
                log(f"screenshot declared out of range data={ds} clut={cc}; "
                    f"dropping link")
                self._mark_disconnected("screenshot oversized declared length")
                return None
            clut = _read_exact(cc * 3) if cc > 0 else b""
            pixels = _read_exact(ds)
            log(f"screenshot {w}x{h} depth={depth} rowBytes={rb} clut={cc} data={ds}B")
            return {"width": w, "height": h, "depth": depth,
                    "row_bytes": rb, "clut": clut, "pixels": pixels,
                    "region": None, "enc": 0, "gen": 0, "wire_bytes": ds + cc * 3}
        except (socket.timeout, ValueError) as e:
            log(f"screenshot read error: {e}; got {len(buf)}B")
            return None
        except (OSError, ConnectionError) as e:
            self._mark_disconnected(f"recv error during screenshot: {e}")
            return None
        finally:
            try:
                if self.client_socket:
                    self.client_socket.settimeout(None)
            except OSError:
                pass

    def put_file(self, mac_path, type_bytes, creator_bytes, data, rsrc):
        """WRITEFILE: stream a file (both forks + type/creator) to the Mac.

        Sends the binary-clean, length-framed daemon frame:
          WRITEFILE:<pathLen>:<typeHex8>:<creatorHex8>:<dataLen>:<rsrcLen>\\n
                    <pathBytes><dataBytes><rsrcBytes>
        and returns the daemon's STATUS reply string. The fork bytes go out as
        RAW bytes (NOT through the lossy mac_roman encode used for commands)."""
        if not self.connected or not self.client_socket:
            return None
        if not self._drain():
            self._mark_disconnected("drain detected closed socket")
            return None
        path_bytes = mac_path.encode("mac_roman", errors="replace")
        type_hex = bytes(type_bytes[:4].ljust(4, b" ")).hex()
        creator_hex = bytes(creator_bytes[:4].ljust(4, b" ")).hex()
        header = (f"WRITEFILE:{len(path_bytes)}:{type_hex}:{creator_hex}:"
                  f"{len(data)}:{len(rsrc)}\n").encode("ascii")
        # Sent in slices, each with its own stall bound: one unbounded sendall of a
        # multi-MB frame blocked this server for good when the guest stopped reading
        # (a Macintosh SE/30 on MacTCP with an 8 KB receive buffer froze mid-transfer,
        # 2026-11-28) - every later command on the control port then hung behind it.
        # A slice that cannot leave within WRITEFILE_STALL_S means the guest has
        # stopped draining; the frame is half-sent, so the link is torn down.
        frame = memoryview(header + path_bytes + data + rsrc)
        try:
            self.client_socket.settimeout(WRITEFILE_STALL_S)
            for off in range(0, len(frame), WRITEFILE_SLICE):
                self.client_socket.sendall(frame[off:off + WRITEFILE_SLICE])
        except socket.timeout:
            self._mark_disconnected(
                f"WRITEFILE stalled: guest read nothing for {WRITEFILE_STALL_S:.0f} s "
                f"after {off} of {len(frame)} B")
            return None
        except OSError as e:
            self._mark_disconnected(f"send failed: {e}")
            return None
        log(f"WRITEFILE {mac_path!r} data={len(data)}B rsrc={len(rsrc)}B")
        resp = b""
        try:
            self.client_socket.settimeout(LONG_TIMEOUT)
            while True:
                chunk = self.client_socket.recv(4096)
                if not chunk:
                    self._mark_disconnected("recv 0 during WRITEFILE")
                    break
                resp += chunk
                if b"\r\r" in resp or b"\n\n" in resp or b"\r\n\r\n" in resp:
                    break
        except socket.timeout:
            log("WRITEFILE reply timeout")
        except OSError as e:
            self._mark_disconnected(f"recv error: {e}")
        finally:
            try:
                if self.client_socket:
                    self.client_socket.settimeout(None)
            except OSError:
                pass
        return resp.decode("mac_roman", errors="replace") if resp else None

    def get_file(self, mac_path, verb="READFILE:"):
        """READFILE: pull a file's forks back. Returns (type, creator, data, rsrc)
        or None on failure / error frame.

        verb="READFILE/R:" (daemon 0.8d71) sends "<offset>:<length>:<path>" as
        mac_path and gets one byte range of the resource fork in the same FILE:
        frame (data 0, rsrc = the range). An older daemon answers it with a
        STATUS frame, which lands here as None: the caller falls back."""
        if not self.connected or not self.client_socket:
            return None
        if not self._drain():
            self._mark_disconnected("drain detected closed socket")
            return None
        try:
            self.client_socket.sendall((verb + mac_path).encode("mac_roman",
                                                                errors="replace"))
        except OSError as e:
            self._mark_disconnected(f"send failed: {e}")
            return None

        buf = bytearray()

        def _fill():
            chunk = self.client_socket.recv(65536)
            if not chunk:
                raise ConnectionError("peer closed during READFILE")
            buf.extend(chunk)

        def _read_line():
            while True:
                cr = buf.find(b"\r")
                lf = buf.find(b"\n")
                idx = min([x for x in (cr, lf) if x >= 0], default=-1)
                if idx >= 0:
                    line = bytes(buf[:idx])
                    del buf[:idx + 1]
                    return line
                _fill()

        def _read_exact(n):
            while len(buf) < n:
                _fill()
            data = bytes(buf[:n])
            del buf[:n]
            return data

        try:
            self.client_socket.settimeout(LONG_TIMEOUT)
            header = _read_line()
            if not header.startswith(b"FILE:"):
                log(f"READFILE: non-FILE response {header[:64]!r}")
                return None
            parts = header.split(b":")
            if len(parts) < 5:
                log(f"READFILE: malformed header {header[:64]!r}")
                return None
            type_bytes = bytes.fromhex(parts[1].decode("ascii"))
            creator_bytes = bytes.fromhex(parts[2].decode("ascii"))
            data_len = int(parts[3])
            rsrc_len = int(parts[4])
            if not (0 <= data_len <= MAX_DECLARED) or not (0 <= rsrc_len <= MAX_DECLARED):
                log(f"READFILE declared length out of range data={data_len} "
                    f"rsrc={rsrc_len}; dropping link")
                self._mark_disconnected("READFILE oversized declared length")
                return None
            data = _read_exact(data_len)
            rsrc = _read_exact(rsrc_len)
            log(f"READFILE {mac_path!r} data={data_len}B rsrc={rsrc_len}B")
            return (type_bytes, creator_bytes, data, rsrc)
        except (socket.timeout, ValueError) as e:
            log(f"READFILE read error: {e}")
            return None
        except (OSError, ConnectionError) as e:
            self._mark_disconnected(f"recv error during READFILE: {e}")
            return None
        finally:
            try:
                if self.client_socket:
                    self.client_socket.settimeout(None)
            except OSError:
                pass

    def close(self):
        if self.client_socket:
            try:
                self.client_socket.close()
            except OSError:
                pass
        if self.server_socket:
            try:
                self.server_socket.close()
            except OSError:
                pass
        self.connected = False


def split_ctrl_auth(request):
    """Strip an optional leading 'AUTH:<token>' line from a control request.

    Returns (command, token) where token is the presented secret (str) or None if
    no AUTH line was sent. The AUTH line is always stripped when present, so a
    client configured with a token works whether or not the server enforces one.
    """
    if request.startswith("AUTH:"):
        nl = request.find("\n")
        if nl < 0:
            return "", request[len("AUTH:"):]        # auth line only, no command
        return request[nl + 1:].lstrip("\n"), request[len("AUTH:"):nl]
    return request, None


def split_ctrl_deadline(request):
    """Strip an optional leading 'DEADLINE:<unix-seconds>' line. -> (command, deadline).

    The sibling of `split_ctrl_auth`, and it exists because of a measured defect:
    the control port is ONE accept loop, so while a command runs, further clients
    wait in the kernel backlog where the server cannot see them at all. A client
    whose own timeout expires there is gone — and the server still accepts its
    connection afterwards and RUNS the command. Reported failure, real effect.

    Reproduced 2026-08-04 with a harmless verb: client B gave up after 1.0 s and
    CLOSED its socket; the server logged `verb: 'PROCLIST'` about four seconds
    later, while a screenshot ahead of it finished. The exposure is not academic
    — an `mpw_execute` running a link holds the port for minutes (AE_SCRIPT_TIMEOUT
    is five), while the MCP client's default timeout is 30 s.

    Why a deadline and not a liveness check: there is none to be had. A closed
    peer is indistinguishable from a polite one, because `nc` half-closes as soon
    as its stdin ends — every well-behaved `printf ... | nc` sends FIN while still
    waiting for its reply. FIN therefore cannot mean "gave up". The client is the
    only party that knows when it stops caring, so it says so.

    ABSOLUTE, not a TTL: the server cannot know when the request was sent, only
    when it accepted it — and that interval is precisely the question. An
    absolute instant is exact where a duration would be a guess.

    The clock that counts is THIS machine's. The socket is always loopback, but
    the caller need not be: the parallel session drives this port by ssh from
    another host, so a deadline computed with ITS clock carries the skew between
    them. It solved that correctly by computing the deadline Mac-side inside its
    relay (measured skew Jetson-to-Mac: -0.24 s, most of it the round trip of
    the measurement itself). The rule is therefore not "both ends share a clock"
    — an earlier version of this note said that and it is false for any remote
    driver — but: compute the deadline on the clock the SERVER reads, or accept
    the skew knowingly.

    Absent or malformed, the deadline is None and behaviour is unchanged.
    """
    if request.startswith("DEADLINE:"):
        nl = request.find("\n")
        head = request[len("DEADLINE:"):nl if nl >= 0 else len(request)]
        rest = request[nl + 1:].lstrip("\n") if nl >= 0 else ""
        try:
            return rest, float(head)
        except ValueError:
            return rest, None          # unreadable -> behave as if not sent
    return request, None


def ctrl_authorized(token):
    """Whether a control request bearing `token` (str or None) may proceed.

    Open by default (no CTRL_TOKEN configured). When a token IS configured the
    check is fail-closed: a missing or mismatched token is rejected, compared in
    constant time to avoid leaking the secret by timing.
    """
    if not CTRL_TOKEN:
        return True
    if token is None:
        return False
    return hmac.compare_digest(token.encode("utf-8"), CTRL_TOKEN)


def _recv_control_command(conn):
    """Read one command from a control client.

    Handles both clients: send_command.py shuts down its write side (EOF),
    the MCP layer sends '<command>\\n\\n' and keeps the socket open. So read
    until a '\\n\\n' terminator OR EOF.
    """
    conn.settimeout(6.0)
    data = b""
    try:
        while True:
            chunk = conn.recv(4096)
            if not chunk:
                break               # EOF (send_command.py)
            data += chunk
            if len(data) > MAX_CTRL_REQUEST:
                # Bounded read: a local client can't stream unbounded into memory.
                # Raised into run_control_server's handler, which replies ERROR.
                raise ValueError(
                    f"control request exceeds {MAX_CTRL_REQUEST} bytes")
            if b"\n\n" in data:
                break               # terminator (MCP / mac_connection)
    except socket.timeout:
        pass
    # Strip the terminator, NOT the text: a plain strip() also ate the trailing
    # space of "TYPE:...e f " - mac_type sends 12-character chunks, so every chunk
    # that ended in a space lost it, on every guest ("a b c d e fg h", SE/30,
    # 2026-12-09; it looked like a key-code problem for an hour).
    return data.decode("utf-8", errors="replace").strip("\r\n")


def notes_payload(window=600):
    """One line for the NOTES field, or "" when the channel is quiet.

    Announcing, not routing. The control port carries no identity — every client
    opens a socket per command and closes it — so the server cannot know WHO is
    asking and must not pretend to. It reports THAT the channel has something;
    `notes.py list` reads the caller's own session name from its environment and
    is the only side that can say whether it is addressed to them.

    Counts and a pointer, never the note text. The field is length-delimited so
    arbitrary text would be safe to transport, but a body carrying a CR would
    still break every line-oriented reader downstream, and the text is one
    command away for anyone who wants it.

    Never raises: this runs on the path of every control response.
    """
    if notes is None:
        return ""
    try:
        lines = notes.read()
        open_count = len(notes.open_notes(lines))
        fresh = len(notes.recent(notes.all_notes(lines),
                                 datetime.datetime.now(), window))
        if not (open_count or fresh):
            return ""
        parts = []
        if open_count:
            parts.append(f"{open_count} open")
        if fresh:
            parts.append(f"{fresh} in the last {window // 60}m")
        # ASCII only. The declared length counts CHARACTERS here, as everywhere
        # on this port, so a non-ASCII body would desync any reader that counted
        # bytes instead. Not a question worth leaving open in a wire format.
        return f"session channel: {', '.join(parts)} - run host/tools/notes.py list"
    except Exception:
        return ""


def with_notes(frame):
    """Splice the optional NOTES field in before the frame's terminator.

    A named field appended at the END is the one extension this protocol takes
    without a flag day: every reader in the tree seeks its fields BY NAME —
    `mac_connection` walks lines and skips what it does not recognise,
    `smoke_e2e` and `build.py` search for their tags, `send_command` does not
    parse at all — so a field nobody looks for is a field nobody trips over.
    Verified against all four before this was written, because "it should be
    ignored" is a prediction and the parsers are checkable.

    Only the normal response path carries it. The two early rejections (control
    auth, no daemon linked) are left alone: a caller being told the bridge is
    down does not need a second subject in the same breath.
    """
    payload = notes_payload()
    if not payload or not frame.endswith("\r\r"):
        return frame
    return f"{frame[:-1]}NOTES:{len(payload)}\r{payload}\r\r"


HOST_SIDE_VERBS = ("MACSTATUS", "DOCTOR", "HOSTSHOT")
HOST_SIDE_PREFIXES = ("HOSTSHOT:", "HOSTKEY:", "HOSTCLICK:", "HOSTHOLDSHOT:")


def is_host_side(cmd):
    """True for a control verb answered on the host without the daemon link.

    These are served at once, beside a command that holds the daemon, because
    they are the tools for the moment the guest is busy or stuck: the status,
    the cross-layer doctor, the host's view of the screen, and the host's real
    mouse and keyboard. HOSTMENU is NOT among them: it asks the guest which
    program owns the menu bar (PROCLIST) before it moves, so it needs the link."""
    cmd = (cmd or "").strip()
    return cmd in HOST_SIDE_VERBS or cmd.startswith(HOST_SIDE_PREFIXES)


def run_control_server(server):
    """Non-TTY production path: serve control commands, auto-re-accept the Mac."""
    bind_addr, bind_src = host_config.resolve_control_bind()
    control = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    control.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    control.bind((bind_addr, CONTROL_PORT))
    control.listen(5)
    control.settimeout(1.0)
    log(f"Control port on {bind_addr}:{CONTROL_PORT} (send_command.py / MCP)")
    log(f"  control bind from: {bind_src}")
    if not host_config.control_bind_is_local(bind_addr):
        log("  reachable from the network — token auth REQUIRED and active")

    last_io = time.monotonic()   # last time we exchanged anything with the daemon
    missed = 0                   # consecutive unanswered heartbeats
    waiting_logged = False       # "waiting for daemon" logged once per outage

    # One command at a time reaches the daemon — its link is a single stream —
    # but the CONTROL PORT must not be one-at-a-time as well. It was until
    # 2026-12-16: a `Files -r` over an AppleShare volume held the only thread
    # for its whole 240 s budget, and mac_status, bridge_doctor and
    # mac_host_screenshot — the three tools meant for exactly that moment —
    # timed out as if the host server were dead. Now the accept loop only reads
    # requests: host-side verbs are answered at once, everything that needs the
    # daemon is queued for one worker, and `daemon_lock` is held by whoever
    # talks to the daemon socket (the worker, a heartbeat, a STAT, a re-accept).
    daemon_lock = threading.Lock()
    work = queue.Queue()
    busy = {"cmd": None, "since": None}

    def _serve(ctrl_conn, cmd):
        nonlocal last_io, missed
        try:
            # Optional control-port auth (loopback boundary). Strip any leading
            # AUTH: line, then gate: with a token configured, an absent/wrong one
            # is rejected before the command ever reaches the daemon.
            cmd, ctrl_token = split_ctrl_auth(cmd)
            cmd, ctrl_deadline = split_ctrl_deadline(cmd)
            # Refuse BEFORE dispatch, never after: the whole point is that a
            # caller who has stopped listening must not have its LAUNCH, KEY,
            # CLICK or SWAPSELF change the guest anyway. A verb that only
            # reads is refused too — a client that is gone cannot use the
            # answer either, and one rule is easier to trust than two.
            if ctrl_deadline is not None and time.time() > ctrl_deadline:
                late = time.time() - ctrl_deadline
                log(f"expired: {redact_secrets(cmd)[:50]!r} — caller's deadline "
                    f"passed {late:.1f}s ago, NOT executed")
                msg = (f"the caller's deadline passed {late:.1f}s before this "
                       "reached the front of the queue, so it was NOT executed. "
                       "The guest link serves one command at a time; a long "
                       "one (a link, a screenshot) makes the next wait.")
                ctrl_conn.sendall(
                    f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(msg)}\r{msg}\r\r".encode(
                        "utf-8"))
                return            # finally: closes the conn
            if not ctrl_authorized(ctrl_token):
                log("control auth: rejected (missing/invalid token)")
                msg = "control auth required"
                ctrl_conn.sendall(
                    f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(msg)}\r{msg}\r\r".encode(
                        "utf-8"))
                return            # finally: closes the conn
            if cmd and REMOTE_GUEST and cmd.startswith("HOST"):
                msg = (f"{cmd.split(':', 1)[0]} acts on this Mac's own screen and mouse, but this server instance "
                       f"serves a guest on another machine (APPLEBRIDGE_REMOTE_GUEST=1) - refused, it would drive the wrong guest.")
                log(f"refused {redact_secrets(cmd)[:40]!r}: remote-guest instance")
                ctrl_conn.sendall(f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(msg)}\r{msg}\r\r".encode("utf-8"))
                return
            if cmd:
                # Fail fast and LOUD when the daemon isn't linked. Every verb
                # below needs it, and a bare "No response" tells the user
                # nothing about which layer broke. MACSTATUS is exempt — it is
                # answered host-side precisely so it can report that.
                # HOSTSHOT joins the exemption for a stronger reason than
                # MACSTATUS: it photographs the HOST's screen and never
                # touches the daemon, and the moment it is most needed is
                # exactly the moment the daemon cannot answer — a menu or a
                # modal tracking loop owning the guest.
                if not server.connected and cmd not in ("MACSTATUS", "DOCTOR",
                                                        "HOSTSHOT") \
                        and not cmd.startswith("HOSTSHOT:") \
                        and not cmd.startswith("HOSTKEY:"):
                    # Name the layer that is ACTUALLY broken. The old fixed
                    # paragraph always blamed the Ethernet adapter, which
                    # misleads whenever the cause is a disabled launchd job,
                    # a slirp backend, a duplicated .154 alias — or simply a
                    # guest that has not finished booting.
                    msg = not_connected_message(REMOTE_GUEST, GUEST_NAME,
                                                bridge_doctor)
                    log(f"rejected {redact_secrets(cmd)[:40]!r}: no daemon connected")
                    ctrl_conn.sendall(
                        f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(msg)}\r{msg}\r\r".encode(
                            "utf-8"))
                    return            # finally: closes the conn
                if cmd.startswith("HOSTKEY:"):
                    # Post a keystroke to the HOST (not the guest), so a
                    # remote session can reach macOS itself.
                    #
                    # The one use that justifies it: a screenshot taken by
                    # the SYSTEM rather than by us. Measured 2026-08-05 —
                    # our own screencapture returns wallpaper from here
                    # (a background process has no window server
                    # connection, and no TCC grant changes that), while the
                    # system hotkey Cmd-Shift-3 is served by macOS's own
                    # screenshot component, which has the rights we lack.
                    # So we do not photograph; we ask the system to.
                    #
                    # HOSTKEY:<text>[:<modifiers>] — e.g. HOSTKEY:3:cmd,shift.
                    # This goes to whatever is frontmost ON THE MAC, so it
                    # is deliberately a separate verb from KEY: (the guest)
                    # and reads as host-global at the call site.
                    if guest_input is None:
                        m = "guest_input is not importable on this host"
                        out = f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(m)}\r{m}\r\r"
                    else:
                        try:
                            parts = cmd[len("HOSTKEY:"):].split(":")
                            text = parts[0]
                            mods = parts[1] if len(parts) > 1 and parts[1] else None
                            if not text:
                                raise ValueError("no key given")
                            argv = []
                            if mods:
                                argv += guest_input.modifier_args(mods)[0]
                            argv += [f"t:{text}"]
                            if mods:
                                argv += guest_input.modifier_args(mods)[1]
                            guest_input._run(["cliclick"] + argv,
                                             timeout=guest_input.STEP_TIMEOUT)
                            body = f"hostkey {text}" + (f" +{mods}" if mods else "")
                            out = (f"STATUS:0\rSTDOUT:{len(body)}\r{body}"
                                   f"\rSTDERR:0\r\r")
                            log(f"hostkey {text!r} mods={mods}")
                        except Exception as e:
                            m = f"hostkey failed: {e}"
                            out = f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(m)}\r{m}\r\r"
                elif cmd == "HOSTSHOT" or cmd.startswith("HOSTSHOT:"):
                    # The HOST's screen, captured in THIS process — which is
                    # the whole point of putting it here rather than leaving
                    # it to the caller.
                    #
                    # Measured 2026-08-04: `screencapture` run from an ssh
                    # session returns exit 0 and a full-size image with NO
                    # WINDOWS in it — wallpaper and menu bar only. Windows
                    # belong to the WindowServer session an ssh process is
                    # not attached to, and granting TCC does not change that,
                    # because it is not a permission question. So the remote
                    # session driving this Mac could OPEN a menu with
                    # cliclick and had no way to READ it.
                    #
                    # This server is a LaunchAgent in `gui/501`, type login —
                    # the Aqua session. Moving the capture here moves it into
                    # a session that can see windows, and costs the caller
                    # nothing but a verb. `mac_host_screenshot` cannot do
                    # this job: MCP is stdio, one server per session, running
                    # wherever its session runs — there is no way for another
                    # machine's session to reach this one's.
                    region = None
                    if ":" in cmd:
                        try:
                            rx, ry, rw, rh = (int(v) for v in cmd.split(":")[1:5])
                            region = (rx, ry, rw, rh)
                        except (ValueError, IndexError):
                            region = None
                    out = hostshot_reply(region)
                elif cmd.lower() == "screenshot" or cmd.lower().startswith("screenshot:"):
                    # Optional crop: "screenshot:x:y:w:h" decodes only that region.
                    region = None
                    if ":" in cmd:
                        try:
                            rx, ry, rw, rh = (int(v) for v in cmd.split(":")[1:5])
                            region = (rx, ry, rw, rh)
                        except (ValueError, IndexError):
                            region = None
                    t_shot = time.time()
                    shot = server.request_screenshot(region=region)
                    try:
                        png = screenshot_png(shot, region=region)
                    except Exception as e:
                        png = None
                        log(f"screenshot decode failed: {e}")
                    if png:
                        b64 = base64.b64encode(png).decode("ascii")
                        # Framed STATUS/STDOUT so the MCP text parser extracts
                        # the base64 PNG into stdout (base64 is ASCII-safe).
                        # A trailing SHOTINFO field (same shape as NOTES, read
                        # by name, skipped by older readers) carries the wire
                        # cost so a caller sees which leg it paid: enc 0 raw,
                        # 1 PackBits rows, 2 row delta.
                        ms = int((time.time() - t_shot) * 1000)
                        note = (f"enc={shot.get('enc', 0)} gen={shot.get('gen', 0)} "
                                f"wire_bytes={shot.get('wire_bytes', 0)} elapsed_ms={ms}")
                        out = f"STATUS:0\rSTDOUT:{len(b64)}\r{b64}\rSTDERR:0\rSHOTINFO:{len(note)}\r{note}\r\r"
                        log(f"screenshot -> {len(png)}B PNG ({len(b64)}B base64) {note}")
                    else:
                        why = too_large_advice(getattr(server, "shot_error", None)) or "Screenshot failed"
                        out = f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(why.encode('utf-8'))}\r{why}\r\r"
                elif cmd == "MACSTATUS":
                    # Liveness, answered HOST-side so it never hangs when the
                    # daemon is down. Reports the host's connection/heartbeat
                    # view, then merges the daemon's STAT counters if reachable.
                    now = time.monotonic()
                    fields = [
                        f"host_connected={1 if server.connected else 0}",
                        f"idle_seconds={now - last_io:.1f}",
                        f"missed_heartbeats={missed}",
                        # Host-side on purpose: it identifies the LINK, so it
                        # must still be reported when the daemon is silent —
                        # which is exactly when a caller needs to know its
                        # long-running work has been orphaned.
                        f"link_epoch={server.link_epoch}",
                        f"link_generation={server.link_generation}",
                        # The verbs THIS host server routes that an older one would hand to ToolServer.
                        # A daemon can be newer than the host server serving it (an update restarts the
                        # guest, not its agent): the Duo on 0.8d75 behind an old agent answered SETCLOCK
                        # with an empty STATUS:0 (2026-12-10), and an old CLIPSET route would decode
                        # CLIPSET:PICT:<b64> as text. Clients check this list as well as the daemon build.
                        f"hostfeat={','.join(HOST_FEATURES)}",
                    ]
                    daemon_ok = 0
                    draw = None
                    # A command in flight owns the daemon socket. Asking STAT
                    # now would interleave two requests on one stream, so say
                    # what the daemon is busy with instead of waiting for it —
                    # waiting is what made mac_status time out for four minutes
                    # behind a `Files -r` over AppleShare (2026-12-16).
                    if server.connected and daemon_lock.acquire(blocking=False):
                        try:
                            draw = server.send_raw("STAT", timeout=4.0)
                        finally:
                            daemon_lock.release()
                    elif server.connected and busy["cmd"] is not None:
                        fields.append("daemon_busy=1")
                        fields.append(f"busy_seconds={now - busy['since']:.1f}")
                        fields.append("busy_cmd=" + redact_secrets(busy["cmd"])[:60]
                                      .replace(";", ",").replace("\r", " "))
                    if draw:
                        # The daemon frames with CR (classic-Mac C maps
                        # source '\r' -> 0x0A), so read the STDOUT length
                        # digits and skip ONE separator rather than assume
                        # which newline byte it is.
                        k = draw.find("STDOUT:")
                        if k >= 0:
                            d = k + 7
                            while d < len(draw) and draw[d].isdigit():
                                d += 1
                            try:
                                n = int(draw[k + 7:d])
                                body = draw[d + 1:d + 1 + n]
                                if body:
                                    fields.append(body)
                                    daemon_ok = 1
                            except ValueError:
                                pass
                    fields.append(f"daemon_responding={daemon_ok}")
                    payload = ";".join(fields)
                    out = f"STATUS:0\rSTDOUT:{len(payload)}\r{payload}\rSTDERR:0\r\r"
                    log(f"mac_status -> {payload}")
                elif cmd == "DOCTOR":
                    # Cross-layer diagnosis, answered HOST-side (like
                    # MACSTATUS) so it works with the daemon down — which is
                    # exactly when it is needed. JSON payload; the MCP tool
                    # renders it. Note the MCP layer ALSO runs the same
                    # module locally, so a dead host server still gets a
                    # report; this verb serves the plain `nc` path.
                    if bridge_doctor is None:
                        m = "bridge_doctor module not deployed"
                        out = f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(m)}\r{m}\r\r"
                    else:
                        try:
                            payload = json.dumps(bridge_doctor.collect())
                            out = (f"STATUS:0\rSTDOUT:{len(payload)}\r{payload}"
                                   f"\rSTDERR:0\r\r")
                            log("doctor -> "
                                f"{json.loads(payload)['verdict']}")
                        except Exception as e:
                            m = f"doctor failed: {e}"
                            out = f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(m)}\r{m}\r\r"
                elif cmd.startswith("HOSTCLICK:"):
                    # Click the guest's REAL mouse at guest coords — the only
                    # way to reach modal dialogs / menus (their tracking loops
                    # poll the hardware pointer). Handled HOST-side; needs
                    # cliclick on PATH + Accessibility permission for this
                    # process. Args: HOSTCLICK:guestX:guestY[:count].
                    if guest_input is None:
                        m = "guest_input module not deployed"
                        out = f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(m)}\r{m}\r\r"
                    else:
                        try:
                            p = cmd[len("HOSTCLICK:"):].split(":")
                            gx, gy = int(p[0]), int(p[1])
                            count = int(p[2]) if len(p) > 2 and p[2] else 1
                            with guest_input.Session() as s:
                                pt = s.point(gx, gy)
                                s.cliclick(guest_input.build_click(pt, count, None))
                            payload = json.dumps({"ok": True, "guest": [gx, gy],
                                                  "host": list(pt), "count": count})
                            out = (f"STATUS:0\rSTDOUT:{len(payload)}\r{payload}"
                                   f"\rSTDERR:0\r\r")
                            log(f"hostclick guest=({gx},{gy}) -> host={list(pt)}")
                        except Exception as e:
                            m = f"hostclick failed: {e}"
                            out = f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(m)}\r{m}\r\r"
                elif cmd.startswith("HOSTMENU:"):
                    # Pull down a menu with the REAL mouse in ONE gesture
                    # (title press -> drag to item -> release; split gestures
                    # leave the menu open and starve the daemon). Guest coords:
                    # HOSTMENU:titleX:titleY:itemX:itemY.
                    if guest_input is None:
                        m = "guest_input module not deployed"
                        out = f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(m)}\r{m}\r\r"
                    else:
                        try:
                            p = cmd[len("HOSTMENU:"):].split(":")
                            tx, ty, ix, iy = int(p[0]), int(p[1]), int(p[2]), int(p[3])
                            # Optional 5th field: the GUEST application that
                            # must own the menu bar. Optional because every
                            # existing caller predates it; named because a
                            # menu gesture is the one place where hitting the
                            # right window and the wrong program looks like
                            # success (see guest_front_app).
                            expect = p[4].strip() if len(p) > 4 and p[4].strip() else None
                            front = guest_front_app(server)
                            if expect and (front or "") != expect:
                                raise RuntimeError(
                                    f"{expect!r} does not own the guest menu bar "
                                    f"({front!r} does) — refusing, because the "
                                    "gesture would drive the wrong program's menu")
                            with guest_input.Session() as s:
                                tp = s.point(tx, ty)
                                ip = s.point(ix, iy)
                                s.cliclick(guest_input.build_menu_gesture(tp, ip))
                            # Report who WAS front even when nobody asked:
                            # a caller that did not think to check can still
                            # notice afterwards, and the cost is one field.
                            payload = json.dumps({"ok": True, "title": [tx, ty],
                                                  "item": [ix, iy],
                                                  "guest_front": front})
                            out = (f"STATUS:0\rSTDOUT:{len(payload)}\r{payload}"
                                   f"\rSTDERR:0\r\r")
                            log(f"hostmenu title=({tx},{ty}) item=({ix},{iy})")
                        except Exception as e:
                            m = f"hostmenu failed: {e}"
                            out = f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(m)}\r{m}\r\r"
                elif cmd.startswith("HOSTHOLDSHOT:"):
                    # Press-and-HOLD the guest's REAL mouse on a menu title,
                    # capture the open menu HOST-side, then ALWAYS release. For
                    # menus whose items you cannot know in advance (the
                    # Application menu's running-process list): HOSTMENU wants the
                    # item up front, HOSTCLICK does not hold. The capture is
                    # host-side because the daemon is starved while a menu
                    # tracking loop owns the guest. HOSTHOLDSHOT:titleX:titleY[:dwellMs].
                    if guest_input is None:
                        m = "guest_input module not deployed"
                        out = f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(m)}\r{m}\r\r"
                    else:
                        import tempfile
                        tmp = None
                        try:
                            p = cmd[len("HOSTHOLDSHOT:"):].split(":")
                            tx, ty = int(p[0]), int(p[1])
                            dwell = int(p[2]) if len(p) > 2 and p[2] else 250
                            fd, tmp = tempfile.mkstemp(suffix=".png")
                            os.close(fd)
                            with guest_input.Session() as s:
                                tp = s.point(tx, ty)
                                guest_input.hold_and_capture(s, tp, tmp, None, dwell)
                            with open(tmp, "rb") as fh:
                                b64 = base64.b64encode(fh.read()).decode("ascii")
                            payload = json.dumps({"ok": True, "title": [tx, ty],
                                                  "host": list(tp), "dwell_ms": dwell,
                                                  "png_b64": b64})
                            out = (f"STATUS:0\rSTDOUT:{len(payload)}\r{payload}"
                                   f"\rSTDERR:0\r\r")
                            log(f"hostholdshot title=({tx},{ty}) dwell={dwell} "
                                f"b64={len(b64)}")
                        except Exception as e:
                            m = f"hostholdshot failed: {e}"
                            out = f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(m)}\r{m}\r\r"
                        finally:
                            if tmp and os.path.exists(tmp):
                                try:
                                    os.remove(tmp)
                                except OSError:
                                    pass
                elif cmd == "CLIPGET":
                    resp = server.clipboard_get()
                    out = resp if resp is not None else "No response"
                elif cmd.startswith("CLIPGET:"):
                    # CLIPGET:<type> (0.8d74): the scrap's bytes, base64 - binary does not survive the
                    # control port's text decoding, the same reason READFILE answers in base64.
                    st = cmd[len("CLIPGET:"):][:4].ljust(4)
                    resp = server.clipboard_get(st)
                    status, raw = frame_stdout_bytes(resp)
                    if status is None:
                        out = resp if resp is not None else "No response"
                    else:
                        b64 = base64.b64encode(raw).decode("ascii")
                        out = f"STATUS:{status}\rSTDOUT:{len(b64)}\r{b64}\rSTDERR:0\r\r"
                        log(f"CLIPGET {st} -> {len(raw)}B")
                elif cmd.startswith("CLIPSET:") and len(cmd) > 13 and cmd[12] == ":":
                    # CLIPSET:<type>:<b64> (0.8d74). A base64 alphabet has no colon, so position 12 tells the
                    # typed form from CLIPSET:<b64>.
                    try:
                        st, b64 = cmd[8:12], cmd[13:]
                        data = base64.b64decode(b64) if b64 else b""
                        resp = server.clipboard_set(data, st)
                        out = resp if resp is not None else "No response"
                    except Exception as e:
                        msg = str(e)
                        out = f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(msg)}\r{msg}\r\r"
                elif cmd.startswith("CLIPSET:"):
                    # CLIPSET:<textB64> (base64 keeps it colon/newline-safe here)
                    try:
                        b64 = cmd.split(":", 1)[1]
                        data = base64.b64decode(b64) if b64 else b""
                        resp = server.clipboard_set(data)
                        out = resp if resp is not None else "No response"
                    except Exception as e:
                        msg = str(e)
                        out = f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(msg)}\r{msg}\r\r"
                elif cmd.startswith("AESEND:") or cmd.startswith("AEDESC:"):
                    # AESEND:<targetHex8>:<classHex8>:<idHex8>:<directObjB64>[:<waitTicks>]
                    # AEDESC: the same, the base64 field a descriptor tree (0.8d69)
                    # (direct object base64 so it stays colon/newline-safe on
                    # the text control hop; the daemon hop length-frames it.)
                    # waitTicks is optional and caps how long the DAEMON may
                    # block — 0 means kAENoReply. Omitted keeps the daemon's
                    # interactive default; an out-of-range value is clamped
                    # here rather than trusted, because it decides how long
                    # the guest can be starved.
                    try:
                        f = cmd.split(":")
                        target_hex, class_hex, id_hex = f[1], f[2], f[3]
                        do_bytes = (base64.b64decode(f[4])
                                    if len(f) > 4 and f[4] else b"")
                        wait_ticks = None
                        if len(f) > 5 and f[5] != "":
                            wait_ticks = max(0, min(AE_SEND_MAX_TIMEOUT_TICKS,
                                                    int(f[5])))
                        resp = server.send_apple_event(target_hex, class_hex,
                                                       id_hex, do_bytes,
                                                       wait_ticks=wait_ticks,
                                                       verb=f[0])
                        out = resp if resp is not None else "No response"
                    except Exception as e:
                        log(f"{cmd[:6]} parse/send error: {e}")
                        msg = str(e)
                        out = f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(msg)}\r{msg}\r\r"
                elif cmd.startswith("WRITEFILE:"):
                    # WRITEFILE:<pathB64>:<typeHex8>:<creatorHex8>:<dataB64>:<rsrcB64>
                    # (every variable field base64/hex -> colon-free, so split is safe)
                    try:
                        f = cmd.split(":")
                        mac_path = base64.b64decode(f[1]).decode("mac_roman",
                                                                 errors="replace")
                        type_b = bytes.fromhex(f[2])
                        creator_b = bytes.fromhex(f[3])
                        data = base64.b64decode(f[4]) if f[4] else b""
                        rsrc = base64.b64decode(f[5]) if len(f) > 5 and f[5] else b""
                        resp = server.put_file(mac_path, type_b, creator_b, data, rsrc)
                        out = resp if resp is not None else "No response"
                    except Exception as e:
                        log(f"WRITEFILE parse/send error: {e}")
                        msg = str(e)
                        out = f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(msg)}\r{msg}\r\r"
                elif cmd.startswith("LISTDIR:"):
                    # LISTDIR:<path> -> native directory listing (no ToolServer)
                    mac_path = cmd[len("LISTDIR:"):]
                    resp = server.list_dir(mac_path)
                    out = resp if resp is not None else "No response"
                elif cmd == "NBPLOOK" or cmd.startswith("NBPLOOK:"):
                    # NBPLOOK[:type[:zone[:object]]] -> AppleTalk entities
                    # the guest can see (the Chooser's list, headless).
                    args = cmd[len("NBPLOOK:"):] if ":" in cmd else ""
                    resp = server.nbp_lookup(args)
                    out = resp if resp is not None else "No response"
                elif cmd.startswith("FIND:"):
                    # FIND:<root>\t<name>[\t<type>[\t<creator>[\t<max>]]] -> the
                    # guest's catalog search (0.8d86, PBCatSearch; on AppleShare the
                    # server searches). The daemon stops itself after 40 s.
                    log(f"verb: {redact_secrets(cmd)[:60]!r}")
                    resp = server.send_raw(cmd, timeout=FIND_TIMEOUT)
                    out = resp if resp is not None else "No response"
                elif cmd.startswith("TREE:") or cmd.startswith("TREE/"):
                    # TREE[/F][/D]:<path> -> folder tree walked in the daemon
                    # (0.8d53). The daemon answers within ~45 s: a plain TREE
                    # stops there, a TREE/D finishes its file in the background.
                    log(f"verb: {redact_secrets(cmd)[:60]!r}")
                    resp = server.send_raw(cmd, timeout=TREE_TIMEOUT)
                    out = resp if resp is not None else "No response"
                elif cmd == "DISKINFO" or cmd.startswith("DISKINFO:"):
                    # DISKINFO[:<volume>] -> name/vRefNum/total/free per line
                    resp = server.send_raw(cmd)
                    out = resp if resp is not None else "No response"
                elif cmd == "MONITOR" or cmd.startswith("MONITOR:"):
                    # MONITOR:0|1 -> hide/show the daemon's Verbose window
                    resp = server.send_raw(cmd)
                    out = resp if resp is not None else "No response"
                elif cmd.startswith("MEMREAD:"):
                    # MEMREAD:<addr hex>:<len hex> -> header line + hex bytes (legacy PoC P1, daemon 0.8d78)
                    resp = server.send_raw(cmd)
                    out = resp if resp is not None else "No response"
                elif cmd.startswith("TRACE:"):
                    # TRACE:READ:<from>:<max> / TRACE:FILTER:<A5> -> the ABCore trace ring (legacy PoC P3, 0.8d80)
                    resp = server.send_raw(cmd)
                    out = resp if resp is not None else "No response"
                elif cmd == "CRASH" or cmd.startswith("CRASH:"):
                    # CRASH / CRASH:READ[:CLEAR|:<seq>] -> the ABCore crash slots (legacy PoC P4, 0.8d81)
                    resp = server.send_raw(cmd)
                    out = resp if resp is not None else "No response"
                elif cmd == "CORE" or cmd.startswith("CORE:"):
                    # CORE / CORE:ARM:<hex> / CORE:DISARM -> the ABCore control block (legacy PoC P2, daemon 0.8d79)
                    resp = server.send_raw(cmd)
                    out = resp if resp is not None else "No response"
                elif cmd.startswith("SETCLOCK:"):
                    # SETCLOCK:<secs since 1904, local> sets the Mac clock; SETCLOCK: alone reads it (0.8d75)
                    log(f"verb: {redact_secrets(cmd)[:40]!r}")
                    resp = server.send_raw(cmd)
                    out = resp if resp is not None else "No response"
                elif cmd.startswith("NOTIFY:"):
                    # NOTIFY:<text> -> a Notification Manager notice on the Mac (0.8d61)
                    log(f"verb: {redact_secrets(cmd)[:60]!r}")
                    resp = server.send_raw(cmd)
                    out = resp if resp is not None else "No response"
                elif cmd.startswith("AFPMOUNT:"):
                    # AFPMOUNT:<zone>:<server>:<volume>:<user>:<password>[:<uam>]
                    # The password must not reach the log: name only the
                    # server and volume (fields 2 and 3).
                    resp = server.afp_verb(cmd, afp_log_label(cmd))
                    out = resp if resp is not None else "No response"
                elif cmd.startswith("AFPUNMOUNT:"):
                    resp = server.afp_verb(cmd, afp_log_label(cmd))
                    out = resp if resp is not None else "No response"
                elif cmd.startswith("READFILE:") or cmd.startswith("READFILE/R:"):
                    # READFILE/R:<offset>:<length>:<path> (0.8d71): one range of
                    # the resource fork, packaged exactly like READFILE so a
                    # client reads both the same way.
                    ranged = cmd.startswith("READFILE/R:")
                    verb = "READFILE/R:" if ranged else "READFILE:"
                    mac_path = cmd[len(verb):]
                    got = server.get_file(mac_path, verb=verb)
                    if got:
                        type_b, creator_b, data, rsrc = got
                        leaf = mac_path.rsplit(":", 1)[-1] or "File"
                        if ranged:
                            leaf = "range"
                        blob = macbinary.encode(data, rsrc, name=leaf,
                                                type_=type_b, creator=creator_b)
                        b64 = base64.b64encode(blob).decode("ascii")
                        out = f"STATUS:0\rSTDOUT:{len(b64)}\r{b64}\rSTDERR:0\r\r"
                        log(f"READFILE -> {len(blob)}B MacBinary ({len(b64)}B base64)")
                    else:
                        out = "STATUS:-1\rSTDOUT:0\rSTDERR:14\rREADFILE failed\r\r"
                elif cmd == "LOG" or cmd.startswith("LOG:"):
                    # Verbose console ring as text (read by declared length —
                    # the body has CR separators). "LOG:<n>" = last n bytes.
                    mx = 0
                    if cmd.startswith("LOG:"):
                        try:
                            mx = int(cmd.split(":", 1)[1])
                        except ValueError:
                            mx = 0
                    body = server.request_log(mx)
                    if body is None:
                        msg = "LOG failed (daemon down or timed out)"
                        out = f"STATUS:-1\rSTDOUT:0\rSTDERR:{len(msg)}\r{msg}\r\r"
                    else:
                        out = f"STATUS:0\rSTDOUT:{len(body)}\r{body}\rSTDERR:0\r\r"
                        log(f"LOG -> {len(body)}B")
                elif (cmd == "MACUITREE" or cmd == "DLGTEST" or cmd == "DLGOFF"
                      or cmd == "DLGINSTALL" or cmd == "DLGTREE" or cmd == "DLGUNINSTALL"
                      or cmd == "DLGSELFMODAL" or cmd == "DLGARM" or cmd == "DLGDISARM"
                      or cmd.startswith("DLGWALK") or cmd == "DLGWDISARM"
                      or cmd.startswith("MENUARM") or cmd == "MENUTREE" or cmd == "MENUWDISARM"
                      or cmd == "PING" or cmd == "QUITDAEMON" or cmd == "REBOOT"
                      or cmd == "SWAPSELF" or cmd == "SHUTDOWN"
                      or cmd == "JGATE" or cmd == "JMENU" or cmd == "JABOUT"
                      or cmd == "JSF" or cmd == "JSAFE" or cmd == "JPROBE"
                      or cmd.startswith("JMENU:") or cmd.startswith("JABOUT:")
                      or cmd.startswith("JSF:") or cmd.startswith("MENU:")
                      or cmd == "MSINSTALL" or cmd == "MSREAD" or cmd == "MSUNINSTALL"
                      or cmd.startswith("MSDRIVE:")
                      # 0.8d67: the virtual mouse (gesture player on the REAL pointer)
                      or cmd.startswith("PTRPLAY:") or cmd == "PTRSTAT" or cmd == "PTRSTOP"
                      # 2026-12-11: the dead-man switch for a hung application
                      or cmd == "HANGKILL" or cmd.startswith("HANGKILL:")
                      or cmd == "CPINSTALL" or cmd == "CPARM" or cmd == "CPDISARM"
                      or cmd == "CPREAD" or cmd == "CPUNINSTALL"
                      or cmd == "CPJINSTALL" or cmd == "CPJUNINSTALL"
                      or cmd == "PROCLIST" or cmd == "PROCLIST/Q" or cmd == "KEYSTAT"
                      or cmd.startswith("LAUNCH:") or cmd.startswith("QUIT:")
                      or cmd.startswith("KEY:") or cmd.startswith("TYPE:")
                      or cmd.startswith("TYPES:") or cmd.startswith("CLICK:")
                      # 0.8d49: file operations without ToolServer. Unrouted,
                      # they would reach ToolServer as an MPW command — and on
                      # a guest that has none, vanish with STATUS:0.
                      or cmd.startswith("DELETE:") or cmd.startswith("MKDIR:")):
                    log(f"verb: {redact_secrets(cmd)[:60]!r}")
                    resp = server.send_raw(cmd)   # raw, not COMMAND-wrapped
                    out = resp if resp is not None else "No response"
                else:
                    # Anything unrouted is logged verbatim — which is fine
                    # for MPW commands, but a MISTYPED AFP verb ("AFPMNT:")
                    # lands here too, and its 5th field is a password. Mask
                    # any AFP-shaped request before it reaches the log file.
                    log(f"cmd: {redact_secrets(cmd)[:60]!r}")
                    resp = server.send_command(cmd)
                    out = resp if resp is not None else "No response"
                    # A command that LOOKS like a control verb and is not
                    # routed gets an answer about ToolServer — which sends
                    # the caller to entirely the wrong layer. Measured
                    # 2026-08-04, three times in one day: `STATUS` and `STAT`
                    # (237 daemon errors from one polling loop) and
                    # `MENUTREE` (an hour spent believing a fresh daemon
                    # deploy had failed). In each case the reply named
                    # ToolServer while the real fault was a missing route.
                    # The verb is not silently rewritten — this only says
                    # what happened.
                    if looks_like_verb(cmd) and "no-ToolServer" in (out or ""):
                        out = out.rstrip("\r") + (
                            "\rHINT:this is not a routed control-port verb, "
                            "so it was sent to ToolServer as an MPW command. "
                            "Routed verbs: " + ", ".join(ROUTED_VERBS) + "\r\r")
                ctrl_conn.sendall(with_notes(out).encode("utf-8", errors="replace"))
        except Exception as e:  # never let one bad control conn kill the server
            log(f"control error: {e}")
            try:
                ctrl_conn.sendall(f"ERROR: {e}".encode("utf-8"))
            except OSError:
                pass
        finally:
            try:
                ctrl_conn.close()
            except OSError:
                pass
            # A served command is itself fresh traffic; defer the next heartbeat.
            last_io = time.monotonic()
            missed = 0

    def _worker():
        while True:
            ctrl_conn, cmd = work.get()
            with daemon_lock:
                busy["since"] = time.monotonic()
                busy["cmd"] = split_ctrl_deadline(split_ctrl_auth(cmd)[0])[0] or ""
                try:
                    _serve(ctrl_conn, cmd)
                finally:
                    busy["cmd"] = None
                    busy["since"] = None

    threading.Thread(target=_worker, name="daemon-worker", daemon=True).start()

    try:
        while True:
            # Poll for a Mac daemon, but NEVER block on it: the control port has
            # to stay answerable while the emulator is down, or the whole stack
            # looks hung exactly when the user needs mac_status to tell them
            # which layer broke. Falls through to control.accept() either way.
            if not server.connected and daemon_lock.acquire(blocking=False):
                try:
                    if not waiting_logged:
                        log("Waiting for Mac daemon to (re)connect... "
                            "(control port stays live; mac_status reports daemon down)")
                        waiting_logged = True
                    if server.accept_mac(timeout=MAC_ACCEPT_POLL) is not None:
                        waiting_logged = False
                        # The first packet over a fresh OT/MACNAT connection is often
                        # corrupt; send one priming PING and discard its (possibly
                        # garbled) reply so a real command isn't the one that eats it.
                        server.heartbeat()
                        # Probe the daemon's protocol version (best-effort; a v0.1
                        # daemon or a silent peer falls back to legacy, link intact).
                        server.negotiate_version()
                        last_io = time.monotonic()
                        missed = 0
                finally:
                    daemon_lock.release()

            try:
                ctrl_conn, _addr = control.accept()
            except socket.timeout:
                # Idle tick (~1 s). If the link has been quiet, emit a heartbeat
                # so the daemon's watchdog stays fed and we notice a dead/replaced
                # connection. Only when no command holds the daemon: a command in
                # flight is traffic, and a PING now would interleave with it.
                if not daemon_lock.acquire(blocking=False):
                    # A command holds the daemon. Still look at the daemon port:
                    # a redial means the link that command waits on is dead.
                    server.refuse_extra_daemons(busy=True)
                    last_io = time.monotonic()
                    continue
                try:
                    server.refuse_extra_daemons()   # a second daemon on this port: say so, close it
                    if server.connected and server.pending_notice:
                        server.deliver_notice()        # a newer release exists (0.8d61): tell the Mac
                        last_io = time.monotonic()
                    if server.connected and time.monotonic() - last_io >= HEARTBEAT_INTERVAL:
                        if server.heartbeat():
                            missed = 0
                        else:
                            missed += 1
                            log(f"heartbeat missed ({missed}/{HEARTBEAT_MAX_MISS})")
                            if missed >= HEARTBEAT_MAX_MISS:
                                server._mark_disconnected("heartbeat lost")
                                missed = 0
                        last_io = time.monotonic()
                finally:
                    daemon_lock.release()
                continue

            try:
                cmd = _recv_control_command(ctrl_conn)
            except Exception as e:
                log(f"control error: {e}")
                try:
                    ctrl_conn.close()
                except OSError:
                    pass
                continue
            if is_host_side(split_ctrl_deadline(split_ctrl_auth(cmd)[0])[0]):
                _serve(ctrl_conn, cmd)        # never waits for the daemon
            else:
                work.put((ctrl_conn, cmd))    # one at a time, in arrival order
    except KeyboardInterrupt:
        pass
    finally:
        control.close()


def interactive_mode(server):
    """TTY path: type commands directly (manual debugging)."""
    print("Interactive mode. Type commands to send to Mac.")
    print("Type 'quit' to exit, 'screenshot' for screenshot.")
    print()
    while True:
        try:
            cmd = input("Command> ").strip()
            if not cmd:
                continue
            if cmd.lower() == "quit":
                break
            if cmd.lower() == "screenshot":
                shot = server.request_screenshot()
                png = screenshot_png(shot) if shot else None
                if png:
                    path = "/tmp/basilisk_shot.png"
                    with open(path, "wb") as f:
                        f.write(png)
                    print(f"Saved {len(png)} bytes -> {path} "
                          f"({shot['width']}x{shot['height']} depth {shot['depth']})")
                else:
                    print("Screenshot failed")
                continue
            resp = server.send_command(cmd)
            print(f"Response:\n{resp}\n")
        except KeyboardInterrupt:
            break
        except Exception as e:
            print(f"Error: {e}")


def main():
    global _logf
    _logf = open(LOG_PATH, "a", buffering=1)  # line-buffered
    log("=== AppleBridge Host Server (hardened) ===")
    log(build_stamp())
    # Before ANY socket is opened: an exposed control port with no token must
    # not reach the point of listening, however briefly.
    _ctrl_addr, _ = host_config.resolve_control_bind()
    _refusal = host_config.check_control_exposure(
        _ctrl_addr, CTRL_TOKEN.decode("utf-8", "replace") if CTRL_TOKEN else "")
    if _refusal:
        for _line in _refusal.splitlines():
            log(_line)
        return 2
    server = AppleBridgeServer(serial_dev=SERIAL_DEVICE, serial_baud=SERIAL_BAUD)
    server.bind_listen()
    try:
        # Which mode this is has always been decided by isatty() and never
        # stated, so a server started the obvious way — in a terminal, to watch
        # it come up — serves :9000 perfectly and has NO control port at all.
        # Every tool then fails against a server that looks healthy (R12).
        forced = os.environ.get("APPLEBRIDGE_FORCE_CONTROL", "").strip().lower()
        force_control = forced not in ("", "0", "false", "no")
        if sys.stdin.isatty() and not force_control:
            log("Interactive mode (stdin is a terminal): typed commands only.")
            log(f"  NOTE: there is NO control port on :{CONTROL_PORT} in this mode,")
            log("        so send_command.py, the MCP tools and host/tools/* cannot")
            log("        reach this server. For those, start it as either of:")
            log("            ./run_server.sh < /dev/null")
            log("            APPLEBRIDGE_FORCE_CONTROL=1 ./run_server.sh")
            server.accept_mac()
            server.negotiate_version()
            interactive_mode(server)
        else:
            if sys.stdin.isatty():
                log("Control mode forced by APPLEBRIDGE_FORCE_CONTROL "
                    "(no interactive prompt).")
            run_control_server(server)
    except KeyboardInterrupt:
        log("Shutting down...")
    finally:
        server.close()


if __name__ == "__main__":
    sys.exit(main() or 0)
