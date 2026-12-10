"""host/osax_gen.py - a Scripting Addition from a specification (aete phase 7, 2026-12-10).

Each pin is a mistake lesson 10 made by hand (Mac68k_Lessons, 2026-12-06) or one this generator met:
  - main is the FIRST function in the file (the Apple Event Manager enters at byte 0; MPW kept a helper
    there and said nothing);
  - the 'aete' and the code read the same parameters, with 16 flags per group as the guest's
    AEUserTermTypes.r (AppleScript 1.3) wants;
  - a linker warning is not an error ("MacRuntime.o was not needed" failed the first Word Count check);
  - the generated C passes the C89 lint, with any body that does.
Live on dev2019: Screen Info -> "1024 x 768, 8 bits", Word Count -> 5, unknown parameter -1715,
missing text -1701.

Run: python3 tests/test_osax_gen.py
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "host")]
import c89_lint  # noqa: E402
import osax_gen as O  # noqa: E402

SPEC = {"name": "Word Count", "command": "count words in", "class": "ABos", "id": "wcnt",
        "direct": {"type": "TEXT", "desc": "the text", "optional": False},
        "named": [{"name": "with depth", "keyword": "dpth", "type": "bool"},
                  {"name": "limit", "keyword": "limt", "type": "long", "optional": False}],
        "result": {"type": "long", "desc": "how many words"},
        "body": "    long n = 0;\n\n    n = in->direct[0];\n    out->value = n;\n    return noErr;"}


def refused(spec, word):
    try:
        O.generate(spec)
    except ValueError as e:
        assert word in str(e), (word, str(e))
        return
    raise AssertionError(f"accepted: {spec}")


def test_main_is_the_first_function_defined():
    c = O.generate(SPEC)["c"]
    defs = [m.start() for m in re.finditer(r"^(?:static |pascal )\w[\w ]*\*?\w+\([^;]*\)\s*$", c, re.M)]
    assert defs and c[defs[0]:].startswith("pascal OSErr main("), c[defs[0]:defs[0] + 60]


def test_each_parameter_is_read_with_its_type_and_optional_ones_may_be_missing():
    c = O.generate(SPEC)["c"]
    assert "AEGetParamPtr(ev, keyDirectObject, typeChar, &type, in->direct + 1, 255, &size)" in c
    assert "AEGetParamPtr(ev, 'dpth', typeBoolean, &type, &in->with_depth" in c
    assert "AEGetParamPtr(ev, 'limt', typeLongInteger, &type, &in->limit" in c
    blocks = c.split("AEGetParamPtr(ev, ")[1:]
    by_key = {b.split(",")[0]: b for b in blocks}
    assert "errAEDescNotFound" in by_key["'dpth'"].split("return err")[0]     # optional
    assert "errAEDescNotFound" not in by_key["'limt'"].split("return err")[0]  # required
    assert "typeLongInteger, &out->value" in c and "keyErrorString" in c and "keyMissedKeywordAttr" in c


def test_the_aete_declares_what_the_code_reads_with_sixteen_flags_a_group():
    r = O.generate(SPEC)["r"]
    assert "'ABos', 'wcnt'" in r and "'long', \"how many words\"" in r and "'TEXT', \"the text\"" in r
    assert "\"with depth\", 'dpth', 'bool'" in r and "\"limit\", 'limt', 'long'" in r
    for line in r.splitlines():
        if re.search(r"\b(reserved|optional|required)\b", line) and "," in line and "'" not in line:
            assert len([x for x in line.strip().rstrip(",").split(",") if x.strip()]) == 16, line
    assert "directParamRequired" in r and "replyRequired" in r


def test_the_build_names_the_resource_after_class_and_id():
    steps = dict(O.build_steps(SPEC))
    assert "-rt osax=0 -sg AEVTABoswcnt -ra AEVTABoswcnt=resSysHeap,resLocked" in steps["link"]
    assert steps["compile"].startswith("SC -b ") and "≥ sc.err" in steps["compile"]
    assert "-c 'ABos'" in steps["link"] and '"{LIBS}Libraries:MacRuntime.o"' in steps["link"]


def test_a_bad_specification_is_refused_before_anything_is_written():
    refused(dict(SPEC, **{"class": "AB"}), "class")
    refused(dict(SPEC, name="A" * 32), "31")
    refused(dict(SPEC, result={"type": "PICT"}), "type")
    refused(dict(SPEC, named=[{"name": "a b", "keyword": "abcd"}, {"name": "a-b", "keyword": "abce"}]), "C field")
    refused({k: v for k, v in SPEC.items() if k != "body"}, "body")


C99_BODY = "    out->value = 0;\n    for (int i = 0; i < 3; i++)\n        out->value++;\n    return noErr;"


def test_generated_code_passes_the_c89_lint():
    assert c89_lint.check(O.generate(SPEC)["c"]) == []
    found = c89_lint.check(O.generate(dict(SPEC, body=C99_BODY))["c"])
    assert found and found[0]["rule"] == "decl_in_for"           # the lint still sees the caller's part


def test_entry_check_and_log_findings():
    assert O.entry_ok(b"\x4e\x56\xfd\xfc") and not O.entry_ok(b"\x48\xe7") and not O.entry_ok(b"")
    log = ("### Link: Warning: File was not needed for link: (Error 52) MacRuntime.o\n"
           "### SC C Compiler Error 2: Undefined identifier 'x'\n")
    errors, warnings = O.log_findings(log)
    assert len(errors) == 1 and "Undefined" in errors[0] and len(warnings) == 1 and "not needed" in warnings[0]


def test_the_tool_refuses_a_bad_spec_without_a_guest_and_does_not_block_on_the_lint():
    from mcp import tools as T

    class Off:
        def is_connected(self):
            return False
    keep = T.get_connection
    T.get_connection = lambda: (_ for _ in ()).throw(AssertionError("must not reach the guest"))
    try:
        assert T.mac_osax_build({"name": "x"})["stage"] == "specification"
        # c89_lint reports, it does not block (its own docstring): a C99 body goes on to the compiler
        T.get_connection = lambda: Off()
        assert T.mac_osax_build(dict(SPEC, body=C99_BODY))["error"] == "Mac not connected"
    finally:
        T.get_connection = keep


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except (AssertionError, ValueError, KeyError) as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e!r}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
