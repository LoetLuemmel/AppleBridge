#!/usr/bin/env python3
"""The test-bed assessment battery: one guest, every competence row the bridge can measure by itself.

    uv run python host/tools/testbed/battery.py --guest dev2019 --volume MeinMac [--home MeinMac:AppleBridge:]
                                                [--arch 68k|ppc] [--outdir docs/evidence/testbed-2026-12]

The first ten checks are the System-7 floor battery (host/tools/s7floor/battery.py, run_checks), unchanged, so a
floor result and a test-bed result mean the same thing. On top of them: the command tier (Echo nonce), the daemon's
own log, NBP lookup, region-screenshot latency, a 256 KB fork-aware round trip with its throughput, and the
toolchain — a small MPW tool built with the guest's own compiler and linker, then run, its output read back. On a
PowerPC guest the 68K toolchain is tried as well as MrC/PPCLink: whether 68K builds survive there is one of the
questions. A compile benchmark (5x the same Toolbox-header file) gives the performance row.

Mutating steps touch only <home>testbed:. One JSON line per run is appended to <outdir>/results.jsonl;
host/tools/testbed/grade.py turns those lines into the grade matrix.
"""
import argparse
import os
import re
import secrets
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "host"))

TOOL_SRC = r"""/* testbed probe: an MPW tool built on the guest by the assessment battery */
#include <Types.h>
#include <Memory.h>
#include <Quickdraw.h>
#include <Fonts.h>
#include <Windows.h>
#include <Menus.h>
#include <Dialogs.h>
#include <Events.h>
#include <stdio.h>

int main(int argc, char *argv[])
{
    long sum = 0;
    int i;
    for (i = 1; i <= 1000; i++)
        sum += i;
    printf("TBPROBE %s %ld\n", argc > 1 ? argv[1] : "-", sum);
    return 0;
}
"""

# Where a guest's libraries may sit when {Libraries}/{CLibraries} are wrong (the LIBS trick, ~/.claude/CLAUDE.md).
LIB_FALLBACKS_68K = ["{MPW}Interfaces&Libraries:Libraries:", "{MPW}Libraries:"]


def timed(fn, *a, **kw):
    t = time.monotonic()
    r = fn(*a, **kw)
    return r, round(time.monotonic() - t, 2)


def run(guest, volume, home, arch, outdir, skip_build=False, label=None, sc_flags=""):
    import importlib.util
    import guests as gt
    spec = importlib.util.spec_from_file_location("s7floor_battery", os.path.join(REPO, "host", "tools", "s7floor",
                                                                                   "battery.py"))
    floor = importlib.util.module_from_spec(spec)          # by path: this file is called battery.py as well
    spec.loader.exec_module(floor)
    run_checks = floor.run_checks

    g = gt.by_name(gt.load(), guest)
    home = home or f"{volume}:AppleBridge:"
    os.makedirs(outdir, exist_ok=True)
    started = time.strftime("%Y-%m-%d %H:%M:%S")
    base, t_base = timed(run_checks, g.ctrl_port, guest, volume, outdir, False, home)
    from mcp import tools                                  # imported by run_checks with the port already set

    res, metrics = dict(base), {"base_seconds": t_base}

    def check(name, ok, ev, **m):
        res[name] = {"ok": bool(ok), "evidence": str(ev)[:400]}
        metrics.update(m)
        print(f"{'PASS' if ok else 'FAIL'}  {name:14s} {str(ev)[:140]!r}", flush=True)

    def sh(cmd, timeout=60):
        r = tools.mpw_execute(cmd, timeout=timeout)
        out = r.get("output") or ""
        return ("" if out == "(no output)" else out), r

    st = tools.mac_status()
    raw = st.get("raw") or ""
    stat = dict(kv.split("=", 1) for kv in raw.split(";") if "=" in kv)
    metrics["stat"] = {k: stat.get(k) for k in ("build", "net", "toolserver", "home", "heaplimit", "uptime", "err")}

    nonce = secrets.token_hex(4)
    (out, _), t = timed(sh, f"Echo {nonce}")
    check("echo", nonce in out, out.strip() or "(empty)", echo_s=t)

    lg = tools.mac_verbose_log(max_bytes=600)
    check("verbose_log", lg.get("success") and lg.get("bytes", 0) > 0, (lg.get("log") or lg.get("error") or "")[-200:])

    nb = tools.mac_appletalk_browse()
    ents = nb.get("entities") or []
    check("nbp", nb.get("success") and len(ents) > 0, {"n": len(ents), "err": nb.get("error")}, nbp_entities=len(ents))

    s, t = timed(tools.mac_screenshot, [0, 0, 320, 200])
    check("shot_region", s.get("success"), {k: s.get(k) for k in ("encoding", "wire_bytes", "error")}, region_shot_s=t)
    s, t = timed(tools.mac_screenshot)
    metrics["full_shot_s"] = t if s.get("success") else None
    metrics["full_shot_bytes"] = s.get("wire_bytes")

    payload = os.urandom(256 * 1024)
    src, back = os.path.join(outdir, f"{guest}_256k.bin"), os.path.join(outdir, f"{guest}_256k.back")
    open(src, "wb").write(payload)
    p, tp = timed(tools.mac_put_file, src, f"{home}tb256k", type="BINA", creator="ABrg")
    gg, tg = timed(tools.mac_get_file, f"{home}tb256k", back, format="data")
    same = os.path.exists(back) and open(back, "rb").read() == payload
    for f in (src, back):
        if os.path.exists(f):
            os.remove(f)
    kbs = lambda sec: round(256 / sec, 1) if sec else None
    check("transfer_256k", p.get("success") and gg.get("success") and same,
          {"put_s": tp, "get_s": tg, "identical": same, "err": p.get("error") or gg.get("error")},
          put_kbs=kbs(tp), get_kbs=kbs(tg))

    if not skip_build and stat.get("toolserver") == "1":
        build_rows(sh, tools, home, arch, check, metrics, nonce, sc_flags)

    line = {"guest": label or guest, "port_guest": guest, "arch": arch, "started": started, "results": res, "metrics": metrics}
    with open(os.path.join(outdir, "results.jsonl"), "a") as fh:
        fh.write(__import__("json").dumps(line) + "\n")
    print(f"{guest}: {sum(v['ok'] for v in res.values())}/{len(res)} passed")
    return line


def build_rows(sh, tools, home, arch, check, metrics, nonce, sc_flags=""):
    d = f"{home}testbed:"
    sh(f"NewFolder \"{d}\"")
    w = tools.mac_write_file(f"{d}tb.c", TOOL_SRC.replace("\n", "\r"))
    if not w.get("success"):
        check("build68k", False, {"stage": "write", "err": w.get("error")})
        return

    # A command-tier-only ToolServer (the Duo, 2026-12-05) has no compiler at all: that is an absence, not a defect.
    if not sh("Which SC")[0].strip():
        check("build68k", False, {"absent": "no SC on this ToolServer (command tier only)"}, build68k_absent=True)
        return

    # 68K: SC + Link of an MPW tool. {Libraries} first; the LIBS fallback counts as a workaround.
    lib_dir, workaround = None, False
    for cand in ["{Libraries}"] + LIB_FALLBACKS_68K:
        out, _ = sh(f'Exists "{cand}Interface.o"')
        if out.strip() and "NoDir" not in out:
            lib_dir, workaround = cand, cand != "{Libraries}"
            break
        out, _ = sh(f'Exists "{cand}Libraries:Interface.o"')
        if out.strip() and "NoDir" not in out:
            lib_dir, workaround = cand + "Libraries:", True
            break
    clib = "{CLibraries}" if not workaround else "CLibraries:".join(lib_dir.rsplit("Libraries:", 1))   # the LAST one: "Interfaces&Libraries:" also matches
    if sc_flags:                                           # e.g. the SE/30's stale {CIncludes}: -i "<real path>"
        workaround = True
        metrics["sc_flags"] = sc_flags
    sh(f"Delete -i \"{d}tb.c.o\" \"{d}tbtool\"")
    (_, _), t_sc = timed(sh, f"SC {sc_flags} \"{d}tb.c\" -o \"{d}tb.c.o\" ≥ \"{d}sc.err\"", 300)
    ok_o = (sh(f"Exists \"{d}tb.c.o\"")[0].strip() != "")
    link = (f"Link -o \"{d}tbtool\" -t MPST -c 'MPS ' \"{d}tb.c.o\" \"{clib}StdCLib.o\" \"{lib_dir}IntEnv.o\" "
            f"\"{lib_dir}Interface.o\" \"{lib_dir}MacRuntime.o\" ≥ \"{d}link.err\"") if lib_dir else None
    t_link, ran = None, ""
    if ok_o and link:
        (_, _), t_link = timed(sh, link, 300)
        if sh(f"Exists \"{d}tbtool\"")[0].strip():
            ran = sh(f"\"{d}tbtool\" {nonce}", 60)[0]
    err = "" if ok_o else sh(f"Catenate \"{d}sc.err\"")[0][-300:]
    if ok_o and not ran:
        err = sh(f"Catenate \"{d}link.err\"")[0][-300:]
    ok68 = f"TBPROBE {nonce} 500500" in ran
    check("build68k", ok68, {"libs": lib_dir, "workaround": workaround, "obj": ok_o, "out": ran.strip()[:80],
                             "err": err}, sc_s=t_sc, link68k_s=t_link, build68k_workaround=workaround)
    if ok_o:                                               # benchmark: the same compile five times
        t0 = time.monotonic()
        for _ in range(5):
            sh(f"SC {sc_flags} \"{d}tb.c\" -o \"{d}tb.c.o\" ≥ \"{d}sc.err\"", 300)
        metrics["sc5_s"] = round(time.monotonic() - t0, 2)

    if arch != "ppc":
        return
    sh(f"Delete -i \"{d}tb.c.x\" \"{d}tbppc\"")
    (_, _), t_mrc = timed(sh, f"MrC \"{d}tb.c\" -o \"{d}tb.c.x\" ≥ \"{d}mrc.err\"", 300)
    ok_x = sh(f"Exists \"{d}tb.c.x\"")[0].strip() != ""
    ppclink = (f"PPCLink -o \"{d}tbppc\" -t MPST -c 'MPS ' \"{d}tb.c.x\" \"{{SharedLibraries}}InterfaceLib\" "
               f"\"{{SharedLibraries}}StdCLib\" \"{{PPCLibraries}}StdCRuntime.o\" \"{{PPCLibraries}}PPCCRuntime.o\" "
               f"\"{{PPCLibraries}}PPCToolLibs.o\" ≥ \"{d}ppclink.err\"")
    t_pl, ran = None, ""
    if ok_x:
        (_, _), t_pl = timed(sh, ppclink, 300)
        if sh(f"Exists \"{d}tbppc\"")[0].strip():
            ran = sh(f"\"{d}tbppc\" {nonce}", 60)[0]
    err = sh(f"Catenate \"{d}mrc.err\"")[0][-300:] if not ok_x else ("" if ran else sh(f"Catenate \"{d}ppclink.err\"")[0][-300:])
    check("buildppc", f"TBPROBE {nonce} 500500" in ran, {"obj": ok_x, "out": ran.strip()[:80], "err": err},
          mrc_s=t_mrc, ppclink_s=t_pl)
    if ok_x:
        t0 = time.monotonic()
        for _ in range(5):
            sh(f"MrC \"{d}tb.c\" -o \"{d}tb.c.x\" ≥ \"{d}mrc.err\"", 300)
        metrics["mrc5_s"] = round(time.monotonic() - t0, 2)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--guest", required=True)
    ap.add_argument("--volume", required=True)
    ap.add_argument("--home")
    ap.add_argument("--arch", choices=("68k", "ppc"), default="68k")
    ap.add_argument("--outdir", default=os.path.join(REPO, "docs", "evidence", "testbed-2026-12"))
    ap.add_argument("--skip-build", action="store_true")
    ap.add_argument("--sc-flags", default="", help='extra SC flags, e.g. -i "<CIncludes>" on a guest whose '
                    '{CIncludes} is wrong; recorded, and graded as a workaround')
    ap.add_argument("--label", help="column name in the matrix (default: the guest), e.g. g4-classic")
    a = ap.parse_args()
    run(a.guest, a.volume, a.home, a.arch, a.outdir, a.skip_build, a.label, a.sc_flags)
