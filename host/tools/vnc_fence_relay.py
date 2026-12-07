#!/usr/bin/env python3
"""TCP relay that lets TigerVNC talk to MiniVNC 1.5 (classic Mac OS VNC server).

Why: MiniVNC 1.5 answers the Fence (-312) / ContinuousUpdates (-313)
pseudo-encodings with a malformed ServerFence (a stray byte after the 0-length
payload), which desyncs TigerVNC ("BufferedInStream overrun 33554695 bytes").
TigerVNC always advertises both and has no switch to stop it.  This relay
parses the client->server RFB stream and drops -312, -313 and 7 (Tight, also
experimental in MiniVNC) from SetEncodings; everything else passes untouched.
Measured on the G4 under native OS 9.2.2, 2026-12-04.

Usage:  /usr/bin/python3 vnc_fence_relay.py [target_host] [target_port] [listen_port]
        defaults: 192.168.3.239 5900 5901
Connect TigerVNC to  localhost::5901  (DOUBLE colon = port).
Remember: free MiniVNC serves ONE connection, then needs "Start Server" again.
"""
import socket
import struct
import sys
import threading

DROP = {-312, -313, 7}


def recv_exact(s, n):
    buf = b""
    while len(buf) < n:
        chunk = s.recv(n - len(buf))
        if not chunk:
            raise EOFError
        buf += chunk
    return buf


def pump_server(srv, cli):
    try:
        while True:
            data = srv.recv(65536)
            if not data:
                break
            cli.sendall(data)
    except OSError:
        pass
    finally:
        for s in (srv, cli):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def pump_client(cli, srv):
    try:
        version = recv_exact(cli, 12)           # "RFB 003.00x\n"
        srv.sendall(version)
        minor = int(version[8:11])
        if minor >= 7:
            sec = recv_exact(cli, 1)            # chosen security type
            srv.sendall(sec)
            if sec[0] == 2:                     # VNC auth response
                srv.sendall(recv_exact(cli, 16))
        # (3.3: server picks; with VNC auth the client sends 16 bytes —
        #  MiniVNC speaks 3.7, so that case is not handled here)
        srv.sendall(recv_exact(cli, 1))         # ClientInit
        fixed = {0: 19, 3: 9, 4: 7, 5: 5, 150: 9}
        while True:
            t = recv_exact(cli, 1)
            mt = t[0]
            if mt == 2:                         # SetEncodings
                hdr = recv_exact(cli, 3)
                n = struct.unpack(">H", hdr[1:3])[0]
                encs = struct.unpack(">%di" % n, recv_exact(cli, 4 * n))
                keep = [e for e in encs if e not in DROP]
                srv.sendall(bytes([2, 0]) + struct.pack(">H", len(keep))
                            + struct.pack(">%di" % len(keep), *keep))
                print("SetEncodings %s -> %s" % (list(encs), keep), flush=True)
            elif mt in fixed:
                srv.sendall(t + recv_exact(cli, fixed[mt]))
            elif mt == 6:                       # ClientCutText
                hdr = recv_exact(cli, 7)
                ln = struct.unpack(">I", hdr[3:7])[0]
                srv.sendall(t + hdr + recv_exact(cli, ln))
            elif mt == 248:                     # ClientFence (should not occur)
                hdr = recv_exact(cli, 8)
                srv.sendall(t + hdr + recv_exact(cli, hdr[7]))
            else:
                print("unknown client message %d — passing raw" % mt, flush=True)
                srv.sendall(t)
                while True:
                    data = cli.recv(65536)
                    if not data:
                        return
                    srv.sendall(data)
    except (EOFError, OSError):
        pass
    finally:
        for s in (srv, cli):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def main():
    host = sys.argv[1] if len(sys.argv) > 1 else "192.168.3.239"
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 5900
    lport = int(sys.argv[3]) if len(sys.argv) > 3 else 5901
    ls = socket.socket()
    ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    ls.bind(("127.0.0.1", lport))
    ls.listen(4)
    print("relay 127.0.0.1:%d -> %s:%d (dropping %s)" % (lport, host, port, sorted(DROP)), flush=True)
    while True:
        cli, addr = ls.accept()
        print("client %s" % (addr,), flush=True)
        try:
            srv = socket.create_connection((host, port), timeout=10)
            srv.settimeout(None)
        except OSError as e:
            print("cannot reach %s:%d: %s (MiniVNC waiting? press Start Server)" % (host, port, e), flush=True)
            cli.close()
            continue
        threading.Thread(target=pump_server, args=(srv, cli), daemon=True).start()
        threading.Thread(target=pump_client, args=(cli, srv), daemon=True).start()


if __name__ == "__main__":
    main()
