"""The watchers run from copies in ~/Library/Application Support/AppleBridge/<kind>/, made by install_guests.py from
WATCH_FILES. A module a watcher imports but the list forgets works on a Mac where an earlier hand copy left it behind,
and breaks a fresh install: operator_notify.py and guest_input.py were missing that way (found 2026-12-12). This test
follows every import that is not guarded by try/except, from each watcher and from guest_boot.py, which hang_watch
runs as a subprocess. It also covers the etherhelper backend detection in net_helper.py."""
import ast, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); HOST = os.path.join(os.path.dirname(HERE), "host"); sys.path.insert(0, HOST)
import install_guests as IG
import net_helper as NH
PASS = FAIL = 0
def check(name, ok, detail=""):
    global PASS, FAIL
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {detail}")); PASS += ok; FAIL += not ok


def guarded(tree):
    """ids of import nodes inside a try body (optional imports with a fallback)"""
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Try):
            for b in n.body:
                for m in ast.walk(b):
                    if isinstance(m, (ast.Import, ast.ImportFrom)):
                        out.add(id(m))
    return out


def needed(script, seen=None):
    seen = set() if seen is None else seen
    path = os.path.join(HOST, script)
    if script in seen or not os.path.exists(path):
        return seen
    seen.add(script)
    tree = ast.parse(open(path, encoding="utf-8").read())
    skip = guarded(tree)
    for n in ast.walk(tree):
        if id(n) in skip:
            continue
        mods = [a.name for a in n.names] if isinstance(n, ast.Import) else (
            [n.module] if isinstance(n, ast.ImportFrom) and n.module else [])
        for m in mods:
            needed(m.split(".")[0] + ".py", seen)
    return seen


for kind, script in IG.WATCH_SCRIPT.items():
    want = needed(script) | (needed("guest_boot.py") if kind == "hangwatch" else set())
    missing = sorted(want - set(IG.WATCH_FILES[kind]))
    check(f"{kind}: WATCH_FILES holds every module {script} needs", not missing, missing)
    absent = [f for f in IG.WATCH_FILES[kind] if not os.path.exists(os.path.join(HOST, f))]
    check(f"{kind}: every listed file exists", not absent, absent)

check("prefs: etherhelper/en8 -> etherhelper", NH.uses_etherhelper("rom x\nether etherhelper/en8\n"))
check("prefs: tap mode -> etherhelper", NH.uses_etherhelper("ether etherhelper/tap0/bridge0/en0"))
check("prefs: slirp -> no helper", not NH.uses_etherhelper("ether slirp\n"))
check("prefs: a commented line does not count", not NH.uses_etherhelper("# ether etherhelper/en8\nether slirp"))
check("prefs: no ether line -> no helper", not NH.uses_etherhelper("rom x\n"))

print(f"\n{PASS} passed, {FAIL} failed"); sys.exit(1 if FAIL else 0)
