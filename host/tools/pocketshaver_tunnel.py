#!/usr/bin/python3
"""Layer-2 bridge between a PocketShaver guest (iPad) and the wired LAN.

PocketShaver's own networks cannot carry AppleTalk off the iPad: slirp is IP only, and
"Bonjour LAN" forwards by destination MAC, so AppleTalk's multicast (AARP, NBP, RTMP, ZIP
to 09:00:07:ff:ff:ff) is dropped. Our PocketShaver build (branch scribble-input, file
tunnel.txt in the app's Documents) can instead send every Ethernet frame of the guest to
this program as one UDP datagram; this program puts it on a WIRED interface with the
guest's own MAC and sends back what is meant for the guest. The guest is then a full LAN
station: DHCP from the router, AppleTalk, AppleShare by name.

Wired only: a Wi-Fi client may send only its own MAC, so the guest's frames would not leave.

Wire format: one UDP datagram = one Ethernet frame (no FCS). A datagram shorter than
14 bytes is a hello that only tells us where the iPad is.

Run as root (raw frames via /dev/bpf):
    sudo /usr/bin/python3 host/tools/pocketshaver_tunnel.py --iface en8 --port 9200
"""
import argparse
import fcntl
import os
import select
import socket
import struct
import sys
import time

# <net/bpf.h> ioctls (macOS)
BIOCGBLEN = 0x40044266
BIOCSBLEN = 0xC0044266
BIOCSETIF = 0x8020426C
BIOCIMMEDIATE = 0x80044270
BIOCSHDRCMPLT = 0x80044275
BIOCSSEESENT = 0x80044277
BIOCPROMISC = 0x20004269

BROADCAST = b"\xff" * 6
APPLETALK_MULTICAST = b"\x09\x00\x07"   # AppleTalk Phase 2: 09:00:07:ff:ff:ff + zone multicasts


def mac_text(mac):
    return ":".join("%02x" % b for b in mac)


def wanted_by_guest(frame, guest_mac):
    """Whether a frame seen on the LAN goes to the guest: its own unicast, broadcast
    (ARP, DHCP), AppleTalk multicast. Other multicast (mDNS, IPv6) means nothing to
    Mac OS 9 and would only load the iPad's Wi-Fi."""
    if len(frame) < 14 or guest_mac is None:
        return False
    dst, src = frame[0:6], frame[6:12]
    if src == guest_mac:           # our own injected frame coming back
        return False
    return dst == guest_mac or dst == BROADCAST or dst.startswith(APPLETALK_MULTICAST)


def bpf_frames(buf):
    """Split one read() of a BPF device into frames (struct bpf_hdr, 4-byte aligned;
    macOS: 8-byte timeval32, caplen, datalen, hdrlen)."""
    off = 0
    while off + 18 <= len(buf):
        caplen, _datalen, hdrlen = struct.unpack_from("=IIH", buf, off + 8)
        start = off + hdrlen
        yield buf[start:start + caplen]
        off += (hdrlen + caplen + 3) & ~3


def open_bpf(iface):
    for n in range(256):
        try:
            fd = os.open("/dev/bpf%d" % n, os.O_RDWR)
        except FileNotFoundError:
            break
        except OSError:
            continue
        fcntl.ioctl(fd, BIOCSBLEN, struct.pack("I", 65536))
        fcntl.ioctl(fd, BIOCSETIF, struct.pack("16s16x", iface.encode()))
        fcntl.ioctl(fd, BIOCIMMEDIATE, struct.pack("I", 1))
        fcntl.ioctl(fd, BIOCSHDRCMPLT, struct.pack("I", 1))   # keep the guest's source MAC
        fcntl.ioctl(fd, BIOCSSEESENT, struct.pack("I", 0))    # not our own writes
        fcntl.ioctl(fd, BIOCPROMISC)
        blen = struct.unpack("I", fcntl.ioctl(fd, BIOCGBLEN, b"\0" * 4))[0]
        return fd, blen
    raise SystemExit("no free /dev/bpf device (run as root)")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--iface", default="en8", help="wired interface (default en8)")
    ap.add_argument("--port", type=int, default=9200, help="UDP port for the iPad (default 9200)")
    ap.add_argument("-v", "--verbose", action="store_true", help="log every frame")
    args = ap.parse_args()

    bpf, blen = open_bpf(args.iface)
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind(("0.0.0.0", args.port))
    print("bridge %s <-> udp/%d ready" % (args.iface, args.port), flush=True)

    peer = None          # (ip, port) of the iPad, learnt from its datagrams
    guest_mac = None     # learnt from the source of its frames
    counts = {"up": 0, "down": 0, "hello": 0}
    last_report = time.time()

    while True:
        ready, _, _ = select.select([bpf, udp], [], [], 5.0)
        if udp in ready:
            data, addr = udp.recvfrom(2048)
            if addr != peer:
                print("iPad at %s:%d" % addr, flush=True)
                peer = addr
            if len(data) < 14:
                counts["hello"] += 1
            else:
                if data[6:12] != guest_mac:
                    guest_mac = data[6:12]
                    print("guest MAC %s" % mac_text(guest_mac), flush=True)
                try:
                    os.write(bpf, data)
                    counts["up"] += 1
                except OSError as e:
                    print("inject failed (%d bytes): %s" % (len(data), e), flush=True)
                if args.verbose:
                    print("up   %4d %s -> %s type %s" % (len(data), mac_text(data[6:12]),
                          mac_text(data[0:6]), data[12:14].hex()), flush=True)
        if bpf in ready:
            for frame in bpf_frames(os.read(bpf, blen)):
                if peer and wanted_by_guest(frame, guest_mac):
                    udp.sendto(frame, peer)
                    counts["down"] += 1
                    if args.verbose:
                        print("down %4d %s -> %s type %s" % (len(frame), mac_text(frame[6:12]),
                              mac_text(frame[0:6]), frame[12:14].hex()), flush=True)
        if time.time() - last_report > 30:
            last_report = time.time()
            print("frames up %(up)d down %(down)d, hellos %(hello)d" % counts, flush=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
