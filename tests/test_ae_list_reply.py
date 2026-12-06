"""A LIST reply of an Apple Event must come back as text, not as -1700 (0.8d68).

The generic AESEND path read the reply's direct object only as typeChar. The
Apple Event Manager coerces a one-item list of text to that text, but a list of
two or more fails with errAECoercionFail (-1700), so the bridge reported -1700
for a reply that Script Editor shows without trouble. Measured 2026-12-06 with
lesson 9's osax "window list" in SimpleText: {"Lesson 9", "untitled"} in Script
Editor, -1700 "AESend failed" over the bridge.

Since 0.8d68 a list is written in AppleScript's notation: {"Lesson 9", "untitled"}.
Like test_ae_handler_error.py these tests read the daemon source (68K C that
cannot run here); the live check is the window-list probe in that lesson.

Run: python3 tests/test_ae_list_reply.py   (or via pytest)
"""

import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
COMMAND_C = os.path.join(HERE, "..", "mac", "src", "command.c")


def source():
    with open(COMMAND_C, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def function_body(src, name):
    m = re.search(r"\n[^\n;]*\b" + name + r"\s*\([^;{]*\)\s*\{", src)
    assert m, name + " not found"
    depth, i = 0, m.end() - 1
    for j in range(i, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[i:j + 1]
    raise AssertionError("unbalanced " + name)


def test_list_reader_exists_and_only_takes_lists():
    body = function_body(source(), "ReplyListToHandle")
    assert "typeAEList" in body
    assert "AEGetNthPtr" in body
    assert "AECountItems" in body


def test_list_reader_respects_the_response_cap():
    body = function_body(source(), "ReplyListToHandle")
    assert "MAX_DYNAMIC_RESPONSE" in body
    assert "*capped = true" in body


def test_generic_send_tries_text_first_then_list_then_coercion():
    src = source()
    t = src.find("if (ReplyTextToTemp(&reply, outH, outLen, capped))", src.find("ReplyListToHandle(const"))
    l = src.find("if (ReplyListToHandle(&reply, outH, outLen, capped))")
    c = src.find("AEGetParamDesc(&reply, keyDirectObject, typeChar, &dataDesc)", l)
    assert 0 < t < l < c, "order must be: plain text, list, typeChar coercion"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
