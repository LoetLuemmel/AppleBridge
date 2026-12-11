"""Read a guest's RAM fast: a page cache over MEMREAD (daemon 0.8d78, legacy PoC P1).

A MEMREAD round trip costs the same whether it carries 4 bytes or 4 KB (measured 2026-12-11 on mbp2013: 84 ms
against 67 ms): the cost is latency, not size. Walking a TCL object tree touches hundreds of small fields that
sit in a few heap pages, so reading whole 4 KB pages once and answering every later read from them turns hundreds
of round trips into a handful. A GuestMem is one snapshot: call fresh() before reading a state that may have
changed, or the answer comes from pages read earlier.

    mem = GuestMem.connect(guest="mbp2013")      # or port=9011, or GuestMem(reader) with reader(addr, n) -> bytes
    mem.l(addr); mem.w(addr); mem.sw(addr); mem.b(addr); mem.rd(addr, n); mem.pstr(addr); mem.deref(handle)
    mem.fresh(); mem.round_trips

Read only, like MEMREAD itself. Stdlib only.
"""
import os
import struct
import sys

PAGE = 4096


class GuestMem:
    def __init__(self, reader, page=PAGE):
        self._reader, self.page = reader, page
        self._pages = {}
        self.round_trips = 0

    # ---- the cache ------------------------------------------------------------------------------------------
    def fresh(self):
        """forget every page: the next reads see the guest as it is now"""
        self._pages.clear()

    def _page(self, base):
        p = self._pages.get(base)
        if p is None:
            self.round_trips += 1
            try:
                p = self._reader(base, self.page)
            except RuntimeError:
                p = None                                  # a page that crosses the end of RAM: read exactly instead
            self._pages[base] = p
        return p

    def rd(self, addr, n):
        addr &= 0xFFFFFFFF
        out = b""
        while n > 0:
            base = addr - addr % self.page
            k = min(n, base + self.page - addr)
            p = self._page(base)
            if p is None:
                self.round_trips += 1
                out += self._reader(addr, k)
            else:
                out += p[addr - base:addr - base + k]
            addr += k
            n -= k
        return out

    # ---- typed reads ----------------------------------------------------------------------------------------
    def l(self, a):
        return struct.unpack(">I", self.rd(a, 4))[0]

    def sl(self, a):
        return struct.unpack(">i", self.rd(a, 4))[0]

    def w(self, a):
        return struct.unpack(">H", self.rd(a, 2))[0]

    def sw(self, a):
        return struct.unpack(">h", self.rd(a, 2))[0]

    def b(self, a):
        return self.rd(a, 1)[0]

    def deref(self, handle):
        """a handle's master pointer -> the block; 0 for a nil or purged handle"""
        return self.l(handle) if handle else 0

    def pstr(self, a):
        n = self.b(a)
        return self.rd(a + 1, n).decode("mac_roman") if n else ""

    # ---- a live guest ---------------------------------------------------------------------------------------
    @classmethod
    def connect(cls, guest=None, port=None, host="127.0.0.1"):
        """a GuestMem over a guest's control port: by name from host/guests.conf, by port, or this hub's own"""
        here = os.path.dirname(os.path.abspath(__file__))
        sys.path.insert(0, os.path.join(here, "..", "mcp"))
        from mac_connection import MacConnection
        if port is None and guest:
            import guests
            port = guests.by_name(guests.load(), guest).ctrl_port
        conn = MacConnection(host=host, port=int(port or os.environ.get("APPLEBRIDGE_CTRL_PORT", 9001)))

        def reader(addr, n):
            status, stdout, stderr = conn.send_command("MEMREAD:%X:%X" % (addr, n), timeout=20.0)
            if status != 0:
                raise RuntimeError(stderr.strip() or "MEMREAD answered %d" % status)
            lines = (stdout or "").replace("\r", "\n").split("\n")
            if len(lines) < 2 or "addr=" not in lines[0]:
                raise RuntimeError("no MEMREAD reply (an old daemon hands the verb to ToolServer)")
            data = bytes.fromhex(lines[1].strip())
            if len(data) != n:
                raise RuntimeError("asked %d bytes, got %d" % (n, len(data)))
            return data
        return cls(reader)
