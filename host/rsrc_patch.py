#!/usr/bin/env python3
"""rsrc_patch.py — patch a classic Mac program's resources, on a COPY, with a record (legacy PoC P6, D-036).

A patch is a list of edits. Each names a resource and says what is there now and what it becomes:

    {"code": 2, "offset": "0x1A0", "old": "4eba 0100", "new": "4e71 4e71"}
    {"type": "STR ", "id": 128, "rsrc_offset": 12, "old": "...", "new": "..."}
    {"code": 4, "append": "4e71 4e75"}            # a code cave: appended to the segment, its offset is returned

`code` + `offset` count from the segment's CODE (past its 4-byte near or $28-byte far header), the offsets
code_map.py and m68k_disasm.py print; `rsrc_offset` counts from the resource's first byte. `old` must match the file
exactly (a patch is for one version of one program) and `new` must be as long as `old`; spaces in hex are ignored.
An edit that does not change a resource's length leaves every other byte of the fork as it was; an `append` rebuilds
the fork from its map.

Refused: an `old` that does not match (wrong version, or patched already), `new` longer or shorter than `old`, a
destination that is the source, a resource that does not exist. Not refused: a program nobody has listed - D-036
records what was done, it does not decide what may be done.

    rsrc_patch.py SRC.bin PATCH.json DEST.bin [--guest NAME] [--why TEXT] [--no-record]

writes DEST (MacBinary, same name/type/creator/flags) and appends the record to mac/legacy_poc/manifest.json.
"""
import datetime
import hashlib
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import macbinary  # noqa: E402

MANIFEST = os.path.join(os.path.dirname(HERE), "mac", "legacy_poc", "manifest.json")


class PatchError(ValueError):
    pass


def _hex(s):
    s = "".join(str(s).split()).replace("0x", "")
    try:
        return bytes.fromhex(s)
    except ValueError:
        raise PatchError(f"not hex: {s[:40]!r}")


def _int(v):
    return int(v, 0) if isinstance(v, str) else int(v)


# ---- the resource fork ---------------------------------------------------------------------------------------
def parse(rsrc):
    """-> {'head': 16-byte header, 'reserved': bytes 16..255, 'attrs': map attributes, 'types': [(type, [res])]}
    with res = {'id', 'attrs', 'name' (bytes or None), 'data', 'data_at' (offset of the length word in the fork)}"""
    if len(rsrc) < 16:
        raise PatchError("no resource fork")
    data_off, map_off, data_len, map_len = struct.unpack(">IIII", rsrc[:16])
    m = rsrc[map_off:map_off + map_len]
    attrs, tl_off, nl_off = struct.unpack(">HHH", m[22:28])
    n = struct.unpack(">H", m[tl_off:tl_off + 2])[0] + 1
    types = []
    for i in range(n):
        e = tl_off + 2 + i * 8
        t = m[e:e + 4]
        count = struct.unpack(">H", m[e + 4:e + 6])[0] + 1
        ref = tl_off + struct.unpack(">H", m[e + 6:e + 8])[0]
        lst = []
        for j in range(count):
            r = ref + j * 12
            rid, noff = struct.unpack(">hH", m[r:r + 4])
            rattr = m[r + 4]
            doff = int.from_bytes(m[r + 5:r + 8], "big")
            at = data_off + doff
            ln = struct.unpack(">I", rsrc[at:at + 4])[0]
            name = None
            if noff != 0xFFFF:
                p = nl_off + noff
                name = m[p + 1:p + 1 + m[p]]
            lst.append({"id": rid, "attrs": rattr, "name": name, "data": rsrc[at + 4:at + 4 + ln], "data_at": at})
        types.append((t, lst))
    return {"head": rsrc[:16], "reserved": rsrc[16:data_off] if data_off >= 16 else b"", "attrs": attrs,
            "types": types}


def build(fork):
    """the parsed fork -> bytes (data first at 256, then the map), as the Resource Manager writes it"""
    data = bytearray()
    names = bytearray()
    refs = []
    for t, lst in fork["types"]:
        for r in lst:
            refs.append((t, r, len(data), None if r["name"] is None else len(names)))
            data += struct.pack(">I", len(r["data"])) + r["data"]
            if r["name"] is not None:
                names += bytes([len(r["name"])]) + r["name"]
    ntypes = len(fork["types"])
    tl = bytearray(struct.pack(">H", (ntypes - 1) & 0xFFFF))
    reflists = bytearray()
    k = 0
    for t, lst in fork["types"]:
        tl += t + struct.pack(">HH", len(lst) - 1, 2 + ntypes * 8 + len(reflists))
        for r in lst:
            _t, _r, doff, noff = refs[k]
            k += 1
            reflists += struct.pack(">hH", r["id"], 0xFFFF if noff is None else noff)
            reflists += bytes([r["attrs"]]) + doff.to_bytes(3, "big") + b"\0\0\0\0"
    data_off = 256
    map_off = data_off + len(data)
    tl_off = 28
    nl_off = tl_off + len(tl) + len(reflists)
    mp = bytearray(16) + b"\0\0\0\0" + b"\0\0" + struct.pack(">HHH", fork["attrs"], tl_off, nl_off)
    mp += tl + reflists + names
    head = struct.pack(">IIII", data_off, map_off, len(data), len(mp))
    mp[0:16] = head
    reserved = (fork.get("reserved") or b"")[:240].ljust(240, b"\0")
    return bytes(head + reserved + data + mp)


def _find(fork, rtype, rid):
    for t, lst in fork["types"]:
        if t == rtype:
            for r in lst:
                if r["id"] == rid:
                    return r
    raise PatchError(f"no resource {rtype.decode('mac_roman')} {rid}")


def content_sha256(rsrc):
    """a hash of the RESOURCES (type, id, attributes, name, data), not of the fork's bytes: the system writes into
    the fork header's reserved bytes (16..255) when a file has been on a guest, so the raw hash of the same program
    changes in a round trip (LostSqrt on mbp2013, 2026-12-10: 5 bytes in 70..117, every resource identical)"""
    h = hashlib.sha256()
    for t, lst in sorted(parse(rsrc)["types"]):
        for r in sorted(lst, key=lambda r: r["id"]):
            h.update(t + struct.pack(">hBI", r["id"], r["attrs"], len(r["data"])) + (r["name"] or b"") + b"\0"
                     + r["data"])
    return h.hexdigest()


def code_header(data):
    """the CODE n header length: 4 (near) or $28 (far, starts $FFFF)"""
    return 0x28 if data[:2] == b"\xff\xff" else 4


# ---- applying ------------------------------------------------------------------------------------------------
def apply(rsrc, edits):
    """-> (new fork bytes, [applied edit with resolved offsets])"""
    fork = parse(rsrc)
    out = bytearray(rsrc)
    rebuilt = False
    done = []
    for n, e in enumerate(edits):
        if "code" in e:
            rtype, rid = b"CODE", _int(e["code"])
        else:
            rtype = str(e["type"]).encode("mac_roman").ljust(4)[:4]
            rid = _int(e["id"])
        if rtype == b"CODE" and rid == 0:
            raise PatchError("CODE 0 is the jump table: patch a segment")
        r = _find(fork, rtype, rid)
        base = code_header(r["data"]) if "code" in e else 0
        if "append" in e:
            new = _hex(e["append"])
            if not new:
                raise PatchError(f"edit {n}: nothing to append")
            at = len(r["data"])
            r["data"] = r["data"] + new
            rebuilt = True
            done.append({**e, "resource": f"{rtype.decode('mac_roman')} {rid}", "rsrc_offset": at,
                         **({"offset": "0x%X" % (at - base)} if "code" in e else {}), "bytes": len(new)})
            continue
        off = base + _int(e["offset"] if "code" in e else e["rsrc_offset"])
        old, new = _hex(e["old"]), _hex(e["new"])
        if len(old) != len(new):
            raise PatchError(f"edit {n}: new is {len(new)} bytes, old {len(old)}: an in-place patch keeps the length "
                             "(use 'append' for a code cave and branch to it)")
        have = r["data"][off:off + len(old)]
        if have != old:
            raise PatchError(f"edit {n}: {rtype.decode('mac_roman')} {rid} +$%X holds %s, not %s - another version of "
                             "the program, or patched already" % (off - base, have.hex(), old.hex()))
        r["data"] = r["data"][:off] + new + r["data"][off + len(new):]
        if not rebuilt:
            p = r["data_at"] + 4 + off
            out[p:p + len(new)] = new
        done.append({**e, "resource": f"{rtype.decode('mac_roman')} {rid}", "rsrc_offset": off, "bytes": len(new)})
    return (build(fork) if rebuilt else bytes(out)), done


def patch_file(src_blob, edits):
    """MacBinary or bare fork in -> (MacBinary out, applied, info)"""
    if macbinary.looks_like_macbinary(src_blob):
        mb = macbinary.decode(src_blob)
    else:
        mb = {"name": "Patched", "type": b"APPL", "creator": b"????", "flags": 0, "data": b"", "rsrc": src_blob}
    new_rsrc, done = apply(mb["rsrc"], edits)
    out = macbinary.encode(mb["data"], new_rsrc, mb["name"], mb["type"], mb["creator"], mb["flags"])
    info = {"sha256_resources_before": content_sha256(mb["rsrc"]),
            "sha256_resources_after": content_sha256(new_rsrc),
            "sha256_rsrc_before": hashlib.sha256(mb["rsrc"]).hexdigest(),
            "sha256_rsrc_after": hashlib.sha256(new_rsrc).hexdigest(),
            "sha256_macbinary_before": hashlib.sha256(src_blob).hexdigest(),
            "sha256_macbinary_after": hashlib.sha256(out).hexdigest(), "name": mb["name"]}
    return out, done, info


def record(info, done, src, dest, guest=None, why=None, manifest=MANIFEST):
    """append the D-036 record to the manifest -> the record"""
    rec = {"date": datetime.date.today().isoformat(), "source": src, "copy": dest, "guest": guest,
           "program": info["name"], "original_sha256_resources": info["sha256_resources_before"],
           "result_sha256_resources": info["sha256_resources_after"],
           "original_sha256_rsrc": info["sha256_rsrc_before"],
           "result_sha256_rsrc": info["sha256_rsrc_after"],
           "edits": [{k: v for k, v in d.items() if k not in ("data_at",)} for d in done]}
    if why:
        rec["why"] = why
    m = json.load(open(manifest, encoding="utf-8"))
    m.setdefault("patches", []).append(rec)
    with open(manifest, "w", encoding="utf-8") as f:
        json.dump(m, f, indent=1, ensure_ascii=False)
        f.write("\n")
    return rec


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    opts = dict(a[2:].split("=", 1) if "=" in a else (a[2:], True) for a in argv if a.startswith("--"))
    if len(args) != 3:
        print(__doc__)
        return 2
    src, patch, dest = args
    if os.path.abspath(src) == os.path.abspath(dest):
        print("refused: the destination is the source - D-036 patches a copy only")
        return 1
    edits = json.load(open(patch))
    edits = edits["edits"] if isinstance(edits, dict) else edits
    try:
        out, done, info = patch_file(open(src, "rb").read(), edits)
    except PatchError as e:
        print("refused:", e)
        return 1
    open(dest, "wb").write(out)
    if not opts.get("no-record"):
        record(info, done, src, dest, opts.get("guest"), opts.get("why"))
    print(json.dumps({"written": dest, **info, "edits": done}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
