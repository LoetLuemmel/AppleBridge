#!/usr/bin/env python3
"""Endurance loop: drive THINK C through N unattended edit-build-run cycles.

Each cycle i:
  1. put a source whose program writes "cycle <i>" into cycle.txt
  2. Project -> Remove Objects with the real mouse (guest_input.py menu), Return
  3. Cmd-R (build & run), Return for "Bring the project up to date?"
  4. poll cycle.txt until it says cycle <i>
Records per-step outcome and wall time; prints a table and a summary.
Assumes the THINK Project Manager is already open on the project
(launch_app with document=, daemon 0.8d47+).

    thinkc_loop.py [cycles]
"""
import os, re, socket, subprocess, sys, time, base64

HERE = os.path.dirname(os.path.abspath(__file__))
HOST = os.path.join(HERE, "..")
PROJ = "MeinMac:Development:Symantec C++ for Macintosh:Projects:CalibExpand:"
SRC = PROJ + "main.c"
OUT = PROJ + "cycle.txt"

SOURCE = """/* endurance cycle %d */
static void PutNum(short ref, long v)
{
    char buf[16]; short i = 15; long n;
    buf[i] = 0;
    do { buf[--i] = '0' + (v %% 10); v /= 10; } while (v);
    n = 15 - i;
    FSWrite(ref, &n, (Ptr)(buf + i));
}
void main(void)
{
    short ref; long n;
    Str255 name = "\\pcycle.txt";
    InitGraf(&thePort);
    FSDelete(name, 0);
    Create(name, 0, 'ttxt', 'TEXT');
    if (FSOpen(name, 0, &ref) == noErr) {
        n = 6; FSWrite(ref, &n, (Ptr)"cycle ");
        PutNum(ref, %dL);
        n = 1; FSWrite(ref, &n, (Ptr)"\\r");
        FSClose(ref); FlushVol(0L, 0);
    }
}
"""

def raw(cmd, timeout=40):
    s = socket.create_connection(("localhost", 9001), timeout=timeout)
    s.sendall(cmd.encode() + b"\n\n"); b = b""
    while True:
        c = s.recv(65536)
        if not c: break
        b += c
    s.close()
    return b.decode("utf-8", "replace")

def put_source(i):
    """WRITEFILE over :9001: every variable field base64/hex, so no colon can
    split a Mac path (host_server.py, WRITEFILE)."""
    body = (SOURCE % (i, i)).replace("\n", "\r").encode("mac_roman")
    verb = "WRITEFILE:%s:%s:%s:%s:" % (
        base64.b64encode(SRC.encode("mac_roman")).decode(), b"TEXT".hex(), b"KAHL".hex(),
        base64.b64encode(body).decode())
    t = raw(verb)
    return "STATUS:0" in t, t[:60].replace("\r", "|")

def key(k, mods=0):
    # KEY:<char>:<keycode>:<modifiers>  (13:36 return, 114:15 r)
    t = raw(f"KEY:{k}:{mods}")
    return "STATUS:0" in t

def menu(tx, ty, ix, iy):
    r = subprocess.run([os.path.join(HOST, "guest_input.py"), "menu", str(tx), str(ty), str(ix), str(iy)],
                       capture_output=True, text=True)
    return r.returncode == 0, (r.stdout + r.stderr).strip()[-120:]

def read_cycle():
    t = raw("READFILE:" + OUT)
    m = re.search(r"STDOUT:(\d+)\r", t)
    if not m or int(m.group(1)) == 0: return None
    mb = base64.b64decode(t[m.end():m.end() + int(m.group(1))])
    dlen = int.from_bytes(mb[83:87], "big")
    return mb[128:128 + dlen].decode("mac_roman").strip()

def main():
    cycles = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    rows = []
    for i in range(1, cycles + 1):
        t0 = time.time(); steps = {}
        ok, msg = put_source(i); steps["put"] = ok
        ok, msg = menu(196, 9, 210, 108); steps["menu"] = ok
        time.sleep(1.0)
        steps["confirm"] = key("13:36")
        time.sleep(1.0)
        steps["cmd-r"] = key("114:15", 256)
        time.sleep(2.5)
        steps["update"] = key("13:36")
        got = None
        for _ in range(40):
            time.sleep(2)
            got = read_cycle()
            if got == f"cycle {i}": break
        steps["result"] = (got == f"cycle {i}")
        dt = time.time() - t0
        rows.append((i, steps, dt, got))
        print(f"cycle {i:2d}: " + " ".join(f"{k}={'ok' if v else 'FAIL'}" for k, v in steps.items()) + f"  {dt:5.1f} s  got={got!r}", flush=True)
    good = sum(1 for _, s, _, _ in rows if all(s.values()))
    print(f"\n{good}/{cycles} cycles fully succeeded; mean {statistics_mean([r[2] for r in rows]):.1f} s per cycle")
    for k in rows[0][1]:
        f = sum(1 for _, s, _, _ in rows if not s[k])
        if f: print(f"  step {k}: {f} failure(s)")

def statistics_mean(v): return sum(v) / len(v) if v else 0

if __name__ == "__main__":
    main()
