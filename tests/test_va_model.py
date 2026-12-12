"""va_model.py's offline parts: reply extraction, the contract, the repair feedback (the rule:
docs/evidence/va_wish_model_rule.md)."""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "mac", "legacy_poc", "va_abrg"))
import va_model as M
PASS = FAIL = 0
def check(name, ok, detail=""):
    global PASS, FAIL
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {detail}")); PASS += ok; FAIL += not ok

spec, why = M.extract('Here:\n```json\n{"a": "x}y", "b": {"c": 1}}\n```\ntrailing {')
check("extract: the ```json block, braces inside strings ignored", spec == {"a": "x}y", "b": {"c": 1}}, (spec, why))
spec, why = M.extract('no fence {"a": 1} and {"b": 2}')
check("extract: else the first balanced object", spec == {"a": 1}, (spec, why))
check("extract: no object -> a reason", M.extract("sorry")[0] is None and bool(M.extract("sorry")[1]))
check("extract: broken JSON -> a reason", M.extract('```json\n{"a": }\n```')[0] is None)

W = {"name": "Summe bis N", "wunsch": "w", "t1": "f06"}
TEST = [{"click": "field"}, {"type": "10"}, {"click": "ok"}, {"expect": "= 55"}]
good = {"name": "x", "panes": [{"id": "field", "kind": "edit", "text": "", "h": 20, "v": 20},
                               {"id": "ok", "kind": "button", "title": "OK", "h": 200, "v": 20},
                               {"id": "result", "kind": "static", "title": "-", "h": 20, "v": 60}],
        "handlers": {"ok": "fMain_result->SetTextString(\"\\p55\");"}, "test": [{"click": "ok"}]}
s, problems = M.prepare(good, W, TEST)
check("prepare: a contract-true spec is valid", problems == [], problems)
check("prepare: name and test are the harness's", s["name"] == "Summe bis N" and s["test"] == TEST)
bad = json.loads(json.dumps(good)); bad["panes"][2]["id"] = "out"
check("prepare: a missing contract pane is named", any("'result'" in p for p in M.prepare(bad, W, TEST)[1]))
check("feedback: validator problems listed", "- x" in M.feedback("invalid", problems=["x"]))
fb = M.feedback("compile", errors=[{"part": "handlers.ok", "message": "undefined identifier 'q'"}])
check("feedback: compile errors name the handler", "handlers.ok: undefined identifier 'q'" in fb, fb)
msgs = M.example_turns()
check("examples: three V3 specs, none a T1 wish", len(msgs) == 6 and all("Einmaleins" not in m["content"] for m in msgs))

# 2026-12-12, after model run 2: the prompt teaches the template's Pascal-string helpers, and its examples use them
check("prompt: names Cat, CatC and CatNum", all(f in M.SYSTEM for f in ("Cat(s, ", "CatC(s, ", "CatNum(s, ")))
check("prompt: no more 'build them by hand'", "build them by hand" not in M.SYSTEM)
check("examples: no string built with BlockMove", all("BlockMove" not in m["content"] for m in msgs if m["role"] == "assistant"))

print(f"\n{PASS} passed, {FAIL} failed"); sys.exit(1 if FAIL else 0)
