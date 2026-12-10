"""Declared vs observed (legacy PoC P5, docs/LEGACY_POC.md): what a program's files say it does, joined with what
ABCore recorded it doing.

Pure functions: `analysis` is app_analyzer.analyze()'s result (SIZE, aete, aedt, MENU), `entries` are decoded trace
entries (core_records.decode_entry) of ONE program, already filtered by its A5. The Apple Event side needs ABCore
layout 4 with the AE Manager hook (Pack8 entries carry the event; D-038).
"""

REQUIRED = ("aevt/oapp", "aevt/odoc", "aevt/pdoc", "aevt/quit")


def observed(entries):
    """trace entries -> what the program did: events installed/removed/received/created, resources, windows"""
    out = {"installed": [], "removed": [], "received": [], "created": [], "sent": 0,
           "menus_loaded": [], "dialogs_loaded": [], "alerts_loaded": [], "code_loaded": [],
           "windows_opened": 0, "windows_closed": 0, "menu_selections": 0, "quit": False}
    handlers = {}
    for e in entries:
        call, ev = e.get("call"), e.get("event")
        what = e.get("what")
        if what == "installed" and ev:
            if ev not in out["installed"]:
                out["installed"].append(ev)
            handlers[ev] = e.get("args", [None])[0]
        elif what == "removed" and ev:
            out["removed"].append(ev)
        elif what == "received" and ev:
            out["received"].append(ev)
        elif what == "created" and ev:
            out["created"].append(ev)
        elif call == "AESend":
            out["sent"] += 1
        elif call == "GetResource":
            kind, _, rid = (e.get("detail") or "").partition(" ")
            key = {"MENU": "menus_loaded", "DLOG": "dialogs_loaded", "ALRT": "alerts_loaded",
                   "CODE": "code_loaded"}.get(kind)
            if key and rid.lstrip("-").isdigit() and int(rid) not in out[key]:
                out[key].append(int(rid))
        elif call in ("NewWindow", "NewCWindow", "GetNewDialog"):
            out["windows_opened"] += 1
        elif call == "DisposeWindow":
            out["windows_closed"] += 1
        elif call == "MenuSelect":
            out["menu_selections"] += 1
        elif call == "ExitToShell":
            out["quit"] = True
    out["handlers"] = handlers
    return out


def may_hold_own(gaps, first_own_seq):
    """True when a run of lost trace entries may hold the program's own calls.

    gaps: (seq before, seq after) pairs around overwritten entries; first_own_seq: the program's first entry that was
    read. A gap ending at or after it may be the program's (FileMaker 3's aevt/oapp install, dev2019 2026-12-10); one
    ending before it lies in other processes' traffic before the program ran."""
    return first_own_seq is not None and any(after >= first_own_seq for _, after in gaps)


def diff(analysis, entries, incomplete=False):
    """-> the comparison: each Apple Event in one bucket, plus the resource side, plus findings in words.

    incomplete: trace entries that may be this program's own were lost. Absence is then not evidence: what was not
    seen goes to 'not_seen_entries_lost' instead of 'required_missing' / 'declared_never_installed'."""
    obs = observed(entries)
    declared = set((analysis.get("dictionary") or {}).get("declared_events") or ())
    aedt = {a["code"] for a in analysis.get("aedt") or ()}
    claims = declared | aedt
    # Ever installed, not "still installed": FileMaker 3 installs aevt/oapp, handles the launch's oapp with it and
    # removes it (dev2019, 2026-12-10); subtracting the removal reported a handler it had as missing.
    installed = set(obs["installed"])
    wild = sorted(e for e in installed if "****" in e)
    covered = {c for c in claims | set(REQUIRED) if c not in installed and any(_matches(w, c) for w in wild)}
    exact = installed - set(wild)
    ev = {
        "declared_and_installed": sorted(claims & exact),
        "declared_never_installed": sorted(claims - exact - set(REQUIRED) - covered) if installed else [],
        "installed_undeclared": sorted(exact - claims - set(REQUIRED)),
        "required_installed": [r for r in REQUIRED if r in exact],
        "required_missing": [r for r in REQUIRED if r not in exact and r not in covered] if installed else [],
        "covered_by_wildcard": sorted(covered),
        "received": obs["received"], "created": obs["created"], "sent": obs["sent"],
        "wildcard_handlers": wild,
        "removed_after_install": sorted(set(obs["removed"]) & installed),
    }
    if incomplete:
        ev["not_seen_entries_lost"] = sorted(set(ev["required_missing"]) | set(ev["declared_never_installed"]))
        ev["required_missing"], ev["declared_never_installed"] = [], []
    file_menus = {m["id"] for m in analysis.get("menus") or () if isinstance(m.get("id"), int)}
    res = {
        "menus_loaded": obs["menus_loaded"],
        "menus_in_file_not_loaded": sorted(file_menus - set(obs["menus_loaded"])),
        "dialogs_loaded": obs["dialogs_loaded"], "alerts_loaded": obs["alerts_loaded"],
        "code_segments_loaded": obs["code_loaded"],
        "windows_opened": obs["windows_opened"], "windows_closed": obs["windows_closed"],
        "menu_selections": obs["menu_selections"], "quit": obs["quit"],
    }
    return {"events": ev, "resources": res, "findings": findings(analysis, ev, res, bool(entries))}


def _matches(wild, code):
    """'****/****' or 'core/****' covers 'core/getd'"""
    wc, _, wi = wild.partition("/")
    c, _, i = code.partition("/")
    return wc in ("****", c) and wi in ("****", i)


def findings(analysis, ev, res, any_entries):
    hle = analysis.get("apple_events")
    out = []
    if not any_entries:
        return ["nothing recorded for this program: it did not run while observed, or the recorder was not armed"]
    inst = ev["required_installed"] + ev["declared_and_installed"] + ev["installed_undeclared"]
    if not inst and not ev["wildcard_handlers"]:
        out.append("installed no Apple Event handler while observed" +
                   (" although SIZE says it is high-level-event aware" if hle else ""))
    elif ev["installed_undeclared"]:
        out.append("handles %d event(s) it declares nowhere: %s" % (len(ev["installed_undeclared"]),
                                                                     ", ".join(ev["installed_undeclared"])))
    if ev["required_installed"] and not ev["declared_and_installed"] and not ev["installed_undeclared"]:
        out.append("handles the required events only (%s) and nothing more" % ", ".join(ev["required_installed"]))
    if ev["declared_never_installed"]:
        out.append("declares %d event(s) it never installed a handler for while observed: %s (a handler may be "
                   "installed later, on first use)" % (len(ev["declared_never_installed"]),
                                                        ", ".join(ev["declared_never_installed"])))
    if ev.get("removed_after_install"):
        out.append("removes its handler(s) again after installing them: %s - events of that kind reach it only "
                   "while the handler is in" % ", ".join(ev["removed_after_install"]))
    if ev.get("not_seen_entries_lost"):
        out.append("no install seen for %s - but trace entries were lost while it ran, so that is not evidence "
                   "they are missing: observe again" % ", ".join(ev["not_seen_entries_lost"]))
    if ev["wildcard_handlers"]:
        out.append("installs wildcard handler(s) %s: it takes events no table can list%s"
                   % (", ".join(ev["wildcard_handlers"]), "; they cover %s" % ", ".join(ev["covered_by_wildcard"])
                      if ev["covered_by_wildcard"] else ""))
    if hle is False and inst:
        out.append("installs handlers though its SIZE says it is not high-level-event aware: no event reaches them")
    if ev["sent"] or ev["created"]:
        out.append("sends Apple Events itself: %s" % (", ".join(ev["created"]) or "%d" % ev["sent"]))
    return out
