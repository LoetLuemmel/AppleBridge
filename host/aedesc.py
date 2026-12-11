"""aedesc.py - Apple Event parameters as descriptor trees, for the daemon's AEDESC verb (0.8d69).

AESEND carries one TEXT direct object. The object model needs more: `get text of window 2`
sends an OBJECT SPECIFIER, a nested record, and `make` sends a class plus a record of
properties (lesson 11, 2026-12-08; THINK C's KAHL/MAKE wants a required 'obj ' too). So the
parameters are written in a small notation after Apple's AEBuild (AEGizmos), parsed HERE,
and sent to the daemon as a binary tree it only has to rebuild (mac/src/command.c, SendDescAE).

The notation, one event's parameters:

    '----':obj{want:type(cwin), form:name, seld:"Notes", from:null()}, kocl:type(cwin)

    key:value, ...           a parameter; the key is a 4-char code ('----' = direct object)
    "text"                   TEXT (MacRoman); \\" and \\\\ inside
    12, -1                   a long integer
    true, false              a Boolean
    [v, v]                   a list
    {k:v, k:v}               a record ('reco')
    obj{k:v}                 a record of another type: obj, rang, insl ... (AECoerceDesc)
    type(cwin), enum(name)   a 4-char code AS the value of that type
    name                     a bare code = an enumerated value (AEBuild's rule): form:name
    null()                   an empty descriptor of that type
    long(v), qdrt([..])      v coerced to that type by the Apple Event Manager
                             (a list becomes a rectangle in AppleScript's order
                             {left, top, right, bottom}, NOT QuickDraw's: qdrt([110,90,210,490])
                             arrived as top 90, left 110 - measured 2026-12-08)
    TYPE(«0001FF»)           raw bytes of that type, hex ($0001FF$ also accepted)
    file("Vol:Folder:Name")  an FSSpec ('fss ') of that full path, made ON THE GUEST
    alias("Vol:Folder:Name") an alias ('alis') of that existing file (daemon 0.8d77)
                             System 7.6.1's AEM has no TEXT->alias coercion: alis("path")
                             answers -1700, and an FSSpec built here would need the
                             folder's dirID (Toast's compare, dev2019, 2026-12-10)

Codes shorter than 4 characters are padded with spaces (obj -> 'obj '); a code with
spaces or punctuation can be quoted: 'c@#!'.

The reply's direct parameter comes back as a tree and is printed in the same notation
(`to_text`) and as a plain JSON value (`to_value`).

Wire format (big-endian), shared with the daemon:
    'D' type[4] len[4] bytes        'L' count[4] node...
    'R' type[4] count[4] (key[4] node)...     'C' type[4] node
    request = count[4] (key[4] node)...
"""
import struct

__all__ = ["parse", "encode_params", "decode", "to_text", "to_value", "ParseError",
           "obj", "prop"]


class ParseError(ValueError):
    pass


# ---- the tree: tuples ----------------------------------------------------------
#   ("D", type, bytes) | ("L", [nodes]) | ("R", type, [(key, node)]) | ("C", type, node)
#   | ("F", type, path bytes)  - a file the daemon resolves (0.8d77)

FILE_FORMS = {"file": b"fss ", "alias": b"alis"}

def _code(s):
    b = s.encode("mac_roman")
    if not 1 <= len(b) <= 4:
        raise ParseError(f"a code is 1-4 characters: {s!r}")
    return b.ljust(4, b" ")


class _P:
    IDENT = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_@#!*")

    def __init__(self, text):
        self.s = text
        self.i = 0

    def err(self, msg):
        raise ParseError(f"{msg} at {self.i}: ...{self.s[max(0, self.i - 20):self.i]}^{self.s[self.i:self.i + 20]}")

    def ws(self):
        while self.i < len(self.s) and self.s[self.i] in " \t\r\n":
            self.i += 1

    def peek(self):
        self.ws()
        return self.s[self.i] if self.i < len(self.s) else ""

    def eat(self, c):
        if self.peek() != c:
            self.err(f"expected {c!r}")
        self.i += 1

    def ident(self):
        self.ws()
        if self.peek() == "'":                       # 'c@#!' - a quoted code, spaces allowed
            j = self.s.find("'", self.i + 1)
            if j < 0:
                self.err("unclosed quoted code")
            t = self.s[self.i + 1:j]
            self.i = j + 1
            return t
        j = self.i
        while j < len(self.s) and self.s[j] in self.IDENT:
            j += 1
        if j == self.i:
            self.err("expected a code")
        t = self.s[self.i:j]
        self.i = j
        return t

    def pairs(self, close):
        out = []
        if self.peek() == close:
            return out
        while True:
            k = self.ident()
            self.eat(":")
            out.append((_code(k), self.value()))
            if self.peek() == ",":
                self.i += 1
                continue
            return out

    def string(self):
        self.i += 1
        buf = []
        while True:
            if self.i >= len(self.s):
                self.err("unclosed string")
            c = self.s[self.i]
            self.i += 1
            if c == "\\" and self.i < len(self.s):
                buf.append(self.s[self.i])
                self.i += 1
            elif c == '"':
                break
            else:
                buf.append(c)
        try:
            return ("D", b"TEXT", "".join(buf).encode("mac_roman"))
        except UnicodeEncodeError as e:
            raise ParseError(f"text has a character MacRoman lacks: {e}")

    def hexblob(self, close):
        j = self.s.find(close, self.i + 1)
        if j < 0:
            self.err("unclosed hex data")
        h = "".join(self.s[self.i + 1:j].split())
        self.i = j + 1
        try:
            return bytes.fromhex(h)
        except ValueError:
            self.err("bad hex data")

    def value(self):
        c = self.peek()
        if c == '"':
            return self.string()
        if c == "[":
            self.i += 1
            items = []
            if self.peek() != "]":
                while True:
                    items.append(self.value())
                    if self.peek() == ",":
                        self.i += 1
                        continue
                    break
            self.eat("]")
            return ("L", items)
        if c == "{":
            self.i += 1
            p = self.pairs("}")
            self.eat("}")
            return ("R", b"reco", p)
        if c == "-" or c.isdigit():
            j = self.i + 1
            while j < len(self.s) and self.s[j].isdigit():
                j += 1
            if c == "-" and j == self.i + 1:
                pass                                  # '-' alone: part of a code such as '----'
            else:
                n = int(self.s[self.i:j])
                self.i = j
                if not -2**31 <= n < 2**31:
                    self.err("integer out of 32-bit range")
                return ("D", b"long", struct.pack(">i", n))
        name = self.ident()
        nxt = self.peek()
        if nxt == "{":
            self.i += 1
            p = self.pairs("}")
            self.eat("}")
            return ("R", _code(name), p)
        if nxt == "(" and name in FILE_FORMS:
            self.i += 1
            if self.peek() != '"':
                self.err(f'{name}("...") takes a full Mac path in quotes')
            path = self.string()[2]
            self.eat(")")
            if b":" not in path or path.startswith(b":"):
                raise ParseError(f"{name}() needs a FULL path (Volume:Folder:Name), not {path.decode('mac_roman')!r}")
            if len(path) > 255:
                raise ParseError(f"{name}() path is longer than 255 bytes")
            return ("F", FILE_FORMS[name], path)
        if nxt == "(":
            self.i += 1
            t = _code(name)
            if self.peek() == ")":
                self.i += 1
                return ("D", t, b"")
            c2 = self.peek()
            if c2 in ("«", "$"):
                data = self.hexblob("»" if c2 == "«" else "$")
                self.eat(")")
                return ("D", t, data)
            save = self.i
            if c2 not in '"[{-0123456789':               # a code: type(cwin) or 'c@#!'
                inner = self.ident()
                if self.peek() == ")":                # type(cwin): the code is the value
                    self.i += 1
                    return ("D", t, _code(inner))
                self.i = save
            v = self.value()
            self.eat(")")
            return ("C", t, v)
        if name in ("true", "false"):
            return ("D", b"bool", b"\x01" if name == "true" else b"\x00")
        return ("D", b"enum", _code(name))            # AEBuild: a bare code is an enumeration


def parse(text):
    """The parameters of one event: [(key, node), ...]."""
    p = _P(text or "")
    if not p.peek():
        return []
    out = p.pairs("")
    if p.peek():
        p.err("unexpected text")
    return out


# ---- binary --------------------------------------------------------------------

def _enc(node, out):
    k = node[0]
    if k == "D":
        out += b"D" + node[1] + struct.pack(">I", len(node[2])) + node[2]
    elif k == "L":
        out += b"L" + struct.pack(">I", len(node[1]))
        for n in node[1]:
            _enc(n, out)
    elif k == "R":
        out += b"R" + node[1] + struct.pack(">I", len(node[2]))
        for key, n in node[2]:
            out += key
            _enc(n, out)
    elif k == "C":
        out += b"C" + node[1]
        _enc(node[2], out)
    elif k == "F":
        out += b"F" + node[1] + struct.pack(">I", len(node[2])) + node[2]
    else:
        raise ValueError(f"bad node {node!r}")


def encode_params(pairs):
    out = bytearray(struct.pack(">I", len(pairs)))
    for key, n in pairs:
        out += key
        _enc(n, out)
    return bytes(out)


def decode(data):
    """A reply tree (bytes) -> node. Raises ValueError on a short or malformed tree."""
    pos = [0]

    def take(n):
        if pos[0] + n > len(data):
            raise ValueError("reply tree is cut short")
        b = data[pos[0]:pos[0] + n]
        pos[0] += n
        return b

    def node(depth=0):
        if depth > 32:
            raise ValueError("reply tree too deep")
        tag = take(1)
        if tag == b"D":
            t = take(4)
            n = struct.unpack(">I", take(4))[0]
            return ("D", t, take(n))
        if tag == b"L":
            n = struct.unpack(">I", take(4))[0]
            return ("L", [node(depth + 1) for _ in range(n)])
        if tag == b"R":
            t = take(4)
            n = struct.unpack(">I", take(4))[0]
            items = []
            for _ in range(n):
                k = take(4)
                items.append((k, node(depth + 1)))
            return ("R", t, items)
        if tag == b"C":                               # only in requests; kept for tests
            t = take(4)
            return ("C", t, node(depth + 1))
        if tag == b"F":                               # only in requests; kept for tests
            t = take(4)
            n = struct.unpack(">I", take(4))[0]
            return ("F", t, take(n))
        raise ValueError(f"unknown node tag {tag!r} at {pos[0] - 1}")

    n = node()
    if pos[0] != len(data):
        raise ValueError(f"{len(data) - pos[0]} bytes after the reply tree")
    return n


def decode_reply(data):
    """A whole AEDESC reply (bytes) -> (direct node or None, [(key, node), ...]).

    Daemon 0.8d84 appends the reply's OTHER parameters after the direct
    parameter's tree as 'P' <count> (<key> <tree>)* - THINK Project Manager
    answers KAHL/MAKE in 'CMPD' and 'CERR', declared nowhere in its aete. Either
    part may be missing: a reply with only other parameters starts with 'P'."""
    if data[:1] == b"P":
        head, extra = b"", data
    else:
        end = _tree_length(data)
        head, extra = data[:end], data[end:]
    direct = decode(head) if head else None
    params = []
    if extra:
        if extra[:1] != b"P" or len(extra) < 5:
            raise ValueError(f"{len(extra)} bytes after the reply tree that are no 'P' section")
        count = struct.unpack(">I", extra[1:5])[0]
        rest = extra[5:]
        for _ in range(count):
            if len(rest) < 4:
                raise ValueError("'P' section is cut short")
            key, rest = rest[:4], rest[4:]
            ln = _tree_length(rest)
            params.append((key, decode(rest[:ln])))
            rest = rest[ln:]
        if rest:
            raise ValueError(f"{len(rest)} bytes after the 'P' section")
    return direct, params


def _tree_length(data):
    """Bytes the first tree in `data` occupies (the same grammar as decode)."""
    pos = 0

    def take(n):
        nonlocal pos
        if pos + n > len(data):
            raise ValueError("reply tree is cut short")
        b = data[pos:pos + n]
        pos += n
        return b

    def node(depth=0):
        if depth > 32:
            raise ValueError("reply tree too deep")
        tag = take(1)
        if tag in (b"D", b"F"):
            take(4)
            take(struct.unpack(">I", take(4))[0])
        elif tag == b"L":
            for _ in range(struct.unpack(">I", take(4))[0]):
                node(depth + 1)
        elif tag == b"R":
            take(4)
            for _ in range(struct.unpack(">I", take(4))[0]):
                take(4)
                node(depth + 1)
        elif tag == b"C":
            take(4)
            node(depth + 1)
        else:
            raise ValueError(f"unknown node tag {tag!r} at {pos - 1}")

    node()
    return pos


# ---- printing ------------------------------------------------------------------

def _c(b):
    """A code as notation: bare when it is plain, quoted otherwise."""
    s = b.decode("mac_roman")
    t = s.rstrip(" ")
    if t and all(ch in _P.IDENT for ch in t) and t not in ("true", "false"):
        return t
    return "'" + s + "'"


def _rect(b):
    top, left, bottom, right = struct.unpack(">hhhh", b)
    return top, left, bottom, right


def to_text(node):
    k = node[0]
    if k == "D":
        t, b = node[1], node[2]
        if t == b"TEXT":
            return '"' + b.decode("mac_roman").replace("\\", "\\\\").replace('"', '\\"') + '"'
        if t == b"long" and len(b) == 4:
            return str(struct.unpack(">i", b)[0])
        if t == b"shor" and len(b) == 2:
            return f"shor({struct.unpack('>h', b)[0]})"
        if t == b"bool" and len(b) == 1:
            return "true" if b[0] else "false"
        if t in (b"true", b"fals") and not b:
            return "true" if t == b"true" else "false"
        if t == b"enum" and len(b) == 4:
            return _c(b)
        if t in (b"type", b"prop", b"keyw") and len(b) == 4:
            return f"{_c(t)}({_c(b)})"
        if t == b"null" and not b:
            return "null()"
        return f"{_c(t)}(«{b.hex().upper()}»)"
    if k == "L":
        return "[" + ", ".join(to_text(n) for n in node[1]) + "]"
    if k == "R":
        body = "{" + ", ".join(f"{_c(key)}:{to_text(n)}" for key, n in node[2]) + "}"
        return body if node[1] == b"reco" else _c(node[1]) + body
    return repr(node)


def to_value(node):
    """A plain JSON value: text, numbers, lists, records as dicts (with "_type" for a
    typed record, e.g. an object specifier); other descriptors as {"_type", "hex"}."""
    k = node[0]
    if k == "D":
        t, b = node[1], node[2]
        if t == b"TEXT":
            return b.decode("mac_roman")
        if t == b"long" and len(b) == 4:
            return struct.unpack(">i", b)[0]
        if t == b"shor" and len(b) == 2:
            return struct.unpack(">h", b)[0]
        if t == b"magn" and len(b) == 4:
            return struct.unpack(">I", b)[0]
        if t == b"doub" and len(b) == 8:
            return struct.unpack(">d", b)[0]
        if t == b"sing" and len(b) == 4:
            return struct.unpack(">f", b)[0]
        if t == b"bool" and len(b) == 1:
            return bool(b[0])
        if t in (b"true", b"fals") and not b:
            return t == b"true"
        if t == b"null" and not b:
            return None
        if t == b"qdrt" and len(b) == 8:
            top, left, bottom, right = _rect(b)
            return {"_type": "qdrt", "top": top, "left": left, "bottom": bottom, "right": right}
        if t in (b"enum", b"type", b"prop", b"keyw") and len(b) == 4:
            return {"_type": t.decode("mac_roman").strip(), "code": b.decode("mac_roman")}
        return {"_type": t.decode("mac_roman"), "hex": b.hex().upper()}
    if k == "L":
        return [to_value(n) for n in node[1]]
    if k == "R":
        d = {key.decode("mac_roman"): to_value(n) for key, n in node[2]}
        if node[1] != b"reco":
            d = {"_type": node[1].decode("mac_roman"), **d}
        return d
    return None


# ---- helpers for callers that build references in Python -----------------------

def obj(want, form, seld, container="null()"):
    """Notation for one object specifier: obj("cwin", "name", '"Notes"')."""
    return f"obj{{want:type({want}), form:{form}, seld:{seld}, from:{container}}}"


def prop(code, container):
    """Notation for a property of an object: prop("pnam", obj(...))."""
    return obj("prop", "prop", f"type({code})", container)
