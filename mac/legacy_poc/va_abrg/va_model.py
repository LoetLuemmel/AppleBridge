#!/usr/bin/env python3
"""va_model.py: a model writes the layout spec, the VA route builds and checks it (the first model trial, 2026-12-12).

The rule is docs/evidence/va_wish_model_rule.md, dated before the first call; this file implements it and nothing
more. One draw per wish; after `invalid` or `compile` one repair round in the same conversation with the problems
(validator) or the compile errors mapped to their handler (va_code.map_errors); none after `fail`. The test is the
fixed one from specs/v4/<wish>.json and replaces whatever the model wrote.

    va_model.py OUTDIR [wish ...]      (wish keys from specs/v4/t1_wishes.json; default: all six)

Writes OUTDIR/prompt_system.txt and OUTDIR/<wish>.json (every round: request, reply, spec, verdict). Needs the
bridge (APPLEBRIDGE_CTRL_PORT, the guest) and the Xavier's Ollama. stdlib only."""
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import va_spec as S   # noqa: E402

OLLAMA = os.environ.get("VA_MODEL_OLLAMA", "http://192.168.3.75:11434")
MODEL = os.environ.get("VA_MODEL", "qwen14-s20b1")
OPTIONS = {"num_ctx": 8192, "num_predict": 3000, "temperature": 0.2, "use_mmap": False}   # the rule, as codegen sends them
KEEP_ALIVE = "24h"
SPECS = os.path.join(HERE, "specs")
V4 = os.path.join(SPECS, "v4")
CONTRACT_IDS = {"field": "edit", "ok": "button", "result": "static"}

SYSTEM = """You write a layout spec for a classic Macintosh program (System 7, THINK C++ with the THINK Class Library 2.0,
built with Symantec Visual Architect). You do not write a whole program: Visual Architect generates the window, the
event loop and one pointer per pane. You write a JSON object that describes ONE window of controls and the C++ bodies
that run when a control is clicked.

THE SPEC (one JSON object)
- "name": the application's name (1-31 letters, digits or spaces, starting with a letter).
- "panes": at most 12 controls, each {"id", "kind", "h", "v"} plus:
    kind "static" (a text label or a display): "title" = its initial text
    kind "edit"   (an input field):            "text"  = its initial text (may be "")
    kind "button":                             "title"
    kind "check"  (a check box), "radio":      "title"
  "id": a C identifier of letters and digits. "h", "v": the top-left corner in window coordinates; the window's
  content is 500 x 200 pixels, so h in 0..499 and v in 0..199. Optional "w" (width) and "height" (at least 8); a pane
  must end inside the window. One text line is about 16 pixels high: a static text that shows N lines needs a height
  of about 16*N + 4.
- "align": optional, [{"edge": "left"|"right"|"top"|"bottom", "panes": [two or more ids]}].
- "members": C++ declarations added to the window's class: member variables, and helper functions written out in
  full (inline in the class body).
- "init": C++ statements run once when the window exists.
- "handlers": {pane id: C++ statements}, run when that control is clicked. Only button, check and radio send a click.
- "test": [{"click": id}, {"type": text}, {"expect": text}] (it is replaced by the reviewer's own test).

HANDLER CODE
- A pane is reached through the pointer fMain_<id>, for example fMain_field, fMain_result.
- An edit text (CDialogText):   Str255 s; fMain_field->GetTextString(s);          (a Pascal string: s[0] = length)
- A static text or edit text:   fMain_result->SetTextString(s);                   (s a Pascal string, Str255)
                                fMain_result->SetTextString("\\pDone");           (a Pascal string literal: "\\p...")
- A check box (CCheckBox):      if (fMain_loud->IsChecked()) ...
- Toolbox calls you may use:    NumToString(long n, Str255 s); StringToNum(Str255 s, long *n);  (both return nothing)
                                BlockMove(src, dst, byteCount); ParamText(...) + NoteAlert(128, NULL) (alert 128 shows ^0 only)
- A line break inside a static text is the character '\\r'.
- Pascal strings (s[0] is the length, s[1..s[0]] the characters, at most 255): build every text with the three
  helpers the window already has, never by hand:
      s[0] = 0;              empty s
      Cat(s, "\\pText");     append a Pascal string (a literal or another Str255)
      CatC(s, '!');          append one character
      CatNum(s, n);          append the long n in decimal
  Example: Str255 s; s[0] = 0; Cat(s, "\\pSum = "); CatNum(s, sum); fMain_result->SetTextString(s);
  Never BlockMove a "\\p..." literal, never write '\\0' into a Pascal string, never call NumToString into the middle
  of a string. There is no sprintf into a Pascal string; C library string functions work on C strings only.
- Plain C89 inside the bodies: declare variables at the top of a block. No floating point output functions; use
  long integer arithmetic (for example hundredths) and format the digits yourself.
- Never: endless loops, Button(), WaitNextEvent, GetNextEvent, ExitToShell. The handler must return quickly.

ANSWER with one ```json block holding the spec, and nothing else."""

CONTRACT = """The window MUST contain these three panes, with exactly these ids, because the reviewer's test drives the
program through them:
- "field": kind "edit", where the user types the input;
- "ok": kind "button" with the title "OK"; clicking it computes and shows the result (it replaces pressing Return),
  and then empties the input field;
- "result": kind "static", which shows the result text.
You may add further panes (for example a label). The shown text must follow the window content described in the
wish exactly (the same words, symbols and spacing)."""


def example_turns():
    """The three V3 examples as user/assistant turns (none of them is a T1 wish)."""
    turns = []
    for name in ("greeter", "counter", "options"):
        with open(os.path.join(SPECS, name + ".json"), encoding="utf-8") as f:
            spec = json.load(f)
        wish = spec.get("wish", name)
        turns.append({"role": "user", "content": f"Wish: {wish}"})
        turns.append({"role": "assistant", "content": "```json\n" + json.dumps(spec, indent=2, ensure_ascii=False) + "\n```"})
    return turns


def wish_message(w):
    return (f"Wish: {w['wunsch']}\nWindow content: {w['window_content']}\nInteraction: {w['interaction']}\n\n{CONTRACT}")


def chat(messages):
    body = {"model": MODEL, "messages": messages, "stream": False, "keep_alive": KEEP_ALIVE, "options": OPTIONS}
    req = urllib.request.Request(OLLAMA + "/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=1800) as r:
        d = json.load(r)
    return d["message"]["content"], {"seconds": round(time.time() - t0, 1), "prompt_tokens": d.get("prompt_eval_count"),
                                      "reply_tokens": d.get("eval_count")}


def extract(reply):
    """-> (spec, None) or (None, why): the first ```json block, else the first balanced {...} (the rule)."""
    text = reply
    i = reply.find("```json")
    if i >= 0:
        j = reply.find("```", i + 7)
        text = reply[i + 7: j if j > 0 else len(reply)]
    start = text.find("{")
    if start < 0:
        return None, "no JSON object in the reply"
    depth, instr, esc = 0, False, False
    for k in range(start, len(text)):
        c = text[k]
        if instr:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                instr = False
        elif c == '"':
            instr = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start:k + 1]), None
                except ValueError as e:
                    return None, f"the JSON does not parse: {e}"
    return None, "the JSON object is not closed"


def prepare(spec, w, test):
    """The model's spec -> (spec to build, problems). Name and test are the harness's; the contract is checked."""
    if not isinstance(spec, dict):
        return spec, ["the spec is not an object"]
    spec = dict(spec)
    spec["name"] = w["name"]
    spec["wish"] = w["wunsch"]
    spec["test"] = test
    problems = []
    kinds = {p.get("id"): p.get("kind") for p in spec.get("panes", []) or [] if isinstance(p, dict)}
    for pid, kind in CONTRACT_IDS.items():
        if kinds.get(pid) != kind:
            problems.append(f"panes: the contract needs a {kind} with the id {pid!r}")
    return spec, problems + S.validate(spec)


def feedback(verdict, problems=None, errors=None):
    if verdict == "invalid":
        lines = "\n".join("- " + p for p in problems)
        return f"The spec was refused by the validator:\n{lines}\nWrite the corrected spec, one ```json block."
    lines = "\n".join(f"- {e.get('part') or 'outside the spec'}: {e.get('message')}" for e in errors)
    return f"The C++ did not compile. THINK C++ reported:\n{lines}\nWrite the corrected spec, one ```json block."


def one_wish(key, w, outdir, run):
    with open(os.path.join(V4, key + ".json"), encoding="utf-8") as f:
        test = json.load(f)["test"]
    messages = [{"role": "system", "content": SYSTEM}] + example_turns() + [{"role": "user", "content": wish_message(w)}]
    rec = {"wish": key, "t1": w["t1"], "model": MODEL, "options": OPTIONS, "rounds": []}
    for rnd in (1, 2):
        reply, meta = chat(messages)
        r = {"round": rnd, "model_call": meta, "reply": reply}
        spec, why = extract(reply)
        if spec is None:
            r.update(verdict="invalid", problems=[why])
        else:
            spec, problems = prepare(spec, w, test)
            r["spec"] = spec
            if problems:
                r.update(verdict="invalid", problems=problems)
            else:
                res = run(spec)
                if res.get("verdict") == "error":                 # the rule: repeat an error once, same output
                    r["first_error"] = res.get("error")
                    res = run(spec)
                r["result"] = res
                r["verdict"] = res.get("verdict")
        rec["rounds"].append(r)
        with open(os.path.join(outdir, key + ".json"), "w", encoding="utf-8") as f:
            json.dump(rec, f, indent=1, ensure_ascii=False)
        print(f"{key} round {rnd}: {r['verdict']}  ({meta['seconds']} s model)", flush=True)
        if r["verdict"] not in ("invalid", "compile") or rnd == 2:
            break
        # compile errors come back already mapped to their part of the spec (va_layout.Project.compile)
        errors = ((r.get("result") or {}).get("build") or {}).get("errors") or [] if r["verdict"] == "compile" else None
        messages = messages + [{"role": "assistant", "content": reply},
                               {"role": "user", "content": feedback(r["verdict"], r.get("problems"), errors)}]
    rec["final"] = rec["rounds"][-1]["verdict"]
    with open(os.path.join(outdir, key + ".json"), "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1, ensure_ascii=False)
    return rec


def main(argv):
    if not argv:
        print(__doc__, file=sys.stderr)
        return 2
    outdir = argv[0]
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(V4, "t1_wishes.json"), encoding="utf-8") as f:
        wishes = json.load(f)
    keys = argv[1:] or list(wishes)
    with open(os.path.join(outdir, "prompt_system.txt"), "w", encoding="utf-8") as f:
        f.write(SYSTEM + "\n\n--- examples: specs/greeter.json, counter.json, options.json ---\n\n--- contract ---\n" + CONTRACT + "\n")
    import va_wish as W
    shots = os.path.join(outdir, "shots")
    run = lambda spec: W.run(spec, shots=shots)                   # noqa: E731
    for key in keys:
        one_wish(key, wishes[key], outdir, run)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
