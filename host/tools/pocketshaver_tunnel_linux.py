#!/usr/bin/python3
"""Layer-2 bridge between a PocketShaver / PocketBasilisk guest (iPad) and the wired LAN, for Linux.

The Linux counterpart of pocketshaver_tunnel.py (macOS, /dev/bpf). Same wire format: one UDP
datagram = one Ethernet frame (no FCS); a datagram shorter than 14 bytes is a hello that only
tells us where the iPad is. The app sends to the address in its Documents/tunnel.txt.

Here the guest's frames go into a TAP device that is a port of the Linux bridge br0, next to the
wired eth0. Unlike raw frames written to eth0 (which only the wire sees), the bridge also delivers
them to this machine's own stack. That matters on a machine that runs atalkd as the AppleTalk
router or netatalk as a file server: the guest must reach those too. So IP address and atalkd
live on br0, not eth0 (install_pocketshaver_tunnel_linux.sh sets that up).

Run as root:
    /usr/bin/python3 pocketshaver_tunnel_linux.py --bridge br0 --tap pstun0 --port 9200
"""
import argparse
import fcntl
import os
import select
import socket
import struct
import subprocess
import sys
import time

TUNSETIFF = 0x400454CA
IFF_TAP = 0x0002
IFF_NO_PI = 0x1000

BROADCAST = b"\xff" * 6
GUEST_TIMEOUT = 60                      # s without a datagram (the apps send a hello every 5 s,
                                        # answered with PSACK1)
APPLETALK_MULTICAST = b"\x09\x00\x07"   # AppleTalk Phase 2: 09:00:07:ff:ff:ff + zone multicasts


def mac_text(mac):
    return ":".join("%02x" % b for b in mac)


def wanted_by_guest(frame, guest_mac):
    """Whether a frame the bridge hands to the TAP port goes on to the guest: its own unicast,
    broadcast (ARP, DHCP), AppleTalk multicast. The bridge floods unknown unicast and other
    multicast (mDNS, IPv6) too; that means nothing to the classic Mac OS and would only load the
    iPad's Wi-Fi."""
    if len(frame) < 14 or guest_mac is None:
        return False
    dst, src = frame[0:6], frame[6:12]
    if src == guest_mac:
        return False
    return dst == guest_mac or dst == BROADCAST or dst.startswith(APPLETALK_MULTICAST)


def open_tap(name, bridge):
    fd = os.open("/dev/net/tun", os.O_RDWR)
    fcntl.ioctl(fd, TUNSETIFF, struct.pack("16sH", name.encode(), IFF_TAP | IFF_NO_PI))
    subprocess.run(["ip", "link", "set", name, "master", bridge], check=True)
    subprocess.run(["ip", "link", "set", name, "up"], check=True)
    return fd


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--bridge", default="br0", help="Linux bridge with the wired interface (default br0)")
    ap.add_argument("--tap", default="pstun0", help="name of the TAP device (default pstun0)")
    ap.add_argument("--port", type=int, default=9200, help="UDP port for the iPad (default 9200)")
    ap.add_argument("-v", "--verbose", action="store_true", help="log every frame")
    args = ap.parse_args()

    tap = open_tap(args.tap, args.bridge)
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind(("0.0.0.0", args.port))
    print("bridge %s (%s) <-> udp/%d ready" % (args.bridge, args.tap, args.port), flush=True)

    # Several guests can share the tunnel (PocketShaver and PocketBasilisk on one iPad, or
    # several iPads): each is known by the (ip, port) its datagrams come from, with the MAC of
    # its frames. A guest that has sent nothing (no frame, no hello every 5 s) for
    # GUEST_TIMEOUT is dropped.
    guests = {}          # (ip, port) -> {"mac": bytes or None, "seen": time}
    counts = {"up": 0, "down": 0, "hello": 0}
    last_report = time.time()

    while True:
        ready, _, _ = select.select([tap, udp], [], [], 5.0)
        if udp in ready:
            data, addr = udp.recvfrom(2048)
            guest = guests.get(addr)
            if guest is None:
                print("iPad at %s:%d" % addr, flush=True)
                guest = guests[addr] = {"mac": None, "seen": 0}
            guest["seen"] = time.time()
            if len(data) < 14:
                counts["hello"] += 1
                # Echo every hello: the app treats a missing echo as a dead socket and
                # reopens it (Wi-Fi change, app suspended). Apps ignore short datagrams.
                try:
                    udp.sendto(b"PSACK1", addr)
                except OSError as e:
                    print("hello echo to %s:%d failed: %s" % (addr + (e,)), flush=True)
            else:
                if data[6:12] != guest["mac"]:
                    guest["mac"] = data[6:12]
                    print("guest MAC %s at %s:%d" % ((mac_text(guest["mac"]),) + addr), flush=True)
                try:
                    os.write(tap, data)
                    counts["up"] += 1
                except OSError as e:
                    print("inject failed (%d bytes): %s" % (len(data), e), flush=True)
                if args.verbose:
                    print("up   %4d %s -> %s type %s" % (len(data), mac_text(data[6:12]),
                          mac_text(data[0:6]), data[12:14].hex()), flush=True)
        if tap in ready:
            frame = os.read(tap, 2048)
            for addr, guest in guests.items():
                if wanted_by_guest(frame, guest["mac"]):
                    try:
                        udp.sendto(frame, addr)
                    except OSError as e:          # e.g. no route for a moment: keep serving
                        print("send to %s:%d failed: %s" % (addr + (e,)), flush=True)
                        continue
                    counts["down"] += 1
                    if args.verbose:
                        print("down %4d %s -> %s type %s to %s:%d" % ((len(frame), mac_text(frame[6:12]),
                              mac_text(frame[0:6]), frame[12:14].hex()) + addr), flush=True)
        now = time.time()
        for addr in [a for a, g in guests.items() if now - g["seen"] > GUEST_TIMEOUT]:
            print("iPad at %s:%d gone" % addr, flush=True)
            del guests[addr]
        if now - last_report > 300:
            last_report = now
            print("frames up %(up)d down %(down)d, hellos %(hello)d" % counts
                  + ", guests %d" % len(guests), flush=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
