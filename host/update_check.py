"""Tell a guest when a newer AppleBridge release exists (2026-12-01, daemon 0.8d61).

The host asks GitHub which guest kit is the latest release, compares it with the
build the daemon reports in its HELLO reply (`BUILD=0.8d61`), and - once per
version and guest - has the daemon raise a Notification Manager notice with the
`NOTIFY:` verb. It only tells; installing stays the operator's step with the kit.

Kept apart from host_server.py so it can be tested without a socket:

    latest_release()           -> {"build": "0.8d62", "tag": "...", "url": "...", "checked": ts} or None
    newer(a, b)                -> True when build a is newer than build b
    pending_notice(guest, b)   -> (text, build) when the guest should be told, else None
    mark_notified(guest, b)    -> remember it, so the same release is announced once

The GitHub answer is cached in ~/.applebridge/update_check.json for a day and
shared by every host-server instance of the hub (one per guest), so four guests
do not mean four requests. A failed fetch is cached as "no answer" for an hour,
so a host without internet does not ask on every reconnect. The request carries
a generic User-Agent and nothing about the machine or its owner.

Switch it off with APPLEBRIDGE_UPDATE_CHECK=0 (environment or host/local.env).
Stdlib only, like the rest of the host.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

REPO = "LoetLuemmel/AppleBridge"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
STATE_DIR = os.path.expanduser(os.environ.get("APPLEBRIDGE_STATE_DIR", "~/.applebridge"))
CACHE = os.path.join(STATE_DIR, "update_check.json")
NOTIFIED = os.path.join(STATE_DIR, "update_notified.json")
TTL_OK = 24 * 3600          # a successful answer is good for a day
TTL_FAIL = 3600             # no answer: ask again in an hour, not on every reconnect
USER_AGENT = "AppleBridge-update-check"

_BUILD = re.compile(r"^(\d+)\.(\d+)([a-z]?)(\d*)$")
_STAGE = {"d": 0, "a": 1, "b": 2, "": 3}          # development < alpha < beta < final, as in 'vers'


def enabled(env=None):
    """APPLEBRIDGE_UPDATE_CHECK=0 (or off/no/false) switches the check off."""
    v = (env if env is not None else os.environ).get("APPLEBRIDGE_UPDATE_CHECK", "1")
    return v.strip().lower() not in ("0", "off", "no", "false")


def parse_build(s):
    """'0.8d61' -> (0, 8, 0, 61); '0.9' -> (0, 9, 3, 0); anything else -> None.

    The same grammar as the daemon's 'vers' short string: major.minor, then a
    stage letter (d/a/b, none for a final release) and its revision."""
    m = _BUILD.match((s or "").strip())
    if not m:
        return None
    major, minor, stage, rev = m.groups()
    if stage not in _STAGE:
        return None
    return (int(major), int(minor), _STAGE[stage], int(rev or 0))


def build_from_tag(tag):
    """'v0.8d61-kit1' -> '0.8d61'; a tag that names no build -> ''."""
    m = re.match(r"^v?(\d+\.\d+[a-z]?\d*)", (tag or "").strip())
    return m.group(1) if m and parse_build(m.group(1)) else ""


def newer(a, b):
    """True when build `a` is newer than build `b`. Unparseable -> False: never
    announce on a guess."""
    pa, pb = parse_build(a), parse_build(b)
    return bool(pa and pb and pa > pb)


def _read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    os.replace(tmp, path)                 # atomic: another instance never reads half a file


def _fetch(timeout=10):
    req = urllib.request.Request(API, headers={"User-Agent": USER_AGENT,
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as fh:
        return json.load(fh)


def latest_release(now=None, fetch=_fetch, cache=CACHE):
    """The latest release as {"build", "tag", "url", "checked"}, or None when it
    is not known (no answer, or a tag that names no build). Cached; see above."""
    now = time.time() if now is None else now
    c = _read(cache)
    if c and now - c.get("checked", 0) < (TTL_OK if c.get("build") else TTL_FAIL):
        return c if c.get("build") else None
    try:
        doc = fetch()
        tag = doc.get("tag_name", "")
        entry = {"build": build_from_tag(tag), "tag": tag,
                 "url": doc.get("html_url") or RELEASES_PAGE, "checked": now}
    except (urllib.error.URLError, OSError, ValueError):
        entry = {"build": "", "tag": "", "url": "", "checked": now}
    try:
        _write(cache, entry)
    except OSError:
        pass
    return entry if entry["build"] else None


def notice_text(build):
    """What the Mac shows. ASCII only (it crosses to MacRoman as is) and well
    under the 255 characters of the Pascal string the alert takes."""
    return (f"AppleBridge {build} is available. Get the new guest kit from the "
            f"AppleBridge releases page on GitHub and run its installer.")


def pending_notice(guest, build, now=None, fetch=_fetch, cache=CACHE, notified=NOTIFIED):
    """(text, latest) when `guest`, running `build`, should hear about a newer
    release it has not been told about yet; otherwise None."""
    if not build:
        return None                       # a daemon before 0.8d61: it cannot be told
    rel = latest_release(now=now, fetch=fetch, cache=cache)
    if not rel or not newer(rel["build"], build):
        return None
    told = (_read(notified) or {}).get(guest or "local", "")
    if told and not newer(rel["build"], told):
        return None                       # this release (or a later one) was announced already
    return notice_text(rel["build"]), rel["build"]


def mark_notified(guest, build, notified=NOTIFIED):
    data = _read(notified) or {}
    data[guest or "local"] = build
    _write(notified, data)
