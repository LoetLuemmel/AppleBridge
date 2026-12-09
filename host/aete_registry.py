"""aete_registry.py - which programs on a guest are scriptable, and what they understand.

Step 3 of the aete plan (applebridge/product-planning, "AppleBridge Semantic
Discovery"): walk a volume with LISTDIR, look into every program's resource MAP
with READFILE/R (daemon 0.8d71; a few kilobytes per file, never the whole file),
and record which carry an 'aete' (their own terminology), an 'aeut' (the
standard terminology AppleScript itself contributes) or an 'scsz'.

'scsz' matters more than it looks. Inside Macintosh: Interapplication
Communication (1994), "Apple Event Terminology Resources": an application whose
plug-ins carry their own 'aete' "must provide an 'scsz' resource and handle the
Get AETE event", and "to take advantage of dynamic loading, your application
must be running". Measured on dev2019 (2026-12-09): the Finder FILE carries a
1,828-byte 'aete' with no classes; the RUNNING Finder answers Get AETE
('ascr'/'gdte') with the Finder Scripting Extension's 22,688 bytes and 31
classes. So for a program with 'scsz' the file is not the whole truth.

Everything here talks through one callable, send(cmd, timeout) -> (status,
stdout, stderr) - the control port's own shape - so it is testable without a
guest. Stdlib only (D-007).
"""

import base64
import json
import os
import time

import aete
import macbinary
import rsrc_dcmp

__all__ = ["read_resource", "expand", "parse_listdir", "walk", "probe_file", "running",
           "catalog", "CANDIDATE_TYPES", "summary"]

# What can carry terminology: applications (APPL, and the background-only
# appe/APPC/APPD), Finder FNDR, Finder extensions (fext - the Finder Scripting
# Extension), scripting additions (osax), system extensions (INIT - AppleScript
# itself, with its 'aeut'), control panels (cdev) and desk accessories (dfil).
CANDIDATE_TYPES = {"APPL", "appe", "APPC", "APPD", "FNDR", "fext", "osax",
                   "INIT", "cdev", "dfil"}

# Folders that are never worth the walk.
SKIP_FOLDERS = {"Trash", "Temporary Items", "Network Trash Folder", "TheVolumeSettingsFolder"}


# ---- one resource, in ranges ---------------------------------------------------

def _range(send, path, offset, length):
    """One byte range of a resource fork -> (meta, bytes), or None when the
    daemon cannot (before 0.8d71 the verb falls through to ToolServer)."""
    status, stdout, _ = send(f"READFILE/R:{offset}:{length}:{path}", 60.0)
    if status != 0 or not stdout:
        return None
    try:
        mb = macbinary.decode(base64.b64decode(stdout))
    except (ValueError, KeyError):
        return None
    meta = {"type": mb["type"].decode("mac_roman", errors="replace"),
            "creator": mb["creator"].decode("mac_roman", errors="replace")}
    return meta, mb["rsrc"]


def read_resource(send, path, rtype, fetch=True):
    """-> (meta, [(id, bytes|None)], bytes_fetched, [(type, count)]) or None.

    Header (16 B) -> map -> per resource its 4-byte length -> its bytes. Only
    the FIRST resource of `rtype` is fetched (others are listed by id, bytes
    None); `fetch=False` stops after the map, for a look at what is there.
    None means the daemon has no READFILE/R - the caller decides on a fallback.
    """
    got = _range(send, path, 0, 16)
    if got is None:
        return None
    meta, head = got
    fetched = len(head)
    if len(head) < 16:
        return meta, [], fetched, []                 # no resource fork at all
    data_off, map_off, _data_len, map_len = (int.from_bytes(head[i:i + 4], "big")
                                             for i in (0, 4, 8, 12))
    got = _range(send, path, map_off, map_len)
    if got is None or len(got[1]) != map_len:
        return None
    m = got[1]
    fetched += len(m)
    entries = aete.map_entries(m)
    types = sorted((t, len(v)) for t, v in entries.items())
    refs = entries.get(rtype.decode("mac_roman") if isinstance(rtype, bytes) else rtype, [])
    if not refs or not fetch:
        return meta, [(r, None) for r, _ in refs], fetched, types
    rid, doff = refs[0]
    find = _dcmp_finder(send, path, entries, data_off)
    at = data_off + doff
    got = _range(send, path, at, 4)
    if got is None or len(got[1]) != 4:
        return None
    ln = int.from_bytes(got[1], "big")
    got = _range(send, path, at + 4, ln)
    if got is None or len(got[1]) != ln:
        return None
    fetched += 4 + ln
    return meta, [(rid, expand(got[1], find))] + [(r, None) for r, _ in refs[1:]], fetched, types


def expand(buf, dcmp_lookup=None):
    """A resource's bytes as the Resource Manager would hand them over: System 7
    compression (A8 9F 65 72) undone - type 9 only with `dcmp_lookup`, which
    supplies the decompressor's code (see _dcmp_finder). Undecodable data is
    returned as it is, and then fails to parse - visibly, as `parsed: false` -
    rather than vanishing."""
    if rsrc_dcmp.is_compressed(buf):
        try:
            return rsrc_dcmp.decompress(buf, dcmp_lookup)
        except rsrc_dcmp.DecompressError:
            return buf
    return buf


# ---- the decompressor for a type-9 resource ----------------------------------------
# The Resource Manager runs 'dcmp' <id> from the open resource files: the program's own
# first (Canvas 3.0 carries 'dcmp' 14), then the System file (Apple's 'dcmp' 2 and 3).
# The startup volume is the first one DISKINFO lists; its System Folder may be localised.

SYSTEM_FOLDERS = ("System Folder", "Systemordner", "Dossier Système")


def _resource_at(send, path, at):
    got = _range(send, path, at, 4)
    if got is None or len(got[1]) != 4:
        return None
    ln = int.from_bytes(got[1], "big")
    got = _range(send, path, at + 4, ln)
    return got[1] if got is not None and len(got[1]) == ln else None


def _resource_by_id(send, path, rtype, rid):
    got = _range(send, path, 0, 16)
    if got is None or len(got[1]) < 16:
        return None
    data_off, map_off, _dl, map_len = (int.from_bytes(got[1][i:i + 4], "big") for i in (0, 4, 8, 12))
    got = _range(send, path, map_off, map_len)
    if got is None or len(got[1]) != map_len:
        return None
    for r, doff in aete.map_entries(got[1]).get(rtype, []):
        if r == rid:
            return _resource_at(send, path, data_off + doff)
    return None


def _system_files(send):
    status, out, _err = send("DISKINFO", 30.0)
    rows = [r.split("\t") for r in (out or "").replace("\r", "\n").split("\n") if "\t" in r]
    if status != 0 or not rows:
        return []
    return [f"{rows[0][0]}:{folder}:System" for folder in SYSTEM_FOLDERS]


def dcmp_finder(send, own=None):
    """For a resource fork already in hand: `own` = {id: bytes} of its 'dcmp's,
    then the System file over `send`."""
    def find(dcmp_id):
        if own and own.get(dcmp_id):
            return own[dcmp_id]
        for system in _system_files(send):
            code = _resource_by_id(send, system, "dcmp", dcmp_id)
            if code:
                return code
        return None
    return find


def _dcmp_finder(send, path, entries, data_off):
    def find(dcmp_id):
        for r, doff in entries.get("dcmp", []):
            if r == dcmp_id:
                return _resource_at(send, path, data_off + doff)
        for system in _system_files(send):
            code = _resource_by_id(send, system, "dcmp", dcmp_id)
            if code:
                return code
        return None
    return find


# ---- walking a volume ------------------------------------------------------------

def parse_listdir(text):
    """LISTDIR rows -> [(name, type, creator, size, modSecs)]; folders have type 'fldr'.
    Rows end LF, and the host has already made the names UTF-8."""
    out = []
    for line in (text or "").replace("\r", "\n").split("\n"):
        p = line.split("\t")
        if len(p) < 5 or not p[0]:
            continue
        try:
            out.append((p[0], p[1], p[2], int(p[3]), int(p[4])))
        except ValueError:
            continue
    return out


def walk(send, root, max_depth=8, max_folders=3000):
    """-> (files, folders_listed, truncated). files: dicts path/type/creator/size/mod.

    Breadth-first, one LISTDIR per folder (~900 a minute on the emulator,
    2026-08-29). Stops at `max_folders` and says so rather than running on.
    """
    root = root if root.endswith(":") else root + ":"
    queue, files, listed = [(root, 0)], [], 0
    while queue:
        if listed >= max_folders:
            return files, listed, True
        folder, depth = queue.pop(0)
        status, stdout, _ = send("LISTDIR:" + folder, 120.0)
        listed += 1
        if status != 0:
            continue
        for name, typ, crt, size, mod in parse_listdir(stdout):
            if typ == "fldr":
                if depth + 1 <= max_depth and name not in SKIP_FOLDERS:
                    queue.append((folder + name + ":", depth + 1))
            else:
                files.append({"path": folder + name, "type": typ, "creator": crt,
                              "size": size, "mod": mod})
    return files, listed, False


# ---- one file --------------------------------------------------------------------

def summary(buf):
    """A short account of one terminology: suites with their event and class counts."""
    m = aete.model(buf, full=False)
    if m is None:
        return {"parsed": False}
    return {"parsed": True, "complete": m["complete"],
            "suites": [{"code": s["code"], "name": s["name"], "events": len(s["events"]),
                        "classes": len(s.get("classes", []))}
                       for s in m["suites"] if s["events"] or s.get("classes")],
            "whole_suites": [s["code"] for s in m.get("whole_suites", [])],
            "events": sum(len(s["events"]) for s in m["suites"]),
            "classes": sum(len(s.get("classes", [])) for s in m["suites"])}


def probe_file(send, path):
    """-> one catalog entry, or None when the daemon cannot read ranges.

    kind: 'aete' (its own terminology), 'aeut' (standard terminology, AppleScript
    itself), 'none'. dynamic: the file carries 'scsz', so the running program
    may answer Get AETE with more than the file holds.
    """
    r = read_resource(send, path, b"aete", fetch=False)
    if r is None:
        return None
    meta, refs, fetched, types = r
    have = {t for t, _ in types}
    entry = {"type": meta["type"], "creator": meta["creator"],
             "dynamic": "scsz" in have, "kind": "none"}
    for kind in ("aete", "aeut"):
        if kind in have:
            got = read_resource(send, path, kind.encode())
            if got is None or not got[1] or got[1][0][1] is None:
                entry["kind"] = "unreadable"
                break
            buf = got[1][0][1]
            entry.update(kind=kind, bytes=len(buf), **summary(buf))
            if rsrc_dcmp.is_compressed(buf):
                # Still packed: a compression this host does not decode (Desktop
                # Patterns, type 9 / 'dcmp' 3). Named, so it is not read as junk.
                entry["compressed"] = True
            fetched += got[2]
            break
    entry["fetched"] = fetched
    return entry


def running(send):
    """-> {creator: name} of the running processes (PROCLIST/Q)."""
    status, stdout, _ = send("PROCLIST/Q", 15.0)
    out = {}
    if status == 0:
        for line in (stdout or "").replace("\r", "\n").split("\n"):
            p = line.split("\t")
            if len(p) >= 3 and p[0]:
                out[p[2]] = p[0]
    return out


# ---- the catalog -----------------------------------------------------------------

def catalog(send, roots, cache_path=None, refresh=False, max_depth=8,
            max_folders=3000, clock=time.monotonic):
    """Walk `roots`, probe every candidate, keep the answers in `cache_path`.

    A file whose size and modification date are unchanged since the last run
    is not read again (refresh=True reads everything). -> dict with `entries`
    ({path: entry}), counts, and `truncated` when a walk hit max_folders.
    """
    # The cache is loaded even with refresh: it also holds OTHER roots' answers,
    # which a refresh of this root must not throw away.
    cache = {}
    if cache_path and os.path.exists(cache_path):
        try:
            with open(cache_path) as fh:
                cache = json.load(fh).get("files", {})
        except (OSError, ValueError):
            cache = {}
    t0 = clock()
    entries, listed, truncated, read, reused = {}, 0, False, 0, 0
    for root in roots:
        files, n, cut = walk(send, root, max_depth, max_folders)
        listed += n
        truncated = truncated or cut
        if not cut:                                   # a file gone from a whole walk is gone
            seen = {f["path"] for f in files}
            for p in [p for p in cache if p.startswith(root) and p not in seen]:
                del cache[p]
        for f in files:
            if f["type"] not in CANDIDATE_TYPES:
                continue
            old = cache.get(f["path"])
            if (old and not refresh and old.get("size") == f["size"]
                    and old.get("mod") == f["mod"]):
                entries[f["path"]] = old["entry"]
                reused += 1
                continue
            e = probe_file(send, f["path"])
            if e is None:
                # One file the File Manager will not open (dev2019: the CFM-68K
                # Runtime Enabler, which even whole-file READFILE cannot read) is a
                # fact about that file. Whether the daemon reads ranges AT ALL is
                # the caller's check, made once (mac_status build >= 0.8d71).
                e = {"type": f["type"], "creator": f["creator"], "kind": "unreadable",
                     "dynamic": False}
            read += 1
            entries[f["path"]] = e
            cache[f["path"]] = {"size": f["size"], "mod": f["mod"], "entry": e}
    if cache_path:
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        with open(cache_path, "w") as fh:
            json.dump({"files": cache}, fh)
    return {"entries": entries, "folders_listed": listed, "files_read": read,
            "files_reused": reused, "truncated": truncated,
            "seconds": round(clock() - t0, 1)}
