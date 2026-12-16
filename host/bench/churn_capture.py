#!/usr/bin/env python3
"""Capture as fast as possible over :9001 for N seconds and report the cost
of every look while the guest churns its screen. Run beside churn.c.

    churn_capture.py [seconds] [--region x:y:w:h]

Prints per-capture enc/wire/elapsed lines (every 10th) and a summary:
count, captures/s, wire bytes p50/p90/max, elapsed p50/p90/max, errors,
and the daemon's link_id before/after (a change = a reconnect happened)."""
import socket, sys, time, re, statistics

def raw(cmd, timeout=40):
    s = socket.create_connection(("localhost", 9001), timeout=timeout)
    s.sendall(cmd.encode() + b"\n\n"); b = b""
    while True:
        c = s.recv(65536)
        if not c: break
        b += c
    s.close()
    return b.decode("utf-8", "replace")

def status():
    t = raw("MACSTATUS")
    m = re.search(r"link_epoch=(\w+);link_generation=(\d+)", t)
    return f"{m.group(1)}:{m.group(2)}" if m else "?"

def main():
    secs = float(sys.argv[1]) if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else 60
    cmd = "screenshot"
    if "--region" in sys.argv:
        cmd += ":" + sys.argv[sys.argv.index("--region") + 1]
    link0 = status()
    wires, ms, encs, errs, n = [], [], {}, 0, 0
    t_end = time.time() + secs
    t_start = time.time()
    while time.time() < t_end:
        t0 = time.time()
        try:
            t = raw(cmd)
        except OSError as e:
            errs += 1; print("socket error:", e, flush=True); continue
        m = re.search(r"SHOTINFO:\d+\r([^\r]*)", t)
        st = re.search(r"STATUS:(-?\d+)", t)
        if not st or st.group(1) != "0" or not m:
            errs += 1; print("bad reply:", t[:80].replace("\r", "|"), flush=True); continue
        info = dict(kv.split("=") for kv in m.group(1).split())
        n += 1
        wires.append(int(info["wire_bytes"])); ms.append(int(info["elapsed_ms"]))
        encs[info["enc"]] = encs.get(info["enc"], 0) + 1
        if n % 10 == 1:
            print(f"#{n:4d} enc={info['enc']} wire={info['wire_bytes']:>7} elapsed={info['elapsed_ms']:>5} ms total={int((time.time()-t0)*1000):>5} ms", flush=True)
    dur = time.time() - t_start
    link1 = status()
    def pct(v, p): 
        v = sorted(v); return v[min(len(v)-1, int(len(v)*p))] if v else 0
    print(f"\ncaptures={n} in {dur:.1f} s -> {n/dur:.2f}/s  errors={errs}  enc counts={encs}")
    print(f"wire bytes  p50={pct(wires,.5)} p90={pct(wires,.9)} max={max(wires) if wires else 0}  total={sum(wires)/1e6:.1f} MB")
    print(f"elapsed ms  p50={pct(ms,.5)} p90={pct(ms,.9)} max={max(ms) if ms else 0}")
    print(f"link before={link0} after={link1}  {'RECONNECT' if link0 != link1 else 'same link'}")

if __name__ == "__main__":
    main()
