"""service_bus.py - historic Mac programs as modern services (the core of service_gateway.py, a PoC: D-040).

A service is a CONTRACT, not a program. `document.convert` takes a word-processing file from the 1980s or 1990s
(MacWrite, Word 4-6, WordPerfect, WriteNow, AppleWorks, ClarisWorks ...) and gives back RTF or Word;
`vector.render` takes a scene and gives back PNG, PDF, JPEG or TIFF; `orders.query` / `orders.place` read and
book orders in a business application of 1992 (Microsoft's FoxPro 2.5 Foundation sample, its own DBF tables). The
caller never learns that ClarisWorks 4.0 with DataViz MacLinkPlus, Ghostscript 8.12 or FoxPro did the work on an
emulated 68030, or that it got there by Apple Event. The adapters below are the only place that knows; swapping a program swaps its adapter, not the contract.

Layers, each testable without a guest:
  scene_to_eps / check_eps / check_document   input -> what the program needs (deterministic, validated)
  SERVICES / catalog() / openapi()            the contracts, and the OpenAPI document generated from them
  check_orders / parse_foxpro                 an order request -> svc.prg's request; its answer -> JSON
  ClarisAdapter, GhostscriptAdapter,
  FoxProAdapter                               one job on the guest, by Apple Event, files by WRITEFILE/READFILE
  JobStore / Bus                              jobs as JSON files (a restart loses nothing), one queue per guest

The adapters talk to the guest through mcp/tools.py's call_tool: guest routing (guests.conf), the fork-aware
transfer and mac_ae_call's typed Apple Events come for free. Stdlib only (D-007).
"""

import base64
import hashlib
import json
import os
import queue
import re
import sys
import threading
import time
import urllib.request
import uuid

# This PoC lives in mac/legacy_poc/service_gateway/; the bridge helpers it uses are in host/.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "host"))
import macbinary  # noqa: E402

# --- vector.render: the scene language --------------------------------------------------------------------------

MAX_SIDE = 2000                 # points; at 300 dpi that is already 8333 px on a 68030 without FPU
MAX_OBJECTS = 500
MAX_TEXT = 200
MAX_EPS_BYTES = 256 * 1024
MAX_DOC_BYTES = 4 * 1024 * 1024
FONTS = ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "Times-Roman", "Times-Bold", "Times-Italic",
         "Courier", "Courier-Bold", "Symbol")
SHAPES = ("rect", "oval", "line", "polygon", "text")


class SceneError(ValueError):
    """The input does not fit the contract - a 400, never a job."""


def _num(v, what, lo=None, hi=None):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise SceneError(f"{what} must be a number, got {v!r}")
    if lo is not None and v < lo or hi is not None and v > hi:
        raise SceneError(f"{what} must be within {lo}..{hi}, got {v!r}")
    return float(v)


def _f(x):
    """A number as PostScript text, the same on every host (the tests compare the EPS byte for byte)."""
    s = f"{x:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _color(v, what):
    """[r, g, b] 0..255 or "#rrggbb" -> 'r g b' in PostScript's 0..1."""
    if isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v):
        rgb = [int(v[i:i + 2], 16) for i in (1, 3, 5)]
    elif isinstance(v, list) and len(v) == 3:
        rgb = [_num(c, what, 0, 255) for c in v]
    else:
        raise SceneError(f"{what} is [r, g, b] (0..255) or \"#rrggbb\", got {v!r}")
    return " ".join(_f(c / 255.0) for c in rgb)


def _ps_string(s, what):
    if not isinstance(s, str) or not s:
        raise SceneError(f"{what} must be a non-empty string")
    if len(s) > MAX_TEXT:
        raise SceneError(f"{what} is longer than {MAX_TEXT} characters")
    if any(ord(c) < 32 or ord(c) > 126 for c in s):
        raise SceneError(f"{what} must be printable ASCII (the guest's fonts are not Unicode)")
    return "(" + s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ")"


def _points(v, what, at_least):
    if not isinstance(v, list) or len(v) < at_least:
        raise SceneError(f"{what} is a list of at least {at_least} [x, y] points")
    out = []
    for i, p in enumerate(v):
        if not isinstance(p, list) or len(p) != 2:
            raise SceneError(f"{what}[{i}] is [x, y]")
        out.append((_num(p[0], f"{what}[{i}].x"), _num(p[1], f"{what}[{i}].y")))
    return out


def _paint(o, where, closed):
    """fill and/or stroke the current path, as the object asks. A line has only a stroke."""
    fill = o.get("fill") if closed else None
    stroke = o.get("stroke", None if closed else [0, 0, 0])
    if fill is None and stroke is None:
        raise SceneError(f"{where} has neither fill nor stroke - it would draw nothing")
    width = _num(o.get("width", 1), f"{where}.width", 0, 100)
    out = []
    if fill is not None:
        out.append(f"{'gsave ' if stroke is not None else ''}{_color(fill, where + '.fill')} setrgbcolor fill"
                   f"{' grestore' if stroke is not None else ''}")
    if stroke is not None:
        out.append(f"{_color(stroke, where + '.stroke')} setrgbcolor {_f(width)} setlinewidth stroke")
    return out


def scene_to_eps(scene):
    """A scene (top-left origin, y down, units = points) -> EPS text with a tight BoundingBox.

    {"size": [w, h], "background": "#ffffff",
     "objects": [{"type": "rect", "x":, "y":, "w":, "h":, "fill":, "stroke":, "width":},
                 {"type": "oval", ...same as rect...},
                 {"type": "line", "points": [[x, y], ...], "stroke":, "width":},
                 {"type": "polygon", "points": [...], "fill":, "stroke":, "width":},
                 {"type": "text", "x":, "y": (baseline), "text":, "size":, "font":, "fill":,
                  "align": "left"|"center"|"right"}]}
    """
    if not isinstance(scene, dict):
        raise SceneError("input.scene is a JSON object")
    size = scene.get("size")
    if not isinstance(size, list) or len(size) != 2:
        raise SceneError("scene.size is [width, height] in points")
    w, h = (_num(size[0], "size.width", 1, MAX_SIDE), _num(size[1], "size.height", 1, MAX_SIDE))
    objs = scene.get("objects", [])
    if not isinstance(objs, list):
        raise SceneError("scene.objects is a list")
    if len(objs) > MAX_OBJECTS:
        raise SceneError(f"at most {MAX_OBJECTS} objects")
    lines = ["%!PS-Adobe-3.0 EPSF-3.0", f"%%BoundingBox: 0 0 {int(round(w))} {int(round(h))}",
             "%%Creator: AppleBridge service bus", "%%EndComments",
             # oval: x y w h -> its path, built in a scaled space and the matrix put back before painting,
             # so a stroke is not squashed with the ellipse.
             "/ov { /hh exch def /ww exch def /yy exch def /xx exch def matrix currentmatrix "
             "xx ww 2 div add yy hh 2 div add translate ww 2 div hh 2 div scale "
             "newpath 0 0 1 0 360 arc closepath setmatrix } bind def"]
    bg = scene.get("background")
    if bg is not None:
        lines.append(f"{_color(bg, 'background')} setrgbcolor 0 0 {_f(w)} {_f(h)} rectfill")
    Y = lambda y: _f(h - y)                                       # noqa: E731  (top-left -> PostScript)
    for i, o in enumerate(objs):
        where = f"objects[{i}]"
        if not isinstance(o, dict) or o.get("type") not in SHAPES:
            raise SceneError(f"{where}.type is one of {', '.join(SHAPES)}")
        t = o["type"]
        if t in ("rect", "oval"):
            x, y = _num(o.get("x"), where + ".x"), _num(o.get("y"), where + ".y")
            ow, oh = _num(o.get("w"), where + ".w", 0), _num(o.get("h"), where + ".h", 0)
            if t == "rect":
                path = (f"newpath {_f(x)} {Y(y + oh)} moveto {_f(ow)} 0 rlineto 0 {_f(oh)} rlineto "
                        f"{_f(-ow)} 0 rlineto closepath")
            else:
                path = f"{_f(x)} {Y(y + oh)} {_f(ow)} {_f(oh)} ov"
            lines.append(" ".join([path] + _paint(o, where, True)))
        elif t in ("line", "polygon"):
            pts = _points(o.get("points"), where + ".points", 2 if t == "line" else 3)
            path = "newpath " + " ".join(f"{_f(x)} {Y(y)} {'moveto' if j == 0 else 'lineto'}"
                                        for j, (x, y) in enumerate(pts))
            if t == "polygon":
                path += " closepath"
            lines.append(" ".join([path] + _paint(o, where, t == "polygon")))
        else:
            font = o.get("font", "Helvetica")
            if font not in FONTS:
                raise SceneError(f"{where}.font is one of {', '.join(FONTS)}")
            s = _ps_string(o.get("text"), where + ".text")
            x, y = _num(o.get("x"), where + ".x"), _num(o.get("y"), where + ".y")
            size_ = _num(o.get("size", 12), where + ".size", 1, 500)
            align = o.get("align", "left")
            if align not in ("left", "center", "right"):
                raise SceneError(f"{where}.align is left, center or right")
            shift = {"left": "", "center": f" {s} stringwidth pop 2 div neg 0 rmoveto",
                     "right": f" {s} stringwidth pop neg 0 rmoveto"}[align]
            lines.append(f"/{font} findfont {_f(size_)} scalefont setfont "
                         f"{_color(o.get('fill', [0, 0, 0]), where + '.fill')} setrgbcolor "
                         f"{_f(x)} {Y(y)} moveto{shift} {s} show")
    lines += ["showpage", "%%EOF", ""]
    return "\n".join(lines)


def check_eps(text):
    """Caller-supplied PostScript: bounded, ASCII, and an EPS header Ghostscript can crop."""
    if not isinstance(text, str) or not text.strip():
        raise SceneError("input.eps is the PostScript text")
    if len(text.encode("utf-8")) > MAX_EPS_BYTES:
        raise SceneError(f"input.eps is larger than {MAX_EPS_BYTES} bytes")
    if any(ord(c) > 126 or (ord(c) < 32 and c not in "\r\n\t\f") for c in text):
        raise SceneError("input.eps must be 7-bit ASCII (the guest stores it as MacRoman)")
    if not text.startswith("%!"):
        raise SceneError("input.eps must start with %! (a PostScript header)")
    if "%%BoundingBox:" not in text:
        raise SceneError("input.eps needs a %%BoundingBox: comment - the page is cropped to it")
    return text


# --- document.convert: the input file ---------------------------------------------------------------------------

# A file from another system has no type and no resource fork. For a word-processing document the resource fork
# holds nothing the text needs (MacWrite II and Word 5: 350 bytes of window and print settings), but the TYPE is
# what tells ClarisWorks which import translator to use - so it is recovered from the file's own first bytes, then
# from its name. Signatures measured on Apple's MacCheck User Guide (1993) in both formats, odroid-c2 2026-12-16;
# the PC formats (WordPerfect, Word for DOS/Windows, RTF) need no Mac type: MacLinkPlus reads them by content.
SIGNATURES = [
    # (offset, bytes, type, creator, what)
    (0, b"\xfe\x37\x00\x23", "WDBN", "MSWD", "Word Mac 5.x"),
    (0, b"\xfe\x37\x00\x1c", "WDBN", "MSWD", "Word Mac 4"),
    (0, b"\xfe\x34\x00", "WDBN", "MSWD", "Word Mac 3"),
    (0, b"\x00\x2e\x00\x2e", "MW2D", "MWII", "MacWrite II"),
    (4, b"BOBO", "CWWP", "BOBO", "ClarisWorks"),
    (0, b"\xffWPC", "TEXT", "????", "WordPerfect (PC, read by content)"),
    (0, b"{\\rtf", "TEXT", "????", "RTF (read by content)"),
    (0, b"\xd0\xcf\x11\xe0", "TEXT", "????", "Word 6/7 or another OLE file (read by content)"),
]
EXTENSIONS = {".mcw": ("WDBN", "MSWD"), ".mw2": ("MW2D", "MWII"), ".mwii": ("MW2D", "MWII"),
              ".cwk": ("CWWP", "BOBO"), ".cws": ("CWWP", "BOBO"), ".mw": ("MACA", "MACA")}


def sniff(data, filename=""):
    """A bare data fork -> (type, creator, how it was found)."""
    for off, sig, t, c, what in SIGNATURES:
        if data[off:off + len(sig)] == sig:
            return t, c, f"signature: {what}"
    ext = os.path.splitext(filename or "")[1].lower()
    if ext in EXTENSIONS:
        return EXTENSIONS[ext] + (f"extension {ext}",)
    return "TEXT", "????", "unknown - passed as TEXT for MacLinkPlus to read by content"


def check_document(inp):
    """{"file": base64, "filename"?: str, "mac_type"?: "WDBN", "mac_creator"?: "MSWD"} -> payload.

    Any of: a MacBinary file (brings its own type and creator), a bare file with `mac_type`, or a bare file alone -
    then the type is recognised from its first bytes or its name (sniff)."""
    if not isinstance(inp, dict) or not isinstance(inp.get("file"), str):
        raise SceneError("input.file is the document, base64-encoded")
    try:
        blob = base64.b64decode(inp["file"], validate=True)
    except (ValueError, TypeError):
        raise SceneError("input.file is not valid base64")
    if not blob:
        raise SceneError("input.file is empty")
    if len(blob) > MAX_DOC_BYTES:
        raise SceneError(f"input.file is larger than {MAX_DOC_BYTES} bytes")
    name = inp.get("filename") or "document"
    if not isinstance(name, str):
        raise SceneError("input.filename is a string")
    if macbinary.looks_like_macbinary(blob):
        mb = macbinary.decode(blob)
        data, rsrc = mb["data"], mb["rsrc"]
        ftype, fcreator, how = mb["type"].decode("mac_roman"), mb["creator"].decode("mac_roman"), "MacBinary"
        name = inp.get("filename") or mb["name"]
    elif inp.get("mac_type"):
        data, rsrc = blob, b""
        ftype, fcreator, how = inp["mac_type"], inp.get("mac_creator") or "????", "given"
    else:
        data, rsrc = blob, b""
        ftype, fcreator, how = sniff(blob, name)
    for v, what in ((ftype, "mac_type"), (fcreator, "mac_creator")):
        if not isinstance(v, str) or len(v.encode("mac_roman", "replace")) != 4:
            raise SceneError(f"input.{what} is exactly 4 characters")
    return {"data": base64.b64encode(data).decode(), "rsrc": base64.b64encode(rsrc).decode(),
            "type": ftype, "creator": fcreator, "filename": name, "type_from": how}


# --- the contracts ----------------------------------------------------------------------------------------------

RENDER_FORMATS = {
    # name: (Ghostscript device and options, file extension, MIME type, the file's first bytes)
    "png": ("-sDEVICE=png16m -dTextAlphaBits=4 -dGraphicsAlphaBits=4", "png", "image/png", (b"\x89PNG",)),
    "pdf": ("-sDEVICE=pdfwrite", "pdf", "application/pdf", (b"%PDF",)),
    "jpeg": ("-sDEVICE=jpeg -dTextAlphaBits=4 -dGraphicsAlphaBits=4", "jpg", "image/jpeg", (b"\xff\xd8",)),
    "tiff": ("-sDEVICE=tiff24nc", "tif", "image/tiff", (b"II*\x00", b"MM\x00*")),
}

# The XTND translator names as ClarisWorks lists them ("XTND Translator List" in the guest's Preferences). The
# name must match exactly - an unknown one is IGNORED, silently: the document is saved as ClarisWorks, or with
# `as` given through the translator used last (odroid-c2, 2026-12-16: RTF asked, FrameMaker MIF delivered). Hence
# the check on the result's first bytes. Listed is not exportable: "HTML 2.0 [MacLink\u00ae]" and the text
# translators are in the list and still ignored by save (import only); the four below were measured to export.
CONVERT_FORMATS = {
    "rtf": ("RTF Rich Text Format[MacLink\u00ae]", "rtf", "application/rtf", (b"{\\rtf",)),
    "word": ("Word Windows 6,7 [MacLink\u00ae]", "doc", "application/msword", (b"\xd0\xcf\x11\xe0",)),
    "word-mac5": ("Word Mac 5.0, 5.1 [MacLink\u00ae]", "mcw", "application/msword", (b"\xfe\x37",)),
    "wordperfect51": ("WordPfct DOS 5.1 [MacLink\u00ae]", "wp5", "application/vnd.wordperfect", (b"\xffWPC",)),
}

_RENDER_OUTPUT = {
    "type": "object",
    "properties": {
        "format": {"type": "string", "enum": sorted(RENDER_FORMATS), "default": "png"},
        "dpi": {"type": "integer", "minimum": 36, "maximum": 300, "default": 72,
                "description": "raster formats only; 72 dpi = one pixel per point"},
        "quality": {"type": "integer", "minimum": 1, "maximum": 100, "default": 85, "description": "jpeg only"},
    },
}

_COLOR = {"oneOf": [{"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"},
                    {"type": "array", "items": {"type": "number", "minimum": 0, "maximum": 255},
                     "minItems": 3, "maxItems": 3}]}

SOURCE_FORMATS = ("MacWrite 5, MacWrite II, MacWrite Pro; Word Mac 3-6, Word DOS 5.5/6, Word Windows 1-7; "
                  "WordPerfect Mac 1-3.1, DOS 4.2-6.1, Windows 5-6.1; WriteNow 2-4; AppleWorks WP 2-3/GS; "
                  "MS Works WP Mac/DOS/Win 2-4; Ami Pro, WordStar, MultiMate, XyWrite, DCA-RFT, Nisus; "
                  "ClarisWorks 1-4 - as installed in the guest's DataViz and Claris Translators folders")

SERVICES = {
    "document.convert": {
        "version": "1.0", "adapter": "claris",
        "summary": "Convert a legacy word-processing document (1984-1997 formats) to RTF or Word 6/7 "
                   "(or Word Mac 5, WordPerfect 5.1).",
        "input": {"type": "object", "required": ["file"], "properties": {
            "file": {"type": "string", "format": "byte",
                     "description": "the document, base64: a plain file from any system (its Mac type is "
                                    "recognised from its first bytes or its name), or MacBinary"},
            "filename": {"type": "string"},
            "mac_type": {"type": "string", "minLength": 4, "maxLength": 4,
                         "description": "file type of a bare data fork, e.g. MACA (MacWrite), WDBN (Word)"},
            "mac_creator": {"type": "string", "minLength": 4, "maxLength": 4}},
            "description": "Readable formats: " + SOURCE_FORMATS},
        "output": {"type": "object", "properties": {
            "format": {"type": "string", "enum": sorted(CONVERT_FORMATS), "default": "rtf"}}},
        "implementation": {"program": "ClarisWorks 4.0 with DataViz MacLinkPlus translators", "creator": "BOBO",
                           "via": "Apple Events aevt/odoc, core/save (XTND translator), core/clos"},
    },
    "vector.render": {
        "version": "1.0", "adapter": "ghostscript",
        "summary": "Render a vector scene (rectangles, ovals, lines, polygons, text) to PNG, PDF, JPEG or TIFF.",
        "input": {"type": "object", "required": ["scene"], "properties": {"scene": {
            "type": "object", "required": ["size"],
            "properties": {
                "size": {"type": "array", "items": {"type": "number", "minimum": 1, "maximum": MAX_SIDE},
                         "minItems": 2, "maxItems": 2, "description": "[width, height] in points"},
                "background": _COLOR,
                "objects": {"type": "array", "maxItems": MAX_OBJECTS, "items": {
                    "type": "object", "required": ["type"],
                    "properties": {"type": {"type": "string", "enum": list(SHAPES)},
                                   "x": {"type": "number"}, "y": {"type": "number"},
                                   "w": {"type": "number"}, "h": {"type": "number"},
                                   "points": {"type": "array"}, "fill": _COLOR, "stroke": _COLOR,
                                   "width": {"type": "number"}, "text": {"type": "string"},
                                   "size": {"type": "number"}, "font": {"type": "string", "enum": list(FONTS)},
                                   "align": {"type": "string", "enum": ["left", "center", "right"]}}}}}}}},
        "output": _RENDER_OUTPUT,
        "implementation": {"program": "macps2pdf (Ghostscript 8.12, from MacGhostView)", "creator": "TMCA",
                           "via": "Apple Event CMTX/exec"},
    },
    "postscript.render": {
        "version": "1.0", "adapter": "ghostscript",
        "summary": "Render caller-supplied EPS (7-bit PostScript with a %%BoundingBox) to PNG, PDF, JPEG or TIFF.",
        "input": {"type": "object", "required": ["eps"],
                  "properties": {"eps": {"type": "string", "maxLength": MAX_EPS_BYTES}}},
        "output": _RENDER_OUTPUT,
        "implementation": {"program": "macps2pdf (Ghostscript 8.12, from MacGhostView)", "creator": "TMCA",
                           "via": "Apple Event CMTX/exec"},
    },
}


# --- orders.*: Microsoft's FoxPro 2.5 Foundation sample (1992) as an order service ------------------------------

ORDER_QUERIES = ("customers", "customer", "parts", "invoice", "sales")
MAX_ITEMS = 20
_CODE = re.compile(r"[A-Za-z0-9]{1,5}")


class OrderError(SceneError):
    pass


def _text(v, what, n=30):
    if v is None or v == "":
        return ""
    if not isinstance(v, str) or len(v) > n or not all(32 <= ord(c) < 127 for c in v):
        raise OrderError(f"{what} is printable ASCII, at most {n} characters")
    return v.strip()


def _whole(v, what, lo, hi, default=None):
    if v is None or v == "":
        if default is None:
            raise OrderError(f"{what} is required")
        return default
    if isinstance(v, str) and v.strip().isdigit():
        v = int(v.strip())
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise OrderError(f"{what} is a whole number {lo}..{hi}")
    return v


def _code(v, what, n=5):
    if not isinstance(v, str) or not _CODE.fullmatch(v.strip()) or len(v.strip()) > n:
        raise OrderError(f"{what} is a code of 1..{n} letters or digits")
    return v.strip().upper()


def check_orders(service, inp):
    """An orders.* request -> svc.prg's request: {"op", "params": [[key, value]...], "items": [[pno, qty]...]}."""
    if service == "orders.reset":
        return {"op": "reset", "params": [], "items": []}
    if service == "orders.place":
        items = inp.get("items")
        if not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
            raise OrderError(f"input.items is a list of 1..{MAX_ITEMS} {{pno, qty}}")
        its = []
        for i, it in enumerate(items):
            if not isinstance(it, dict):
                raise OrderError(f"input.items[{i}] is an object {{pno, qty}}")
            its.append([_code(it.get("pno"), f"input.items[{i}].pno"),
                        _whole(it.get("qty"), f"input.items[{i}].qty", 1, 9999)])
        params = [["cno", _code(inp.get("cno"), "input.cno")]]
        if inp.get("salesman"):
            params.append(["salesman", _code(inp.get("salesman"), "input.salesman", 3)])
        return {"op": "order", "params": params, "items": its}
    q = inp.get("query")
    if q not in ORDER_QUERIES:
        raise OrderError(f"input.query is one of {', '.join(ORDER_QUERIES)}")
    params = []
    if q == "customers":
        params += [["name", _text(inp.get("name"), "input.name")], ["city", _text(inp.get("city"), "input.city", 15)],
                   ["state", _text(inp.get("state"), "input.state", 2)]]
    if q == "customer":
        params.append(["cno", _code(inp.get("cno"), "input.cno")])
    if q == "invoice":
        params.append(["ino", str(_whole(inp.get("ino"), "input.ino", 1, 999999))])
    if q == "parts":
        params += [["name", _text(inp.get("name"), "input.name", 24)],
                   ["low_stock", str(_whole(inp.get("low_stock"), "input.low_stock", 0, 99999, 0))]]
    if q in ("customers", "parts"):
        params.append(["limit", str(_whole(inp.get("limit"), "input.limit", 1, 500, 100))])
    return {"op": q, "params": [p for p in params if p[1] != ""], "items": []}


def request_text(payload):
    """The .req file svc.prg reads: key=value lines, item=PNO,QTY for each item."""
    lines = [f"{k}={v}" for k, v in payload["params"]] + [f"item={p},{q}" for p, q in payload["items"]]
    return "\n".join(lines) + "\n"


def _typed(value, ftype):
    if ftype == "C" or ftype == "M":
        return value
    if ftype == "D":
        return f"{value[:4]}-{value[4:6]}-{value[6:8]}" if len(value) == 8 else None
    if ftype == "L":
        return value == "T"
    if ftype.startswith("N") or ftype.startswith("F"):
        try:
            return int(value) if ftype[1:] in ("", "0") else float(value)
        except ValueError:
            return None
    return value


def parse_foxpro(text):
    """svc.prg's answer -> (sections, None) or (None, (kind, message)). Sections: {"name": [{field: value}...]}.
    Without its last line #OK / #ERR the file is not complete, and that is an error, not a short result."""
    lines = [ln for ln in text.replace("\r", "\n").split("\n") if ln != ""]
    if not lines or not (lines[-1] == "#OK" or lines[-1].startswith("#ERR ")):
        raise JobFailed("FoxPro's answer is incomplete (no #OK/#ERR line)")
    if lines[-1].startswith("#ERR "):
        kind, _, msg = lines[-1][5:].partition(" ")
        return None, (kind, msg)
    sections, name, fields = {}, None, None
    for ln in lines[:-1]:
        if ln.startswith("@"):
            name, fields = ln[1:], None
            sections[name] = []
        elif fields is None:
            fields = [f.split(":", 1) for f in ln.split("\t")]
        else:
            vals = ln.split("\t")
            sections[name].append({f[0]: _typed(vals[i] if i < len(vals) else "", f[1] if len(f) > 1 else "C")
                                   for i, f in enumerate(fields)})
    return sections, None


_FOXPRO = {"program": "Microsoft FoxPro 2.5b (1993) with the Foundation sample's tables (1992)", "creator": "FOXX",
           "via": "Apple Event misc/dosc (Do Script) running svc.prg; its answer is a file read back by READFILE"}
_JSON_OUT = {"type": "object", "properties": {}, "description": "none: the result is JSON"}
SERVICES.update({
    "orders.query": {
        "version": "1.0", "adapter": "foxpro",
        "summary": "Read the 1992 order system: customers (by name, city, state), one customer with invoices, parts "
                   "(by name, below a stock level), one invoice with its lines, sales per salesman and office.",
        "input": {"type": "object", "required": ["query"], "properties": {
            "query": {"type": "string", "enum": list(ORDER_QUERIES)},
            "name": {"type": "string"}, "city": {"type": "string", "description": "begins with"},
            "state": {"type": "string"}, "cno": {"type": "string"}, "ino": {"type": "integer"},
            "low_stock": {"type": "integer"}, "limit": {"type": "integer", "minimum": 1, "maximum": 500}}},
        "output": _JSON_OUT, "implementation": _FOXPRO,
    },
    "orders.place": {
        "version": "1.0", "adapter": "foxpro",
        "summary": "Book an order: checks the customer, every part and the stock first (nothing changes if one "
                   "fails), then writes invoice and lines and updates stock and the year-to-date figures.",
        "input": {"type": "object", "required": ["cno", "items"], "properties": {
            "cno": {"type": "string"}, "salesman": {"type": "string"},
            "items": {"type": "array", "minItems": 1, "maxItems": MAX_ITEMS, "items": {
                "type": "object", "required": ["pno", "qty"], "properties": {
                    "pno": {"type": "string"}, "qty": {"type": "integer", "minimum": 1, "maximum": 9999}}}}}},
        "output": _JSON_OUT, "implementation": _FOXPRO,
    },
    "orders.reset": {
        "version": "1.0", "adapter": "foxpro",
        "summary": "Demonstration only: put the sample's tables back as Microsoft shipped them.",
        "input": {"type": "object", "properties": {}}, "output": _JSON_OUT, "implementation": _FOXPRO,
    },
})


def _int_in(v, lo, hi, what):
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise SceneError(f"output.{what} is a whole number {lo}..{hi}")
    return v


def check_output(service, out):
    out = dict(out or {})
    if service.startswith("orders."):
        return {"format": "json"}
    if service == "document.convert":
        fmt = out.get("format", "rtf")
        if fmt not in CONVERT_FORMATS:
            raise SceneError(f"output.format is one of {', '.join(sorted(CONVERT_FORMATS))}")
        return {"format": fmt}
    fmt = out.get("format", "png")
    if fmt not in RENDER_FORMATS:
        raise SceneError(f"output.format is one of {', '.join(sorted(RENDER_FORMATS))}")
    return {"format": fmt, "dpi": _int_in(out.get("dpi", 72), 36, 300, "dpi"),
            "quality": _int_in(out.get("quality", 85), 1, 100, "quality")}


def prepare(service, inp, out):
    """Validate a submission against its contract -> (payload, output). SceneError when it does not fit."""
    if service not in SERVICES:
        raise SceneError(f"unknown service {service!r}; known: {', '.join(sorted(SERVICES))}")
    if not isinstance(inp, dict):
        raise SceneError("input is a JSON object")
    if service == "document.convert":
        payload = check_document(inp)
    elif service.startswith("orders."):
        payload = check_orders(service, inp)
    elif service == "vector.render":
        payload = {"eps": scene_to_eps(inp.get("scene"))}
    else:
        payload = {"eps": check_eps(inp.get("eps"))}
    return payload, check_output(service, out)


def result_format(service, out):
    """(extension, MIME type, magic) of a job's result."""
    if service.startswith("orders."):
        return "json", "application/json", (b"{",)
    f = (CONVERT_FORMATS if service == "document.convert" else RENDER_FORMATS)[out["format"]]
    return f[1], f[2], f[3]


def catalog():
    return [{"name": n, "version": s["version"], "summary": s["summary"], "input": s["input"],
             "output": s["output"], "implementation": s["implementation"]} for n, s in sorted(SERVICES.items())]


def _order_paths(err):
    """The orders.* jobs as resources. Each one is a job that the gateway waits for (Prefer: wait=N, 30 s by
    default); still running after that -> 202 and the job."""
    data = {"description": "the data, plus the job that fetched it",
            "content": {"application/json": {"schema": {"type": "object"}}}}
    later = {"description": "still running: the job, Location /v1/jobs/{id}"}
    q = lambda *names: [{"name": n, "in": "query", "required": False, "schema": {"type": "string"}}  # noqa: E731
                        for n in names]
    p = lambda name: [{"name": name, "in": "path", "required": True, "schema": {"type": "string"}}]  # noqa: E731
    ok = {"200": data, "202": later, "404": err, "502": err}
    return {
        "/v1/orders/customers": {"get": {"summary": "Customers by name, city (begins with), state",
                                         "parameters": q("name", "city", "state", "limit"), "responses": ok}},
        "/v1/orders/customers/{cno}": {"get": {"summary": "One customer and the invoices",
                                               "parameters": p("cno"), "responses": ok}},
        "/v1/orders/invoices/{ino}": {"get": {"summary": "One invoice and its lines",
                                              "parameters": p("ino"), "responses": ok}},
        "/v1/orders/parts": {"get": {"summary": "Parts by name; low_stock=N: those with fewer on hand",
                                     "parameters": q("name", "low_stock", "limit"), "responses": ok}},
        "/v1/orders/sales": {"get": {"summary": "Sales per salesman and office", "responses": ok}},
        "/v1/orders": {"post": {"summary": "Book an order", "requestBody": {"required": True, "content": {
            "application/json": {"schema": SERVICES["orders.place"]["input"]}}},
            "responses": {"201": {"description": "booked: the invoice, Location /v1/orders/invoices/{ino}"},
                          "202": later, "400": err, "404": err, "422": err, "503": err}}},
        "/v1/orders/reset": {"post": {"summary": "Demonstration: the sample's tables as shipped", "responses": ok}},
    }


def openapi(server_url="http://127.0.0.1:8095"):
    """The OpenAPI 3.0 document of the gateway, generated from SERVICES - one source for both."""
    job = {"type": "object", "properties": {
        "id": {"type": "string"}, "service": {"type": "string"},
        "state": {"type": "string", "enum": ["queued", "running", "done", "failed"]},
        "created": {"type": "number"}, "started": {"type": "number"}, "finished": {"type": "number"},
        "timings": {"type": "object"}, "error": {"type": "string"}, "result": {"type": "object"}}}
    submit = {"oneOf": [{"type": "object", "required": ["service", "input"], "properties": {
        "service": {"type": "string", "enum": [n]}, "input": s["input"], "output": s["output"],
        "callback": {"type": "string", "format": "uri",
                     "description": "POSTed the finished job (JSON) once it is done or failed"}}}
        for n, s in sorted(SERVICES.items())]}
    err = {"description": "error", "content": {"application/json": {"schema": {
        "type": "object", "properties": {"error": {"type": "string"}}}}}}
    jid = [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}]
    mimes = sorted({f[2] for f in list(RENDER_FORMATS.values()) + list(CONVERT_FORMATS.values())}
                   | {"application/json"})
    return {
        "openapi": "3.0.3",
        "info": {"title": "AppleBridge Service Gateway", "version": "1.0",
                 "description": "Historic Macintosh programs as asynchronous services. A job is submitted, "
                                "runs on a classic Mac guest, and its result is fetched when done."},
        "servers": [{"url": server_url}],
        "components": {"securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}},
                       "schemas": {"Job": job, "Submit": submit}},
        "security": [{"bearer": []}],
        "paths": {
            "/v1/health": {"get": {"summary": "Gateway and guest liveness",
                                   "responses": {"200": {"description": "ok"}}}},
            "/v1/services": {"get": {"summary": "The service catalog",
                                     "responses": {"200": {"description": "services"}}}},
            "/v1/jobs": {
                "get": {"summary": "Recent jobs", "responses": {"200": {"description": "jobs"}}},
                "post": {"summary": "Submit a job", "requestBody": {"required": True, "content": {
                    "application/json": {"schema": {"$ref": "#/components/schemas/Submit"}}}},
                    "responses": {"202": {"description": "accepted", "content": {"application/json": {
                        "schema": {"$ref": "#/components/schemas/Job"}}}}, "400": err, "401": err}}},
            "/v1/jobs/{id}": {"get": {"summary": "A job's state", "parameters": jid, "responses": {
                "200": {"description": "job", "content": {"application/json": {
                    "schema": {"$ref": "#/components/schemas/Job"}}}}, "404": err}}},
            "/v1/jobs/{id}/result": {"get": {"summary": "The finished job's file", "parameters": jid,
                                             "responses": {"200": {"description": "the result file",
                                                                   "content": {m: {} for m in mimes}},
                                                           "404": err, "409": err}}},
            **_order_paths(err),
        },
    }


# --- the adapters: one job on the guest -------------------------------------------------------------------------

class JobFailed(Exception):
    """A job that cannot be done. `kind` is the program's own reason where it gives one (svc.prg: NOTFOUND, STOCK,
    INVALID, BUSY, FOX<error number>), so the HTTP layer can answer 404 or 422 instead of a bare failure."""

    def __init__(self, msg, kind=None):
        super().__init__(msg)
        self.kind = kind


class _Adapter:
    """Shared plumbing. `call(tool, args)` is mcp/tools.call_tool (or a test fake); `raw(cmd)` sends one daemon verb
    (MKDIR:, DELETE:, PROCLIST) to the same guest and returns (status, stdout, stderr)."""

    TIMEOUT = -1712

    def __init__(self, call, raw, guest=None, work="MeinMac:Service:work:", wait=170):
        self.call, self.raw, self.guest = call, raw, guest
        self.work, self.wait = (work if work.endswith(":") else work + ":"), wait

    def tool(self, name, **args):
        if self.guest:
            args["guest"] = self.guest
        r = self.call(name, args)
        return r if isinstance(r, dict) else {"success": False, "error": repr(r)}

    def running(self, creator):
        """Is a program with this creator running? From the daemon's PROCLIST (name, type, creator, ... front)."""
        try:
            status, out, _err = self.raw("PROCLIST")
        except Exception:                              # noqa: BLE001
            return False
        rows = [ln.split("\t") for ln in (out or "").replace("\r", "\n").split("\n")]
        return status == 0 and any(len(f) >= 9 and f[2] == creator for f in rows)

    def fetch(self, mac_name, host_dir, job_id, ext, magic):
        os.makedirs(host_dir, exist_ok=True)
        local = os.path.join(host_dir, f"{job_id}.{ext}")
        g = self.tool("mac_get_file", mac_path=self.work + mac_name, host_path=local, format="data")
        if not g.get("success"):
            raise JobFailed(f"no result on the guest ({g.get('error')})")
        with open(local, "rb") as fh:
            head = fh.read(8)
        if not head:
            os.remove(local)
            raise JobFailed("the result is empty")
        if magic and not any(head.startswith(m) for m in magic):
            os.remove(local)                             # a wrong file must not be served as the result
            raise JobFailed(f"the result is not what was asked for (it starts {head!r})")
        return local

    def cleanup(self, *names):
        for n in names:
            try:
                self.raw("DELETE:" + self.work + n)
            except Exception:                          # noqa: BLE001  - a stray file is not a failed job
                pass


class ClarisAdapter(_Adapter):
    """document.convert on ClarisWorks 4.0: open the file (its XTND import translators read the old format), save
    it through the export translator the output format names, close it unsaved. Measured on odroid-c2, 2026-12-16."""

    CREATOR = "BOBO"

    def __init__(self, call, raw, program="MeinMac:Anwendungen:SOA-Test:ClarisWorks 4.0:ClarisWorks", **kw):
        super().__init__(call, raw, **kw)
        self.program = program

    def _ensure_running(self):
        if self.running(self.CREATOR):
            return
        lr = self.tool("launch_app", path=self.program, settle_seconds=10)
        if not lr.get("running", lr.get("success")):
            raise JobFailed(f"cannot launch ClarisWorks: {lr.get('error') or lr}")
        # Its cold start opens the modal "New Document" dialog, which no Apple Event gets past: Cancel it.
        self.tool("mac_key", key="escape")
        time.sleep(1)

    def _dismiss(self):
        """A dialog that blocks the program (a translator's notice, an alert): Cancel it, so the next job runs."""
        self.tool("mac_key", key="escape")
        time.sleep(1)

    def run(self, job_id, payload, out, host_dir):
        name, mime_ext, _mime, magic = CONVERT_FORMATS[out["format"]]
        base = "c" + job_id[:8]
        src, dst = base + ".in", f"{base}.{mime_ext}"
        tm, t = {}, time.time()
        self._ensure_running()
        self.raw("MKDIR:" + self.work.rstrip(":"))
        mb = macbinary.encode(base64.b64decode(payload["data"]), base64.b64decode(payload["rsrc"]),
                              name=src, type_=payload["type"], creator=payload["creator"])
        tmp = os.path.join(host_dir, f".{job_id}.upload.bin")
        os.makedirs(host_dir, exist_ok=True)
        with open(tmp, "wb") as fh:
            fh.write(mb)
        try:
            w = self.tool("mac_put_file", host_path=tmp, mac_path=self.work + src)
        finally:
            os.remove(tmp)
        if not w.get("success"):
            raise JobFailed(f"upload failed: {w.get('error')}")
        tm["upload_s"] = round(time.time() - t, 2)
        t = time.time()
        o = self.tool("mac_ae_call", program=self.CREATOR, event="open", args={"direct": self.work + src},
                      wait_seconds=60)
        if not o.get("success"):
            self._dismiss()
            self.cleanup(src)
            raise JobFailed(f"ClarisWorks could not open the file: {o.get('error')} - its format may have no "
                            "import translator, or a dialog asked something")
        tm["open_s"] = round(time.time() - t, 2)
        t = time.time()
        # No `as`: with as "TEXT" every MacLinkPlus text format matches and ClarisWorks takes the one used last.
        s = self.tool("mac_ae_call", program=self.CREATOR, event="save",
                      args={"direct": {"class": "document", "index": 1}, "in": self.work + dst, "using": name},
                      wait_seconds=120)
        tm["convert_s"] = round(time.time() - t, 2)
        if not s.get("success"):
            self._dismiss()
        self.tool("mac_ae_call", program=self.CREATOR, event="close",
                  args={"direct": {"class": "document", "index": 1}, "saving": "no"}, wait_seconds=20)
        if not s.get("success") and s.get("status") != self.TIMEOUT:
            self.cleanup(src, dst)
            raise JobFailed(f"the export failed: {s.get('error')}")
        t = time.time()
        try:
            local = self.fetch(dst, host_dir, job_id, mime_ext, magic)
        finally:
            self.cleanup(src, dst)
        tm["download_s"] = round(time.time() - t, 2)
        return local, tm


class GhostscriptAdapter(_Adapter):
    """vector.render / postscript.render on macps2pdf (CMTX/exec, a Ghostscript command line)."""

    BUSY, NOT_RUNNING, CREATOR = -1708, -600, "TMCA"

    def __init__(self, call, raw, program="MeinMac:Anwendungen:SOA-Test:MacGhostView 32:macps2pdf", **kw):
        super().__init__(call, raw, **kw)
        self.program = program

    def _restart(self):
        """Quit and relaunch macps2pdf: what frees it when a run never answered (it then says "busy")."""
        self.tool("mac_ae_call", program=self.CREATOR, event="quit")
        time.sleep(2)
        r = self.tool("launch_app", path=self.program, settle_seconds=6)
        if not r.get("running", r.get("success")):
            raise JobFailed(f"cannot launch macps2pdf: {r.get('error') or r}")

    def _exec(self, cmdline):
        args = {"direct": cmdline, "in the folder": self.work}
        for attempt in range(3):
            r = self.tool("mac_ae_call", program=self.CREATOR, event="exec", args=args, wait_seconds=self.wait)
            st, err = r.get("status"), str(r.get("error", ""))
            if r.get("success") or st == self.TIMEOUT:
                return r, attempt                       # on a timeout the file decides, not the missing reply
            if st in (self.BUSY, self.NOT_RUNNING) or "not running" in err or "not in this guest" in err:
                self._restart()
                continue
            raise JobFailed(f"exec refused: {err or r}")
        raise JobFailed("macps2pdf stayed busy after two restarts")

    def run(self, job_id, payload, out, host_dir):
        dev, ext, _mime, magic = RENDER_FORMATS[out["format"]]
        base = "j" + job_id[:8]
        src, dst = base + ".eps", f"{base}.{ext}"
        tm, t = {}, time.time()
        self.raw("MKDIR:" + self.work.rstrip(":"))     # "exists" is fine
        w = self.tool("mac_write_file", path=self.work + src, content=payload["eps"], type="EPSF",
                      creator=self.CREATOR)
        if not w.get("success"):
            raise JobFailed(f"upload failed: {w.get('error')}")
        tm["upload_s"] = round(time.time() - t, 2)
        opts = dev + ("" if out["format"] == "pdf" else f" -r{out['dpi']}")
        if out["format"] == "jpeg":
            opts += f" -dJPEGQ={out['quality']}"
        # -c quit ends the interpreter: without it macps2pdf writes the file and then waits at GS> without
        # answering the event (odroid-c2, 2026-12-16: a 180 s timeout, the app "busy" until quit).
        t = time.time()
        r, restarts = self._exec(f"-dBATCH -dNOPAUSE -dSAFER -dEPSCrop {opts} -sOutputFile={dst} {src} -c quit")
        tm["render_s"] = round(time.time() - t, 2)
        if restarts:
            tm["restarts"] = restarts
        if r.get("status") != self.TIMEOUT and r.get("reply_value") not in (0, None):
            self.cleanup(src, dst)
            raise JobFailed(f"Ghostscript exit status {r.get('reply_value')}")
        t = time.time()
        try:
            local = self.fetch(dst, host_dir, job_id, ext, magic)
        finally:
            self.cleanup(src, dst)
            if r.get("status") == self.TIMEOUT:
                tm["reply"] = "timed out; result judged by the file"
                self._restart()                          # still "busy" with the run that never answered
        tm["download_s"] = round(time.time() - t, 2)
        return local, tm


# --- jobs -------------------------------------------------------------------------------------------------------

class FoxProAdapter(_Adapter):
    """orders.* on Microsoft FoxPro 2.5b: svc.prg (in foxpro/ next to this file) does the work; this side writes
    its request, starts it by Do Script and reads its answer. Measured on dev2019, 2026-12-16:
    - Do Script answers when the program has finished, so the answer file is there when the reply is.
    - In the background FoxPro takes ~5.6 s for what takes 0.3 s in front, and bringing it front costs ~3.6 s:
      it is brought front only when it is not already.
    - FoxPro runs a cached .fxp after the .prg changed, so every version of svc.prg gets its own name
      (svc<hash>.prg), uploaded and compiled once.
    - A FoxPro error without a handler is a modal dialog after which FoxPro refuses every Apple Event; svc.prg
      keeps ON ERROR on to its last line. "FoxPro Beaker" (a patched copy, same creator) must not be running:
      an Apple Event to FOXX would not know which one it meant."""

    CREATOR = "FOXX"
    NAME = "Microsoft FoxPro"
    BUSY = -1708
    SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "foxpro", "svc.prg")

    def __init__(self, call, raw, program="MeinMac:Microsoft FoxPro:Microsoft FoxPro",
                 base="MeinMac:Service:foxpro:", front=True, **kw):
        kw.setdefault("work", base + "work:")
        kw.setdefault("wait", 120)
        super().__init__(call, raw, **kw)
        self.program, self.base, self.front = program, base, front
        with open(self.SOURCE, encoding="utf-8") as fh:
            self.source = fh.read()
        self.svc = "svc" + hashlib.sha1(self.source.encode()).hexdigest()[:6]
        self.installed = False

    def _foxes(self):
        try:
            status, out, _err = self.raw("PROCLIST")
        except Exception:                              # noqa: BLE001
            return []
        rows = [ln.split("\t") for ln in (out or "").replace("\r", "\n").split("\n")]
        return [r for r in rows if status == 0 and len(r) >= 9 and r[2] == self.CREATOR]

    def _ensure(self):
        foxes = self._foxes()
        other = [r[0] for r in foxes if r[0] != self.NAME]
        if other:
            raise JobFailed(f"another FoxPro is running ({', '.join(other)}); this service drives "
                            f"'{self.NAME}' only - quit the other one", kind="BUSY")
        if not foxes or (self.front and foxes[0][-1].strip() != "1"):
            r = self.tool("launch_app", path=self.program)        # starts it, or brings the running one front
            if not r.get("success"):
                raise JobFailed(f"FoxPro did not start ({r.get('error')})")
            if not foxes:
                time.sleep(3)

    def _dosc(self, script):
        r = {}
        for attempt in range(2):
            r = self.tool("mac_ae_call", program=self.program, event="misc/dosc", args={"direct": script},
                          wait_seconds=self.wait)
            if r.get("status") != self.BUSY:
                return r
            time.sleep(3)                                          # FoxPro runs a program (or shows a dialog)
        raise JobFailed("FoxPro refuses Apple Events (-1708): a program or a dialog holds it", kind="BUSY")

    def _install(self):
        if self.installed:
            return
        names = {f.get("name") for f in self.tool("mac_list_files", path=self.base).get("files", [])}
        if self.svc + ".fxp" not in names:
            if self.svc + ".prg" not in names:
                w = self.tool("mac_write_file", path=self.base + self.svc + ".prg", content=self.source)
                if not w.get("success"):
                    raise JobFailed(f"could not place svc.prg ({w.get('error')})")
            self._dosc(f'COMPILE "{self.base}{self.svc}.prg"')
        self.installed = True

    def run(self, job_id, payload, out, host_dir):
        t0 = time.time()
        name = "j" + job_id[:8]
        self._ensure()
        self._install()
        t1 = time.time()
        have = {f.get("name") for f in self.tool("mac_list_files", path=self.work).get("files", [])}
        if name + ".out" not in have:                  # a retry after a crash must not book the order twice
            w = self.tool("mac_write_file", path=self.work + name + ".req", content=request_text(payload))
            if not w.get("success"):
                raise JobFailed(f"could not write the request ({w.get('error')})")
            r = self._dosc(f'DO "{self.base}{self.svc}.prg" WITH "{payload["op"]}", "{name}"')
            if r.get("status") not in (0, self.TIMEOUT, None):
                raise JobFailed(f"Do Script failed: {r.get('error') or r.get('status')}")
        t2 = time.time()
        got = self.tool("mac_read_file", path=self.work + name + ".out")
        if not got.get("success"):
            raise JobFailed("FoxPro wrote no answer (look at the guest's screen for a dialog)")
        self.cleanup(name + ".req", name + ".out", name + ".tmp")
        sections, err = parse_foxpro(got.get("content") or "")
        if err:
            raise JobFailed(f"{err[0]}: {err[1]}", kind=err[0])
        os.makedirs(host_dir, exist_ok=True)
        path = os.path.join(host_dir, f"{job_id}.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(sections, fh, ensure_ascii=False)
        return path, {"prepare_s": round(t1 - t0, 2), "foxpro_s": round(t2 - t1, 2),
                      "read_s": round(time.time() - t2, 2)}


def default_home():
    return os.path.join(os.path.expanduser("~"), ".applebridge", "service")


class JobStore:
    """One JSON file per job (state) and one per job input (payload). Written atomically; read back at start so a
    restart loses nothing."""

    def __init__(self, home=None):
        self.home = home or default_home()
        self.jobs_dir = os.path.join(self.home, "jobs")
        self.inputs_dir = os.path.join(self.home, "inputs")
        self.results_dir = os.path.join(self.home, "results")
        for d in (self.jobs_dir, self.inputs_dir, self.results_dir):
            os.makedirs(d, exist_ok=True)
        self.lock = threading.Lock()

    @staticmethod
    def _check(jid):
        if not re.fullmatch(r"[0-9a-f]{32}", jid or ""):
            raise KeyError(jid)
        return jid

    def _write(self, path, obj):
        with self.lock:
            tmp = path + ".tmp"
            with open(tmp, "w") as fh:
                json.dump(obj, fh, indent=1)
            os.replace(tmp, path)

    def save(self, job):
        self._write(os.path.join(self.jobs_dir, self._check(job["id"]) + ".json"), job)

    def save_input(self, jid, payload):
        self._write(os.path.join(self.inputs_dir, self._check(jid) + ".json"), payload)

    def get(self, jid):
        try:
            with open(os.path.join(self.jobs_dir, self._check(jid) + ".json")) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            raise KeyError(jid)

    def get_input(self, jid):
        with open(os.path.join(self.inputs_dir, self._check(jid) + ".json")) as fh:
            return json.load(fh)

    def drop_input(self, jid):
        try:
            os.remove(os.path.join(self.inputs_dir, self._check(jid) + ".json"))
        except OSError:
            pass

    def all(self):
        out = []
        for n in os.listdir(self.jobs_dir):
            if n.endswith(".json"):
                try:
                    out.append(self.get(n[:-5]))
                except KeyError:
                    pass
        return sorted(out, key=lambda j: j.get("created", 0))


def public(job):
    """A job as the API shows it: no host paths."""
    j = {k: v for k, v in job.items() if k != "result_path"}
    if job.get("state") == "done":
        j["result"] = dict(job.get("result", {}), url=f"/v1/jobs/{job['id']}/result")
    return j


class Bus:
    """Submit, run, recover. One worker thread per guest, so one guest sees one job at a time - a classic Mac runs
    one Apple Event conversation with a program at a time, and the bridge one command per daemon."""

    MAX_ATTEMPTS = 2

    def __init__(self, store, adapter_for, guest_of=lambda service: None, notify=None):
        self.store, self.adapter_for, self.guest_of = store, adapter_for, guest_of
        self.notify = notify or post_callback
        self.queues, self.threads = {}, {}
        self.lock = threading.Lock()

    def _queue(self, guest):
        with self.lock:
            if guest not in self.queues:
                q = self.queues[guest] = queue.Queue()
                th = self.threads[guest] = threading.Thread(target=self._worker, args=(guest, q),
                                                            name=f"service-{guest or 'own'}", daemon=True)
                th.start()
            return self.queues[guest]

    def submit(self, service, inp, out=None, callback=None):
        payload, out = prepare(service, inp, out)
        if callback is not None and not (isinstance(callback, str) and re.match(r"https?://", callback)):
            raise SceneError("callback is an http(s) URL")
        job = {"id": uuid.uuid4().hex, "service": service, "version": SERVICES[service]["version"],
               "state": "queued", "created": time.time(), "attempts": 0, "output": out,
               "guest": self.guest_of(service), **({"callback": callback} if callback else {})}
        if service == "document.convert":
            job["input_summary"] = {"filename": payload["filename"], "mac_type": payload["type"],
                                    "type_from": payload["type_from"],
                                    "bytes": len(base64.b64decode(payload["data"]))}
        if service.startswith("orders."):
            job["input_summary"] = {"op": payload["op"], **{k: v for k, v in payload["params"]},
                                    **({"items": len(payload["items"])} if payload["items"] else {})}
        self.store.save_input(job["id"], payload)
        self.store.save(job)
        self._queue(job["guest"]).put(job["id"])
        return job

    def wait(self, jid, seconds):
        """The job once it is done or failed, or as it stands after `seconds` (Prefer: wait=N). The queue does not
        change: the caller only stays on the line instead of polling."""
        end = time.time() + max(0.0, seconds)
        while True:
            job = self.store.get(jid)
            if job["state"] in ("done", "failed") or time.time() >= end:
                return job
            time.sleep(0.1)

    def recover(self):
        """At start: a job left running was interrupted (the gateway died mid-job) - run it again, once; a queued
        one is queued again. Its guest files carry the job id, so a half-finished first try cannot be mistaken
        for the second one's result."""
        n = 0
        for job in self.store.all():
            if job["state"] == "running":
                if job.get("attempts", 0) >= self.MAX_ATTEMPTS:
                    self._finish(job, "failed", error="interrupted twice; not tried again")
                    continue
                job["state"], job["recovered"] = "queued", True
                self.store.save(job)
            if job["state"] == "queued":
                self._queue(job.get("guest")).put(job["id"])
                n += 1
        return n

    def _worker(self, guest, q):
        while True:
            jid = q.get()
            try:
                self.run_one(jid)
            except Exception as e:                    # noqa: BLE001  - a worker must outlive any one job
                try:
                    self._finish(self.store.get(jid), "failed", error=f"internal: {e}")
                except KeyError:
                    pass
            finally:
                q.task_done()

    def run_one(self, jid):
        job = self.store.get(jid)
        if job["state"] != "queued":
            return job
        job.update(state="running", started=time.time(), attempts=job.get("attempts", 0) + 1)
        self.store.save(job)
        try:
            path, timings = self.adapter_for(job["service"], job.get("guest")).run(
                job["id"], self.store.get_input(jid), job["output"], self.store.results_dir)
        except JobFailed as e:
            return self._finish(job, "failed", error=str(e), **({"error_kind": e.kind} if e.kind else {}))
        _ext, mime, _magic = result_format(job["service"], job["output"])
        job["result_path"] = path
        return self._finish(job, "done", timings=timings,
                            result={"content_type": mime, "bytes": os.path.getsize(path)})

    def _finish(self, job, state, **fields):
        job.update(state=state, finished=time.time(), **fields)
        self.store.save(job)
        self.store.drop_input(job["id"])
        if job.get("callback"):
            try:
                self.notify(job["callback"], public(job))
                job["callback_status"] = "sent"
            except Exception as e:                    # noqa: BLE001
                job["callback_status"] = f"failed: {e}"
            self.store.save(job)
        return job


def post_callback(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as resp:       # noqa: S310  (http(s) checked at submit)
        resp.read()
