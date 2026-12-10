#!/usr/bin/env python3
"""Stop hook: keep an autonomous plan run going until its checklist is done (2026-12-10).

Reads .claude/plan_progress.md (local, gitignored). While it has an open `- [ ]` item and no
`BLOCKED:` line, a Stop by the session that owns the plan is refused and the next item is named.
CLAUDE.md, "Autonomous plan runs", holds the standing authorization this relies on.

Which session owns the plan: the `session:` line in the file. Without one, the first session whose
transcript mentions the plan's keyword (`keyword:` line, default "aete") claims it, so other
sessions in this project are never held.

Safety valves: a `BLOCKED: <reason>` line, `paused: yes`, or MAX_FORCED continuations per session.
stdlib only, /usr/bin/python3 (D-007).
"""
import json
import os
import pathlib
import re
import sys

MAX_FORCED = 40


def main():
    try:
        d = json.load(sys.stdin)
    except Exception:
        return 0
    root = pathlib.Path(os.environ.get("CLAUDE_PROJECT_DIR", "."))
    p = root / ".claude" / "plan_progress.md"
    if not p.exists():
        return 0
    text = p.read_text(encoding="utf-8")
    if re.search(r"^BLOCKED:", text, re.M) or re.search(r"^paused:\s*yes", text, re.M | re.I):
        return 0
    open_items = [l.strip() for l in text.splitlines() if l.strip().startswith("- [ ]")]
    if not open_items:
        return 0

    sid = d.get("session_id", "")
    m = re.search(r"^session:\s*(\S+)", text, re.M)
    if m:
        if m.group(1) != sid:
            return 0
    else:
        kw = (re.search(r"^keyword:\s*(.+)$", text, re.M) or [None, "aete"])[1].strip().lower()
        tp = d.get("transcript_path") or ""
        try:
            transcript = pathlib.Path(tp).read_text(encoding="utf-8", errors="ignore").lower()
        except Exception:
            return 0
        if kw not in transcript:
            return 0
        text = text.replace("\n", f"\nsession: {sid}\n", 1) if "\n" in text else text + f"\nsession: {sid}\n"
        p.write_text(text, encoding="utf-8")

    counter = root / ".claude" / f".plan_guard_{sid}"
    n = int(counter.read_text()) if counter.exists() else 0
    if n >= MAX_FORCED:
        return 0
    counter.write_text(str(n + 1))

    reason = (
        f"Plan not finished ({len(open_items)} open in .claude/plan_progress.md). "
        f"Next: {open_items[0]}\n"
        "Standing authorization (Pit, 2026-12-10, CLAUDE.md 'Autonomous plan runs'): commit, push, "
        "open the PR and merge it yourself once tests/run_all.sh and the PR's CI are green, then "
        "branch from the updated main for the next item. Do not ask. Tick the item in "
        "plan_progress.md when its PR is merged. Report progress with host/tools/notes.py note. "
        "Only if a decision is genuinely Pit's: write 'BLOCKED: <reason>' into plan_progress.md, "
        "notes.py ask the question, then stop."
    )
    print(json.dumps({"decision": "block", "reason": reason}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
