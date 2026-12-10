#!/usr/bin/env python3
"""Grade the test-bed assessment: results.jsonl + lifecycle.jsonl -> a 1..6 matrix (German school grades).

    /usr/bin/python3 host/tools/testbed/grade.py [--dir docs/evidence/testbed-2026-12] [--vega out.json]

1 very good, 2 good, 3 satisfactory (works with a documented workaround or a clear limit), 4 sufficient (partly),
5 poor (manual only / unreliable), 6 defective or absent. A 6 carries D (defect) or A (absent by design or hardware);
"n/a" marks a row that cannot apply (a PowerPC build on a 68K machine). Every grade is computed by a rule in RULES
from measured values; the only inputs that are not measured in the run are the FACTS below, each with its source.
The newest battery line and the newest lifecycle line per column are used.
"""
import argparse
import json
import os

ROWS = [
    ("transport", "Link & transport"),
    ("observe", "Status & observability"),
    ("command", "Command tier (ToolServer)"),
    ("build68k", "68K build (SC + Link, run)"),
    ("buildppc", "Native PPC build (MrC + PPCLink, run)"),
    ("transfer", "File transfer (forks, 256 KB)"),
    ("screen", "Screen capture"),
    ("guiapp", "GUI app: build, launch, quit"),
    ("keyboard", "Keyboard: typing, Cmd-key menus"),
    ("menus", "Menus by pointer (pull-down)"),
    ("mouse", "Mouse: synthetic click, real click, move"),
    ("clipboard", "Clipboard"),
    ("lifecycle", "Restart & recovery"),
    ("unattended", "Unattended operation"),
    ("appletalk", "AppleTalk / AppleShare"),
    ("perf", "Compile performance"),
]

# Not measurable from the bridge itself; each value names where it is documented.
FACTS = {
    "real_mouse": {   # a host-side real-pointer path exists (reaches menus, Standard File, modal dialogs)
        "dev2019": "cliclick on the hub (mac_host_click)", "mbp2013": "cliclick over ssh (guest_input.py)",
        "claudia": "cliclick over ssh (guest_input.py)", "odroid-c2": "xdotool in the container (s7floor/guest.sh)",
        "g4": None, "g4-classic": None, "se30": None, "duo": None,
    },
    "watchdogs": {    # hang + dialog watch installed for the row (guests.conf: rows of type hw get the host server only)
        "dev2019": True, "mbp2013": True, "claudia": True, "odroid-c2": True,
        "g4": False, "g4-classic": False, "se30": False, "duo": False,
    },
}

RULES = {
    "transport": "1: STAT + Echo pass and the link comes back unaided after a restart; +1 if the ten base checks "
                 "need > 10 s; 3 if the restart needed the operator",
    "observe": "1: STAT, DISKINFO, PROCLIST, LOG, MONITOR all pass; each failure costs 2",
    "command": "1: Echo nonce < 0.3 s; 2: slower; 6D: fails",
    "build68k": "1: builds and runs, Link <= 5 s; 2: Link <= 60 s; 3: needed a library- or include-path workaround; "
                "6A: no compiler installed; 6D: fails",
    "buildppc": "1: builds and runs; 6D: fails; n/a on a 68K machine",
    "transfer": "1: all round trips byte-identical and the slower direction >= 300 KB/s; 2: >= 150 KB/s; 3: slower",
    "screen": "1: full frame <= 0.5 s; 2: <= 1.5 s; 3: slower; region capture must pass",
    "guiapp": "TBGui (a window, four menus, a log) compiled and linked ON the guest, launched, quit by Cmd-Q: "
              "1: all pass; 3: only with extra compiler flags (a wrong {CIncludes}), or built on another guest because "
              "this one has no compiler; 6A: no compiler and not installed; 6D: any fails; - not run",
    "keyboard": "1: typed text arrives in TextEdit and Cmd-M fires its menu item; 6D: either fails",
    "menus": "real pointer press-drag-release: Finder Apple menu -> About, and TBGui Test -> Ping: 1: both; "
             "3: one; the pointer is the host's (an emulator) or the guest's own virtual mouse (mac_pointer, a VBL "
             "gesture player, daemon 0.8d67: real hardware); 6A: neither pointer path; 6D: fails",
    "mouse": "1: synthetic click, real click and real move all land within 3 px (host pointer or the guest's "
             "virtual mouse); 3: synthetic click only (no pointer path); 6D: a click misses",
    "clipboard": "1: set + get round trip; 6D: fails",
    "lifecycle": "1: back <= 60 s; 2: <= 180 s or shutdown-only restart; 3: slower; 5: did not come back",
    "unattended": "1: boot shepherd and hang/dialog watch both work; 3: no watchdogs (hw row); "
                  "4: the operator had to answer a boot dialog",
    "appletalk": "1: NBP lookup finds entities; 3: no NBP, but an AppleShare volume is mounted (AFP over TCP by the "
                 "host OS, e.g. Tiger's Finder under Classic); 6A: neither",
    "perf": "5x SC of a Toolbox-header file: 1 <= 8 s; 2 <= 15 s; 3 <= 30 s; 4 slower",
}


def newest(lines, key):
    out = {}
    for d in lines:
        out[d[key]] = d
    return out


def load(dirpath):
    def read(name):
        p = os.path.join(dirpath, name)
        return [json.loads(l) for l in open(p)] if os.path.exists(p) else []
    gui = {}
    for d in read("gui.jsonl"):                            # an about line and an app line per column, newest wins
        cur = gui.setdefault(d["guest"], {})
        if "app" in d:
            cur["app"], cur["gui_build_s"], cur["sc_flags"] = d["app"], d.get("gui_build_s"), d.get("sc_flags")
            cur["gui_absent"], cur["gui_prebuilt"] = d.get("gui_absent"), d.get("gui_prebuilt")
        if "opened" in d:
            cur["about"] = d
    return newest(read("results.jsonl"), "guest"), newest(read("lifecycle.jsonl"), "guest"), gui


def ok(r, *names):
    return all(r.get(n, {}).get("ok") for n in names)


def grade(guest, run, life, gui=None):
    """-> {row: (grade, note)} for one column. grade is an int 1..6, '6D'/'6A', or 'n/a'."""
    r, m, g = run["results"], run["metrics"], {}
    operator = bool(life) and (life.get("shepherd_rc") not in (0, None) or life.get("operator"))
    back = life.get("back_s") if life else None

    t = 1 if ok(r, "status", "echo") else 4
    t += 1 if m.get("base_seconds", 0) > 10 else 0
    if life and back is None:
        t = 5
    elif operator:
        t = max(t, 3)
    g["transport"] = (min(t, 6), f"net={m.get('stat', {}).get('net')}, base {m.get('base_seconds')} s")

    fails = sum(not ok(r, n) for n in ("status", "diskinfo", "proclist", "verbose_log", "monitor"))
    g["observe"] = (min(1 + 2 * fails, 6), f"{fails} failed")

    g["command"] = ((1 if m.get("echo_s", 9) < 0.3 else 2) if ok(r, "echo") else "6D", f"Echo {m.get('echo_s')} s")

    if "build68k" not in r:
        g["build68k"] = ("6A", "no ToolServer")
    elif m.get("build68k_absent"):
        g["build68k"] = ("6A", "no compiler installed (command tier only)")
    elif not ok(r, "build68k"):
        g["build68k"] = ("6D", r["build68k"]["evidence"][:80])
    elif m.get("build68k_workaround"):
        g["build68k"] = (3, "library-path workaround")
    else:
        ln = m.get("link68k_s") or 0
        g["build68k"] = (1 if ln <= 5 else 2 if ln <= 60 else 3, f"SC {m.get('sc_s')} s, Link {ln} s")

    if run.get("arch") != "ppc":
        g["buildppc"] = ("n/a", "68K machine")
    else:
        g["buildppc"] = (1 if ok(r, "buildppc") else "6D", f"MrC {m.get('mrc_s')} s, PPCLink {m.get('ppclink_s')} s")

    slow = min(m.get("put_kbs") or 0, m.get("get_kbs") or 0)
    if not ok(r, "write+read", "put+get", "transfer_256k"):
        g["transfer"] = ("6D", "a round trip failed")
    else:
        g["transfer"] = (1 if slow >= 300 else 2 if slow >= 150 else 3,
                         f"put {m.get('put_kbs')} / get {m.get('get_kbs')} KB/s")

    full = m.get("full_shot_s")
    if not ok(r, "screenshot", "shot_region") or full is None:
        g["screen"] = (4 if ok(r, "shot_region") else "6D", "full frame failed" if ok(r, "shot_region") else "failed")
    else:
        g["screen"] = (1 if full <= 0.5 else 2 if full <= 1.5 else 3, f"full {full} s, region {m.get('region_shot_s')} s")

    gui = gui or {}
    app, about, pointer = gui.get("app") or {}, gui.get("about") or {}, FACTS["real_mouse"].get(guest)
    if gui.get("gui_prebuilt") and app:
        g["guiapp"] = (3 if ok(app, "gui_build", "gui_launch", "gui_quit") else "6D",
                       "built on another guest and installed: no compiler on this machine")
    elif gui.get("gui_absent"):
        g["guiapp"] = ("6A", "no compiler installed: the app cannot be built on this machine")
    elif not app:
        g["guiapp"] = ("-", "not run")
    else:
        g["guiapp"] = ((3 if gui.get("sc_flags") else 1) if ok(app, "gui_build", "gui_launch", "gui_quit") else "6D",
                       f"build {gui.get('gui_build_s')} s" + (", qd defined" if "True" in app.get("gui_build", {})
                                                              .get("evidence", "") else ""))
    if not app:
        g["keyboard"] = ((1 if ok(r, "key") else "6D"), "KEY only (GUI tier not run)")
    else:
        g["keyboard"] = (1 if ok(app, "gui_typing", "gui_menu_key") and ok(r, "key") else "6D", "typing + Cmd-M")
    app_virtual = "virtual mouse" in str((app.get("gui_menu_pointer") or {}).get("evidence", ""))
    virtual = app_virtual or str(about.get("pointer") or "").startswith("virtual mouse")   # mac_pointer, 0.8d67+
    if not pointer and not virtual:
        g["menus"] = ("6A", "no host pointer path (Route B: see the rule)")
    elif not app and not about:
        g["menus"] = ("-", "not run")
    else:
        hits = [bool(about.get("opened") and about.get("closed")), ok(app, "gui_menu_pointer")]
        g["menus"] = (1 if all(hits) else 3 if any(hits) else "6D",
                      ("virtual mouse: " if virtual else "") + f"About {hits[0]}, Test>Ping {hits[1]}")
    if not app:
        g["mouse"] = ("-", "not run")
    elif not pointer and not app_virtual:                 # the app's pointer checks ran by the virtual mouse, or not
        g["mouse"] = (3 if ok(app, "gui_click_synthetic") else "6D", "synthetic click only")
    else:
        g["mouse"] = (1 if ok(app, "gui_click_synthetic", "gui_click_pointer", "gui_mouse_move") else "6D",
                      f"real pointer: {pointer or 'virtual mouse (mac_pointer)'}")

    g["clipboard"] = (1 if ok(r, "clipboard") else "6D", "")

    if not life:
        g["lifecycle"] = ("-", "not run")
    elif back is None:
        g["lifecycle"] = (5, "did not come back")
    else:
        lg = 1 if back <= 60 else 2 if back <= 180 else 3
        if life.get("how") == "shutdown":
            lg = max(lg, 2)
        g["lifecycle"] = (lg, f"{life.get('how')}, back in {back} s")

    if operator:
        g["unattended"] = (4, life.get("operator") or "boot dialog answered by the operator")
    elif not FACTS["watchdogs"].get(guest):
        g["unattended"] = (3, "no hang/dialog watch (hw row)")
    else:
        g["unattended"] = (1, "shepherd + watchdogs")

    n = m.get("nbp_entities") or 0
    afp = "AppleShare\t" in r.get("diskinfo", {}).get("evidence", "")
    g["appletalk"] = ((1, f"{n} NBP entities") if n > 0 else (3, "no NBP; AppleShare mounted over AFP/TCP")
                      if afp else ("6A", "no NBP, no AppleShare volume"))

    s5 = m.get("sc5_s")
    g["perf"] = ("n/a", "no compiler") if m.get("build68k_absent") else ("-", "not run") if s5 is None else (1 if s5 <= 8 else 2 if s5 <= 15 else 3 if s5 <= 30 else 4,
                                                      f"5x SC {s5} s" + (f", 5x MrC {m['mrc5_s']} s"
                                                                         if m.get("mrc5_s") else ""))
    return g


def matrix(dirpath, order):
    runs, lives, guis = load(dirpath)
    cols = [c for c in order if c in runs]
    return cols, {c: grade(c, runs[c], lives.get(c), guis.get(c)) for c in cols}


def markdown(cols, grades, pending=()):
    head = "| Competence | " + " | ".join(cols + list(pending)) + " |"
    sep = "|---|" + "---|" * (len(cols) + len(pending))
    rows = [head, sep]
    for key, label in ROWS:
        cells = [str(grades[c][key][0]) for c in cols] + ["pending" for _ in pending]
        rows.append(f"| {label} | " + " | ".join(cells) + " |")
    return "\n".join(rows)


def vega(cols, grades):
    vals = []
    for key, label in ROWS:
        for c in cols:
            v = grades[c][key][0]
            num = None if v in ("n/a", "-") else int(str(v)[0])
            vals.append({"row": label, "machine": c, "grade": num, "label": str(v)})
    return {
        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
        "data": {"values": vals},
        "width": 90 * len(cols), "height": 26 * len(ROWS),
        "encoding": {"x": {"field": "machine", "type": "nominal", "sort": cols, "axis": {"orient": "top", "title": None, "labelAngle": 0}},
                     "y": {"field": "row", "type": "nominal", "sort": [lbl for _, lbl in ROWS], "title": None,
                           "axis": {"labelLimit": 320}}},
        "layer": [
            {"mark": "rect", "encoding": {"color": {"field": "grade", "type": "quantitative",
                                                    "scale": {"domain": [1, 6], "range": ["#2e7d5b", "#f2f0e6", "#b23a3a"]},
                                                    "legend": {"title": "grade"}}}},
            {"mark": {"type": "text", "fontSize": 12}, "encoding": {"text": {"field": "label"}}},
        ],
    }


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dir", default=os.path.join(here, "..", "..", "..", "docs", "evidence", "testbed-2026-12"))
    ap.add_argument("--order", default="dev2019,mbp2013,claudia,odroid-c2,g4,g4-classic,duo,se30")
    ap.add_argument("--pending", default="")
    ap.add_argument("--vega")
    ap.add_argument("--notes", action="store_true", help="print each grade's measured basis")
    a = ap.parse_args()
    cols, grades = matrix(a.dir, a.order.split(","))
    print(markdown(cols, grades, [p for p in a.pending.split(",") if p]))
    if a.notes:
        for c in cols:
            print(f"\n{c}:")
            for key, label in ROWS:
                v, note = grades[c][key]
                print(f"  {label:38s} {str(v):4s} {note}")
    if a.vega:
        json.dump(vega(cols, grades), open(a.vega, "w"), indent=1)
