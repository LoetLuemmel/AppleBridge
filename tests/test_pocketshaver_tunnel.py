"""pocketshaver_tunnel.py: which LAN frames reach the guest, and BPF buffer splitting."""
import importlib.util
import os
import struct
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "pocketshaver_tunnel", os.path.join(HERE, "..", "host", "tools", "pocketshaver_tunnel.py"))
tun = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tun)

GUEST = bytes.fromhex("020000a1b2c3")
OTHER = bytes.fromhex("001122334455")


def frame(dst, src, ethertype=b"\x08\x00", payload=b"x" * 46):
    return dst + src + ethertype + payload


class WantedByGuest(unittest.TestCase):
    def test_unicast_to_guest(self):
        self.assertTrue(tun.wanted_by_guest(frame(GUEST, OTHER), GUEST))

    def test_broadcast(self):
        self.assertTrue(tun.wanted_by_guest(frame(b"\xff" * 6, OTHER, b"\x08\x06"), GUEST))

    def test_appletalk_multicast(self):
        # Phase 2 frames carry an 802.3 length, not an ethertype
        self.assertTrue(tun.wanted_by_guest(frame(bytes.fromhex("090007ffffff"), OTHER, b"\x00\x30"), GUEST))

    def test_other_multicast_and_unicast_skipped(self):
        self.assertFalse(tun.wanted_by_guest(frame(bytes.fromhex("01005e0000fb"), OTHER), GUEST))  # mDNS
        self.assertFalse(tun.wanted_by_guest(frame(bytes.fromhex("333300000001"), OTHER), GUEST))  # IPv6
        self.assertFalse(tun.wanted_by_guest(frame(OTHER, GUEST), GUEST))

    def test_own_frame_echo_skipped(self):
        self.assertFalse(tun.wanted_by_guest(frame(b"\xff" * 6, GUEST), GUEST))

    def test_nothing_before_guest_known(self):
        self.assertFalse(tun.wanted_by_guest(frame(b"\xff" * 6, OTHER), None))


class BpfFrames(unittest.TestCase):
    def record(self, data):
        hdrlen = 18
        rec = struct.pack("=IIIIH", 0, 0, len(data), len(data), hdrlen) + data
        return rec + b"\0" * (((len(rec) + 3) & ~3) - len(rec))

    def test_two_records_with_padding(self):
        a, b = b"A" * 61, b"B" * 64
        self.assertEqual(list(tun.bpf_frames(self.record(a) + self.record(b))), [a, b])


if __name__ == "__main__":
    unittest.main()
