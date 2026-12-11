"""AEDESC (daemon 0.8d69): Apple Event parameters as descriptor trees.

AESEND sends one TEXT direct object, so the object model was out of reach:
`get text of window 2` sends an object specifier (a nested 'obj ' record) and
`make` a class plus a record (lesson 11, 2026-12-08; THINK C's KAHL/MAKE wants a
required 'obj '). host/aedesc.py parses AEBuild-like text into a small binary
tree that the daemon rebuilds with AECreateDesc/AECreateList/AEPutKeyDesc/
AECoerceDesc (mac/src/command.c, AedDecode), and the reply's direct parameter
comes back in the same tree (AedEncode).

The C side cannot run here; its tests read the source, the live check is lesson
12 (an agent drives SplashDemo's windows). The Python side runs.

Run: python3 tests/test_aedesc.py   (or via pytest)
"""
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "host"))
import aedesc  # noqa: E402

COMMAND_C = open(os.path.join(HERE, "..", "mac", "src", "command.c"),
                 encoding="utf-8", errors="replace").read()
MAIN_C = open(os.path.join(HERE, "..", "mac", "src", "main.c"),
              encoding="utf-8", errors="replace").read()
HOST_SRC = open(os.path.join(HERE, "..", "host", "host_server.py"), encoding="utf-8").read()

TEXT_OF_NOTES = ("'----':obj{want:type(prop), form:prop, seld:type(ctxt), "
                 "from:obj{want:type(cwin), form:name, seld:\"Notes\", from:null()}}")


def roundtrip(text):
    """parse -> wire -> decode -> print, one parameter."""
    (key, node), = aedesc.parse("'----':" + text)
    wire = aedesc.encode_params([(key, node)])
    assert struct.unpack(">I", wire[:4])[0] == 1 and wire[4:8] == b"----"
    return aedesc.to_text(aedesc.decode(wire[8:]))


# --- the notation ---------------------------------------------------------------
def test_an_object_specifier_survives_the_round_trip():
    (key, node), = aedesc.parse(TEXT_OF_NOTES)
    assert key == b"----" and node[0] == "R" and node[1] == b"obj "
    assert roundtrip(TEXT_OF_NOTES.split(":", 1)[1]) == TEXT_OF_NOTES.split(":", 1)[1]


def test_scalars():
    assert roundtrip('"Hello \\"you\\""') == '"Hello \\"you\\""'
    assert roundtrip("-1") == "-1"
    assert roundtrip("true") == "true" and roundtrip("false") == "false"
    assert roundtrip("null()") == "null()"
    assert roundtrip("type(cwin)") == "type(cwin)"


def test_a_bare_code_is_an_enumeration_as_in_aebuild():
    (_, n), = aedesc.parse("form:name")
    assert n == ("D", b"enum", b"name")


def test_short_codes_are_space_padded():
    (_, n), = aedesc.parse("kocl:type(obj)")
    assert n == ("D", b"type", b"obj ")
    (k, _), = aedesc.parse("x:1")
    assert k == b"x   "


def test_a_code_is_one_to_four_macroman_characters():
    assert aedesc._code("obj") == b"obj " and aedesc._code("ƒ") == b"\xc4   "
    for bad in ("", "cwins"):
        try:
            aedesc._code(bad)
        except aedesc.ParseError:
            pass
        else:
            raise AssertionError(f"accepted {bad!r}")


def test_quoted_codes_carry_punctuation():
    (_, n), = aedesc.parse("p:type('c@#!')")
    assert n == ("D", b"type", b"c@#!")


def test_a_typed_value_with_non_code_content_is_a_coercion():
    (_, n), = aedesc.parse("data:qdrt([100, 300, 500, 400])")
    assert n[0] == "C" and n[1] == b"qdrt" and n[2][0] == "L"


def test_raw_bytes():
    (_, n), = aedesc.parse("x:qdrt(«0001000200030004»)")
    assert n == ("D", b"qdrt", bytes.fromhex("0001000200030004"))
    (_, m), = aedesc.parse("x:qdrt($0001000200030004$)")
    assert m == n


def test_make_parameters():
    p = aedesc.parse('kocl:type(cwin), prdt:{pnam:"Notes", ctxt:"Hi"}')
    assert [k for k, _ in p] == [b"kocl", b"prdt"]
    assert p[1][1] == ("R", b"reco", [(b"pnam", ("D", b"TEXT", b"Notes")),
                                       (b"ctxt", ("D", b"TEXT", b"Hi"))])


def test_text_is_macroman():
    (_, n), = aedesc.parse('x:"Grüße ƒ"')
    assert n[2] == "Grüße ƒ".encode("mac_roman")


def test_errors_say_where():
    for bad in ('x:"open', "x:type(toolong)", "x:{a:1", "x:1 y:2", 'x:"日本"', "x:«0g»"):
        try:
            aedesc.parse(bad)
        except aedesc.ParseError as e:
            assert str(e)
        else:
            raise AssertionError(f"accepted {bad!r}")


def test_empty_parameters_are_none():
    assert aedesc.parse("") == [] and aedesc.encode_params([]) == b"\0\0\0\0"


def test_reply_value_is_plain_json():
    rect = ("D", b"qdrt", struct.pack(">hhhh", 84, 60, 184, 460))
    v = aedesc.to_value(("L", [("D", b"long", struct.pack(">i", 2)), ("D", b"TEXT", b"Notes"), rect]))
    assert v == [2, "Notes", {"_type": "qdrt", "top": 84, "left": 60, "bottom": 184, "right": 460}]
    (_, spec), = aedesc.parse(TEXT_OF_NOTES)
    o = aedesc.to_value(spec)
    assert o["_type"] == "obj " and o["from"]["seld"] == "Notes"


def test_a_cut_reply_is_an_error_not_a_value():
    wire = aedesc.encode_params(aedesc.parse(TEXT_OF_NOTES))[8:]
    try:
        aedesc.decode(wire[:-3])
    except ValueError:
        pass
    else:
        raise AssertionError("a short tree decoded")


def test_helpers_build_the_same_specifier():
    t = aedesc.prop("ctxt", aedesc.obj("cwin", "name", '"Notes"'))
    assert aedesc.parse("'----':" + t) == aedesc.parse(TEXT_OF_NOTES)


# --- the daemon reads what the host writes --------------------------------------
def test_daemon_decoder_knows_every_tag_the_host_writes():
    m = re.search(r"static OSErr AedDecode\(.*?\n}\n", COMMAND_C, re.S)
    assert m, "AedDecode missing"
    body = m.group(0)
    for tag in "DLRC":
        assert f"tag == '{tag}'" in body, tag
    assert "AEPutKeyDesc" in body and "AECoerceDesc" in body and "AED_MAX_DEPTH" in body


def test_daemon_encoder_writes_only_what_the_host_decodes():
    m = re.search(r"static void AedEncode\(.*?\n}\n", COMMAND_C, re.S)
    body = m.group(0)
    assert re.findall(r"tag = '(.)'", body) and set(re.findall(r"tag = '(.)'", body)) <= set("DLR")


def test_a_malformed_tree_is_never_sent():
    m = re.search(r"static OSErr SendDescAE\(.*?\n}\n", COMMAND_C, re.S)
    body = m.group(0)
    assert body.index("*badTree = true") < body.index("AESend(")


def test_daemon_dispatches_aedesc_with_the_aesend_header():
    assert "strncmp(request, PROTO_AEDESC" in MAIN_C
    assert "ExecuteDescEvent(" in MAIN_C


def test_the_console_names_the_event_instead_of_its_hex():
    """0.8d70: "AEDESC:53706c44:636f7265:67657464:145:1200" told a viewer of the
    console nothing (lesson 12's videos); it reads "AEDESC SplD core/getd 145 B"."""
    m = re.search(r"static void NameAEHeader\(.*?\n}\n", MAIN_C, re.S)
    assert m, "NameAEHeader missing"
    body = m.group(0)
    assert "sprintf" not in body                      # the daemon is sprintf-free
    assert "return;" in body                          # an unparsable header stays as it was
    echo = MAIN_C[MAIN_C.index("--- Verbose visibility: one choke point"):]
    echo = echo[:echo.index("AddLogLine(vt, 2)")]
    assert "NameAEHeader(vt)" in echo and "PROTO_AEDESC" in echo


def test_host_routes_aedesc_before_the_mpw_fall_through():
    fall = HOST_SRC.index('log(f"cmd: {redact_secrets(cmd)')
    assert HOST_SRC.index('cmd.startswith("AEDESC:")') < fall


def test_mcp_reports_an_old_daemon_instead_of_an_empty_success():
    sys.path.insert(0, os.path.join(HERE, ".."))
    from mcp import tools
    r = tools._decode_tree_reply("### MPW Shell - Command AEDESC not found", "", 0)
    assert r["success"] is False and "0.8d69" in r["error"]
    hexed = aedesc.encode_params(aedesc.parse('x:"Memo"'))[8:].hex().upper()
    assert tools._decode_tree_reply(hexed, "", 0)["reply_value"] == "Memo"



def test_a_file_by_its_path_is_an_F_node_the_guest_resolves():
    # 0.8d77: System 7.6.1 has no TEXT -> alias coercion (-1700), so the daemon makes the FSSpec/alias itself
    pairs = aedesc.parse('Cmpo:file("MeinMac:TD Original"), Cmpc:alias("MeinMac:Ordner:Kopie")')
    assert pairs[0] == (b"Cmpo", ("F", b"fss ", b"MeinMac:TD Original"))
    assert pairs[1] == (b"Cmpc", ("F", b"alis", b"MeinMac:Ordner:Kopie"))
    wire = aedesc.encode_params(pairs)
    assert wire[8:17] == b"Ffss " + struct.pack(">I", 19) and b"MeinMac:TD Original" in wire
    # the reader the tests share understands the node too
    assert aedesc.decode(wire[8:8 + 9 + 19]) == ("F", b"fss ", b"MeinMac:TD Original")


def test_a_file_path_must_be_full_and_macroman():
    for bad in ('x:file(":relativ")', 'x:file("ohne Doppelpunkt")', 'x:file(MeinMac)', 'x:alias("Vol:中")'):
        try:
            aedesc.parse(bad)
        except aedesc.ParseError:
            continue
        raise AssertionError(f"accepted {bad}")


# --- the reply's other parameters (daemon 0.8d84) ----------------------------------
# THINK Project Manager answers KAHL/MAKE in 'CMPD' and 'CERR', not in '----'
# (ABCore AE hook, 2026-12-11). The record below is the live one for
# "ok = nothere + 1;" on line 6 of main.c.

def _think_record(line, name, msg):
    b = struct.pack(">hhhl", 1, line, -1, 480764)
    b += bytes([len(name)]) + name + bytes(63 - len(name))
    b += bytes([len(msg)]) + msg + bytes(255 - len(msg))
    assert len(b) == 330
    return b


def _D(t, data):
    return b"D" + t + struct.pack(">I", len(data)) + data


def _tools():
    sys.path.insert(0, os.path.join(HERE, ".."))
    from mcp import tools
    return tools


def test_reply_params_follow_an_absent_direct_parameter():
    rec = _think_record(6, b"main.c", b"\xd4nothere\xd5 has not been declared")
    wire = (b"P" + struct.pack(">I", 2)
            + b"CMPD" + _D(b"bool", b"\x00")
            + b"CERR" + b"L" + struct.pack(">I", 1) + _D(b"TEXT", rec))
    direct, params = aedesc.decode_reply(wire)
    assert direct is None
    assert [k for k, _ in params] == [b"CMPD", b"CERR"]
    tools = _tools()
    r = tools._decode_tree_reply(wire.hex(), "", 0, "KAHL")
    assert r["compiled"] is False and r["reply_value"] is None
    assert r["reply_params"]["CERR"] == [{"file": "main.c", "line": 6,
                                          "message": "\u2018nothere\u2019 has not been declared",
                                          "kind": 1, "vRefNum": -1, "dirID": 480764}]


def test_reply_params_after_a_direct_parameter_keep_the_old_answer():
    wire = _D(b"TEXT", b"Memo") + b"P" + struct.pack(">I", 1) + b"xtra" + _D(b"long", b"\x00\x00\x00\x07")
    r = _tools()._decode_tree_reply(wire.hex(), "", 0, "ttxt")
    assert r["reply_value"] == "Memo"
    assert r["reply_params"] == {"xtra": 7}


def test_an_old_style_reply_has_no_params_field():
    r = _tools()._decode_tree_reply(_D(b"TEXT", b"Memo").hex(), "", 0)
    assert r["reply_value"] == "Memo" and "reply_params" not in r


def test_a_think_record_of_another_size_is_not_guessed_at():
    node = ("L", [("D", b"TEXT", b"short")])
    assert _tools().kahl_compile_errors(node) == [{"raw": "short"}]


def test_garbage_after_the_tree_is_still_refused():
    try:
        aedesc.decode_reply(_D(b"TEXT", b"Memo") + b"Z")
    except ValueError:
        return
    raise AssertionError("trailing garbage accepted")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"FAIL {t.__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
