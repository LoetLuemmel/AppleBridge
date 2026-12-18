"""
AppleBridge MCP Tools
Tool implementations for classic Mac development.
"""

import base64
import json
import os
import re
import struct
import sys
import time
from typing import Any, Dict, List, Optional

from .mac_connection import get_connection
# The per-call port (D-028 phase 4) comes from the module get_connection lives in, not from the import line above:
# a dozen test suites load this file by replacing exactly that line with a stub, and a stub knows no ports.
import contextlib  # noqa: E402
_conn_module = sys.modules.get(get_connection.__module__)
using_port = getattr(_conn_module, "using_port", None) or (lambda port: contextlib.nullcontext())
current_port = getattr(_conn_module, "current_port", None) or (lambda: int(os.environ.get("APPLEBRIDGE_CTRL_PORT", "9001")))

# host/ holds the stdlib-only macbinary helper; make it importable regardless of
# how the MCP server is launched (mirrors how host_server.py imports it flat).
_HOST_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "host")
if _HOST_DIR not in sys.path:
    sys.path.insert(0, _HOST_DIR)
import macbinary  # noqa: E402
import bridge_doctor  # noqa: E402  (stdlib-only host-side stack probes)
import guest_input  # noqa: E402  (real-mouse driving in guest coordinates)
import mpw  # noqa: E402  (build-step verification: the artefact is the oracle)
import loop_guard  # noqa: E402  (repetition made visible for a model-driven loop)
import guests as guest_table  # noqa: E402  (D-028: host/guests.conf, for the `guest` parameter)
import pump_probe  # noqa: E402  (is the target reading, before a no-reply send)
import aedesc  # noqa: E402  (AEDESC: event parameters as descriptor trees, object specifiers)
import aete  # noqa: E402  (an application's 'aete': its Apple Event vocabulary as data)
import aete_registry  # noqa: E402  (which programs on a guest are scriptable; ranged resource reads)
import aete_tools  # noqa: E402  (the registry as questions; a program's events as generated tools)
import aete_graph  # noqa: E402  (the knowledge graph across programs: concept, path, handoffs)
import osax_gen  # noqa: E402  (a Scripting Addition from a specification)
import app_analyzer  # noqa: E402  (what a program without a dictionary can still be made to do)
import c89_lint  # noqa: E402  (name the C99 habits MPW's 1994 compiler rejects)
import fb_export  # noqa: E402  (host-side framebuffer capture from a local Basilisk)
import guest_remote  # noqa: E402  (the same tools on a guest's own machine, over SSH)
import mon_session  # noqa: E402  (cxmon in a debug Basilisk: break points from the host)
import ios_screen  # noqa: E402  (a guest on a USB-attached iOS device: its screen over USB)
import dialog_frame  # noqa: E402  (a modal dialog opened by an input: notify, and say so in the reply)


def _ostype(value, default="????") -> bytes:
    """Coerce a 4-char type/creator string to exactly 4 space-padded bytes."""
    s = value if value else default
    if isinstance(s, bytes):
        return s[:4].ljust(4, b" ")
    return (s.encode("mac_roman", errors="replace") + b"    ")[:4]

# Tool definitions for MCP
TOOLS = [
    {
        "name": "mpw_execute",
        "description": """Execute a command in MPW/ToolServer on the classic Mac.

The raw escape hatch: the command is sent exactly as written and never
rewritten. That also means `status: 0` here says only that the Apple Event was
DELIVERED — an MPW tool's own exit status never crosses the bridge, and its
stderr stays inside ToolServer. `SC`, `Asm`, `Link`, `Rez` and `SetFile` print
nothing on success and nothing on failure, so an empty reply from one of them
is not evidence of anything. A `hint` field is attached when that applies.

To get a real answer, either verify the artefact (`Exists <path>`), or capture
diagnostics with MPW's `≥` operator — as TWO commands, never one line:

    SC file.c -o file.o ≥ err.txt        (one call)
    Catenate err.txt                     (the next call)

Both on one line comes back empty. Never `2>&1`; it crashes the shell. For a
compile, prefer `mac_compile`, which does all of this and judges by the object
file.

Use MPW syntax:
- Paths use : separator (e.g., "MeinMac:Folder:File.c")
- Common commands: Directory, Files, Echo, SC (compile), ILink (link)
- ToolServer returns stdout; MPW Shell replies empty (its output goes to the
  Worksheet window instead)

Examples:
- Directory - show current directory
- Files "MeinMac:Temp:" - list files
- Echo "hello" > "MeinMac:Temp:test.txt" - write file""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "MPW command to execute"
                },
                "timeout": {
                    "type": "integer",
                    "description": "Timeout in seconds (default: 30)",
                    "default": 30
                }
            },
            "required": ["command"]
        }
    },
    {
        "name": "mac_write_file",
        "description": """Write a text file to the Mac filesystem.

Path uses : separator (e.g., "MeinMac:Temp:myfile.c").
Content is converted to MacRoman with CR line endings.

Goes through the daemon's native WRITEFILE verb, so it needs no ToolServer
and multi-line content is safe. Returns the byte count actually sent, which
differs from len(content) when a character does not survive MacRoman.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Mac path (using : separator)"
                },
                "content": {
                    "type": "string",
                    "description": "File content to write"
                },
                "type": {
                    "type": "string",
                    "description": "4-char file type (default TEXT)"
                },
                "creator": {
                    "type": "string",
                    "description": "4-char creator (default 'MPS ', the MPW editor)"
                }
            },
            "required": ["path", "content"]
        }
    },
    {
        "name": "mac_read_file",
        "description": """Read a text file from the Mac filesystem.

Path uses : separator. Returns file content as string.
Uses MPW's Catenate command internally.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Mac path to read (using : separator)"
                }
            },
            "required": ["path"]
        }
    },
    {
        "name": "mac_list_files",
        "description": """List files in a Mac directory.

Returns detailed file listing including type, creator, size, and dates.
Path uses : separator and should end with : for directories.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Mac directory path (using : separator, ending with :)"
                }
            },
            "required": ["path"]
        }
    },
    {
        "name": "mac_find_files",
        "description": """Find files and folders by name, type or creator on a Mac volume — without ToolServer.

The daemon's FIND verb (0.8d86) runs the File Manager's catalog search
(PBCatSearch). On an AppleShare volume the SERVER searches (AFP FPCatSearch,
netatalk too) and only the matches cross the network — use this instead of
`Files -r … | Search` in mpw_execute, which reads every folder over the wire:
on 2026-12-16 that held the bridge for 240 s and dropped it, where FIND took
12–27 s for the whole AppleShare volume.

  root      volume ("AppleShare:") or a folder; a folder only filters the
            matches — the search itself is volume-wide, so a common name under
            a small folder still costs a whole-volume search
  name      part of the name, case-insensitive; may be empty when type or
            creator is given
  type, creator   four characters each (short codes are space-padded:
            "MPS"), restrict to files
  max       matches to report (default 200, at most 2000)

Returns `matches` (path, type, creator, size, modified; folders end in ':'
with type 'fldr'), `count`, and `complete` — false when the result was cut at
`max` (`truncated`) or by the daemon's 40 s limit (`partial`). A volume
without catalog search (the Unix: shared folder) answers with an error that
names TREE/F as the alternative.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": {"type": "string", "description": "Volume or folder to search, e.g. 'AppleShare:' or 'MeinMac:System Folder:'"},
                "name": {"type": "string", "description": "Part of the name, case-insensitive (empty: any name)"},
                "type": {"type": "string", "description": "Four-character file type, e.g. 'APPL' (optional)"},
                "creator": {"type": "string", "description": "Four-character creator, e.g. 'MSHE' (optional)"},
                "max": {"type": "integer", "description": "Most matches to report (default 200, at most 2000)"}
            },
            "required": ["root"]
        }
    },
    {
        "name": "mac_compile",
        "description": """Compile a C source file with MPW's SC, verified by the object file.

`success` means the object file is on disk afterwards — NOT that the command
returned 0. SC is silent on success and on failure, and its exit status cannot
cross the bridge, so the artefact is the only honest oracle.

Returns `verified` (was a check possible at all), `errors` and `warnings` from
the compiler's own diagnostics, and `remedies` — the project rule that applies
to a diagnostic, e.g. a source file with no TEXT type (the usual result of
Duplicate out of `Unix:`) names the `SetFile -t TEXT -c 'MPS '` fix.

When no object appeared, and only then, ToolServer is probed once: the
resulting `toolserver_alive` separates "ToolServer is gone" from "ToolServer is
alive and rejected your input".

Output defaults to source.o (foo.c -> foo.o). Passing -o inside `options` hides
the path from this tool, which then reports `verified: false` rather than
checking a guess.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_path": {
                    "type": "string",
                    "description": "Path to C source file (using : separator)"
                },
                "output_path": {
                    "type": "string",
                    "description": "Optional output path for object file"
                },
                "options": {
                    "type": "string",
                    "description": "Additional compiler options"
                },
                "lint": {
                    "type": "boolean",
                    "description": "Run the C89 pre-check before compiling "
                                   "(default true). Set false for the control "
                                   "arm of a with-lint/without-lint measurement; "
                                   "the value is echoed in the result, so the "
                                   "arm is readable from the trace afterwards."
                }
            },
            "required": ["source_path"]
        }
    },
    {
        "name": "mac_screenshot",
        "description": """Capture a screenshot of the emulated Mac screen.

Returns a base64-encoded PNG of the current desktop. Pass `region` as
[x, y, width, height] (screen pixels, origin top-left, screen is 1024x768) to
capture only that rectangle — the guest crops BEFORE the transfer (daemon
0.8d46+), so a dialog-sized region costs a fraction of a full frame on the
bridge, not just in the reply. Consecutive full-screen captures send only the
rows that changed (row delta), so the second look at an unchanged screen is
nearly free. The reply's `encoding` (raw/packbits/delta), `wire_bytes` and
`elapsed_ms` say what the capture cost on the guest->host leg.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "region": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "minItems": 4,
                    "maxItems": 4,
                    "description": "Optional crop [x, y, width, height] in screen pixels"
                }
            },
            "required": []
        }
    },
    {
        "name": "mac_fb_screenshot",
        "description": """Capture the guest screen from the LOCAL emulator process — zero bridge traffic.

The fb-export build of Basilisk II dumps the emulated framebuffer (pixels +
CLUT) host-side on request: 12-31 ms per frame against ~140 ms/look for the
bridge delta path, pixel-exact at guest depth, and it works even while a menu
or modal tracking loop starves the daemon. Unlike mac_host_screenshot this is
NOT a picture of the window — it is the framebuffer itself: exact pixels,
exact palette, unaffected by Retina scaling, occlusion, or Spaces. The target
consumers are high-frequency driver loops and video capture.

Requires the fb-export emulator build (macemu branch `fb-export`) running
locally; the published bundle does not carry the patch, and an unpatched
emulator is never signalled (the tool verifies the running binary first — the
signal would terminate an unpatched one). When the fb path is unavailable the
tool falls back to mac_screenshot over the bridge unless `fallback` is false;
the reply's `source` says which path answered ("fb-export" or "bridge") and
`fb_export_unavailable` carries the reason for a fallback.

NOTE: this captures the LOCAL Basilisk II window's guest — if the bridge is
currently serving a different machine (SheepShaver, the 2013 host, the SE/30),
the fb path and the bridge path show DIFFERENT screens. `region` is
[x, y, width, height] in guest pixels, cropped at decode (the dump is local,
so a crop only shrinks the reply, not the cost).

`save_path` writes the picture to a host file as well — for documentation and
lessons, where the shot is an artefact, not something to look at once.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "region": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "minItems": 4,
                    "maxItems": 4,
                    "description": "Optional crop [x, y, width, height] in guest pixels"
                },
                "fallback": {
                    "type": "boolean",
                    "description": "Fall back to mac_screenshot (bridge) when the "
                                   "fb path is unavailable (default true). Set "
                                   "false to fail fast in a timing-sensitive loop."
                },
                "save_path": {
                    "type": "string",
                    "description": "Also write the PNG to this absolute HOST path "
                                   "(folders are created). The reply then carries "
                                   "`saved` and leaves the image out unless "
                                   "`return_image` is true — a run of documentation "
                                   "shots should not pass every picture through the "
                                   "conversation."
                },
                "return_image": {
                    "type": "boolean",
                    "description": "With save_path: also return the image (default false)."
                }
            },
            "required": []
        }
    },
    {
        "name": "mac_toolbox_lookup",
        "description": """Look up a classic Macintosh Toolbox call in the Mac68k Reference API (THINK C 7 on System 7.6.1, 68K).

One call, three sources, under a pinned data version: the declaration THINK C 7
compiles against (header and line), the THINK Reference 2.0 entry (what the
call does: parameters, returns, notes, example) and the Inside Macintosh entry
(how it behaves in context — local vs global coordinates, event order, what to
call before and after), newest book first. Every name form resolves: the
headers' names (SetControlValue), THINK Reference's older names (SetCtlValue),
header macros (AddResMenu -> AppendResMenu), case; THINK Reference topic pages
resolve by title ("About the Alias Manager").

If the sources disagree: headers (what compiles) > THINK Reference > Inside
Macintosh CD (1994) > Inside Macintosh I-III (1985) — the answer states it.
Use it BEFORE writing a Toolbox call you are not sure of; quote the sentence
you rely on. Also answers result codes by name or number (`-43` -> fnfErr), a
constant's value (inButton = 10, from the header) and where Apple's Inside
Macintosh X-Ref index documents a routine, constant or record field. An empty
answer (`found: false`) means the name is unknown to all sources — most likely
invented; it is logged as a finding.
Reference: https://pit.390er.de/harness-tooling/mac68k-reference-api-endpoints-parameters-examples/""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string",
                         "description": "Toolbox call or topic title, e.g. TrackControl, SetControlValue, GetKeys, About the Alias Manager"},
                "format": {"type": "string", "enum": ["text", "json"],
                           "description": "text (default): one plain-text answer ready to read or quote; json: the structured record"},
                "platform": {"type": "string", "enum": ["68k", "ppc", "all"],
                             "description": "68k (default; System 7 on 68K). ppc/all add PowerPC-only material - not for the 68K guests"}
            },
            "required": ["name"]
        }
    },
    {
        "name": "mac_toolbox_search",
        "description": """Search the Mac68k Reference API when the call's NAME is not known.

All words must occur (case-insensitive). Returns THINK Reference entries
(name, summary, volume, page) and Inside Macintosh sections (book, chapter,
snippet), newest book first, at most `limit` per source. Follow up with
mac_toolbox_lookup on a name it finds. Example queries: "local coordinates
control", "check box value", "TextEdit idle", "color foreground".""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "words that must all occur"},
                "limit": {"type": "integer", "description": "max results per source (default 10, at most 100)"},
                "platform": {"type": "string", "enum": ["68k", "ppc", "all"], "description": "68k (default)"}
            },
            "required": ["query"]
        }
    },
    {
        "name": "mac_https_get",
        "description": """Fetch an https:// URL FROM THE GUEST — the classic Mac does the TLS itself.

Drives `httpsget`, a 68K application (Retro68 + Crypto Ancienne) that speaks
TLS 1.2/1.3 over the MacTCP driver API, verifies the server's certificate
chain against a built-in root bundle (13 public roots; subject checked against
the host name), performs an HTTP/1.0 GET and streams the response to a file.
This tool resolves the host name on the host side (the app takes an IP),
writes the request file, launches the app, waits for its log to carry this
request's nonce, and reads the response back.

Expect seconds, not milliseconds: on an emulated 68030 a verified TLS 1.3
handshake is 3–6 s (a HelloRetryRequest to P-521 plus three RSA verifies), a
P-256/X25519 handshake under a second; real hardware is slower again. The
reply carries the guest's own timings in ticks (60/s) so the cost is visible.

Redirects are NOT followed — a 3xx comes back as such with its Location. The
body is returned as text when the content type is text/* or JSON (decoded per
its charset), otherwise base64. A certificate that does not verify ends the
connection before any HTTP is sent: `success: false` with the guest's log.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "https:// URL to fetch (http:// is refused — that is what the proxy is for)"
                },
                "app_dir": {
                    "type": "string",
                    "description": "Guest folder holding the httpsget application and its request/response files (default MeinMac:TTLS:)"
                },
                "tls_version": {
                    "type": "string",
                    "description": "\"13\" (default) or \"12\""
                },
                "timeout": {
                    "type": "integer",
                    "description": "Seconds to wait for the guest to finish (default 90)"
                }
            },
            "required": ["url"]
        }
    },
    {
        "name": "launch_app",
        "description": """Launch a GUI application on the classic Mac and bring it to the FOREGROUND.

Uses the daemon's LAUNCH verb (Process Manager LaunchApplication). Unlike
mpw_execute via ToolServer, this actually foregrounds a GUI app.

Path uses : separator and points at the application file, e.g.
"MeinMac:MPW:FortPoC:FortPoC".

"Launched" only means the Process Manager accepted it. The tool then waits
`settle_seconds` (default 3) and reads the process list: `running`, `process`
and `front` say whether the program is still there and in front. One that
quits on its own at once comes back success: false with `quit_after_launch`
(Canvas 3.0's "Time Expired" did; a startup dialog still counts as running, so
look at the screen too). A failure carries `os_error` and its name
(-43 file not found, -1727 not an application, -108 not enough memory).

-1727 (not an application, e.g. a desk accessory such as the Chooser, type
`dfil`) is retried once through the Finder: an 'aevt/odoc' with the path as an
alias, sent without waiting for a reply. That opened the Chooser on PocketShaver
(2026-12-18). The reply then carries `via: "finder_odoc"` and `confirmed: false`:
the Finder accepted the event, nothing more - look at the screen.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Mac path to the application (using : separator)"
                },
                "document": {
                    "type": "string",
                    "description": "Optional Mac path of a document the app opens at launch (odoc in the launch parameters; daemon 0.8d47+). Use it for apps whose cold start is a modal file picker, e.g. a THINK C project."
                },
                "settle_seconds": {
                    "type": "number",
                    "description": "Seconds to wait before checking the program is still running (default 3; 0 = do not check)."
                }
            },
            "required": ["path"]
        }
    },
    {
        "name": "mac_type",
        "description": """Type text into the FRONT application on the classic Mac.

Injects keystrokes (keyDown/keyUp per character) into the OS event queue, which
the Process Manager delivers to whatever app is frontmost — e.g. one just
brought up with launch_app. Pairs with mac_screenshot to drive-and-verify a GUI.

Text only (no Command/Option/Shift modifiers — use mac_key for special keys).
Include a carriage return (\\r) to press Return. Bounded to 1024 chars/call.

secret: true for a password or any text that must not be logged — it is typed
the same way but shows as TYPES:*** in the host log and the daemon's console,
and the reply does not echo it (daemon 0.8d88+).""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "Characters to type into the front app"
                },
                "secret": {
                    "type": "boolean",
                    "description": "Mask the text in every log and the reply (passwords)"
                }
            },
            "required": ["text"]
        }
    },
    {
        "name": "mac_key",
        "description": """Press one key in the FRONT application on the classic Mac.

Injects a single keyDown/keyUp into the OS event queue — for keys mac_type can't
express as plain text (Return, Tab, Escape, the arrows, Delete, ...).

Give EITHER `key` (recommended) — a named special key or a single character — OR
the raw `char_code` (+ optional `key_code`). Named keys: return, enter, tab,
escape, space, delete, forwarddelete, left, right, up, down, home, end, pageup,
pagedown, help, f1..f12. Pass `modifiers` to hold Command/Shift/Option/Control —
e.g. ["command"]. For a menu command it's usually clearer to call mac_menu.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "key": {
                    "type": "string",
                    "description": "Named special key (return/tab/escape/left/right/up/down/delete/home/end/pageup/pagedown/f1..f12/...) or a single character. Preferred over char_code."
                },
                "char_code": {
                    "type": "integer",
                    "description": "Raw ASCII/MacRoman character code (alternative to `key`; e.g. 13 = Return)"
                },
                "key_code": {
                    "type": "integer",
                    "description": "Virtual key code — the PHYSICAL key. Optional: derived from the character by default. Only pass it to override (e.g. a non-US keyboard position)."
                },
                "modifiers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Modifier keys to hold: any of command/cmd, shift, option/alt, control/ctrl, caps (e.g. [\"command\"])"
                }
            },
            "required": []
        }
    },
    {
        "name": "mac_menu",
        "description": """Invoke a menu command. Two modes:

1) FRONT-app, by Command-key (`key`): selecting a menu item is a modal
   mouse-tracking loop inside the front app that a synthetic click can't drive,
   so the reachable path is the menu's KEYBOARD equivalent. This injects
   Command+<key> (add Shift/Option via `modifiers`), which the front app
   dispatches through MenuKey. `key` is the single character shown next to the
   item (read it off a screenshot): "Q" to Quit, "W" to close, "N" for New.
   Items with NO Command-key equivalent can't be reached this way.

2) BY NAME (`title` + `item`): journal-drives a menu on the DAEMON's OWN menu
   bar (Apple / Edit / View) — matching the menu title and the item by name (or item
   by 1-based index), then dispatching it. This is the ONLY way to reach a
   shortcut-LESS item, but it works only on the daemon's own menus: a background
   daemon's MenuSelect uses its own menu list and can't reach a front app
   (proven by the JPROBE spike). Use it for the daemon's own commands, e.g.
   title="Edit", item="Copy" (copies the Verbose log to the clipboard) or
   title="View", item="Show details" (View holds Show details / Ping /
   Console / Night mode since 0.8d53; before, they were under Edit). Reports the resolved menu id + selected item.

Give EITHER `key` OR (`title` and `item`).""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "key": {
                    "type": "string",
                    "description": "FRONT-app mode: single character of the menu item's Command-key equivalent (e.g. Q, W, N, S)"
                },
                "modifiers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Extra modifiers beyond Command (e.g. [\"shift\"] for a Cmd-Shift item). Command is always included."
                },
                "title": {
                    "type": "string",
                    "description": "BY-NAME mode: menu title on the daemon's own menu bar (e.g. \"Edit\"). Requires `item`."
                },
                "item": {
                    "type": "string",
                    "description": "BY-NAME mode: menu item name (e.g. \"Copy\", \"Show details\") or 1-based index. Requires `title`."
                }
            },
            "required": []
        }
    },
    {
        "name": "mac_menu_front",
        "description": """Drive the FRONT app's menu via the Route B global MenuSelect trap patch -- the one path that reaches a FOREIGN front application's shortcut-less menu (mac_menu's by-name mode drives only the daemon's OWN bar).

Orchestrates the proven pieces: MSINSTALL (adopt the boot INIT's global patch, found by heap scan) -> MSDRIVE (arm the patch to return the target on the next MenuSelect) -> host cliclick a menu-bar title (so the front app calls MenuSelect; the patch returns the item with NO tracking loop, no journal, no window reorder, so no host crash) -> MSREAD (confirm the interception fired).

Requirements & limits: the `ABMenuInit` boot extension must be installed and the guest rebooted (a trap patch is global ONLY when installed at startup; an app-installed one is process-local). Give `menu_id`/`item` (the target app's real menu id + 1-based item), or BY NAME: `program` + `name` (+ `title` when the name is ambiguous) - resolved from the program's own MENU resources (mac_app_analyze); a menu the program fills at run time (Font, Window) is not in the file. THE FINDER in front: `name` or `command` (program optional) is resolved from its fmnu (7.x) / fmn2 (8/9) resources to the RUN-TIME menu ids it dispatches (256 + bar position); Finder 7.x reads its live command table once (MEMREAD, cached). The host trigger uses `cliclick` + `osascript` with BasiliskII visible locally; on real hardware (a `hw` row) the trigger is the daemon's synthetic menu-bar click instead.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "program": {
                    "type": "string",
                    "description": "By name: the front program (path, creator code or file name) whose MENU resources resolve title/name to menu_id/item."
                },
                "title": {
                    "type": "string",
                    "description": "By name: the menu's title (optional unless the item name is ambiguous; 'apple' for the Apple menu)."
                },
                "name": {
                    "type": "string",
                    "description": "By name: the item's text; case and a trailing ellipsis are ignored."
                },
                "command": {
                    "type": "string",
                    "description": "Finder only: the item's 4-letter command from its fmnu/fmn2 resource ('abou' About, 'shcl' Show Clipboard, 'clos' Close, 'empt' Empty Trash). The reliable key where Finder 7.5 fills a name in at run time (About, Shut Down)."
                },
                "menu_id": {
                    "type": "integer",
                    "description": "The front app's real menu ID (numeric) to dispatch."
                },
                "item": {
                    "type": "integer",
                    "description": "1-based item index within that menu."
                },
                "menu_x": {
                    "type": "integer",
                    "description": "Guest x of a menu-bar title to click as the trigger (default 45; any title works -- the armed patch returns the target regardless of where clicked)."
                },
                "trigger": {
                    "type": "string",
                    "enum": ["host", "synthetic"],
                    "description": "How MenuSelect is provoked: host = cliclick on this Mac's emulator window (local Basilisk); synthetic = the daemon's CLICK in the menu bar (real hardware: no host pointer, and the armed patch needs none). A guest marked hw in guests.conf gets synthetic automatically."
                }
            },
            "required": []
        }
    },
    {
        "name": "mac_pointer",
        "description": """Drive the guest's REAL pointer with the virtual mouse: menus, window drags, scroll arrows, Finder drags.

On real hardware (SE/30, Duo, G4) there is no host mouse, and a synthetic mac_click cannot
reach anything that tracks the mouse itself (MenuSelect, DragWindow, TrackControl, a Finder
drag): those loops poll the pointer and the button, not the event queue. mac_pointer plays a
gesture from a VBL task inside the guest (daemon 0.8d67, PTRPLAY): one step per tick on the real
pointer, mouseDown/mouseUp on every button change, and it keeps playing while the front app
tracks. Works on emulators too. Waits until the gesture has finished (wait=false returns at once).

`actions`, in order (screen pixels, origin top-left):
  {"menu": [title_x, item_y]}         open a menu and choose the item at that height
                                       (Apple menu, About: [20, 30] on OS 9 / System 7)
  {"click": [x, y], "count": 2}       click; count 2 = double-click
  {"drag": [[x1, y1], [x2, y2]]}      window by its title bar, a Finder icon, a scroll thumb
  {"press": [x, y], "ticks": 60}      press and hold (a scroll arrow), then release
  {"move": [x, y]}, {"wait": ticks}
While the button is down the front app usually sits in a tracking loop that holds the whole
Mac: the bridge answers nothing until the release (the gesture itself plays on, it runs at
interrupt level). So a held button is capped at 10 s, and `stop` cannot cut a held press short.
At most 64 steps per gesture (the tool says when to split). Check the result by its effect
(mac_screenshot, mac_list_files), not by the reply. `stop`: true ends a running gesture and
releases the button. `steps`: raw [[ticks, x, y, button], ...] for exact control.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "actions": {"type": "array", "items": {"type": "object"},
                            "description": "Gesture actions, e.g. [{\"menu\": [20, 30]}] or [{\"drag\": [[800, 85], [800, 385]]}]"},
                "steps": {"type": "array", "items": {"type": "array", "items": {"type": "integer"}},
                          "description": "Raw steps [ticks, x, y, button] instead of actions; the last must release (button 0)"},
                "wait": {"type": "boolean", "description": "Wait until the gesture has finished (default true)"},
                "stop": {"type": "boolean", "description": "End a running gesture and release the button"}
            }
        }
    },
    {
        "name": "mac_click",
        "description": """Click at a point in the FRONT application on the classic Mac.

Moves the emulated mouse to (x, y) in global screen coordinates and posts a
mouse-down/up there, poking the low-memory button state so tracked controls
(buttons, checkboxes) register a real press. Pair with mac_screenshot to read a
dialog, then click its button. Coordinates are screen pixels (origin top-left;
the size is the guest's own: 1024×768 on the dev guests, 1112×834 on
PocketShaver on the iPad).

MENUS: a click cannot open a menu - there is no press held for MenuSelect to
track (docs/INPUT_MODIFIERS_AND_MENUS.md, FoxPro). Use mac_pointer with
{"menu": [title_x, item_y]}: it presses on the title, glides to the item and
releases there. Seen again 2026-12-18 on PocketShaver (Mac OS 9.0.4, whose
menus are otherwise "sticky"): a click on the Apple menu under Word 4 opened
nothing; mac_pointer opened its About box.

Pass `count` = 2 for a double-click (open a Finder item, select a word) or 3 for
a triple-click. Pass `modifiers` for a shift-click (extend a selection) or
command-click (multi-select).""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "description": "Horizontal screen coordinate (pixels)"},
                "y": {"type": "integer", "description": "Vertical screen coordinate (pixels)"},
                "count": {"type": "integer", "description": "Click count: 1 (default), 2 = double-click, 3 = triple-click"},
                "modifiers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Modifier keys to hold during the click: command/cmd, shift, option/alt, control/ctrl (e.g. [\"shift\"])"
                }
            },
            "required": ["x", "y"]
        }
    },
    {
        "name": "mac_status",
        "description": """Report AppleBridge liveness — instead of the opaque "Mac not connected".

Surfaces state the host and daemon already track, and answers even when the
daemon is down (so you can tell WHICH layer is broken):
  - host_server_running — is the host control port reachable
  - daemon_connected     — does the host have a live daemon socket
  - daemon_responding    — did the daemon answer a STAT this call
  - toolserver_running   — is ToolServer ('MPSX') alive (mpw_execute needs it)
  - idle_seconds / missed_heartbeats — link freshness
  - daemon_busy / busy_seconds / busy_command — a command holds the daemon
    link right now; the status is answered without it (daemon_responding is
    then false by construction, not a hang)
  - link_id ("<epoch>:<n>") — identifies THIS daemon link. It changes on every
    reconnect, and across a host-server restart too. Everything else here
    (uptime, rx, tx, err) is cumulative for the daemon PROCESS and continues
    unchanged through a redial, so link_id is the only field that answers "is
    this still the connection my long-running work started on?" Capture it
    before slow work and compare afterwards; a different value means whatever
    was in flight was orphaned.
  - rx_count / tx_count / err_count — daemon counters (err = STATUS != 0 responses)
  - last_latency_ms / uptime_seconds — last command's RX->TX time; daemon uptime

Diagnostic shortcut: daemon_connected but not toolserver_running => commands
will come back empty; daemon not connected => the bridge/emulator is down.""",
        "inputSchema": {"type": "object", "properties": {}, "required": []}
    },
    {
        "name": "mac_host_click",
        "description": """Click the guest's REAL mouse — for controls synthetic clicks cannot reach.

Menus, Standard File lists and other modal tracking loops POLL the hardware
pointer, so mac_click (which sets the low-memory mouse for an instant) never
reaches them. This moves the host's own cursor instead. LOCAL emulator only — a
remote guest has no host cursor to borrow.

Coordinates are GUEST coordinates: take a mac_screenshot, read the pixel
position of the target off that image, and pass it here unchanged — the capture
IS the guest framebuffer, so its pixels map 1:1.

Refuses rather than acts when the point lies outside the emulated screen, or
when the emulator cannot be brought to the front; either would put the click
into another application. Brings the emulator forward and restores the previous
front app afterwards.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "description": "Guest X (from a mac_screenshot image)"},
                "y": {"type": "integer", "description": "Guest Y (from a mac_screenshot image)"},
                "count": {"type": "integer", "description": "Clicks at that point (2 = double-click)"},
                "keep_front": {"type": "boolean", "description": "Leave the emulator frontmost instead of handing focus back. Saves ~0.7 s on EVERY following gesture (measured 2026-08-04: 1.85 s -> 1.16 s), because handing focus back means the next gesture must take it again. Use for a RUN of gestures; the last one should omit it, or the host machine stays on the emulator."},
                "modifiers": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Held during the click: cmd, shift, option/alt, control/ctrl"
                }
            },
            "required": ["x", "y"]
        }
    },
    {
        "name": "mac_host_menu",
        "description": """Pull down a menu with the REAL mouse: press on the title, release on the item.

The only reliable way to drive a menu in an arbitrary front app: MenuSelect is a
tracking loop that polls the hardware pointer, and mac_menu's Command-key path
only works for items that HAVE a shortcut.

Both points are GUEST coordinates read off a mac_screenshot. Issued as ONE
gesture — press, drag, release in a single motion. There is deliberately no
"open the menu and look around" mode: a menu left open blocks the guest's event
loop, which starves the background daemon and drops the bridge for ~30 s. So
the item's position must be known BEFORE the call (from an earlier capture of
that menu, or the app's known layout). For a menu bar title the tool looks once
more afterwards: if the title is still highlighted (the release was lost - seen
twice on 2026-12-01) it releases the button at the item and says
`released_open_menu`.

SUBMENUS: pass `via`, the points the pointer rests on between title and item,
in order — typically the parent item, then a point inside the submenu on the
parent's row. A straight drag to a submenu item crosses other parent rows and
opens THEIR submenus. Read the submenu's layout first with
`host/guest_input.py menushot <title_x> <title_y> --over <parent>`.

LOCAL emulator only. Refuses if any point is off-screen.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "via": {"type": "array", "maxItems": 4,
                        "items": {"type": "array", "items": {"type": "integer"},
                                  "minItems": 2, "maxItems": 2},
                        "description": "Waypoints [[x, y], ...] in guest coordinates, rested on in order before the item (~400 ms each) — the path into a submenu, e.g. [[340,139],[490,139]]"},
                "title_x": {"type": "integer", "description": "Guest X of the menu title in the menu bar"},
                "title_y": {"type": "integer", "description": "Guest Y of the menu title (~9 for the menu bar)"},
                "item_x": {"type": "integer", "description": "Guest X inside the dropped-down item"},
                "item_y": {"type": "integer", "description": "Guest Y of the item"},
                "keep_front": {"type": "boolean", "description": "Leave the emulator frontmost instead of handing focus back. Saves ~0.7 s on EVERY following gesture (measured 2026-08-04). Use for a RUN of gestures; the last one should omit it."}
            },
            "required": ["title_x", "title_y", "item_x", "item_y"]
        }
    },
    {
        "name": "mac_host_screenshot",
        "description": """Capture the guest screen HOST-side — works while the daemon is blocked.

mac_screenshot streams the framebuffer from the daemon, so it returns nothing
precisely when a modal dialog or an open menu owns the machine — which is when
a picture is most needed. This grabs the emulator's window from the host
instead, so it answers regardless.

Use mac_screenshot normally (it is the guest's own framebuffer, unaffected by
host window stacking); reach for this one when the bridge is stalled or the
guest is inside a tracking loop. `region` is [x, y, w, h] in guest coordinates.

LOCAL emulator only — except a guest whose guests.conf row has `usb=<UDID>`
(PocketShaver on an iPad, 2026-12-18): then the iOS device's own screen is
taken over USB (~5 s, the QuickTime road), scaled by `screen=<W>x<H>` to guest
coordinates. The reply says `via: usb`. Note the emulator window must be
visible — an obscured window captures whatever covers it.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "region": {
                    "type": "array", "items": {"type": "integer"},
                    "description": "Optional crop [x, y, width, height] in guest coordinates"
                }
            },
            "required": []
        }
    },
    {
        "name": "mac_host_type",
        "description": """Type on the host's REAL keyboard into the guest — where mac_type does not arrive.

mac_type/mac_key post synthetic keystrokes into the guest's event queue, and some
applications never see them: in the THINK Project Manager's Standard File dialog
ten typed characters came back "Typed" and the name field stayed EMPTY
(2026-12-01). This presses the host's own keys (cliclick) with the emulator in
front, so the guest gets real key-down events — the same path a person takes.

`text` (printable ASCII, up to 256 characters) is typed first, then `key` is
pressed (return, enter, tab, space, backspace = delete, forwarddelete, left,
right, up, down, home, end, pageup, pagedown — sent as System Events key codes,
because cliclick's named keys never reached Basilisk II, 2026-12-01). A classic
TextEdit field does not understand home/end/pageup/pagedown: it inserts them
as a character (an empty box) — use them only where the app handles them. `modifiers` are held around both — that is how a
Mac makes characters beyond ASCII: π is text "p" with modifiers ["option"].
Non-ASCII text is refused rather than typed wrong. Esc is never pressed: it is
the operator's stop key — use mac_key escape.

The guest receives PHYSICAL keys: its own keyboard layout decides the character,
so verify a typed field with a screenshot, never by this reply. Standard File's
type-to-select works this way too (text "Sym", key "enter" opens the folder).
LOCAL emulator, or a remote guest with an ssh row in guests.conf.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Printable ASCII typed first (max 256)"},
                "key": {"type": "string", "description": "Then press this key: return, enter, tab, space, backspace (= delete), forwarddelete, left, right, up, down, home, end, pageup, pagedown"},
                "modifiers": {"type": "array", "items": {"type": "string"},
                              "description": "Held around text and key: cmd, shift, option/alt, control/ctrl"},
                "keep_front": {"type": "boolean", "description": "Leave the emulator frontmost afterwards (saves ~0.7 s on the next gesture of a run; the last one should omit it)."}
            },
            "required": []
        }
    },
    {
        "name": "mac_host_move",
        "description": """Move the guest's REAL mouse pointer to a guest point — without clicking.

For clean screenshots (park the pointer away from the window being captured)
and for hover states that track the hardware pointer. Guest coordinates, read
off a screenshot like every other mac_host_* tool; refuses a point outside the
emulated screen. LOCAL emulator, or a remote guest with an ssh row in guests.conf.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "description": "Guest X"},
                "y": {"type": "integer", "description": "Guest Y"},
                "keep_front": {"type": "boolean", "description": "Leave the emulator frontmost afterwards."}
            },
            "required": ["x", "y"]
        }
    },
    {
        "name": "mac_appletalk_browse",
        "description": """List the AppleTalk entities the classic Mac can see — headless, no Chooser.

This is the Chooser's list (file servers, printers, other Macs) obtained via an
NBP name lookup in the daemon. It needs neither ToolServer nor GUI driving: the
Chooser's own list is built by a modal tracking loop a background daemon cannot
reach, and opening it host-side means taking over the real mouse.

  entity_type — NBP type. Default "AFPServer" (what the Chooser's AppleShare
                icon shows). Others: "LaserWriter", "Workstation", or "=" for
                every type on the network.
  zone        — AppleTalk zone; default "*" (this Mac's own zone, which on a
                single-zone network is the whole network).
  name        — entity name; default "=" (all names of that type).

Returns `entities`, each with name / type / zone / address (net.node.socket).
Takes ~3 s: NBP always runs its full retry window before it can answer.

An empty list means nothing answered; AppleTalk being switched off is reported
as an explicit error instead, since the two call for very different fixes.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "entity_type": {
                    "type": "string",
                    "description": "NBP entity type (default \"AFPServer\"; \"=\" for all types)"
                },
                "zone": {
                    "type": "string",
                    "description": "AppleTalk zone (default \"*\" = this Mac's own zone)"
                },
                "name": {
                    "type": "string",
                    "description": "Entity name to match (default \"=\" = all names)"
                }
            },
            "required": []
        }
    },
    {
        "name": "bridge_doctor",
        "description": """Diagnose the WHOLE stack in one call — use this the moment anything looks down.

mac_status only sees the control port and the daemon link, so every deeper
cause reports identically as "not connected". This probes the layers beneath
and, because it runs host-side in this process, it still answers when the host
server itself is dead:

  - launchd job (loaded / absent / explicitly disabled)
  - listening sockets :9000 / :9001, plus the guest's OBSERVED peer IP
  - whether the configured host address is the default-route interface's own
    address (on a second NIC it splits the MACNAT return path and freezes the
    emulator; it is never an alias, D-027)
  - BasiliskII / SheepShaver and the etherhelpertool child (dead helper =>
    the guest has no NIC at all)
  - the emulator's "ether" backend vs. the intended one (slirp still passes
    TCP, so the bridge looks fine — but it drops AppleTalk, so the Chooser
    finds no AppleShare server, and bulk throughput falls ~80 %)

Returns `verdict` (ok/info/warn/error), a ranked `findings` list where each
entry carries a literal `fix` command, the raw `probes`, and a preformatted
`text` report. Also merges mac_status when the control port is reachable.""",
        "inputSchema": {"type": "object", "properties": {}, "required": []}    },
    {
        "name": "mac_build",
        "description": """Build a 68K project on the Mac in ONE verified call.

Folds the multi-step MPW recipe — SC compile (each .c, stderr via the safe '≥'
redirect) -> Link -> optional Rez -> SetFile -> verify-by-artifact — into a
single tool that returns structured pass/fail and parsed diagnostics. Verifies
by checking the artifact exists (a long Link can return -1712 yet still succeed),
not by status code.

project_dir is a Mac path to the folder holding the .c sources (trailing ':'
optional). By default every .c in it is compiled; pass `sources` to choose. On
failure the result names the stage (compile/link/rez) and the offending file's
errors. Set `run` to launch the result (foreground) afterwards.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_dir": {"type": "string", "description": "Mac path to the project folder (holds the .c files)"},
                "app_name": {"type": "string", "description": "Output app name (default: last path component of project_dir)"},
                "sources": {"type": "array", "items": {"type": "string"}, "description": "Specific .c files to compile (names or full paths); default = all .c in project_dir"},
                "libraries": {"type": "array", "items": {"type": "string"}, "description": "Link libraries (default: Interface.o, MacRuntime.o, StdCLib.o)"},
                "rez_file": {"type": "string", "description": "Optional .r resource file to Rez onto the output (e.g. a SIZE resource)"},
                "file_type": {"type": "string", "description": "4-char file type for SetFile (default APPL)"},
                "creator": {"type": "string", "description": "4-char creator for SetFile (default ????)"},
                "model": {"type": "string", "description": "Link memory model (default far)"},
                "run": {"type": "boolean", "description": "Launch the built app (foreground) after a successful build"}
            },
            "required": ["project_dir"]
        }
    },
    {
        "name": "mac_send_apple_event",
        "description": """Send an arbitrary Apple Event to a scriptable app and return its reply.

Generalises the bridge beyond ToolServer: address any running app by 4-char
creator, with a 4-char event class + event id and an optional text direct
object, and harvest the reply text. Examples:
  - DoScript to ToolServer:  target='MPSX', class='misc', id='dosc', direct_object='Files'
  - Quit an app:             target='ttxt', class='aevt', id='quit'
  - Run an AppleScript-aware app's custom verb, etc.

4-char codes shorter than 4 are space-padded (Mac convention, e.g. 'MPS '). The
target app must be running. Returns the reply in `reply`.

WAITING IS A CHOICE, AND IT COSTS THE GUEST. System 7 schedules cooperatively:
while the daemon waits for a reply, an application that is not yielding holds
the whole machine, bridge included. Read the target's vocabulary first
(`mac_app_terminology`) — if the event declares its reply
'null', as KAHL/RUN and KAHL/MAKE do, pass expect_reply=false and nothing can
block. Otherwise wait_seconds bounds it (default 30, max 180).

OBJECTS, RECORDS, LISTS (daemon 0.8d69): `parameters` sends EVERY parameter as a
descriptor, in the notation of Apple's AEBuild — the way to reach the object
model (get/set/count/make/close on an application's windows, documents ...)
and any event whose direct parameter is not text (THINK C's KAHL/MAKE wants an
'obj '). The reply then comes back as a descriptor too: `reply` in the same
notation, `reply_value` as plain JSON (records as objects, an object specifier
with "_type": "obj ").
A handler's OTHER reply parameters (daemon 0.8d84) come as `reply_params`: THINK Project
Manager answers KAHL/MAKE in CMPD (compiled?) and CERR (file, line, message per error),
not in '----' - send MAKE with CFLG:long(4) so a rewritten file is read from disk.
  get text of window "Notes":   class='core', id='getd', parameters=
    '----':obj{want:type(prop), form:prop, seld:type(ctxt),
               from:obj{want:type(cwin), form:name, seld:"Notes", from:null()}}
  count windows:                class='core', id='cnte', parameters=
    '----':null(), kocl:type(cwin)
  make a window:                class='core', id='crel', parameters=
    kocl:type(cwin), prdt:{pnam:"Notes", ctxt:"Hello"}
Notation: "text", 12, true, [list], {record}, obj{typed record}, type(cwin) /
enum(name) / a bare code (= enumerated), null(), long(v) / qdrt([..]) to coerce
(a list -> rectangle is AppleScript's {left, top, right, bottom}),
TYPE(«hex») raw bytes; codes shorter than 4 are space-padded, quote odd ones:
'c@#!'. Forms: name, indx (seld = a number, -1 = last), prop (seld = type(code)).
Read the target's 'aete' for its classes and property codes first (mac_app_terminology:
its `example` per event is a ready template for `parameters`).""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_creator": {"type": "string", "description": "4-char creator of the target app (e.g. MPSX, ttxt)"},
                "event_class": {"type": "string", "description": "4-char event class (e.g. misc, aevt, core)"},
                "event_id": {"type": "string", "description": "4-char event id (e.g. dosc, quit, getd)"},
                "direct_object": {"type": "string", "description": "Optional text direct object (e.g. a script or property spec)"},
                "parameters": {"type": "string", "description": "Instead of direct_object: every parameter as AEBuild-like text, e.g. '----':obj{want:type(cwin), form:indx, seld:1, from:null()} (object specifiers, records, lists, typed values; daemon 0.8d69). The reply comes back decoded."},
                "expect_reply": {"type": "boolean", "description": "False = send kAENoReply and return at once (correct when the aete says reply 'null'; cannot block the guest). Default true."},
                "wait_seconds": {"type": "number", "description": "How long the DAEMON may block waiting for the reply, 1-180. Default 30 (interactive). Ignored when expect_reply is false."}
            },
            "required": ["target_creator", "event_class", "event_id"]
        }
    },
    {
        "name": "mac_app_terminology",
        "description": """Read a classic Mac application's Apple Event vocabulary from its 'aete' resource.

What an application can be TOLD to do (events, with the parameter types a caller
must build), what it can be ASKED about (classes, properties - read-only or r/w -
and elements with their key forms) and the values its enumerations allow. Read it
BEFORE mac_send_apple_event: it turns guessing codes into reading them, and needs
no screen, no mouse and the application need not be running.

Each event comes with `code` ('class/id' for mac_send_apple_event), `reach`
('aesend' = a text direct object is enough, 'aedesc' = needs `parameters`) and
`example`: the REQUIRED parameters in mac_send_apple_event's `parameters`
notation, with placeholders ("…", 0, type(cwin), obj{...}) to fill in - a
template, not a call to send as it stands.

Classes and elements are THIS application's objects only: `count windows` sent
to the Finder counts Finder windows, not the screen (dev2019, 2026-12-09: 0, with
AppleBridge's console open). For what is on screen use mac_screenshot; for what
runs, PROCLIST or the Finder's `prcs` elements.

The aete describes an interface; it does not prove the handler exists or
behaves as declared (THINK C's KAHL/MAKE built without its 'required' direct
parameter, 2026-08-05). No 'aete' = not scriptable: drive it by input instead.
`full=false` (default) keeps the answer small; `full=true` adds descriptions,
the direct/reply/named parameter detail and comparison operators. `suite`
narrows to one suite (name or 4-char code).""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Mac path of the application (or extension) file, e.g. 'MeinMac:THINK C:THINK Project Manager'"},
                "creator": {"type": "string", "description": "Instead of path: the program's 4-char creator (e.g. MACS = Finder). Running -> asked with Get AETE; otherwise found in this guest's mac_app_catalog."},
                "dynamic": {"type": "string", "enum": ["auto", "always", "never"], "description": "Ask the RUNNING program (Get AETE) - auto (default): when the file carries 'scsz' or only a creator is given; always; never (the file only)."},
                "full": {"type": "boolean", "description": "Also descriptions and per-parameter detail. Default false."},
                "suite": {"type": "string", "description": "Only this suite (name or 4-char code)."}
            },
            "required": []
        }
    },
    {
        "name": "mac_app_catalog",
        "description": """Which programs on a guest are scriptable: a catalog of their Apple Event terminology.

Walks a volume (LISTDIR) and looks into every application, Finder extension,
scripting addition (osax), system extension, control panel and desk accessory
through its resource MAP (READFILE/R, daemon 0.8d71 - a few KB per file). Each
program found is listed with its kind - 'aete' (its own terminology), 'aeut'
(the standard terminology of a scripting component) - its suites and counts of
events and classes, `scsz` when it loads terminology at RUN time (its file may
say less than the running program: ask it with mac_app_terminology
creator=...), and `running`.

Answers are cached per guest (~/.applebridge/terminology/); a file whose size
and date are unchanged is not read again, so a second call is fast.
refresh=true reads everything. Default root: the daemon's home volume; give
roots (e.g. ["AppleShare:"]) for another. The System folder alone took 25 s
(98 files, dev2019). Then mac_app_terminology(path=...) for the detail of one.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "roots": {"type": "array", "items": {"type": "string"}, "description": "Folders or volumes to walk, e.g. ['MeinMac:'] or ['AppleShare:Programme:']. Default: the daemon's home volume."},
                "refresh": {"type": "boolean", "description": "Read every file again instead of the cached answers. Default false."},
                "max_depth": {"type": "integer", "description": "Folder levels below each root. Default 8."},
                "max_folders": {"type": "integer", "description": "Stop after listing this many folders (and say so). Default 3000."},
                "include_unscriptable": {"type": "boolean", "description": "Also list programs without terminology. Default false."}
            },
            "required": []
        }
    },
    {
        "name": "mac_aete_query",
        "description": """Ask the registry of a guest's scriptable programs - answered on the host, no guest needed.

Reads the cache mac_app_catalog and `host/tools/aete_dbf.py collect` keep in
~/.applebridge/terminology/ (one per guest). Questions:
  programs          every scriptable program (filter with `term`): events, classes, copies
  who_understands   programs with an event or class whose code or name is `term` ('core/getd', 'get data', 'cwin')
  object_model      one `program`'s classes: properties (settable?), elements and by which key forms
  shared_classes    programs declaring the class `term` (code or name) - the join across programs
  script_doors      programs taking a script as text (Do Script misc/dosc and the like)
The knowledge graph across programs (docs/AETE_KNOWLEDGE_GRAPH.md):
  concept           one class across programs by code - its local names (FileMaker's "layout" is
                    everyone's 'ctbl' table), what it contains, where it sits, how each program reaches it
  path              in `program`, application -> the class `term`, as a JSON object reference ready
                    for mac_ae_call (FileMaker cell: document > database > layout > cell)
  handoffs          what `program` can hand to the program `term`: (A's event returns T, B's event takes
                    T), readers into writers first, each marked declared / one side open / open
A program is named by creator code, path, or part of its name. A running program's own
vocabulary (Get AETE, kept by mac_ae_call) replaces its file's. Next step: mac_ae_call.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "question": {"type": "string", "enum": ["programs", "who_understands", "object_model",
                                                        "shared_classes", "script_doors", "concept", "path",
                                                        "handoffs"]},
                "term": {"type": "string", "description": "Event/class code or name, a name filter for `programs`, the target class for `path`, the receiving program for `handoffs`."},
                "program": {"type": "string", "description": "For object_model and path: the program; for handoffs: the sending one. Creator code, path or part of the name."}
            },
            "required": ["question"]
        }
    },
    {
        "name": "mac_app_analyze",
        "description": """What a program WITHOUT a dictionary can still be made to do (2,159 of 2,514
applications on dev2019 have no 'aete': SimpleText, ResEdit, Photoshop 2.5/3.0, Note Pad...).
Reads, without running it: SIZE (does it receive Apple Events at all?), 'aedt' (MacApp's
event -> command table: events it handles undeclared), MENU/MBAR (every command a user can
choose, with menu id, item number and Command key). probe=true (program RUNNING) sends a
nonsense control event, then only events that cannot act without a direct object (get, set,
count, exists, do script...) and reports which it handles though it declares none - never
open/quit/close/save/print/create/delete: Note Pad quit after an odoc. A control event that
times out stops the probe (busy, or deaf whatever SIZE says - ResEdit). Then call a menu
command by name with mac_menu_front(program, title, name), or its Command key with mac_menu.
Compressed menus need Unicorn (the MCP server has it).
observe_seconds=N (program NOT running; daemon 0.8d82, ABCore layout 4) launches it under the
ABCore recorder with the Apple Event Manager hook and joins what the files declare with what it
DID: handlers installed (declared, undeclared, declared-but-never), events received and sent,
menus/dialogs/code loaded, windows. No probe event is sent. Act on it meanwhile (mac_menu_front,
mac_send_apple_event) to see more; it is left running.""",
        "inputSchema": {"type": "object", "properties": {
            "program": {"type": "string", "description": "Path, creator code or file name (catalog lookup; the startup volume's copy first)."},
            "probe": {"type": "boolean", "description": "Probe the RUNNING program for handled events (default false)."},
            "menus": {"type": "boolean", "description": "Include the menus (default true)."},
            "refresh": {"type": "boolean", "description": "Read the file again instead of the cached analysis."},
            "observe_seconds": {"type": "number", "description": "Launch it and observe for N seconds (declared vs observed; 0 = no)."}
        }, "required": ["program"]}
    },
    {
        "name": "mac_binary_patch",
        "description": """Patch a COPY of any program on the guest (legacy PoC P6, D-036). Reads `src` (both
forks), applies `edits` and writes the result to `dest`; the original is never written, and every patch is
recorded in mac/legacy_poc/manifest.json (the original's and the result's SHA-256, the edits, guest, date).
An edit: {"code": <CODE id>, "offset": "0x...", "old": "<hex>", "new": "<hex>"} - offsets as code_map /
m68k_disasm print them (past the segment header); `new` as long as `old`. {"code": n, "append": "<hex>"} adds a
code cave at the segment's end and returns its offset (branch to it from an in-place edit). Other resources:
{"type": "STR ", "id": n, "rsrc_offset": k, "old", "new"}. Refused: `old` not matching (another version, or
patched already), a length change in place, dest = src, CODE 0. Emulator guest first; a wrong patch can crash it.""",
        "inputSchema": {"type": "object", "properties": {
            "src": {"type": "string", "description": "Mac path of the program (read only)."},
            "edits": {"type": "array", "items": {"type": "object"}, "description": "The edits, applied in order."},
            "dest": {"type": "string", "description": "Mac path of the patched copy (must differ from src)."},
            "why": {"type": "string", "description": "One line for the record: what the patch fixes."},
            "record": {"type": "boolean", "description": "Append the record to the manifest (default true)."}
        }, "required": ["src", "edits", "dest"]}
    },
    {
        "name": "mac_osax_build",
        "description": """Generate, build and check a Scripting Addition (osax) on the guest - a new Apple Event
command every program on the Mac understands, from a specification (host/osax_gen.py).

`spec`: name (file, <= 31 chars), command (AppleScript words), class and id (4 chars each),
desc, direct {type, desc, optional}, named [{name, keyword, type, desc, optional}], result
{type, desc}, includes (extra headers), and body: the C body of
  static OSErr Run(const OsaxArgs *in, OsaxResult *out, StringPtr msg)
with in->direct / in-><named field> and in->has_<field>, out->value, PAppend/PAppendNum for
Pascal strings; return errAEEventFailed and fill msg for an error the script reads. Types:
TEXT (Str255), long, bool. C89 (MPW SC): declarations first. Everything else is generated:
main FIRST (the Apple Event Manager enters at byte 0 - lesson 10's silent bug), no globals,
the aete from the same spec, unknown parameters refused (-1715). Built with MPW via ToolServer;
checked where MPW says nothing: the resource, main at offset 0, the aete read back.
install=true copies it into Scripting Additions; it loads at the next restart (mac_reboot).""",
        "inputSchema": {"type": "object", "properties": {
            "spec": {"type": "object", "description": "The osax specification (see the description)."},
            "folder": {"type": "string", "description": "Build folder on the guest (default MeinMac:AppleBridge Osax:)."},
            "install": {"type": "boolean", "description": "Copy it into Scripting Additions (loads at the next restart)."}
        }, "required": ["spec"]}
    },
    {
        "name": "mac_ae_call",
        "description": """Call any scriptable program's Apple Event by its OWN terms - no codes, no mac_app_enable.

`program` is a name, creator code or path from the registry (mac_app_catalog); `event` is the
event's name as the program's dictionary spells it ("count", "get", "make", "do script"), its
code ("core/cnte") or a generated tool's name. `args` maps argument names to values: the
direct object as "direct", named parameters by their name ("each", "with data") or keyword.
Object references are JSON - {"class": "record", "index": 1, "of": {...}}, "every": true,
"name": ..., "whose": {"element": {"class": "cell", "name": "City"}, "=": "Munich"}, or
{"property": "name", "of": {...}} - ONE selector per reference (a whose already means every
matching one) - resolved against the program's own vocabulary; enums by name (for `set`, by
the property's own type). A FILE argument (alias, FSSpec) is a full Mac path, "MeinMac:Folder:Name";
the guest resolves it (daemon 0.8d77) - or notation file("...")/alias("..."). run, open, print and
quit work for every program, declared or not; open/print take a path or a list of paths. Types
and required arguments are checked on the host before anything is sent; a refusal lists the
event's arguments, an unknown or ambiguous event lists the events. Versions sharing one creator
(Toast 3 and 4) are told apart by the one that is running.
dry_run=true builds the event and returns it without sending. The program must be running
(launch_app). An event its file does not declare is looked up in what the RUNNING program
answers to Get AETE (the Finder's real vocabulary lives there); `vocabulary` in the reply says
which was used. For a program used again and again, mac_app_enable gives typed tools instead.""",
        "inputSchema": {"type": "object", "properties": {
            "program": {"type": "string", "description": "Program name, creator code or path (registry)."},
            "event": {"type": "string", "description": "Event name (\"count\"), code (\"core/cnte\") or a generated tool's name."},
            "args": {"type": "object", "description": "Arguments: \"direct\" plus named parameters by name or keyword."},
            "wait_seconds": {"type": "number", "description": "Reply wait (default 30 s with a declared reply, 5 s without; at most 180)."},
            "dry_run": {"type": "boolean", "description": "Build and return the event without sending it."},
            "live": {"type": "string", "enum": ["auto", "always", "never"], "description": "Use the RUNNING program's own vocabulary (Get AETE): auto = when the file's lacks the event (the Finder's file has 13 events, the running Finder 34), always, or never."}
        }, "required": ["program", "event"]}
    },
    {
        "name": "mac_app_enable",
        "description": """Turn one scriptable program's terminology into MCP tools of its own (phase 4 of the aete roadmap).

Each event of the program's 'aete' becomes a tool `<alias>_<event>` (e.g.
filemaker_count, filemaker_get_data) with the aete's description and an input
schema from the declared types: text, integers, booleans, enumerations as enums,
classes by name, objects as JSON references -
  {"class": "record", "index": 1, "of": {"class": "layout", "index": 1, "of": {"class": "database", "index": 1}}}
  {"class": "record", "every": true, "of": ...}   {"class": "field", "name": "Ort", "of": ...}
  {"class": "record", "whose": {"element": {"class": "cell", "name": "Ort"}, "=": "Muenchen"}, "of": ...}
  {"property": "name", "of": ...}
or aedesc notation as a string. A call becomes mac_send_apple_event to the program
(it must be running: launch_app). The client is told the tool list changed; a
client that does not listen sees the tools on its next tools/list. An enabled program
is remembered (~/.applebridge/terminology/enabled.json) and its tools come back
when the server restarts; disable=true removes them and forgets it. Needs the program in the registry (mac_aete_query).""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "program": {"type": "string", "description": "Creator code, path, or part of the program's name."},
                "alias": {"type": "string", "description": "Tool prefix (default: the first word of the name)."},
                "disable": {"type": "boolean", "description": "Remove this program's tools instead. Default false."}
            },
            "required": ["program"]
        }
    },
    {
        "name": "mac_clipboard_get",
        "description": """Read the classic Mac's clipboard (the scrap).

Default: the 'TEXT' scrap, returned as text. Basilisk II mirrors this scrap with
the host pasteboard, so it doubles as a host<->guest text side-channel.

type='PICT' (daemon 0.8d74): the picture on the clipboard - what Photoshop,
ResEdit or any other program copied - saved to host_path (default
~/.applebridge/clipboard/clip-<time>.pict, a PICT file with its 512-byte header)
plus a PNG beside it to look at (`png`). The PNG shows the picture's bitmap; a
picture drawn only from lines or text gets `png_note` instead. Other 4-character
types are saved as raw bytes. Works on real hardware and remote guests too: the
bytes travel over the bridge, not through a host pasteboard.""",
        "inputSchema": {"type": "object", "properties": {
            "type": {"type": "string", "description": "Scrap type: TEXT (default), PICT, or another 4-character type."},
            "host_path": {"type": "string", "description": "Where to save a non-TEXT scrap on the host."}
        }, "required": []}
    },
    {
        "name": "mac_clipboard_set",
        "description": """Set the classic Mac's clipboard (the 'TEXT' scrap) to `text`.

After this, the guest can Paste the text anywhere. Under Basilisk II the host
server also puts the plain text on the HOST pasteboard: the emulator's own
guest<->host mirror wrote RTF it could not read back, so a front application's
GetScrap came up empty (measured 2026-08-30); a plain string on the host
pasteboard is what its GetScrap hook imports correctly.

host_path (daemon 0.8d74): put a PICTURE on the clipboard instead - a .pict file
as it is, or a .png/.jpg/.gif turned into an 8-bit PICT in the Mac's system
palette (host/tools/pict_encode.py). The guest can then Paste it into any program
that takes pictures. type names another 4-character scrap type for raw bytes.
Since 0.8d74 neither text nor picture is held to the old ~8 KB limit; on an older
daemon a text over 8 KB is refused rather than cut.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Text to place on the Mac clipboard"},
                "host_path": {"type": "string", "description": "A host file to put on the clipboard instead: a picture (.pict/.png/.jpg/.gif) or raw bytes"},
                "type": {"type": "string", "description": "Scrap type for host_path: PICT (default for images) or another 4-character type."}
            },
            "required": []
        }
    },
    {
        "name": "mac_put_file",
        "description": """Copy a BINARY file from the host to the classic Mac, preserving both forks.

Unlike mac_write_file (text only, via Echo), this streams a real binary file
including its RESOURCE fork — so it can deploy a runnable 68K application (whose
CODE lives in the resource fork), an image, or any resource file.

If host_path is a MacBinary file (e.g. a Retro68 .bin), its forks + type/creator
are used automatically. Otherwise the host file is the data fork; pass type and
creator (4-char codes, e.g. APPL/Add5) to make a launchable app, and an optional
resource_path for a separate resource fork.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "host_path": {"type": "string", "description": "Path to the file on the host"},
                "mac_path": {"type": "string", "description": "Destination Mac path (: separator)"},
                "type": {"type": "string", "description": "4-char file type (e.g. APPL, TEXT). Ignored if host_path is MacBinary."},
                "creator": {"type": "string", "description": "4-char creator code (e.g. Add5). Ignored if host_path is MacBinary."},
                "resource_path": {"type": "string", "description": "Optional host file whose bytes become the resource fork (flat-input case)."}
            },
            "required": ["host_path", "mac_path"]
        }
    },
    {
        "name": "mac_get_file",
        "description": """Copy a file FROM the classic Mac to the host, preserving both forks.

Pulls the data fork, resource fork, and type/creator. By default writes the data
fork to host_path and, when a resource fork is present, also writes a re-deployable
MacBinary alongside it (format='macbinary' forces a .bin, format='data' forces raw
data-fork only).""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mac_path": {"type": "string", "description": "Source Mac path (: separator)"},
                "host_path": {"type": "string", "description": "Destination path on the host"},
                "format": {"type": "string", "description": "auto | data | macbinary (default: auto)"}
            },
            "required": ["mac_path", "host_path"]
        }
    },
    {
        "name": "mac_restart_toolserver",
        "description": """(Re)launch ToolServer on the classic Mac.

ToolServer is what actually executes mpw_execute / mac_compile commands; if it
crashes or is quit, commands come back empty or as 'no-ToolServer/MPW' and the
bridge looks hung. This relaunches it via the LAUNCH verb (no ToolServer needed
to do so) and verifies with an Echo. Default path MeinMac:MPW:ToolServer.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Mac path to ToolServer (default MeinMac:MPW:ToolServer)"}
            },
            "required": []
        }
    },
    {
        "name": "mac_verbose_log",
        "description": """Read the daemon's on-screen Verbose console log over the bridge.

Returns the monitor window's rolling text ring (the last ~60 lines: command lines,
their output, and the AE trace) as plain text — the reliable way to see what the
daemon logged. Prefer this over mac_screenshot for reading the log: the monitor
window is fragile to scroll and a screenshot only catches one screen-full. Pass
max_bytes (>0) to fetch only the last N bytes.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "max_bytes": {"type": "integer",
                              "description": "If >0, return only the last N bytes of the log (default: whole ring)"}
            },
            "required": []
        }
    },
    {
        "name": "mac_reboot",
        "description": """Restart the emulated classic Mac (System 7).

Sends the Finder restart Apple Event — the programmatic equivalent of
Special > Restart. Use it to re-activate a freshly built/swapped daemon without a
manual reboot. The bridge connection drops; the watchdog brings the daemon back
up on boot.

The tool then WAITS (wait_seconds, default 150) and reports success only when a
NEW daemon process is back on a new link (mac_status: a new link_id, a fresh
uptime). An accepted request is not a restart: a program that refuses to quit
cancels it ("did not go down"), and a guest that goes down and does not return
in time says so too. wait_seconds=0 reports the request only.

A guest whose row in host/guests.conf carries `restart=shutdown` (the odroid-c2
container: a warm restart hangs it) is REFUSED here — use mac_shutdown, after which
its supervisor cold-starts it. `force: true` overrides that, for when you know why.""",
        "inputSchema": {"type": "object", "properties": {
            "force": {"type": "boolean", "description": "Restart even a guest marked restart=shutdown in host/guests.conf. Default false."},
            "wait_seconds": {"type": "number", "description": "How long to wait for the new daemon to connect. Default 150; 0 = do not wait."}
        }, "required": []}
    },
    {
        "name": "mac_shutdown",
        "description": """Cleanly power off the emulated classic Mac (System 7).

The daemon triggers the Shutdown Manager (ShutDwnPower) in-process — the equivalent
of Special > Shut Down. It flushes the disk volumes and powers the machine off, so
under Basilisk II the emulator then quits on its own. Use this to stop the guest —
NEVER hard-kill the emulator process, which risks an unclean HFS unmount and a
corrupted disk image.

Unlike mac_reboot, the daemon does NOT come back: the machine is off, and the bridge
connection drops for good until the emulator is launched again. The connection
dropping mid-shutdown is expected, not an error. The tool waits (wait_seconds,
default 60) until the link is down and reports success only then; a daemon still
connected means the shutdown was cancelled (a program refused to quit).""",
        "inputSchema": {"type": "object", "properties": {
            "wait_seconds": {"type": "number", "description": "How long to wait for the link to go down. Default 60; 0 = do not wait."}
        }, "required": []}
    },
    {
        "name": "mac_mem_read",
        "description": """Read the classic Mac's memory, read-only (daemon 0.8d78, legacy PoC P1, docs/LEGACY_POC.md).

For code and data that are in no file: a jump table after its segments loaded, a
stack, a handle's block, the ROM. `address` is a number, a hex string ("$904",
"0x1A2B00") or a low-memory global by name - CurrentA5, CurApName, MemTop,
ROMBase, BufPtr, ApplZone, SysZone, TheZone, Ticks, CurStackBase, ExpandMem -
which reads the global itself (deref=true reads where it points). Up to 16 KB
per call (4 KB per bridge round trip). disassemble=true adds 68k disassembly
(host/m68k_disasm.py) with the read address as base.

Only RAM (Gestalt's RAM size; MemTop is not the top of RAM under System 7) and the ROM are read; any other address is refused by the
daemon before it is touched - on a real 68030 a read of an empty slot is a bus
error. A 24-bit master pointer (high byte = flags) must be stripped first:
strip24=true does that. Nothing is written and nothing stops the machine (D-035).""",
        "inputSchema": {"type": "object", "properties": {
            "address": {"description": "Number, hex string ($/0x) or a low-memory global's name.", "type": ["integer", "string"]},
            "length": {"type": "integer", "description": "Bytes to read, 1..16384. Default 64."},
            "deref": {"type": "boolean", "description": "Read the 4-byte pointer at `address` and then read where it points. Default false."},
            "strip24": {"type": "boolean", "description": "Mask the address (after deref) to 24 bits. Default false."},
            "disassemble": {"type": "boolean", "description": "Add 68k disassembly of the bytes. Default false."}
        }, "required": ["address"]}
    },
    {
        "name": "mac_trace",
        "description": """Trace what a classic Mac program DOES: its Toolbox calls, recorded inside the guest (daemon 0.8d80, legacy PoC P3).

Needs the ABCore extension (mac/abcore/, installed in the guest's Extensions and booted).
It head-patches eleven traps at boot and records nothing until armed; armed, every call of
an armed trap leaves one entry in a 1024-entry ring - ticks, trap, CurrentA5 (the calling
program's A5 world), return address, three arguments - and goes on to the real trap
unchanged. Nothing stops the machine (D-035).

Traps (names for `traps`): NewWindow, NewCWindow, DisposeWindow, GetNewDialog,
GetResource (only DLOG/ALRT/MENU/CODE), MenuSelect, Pack8 (every Apple Event Manager
call, named by its selector: AEInstallEventHandler, AEProcessAppleEvent, AESend, ...),
ExitToShell, SysError, NewHandle and NewPtr (these two only while an A5 filter is set).
LIMIT: after boot the System replaces Pack8, ExitToShell and SysError with its own code
(the AE Manager, the Process Manager), so those three record almost nothing yet -
Apple Event calls of a program are NOT observable through mac_trace (docs/LEGACY_POC.md).

Actions:
- status: is ABCore there, what is armed, counters.
- arm: arm `traps` (default: all but NewHandle/NewPtr); `a5` also sets the filter.
  With `app` (a Mac path) it LAUNCHES that program and traces only it: GetResource alone
  is armed for the launch, the program's A5 is taken from its first CODE loads, the
  filter is set to it, then `traps` are armed. The launch itself is then in the ring.
- disarm: record nothing (the patches stay, transparent).
- filter: record only the process whose A5 is `a5` (0 = every process). Read a program's
  A5 off its entries (every entry carries it) - not from mac_mem_read("CurrentA5"), which,
  read by the daemon, is always the daemon's own A5.
- read: entries after `from_seq` (default 0), at most `max` (default 64, max 128), oldest
  first, decoded; `next_from` continues. A full ring overwrites its oldest entries; `dropped`
  counts every overwrite, read or not - a LOST entry shows as a gap in `seq`.""",
        "inputSchema": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["status", "arm", "disarm", "filter", "read"], "description": "Default status."},
            "traps": {"type": "array", "items": {"type": "string"}, "description": "For arm: trap names, or [\"all\"]."},
            "a5": {"description": "For filter/arm: an A5 value (number or hex string); 0 = every process.", "type": ["integer", "string"]},
            "app": {"type": "string", "description": "For arm: launch this program (Mac path) and trace only it."},
            "from_seq": {"type": "integer", "description": "For read: return entries with a sequence number above this. Default 0."},
            "max": {"type": "integer", "description": "For read: at most this many entries (1..128). Default 64."}
        }, "required": []}
    },
    {
        "name": "mac_crash_report",
        "description": """Analyse a crash in a classic Mac program with no debugger attached (daemon 0.8d81, legacy PoC P4).

Needs the ABCore extension booted (layout version 3). Its exception handler takes bus error,
address error, illegal instruction, zero divide, CHK and TRAPV (vectors 2-7), and while
armed writes a 1 KB record into one of two slots: registers, the exception frame, 192 bytes
of stack, 64 bytes of code around the PC, the program's name and A5, its jump table and the
A6 chain. Then the system's own handling goes on unchanged (bomb, "unexpectedly quit").
The daemon copies each record to Preferences:AppleBridge Crashes: as well.

Actions:
- status: crash count, what is armed, which vectors lead to the handler (`hooked`, one bit per
  vector number: FC = all of 2-7).
- arm: set bit 11 (keeps any trace bits). Arming also re-points every vector something else
  took over after boot - the Process Manager takes 2-5 - so ARM BEFORE the crash.
- disarm: clear bit 11 (the handler then only passes exceptions on).
- read: the newest record (or `seq`), decoded: exception, CPU, program, PC, `fault_pc`
  (on a 68020/030 a zero divide's frame names the instruction), registers, frame. With the
  program's CODE - `app` (its Mac path, fetched) or `app_file` (a MacBinary on this host) -
  also `where`: segment, offset, routine and the instructions there, and `callers` from the
  A6 chain. When the PC lies in a trap or the ROM, the first caller inside the program is the
  place to look.
- clear: read the newest record and mark it read.

LIMITS: under Basilisk II the CPU raises no address error (an odd jump runs on into whatever
is there) and no bus error; those two classes show only on real hardware. A program that ends
without a CPU exception (out of memory, ExitToShell) leaves no record - mac_trace shows its
last calls.""",
        "inputSchema": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["status", "arm", "disarm", "read", "clear"], "description": "Default read."},
            "seq": {"type": "integer", "description": "For read: this crash number instead of the newest (while a slot still holds it)."},
            "app": {"type": "string", "description": "For read: Mac path of the crashed program; its CODE is fetched for `where`."},
            "app_file": {"type": "string", "description": "For read: host path of the program (MacBinary or resource fork)."}
        }, "required": []}
    },
    {
        "name": "mac_set_clock",
        "description": """Set the classic Mac's clock to this host's time (daemon 0.8d75).

The Mac keeps LOCAL time and no time zone, so the tool sends the host's local
time as seconds since 1 January 1904; the daemon calls SetDateTime (no
ToolServer). Reports how far the guest was off before (`drift_seconds`, guest
minus host). read_only=true only reads and compares. Use it when a guest's
files come out dated 1904 (lost PRAM, the Duo 2026-11-22) or after a long
pause; it also sets years past 2019, which System 7's control panels refuse.
For REAL hardware: under Basilisk II the guest clock is the host's clock, and
SetDateTime refuses any other time with clkWrErr (-86) - read_only shows the
drift there, which should be ~0.
A `seconds` value sets that exact time instead of the host's.""",
        "inputSchema": {"type": "object", "properties": {
            "read_only": {"type": "boolean", "description": "Only read the guest clock and report the drift. Default false."},
            "seconds": {"type": "integer", "description": "Set this Mac time (seconds since 1904-01-01, local) instead of the host's."}
        }, "required": []}
    },
    {
        "name": "mac_update_daemon",
        "description": """Self-update the running AppleBridge daemon, over the bridge.

Replaces the running daemon binary without a manual Shift-boot / Finder swap and
without ToolServer. The installer can't do this — it copies, and the OS locks the
running file — but the daemon can RENAME itself (renaming an open file is allowed),
so this stages the new binary beside it and has it rename the staged copy into
place. Steps: stage host_path (a fork-aware MacBinary of the new daemon, e.g. from
mac_get_file) as '<install>/AppleBridge new', then send SWAPSELF.

It does NOT reboot. After it returns success, call mac_reboot so the watchdog
launches the new binary, then verify the daemon's vers. mac_dir defaults to the
daemon's reported install folder (mac_status home=). A guest marked
`restart=shutdown` in host/guests.conf is activated with mac_shutdown instead (its
supervisor cold-starts it); the result's `next` then says so.

SMALL MACS (32 MB and less, e.g. a PowerBook Duo, an SE/30): the installer sized the
running daemon (SIZE 0, 1,000 K on 12 MB), and the swap replaces that file. So the tool
first reads the installed daemon and copies its SIZE 0 sizes into the new binary when
they were set on purpose (result: 'memory_carried'); a never-sized daemon keeps the
built-in size ('memory_note'). If that was not possible and the new binary asks for
more than the daemon runs in now, the result carries 'memory_warning': relay it to the
user and have them set the size in Get Info on the Mac BEFORE calling mac_reboot.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "host_path": {"type": "string", "description": "Host path to the new daemon binary (fork-aware MacBinary, e.g. produced by mac_get_file)"},
                "mac_dir": {"type": "string", "description": "Mac install folder holding the running daemon (default: the daemon's reported home=)"},
                "staged_name": {"type": "string", "description": "Staging leaf name in that folder (default 'AppleBridge new'); must be '<daemon name> new'"},
                "carry_size": {"type": "boolean", "description": "Copy the installed daemon's memory setting (SIZE 0) into the new binary when it was sized on purpose (installer profile or Get Info). Default true."}
            },
            "required": ["host_path"]
        }
    },
    {
        "name": "run_applescript",
        "description": """Run AppleScript on the HOST (macOS) via osascript.

This drives the *host*, not the guest — most usefully the BasiliskII emulator
window: e.g. type the AppleShare password at boot (keystroke "pit" then Return),
raise/activate the window, etc. It does NOT run AppleScript inside System 7.
First use may require Accessibility/Automation permission for the MCP process.

Example to type the boot password:
  tell application "System Events"
    set frontmost of process "BasiliskII" to true
    delay 0.5
    keystroke "pit"
    key code 36
  end tell""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "script": {"type": "string", "description": "AppleScript source to run on the host"}
            },
            "required": ["script"]
        }
    },
    {
        "name": "mac_generate_compilable",
        "description": """pass@k for classic-Mac C: generate k candidate continuations from the
trained model (Xavier ollama `qwen-dialect`) and compile each on the guest with the real
compiler, returning the FIRST that compiles. This is the practical form of the measured
pass@k lift (+8: greedy pass@1 37/88 -> pass@5 45/88): one greedy sample is often "just
missing", and a few temperature samples recover a compilable version.

Attempt 1 is greedy (temperature 0), attempts 2..k use `temp`. Each candidate is trimmed to
its last complete unit and gated by SC (mpw) or THINK C (think, via the guest GUI); the loop
STOPS at the first pass. `item_id` (a guest path like the eval keys) lets the gate copy that
file's companion headers from the mounted CDs, so project-fragment prefixes resolve.

Returns `success` (a candidate compiled), `compiled_source` (the full prefix+unit, only when
success), `attempt` (which try compiled), and `attempts_log` (per-try pass/fail). Ties up the
guest for the duration (k compiles), so it is heavier than a single mac_compile.""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_prefix": {
                    "type": "string",
                    "description": "The C source prefix to continue. If it lacks a "
                                   "/* @dialect ... */ first line, one is added from `dialect`."
                },
                "dialect": {
                    "type": "string",
                    "enum": ["think", "mpw"],
                    "description": "Which compiler judges: think = THINK C 7, mpw = MPW SC."
                },
                "k": {"type": "integer", "description": "Number of candidates to try (default 5)"},
                "temp": {"type": "number", "description": "Sampling temperature for attempts 2..k (default 0.8)"},
                "item_id": {
                    "type": "string",
                    "description": "Optional guest path of the original file, so the gate resolves "
                                   "its companion headers from the mounted source volumes."
                }
            },
            "required": ["source_prefix", "dialect"]
        }
    },
    {
        "name": "mac_debug",
        "description": """EXPERIMENTAL - Debug the guest at machine level: break in, break points, registers, memory, 68K disassembly.

Experimental until it has diagnosed one real hang or crash faster than the
usual routine (screenshots, logs, rebuilds); expect rough edges.

Drives cxmon inside a debug build of Basilisk II (macemu branch `cxmon`, x86_64)
on THIS Mac. The monitor runs in the emulator, not in the guest, so a stopped
guest stays inspectable — but while it is stopped the AppleBridge daemon is
stopped too, and bridge tools do not answer. Use mac_fb_screenshot to see the
screen; it works in a debug session.

The session boots an APFS CLONE of the local guest's disk (never the image
itself) with slirp and the JIT off. `start` therefore refuses while any
emulator runs: shut the guest down with mac_shutdown first. It pauses this
Mac's hang/dialog watchdogs for the session; `stop` restores them and deletes
the clone.

Actions:
- start [disk] [app]: boot the clone (default: the boot disk in ~/.basilisk_ii_prefs); ~60 s to
  the Finder. `app` (a MacBinary file on the host) is put into the clone's Startup Items first,
  and the clone's other Startup Items are moved aside (keep_items: true keeps them) - otherwise
  the AppleBridge watchdog starts too and pushes the app under test into the background.
- where: the routine at the PC and a backtrace along the A6 frame chain. Each address is named
  from the MacsBug names compiled into the code (Retro68 keeps them by default; MPW and THINK C
  only with the option). Without names: the routine's start (the LINK A6 below the address) and
  the offset into it, plus - where the program calls it through the jump table, as THINK C does -
  its slot, `JSR $0C3A(A5)`, the number every call site in the disassembly carries. ROM addresses
  are marked ROM; first frames may be a trap patch.
- break: stop the 68K now (SIGINT) and return the registers.
- cmd <command>: one cxmon command while stopped, e.g. `regs`, `m $16a $16e`
  (hex dump), `i $910 $91b` (ASCII; $910 = CurApName), `d68 $2e890 $2e8a0`
  (disassemble), `ba $2e890` / `bi` / `br 0` (break points). Numbers are hex
  with a `$`. Commands that reach the host (shell, files, `o`) are refused.
- break_trap <trap>: break point where the dispatcher jumps for a trap
  (`WaitNextEvent`, `_SysBeep`, `0xA9C8`): reads the dispatch table ($400 OS,
  $E00 Toolbox) — so a patched trap breaks at its first patch, which is what a
  call reaches.
- continue: resume the guest.  wait [timeout]: block until a break point hits.
- status / stop.

Limits: names only where the binary carries MacsBug names; x86_64 hosts only (the arm64 CPU core has
no break-point hooks).""",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string",
                           "enum": ["start", "break", "cmd", "where", "break_trap", "continue", "wait", "status", "stop"]},
                "command": {"type": "string", "description": "for cmd: one cxmon command"},
                "trap": {"type": "string", "description": "for break_trap: trap name or A-line word"},
                "disk": {"type": "string", "description": "for start: host path of the disk image to clone"},
                "app": {"type": "string", "description": "for start: host path of a MacBinary application to put into the clone's Startup Items, so it launches at boot"},
                "bridge": {"type": "boolean", "description": "for start: keep the guest's own network so its daemon connects and the bridge tools work in the session (default: slirp, no bridge)"},
                "keep_items": {"type": "boolean", "description": "for start with app: keep the clone's other Startup Items (default: moved aside, so only the app under test launches)"},
                "timeout": {"type": "number", "description": "for wait (default 30 s) and cmd (default 10 s)"},
                "keep_clone": {"type": "boolean", "description": "for stop: keep the cloned disk"}
            },
            "required": ["action"]
        }
    }
]

# D-028 phase 4: one MCP server for every guest. Every tool that reaches a guest takes an optional `guest` - a row
# name of host/guests.conf - and talks to that guest's host-server instance for this one call; omitted, it talks to
# this server's own guest (APPLEBRIDGE_CTRL_PORT), exactly as before. The reference lookups reach no guest.
NO_GUEST_PARAM = {"mac_toolbox_lookup", "mac_toolbox_search"}
GUEST_PARAM = {
    "type": "string",
    "description": "Which guest: a name from host/guests.conf (e.g. dev2019, mbp2013, claudia). Omitted: this "
                   "server's own guest. Tools that act on this Mac's own screen, mouse or stack are refused for a "
                   "guest on another machine.",
}
for _t in TOOLS:
    if _t["name"] not in NO_GUEST_PARAM:
        _t["inputSchema"].setdefault("properties", {})["guest"] = GUEST_PARAM


def _mpw_execute_hint(command: str, stdout) -> Optional[str]:
    """What this particular command is about to be misread as, if anything.

    Both cases below cost a session a day on 2026-08-02, and both are decidable
    from the bytes the caller just sent — no extra round trip.
    """
    if mpw.redirect_and_read_on_one_line(command):
        return ("The stderr redirect and the read-back are on one command line; "
                "that returns empty (measured). Send them as two commands: "
                "first `<tool> … ≥ file.err`, then `Catenate file.err`.")
    tool = mpw.silent_tool(command)
    if tool and not (stdout or "").strip():
        return (f"`{tool}` prints nothing on success and nothing on failure, and "
                "STATUS:0 only means the Apple Event was delivered — the tool's "
                "own exit status never crosses the bridge. Verify with "
                "`Exists <artifact>`, or capture with `≥ file.err` plus a "
                "SEPARATE `Catenate`, or use mac_compile/mac_build, which do both.")
    return None


def mpw_execute(command: str, timeout: int = 30) -> Dict[str, Any]:
    """Execute MPW command and return result."""
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {
                "success": False,
                "status": -1,
                "output": None,
                "error": "Mac not connected. Make sure AppleBridge daemon is running on Mac and connected."
            }

        status, stdout, stderr = conn.send_command(command, timeout=float(timeout))

        result = {
            "success": status == 0,
            "status": status,
            "output": stdout if stdout else "(no output)",
            "error": stderr if stderr else None
        }
        # This is the raw escape hatch, so the command is never rewritten — a
        # tool that silently edits the line you typed is the same class of trap
        # we are closing. A hint costs nothing and arrives when it is true.
        hint = _mpw_execute_hint(command, stdout)
        if hint:
            result["hint"] = hint
        return result
    except Exception as e:
        return {
            "success": False,
            "status": -1,
            "output": None,
            "error": str(e)
        }


def mac_write_file(path: str, content: str, type: str = "TEXT",
                   creator: str = "MPS ") -> Dict[str, Any]:
    """Write a text file via the daemon's native WRITEFILE verb.

    This used to be `Echo '<content>' > '<path>'` through ToolServer, and that
    could not write a file with more than one line in it. A CR inside the
    quoted argument ends the whole ToolServer script: the redirect never runs,
    every later command in the same request is dropped, and ToolServer still
    answers STATUS:0 — so the tool reported success, having done nothing.
    `bytes_written` was `len(content)`, the length of what was ASKED, so it
    agreed. Measured 2026-07-29: a two-line write vanished, and the `Echo done`
    chained after it vanished with it.

    The native verb has none of that in the path — no shell, no quoting, no
    ToolServer at all, so this also works on a guest that has none. It is the
    same transport `mac_put_file` uses; the only thing added here is the text
    conversion the old docstring already promised: UTF-8 -> MacRoman, LF -> CR.
    """
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "path": path, "error": "Mac not connected"}

        # Normalise CRLF/LF to the Mac's CR, then encode. Done in this order so
        # a file that already has CRs (round-tripped off the guest) is not given
        # a doubled line ending.
        text = content.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r")
        data = text.encode("mac_roman", errors="replace")

        cmd = "WRITEFILE:" + ":".join((
            base64.b64encode(path.encode("mac_roman", errors="replace")).decode("ascii"),
            _ostype(type, "TEXT").hex(),
            _ostype(creator, "MPS ").hex(),
            base64.b64encode(data).decode("ascii"),
            base64.b64encode(b"").decode("ascii"),      # no resource fork
        ))
        status, stdout, stderr = conn.send_command(cmd, timeout=120.0)

        return {
            "success": status == 0,
            "path": path,
            # The bytes actually put on the wire, not len(content): the two
            # differ whenever a character does not survive MacRoman.
            "bytes_written": len(data),
            "type": _ostype(type, "TEXT").decode("mac_roman", errors="replace"),
            "creator": _ostype(creator, "MPS ").decode("mac_roman", errors="replace"),
            "error": stderr if status != 0 else None
        }
    except Exception as e:
        return {
            "success": False,
            "path": path,
            "error": str(e)
        }


def mac_read_file(path: str) -> Dict[str, Any]:
    """Read a text file from the Mac through the daemon's native READFILE verb.

    It used to run `Catenate '<path>'` and trust `status == 0` — which says only
    that the Apple Event was delivered. `Catenate` on a file that does not exist
    writes its complaint to stderr, where it stays inside ToolServer, and answers
    with nothing. So a MISSING file came back as

        {"success": true, "content": ""}

    A false POSITIVE, and worse than the false negative found in `mac_compile`
    the same day: "I read it, it is empty" for something that is not there.
    Measured 2026-08-05 by the parallel session, and the distinction it destroys
    is exactly the one a caller needs — "nothing to do" versus "wrong path". Its
    local model then invented a filename its OWN previous tool result had ruled
    out, read the invention, and reported on it. No prompt prevents that; only a
    tool that says "not there" instead of "empty".

    READFILE fails cleanly (the daemon answers a non-zero status), needs no
    ToolServer at all, and returns the bytes rather than ToolServer's rendering
    of them. Text is decoded from MacRoman and CR is normalised to LF, mirroring
    what `mac_write_file` does on the way in.
    """
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "path": path, "error": "Mac not connected"}

        status, stdout, stderr = conn.send_command("READFILE:" + path, timeout=120.0)
        if status != 0:
            # The hint is APPENDED, not used as a fallback. The daemon really
            # does answer "READFILE failed", so `stderr or <hint>` would drop
            # the pointer in exactly the case it is needed — which is how the
            # first version of this repair was written, and what its own test
            # caught.
            said = stderr or f"READFILE failed (status {status})"
            return {
                "success": False,
                "path": path,
                "content": None,
                "error": f"{said} — the file may not exist; check with "
                         f"mac_list_files",
            }

        data = macbinary.decode(base64.b64decode(stdout))["data"]
        text = data.decode("mac_roman", errors="replace").replace("\r", "\n")
        return {"success": True, "path": path, "content": text, "bytes": len(data)}
    except Exception as e:
        return {
            "success": False,
            "path": path,
            "content": None,
            "error": str(e)
        }


def _parse_listdir(stdout: str) -> list:
    """Parse the daemon's native LISTDIR output: one tab-separated line per
    entry — name<TAB>type<TAB>creator<TAB>size<TAB>modSecs (Mac epoch seconds)."""
    import datetime
    epoch = datetime.datetime(1904, 1, 1)
    files = []
    for line in stdout.replace('\r', '\n').split('\n'):
        if not line:
            continue
        parts = line.split('\t')
        if len(parts) < 5:
            continue
        name, ftype, creator, size, modsecs = parts[:5]
        try:
            modified = (epoch + datetime.timedelta(seconds=int(modsecs))).strftime("%Y-%m-%d %H:%M")
        except (ValueError, OverflowError):
            modified = modsecs
        files.append({"name": name, "type": ftype, "creator": creator,
                      "size": size, "modified": modified})
    return files


def _parse_find(stdout: str) -> Dict[str, Any]:
    """Parse the daemon's FIND reply: LF rows path<TAB>type<TAB>creator<TAB>size
    <TAB>modSecs, then one summary line `# <n> matches, <calls> calls, <ticks>
    ticks[, truncated (max)][, PARTIAL (time limit)]`."""
    import datetime
    epoch = datetime.datetime(1904, 1, 1)
    matches, summary = [], ""
    for line in (stdout or "").replace('\r', '\n').split('\n'):
        if not line:
            continue
        if line.startswith("# "):
            summary = line[2:]
            continue
        parts = line.split('\t')
        if len(parts) < 5:
            continue
        path, ftype, creator, size, modsecs = parts[:5]
        try:
            modified = (epoch + datetime.timedelta(seconds=int(modsecs))).strftime("%Y-%m-%d %H:%M")
        except (ValueError, OverflowError):
            modified = modsecs
        try:
            size = int(size)
        except ValueError:
            pass
        matches.append({"path": path, "type": ftype, "creator": creator,
                        "size": size, "modified": modified})
    m = re.search(r"(\d+) calls, (\d+) ticks", summary)
    return {"matches": matches, "count": len(matches), "summary": summary,
            "truncated": "truncated" in summary, "partial": "PARTIAL" in summary,
            "complete": bool(summary) and "truncated" not in summary and "PARTIAL" not in summary,
            "calls": int(m.group(1)) if m else None,
            "seconds": round(int(m.group(2)) / 60.0, 1) if m else None}


def _find_request(root: str, name: str = "", type: str = "", creator: str = "",
                  max: Optional[int] = None) -> str:
    """The FIND wire request. Fields are TAB-separated because a Mac path may
    hold any character but ':' — and a TAB or line break inside a field would
    split it, so those are refused rather than sent."""
    fields = [root or "", name or "", type or "", creator or ""]
    for f in fields:
        if any(c in f for c in "\t\r\n"):
            raise ValueError("a FIND field must not contain a tab or a line break")
    if len(name or "") > 31:
        raise ValueError("name: at most 31 characters (a Mac file name is 31)")
    for label, v in (("type", type), ("creator", creator)):
        if v and len(v) > 4:
            raise ValueError(f"{label}: four characters at most, got {v!r}")
    if max is not None:
        fields.append(str(int(max)))
    while len(fields) > 2 and fields[-1] == "":
        fields.pop()
    return "FIND:" + "\t".join(fields)


def mac_find_files(root: str, name: str = "", type: str = "", creator: str = "",
                   max: Optional[int] = None) -> Dict[str, Any]:
    """Find files by name/type/creator with the daemon's FIND verb (PBCatSearch)."""
    if not (name or type or creator):
        return {"success": False, "error": "give at least one of name, type, creator"}
    try:
        req = _find_request(root, name, type, creator, max)
    except ValueError as e:
        return {"success": False, "error": str(e)}
    try:
        conn = get_connection()
        status, stdout, stderr = conn.send_command(req, timeout=70.0)
    except Exception as e:
        return {"success": False, "error": str(e)}
    if status != 0:
        return {"success": False, "root": root, "error": (stderr or stdout or "FIND failed").strip()}
    res = _parse_find(stdout)
    if not res["summary"]:
        # STATUS:0 without the summary line is not a FIND reply: a daemon older
        # than 0.8d86, or a host server without the route, hands the verb to
        # ToolServer, which answers an unknown command with an empty success.
        return {"success": False, "root": root,
                "error": "no FIND reply (daemon older than 0.8d86, or the host server lacks the FIND route) — "
                         "check mac_status build= and hostfeat= for 'find'"}
    res.update({"success": True, "root": root})
    return res


def mac_list_files(path: str) -> Dict[str, Any]:
    """List files in a Mac directory.

    Prefers the daemon's native LISTDIR verb (PBGetCatInfo — works with NO
    ToolServer), and falls back to MPW ``Files -l`` via ToolServer if the daemon
    is too old to support it.
    """
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "path": path, "error": "Mac not connected"}

        # 1) Native path — no ToolServer needed. status==0 means the verb ran
        #    (empty stdout = empty directory, still a valid success).
        status, stdout, stderr = conn.send_command(f"LISTDIR:{path}", timeout=30.0)
        if status == 0 and stdout is not None:
            return {"success": True, "path": path,
                    "files": _parse_listdir(stdout), "raw": stdout, "via": "listdir"}

        # 2) Fallback — MPW Files -l through ToolServer.
        command = f"Files -l {mpw.quote(path)}"
        status, stdout, stderr = conn.send_command(command, timeout=30.0)

        if status == 0 and stdout:
            # Parse `Files -l` by COLUMN BOUNDARIES taken from the dashes row, so
            # filenames containing spaces ("System Folder") and dates ("12:47 PM")
            # are not split apart the way a naive whitespace split does.
            lines = stdout.replace('\r', '\n').split('\n')
            files = []
            # The separator row is dashes + the spaces BETWEEN columns.
            dash_idx = next((i for i, l in enumerate(lines)
                             if l.count('-') > 3 and set(l.strip()) <= {'-', ' '}),
                            None)

            if dash_idx is not None and dash_idx >= 1:
                # Column starts = beginning of each run of '-' in the dashes row.
                dash = lines[dash_idx]
                starts, i = [], 0
                while i < len(dash):
                    if dash[i] == '-':
                        starts.append(i)
                        while i < len(dash) and dash[i] == '-':
                            i += 1
                    else:
                        i += 1

                def col(line, k):
                    s = starts[k]
                    e = starts[k + 1] if k + 1 < len(starts) else len(line)
                    val = line[s:e].strip()
                    # MPW quotes names that contain spaces; drop the wrapping quotes.
                    if len(val) >= 2 and val[0] == "'" and val[-1] == "'":
                        val = val[1:-1]
                    return val

                for line in lines[dash_idx + 1:]:
                    if not line.strip():
                        continue
                    files.append({
                        "name": col(line, 0),
                        "type": col(line, 1) if len(starts) > 1 else "",
                        "creator": col(line, 2) if len(starts) > 2 else "",
                        "size": col(line, 3) if len(starts) > 3 else "",
                        "modified": col(line, 5) if len(starts) > 5 else "",
                    })
            else:
                # No columnar header (e.g. plain output) — fall back to per-line
                # names, still split on newlines only (never on inner spaces).
                for line in lines:
                    name = line.strip()
                    if name and not name.startswith(('Name', '-')):
                        files.append({"name": name, "type": "", "creator": "",
                                      "size": "", "modified": ""})

            return {
                "success": True,
                "path": path,
                "files": files,
                "raw": stdout,
                "via": "toolserver"
            }
        else:
            return {
                "success": False,
                "path": path,
                "error": stderr or "No files found or invalid path"
            }
    except Exception as e:
        return {
            "success": False,
            "path": path,
            "error": str(e)
        }


def mac_compile(source_path: str, output_path: Optional[str] = None,
                options: Optional[str] = None,
                lint: bool = True) -> Dict[str, Any]:
    """Compile a C source with SC, and report only what was verified.

    `SC` is silent on success AND on failure, and the bridge cannot carry its
    exit status (see host/mpw.py), so the old `status == 0` test reported a
    clean compile for a file the compiler never opened. Success here means the
    object file is on disk afterwards; the diagnostics come back with it.

    `lint=False` turns off the C89 pre-check — the CONTROL arm of the one
    experiment that decides whether training has any headroom left: first-attempt
    rate with the lint against without it, on the same task list (agreed with the
    Jetson session 2026-08-06). It exists as a parameter rather than as something
    a caller strips from the result, because the arm then travels IN the trace and
    can be checked afterwards; a caller doing the cutting has to remove exactly
    the c89 tail of `remedies` and leave the bridge remedies from `mpw.py`
    standing, and nobody can verify from the transcript that it did.

    The compiler stays the verdict either way. `lint` changes what the caller is
    TOLD, never what is built.
    """
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "verified": False, "source": source_path,
                    "error": "Mac not connected"}

        def send(command, timeout=30.0):
            try:
                _status, out, _err = conn.send_command(command, timeout=timeout)
                return out or ""
            except Exception as exc:                       # noqa: BLE001
                return f"__SENDERR__:{exc}"

        # The artefact must be known by construction, not guessed: the old code
        # derived `source + ".o"` while never passing -o, so an Exists on it
        # would have been a fresh invention rather than a check.
        caller_named_output = bool(options and re.search(r"(^|\s)-o(\s|$)", options))
        obj_path = output_path
        if not obj_path and not caller_named_output:
            obj_path = (source_path[:-2] + ".o") if source_path.endswith(".c") \
                else (source_path + ".o")

        # -o is passed for the path we are going to CHECK, synthesised or not.
        # Deriving a name and then not telling SC about it was the defect this
        # replaces: `SC x.c` without -o writes `x.c.o`, while the derivation
        # produced `x.o`, so `Exists` looked for a file SC never creates and a
        # successful compile came back `success: false`. A false negative, so
        # the harmless direction — and exactly the kind that sends a caller off
        # to repair a source that is not broken. Found 2026-08-05 by the
        # parallel session, on the first run of a local model through this tool.
        command = f"SC {mpw.quote(source_path)}"
        if obj_path:
            command += f" -o {mpw.quote(obj_path)}"
        if options:
            command += f" {options}"

        if not obj_path:
            # -o hidden inside `options`: run it, but do not claim a check we
            # cannot make. Saying "unverified" is the honest answer; guessing
            # the path and testing that guess is how this function lied before.
            out = send(command, 120.0)
            # `lint` reports whether the C89 pre-check RAN, not what was asked
            # for: this branch returns before reading the source, so it did not.
            return {"success": None, "verified": False, "source": source_path,
                    "object": None, "output": out or None,
                    "error": None, "lint": False,
                    "note": "-o is inside `options`, so the object path is unknown "
                            "here and nothing was verified. Pass output_path to get "
                            "a verified result."}

        # Read the source and name the C99 habits BEFORE compiling. Not a
        # gate: the compiler stays the verdict, and a regex over C has false
        # positives. What this adds is the REASON — `expression expected` does
        # not tell anyone to move a declaration out of a for-head, and the
        # rewrite is the part a caller can act on. Measured 2026-08-05: a local
        # model wrote exactly that, and a prompt naming the rule did not fix it.
        c89 = []
        if lint and source_path.lower().endswith((".c", ".cp", ".cpp")):
            try:
                st, out, _ = conn.send_command("READFILE:" + source_path,
                                               timeout=60.0)
                if st == 0 and out:
                    text = macbinary.decode(base64.b64decode(out))["data"] \
                        .decode("mac_roman", errors="replace")
                    c89 = c89_lint.check(text)
            except Exception:                                  # noqa: BLE001
                c89 = []          # a lint that breaks a compile is worse than none

        step = mpw.run_step(send, command, obj_path,
                            f"{obj_path}.err", timeout=120.0)
        return {
            "success": step["success"],
            "verified": True,
            "source": source_path,
            "object": obj_path,
            "errors": step["errors"],
            "warnings": step["warnings"],
            "remedies": step["remedies"] + c89_lint.remedies(c89),
            "c89": c89 or None,
            "lint": bool(lint),
            "toolserver_alive": step.get("toolserver_alive"),
            "commands": step["commands"],
            "output": "\n".join(step["errors"] + step["warnings"]) or None,
            "error": step["errors"][0] if step["errors"] else None,
        }
    except Exception as e:
        return {
            "success": False,
            "verified": False,
            "source": source_path,
            "error": str(e)
        }


def mac_screenshot(region: Optional[list] = None) -> Dict[str, Any]:
    """Capture a screenshot, optionally cropped to a region [x, y, w, h].

    A region decodes only that rectangle host-side (read one dialog instead of
    the full 1024x768 frame)."""
    try:
        conn = get_connection()
        if not conn.is_connected():
            if not conn.connect():
                return {
                    "success": False,
                    "error": "MacintoshBridgeHost not available"
                }

        command = "SCREENSHOT"
        if region is not None:
            try:
                x, y, w, h = (int(v) for v in region)
                command = f"SCREENSHOT:{x}:{y}:{w}:{h}"
            except (ValueError, TypeError):
                return {"success": False,
                        "error": "region must be [x, y, width, height] integers"}
        # Pixmap transfer + host PNG decode. With a 0.8d46+ daemon the guest
        # crops to the region and PackBits-packs the rows before the transfer,
        # and a full-screen capture that follows another sends only the rows
        # that changed; the SHOTINFO field reports which of those happened.
        conn.last_shotinfo = None
        status, stdout, stderr = conn.send_command(command, timeout=30.0)

        if status == 0 and stdout:
            # stdout already contains base64-encoded PNG
            result = {
                "success": True,
                "image": stdout,  # Already base64 encoded
                "format": "png"
            }
            info = getattr(conn, "last_shotinfo", None)
            if info:
                for tok in info.split():
                    k, _, v = tok.partition("=")
                    if k and v.lstrip("-").isdigit():
                        result[k] = int(v)
                enc = result.get("enc")
                if enc is not None:
                    result["encoding"] = {0: "raw", 1: "packbits", 2: "delta", 3: "up+packbits"}.get(enc, str(enc))
            return result
        else:
            return {
                "success": False,
                "error": stderr or "Screenshot failed"
            }
    except Exception as e:
        return {
            "success": False,
            "error": str(e)
        }


def mac_fb_screenshot(region: Optional[list] = None,
                      fallback: bool = True,
                      save_path: Optional[str] = None,
                      return_image: bool = False) -> Dict[str, Any]:
    """The capture, optionally kept as a file (see _fb_capture for the capture itself)."""
    if save_path is not None and not os.path.isabs(str(save_path)):
        return {"success": False, "error": "save_path must be an absolute host path"}
    result = _fb_capture(region, fallback)
    if not save_path or not result.get("success") or not result.get("image"):
        return result
    try:
        os.makedirs(os.path.dirname(save_path) or "/", exist_ok=True)
        data = base64.b64decode(result["image"])
        with open(save_path, "wb") as fh:
            fh.write(data)
    except OSError as e:
        result["save_error"] = f"could not write {save_path}: {e}"
        return result
    result["saved"] = {"path": save_path, "bytes": len(data)}
    if not return_image:
        result.pop("image", None)
    return result


def _fb_capture(region: Optional[list] = None,
                fallback: bool = True) -> Dict[str, Any]:
    """Capture from the local emulator's framebuffer export; bridge fallback.

    The safety property lives in fb_export.check(): the running binary is
    read for the fb-export marker BEFORE any signal, because SIGUSR1
    terminates an emulator without the handler — a refusal here is the safe
    outcome, and with `fallback` it is also an invisible one."""
    if region is not None:
        try:
            region = [int(v) for v in region]
            if len(region) != 4:
                raise ValueError
        except (TypeError, ValueError):
            return {"success": False,
                    "error": "region must be [x, y, width, height] integers"}
    try:
        png, meta = fb_export.capture_png(region=region)
        result = {
            "success": True,
            "image": base64.b64encode(png).decode("ascii"),
            "format": "png",
            "source": "fb-export",
        }
        result.update(meta)
        return result
    except fb_export.FbExportError as e:
        if not fallback:
            return {"success": False, "source": "fb-export",
                    "fb_export_unavailable": e.reason, "error": str(e)}
        result = mac_screenshot(region=region)
        result["source"] = "bridge"
        result["fb_export_unavailable"] = e.reason
        return result
    except Exception as e:
        return {"success": False, "source": "fb-export", "error": str(e)}


def mac_debug(action: str, command: Optional[str] = None, trap: Optional[str] = None,
              disk: Optional[str] = None, timeout: Optional[float] = None,
              keep_clone: bool = False, app: Optional[str] = None,
              keep_items: bool = False, bridge: bool = False) -> Dict[str, Any]:
    """Machine-level debugging through cxmon in a local debug Basilisk II.

    Every action re-reads the session from ~/.applebridge/mon, so a session
    survives a restart of this server; mon_session.py holds the safety rules
    (never two emulators, a clone not the image, no host-reaching commands, no
    blocking write to a dead emulator)."""
    s = mon_session.Session()
    try:
        if action == "start":
            r = s.start(disk, install=[app] if app else None, isolate=not keep_items, bridge=bridge)
            r = {"mode": "running", "pid": r["emu_pid"], "disk": r["disk"], "clone": r["clone"],
                 "installed": r.get("installed", []),
                 "paused_watchers": [os.path.basename(p) for p in r["paused_watchers"]],
                 "next": "wait ~60 s for the Finder (mac_fb_screenshot), then action 'break'"}
        elif action == "break":
            r = s.break_in(timeout or 10)
        elif action == "cmd":
            if not command:
                return {"success": False, "error": "cmd needs `command`"}
            r = s.command(command, timeout or 10)
        elif action == "where":
            r = s.where()
        elif action == "break_trap":
            if not trap:
                return {"success": False, "error": "break_trap needs `trap`"}
            r = s.break_on_trap(trap)
        elif action == "continue":
            r = s.resume()
        elif action == "wait":
            r = s.wait(timeout or 30)
        elif action == "status":
            r = s.status()
        elif action == "stop":
            r = s.stop(keep_clone=keep_clone)
        else:
            return {"success": False, "error": f"unknown action {action!r}"}
    except mon_session.MonError as e:
        return {"success": False, "action": action, "error": str(e)}
    except Exception as e:                             # noqa: BLE001
        return {"success": False, "action": action, "error": f"{type(e).__name__}: {e}"}
    r["success"] = True
    r["action"] = action
    return r


# Result codes a LAUNCH reports, named (Inside Macintosh: Processes / Files). Others: mac_toolbox_lookup.
LAUNCH_ERRORS = {
    -35: "nsvErr: no such volume",
    -37: "bdNamErr: bad file name",
    -43: "fnfErr: file not found",
    -54: "permErr: the file is open or locked",
    -108: "memFullErr: not enough memory to launch it",
    -120: "dirNFErr: a folder in the path does not exist",
    -600: "procNotFound",
    -1727: "not an application: the daemon launches only files of type APPL",
    -609: "connectionInvalid",
}


def _proclist(conn):
    """[(name, type, creator, is_front)] from the daemon's PROCLIST, or None."""
    try:
        status, out, _err = conn.send_command("PROCLIST", timeout=15.0)
    except Exception:
        return None
    if status != 0 or not out:
        return None
    rows = []
    for line in out.replace("\r", "\n").split("\n"):
        f = line.split("\t")
        if len(f) >= 9:
            rows.append((f[0], f[1], f[2], f[-1].strip() == "1"))
    return rows


def _launch_error(stderr):
    """'Launch failed -1727' -> (-1727, 'Launch failed -1727 (not an application: ...)')."""
    import re
    m = re.search(r"(-?\d+)\s*$", (stderr or "").strip())
    if not m:
        return None, stderr
    code = int(m.group(1))
    name = LAUNCH_ERRORS.get(code)
    return code, (f"{stderr.strip()} ({name})" if name else stderr.strip())


def _launch_via_finder(path, failed):
    """LAUNCH refused a non-application (-1727): hand the path to the Finder as an 'odoc' instead.

    The Finder opens what a double-click opens - a desk accessory like the Chooser ('dfil'), which the daemon's
    LaunchApplication cannot start. Sent with kAENoReply: a Finder busy on a slow open (an AppleShare alias took
    45-60 s on PocketShaver, 2026-12-18) must not hold the bridge. So success means only "the Finder took it"."""
    if '"' in path:
        failed["finder_fallback"] = "skipped: the path contains a double quote"
        return failed
    r = mac_send_apple_event("MACS", "aevt", "odoc", parameters='----:alias("%s")' % path,
                             expect_reply=False, skip_pump_probe=True)
    if not r.get("success"):
        failed["finder_fallback"] = r.get("error") or "the Finder did not take the open event"
        return failed
    return {"success": True, "status": 0, "path": path, "via": "finder_odoc", "confirmed": False,
            "launch_error": failed.get("error"),
            "message": "not an application, so opened through the Finder (aevt/odoc, no reply awaited)",
            "next": "mac_screenshot to see that it opened"}


def launch_app(path: str, document: Optional[str] = None, settle_seconds: float = 3.0) -> Dict[str, Any]:
    """Launch a GUI app on the Mac (foreground) via the daemon's LAUNCH verb.

    `document` (daemon 0.8d47+) is opened by the app at launch through an
    'odoc' Apple Event in the launch parameters — the way to get past an
    application whose cold start is a modal Standard File picker.

    "Launched" only means the Process Manager accepted it. So the tool then waits
    `settle_seconds` and reads PROCLIST: `running` says whether the program is
    still there, `front` which process is in front. A program that quits on its
    own at once (Canvas 3.0's "Time Expired", 2026-12-09) returns success: false
    with `quit_after_launch`; a startup dialog still shows as running."""
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {
                "success": False,
                "path": path,
                "error": "Mac not connected. Make sure the AppleBridge daemon is running and connected."
            }
        before = _proclist(conn) if settle_seconds > 0 else None
        # The :9001 control server routes a raw 'LAUNCH:<path>' verb to the daemon.
        verb = "LAUNCH:" + path + ("\t" + document if document else "")
        status, stdout, stderr = conn.send_command(verb, timeout=15.0)
        out = {
            "success": status == 0,
            "status": status,
            "path": path,
            "message": stdout if stdout else None,
            "error": stderr if stderr else None,
        }
        if status != 0:
            code, text = _launch_error(stderr)
            if code is not None:
                out["os_error"] = code
                out["error"] = text
            if code == -1727 and not document:
                return _launch_via_finder(path, out)
            return out
        if settle_seconds > 0 and before is not None:
            import time
            time.sleep(settle_seconds)
            after = _proclist(conn)
            if after is not None:
                old = {(r[0], r[2]) for r in before}
                new = [r for r in after if (r[0], r[2]) not in old]
                front = [r[0] for r in after if r[3]]
                out["front"] = front[0] if front else None
                leaf = path.split("\t")[0].rstrip(":").split(":")[-1]
                named = [r for r in after if r[0] == leaf]
                if new:
                    out["running"] = True
                    out["process"] = new[0][0]
                elif named:
                    out["running"] = True                 # was running already: brought to front
                    out["process"] = leaf
                    out["already_running"] = True
                else:
                    out["running"] = False
                    out["success"] = False
                    out["quit_after_launch"] = True
                    out["error"] = (f"launched, but no new process is running {settle_seconds:g} s later: "
                                    f"the program quit on its own (look at the screen - a dialog may have "
                                    f"ended it) or runs under another process name")
        return out
    except Exception as e:
        return {
            "success": False,
            "path": path,
            "error": str(e)
        }


MAC68K_REF_URL = os.environ.get("MAC68K_REF_URL", "http://192.168.3.75:8093")


def _mac68k_ref(path: str, params: Dict[str, Any], timeout: int = 30):
    """GET the Mac68k Reference API (container mac68k-ref on the Xavier, 2026-10-25). Queries are logged there as client=mcp.
    A service that does not answer is an ERROR, never an empty result (the empty result means 'unknown name')."""
    import urllib.parse
    import urllib.request
    q = urllib.parse.urlencode({k: v for k, v in dict(params, client="mcp").items() if v is not None})
    with urllib.request.urlopen(f"{MAC68K_REF_URL}{path}?{q}", timeout=timeout) as r:
        return r.read().decode("utf-8"), r.headers.get("Content-Type", "")


def mac_toolbox_lookup(name: str, format: str = "text", platform: str = "68k") -> Dict[str, Any]:
    """Toolbox call -> declaration + THINK Reference + Inside Macintosh (mac68k_ref/server.py /lookup)."""
    import json as _json
    try:
        body, _ = _mac68k_ref("/lookup", {"name": name, "platform": platform})
    except Exception as e:
        return {"success": False, "error": f"Mac68k Reference API unreachable at {MAC68K_REF_URL}: {e}"}
    r = _json.loads(body)
    # 2026-10-25: also a result code (-43, fnfErr), a constant's value or Apple's X-Ref index (routine/constant/record field)
    found = bool(r.get("declaration") or r.get("entries") or r.get("inside_macintosh") or r.get("result_codes") or r.get("constant") or r.get("index"))
    out = {"success": True, "found": found, "names": r.get("names"), "version": r.get("version"), "precedence": r.get("precedence")}
    if format == "json": out["record"] = r
    else:
        try: out["text"] = _mac68k_ref("/lookup", {"name": name, "platform": platform, "format": "text"})[0]
        except Exception as e: return {"success": False, "error": f"text form failed: {e}"}
    if not found: out["note"] = "unknown to the headers, THINK Reference, Inside Macintosh and its X-Ref index - most likely not a real Toolbox name"
    return out


def mac_toolbox_search(query: str, limit: int = 10, platform: str = "68k") -> Dict[str, Any]:
    """Words -> THINK Reference entries + Inside Macintosh sections (mac68k_ref/server.py /search)."""
    import json as _json
    try:
        body, _ = _mac68k_ref("/search", {"q": query, "limit": max(1, min(100, int(limit or 10))), "platform": platform})
    except Exception as e:
        return {"success": False, "error": f"Mac68k Reference API unreachable at {MAC68K_REF_URL}: {e}"}
    r = _json.loads(body)
    return {"success": True, "query": query, "results": r.get("results", []), "version": r.get("version")}


def mac_https_get(url: str, app_dir: str = "MeinMac:TTLS:", tls_version: str = "13",
                  timeout: int = 90) -> Dict[str, Any]:
    """Fetch an https:// URL with the guest's own TLS client (`httpsget`).

    The guest has no resolver in this path, so the name is resolved here and
    the IP handed over; the NAME still travels for SNI, the Host header and the
    certificate's subject check. The request file carries a nonce, and the log
    the app writes at the END of its run echoes it — the only way to tell this
    run's result from a stale log without a delete verb.
    """
    import socket
    import secrets
    from urllib.parse import urlsplit

    t0 = time.time()
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname:
            return {"success": False, "url": url,
                    "error": "only https:// URLs with a host name — http:// is what the proxy is for"}
        host = parts.hostname
        port = parts.port or 443
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        try:
            ip = socket.gethostbyname(host)
        except OSError as e:
            return {"success": False, "url": url, "error": f"host-side DNS failed for {host}: {e}"}

        if not app_dir.endswith(":"):
            app_dir += ":"
        nonce = secrets.token_hex(4)
        req = "\n".join([nonce, ip, str(port), host, path,
                         "12" if str(tls_version) == "12" else "13"]) + "\n"
        w = mac_write_file(app_dir + "https.req", req)
        if not w.get("success"):
            return {"success": False, "url": url, "error": "could not write https.req: %s" % w.get("error")}

        conn = get_connection()
        status, stdout, stderr = conn.send_command("LAUNCH:" + app_dir + "httpsget", timeout=15.0)
        if status != 0:
            return {"success": False, "url": url, "error": "launch failed: %s" % (stderr or status)}

        # Poll for the log that carries our nonce. The app writes it once, at
        # the end, so a log without the nonce is the previous run's.
        log = None
        deadline = t0 + timeout
        while time.time() < deadline:
            time.sleep(1.0)
            st, out, _ = conn.send_command("READFILE:" + app_dir + "https.log", timeout=30.0)
            if st == 0:
                text = macbinary.decode(base64.b64decode(out))["data"].decode(
                    "mac_roman", errors="replace").replace("\r", "\n")
                if ("nonce " + nonce) in text:
                    log = text
                    break
        if log is None:
            return {"success": False, "url": url, "nonce": nonce,
                    "error": f"no result from the guest within {timeout} s (is httpsget in {app_dir}?)"}

        st, out, err = conn.send_command("READFILE:" + app_dir + "https.out", timeout=240.0)
        raw = macbinary.decode(base64.b64decode(out))["data"] if st == 0 else b""

        # Guest-side facts from the log: they are the measurement.
        info: Dict[str, Any] = {}
        for line in log.split("\n"):
            m = re.search(r"(\d+) ticks", line)
            if line.startswith("TLS handshake:") and m:
                info["handshake_ticks"] = int(m.group(1))
            elif line.startswith("cipher="):
                info["cipher"] = line[7:].strip()
            elif line.startswith("tcp connect:") and m:
                info["connect_ticks"] = int(m.group(1))
            elif line.startswith("roots loaded:"):
                mm = re.search(r"roots loaded: (\d+)", line)
                if mm:
                    info["roots"] = int(mm.group(1))

        head, sep, body = raw.partition(b"\r\n\r\n")
        if not sep:
            # No complete response: a TLS failure (certificate, alert) or a drop.
            reason = [l for l in log.split("\n")
                      if "error" in l or "dropped" in l or "timeout" in l or "failed" in l]
            return {"success": False, "url": url, "nonce": nonce, "tls": info,
                    "error": (reason[-1] if reason else "no HTTP response from the guest"),
                    "guest_log": log, "elapsed_s": round(time.time() - t0, 1)}

        lines = head.decode("iso-8859-1").split("\r\n")
        status_line = lines[0]
        try:
            code = int(status_line.split()[1])
        except (IndexError, ValueError):
            code = None
        headers: Dict[str, str] = {}
        for hl in lines[1:]:
            k, _, v = hl.partition(":")
            if k:
                headers[k.strip().lower()] = v.strip()
        ctype = headers.get("content-type", "")
        textual = ctype.startswith("text/") or "json" in ctype or "xml" in ctype
        result: Dict[str, Any] = {
            "success": True, "url": url, "ip": ip, "status": code, "status_line": status_line,
            "headers": headers, "body_bytes": len(body), "tls": info,
            "verified": True,
            "elapsed_s": round(time.time() - t0, 1), "nonce": nonce,
        }
        if textual:
            m = re.search(r"charset=([\w-]+)", ctype)
            enc = m.group(1) if m else "utf-8"
            try:
                result["body"] = body.decode(enc, errors="replace")
            except LookupError:
                result["body"] = body.decode("utf-8", errors="replace")
        else:
            result["body_base64"] = base64.b64encode(body).decode("ascii")
        if code and 300 <= code < 400 and "location" in headers:
            result["redirect"] = headers["location"]
        return result
    except Exception as e:
        return {"success": False, "url": url, "error": str(e)}


def _inject(verb: str, label_fields: Dict[str, Any]) -> Dict[str, Any]:
    """Send a raw input-injection verb (KEY/TYPE/CLICK) via the control port."""
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "error": "Mac not connected", **label_fields}
        status, stdout, stderr = conn.send_command(verb, timeout=15.0)
        return {
            "success": status == 0,
            "status": status,
            "message": stdout if stdout else None,
            "error": stderr if stderr else None,
            **label_fields,
        }
    except Exception as e:
        return {"success": False, "error": str(e), **label_fields}


_TYPE_SECRET_BUILD = (0, 8, 88)


def mac_type(text: str, secret: bool = False) -> Dict[str, Any]:
    """Type text into the front app via the daemon's TYPE verb.

    Long bursts are split into small chunks with brief gaps: a freshly activated
    app flushes its event queue and can swallow the first keystrokes of a big
    burst, so chunking keeps a long string lossless. A bare CR (\\r) inside the
    text becomes a Return key (KEY:13); other characters ride a TYPE verb.

    secret=True (a password into a dialog, 2026-12-18) rides TYPES: instead: the
    host log and the daemon's console show TYPES:*** only, and the reply never
    carries the text. A TYPE: line used to put a typed AppleShare password into
    the host log in clear. An older daemon or host would hand the unknown verb to
    ToolServer - with the secret in an MPW error - so they are refused, not tried.
    """
    import time as _time
    if secret:
        if _version_key(_daemon_build()) < _TYPE_SECRET_BUILD or not _host_has("typesecret"):
            return {"success": False, "text": "***",
                    "error": "secret typing needs daemon 0.8d88+ and a host server that routes TYPES: "
                             "(mac_update_daemon, host/deploy_host.sh); nothing was typed"}
    verb = "TYPES:" if secret else "TYPE:"
    shown = "***" if secret else text
    payload = text.replace("\n", "\r")
    CHUNK = 12
    last = {"success": True, "text": shown}
    i = 0
    while i < len(payload):
        ch = payload[i]
        if ch == "\r":                       # Return as a real key event
            last = _inject("KEY:13:36", {"text": shown})
            i += 1
        else:
            j = i
            while j < len(payload) and payload[j] != "\r" and (j - i) < CHUNK:
                j += 1
            last = _inject(verb + payload[i:j], {"text": shown})
            i = j
        if not last.get("success"):
            return last
        _time.sleep(0.12)
    return last


# Event Manager modifier bits (Inside Macintosh: Toolbox Essentials). The daemon
# takes the summed mask as the KEY verb's optional 3rd field.
_MODIFIER_BITS = {
    "cmd": 256, "command": 256, "apple": 256, "meta": 256,
    "shift": 512,
    "caps": 1024, "capslock": 1024, "alpha": 1024, "alphalock": 1024,
    "option": 2048, "opt": 2048, "alt": 2048,
    "control": 4096, "ctrl": 4096,
}


def _modifiers_mask(modifiers) -> int:
    """Turn a list of modifier names (or an int mask) into the Event Manager mask."""
    if modifiers is None:
        return 0
    if isinstance(modifiers, int):
        return int(modifiers)
    total = 0
    for m in modifiers:
        key = str(m).strip().lower().replace(" ", "").replace("-", "").replace("_", "")
        if key not in _MODIFIER_BITS:
            raise ValueError(
                f"unknown modifier {m!r} (use cmd/command, shift, option, control, caps)")
        total |= _MODIFIER_BITS[key]
    return total


# Named special keys -> (charCode, virtual keyCode). Classic-Mac codes (Inside
# Macintosh: Toolbox Essentials / keyboard). Saves the caller memorising numeric
# codes for the non-typable keys that drive dialogs, forms and lists.
_NAMED_KEYS = {
    "return": (13, 36), "enter": (3, 76), "tab": (9, 48),
    "escape": (27, 53), "esc": (27, 53), "space": (32, 49),
    "delete": (8, 51), "backspace": (8, 51), "bksp": (8, 51),
    "forwarddelete": (127, 117), "fwddelete": (127, 117), "del": (127, 117),
    "left": (28, 123), "leftarrow": (28, 123),
    "right": (29, 124), "rightarrow": (29, 124),
    "up": (30, 126), "uparrow": (30, 126),
    "down": (31, 125), "downarrow": (31, 125),
    "home": (1, 115), "end": (4, 119),
    "pageup": (11, 116), "pgup": (11, 116),
    "pagedown": (12, 121), "pgdn": (12, 121), "help": (5, 114),
    "f1": (16, 122), "f2": (16, 120), "f3": (16, 99), "f4": (16, 118),
    "f5": (16, 96), "f6": (16, 97), "f7": (16, 98), "f8": (16, 100),
    "f9": (16, 101), "f10": (16, 109), "f11": (16, 103), "f12": (16, 111),
}


# Character -> virtual key code (US/ANSI key POSITIONS, Inside Macintosh:
# Toolbox Essentials "Key Codes"). A key-down message packs both halves: the low
# byte is the character the KCHR produced, the next byte the physical key. Apps
# split on which half they trust for Command shortcuts -- most call MenuKey with
# the character, but some (Photoshop 2.5) resolve the shortcut from the key code.
#
# Code 0 is NOT an "unset" value: it is the A key. Sending 0 for every character
# therefore made every shortcut look like Cmd-A to those apps. Verified live on
# 2026-07-26: in Photoshop 2.5, Cmd-O opened the Open dialog only with code 31,
# and Cmd-Q quit it only with code 12; with 0 both did nothing.
_CHAR_KEYCODES = {
    "a": 0,  "s": 1,  "d": 2,  "f": 3,  "h": 4,  "g": 5,  "z": 6,  "x": 7,
    "c": 8,  "v": 9,  "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16,
    "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24,
    "9": 25, "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32,
    "[": 33, "i": 34, "p": 35, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41,
    "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "`": 50, " ": 49,
}

# Key codes name physical positions, so a QWERTZ keyboard swaps Y and Z against
# the table above. Set APPLEBRIDGE_KEY_LAYOUT=de when the guest runs a German
# KCHR *and* the target app resolves shortcuts by key code; everything else is
# position-identical for letters. Per-call `key_code` overrides either way.
if os.environ.get("APPLEBRIDGE_KEY_LAYOUT", "").strip().lower() in ("de", "german", "qwertz"):
    _CHAR_KEYCODES["y"], _CHAR_KEYCODES["z"] = _CHAR_KEYCODES["z"], _CHAR_KEYCODES["y"]


def _keycode_for_char(char_code: int) -> int:
    """Physical key code for a character code; 0 (the A key) when unmapped."""
    try:
        ch = chr(int(char_code)).lower()
    except (ValueError, TypeError):
        return 0
    return _CHAR_KEYCODES.get(ch, 0)


def mac_key(char_code: Optional[int] = None, key_code: Optional[int] = None,
            modifiers=None, key=None) -> Dict[str, Any]:
    """Press one key in the front app via the daemon's KEY verb.

    Give EITHER `key` (recommended) — a named special key (return, enter, tab,
    escape, space, delete, forwarddelete, left/right/up/down, home, end, pageup,
    pagedown, help, f1..f12) or a single character — OR the raw `char_code`
    (+ optional `key_code`) for full control. `modifiers` is a list of names
    (e.g. ["command"], ["command","shift"]) or a raw Event Manager mask, making
    Command-key shortcuts and Option/Shift-modified input reachable.

    The virtual key code is derived from the character (see _CHAR_KEYCODES) —
    apps that resolve Command shortcuts by key code need the real physical key,
    not 0. Pass `key_code` explicitly to override it.
    """
    mask = _modifiers_mask(modifiers)
    if key is not None:
        norm = str(key).strip().lower().replace(" ", "").replace("-", "").replace("_", "")
        if norm in _NAMED_KEYS:
            cc, kc = _NAMED_KEYS[norm]
        elif len(str(key)) == 1:
            cc = ord(str(key))
            kc = _keycode_for_char(cc)
        else:
            return {"success": False, "key": key,
                    "error": f"unknown key {key!r}; use a single character or one of: "
                             + ", ".join(sorted(_NAMED_KEYS))}
    elif char_code is not None:
        cc = int(char_code)
        kc = _keycode_for_char(cc)
    else:
        return {"success": False, "error": "provide either `key` (name/char) or `char_code`"}
    if key_code is not None:
        kc = int(key_code)                 # explicit caller override wins
    verb = f"KEY:{cc}:{kc}:{mask}"
    return _inject(verb, {"char_code": cc, "key_code": kc, "key": key,
                          "modifiers": modifiers or []})


def _parse_menu_reply(stdout: str) -> Dict[str, Any]:
    """Parse the MENU verb's reply into ints, e.g.
    'menu found=1 menuID=130 item=1 nItems=3 titleX=34 itemY=28 selID=130
    selItem=1 poll=202' -> {'found':1,'menuID':130,...}."""
    out: Dict[str, Any] = {}
    for tok in (stdout or "").split():
        k, sep, v = tok.partition("=")
        if sep:
            try:
                out[k] = int(v)
            except ValueError:
                out[k] = v
    return out


def _parse_msread(stdout: str) -> Dict[str, Any]:
    """Parse the MSREAD verb's reply, e.g.
    'blk=00004140 calls=1 hits=1 armed=0 lastRes=03090003 head=NO' ->
    {'blk':'00004140','calls':1,'hits':1,'armed':0,'lastRes':0x03090003,'head':'NO'}.
    calls/hits/armed are decimal; blk/lastRes are hex; head is a string."""
    out: Dict[str, Any] = {}
    for tok in (stdout or "").split():
        k, sep, v = tok.partition("=")
        if not sep:
            continue
        if k in ("calls", "hits", "armed"):
            try:
                out[k] = int(v)
            except ValueError:
                pass
        elif k in ("blk", "lastRes"):
            try:
                out[k] = int(v, 16)
            except ValueError:
                out[k] = v
        else:
            out[k] = v
    return out


def mac_menu(key: str = None, modifiers=None, title: str = None,
             item: str = None) -> Dict[str, Any]:
    """Invoke a menu command. Two modes (see the tool schema for detail):

    - key: FRONT-app Command-key equivalent (Command+<key> via MenuKey).
    - title + item: journal-drive the DAEMON'S OWN menu bar by name (the only
      way to a shortcut-less item; own menus only -- MenuSelect uses the caller's
      menu list, so it can't reach a front app; JPROBE proved a background yield
      never pumps the journal).
    """
    # BY-NAME mode -> the daemon's MENU:<title>:<item> journaling verb.
    if title is not None and item is not None:
        t, it = str(title), str(item)
        for bad, lbl in ((t, "title"), (it, "item")):
            if any(c in bad for c in (":", "\r", "\n")):
                return {"success": False,
                        "error": f"{lbl} cannot contain ':' or newlines",
                        "title": title, "item": item}
        res = _inject(f"MENU:{t}:{it}",
                      {"title": t, "item": it, "target": "daemon_own_menu_bar"})
        fields = _parse_menu_reply(res.get("message") or "")
        res.update(fields)
        found = fields.get("found") == 1
        resolved = fields.get("item", 0) or 0
        sel = fields.get("selItem", 0) or 0
        if not found:
            res["success"] = False
            res["error"] = f"menu title {title!r} not found on the daemon's menu bar"
        elif resolved == 0:
            res["success"] = False
            res["error"] = f"item {item!r} not found in menu {title!r}"
        else:
            res["success"] = sel > 0
            if sel == 0:
                res["error"] = "menu resolved but MenuSelect returned no selection"
        return res
    if key is None:
        return {"success": False,
                "error": "provide either `key` (front-app Cmd-key) or `title`+`item` (by name)"}
    ch = str(key)
    if len(ch) != 1:
        return {"success": False, "error": "key must be a single character",
                "menu_key": key}
    try:
        cc = ord(ch.lower())
    except TypeError:
        return {"success": False, "error": "key must be a single character",
                "menu_key": key}
    if cc > 255:
        return {"success": False, "error": "key must be a MacRoman character",
                "menu_key": key}
    # Menu equivalents are Command-based; default to Command, always include it.
    names = list(modifiers) if modifiers else []
    mask = _modifiers_mask(names) | 256  # cmdKey
    return _inject(f"KEY:{cc}:{_keycode_for_char(cc)}:{mask}",
                   {"menu_key": key, "modifiers": names or ["command"]})


_FINDER_MENUS: Dict[str, Any] = {}        # port|path -> (kind, menus); port|base|size -> live table (Finder 7.x)


def _finder_in_front(program):
    """The front process's PROCLIST fields when it is the Finder and `program` names nothing else, else None."""
    if program and not (program == "MACS" or program.rstrip(":").rsplit(":", 1)[-1].lower() == "finder"):
        return None
    try:
        status, out, _err = get_connection().send_command("PROCLIST", timeout=15.0)
    except Exception:
        return None
    for line in (out or "").replace("\r", "\n").split("\n"):
        f = line.split("\t")
        if len(f) >= 9 and f[2] == "MACS" and f[-1].strip() == "1":
            return f
    return None


def _finder_path(program):
    if program and ":" in program:
        return program
    try:
        with open(_catalog_path()) as fh:
            files = json.load(fh).get("files", {})
    except (OSError, ValueError):
        files = {}
    hits = sorted((p for p, v in files.items() if v.get("entry", {}).get("type") == "FNDR"),
                  key=lambda p: (p.count(":"), len(p)))
    return hits[0] if hits else None


def _finder_resolve(proc, program, title, name, command):
    """Finder menu item by name/command -> {'success', 'menu_id', 'item', 'resolved'} (host/finder_menus.py)."""
    import finder_menus as FM
    path = _finder_path(program)
    if not path:
        return {"success": False, "error": "the Finder is in front, but its file is not in this guest's catalog: "
                "give program= its full path (e.g. 'Datenhort:System Folder:Finder')"}
    conn = get_connection()
    key = f"{current_port()}|{path}"
    if key not in _FINDER_MENUS:
        got = app_analyzer.read_all(lambda c, t: conn.send_command(c, timeout=t), path, ("fmnu", "fmn2"))
        if got is None:
            return {"success": False, "error": f"could not read the resources of {path!r}"}
        _FINDER_MENUS[key] = FM.menus(got[1])
    kind, menu_list = _FINDER_MENUS[key]
    if not menu_list:
        return {"success": False, "error": f"{path!r} has no fmnu/fmn2 menus: not a Finder this tool knows"}
    menu_list = [dict(m) for m in menu_list]
    if kind == "fmnu":
        base, size = int(proc[5]), int(proc[6])
        tkey = f"{current_port()}|{base}|{size}"
        if tkey not in _FINDER_MENUS:
            if _version_key(_daemon_build()) < _MEMREAD_BUILD or not _host_has("memread"):
                return {"success": False, "error": "Finder 7.x keeps its run-time menu ids in memory only: this needs "
                        "MEMREAD (daemon 0.8d78 and a current host server). Or give menu_id/item: 256 + the menu's "
                        "position in the bar, the item's position in the menu"}
            part, a = b"", base
            while a < base + size:
                k = min(4096, base + size - a)
                part += _memread(conn, a, k)[1]
                a += k
            _FINDER_MENUS[tkey] = FM.live_table(part)
        FM.bind(menu_list, _FINDER_MENUS[tkey])
    hits = FM.find(menu_list, title, name, command)
    listing = {m["title"].replace("\x14", "apple") or "?": [f'{i["item"]} {i["command"]} {i["name"]}'
               for i in m["items"] if not FM.SEPARATOR.match(i["command"])] for m in menu_list}
    if not hits:
        return {"success": False, "error": f"no Finder item {name or command!r}" + (f" in {title!r}" if title else ""),
                "menus": listing, "hint": "some Finder 7.5 names are filled in at run time: use command= (4CC)"}
    if len(hits) > 1:
        return {"success": False, "error": f"{name or command!r} is ambiguous in the Finder - name the menu (title=)",
                "candidates": [{"title": m["title"], "menu_id": m["menu_id"], "item": i["item"], "name": i["name"]}
                               for m, i in hits]}
    m, i = hits[0]
    if m["menu_id"] is None:
        return {"success": False, "error": f"the run-time id of the Finder's menu {m['title']!r} is unknown "
                "(no command of it was found in its live table)"}
    return {"success": True, "menu_id": m["menu_id"], "item": i["item"],
            "resolved": {"program": path, "finder": kind, "title": m["title"].replace("\x14", "apple"),
                         "name": i["name"], "command": i["command"], "menu_id": m["menu_id"], "item": i["item"],
                         "resource": m["resource"]}}


_FINDER_FMNU_MIN = 1000      # Finder 7.x fmnu ids start at 1251; its menus are in the bar as 256..


def mac_menu_front(menu_id: int = None, item: int = None, menu_x: int = 45, trigger: str = "host",
                   program: str = None, title: str = None, name: str = None,
                   command: str = None) -> Dict[str, Any]:
    """Drive the FRONT app's menu via the Route B global MenuSelect trap patch.

    This is the one path that reaches a *foreign* front application's shortcut-less
    menu (mac_menu's by-name mode drives only the daemon's own bar). It orchestrates
    the proven daemon verbs and a host trigger:
      1. MSINSTALL  -- adopt the boot INIT's global patch (found by heap scan).
      2. MSDRIVE    -- arm the patch to return (menu_id, item) on the next call.
      3. host trigger -- activate BasiliskII and cliclick a menu-bar title so the
         front app calls MenuSelect; the patch returns the armed item WITHOUT the
         tracking loop, and the app dispatches the command.
      4. MSREAD     -- confirm the interception (hits advanced, lastRes matches).

    Requirements / limits:
      - The ABMenuInit boot extension must be installed and the guest rebooted
        (the patch is global only when installed at startup; an app-installed
        patch is process-local).
      - menu_id / item are NUMERIC (the target app's real menu id + 1-based item);
        resolving a foreign app's menu BY NAME needs reading its menu list and is
        not wired here.
      - The trigger uses host `cliclick` + `osascript` with BasiliskII visible
        locally -- LOCAL Basilisk only (no remote/SheepShaver trigger).
    """
    import subprocess
    import time

    resolved = None
    if menu_id is None and (name or command):
        finder = _finder_in_front(program)
        if finder is not None:
            r = _finder_resolve(finder, program, title, name, command)
            if not r.get("success"):
                return r
            menu_id, item, resolved = r["menu_id"], r["item"], r["resolved"]
    if menu_id is None and name is not None:
        if not program:
            return {"success": False, "error": "by name needs program= (whose MENU resources to read)"}
        a, err = _analysis(program)
        if err:
            return err
        hits = app_analyzer.find_items(a["menus"], title, name)
        if not hits:
            return {"success": False, "error": f"no item {name!r}" + (f" in a menu {title!r}" if title else "")
                    + f" of {a['path']}", "menus": [m["title"] for m in a["menus"]],
                    "hint": "a menu filled at run time (Font, Window) is not in the file: give menu_id/item"}
        if len(hits) > 1:
            return {"success": False, "error": f"{name!r} is ambiguous - name the menu (title=)",
                    "candidates": [{"title": m["title"], "menu_id": m["id"], "item": i["item"]} for m, i in hits]}
        m, i = hits[0]
        menu_id, item = m["id"], i["item"]
        resolved = {"program": a["path"], "title": m["title"], "name": i["name"], "menu_id": m["id"],
                    "item": i["item"], **({"key": i["key"]} if i.get("key") else {})}
        # A menu command goes to whatever is in front: dev2019, 2026-12-10, a Cmd-N meant for SimpleText opened
        # ResEdit's New dialog because launch_app could not bring SimpleText forward past ResEdit's modal.
        rows = _proclist(get_connection())
        front = next((r for r in rows if r[3]), None) if rows else None
        if front and a.get("creator") and front[2] != a["creator"]:
            return {"success": False, "resolved": resolved, "front": front[0],
                    "error": f"{front[0]!r} is in front, not {a['path'].rsplit(':', 1)[-1]!r}: the command would "
                             "go to it. Bring the program forward first (launch_app; a modal dialog in front "
                             "keeps it from coming forward)"}
        if i.get("key"):
            k = mac_menu(key=i["key"].lower())
            return {"success": bool(k.get("success")), "route": "command key (no patch needed)",
                    "resolved": resolved, "front": front[0] if front else None,
                    **({"error": k.get("error")} if k.get("error") else {})}
    try:
        mid, it = int(menu_id), int(item)
    except (TypeError, ValueError):
        return {"success": False, "error": "menu_id and item must be integers (or program= + name=)"}

    if mid >= _FINDER_FMNU_MIN:
        # The Finder (7.x) builds its menus from 'fmnu' resources (1251..) but puts them in the bar under run-time
        # IDs 256 + position (Apple 256, File 257, Edit 258, ...) and looks its commands up by THAT result. An
        # fmnu id is fired, received and silently ignored (SE/30, 2026-12-05 and 2026-12-10, defect 11).
        rows = _proclist(get_connection())
        front = next((r for r in rows if r[3]), None) if rows else None
        if front and front[2] == "MACS":
            return {"success": False, "menu_id": mid, "item": it, "front": front[0],
                    "error": f"{mid} looks like a Finder 'fmnu' resource id; the Finder in front dispatches only "
                             "its run-time menu ids, 256 + the menu's position in the bar (Apple 256, File 257, "
                             "Edit 258, ...): e.g. About = (256, 1)",
                    "doc": "docs/OPERATING_NOTES.md, 2026-12-10 Route B and the Finder"}

    adopt = _inject("MSINSTALL", {"step": "adopt"})
    first = (_inject("MSREAD", {}).get("message")) or ""
    if "not installed" in first:
        # MSDRIVE does not refuse without the patch, so the trigger would press a menu title for nothing
        # (dev2019, 2026-12-10: the File menu of whatever was front opened and closed, no command)
        out = {"success": False, "error": "Route B is not installed on this guest (MSREAD: not installed) - "
               "install the ABMenuInit boot extension and restart", "menu_id": mid, "item": it,
               "adopt": adopt.get("message")}
        if resolved:
            out["resolved"] = resolved
            if resolved.get("key"):
                out["instead"] = {"tool": "mac_menu", "args": {"key": resolved["key"].lower()},
                                  "why": "this item has a Command key: no patch needed, the program frontmost"}
        return out
    before = _parse_msread(first)
    arm = _inject(f"MSDRIVE:{mid}:{it}", {"menu_id": mid, "item": it})
    if not arm.get("success"):
        out = {"success": False, "error": "MSDRIVE failed (patch not installed? "
               "run the ABMenuInit boot INIT + reboot)",
               "menu_id": mid, "item": it, "arm": arm.get("message")}
        if resolved:
            out["resolved"] = resolved
            if resolved.get("key"):
                out["instead"] = {"tool": "mac_menu", "args": {"key": resolved["key"].lower()},
                                  "why": "this item has a Command key: no patch needed, the program frontmost"}
        return out

    trigger_error = None
    if trigger == "synthetic":
        # Real hardware (2026-12-05): no host pointer exists, but none is needed -- the armed patch returns the
        # target WITHOUT the tracking loop, so the front app only has to CALL MenuSelect, and a mouse-down in the
        # menu bar from the event queue makes it do that. On Basilisk this click was lost because the emulator
        # rewrites the mouse position from the host pointer at once (2026-07-05); a real machine has no such writer.
        for _ in range(2):
            _inject(f"CLICK:{int(menu_x)}:10", {"x": int(menu_x), "y": 10})
            time.sleep(1.0)
            mid_read = _parse_msread((_inject("MSREAD", {}).get("message")) or "")
            if mid_read.get("hits", 0) > before.get("hits", 0):
                break
    else:
        try:
            subprocess.run(["osascript", "-e",
                            'tell application "BasiliskII" to activate'],
                           capture_output=True, text=True, timeout=10)
            time.sleep(0.6)
            geo = subprocess.run(
                ["osascript", "-e",
                 'tell application "System Events" to tell process "BasiliskII" '
                 'to get {position, size} of window 1'],
                capture_output=True, text=True, timeout=10)
            nums = [int(n.strip()) for n in geo.stdout.split(",")]
            wx, wy = nums[0], nums[1]
            hx, hy = wx + int(menu_x), wy + 28 + 9   # 28px title bar + menu-bar row
            # press-HOLD a menu title (a quick click is missed); the armed patch
            # short-circuits tracking so no starvation. Retry once if it misses.
            for _ in range(2):
                subprocess.run(["cliclick", f"m:{hx},{hy}", "w:150",
                                f"dd:{hx},{hy}", "w:130", f"du:{hx},{hy}"],
                               capture_output=True, text=True, timeout=10)
                time.sleep(0.4)
                mid_read = _parse_msread((_inject("MSREAD", {}).get("message")) or "")
                if mid_read.get("hits", 0) > before.get("hits", 0):
                    break
        except FileNotFoundError:
            trigger_error = ("cliclick/osascript not found on host -- Route B trigger "
                             "is local-Basilisk only")
        except Exception as e:  # geometry parse / subprocess failure
            trigger_error = str(e)

    after = _parse_msread((_inject("MSREAD", {}).get("message")) or "")
    fired = after.get("hits", 0) > before.get("hits", 0)
    want = ((mid & 0xFFFF) << 16) | (it & 0xFFFF)
    return {
        "success": bool(fired) and after.get("lastRes") == want,
        "menu_id": mid,
        "item": it,
        "fired": fired,
        "hits": after.get("hits"),
        "last_result_hex": "%08X" % (after.get("lastRes") or 0),
        "adopted": adopt.get("message"),
        "trigger": trigger,
        "trigger_error": trigger_error,
        **({"resolved": resolved} if resolved else {}),
        "note": ("Route B front-app menu drive via the boot-INIT MenuSelect patch. "
                 "If fired is false: confirm the ABMenuInit extension is installed "
                 "and the guest rebooted, that BasiliskII is visible locally, and "
                 "that menu_id is the app's real menu id."),
    }


def mac_click(x: int, y: int, count: int = 1, modifiers=None) -> Dict[str, Any]:
    """Click at (x, y) in the front app via the daemon's CLICK verb.

    `count` = 2 for a double-click (open a Finder item, select a word), 3 for a
    triple-click; the daemon posts the presses within the double-click interval at
    the same point so the app's own detection fires. `modifiers` (list of names or
    a mask) gives a shift-click (extend a selection) or command-click (multi-select).
    """
    n = max(1, min(3, int(count)))
    mask = _modifiers_mask(modifiers)
    if n == 1 and mask == 0:
        verb = f"CLICK:{int(x)}:{int(y)}"                 # legacy short form
    else:
        verb = f"CLICK:{int(x)}:{int(y)}:{n}:{mask}"
    return _inject(verb, {"x": x, "y": y, "count": n, "modifiers": modifiers or []})


# ---------------------------------------------------------------------------
# The virtual mouse (daemon 0.8d67, PTRPLAY/PTRSTAT/PTRSTOP).
# A gesture is a list of steps (ticks, h, v, button): the daemon's VBL player applies one step per tick to the
# REAL pointer and holds it `ticks` ticks; a button change posts mouseDown/mouseUp. It keeps playing while the
# front app tracks the mouse itself (menus, window drags, scroll arrows, Finder drags), which a synthetic CLICK
# cannot reach on hardware that has no host mouse. Measured with the prototype on the SE/30 and the G4, 2026-12-05.

PTR_MAX_STEPS = 64          # the daemon's block holds 64 steps
PTR_STRIDE = 24             # pixels per tick while the button is held: tracking loops sample every tick
PTR_MENU_BAR_V = 10         # inside the menu bar on every screen size
PTR_MAX_HOLD = 600          # ticks the button may stay down: while it is, the front app's tracking loop holds the
                            # whole Mac and the daemon answers nothing (G4, 2026-12-05: PTRSTAT came back only
                            # after the release), so a long hold is a long bridge outage


def _ptr_glide(steps, frm, to, button, hold=2):
    """Append intermediate steps from `frm` to `to` (exclusive of `frm`, inclusive of `to`)."""
    (h0, v0), (h1, v1) = frm, to
    n = max(1, int(max(abs(h1 - h0), abs(v1 - v0)) / PTR_STRIDE + 0.999))
    for k in range(1, n + 1):
        steps.append((hold, round(h0 + (h1 - h0) * k / n), round(v0 + (v1 - v0) * k / n), button))


def _ptr_check_holds(steps):
    held = 0
    for t, _h, _v, b in steps:
        held = held + t + 1 if b else 0
        if held > PTR_MAX_HOLD:
            raise ValueError(f"the button stays down {held} ticks; at most {PTR_MAX_HOLD} (10 s): while it is down the "
                             "front app's tracking loop holds the whole Mac and the bridge answers nothing")


def build_gesture(actions) -> list:
    """Turn readable actions into PTRPLAY steps [(ticks, h, v, button), ...]. Pure; raises ValueError.

    Actions (dicts, applied in order, the pointer carrying over):
      {"move": [h, v]}                          go there, button up
      {"click": [h, v], "count": 1|2|3}          click (2 = double-click, within the double-click time)
      {"drag": [[h1, v1], [h2, v2]]}             press at 1, glide to 2, release (window drag, Finder drag)
      {"press": [h, v], "ticks": 60}             press at a point and HOLD (scroll arrow, popup) then release
      {"menu": [title_h, item_v]}                press on a menu title, glide down to the item, release there
      {"wait": ticks}                            hold still
    """
    steps, at = [], None
    if not isinstance(actions, list) or not actions:
        raise ValueError("actions must be a non-empty list")

    def pt(a, key):
        p = a.get(key)
        if not (isinstance(p, (list, tuple)) and len(p) == 2):
            raise ValueError(f"{key}: expected [h, v], got {p!r}")
        return int(p[0]), int(p[1])

    def goto(p, button=0):
        if at is None:
            steps.append((6, p[0], p[1], button))     # a short lead-in: the pointer is there before anything
        elif at != p:
            _ptr_glide(steps, at, p, button)
        return p

    for a in actions:
        if not isinstance(a, dict) or len([k for k in a if k in ("move", "click", "drag", "press", "menu", "wait")]) != 1:
            raise ValueError(f"each action needs exactly one of move/click/drag/press/menu/wait: {a!r}")
        if "wait" in a:
            t = int(a["wait"])
            if at is None:
                raise ValueError("wait before the pointer has a position")
            steps.append((max(0, t), at[0], at[1], 0))
        elif "move" in a:
            at = goto(pt(a, "move"))
            steps.append((2, at[0], at[1], 0))
        elif "click" in a:
            p = pt(a, "click"); n = max(1, min(3, int(a.get("count", 1))))
            at = goto(p)
            steps.append((3, p[0], p[1], 0))
            for _ in range(n):
                steps.append((3, p[0], p[1], 1))
                steps.append((4, p[0], p[1], 0))
        elif "press" in a:
            p = pt(a, "press"); at = goto(p)
            steps.append((3, p[0], p[1], 0))
            steps.append((max(1, int(a.get("ticks", 60))), p[0], p[1], 1))
            steps.append((3, p[0], p[1], 0))
        elif "drag" in a:
            d = a["drag"]
            if not (isinstance(d, (list, tuple)) and len(d) == 2):
                raise ValueError(f"drag: expected [[h1, v1], [h2, v2]], got {d!r}")
            p1, p2 = pt({"p": d[0]}, "p"), pt({"p": d[1]}, "p")
            at = goto(p1)
            steps.append((3, p1[0], p1[1], 0))
            steps.append((10, p1[0], p1[1], 1))      # press and let the app enter its tracking loop
            _ptr_glide(steps, p1, p2, 1, hold=3)
            steps.append((15, p2[0], p2[1], 1))      # settle: the app sees the last position before the release
            steps.append((3, p2[0], p2[1], 0))
            at = p2
        elif "menu" in a:
            h, v = pt(a, "menu")
            title = (h, PTR_MENU_BAR_V)
            at = goto(title)
            steps.append((3, h, PTR_MENU_BAR_V, 0))
            steps.append((15, h, PTR_MENU_BAR_V, 1))     # the menu drops
            _ptr_glide(steps, title, (h + 10, v), 1, hold=3)
            steps.append((15, h + 10, v, 1))             # the item highlights
            steps.append((3, h + 10, v, 0))              # release: MenuSelect returns the item
            at = (h + 10, v)
    _ptr_check_holds(steps)
    if steps[-1][3] != 0:
        raise ValueError("internal: gesture ends with the button down")
    if len(steps) > PTR_MAX_STEPS:
        raise ValueError(f"gesture needs {len(steps)} steps, the daemon holds {PTR_MAX_STEPS}: split it")
    return steps


def gesture_verb(steps) -> str:
    return "PTRPLAY:" + ";".join(f"{t},{h},{v},{b}" for t, h, v, b in steps)


def _ptr_fields(text: str) -> Dict[str, Any]:
    out = {}
    for tok in (text or "").split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def mac_pointer(actions=None, steps=None, wait: bool = True, stop: bool = False) -> Dict[str, Any]:
    """Play a gesture on the guest's REAL pointer with the daemon's virtual mouse (PTRPLAY, 0.8d67)."""
    if stop:
        r = _inject("PTRSTOP", {})
        return {**r, "stopped": True}
    try:
        if steps is not None:
            st = [tuple(int(x) for x in s) for s in steps]
            if any(len(s) != 4 for s in st) or not st or len(st) > PTR_MAX_STEPS:
                raise ValueError(f"steps: 1..{PTR_MAX_STEPS} entries of [ticks, h, v, button]")
            if st[-1][3] != 0:
                raise ValueError("steps: the last step must release the button (button 0)")
            _ptr_check_holds(st)
        else:
            st = build_gesture(actions)
    except (ValueError, TypeError) as e:
        return {"success": False, "error": str(e)}
    ticks = sum(t + 1 for t, _h, _v, _b in st)
    r = _inject(gesture_verb(st), {"steps": len(st), "ticks": ticks})
    msg = r.get("message") or ""
    if not r.get("success") or not msg.startswith("playing"):
        if "PTRPLAY" in msg or not msg:
            r["error"] = r.get("error") or "no PTRPLAY in this daemon (needs 0.8d67)"
        else:
            r["error"] = r.get("error") or msg
        r["success"] = False
        return r
    if not wait:
        return {**r, "state": "playing"}
    deadline = time.time() + ticks / 60.0 + 5.0
    time.sleep(min(ticks / 60.0, 30.0))
    while True:
        s = _inject("PTRSTAT", {})
        f = _ptr_fields(s.get("message") or "")
        if f.get("state") == "idle" or time.time() > deadline:
            break
        time.sleep(0.2)
    done = f.get("state") == "idle"
    out = {**r, "state": f.get("state"), "finished": done, "pointer": f.get("at"), "progress": f.get("idx")}
    if not done:
        out["success"] = False
        out["error"] = "gesture still playing after its own duration + 5 s (PTRSTOP ends it: stop=true)"
    return out


def _ostype_hex(code: str) -> str:
    """4-char OSType -> 8 hex chars (space-padded, Mac convention)."""
    b = code.encode("mac_roman", errors="replace")[:4].ljust(4, b" ")
    return b.hex()


AE_WAIT_DEFAULT_SECONDS = 30.0     # interactive; the daemon's own default
AE_WAIT_MAX_SECONDS = 180.0        # the daemon clamps here too — see applebridge.h


def kahl_compile_errors(node):
    """THINK Project Manager's 'CERR' (KAHL/MAKE's reply, daemon 0.8d84) -> list of dicts.

    A list of 330-byte 'TEXT' items, one per error, laid out (measured 2026-12-11,
    a syntax error on line 5 and an undeclared identifier on line 6):
      +0 short  kind (1 in every error seen)   +2 short line
      +4 short  vRefNum                        +6 long  dirID
      +10 Str63 file name                      +74 Str255 message
    Declared nowhere in THINK's aete. An item of another size or type comes back
    raw instead of guessed at."""
    out = []
    items = node[1] if node and node[0] == "L" else [node]
    for it in items:
        if not (it and it[0] == "D" and it[1] == b"TEXT" and len(it[2]) == 330):
            out.append({"raw": aedesc.to_value(it)})
            continue
        b = it[2]
        kind, line, vref = struct.unpack(">hhh", b[0:6])
        dirid = struct.unpack(">l", b[6:10])[0]
        name = b[11:11 + min(b[10], 63)].decode("mac_roman")
        msg = b[75:75 + b[74]].decode("mac_roman")
        out.append({"file": name, "line": line, "message": msg,
                    "kind": kind, "vRefNum": vref, "dirID": dirid})
    return out


def _decode_tree_reply(stdout, stderr, status, target=None):
    """AEDESC's reply: the direct parameter as a hex-encoded tree. A daemon older
    than 0.8d69 has no AEDESC; the verb then falls through to ToolServer, which
    answers with something that is not hex, or with nothing at all - say THAT
    rather than hand back an empty success."""
    text = (stdout or "").strip()
    if not text:
        if status == 0 and not stderr:
            return {"reply": None, "reply_value": None,
                    "note": "the event was handled and returned no direct parameter (set, "
                            "close and the like do not); a daemon older than 0.8d69 would "
                            "also answer empty - mac_status build= says which"}
        return {}
    try:
        node, params = aedesc.decode_reply(bytes.fromhex(text))
    except ValueError as e:
        return {"success": False,
                "error": (stderr + "; " if stderr else "") +
                         f"reply is not a descriptor tree ({e}): a daemon without AEDESC "
                         "(needs 0.8d69) passes the verb to ToolServer",
                "reply_raw": text[:300]}
    out = {"reply": aedesc.to_text(node) if node is not None else None,
           "reply_value": aedesc.to_value(node) if node is not None else None}
    if params:
        # the reply's other parameters (daemon 0.8d84): a handler's own keywords,
        # e.g. THINK Project Manager's KAHL/MAKE -> CMPD (compiled?) and CERR (errors)
        out["reply_params"] = {k.decode("mac_roman"): aedesc.to_value(n) for k, n in params}
        out["reply_params_text"] = {k.decode("mac_roman"): aedesc.to_text(n) for k, n in params}
        if (target or "").ljust(4)[:4] == "KAHL":
            for k, n in params:
                if k == b"CERR":
                    # THINK's error records are binary in a 'TEXT' descriptor: read them as records
                    out["reply_params"]["CERR"] = kahl_compile_errors(n)
                    out["reply_params_text"].pop("CERR", None)
                if k == b"CMPD":
                    out["compiled"] = aedesc.to_value(n)
    elif node is None:
        out["note"] = "the event was handled and returned no parameter"
    return out


def _read_resources_ranged(conn, path: str, rtype: bytes):
    """host/aete_registry.py read_resource over this connection: the resource
    fork walked in ranges (READFILE/R, daemon 0.8d71), or None without them."""
    return aete_registry.read_resource(
        lambda cmd, t: conn.send_command(cmd, timeout=t), path, rtype)


def _send_fn(conn):
    return lambda cmd, t: conn.send_command(cmd, timeout=t)


def _catalog_path() -> str:
    """One catalog per guest: keyed by the control port this call reaches (D-028)."""
    return os.path.join(os.path.expanduser("~"), ".applebridge", "terminology",
                        f"catalog-{current_port()}.json")


def _catalog_find(creator: str) -> Optional[str]:
    """A path for `creator` out of this guest's catalog cache, preferring an
    application with terminology; None when there is no catalog or no match."""
    try:
        with open(_catalog_path()) as fh:
            files = json.load(fh).get("files", {})
    except (OSError, ValueError):
        return None
    hits = [(p, v["entry"]) for p, v in files.items() if v["entry"].get("creator") == creator]
    hits.sort(key=lambda pe: (pe[1].get("kind") not in ("aete", "aeut"), pe[1].get("type") != "APPL"))
    return hits[0][0] if hits else None


def _gdte(creator: str):
    """Ask a RUNNING program for its terminology: Get AETE ('ascr'/'gdte').
    -> ([aete bytes], "") or (None, why). Through mac_send_apple_event, so the
    pump probe and the bounded wait apply."""
    r = mac_send_apple_event(creator, "ascr", "gdte", parameters="'----':0", wait_seconds=10)
    if not r.get("success"):
        return None, (r.get("error") or f"status {r.get('status')}")
    v = r.get("reply_value")
    items = v if isinstance(v, list) else [v]
    bufs = [bytes.fromhex(i["hex"]) for i in items
            if isinstance(i, dict) and i.get("_type") == "aete" and "hex" in i]
    return (bufs, "") if bufs else (None, "the reply held no 'aete'")


def _merge_models(bufs, full):
    """Several 'aete' descriptors (Get AETE may answer a list) -> one model."""
    suites, complete, whole = [], True, []
    for b in bufs:
        m = aete.model(b, full=full)
        if m is None:
            complete = False
            continue
        suites += m["suites"]
        whole += m.get("whole_suites", [])
        complete = complete and m["complete"]
    return {"suites": suites, "complete": complete, "whole_suites": whole} if suites else None


def mac_app_terminology(path: Optional[str] = None, full: bool = False,
                        suite: Optional[str] = None, creator: Optional[str] = None,
                        dynamic: str = "auto") -> Dict[str, Any]:
    """An application's terminology as data (host/aete.py), from the file or
    from the running program.

    The FILE is read in ranges (READFILE/R, 0.8d71; whole-file READFILE on an
    older daemon). The RUNNING program is asked with Get AETE when the file
    carries 'scsz' - Inside Macintosh's mark of terminology loaded at run time -
    or when only a creator is given: the Finder's file holds 1,828 bytes, the
    running Finder answers 22,688 (dev2019, 2026-12-09).
    """
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "path": path, "error": "Mac not connected"}
        if dynamic not in ("auto", "always", "never"):
            return {"success": False, "error": "dynamic is auto, always or never"}
        if creator is not None and not (isinstance(creator, str) and 1 <= len(creator) <= 4):
            return {"success": False, "error": "creator must be a 1-4 char code"}
        crt = creator.ljust(4) if creator else None
        send = _send_fn(conn)
        live = aete_registry.running(send)
        if not path and not crt:
            return {"success": False, "error": "give path (the file) or creator (a program)"}
        if not path and crt not in live:
            path = _catalog_find(crt)
            if not path:
                return {"success": False, "creator": crt,
                        "error": f"'{crt}' is not running and not in this guest's catalog: give "
                                 "path, launch it, or run mac_app_catalog first"}

        out, file_bufs, kind, has_scsz = {}, [], None, False
        if path:
            ranged = _read_resources_ranged(conn, path, b"aete")
            if ranged is not None:
                meta, found, fetched, types = ranged
                have = {t for t, _ in types}
                if not found and "aeut" in have:
                    got = _read_resources_ranged(conn, path, b"aeut")
                    if got is not None and got[1]:
                        found, kind = got[1], "aeut"
                        fetched += got[2]
                out = {"path": path, **meta, "source": "READFILE/R", "bytes_fetched": fetched,
                       "resource_types": [f"{t}({n})" for t, n in types]}
            else:
                status, stdout, stderr = conn.send_command("READFILE:" + path, timeout=240.0)
                if status != 0:
                    return {"success": False, "path": path,
                            "error": stderr or f"READFILE failed (status {status})"}
                mb = macbinary.decode(base64.b64decode(stdout))
                find = aete_registry.dcmp_finder(_send_fn(conn), dict(aete.extract(mb["rsrc"], b"dcmp")))
                found = [(i, aete_registry.expand(b, find)) for i, b in aete.extract(mb["rsrc"], b"aete")]
                if not found:
                    found = [(i, aete_registry.expand(b, find)) for i, b in aete.extract(mb["rsrc"], b"aeut")]
                    kind = "aeut" if found else None
                types = aete.resource_types(mb["rsrc"])
                have = {t for t, _ in types}
                out = {"path": path,
                       "type": mb["type"].decode("mac_roman", errors="replace"),
                       "creator": mb["creator"].decode("mac_roman", errors="replace"),
                       "source": "READFILE (whole file: a daemon older than 0.8d71 reads no ranges)",
                       "bytes_fetched": len(mb["data"]) + len(mb["rsrc"]),
                       "resource_types": [f"{t}({n})" for t, n in types]}
            has_scsz = "scsz" in have
            crt = crt or out.get("creator")
            file_bufs = [b for _i, b in found[:1] if b is not None]
            kind = kind or ("aete" if file_bufs else None)
            if len(found) > 1:
                out["note"] = (f"{len(found)} '{kind}' resources; shown: id {found[0][0]}. The "
                               "others are usually other languages.")
        else:
            out = {"creator": crt, "name": live.get(crt)}

        bufs, source_note = file_bufs, None
        ask = dynamic == "always" or (dynamic == "auto" and (has_scsz or not path))
        if ask and crt in live:
            got, why = _gdte(crt)
            if got:
                bufs = got
                out["source"] = f"Get AETE (ascr/gdte) from the running {live[crt]}"
                kind = "aete"
                if file_bufs:
                    out["file_aete_bytes"] = len(file_bufs[0])
                    out["file_differs"] = file_bufs != got
            elif path:
                source_note = f"Get AETE was not answered ({why}); the file's terminology is shown"
            else:
                return {"success": False, **out, "error": f"Get AETE was not answered: {why}"}
        elif has_scsz and dynamic != "never":
            out["warning"] = ("the file carries 'scsz': this program loads terminology at run "
                              "time, so the file's 'aete' may be incomplete (the Finder's file: "
                              "1,828 bytes; the running Finder: 22,688). Launch it and ask again.")
        if source_note:
            out["warning"] = source_note

        if not bufs:
            return {"success": True, "scriptable": False, **out,
                    "note": "no 'aete' resource: no Apple Event terminology. It may still "
                            "answer the four required events (aevt/oapp, odoc, pdoc, quit); "
                            "anything else is driven by input (mac_key, mac_menu, mac_click)."}
        m = _merge_models(bufs, bool(full))
        if m is None:
            return {"success": False, **out, "aete_bytes": sum(len(b) for b in bufs),
                    "error": "the terminology did not parse; guest_explore.py aete shows the raw walk"}
        suites = m["suites"]
        if suite:
            want = suite.strip().lower()
            suites = [x for x in suites
                      if x["name"].lower() == want or x["code"].strip().lower() == want]
            if not suites:
                return {"success": False, **out,
                        "error": f"no suite {suite!r}; there are: "
                                 + ", ".join(f"{x['name']} ({x['code']})" for x in m["suites"])}
        else:
            suites = [x for x in suites if x["events"] or x.get("classes") or x.get("enums")]
        res = {"success": True, "scriptable": True, **out, "kind": kind,
               "aete_bytes": sum(len(b) for b in bufs), "complete": m["complete"],
               "suites": suites}
        if m.get("whole_suites") and not suite:
            res["whole_suites"] = m["whole_suites"]
            res["whole_suites_note"] = (
                "listed without terms of their own, which is not 'empty': the program declares "
                "it supports the WHOLE standard suite, terms from AppleScript's 'aeut' (Inside "
                "Macintosh: IAC, ch. 8). TCL 2.0 apps list reqd/core/misc/TEXT this way and "
                "answer count/get/set on windows and documents.")
        if kind == "aeut":
            res["note"] = ("'aeut': the STANDARD terminology a scripting component contributes "
                           "(AppleScript's own), which every scriptable program inherits")
        if not m["complete"]:
            res["warning"] = "the parse stopped early; the vocabulary shown is partial"
        return res
    except Exception as e:                            # noqa: BLE001
        return {"success": False, "path": path, "error": str(e)}


def _version_key(v: str):
    """'0.8d71' -> (0, 8, 71): good enough to compare daemon builds."""
    m = re.match(r"(\d+)\.(\d+)\D*(\d*)", v or "")
    return tuple(int(x or 0) for x in m.groups()) if m else (0, 0, 0)


def mac_app_catalog(roots: Optional[list] = None, refresh: bool = False,
                    max_depth: int = 8, max_folders: int = 3000,
                    include_unscriptable: bool = False) -> Dict[str, Any]:
    """Which programs on this guest carry terminology (host/aete_registry.py).

    Needs READFILE/R (0.8d71): without ranges a catalog would move every
    program on the volume, and is refused instead.
    """
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "error": "Mac not connected"}
        st = mac_status()
        build = (st.get("raw") or "").split("build=")[-1].split(";")[0]
        if _version_key(build) < (0, 8, 71):
            return {"success": False, "build": build,
                    "error": "the catalog needs daemon 0.8d71 (READFILE/R); this one is "
                             f"{build or 'unknown'}. mac_app_terminology still works on one file."}
        if not roots:
            home = st.get("home") or ""
            if ":" not in home:
                return {"success": False, "error": "no roots given and the daemon reports no home volume"}
            roots = [home.split(":", 1)[0] + ":"]
        send = _send_fn(conn)
        r = aete_registry.catalog(send, list(roots), cache_path=_catalog_path(),
                                  refresh=bool(refresh), max_depth=int(max_depth),
                                  max_folders=int(max_folders))
        live = aete_registry.running(send)
        rows = []
        for p, e in sorted(r["entries"].items()):
            scriptable = e.get("kind") in ("aete", "aeut")
            if not (scriptable or include_unscriptable or e.get("dynamic")):
                continue
            row = {"path": p, "type": e.get("type"), "creator": e.get("creator"),
                   "kind": e.get("kind")}
            if e.get("dynamic"):
                row["scsz"] = True
            if scriptable:
                row["events"] = e.get("events")
                row["classes"] = e.get("classes")
                row["suites"] = [f"{s['code']} {s['name']}" for s in e.get("suites", [])]
                if not e.get("parsed", True):
                    row["parsed"] = False
                if e.get("compressed"):
                    row["compressed"] = ("a resource compression this host cannot undo"
                                         " (type 9 needs the 68K emulator Unicorn)")
            if e.get("creator") in live:
                row["running"] = True
            rows.append(row)
        counts = {"candidates": len(r["entries"]),
                  "with_aete": sum(e.get("kind") == "aete" for e in r["entries"].values()),
                  "with_aeut": sum(e.get("kind") == "aeut" for e in r["entries"].values()),
                  "with_scsz": sum(bool(e.get("dynamic")) for e in r["entries"].values()),
                  "unreadable": sum(e.get("kind") == "unreadable" for e in r["entries"].values())}
        res = {"success": True, "roots": roots, **counts,
               **{k: r[k] for k in ("folders_listed", "files_read", "files_reused",
                                    "truncated", "seconds")},
               "cache": _catalog_path(), "programs": rows}
        if r["truncated"]:
            res["warning"] = (f"the walk stopped at max_folders={max_folders}; "
                              "raise it or give narrower roots")
        return res
    except Exception as e:                            # noqa: BLE001
        return {"success": False, "error": str(e)}


def _registry(port=None):
    return aete_tools.load(port or current_port())


def mac_aete_query(question: str, term: Optional[str] = None,
                   program: Optional[str] = None) -> Dict[str, Any]:
    """The registry of scriptable programs as questions (host/aete_tools.py). No guest traffic."""
    progs = _registry()
    if not progs:
        return {"success": False, "error": f"no terminology cache for port {current_port()}: run mac_app_catalog, "
                                           "then host/tools/aete_dbf.py collect"}
    need_term = {"who_understands", "shared_classes", "concept", "path", "handoffs"}
    if question in need_term and not term:
        return {"success": False, "error": f"{question} needs `term`"}
    if question == "programs":
        rows = aete_tools.programs_list(progs, term)
    elif question == "who_understands":
        rows = aete_tools.who_understands(progs, term)
    elif question == "shared_classes":
        rows = aete_tools.shared_classes(progs, term)
    elif question == "script_doors":
        rows = aete_tools.script_doors(progs)
    elif question == "concept":
        rows = aete_graph.concept(progs, term)
    elif question in ("path", "handoffs"):
        if not program:
            return {"success": False, "error": f"{question} needs `program`"}
        try:
            if question == "handoffs":
                return {"success": True, "question": question, **aete_graph.handoffs(progs, program, term)}
            prog, found = aete_tools.pick(progs, program)
            if prog is None:
                return {"success": False, "error": f"{len(found)} programs match {program!r}",
                        "candidates": [f"{p['name']} ({p['creator']})" for p in found[:20]]}
            return {"success": True, "question": question, "program": prog["name"], "creator": prog["creator"],
                    "target": term, **aete_graph.path(prog, term),
                    "next": "mac_ae_call with this reference as `direct`; replace <name>/<id> placeholders, "
                            "change index 1 where another element is meant"}
        except ValueError as e:
            return {"success": False, "error": str(e)}
    elif question == "object_model":
        prog, found = aete_tools.pick(progs, program or term or "")
        if prog is None:
            return {"success": False, "error": f"{len(found)} programs match {program or term!r}",
                    "candidates": [f"{p['name']} ({p['creator']})" for p in found[:20]]}
        return {"success": True, **aete_tools.object_model(prog)}
    else:
        return {"success": False, "error": f"unknown question {question!r}"}
    return {"success": True, "question": question, "count": len(rows), "results": rows[:200],
            **({"truncated": True} if len(rows) > 200 else {})}


# Generated tools (mac_app_enable): name -> (spec, model). They live in TOOLS/TOOL_HANDLERS like the
# others; ENABLED_PATH below brings them back after a restart. TOOLS_CHANGED tells mcp/server.py to send notifications/tools/list_changed.
_GENERATED: Dict[str, Any] = {}
TOOLS_CHANGED = False


def _send_spec(spec, model, args, wait=None):
    """One event of a program's vocabulary, typed JSON arguments -> sent and answered. Shared by the generated
    tools and mac_ae_call, so both build exactly the same event."""
    params = aete_tools.parameters(spec, args, model)
    s = spec["send"]
    # A declared reply is waited for; an event declaring none gets a short wait - long enough for an
    # error reply, short enough that an event which runs a long time does not hold the daemon
    # (KAHL/RUN, 2026-07-27).
    secs = float(wait) if wait is not None else (30.0 if s["reply"] else 5.0)
    result = mac_send_apple_event(s["creator"], s["event_class"], s["event_id"],
                                  parameters=params or None, expect_reply=True, wait_seconds=secs)
    if isinstance(result, dict):
        result.setdefault("sent", {"event": f"{s['event_class']}/{s['event_id']}", "to": s["creator"],
                                   "parameters": params})
    return result


def _generated_handler(name):
    def handler(**args):
        spec, model = _GENERATED[name]
        wait = args.pop("wait_seconds", None)
        try:
            return _send_spec(spec, model, args, wait)
        except (ValueError, KeyError) as e:
            return {"success": False, "error": str(e), "tool": name}
    return handler


# The vocabulary a RUNNING program answers to Get AETE, per (port, creator), for the server's lifetime. The Finder's
# file declares 13 events and no classes; the running Finder (Scripting Extension) 34 and 31 (dev2019, 2026-12-09) -
# so "count windows" is not in the registry's Finder at all (2026-12-10).
_LIVE_MODELS: Dict[Any, Any] = {}


def _live_program(creator: str, name: Optional[str], refresh: bool = False):
    """-> (program dict with the live model, "") or (None, why). Asks only a program that is running."""
    key = (current_port(), creator.ljust(4))
    if key in _LIVE_MODELS and not refresh:
        return _LIVE_MODELS[key], ""
    conn = get_connection()
    live = aete_registry.running(_send_fn(conn))
    if creator.ljust(4) not in live:
        return None, "it is not running (launch_app it to ask it for its full vocabulary)"
    bufs, why = _gdte(creator.ljust(4))
    if not bufs:
        return None, f"Get AETE was not answered: {why}"
    m = _merge_models(bufs, True)
    if m is None:
        return None, "its Get AETE answer did not parse"
    prog = {"path": None, "name": name or live[creator.ljust(4)], "creator": creator.ljust(4), "type": "APPL",
            "model": {**m, "align": False}}
    _LIVE_MODELS[key] = prog
    try:                                              # every registry question (and the graph) sees it from now on
        aete_tools.save_live(current_port(), prog["creator"], prog["name"], prog["model"])
    except OSError:
        pass
    return prog, ""


def mac_ae_call(program: str, event: str, args: Optional[Dict[str, Any]] = None,
                wait_seconds: Optional[float] = None, dry_run: bool = False,
                live: str = "auto") -> Dict[str, Any]:
    """Phase 5 of the aete plan: any catalogued program, any of its events, by its own terms - no mac_app_enable,
    no tool per event. Host-side lookup in the registry cache; the send is the generated tools' own. An event the
    file's terminology lacks is looked up in what the running program answers to Get AETE (live="auto")."""
    if live not in ("auto", "always", "never"):
        return {"success": False, "error": "live is auto, always or never"}
    progs = _registry()
    prog, found = aete_tools.pick(progs, program) if progs else (None, [])
    if prog is None and found:
        creators = {p["creator"] for p in found}
        if len(creators) == 1:
            # Three Toasts share 'CDr3' (2026-12-10): the creator cannot tell them apart, the RUNNING one can.
            rows = _proclist(get_connection()) or []
            running = {r[0] for r in rows if r[2] == next(iter(creators))}
            hit = [p for p in found if p["name"] in running]
            if len(hit) == 1:
                prog = hit[0]
        if prog is None:
            how = "path" if len(creators) == 1 else "creator code or path"
            return {"success": False, "error": f"{len(found)} programs match {program!r} - name one by {how}"
                                               + (" (they share one creator; launch the one you mean and "
                                                  "the running one is chosen)" if len(creators) == 1 else ""),
                    "candidates": [f"{p['name']} ({p['creator']}) {p['path']}" for p in found[:20]]}
    vocabulary, live_why = "registry (the file's aete)", None
    if prog is not None and prog.get("live"):
        vocabulary = f"live Get AETE from the running program (kept {prog['live']})"
    if prog is None or live == "always":
        crt = prog["creator"] if prog else (program if len(program) <= 4 else None)
        lp, live_why = _live_program(crt, prog and prog["name"]) if crt and live != "never" else (None, None)
        if lp is None and prog is None:
            return {"success": False, "error": f"{program!r} is not in this guest's registry"
                                               + (f" and {live_why}" if live_why else "")
                                               + " - mac_app_catalog, or a running program's creator code"}
        if lp is not None:
            prog, vocabulary = lp, "live Get AETE from the running program"
    spec, cands = aete_tools.event_spec(prog, event)
    if spec is None and not cands and live == "auto" and prog.get("path"):
        lp, live_why = _live_program(prog["creator"], prog["name"])
        if lp is not None:
            prog, vocabulary = lp, "live Get AETE from the running program (the file's aete lacks the event)"
            spec, cands = aete_tools.event_spec(prog, event)
    head = {"program": prog["name"], "creator": prog["creator"], "vocabulary": vocabulary}
    if spec is None:
        row = lambda c: {"event": c["event"], "code": c["code"], "suite": c["suite"]}   # noqa: E731
        if cands:
            return {"success": False, **head, "error": f"event {event!r} is ambiguous - name it by code",
                    "candidates": [row(c) for c in cands]}
        near = aete_tools.similar_events(prog, event)
        return {"success": False, **head, "error": f"event {event!r} is not in its vocabulary"
                                                   + (f"; the running program was not asked: {live_why}"
                                                      if live_why else ""),
                **({"similar": [row(c) for c in near]} if near else {}),
                "events": [row(c) for c in aete_tools.tool_specs(prog)][:60]}
    if args is not None and not isinstance(args, dict):
        return {"success": False, **head, "error": "args is a JSON object: {argument: value}"}
    a = aete_tools.normalize_args(spec, args)
    info = {**head, "event": spec["event"], "code": spec["code"], "suite": spec["suite"],
            "reply": spec["send"]["reply"]}
    try:
        if dry_run:
            return {"success": True, **info, "arguments": aete_tools.arguments(spec),
                    "parameters": aete_tools.parameters(spec, a, prog["model"])}
        result = _send_spec(spec, prog["model"], a, wait_seconds)
    except (ValueError, KeyError) as e:
        return {"success": False, **info, "error": str(e), "arguments": aete_tools.arguments(spec)}
    if isinstance(result, dict):
        result["term"] = spec["event"]                 # `event` in the reply is the code it went out as
        result["vocabulary"] = vocabulary
        result.setdefault("program", prog["name"])
    return result


# Enabled programs outlive the server: mac_app_enable writes them here and run() in mcp/server.py registers
# them again at startup (restore_enabled), so an MCP restart no longer takes a program's tools away.
ENABLED_PATH = os.path.join(aete_tools.TERM, "enabled.json")


def _enabled_rows() -> list:
    try:
        with open(ENABLED_PATH) as fh:
            rows = json.load(fh)
        return rows if isinstance(rows, list) else []
    except (OSError, ValueError):
        return []


def _save_enabled(prog: Dict[str, Any], alias: Optional[str], enabled: bool) -> None:
    """Add (or drop) one program in ENABLED_PATH, keyed by port + creator + name - not by path, which moves
    when a later catalog finds a local copy of a program it knew only on a server volume."""
    port = current_port()
    key = (port, prog["creator"], prog["name"].lower())
    rows = [r for r in _enabled_rows() if (r.get("port"), r.get("creator"), str(r.get("name", "")).lower()) != key]
    if enabled:
        rows.append({"port": port, "creator": prog["creator"], "name": prog["name"], "alias": alias})
    os.makedirs(os.path.dirname(ENABLED_PATH), exist_ok=True)
    tmp = ENABLED_PATH + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(rows, fh, indent=1)
    os.replace(tmp, ENABLED_PATH)


def restore_enabled() -> list:
    """Register every remembered program again (server start). -> one line per program, for the log. A program
    gone from its guest's registry stays remembered and is reported, not forgotten."""
    global TOOLS_CHANGED
    lines = []
    for row in _enabled_rows():
        try:
            with using_port(row.get("port")):
                found = [p for p in aete_tools.find(_registry(), row.get("creator") or "")
                         if p["name"].lower() == str(row.get("name", "")).lower()]
                if not found:
                    lines.append(f"{row.get('name')} ({row.get('creator')}) on port {row.get('port')}: "
                                 "not in the registry")
                    continue
                r = mac_app_enable(found[0]["path"], alias=row.get("alias"), _remember=False)
            lines.append(f"{row.get('name')} on port {row.get('port')}: "
                         + (f"{len(r['tools'])} tools" if r.get("success") else r.get("error", "failed")))
        except Exception as e:                         # one bad row must not keep the server from starting
            lines.append(f"{row!r}: {e}")
    TOOLS_CHANGED = False                              # these are part of the first tools/list, not a change
    return lines


_ANALYSES: Dict[str, Dict[str, Any]] = {}


def _find_program(program: str):
    """A program by path, creator code or file name, out of this guest's catalog. -> (path, others) or
    (None, candidates). A name matches many copies (SimpleText lives in 30 folders on dev2019): the startup
    volume's shortest path wins - the one the Finder would most likely launch."""
    if ":" in program:
        return program, []
    try:
        with open(_catalog_path()) as f:
            files = json.load(f).get("files", {})
    except (OSError, ValueError):
        return None, []
    apps = [(p, v["entry"]) for p, v in files.items() if v.get("entry", {}).get("type") == "APPL"]
    hits = [p for p, e in apps if e.get("creator") == program] if len(program) == 4 else []
    if not hits:
        hits = [p for p, _e in apps if p.rsplit(":", 1)[-1].lower() == program.lower()]
    if not hits:
        return None, sorted(p for p, _e in apps if program.lower() in p.rsplit(":", 1)[-1].lower())[:20]
    hits.sort(key=lambda p: (not p.startswith("MeinMac:"), p.count(":"), len(p)))
    return hits[0], hits[1:]


def _analysis(program: str, refresh: bool = False):
    path, others = _find_program(program)
    if path is None:
        return None, {"success": False, "error": f"no application {program!r} in this guest's catalog "
                      "(mac_app_catalog builds it) - or give the full path", "similar": others}
    key = f"{current_port()}|{path}"
    if refresh or key not in _ANALYSES:
        conn = get_connection()
        if not conn.is_connected():
            return None, {"success": False, "error": "Mac not connected"}
        a = app_analyzer.analyze(lambda c, t: conn.send_command(c, timeout=t), path)
        if "error" in a:
            return None, {"success": False, "path": path, "error": a["error"]}
        a["other_copies"] = len(others)
        _ANALYSES[key] = a
    return _ANALYSES[key], None


def mac_binary_patch(src: str, edits, dest: str, why: Optional[str] = None,
                     record: bool = True) -> Dict[str, Any]:
    """Legacy PoC P6 (D-036): patch a COPY of any program on the guest. Reads `src` (both forks), applies `edits`
    (host/rsrc_patch.py), writes the result to `dest` and appends the record to mac/legacy_poc/manifest.json."""
    import tempfile
    import rsrc_patch as RP
    if not src or not dest:
        return {"success": False, "error": "src and dest are Mac paths"}
    if src.strip().lower() == dest.strip().lower():
        return {"success": False, "error": "refused: dest is src - D-036 patches a copy, never the original"}
    if isinstance(edits, str):
        try:
            edits = json.loads(edits)
        except ValueError as e:
            return {"success": False, "error": f"edits is not JSON: {e}"}
    if isinstance(edits, dict):
        edits = edits.get("edits", [edits])
    with tempfile.TemporaryDirectory() as d:
        orig = os.path.join(d, "src.bin")
        got = mac_get_file(src, orig, format="macbinary")
        if not got.get("success"):
            return {"success": False, "stage": "read", "error": got.get("error")}
        try:
            out, done, info = RP.patch_file(open(orig, "rb").read(), edits)
        except RP.PatchError as e:
            return {"success": False, "stage": "patch", "error": str(e)}
        res_path = os.path.join(d, "dest.bin")
        open(res_path, "wb").write(out)
        put = mac_put_file(res_path, dest)
        if not put.get("success"):
            return {"success": False, "stage": "write", "error": put.get("error")}
    res = {"success": True, "src": src, "dest": dest, "edits": done, **info}
    if record:
        try:
            gname = next((g.name for g in guest_table.load() if g.ctrl_port == current_port()), None)
        except Exception:  # noqa: BLE001  - a record without a guest name is still a record
            gname = None
        res["record"] = RP.record(info, done, src, dest, guest=gname or f"port {current_port()}", why=why)
    res["next"] = "launch_app(dest) and look (mac_screenshot); the original is unchanged"
    return res


_OBSERVE_BUILD = (0, 8, 82)
_OBSERVE_TRAPS = ["GetResource", "Pack8", "MenuSelect", "GetNewDialog", "NewWindow", "NewCWindow", "DisposeWindow",
                  "ExitToShell"]


def _observe(path: str, seconds: float) -> Dict[str, Any]:
    """Launch `path` with ABCore recording (the AE Manager hook included) and return its own trace entries.
    The recorder's previous mask and filter are put back afterwards. Legacy PoC P5, D-038."""
    import time
    import core_records as CR
    import behaviour_diff
    conn = get_connection()
    build = _daemon_build()
    if _version_key(build) < _OBSERVE_BUILD:
        return {"error": f"observe needs daemon 0.8d82 (the AE Manager hook); this one is {build or 'unknown'}"}
    if not _host_has("trace"):
        return {"error": f"TRACE: {_OLD_HOST}"}
    core = CR.parse_kv(_core_cmd(conn, "CORE").splitlines()[0])
    if core.get("version", 0) < 4:
        return {"error": f"the installed ABCore is layout {core.get('version')}; observing needs layout 4 "
                         "(mac/abcore, reboot after installing)"}
    prior_mask, prior_filter, seq = core.get("armed", 0), core.get("a5filter", 0), core.get("seq", 0)
    own = int.from_bytes(_memread(conn, 0x904, 4)[1], "big")
    entries, a5, notes = [], None, []
    try:
        _core_cmd(conn, "TRACE:FILTER:0")
        _core_cmd(conn, "CORE:ARM:%X" % (CR.mask_for(_OBSERVE_TRAPS) | (prior_mask & 0x800)))
        now = CR.parse_kv(_core_cmd(conn, "CORE").splitlines()[0])
        if not now.get("aehook"):
            notes.append("the AE Manager hook was refused (an AE Manager whose dispatcher does not begin "
                         "cmpi.b/bcc.w): Apple Events are not observed, the rest is")
        status, _, stderr = conn.send_command("LAUNCH:" + path, timeout=20.0)
        if status != 0:
            return {"error": f"launch of {path} failed: {stderr.strip() or status}"}
        end = time.time() + max(2.0, float(seconds))
        while True:
            time.sleep(0.15 if a5 is None else 0.7)    # unfiltered until the program's A5 is known: read fast
            while True:
                _, got = CR.parse_trace(_core_cmd(conn, "TRACE:READ:%X:80" % seq))
                if not got:
                    break
                entries += got
                seq = got[-1]["seq"]
                if len(got) < 80:
                    break
            if a5 is None:
                for e in entries:
                    v = int(e["a5"][1:], 16)
                    if e["trap"] == "GetResource" and (e.get("detail") or "").startswith("CODE") and v not in (own, 0):
                        a5 = v
                        _core_cmd(conn, "TRACE:FILTER:%X" % a5)      # from here on only the program
                        break
            if time.time() >= end:
                break
    finally:
        _core_cmd(conn, "TRACE:FILTER:%X" % prior_filter)
        _core_cmd(conn, "CORE:ARM:%X" % prior_mask if prior_mask else "CORE:DISARM")
    if a5 is None:
        return {"error": f"{path} launched, but loaded no CODE under a new A5: it was probably running already "
                         "(quit it first - what it installs, it installs at launch)", "entries_seen": len(entries)}
    mine = [e for e in entries if int(e["a5"][1:], 16) == a5]
    # ABCore's 'dropped' counts every wrap of the ring, read or not; a call the filter rejects takes no number.
    # So a LOST entry is a gap in the sequence numbers read.
    gaps = [(a["seq"], b["seq"]) for a, b in zip(entries, entries[1:]) if b["seq"] > a["seq"] + 1]
    if entries and entries[0]["seq"] > core.get("seq", 0) + 1:
        gaps.insert(0, (core.get("seq", 0), entries[0]["seq"]))
    lost = sum(b - a - 1 for a, b in gaps)
    # A gap that ends at or after the program's first entry we saw may hold the program's own calls - FileMaker 3's
    # aevt/oapp install was lost exactly so on dev2019 (2026-12-10) and the report called the handler missing. Then
    # an event NOT seen is not an event NOT installed; behaviour_diff says so instead of reporting absence.
    incomplete = behaviour_diff.may_hold_own(gaps, mine[0]["seq"] if mine else None)
    if lost:
        notes.append(f"{lost} trace entries were overwritten before they were read: the picture is incomplete"
                     + (" - some of them may be this program's own" if incomplete else
                        " (all before this program's first recorded call)"))
    return {"a5": "$%X" % a5, "seconds": seconds, "entries": mine, "notes": notes, "incomplete": incomplete,
            "gaps": gaps}


def mac_app_analyze(program: str, probe: bool = False, menus: bool = True,
                    refresh: bool = False, observe_seconds: float = 0) -> Dict[str, Any]:
    """Phase 8 of the aete plan: the layers below a dictionary for one program - SIZE, aedt, MENU/MBAR,
    optionally a probe of the running program for events it handles without declaring them, and (legacy PoC P5)
    an observation: the program launched under ABCore, its declared behaviour joined with what it did."""
    a, err = _analysis(program, refresh)
    if err:
        return err
    res = {"success": True, **{k: v for k, v in a.items() if k not in ("menus", "menu_commands")}}
    res["menu_commands_count"] = len(a["menu_commands"])
    if menus:
        res["menus"] = [{"id": m["id"], "title": m["title"], **({"in_menu_bar": True} if m.get("in_menu_bar")
                         else {}), **({"runtime": m["runtime"]} if m.get("runtime") else {}),
                         "items": [i["name"] + (f"  [cmd-{i['key']}]" if i.get("key") else "")
                                   + (f"  [submenu {i['submenu']}]" if i.get("submenu") else "")
                                   for i in m["items"]]} for m in a["menus"]]
    if probe:
        creator = a.get("creator")
        declared = (a.get("dictionary") or {}).get("declared_events") or ()

        def send(cls, eid):
            return mac_send_apple_event(creator, cls, eid, wait_seconds=8).get("status")
        res["probe"] = app_analyzer.probe_events(send, declared)
    if observe_seconds:
        import behaviour_diff
        try:
            o = _observe(a["path"], observe_seconds)
        except RuntimeError as e:
            o = {"error": str(e)}
        if "error" in o:
            res["observed"] = {"error": o["error"]}
        else:
            d = behaviour_diff.diff(a, o["entries"], incomplete=o.get("incomplete", False))
            res["observed"] = {"a5": o["a5"], "seconds": o["seconds"], "entries": len(o["entries"]), **d,
                               **({"notes": o["notes"]} if o["notes"] else {}),
                               "still_running": "the program was left running: quit it before observing again"}
    res["how_to_call"] = ("a menu command by name: mac_menu_front(program=..., title=..., name=...) - Route B, "
                          "every item; a Command key: mac_menu(key=...) with the program frontmost. Events "
                          "it handles: mac_send_apple_event / mac_ae_call by code")
    return res


OSAX_DIR = "MeinMac:AppleBridge Osax:"
SCRIPTING_ADDITIONS = "MeinMac:System Folder:Extensions:Scripting Additions:"


def mac_osax_build(spec: Dict[str, Any], folder: str = OSAX_DIR, install: bool = False) -> Dict[str, Any]:
    """Phase 7 of the aete plan: a Scripting Addition from a specification (host/osax_gen.py), built on the guest
    with MPW over ToolServer, checked where MPW is silent, and optionally installed. Lesson 10 built one by hand:
    five builds, four wrong, two of them silently - the entry point and a rounding (2026-12-06)."""
    try:
        gen = osax_gen.generate(spec)
    except (ValueError, TypeError) as e:
        return {"success": False, "stage": "specification", "error": str(e)}
    lint = c89_lint.check(gen["c"])                  # reports, does not block: the compiler is the verdict
    conn = get_connection()
    if not conn.is_connected():
        return {"success": False, "error": "Mac not connected"}
    d = folder if folder.endswith(":") else folder + ":"
    sub = d + gen["base"] + ":"
    for f in (d, sub):
        conn.send_command("MKDIR:" + f.rstrip(":"), timeout=20)          # "exists" is fine
    for fn, text in ((gen["base"] + ".c", gen["c"]), (gen["base"] + ".r", gen["r"]), ("BuildIt", gen["buildit"])):
        w = mac_write_file(sub + fn, text)
        if not w.get("success"):
            return {"success": False, "stage": "write", "file": sub + fn, "error": w.get("error")}
    conn.send_command(f"Directory '{sub}'", timeout=20)
    steps = []
    for label, cmd in osax_gen.build_steps(spec):
        st, _out, err = conn.send_command(cmd, timeout=240)
        steps.append({"step": label, "status": st})
    logs = {}
    for f in ("sc.err", "link.err", "rez.err"):
        r = mac_read_file(sub + f)
        logs[f] = (r.get("content") or "").strip() if r.get("success") else ""
    res = {"name": gen["name"], "folder": sub, "class": gen["class"], "id": gen["id"], "resource": gen["resname"],
           "steps": steps}
    errors, warnings = [], []
    for f, t in logs.items():
        e, w = osax_gen.log_findings(t)
        errors += [f"{f}: {x}" for x in e]
        warnings += [f"{f}: {x}" for x in w]
    if warnings:
        res["warnings"] = warnings
    if lint:
        res["c89"] = {"findings": lint, "remedies": c89_lint.remedies(lint)}
    path = sub + gen["name"]
    got = _read_resources_ranged(conn, path, b"osax")
    if not got or not got[1] or not got[1][0][1]:
        return {"success": False, "stage": "build", **res, "errors": errors or ["no 'osax' resource was built"]}
    code = got[1][0][1]
    checks = {"entry_at_offset_0": osax_gen.entry_ok(code), "code_bytes": len(code),
              "type": got[0].get("type"), "creator": got[0].get("creator")}
    a = _read_resources_ranged(conn, path, b"aete")
    m = aete.model(a[1][0][1]) if a and a[1] and a[1][0][1] else None
    ev = (m or {}).get("suites", [{}])[0].get("events", [{}])[0] if m else {}
    want = osax_gen.normalize(spec)
    checks["aete_matches"] = bool(ev) and ev.get("code") == f"{gen['class']}/{gen['id']}" and ev.get("name") == \
        want["command"] and [p["keyword"] for p in ev.get("named", [])] == [p["keyword"] for p in want["named"]]
    res["checks"] = checks
    if errors or not checks["entry_at_offset_0"] or not checks["aete_matches"]:
        why = errors or (["the code does not begin with main (LINK A6): the Apple Event Manager would jump into "
                          "a helper"] if not checks["entry_at_offset_0"] else
                         ["the 'aete' read back does not match the specification"])
        return {"success": False, "stage": "check", **res, "errors": why}
    if install:
        st, _o, err = conn.send_command(f"Duplicate -y '{path}' '{SCRIPTING_ADDITIONS}'", timeout=60)
        if st != 0:
            return {"success": False, "stage": "install", **res,
                    "error": (err or f"Duplicate answered {st}").strip() + " - an osax the system has loaded is "
                             "busy until a restart: rename it with a new name, or restart first"}
        res["installed"] = SCRIPTING_ADDITIONS + gen["name"]
        res["next"] = (f"restart the guest (mac_reboot): an osax is loaded at startup. Then call it through any "
                       f"program, e.g. mac_send_apple_event('MACS', '{gen['class']}', '{gen['id']}') - the Finder "
                       "does not handle it, so the system's osax does")
    else:
        res["next"] = "install=true to copy it into Scripting Additions; a restart loads it"
    return {"success": True, **res}


def mac_app_enable(program: str, alias: Optional[str] = None, disable: bool = False,
                   _remember: bool = True) -> Dict[str, Any]:
    """Register (or remove) one program's events as tools. Host only: reads the registry cache."""
    global TOOLS_CHANGED
    prog, found = aete_tools.pick(_registry(), program)
    if prog is None:
        return {"success": False, "error": f"{len(found)} programs match {program!r} - name one by creator "
                                           "code or path", "candidates": [f"{p['name']} ({p['creator']})"
                                                                          for p in found[:20]]}
    specs = aete_tools.tool_specs(prog, alias=alias, port=current_port())
    names = {s["name"] for s in specs}
    if disable:
        gone = [n for n, (sp, _m) in _GENERATED.items() if sp["send"]["path"] == prog["path"]]
        for n in gone:
            _GENERATED.pop(n, None)
            TOOL_HANDLERS.pop(n, None)
        TOOLS[:] = [t for t in TOOLS if t["name"] not in gone]
        TOOLS_CHANGED = TOOLS_CHANGED or bool(gone)
        if _remember:
            _save_enabled(prog, alias, enabled=False)
        return {"success": True, "program": prog["name"], "removed": sorted(gone)}
    clash = sorted(n for n in names if n in TOOL_HANDLERS and n not in _GENERATED)
    if clash:
        return {"success": False, "error": f"would shadow existing tools {clash}: pass another alias"}
    TOOLS[:] = [t for t in TOOLS if t["name"] not in names]
    for s in specs:
        schema = json.loads(json.dumps(s["inputSchema"]))
        schema["properties"]["wait_seconds"] = {
            "type": "number", "description": "How long to wait for the reply (default 30 s with a declared "
                                             "reply, 5 s without; at most 180)."}
        schema["properties"]["guest"] = GUEST_PARAM
        TOOLS.append({"name": s["name"], "description": s["description"], "inputSchema": schema})
        _GENERATED[s["name"]] = (s, prog["model"])
        TOOL_HANDLERS[s["name"]] = _generated_handler(s["name"])
    TOOLS_CHANGED = True
    if _remember:
        _save_enabled(prog, alias, enabled=True)
    return {"success": True, "program": prog["name"], "creator": prog["creator"], "path": prog["path"],
            "tools": [{"name": s["name"], "event": f"{s['send']['event_class']}/{s['send']['event_id']}",
                       "required": s["inputSchema"]["required"]} for s in specs],
            "next": f"launch_app the program if it is not running, then call the tools; "
                    f"mac_aete_query(question='object_model', program={prog['creator']!r}) shows what to reference"}


def mac_send_apple_event(target_creator: str, event_class: str, event_id: str,
                         direct_object: Optional[str] = None,
                         parameters: Optional[str] = None,
                         expect_reply: bool = True,
                         wait_seconds: float = AE_WAIT_DEFAULT_SECONDS,
                         skip_pump_probe: bool = False) -> Dict[str, Any]:
    """Send an arbitrary Apple Event to a scriptable app and return its reply.

    The wait is bounded and stated, because on a cooperative scheduler blocking
    the daemon blocks the guest: `expect_reply=False` sends kAENoReply and
    cannot block at all, and `wait_seconds` (<= 180) caps the rest. Sending an
    event whose vocabulary declares reply 'null' and then waiting for one is how
    the 2026-07-27 KAHL/RUN took the emulator down.
    """
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "error": "Mac not connected"}
        for label, val in (("target_creator", target_creator),
                           ("event_class", event_class), ("event_id", event_id)):
            if not isinstance(val, str) or not (1 <= len(val) <= 4):
                return {"success": False, "error": f"{label} must be a 1-4 char code"}
        do_b64 = ""
        tree = None
        if parameters is not None and parameters.strip():
            if direct_object:
                return {"success": False,
                        "error": "give direct_object OR parameters, not both: in parameters "
                                 "a text direct object is '----':\"text\""}
            try:
                tree = aedesc.encode_params(aedesc.parse(parameters))
            except ValueError as e:
                return {"success": False, "error": f"parameters: {e}"}
            do_b64 = base64.b64encode(tree).decode("ascii")
        elif direct_object:
            do_b64 = base64.b64encode(
                direct_object.encode("mac_roman", errors="replace")).decode("ascii")
        if expect_reply:
            secs = max(1.0, min(AE_WAIT_MAX_SECONDS, float(wait_seconds)))
        else:
            secs = 0.0
        ticks = int(secs * 60)

        # A no-reply send cannot learn anything: `status == 0` means the Apple
        # Event Manager accepted it for DELIVERY. So ask first whether the
        # target is reading at all — the one place where "delivered" gets
        # mistaken for "done". See host/pump_probe.py for why this is narrow.
        probe_info = None
        want, ptarget, why = pump_probe.should_probe(
            "mac_send_apple_event",
            {"expect_reply": expect_reply, "skip_pump_probe": skip_pump_probe,
             "target_creator": target_creator})
        if want:
            t0 = time.monotonic()
            pstatus, _pout, _perr = conn.send_command(
                pump_probe.probe_verb(_ostype_hex(ptarget)), timeout=8.0)
            probe_info = pump_probe.read_probe(pstatus, time.monotonic() - t0)
            # Blocked ONLY when the target is running and not reading. A
            # target that is not running at all fails loudly on the send
            # itself (-600), and swallowing that into "not read" would hide a
            # plain error behind a subtle one.
            if not probe_info["pumping"] and probe_info["target_running"]:
                return pump_probe.pending_result(
                    "mac_send_apple_event",
                    {"target_creator": target_creator}, probe_info)
        elif skip_pump_probe or not expect_reply:
            # A skip that leaves no trace is a check nobody can tell was not
            # made. Recorded so a later reader sees WHY nothing was probed.
            probe_info = {"skipped": True, "why": why}

        verb = (f"{'AEDESC' if tree is not None else 'AESEND'}:"
                f"{_ostype_hex(target_creator)}:{_ostype_hex(event_class)}:"
                f"{_ostype_hex(event_id)}:{do_b64}:{ticks}")
        # Our own read has to outlast the daemon's bound, or we would report a
        # timeout the daemon has not reached yet and leave the caller unsure
        # which side gave up.
        status, stdout, stderr = conn.send_command(verb, timeout=secs + 20.0)
        out = {
            "success": status == 0,
            "status": status,
            "target": target_creator,
            "event": f"{event_class}/{event_id}",
            "waited_for_reply": expect_reply,
            "wait_seconds": secs if expect_reply else 0,
            "reply": stdout if stdout else None,
            "error": stderr if stderr else None,
            "probe": probe_info,
        }
        if tree is not None:
            out.update(_decode_tree_reply(stdout, stderr, status, target_creator))
        return out
    except Exception as e:
        return {"success": False, "error": str(e)}


# CLIPGET:<type> / CLIPSET:<type>:<len> and CLIPSET past 8 KB need daemon 0.8d74. An older daemon does not refuse
# them: CLIPGET:PICT falls through to ToolServer and answers STATUS:0 with nothing, CLIPSET:PICT:<n> parses as a
# zero-length TEXT and EMPTIES the clipboard, a text over 8 KB was cut in silence. So the host asks the build first.
_CLIP_TYPED = (0, 8, 74)
_CLIP_TEXT_OLD_LIMIT = 8000
CLIP_DIR = os.path.join(os.path.expanduser("~"), ".applebridge", "clipboard")


def _daemon_build() -> str:
    raw = mac_status().get("raw") or ""
    return raw.split("build=")[-1].split(";")[0] if "build=" in raw else ""


def _host_has(feature: str) -> bool:
    """Does the host server serving this guest route `feature` (MACSTATUS hostfeat=)? A daemon can be newer than
    its host server - the Duo on 0.8d75 behind an old agent answered SETCLOCK with an empty STATUS:0 (2026-12-10)."""
    raw = mac_status().get("raw") or ""
    for part in raw.split(";"):
        if part.startswith("hostfeat="):
            return feature in part[len("hostfeat="):].split(",")
    return False


_OLD_HOST = ("the host server serving this guest is older than this feature and would hand the verb to ToolServer "
             "(or, for CLIPSET, decode it as text): restart its agent - host/deploy_host.sh, or "
             "launchctl kickstart -k gui/$UID/de.390er.applebridge-host[-<guest>]")


def _clip_type(scrap_type: Optional[str]) -> str:
    t = (scrap_type or "TEXT")
    if len(t) > 4:
        raise ValueError(f"a scrap type is 4 characters: {t!r}")
    return t.ljust(4)


def _clip_needs_new_daemon(what: str) -> Optional[Dict[str, Any]]:
    build = _daemon_build()
    if _version_key(build) < _CLIP_TYPED:
        return {"success": False, "build": build,
                "error": f"{what} needs daemon 0.8d74; this one is {build or 'unknown'} (mac_update_daemon). An older "
                         "daemon would answer it wrongly in silence, so it is not sent."}
    if not _host_has("cliptype"):
        return {"success": False, "build": build, "error": f"{what}: {_OLD_HOST}"}
    return None


def mac_clipboard_get(type: Optional[str] = None, host_path: Optional[str] = None) -> Dict[str, Any]:
    """Read the guest scrap (clipboard): TEXT as text; another type (PICT, ...) as bytes into a host file."""
    try:
        st = _clip_type(type)
    except ValueError as e:
        return {"success": False, "error": str(e)}
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "error": "Mac not connected"}
        exact = _version_key(_daemon_build()) >= _CLIP_TYPED and _host_has("cliptype")
        if st == "TEXT" and not host_path and not exact:
            # an old daemon: the plain reply, whose trailing line ends the reply parser strips
            status, stdout, stderr = conn.send_command("CLIPGET", timeout=30.0)
            return {
                "success": status == 0,
                "text": stdout if stdout else "",
                "error": stderr if stderr else None,
            }
        if not exact:
            return _clip_needs_new_daemon(f"CLIPGET:{st}")
        status, stdout, stderr = conn.send_command(f"CLIPGET:{st}", timeout=120.0)
        if status != 0:
            return {"success": False, "status": status, "error": stderr or f"CLIPGET:{st} failed"}
        data = base64.b64decode(stdout or "")
        if st == "TEXT" and not host_path:
            # base64 carries the text exactly - a final CR included, which the plain reply loses (2026-12-10)
            return {"success": True, "text": data.decode("mac_roman"), "error": None}
        if not data:
            return {"success": True, "type": st, "bytes": 0, "empty": True,
                    "note": f"the clipboard holds no '{st}'"}
        os.makedirs(CLIP_DIR, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        ext = ".pict" if st == "PICT" else ".bin"
        path = host_path or os.path.join(CLIP_DIR, f"clip-{stamp}{ext}")
        result: Dict[str, Any] = {"success": True, "type": st, "bytes": len(data), "path": path}
        with open(path, "wb") as fh:
            # a PICT FILE has 512 header bytes in front of the picture; programs that open .pict expect them
            fh.write((bytes(512) if st == "PICT" else b"") + data)
        if st == "PICT":
            import pict_decode
            top, left, bottom, right = pict_decode.frame(data)
            result["frame"] = {"width": right - left, "height": bottom - top}
            try:
                img = pict_decode.decode(data)
                png = os.path.splitext(path)[0] + ".png"
                with open(png, "wb") as fh:
                    fh.write(img["png"])
                result["png"] = png
                result["depth"] = img["depth"]
            except Exception as e:                    # the bytes are saved either way; say why there is no preview
                result["png_note"] = f"no preview: {e}"
        return result
    except Exception as e:
        return {"success": False, "error": str(e)}


def _image_size(path: str):
    """(width, height) of a PNG or GIF from its header, else None. pict_encode.py defaults to 200x200: without the
    size a 160x120 picture arrived squeezed into a square (2026-12-10)."""
    import struct
    with open(path, "rb") as fh:
        head = fh.read(32)
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", head[16:24])
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return struct.unpack("<HH", head[6:10])
    return None


def _picture_from_file(path: str) -> bytes:
    """A host file -> PICT bytes for the scrap. .pict/.pct as they are (a file's 512-byte header dropped); any other
    image through host/tools/pict_encode.py (needs Pillow, so it runs in its own `uv run --with Pillow`)."""
    import pict_decode
    with open(path, "rb") as fh:
        head = fh.read()
    if path.lower().endswith((".pict", ".pct")) or pict_decode.strip_file_header(head)[10:12] == b"\x00\x11":
        return pict_decode.strip_file_header(head)
    import subprocess
    import tempfile
    out = tempfile.mkdtemp(prefix="clippict-")
    enc = os.path.join(_HOST_DIR, "tools", "pict_encode.py")
    size = _image_size(path)
    r = subprocess.run(["uv", "run", "--with", "Pillow", "python", enc, path, out, "--system-palette"]
                       + (["--size", f"{size[0]}x{size[1]}"] if size else []),
                       capture_output=True, text=True, timeout=180)
    pict = os.path.join(out, "splash.pict")
    if r.returncode != 0 or not os.path.exists(pict):
        raise ValueError(f"could not turn {os.path.basename(path)} into a PICT: {(r.stderr or r.stdout)[-300:]}")
    with open(pict, "rb") as fh:
        return fh.read()


def mac_clipboard_set(text: Optional[str] = None, host_path: Optional[str] = None,
                      type: Optional[str] = None) -> Dict[str, Any]:
    """Set the guest scrap (clipboard): `text` as TEXT, or a host file - a picture (.pict, or .png/.jpg/.gif
    converted to an 8-bit PICT) or raw bytes of `type`."""
    try:
        if (text is None) == (host_path is None):
            return {"success": False, "error": "give either text or host_path"}
        if host_path is not None:
            if not os.path.exists(host_path):
                return {"success": False, "error": f"no such file: {host_path}"}
            st = _clip_type(type or ("PICT" if not host_path.lower().endswith((".txt", ".bin")) else "TEXT"))
            if st == "PICT":
                data = _picture_from_file(host_path)
            else:
                with open(host_path, "rb") as fh:
                    data = fh.read()
        else:
            st = _clip_type(type)
            data = (text or "").encode("mac_roman", errors="replace")
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "error": "Mac not connected"}
        if st != "TEXT" or len(data) > _CLIP_TEXT_OLD_LIMIT:
            refusal = _clip_needs_new_daemon(f"CLIPSET of {len(data)} bytes of '{st}'")
            if refusal:
                return refusal
        b64 = base64.b64encode(data).decode("ascii")
        verb = "CLIPSET:" + b64 if st == "TEXT" else f"CLIPSET:{st}:" + b64
        status, stdout, stderr = conn.send_command(verb, timeout=60.0 + len(data) / 20000.0)
        result = {
            "success": status == 0,
            "type": st,
            "bytes": len(data),
            "message": stdout if stdout else None,
            "error": stderr if stderr else None,
        }
        if st == "PICT" and status == 0:
            import pict_decode
            top, left, bottom, right = pict_decode.frame(data)
            result["frame"] = {"width": right - left, "height": bottom - top}
        return result
    except Exception as e:
        return {"success": False, "error": str(e)}


def mac_status() -> Dict[str, Any]:
    """Report bridge liveness. MACSTATUS is answered host-side, so it works even
    when the daemon is down — letting the caller see WHICH layer is broken."""
    try:
        conn = get_connection()
        status, stdout, stderr = conn.send_command("MACSTATUS", timeout=8.0)
    except Exception as e:
        # Refused => nothing listens: the host server itself is down. A TIMEOUT
        # is a different answer: something accepted the connection and did not
        # reply, which an older host server did behind a long command
        # (2026-12-16, a `Files -r` over AppleShare) — reporting that as "not
        # running" sent the reader to restart a server that was merely busy.
        timed_out = isinstance(e, TimeoutError) or "timed out" in str(e).lower() \
            or "errno 60" in str(e).lower()
        return {
            "success": False,
            "host_server_running": None if timed_out else False,
            "daemon_connected": None if timed_out else False,
            "error": str(e),
            **({"hint": "the control port accepted the request but did not answer in time — "
                        "the host server is probably busy with a long command (a host server "
                        "older than 2026-12-16 serves one request at a time); it is not "
                        "necessarily down"} if timed_out else {}),
        }

    f = {}
    for part in (stdout or "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            f[k.strip()] = v.strip()

    def _int(k):
        try:
            return int(f[k])
        except (KeyError, ValueError):
            return None

    def _bool(k):
        return (f[k] == "1") if k in f else None

    idle = None
    try:
        idle = float(f["idle_seconds"])
    except (KeyError, ValueError):
        pass

    return {
        "success": status == 0,
        "host_server_running": True,
        "daemon_connected": _bool("host_connected"),
        "daemon_responding": _bool("daemon_responding"),
        "toolserver_running": _bool("toolserver"),
        "idle_seconds": idle,
        "missed_heartbeats": _int("missed_heartbeats"),
        "rx_count": _int("rx"),
        "tx_count": _int("tx"),
        "err_count": _int("err"),              # error responses (STATUS != 0); None on pre-telemetry daemons
        "last_latency_ms": _int("lat"),        # last real command's RX->TX round-trip, ms
        "last_error": (f.get("lasterr") or None),   # short tag of the most recent error (auth/launch/cmd fail/...)
        "uptime_seconds": _int("uptime"),
        # WHICH link this is. uptime/rx/tx/err are cumulative for the daemon
        # PROCESS and simply continue across a redial, so they cannot answer
        # "did the connection I started my work on survive?". These can:
        # `link_id` changes on every accepted link, and changes even across a
        # host-server restart, where a bare counter would restart at 1 and
        # silently collide with an earlier link of the same number.
        "link_generation": _int("link_generation"),
        "link_epoch": f.get("link_epoch") or None,
        "link_id": (f"{f['link_epoch']}:{f['link_generation']}"
                    if f.get("link_epoch") and f.get("link_generation") else None),
        "home": f.get("home") or None,   # daemon install folder (for self-update staging)
        # A command holds the daemon link right now: the host answered without
        # asking the daemon (a STAT would interleave with the command's reply).
        # daemon_responding is then 0 by construction, not a sign of a hang.
        "daemon_busy": _bool("daemon_busy") or False,
        "busy_seconds": (float(f["busy_seconds"]) if f.get("busy_seconds") else None),
        "busy_command": f.get("busy_cmd") or None,
        "raw": stdout,
    }


def mac_appletalk_browse(entity_type: str = "AFPServer", zone: str = "*",
                         name: str = "=") -> Dict[str, Any]:
    """List visible AppleTalk entities via the daemon's NBP lookup.

    The wire verb takes its fields positionally (type:zone:object), so the
    arguments are ordered here to match rather than named on the wire.
    """
    verb = "NBPLOOK:{}:{}:{}".format(entity_type or "AFPServer",
                                     zone or "*", name or "=")
    try:
        conn = get_connection()
        # Above the daemon's ~3 s NBP retry window plus transport slack.
        status, stdout, stderr = conn.send_command(verb, timeout=25.0)
    except Exception as e:
        return {"success": False, "error": str(e)}

    if status != 0:
        # AppleTalk off / driver error — distinct from "nothing answered".
        return {"success": False, "error": stderr or stdout or "NBP lookup failed",
                "entity_type": entity_type, "zone": zone}

    entities = []
    for line in (stdout or "").replace("\r", "\n").split("\n"):
        if not line.strip():
            continue
        f = line.split("\t")
        if len(f) >= 4:
            entities.append({"name": f[0], "type": f[1], "zone": f[2],
                             "address": f[3]})
    return {
        "success": True,
        "entity_type": entity_type,
        "zone": zone,
        "count": len(entities),
        "entities": entities,
        # A lookup that answers with nothing is a valid result, not an error —
        # say so, so an empty list doesn't read as a broken call.
        "note": (stderr or None) if stderr else
                (None if entities else "no entities answered this lookup"),
    }


def bridge_doctor_tool() -> Dict[str, Any]:
    """Cross-layer stack diagnosis.

    Deliberately runs the probes LOCALLY rather than over the control port: the
    single most useful moment for this tool is when the host server is the
    broken layer, and a control-port round-trip would fail exactly then. When
    the port IS reachable, mac_status is merged in for the daemon-side view.
    """
    try:
        report = bridge_doctor.collect()
    except Exception as e:
        return {"success": False, "error": f"probe failed: {e}"}

    result = {
        "success": True,
        "verdict": report["verdict"],          # ok | info | warn | error
        "ok": report["ok"],
        "findings": report["findings"],        # ranked; each may carry a `fix`
        "probes": report["probes"],
        "text": bridge_doctor.format_text(report),
    }
    # The daemon-side view is a bonus, never a precondition — a dead control
    # port is itself one of the diagnoses above.
    try:
        status = mac_status()
        result["mac_status"] = status
    except Exception as e:
        result["mac_status"] = {"success": False, "error": str(e)}
    return result

def _host_input_error(e) -> Dict[str, Any]:
    """A refusal from the input driver is a result, not an exception to hide.

    Every one of these means a gesture did NOT happen — which is the point: the
    alternative is a click landing in some other application.
    """
    r = {"success": False, "error": str(e)}
    if isinstance(e, guest_input.OperatorStop):
        # The operator pressed Esc on the host keyboard (2026-11-30): not a
        # failure to retry, a person taking the mouse back.
        r["operator_stop"] = True
        r["hint"] = "the operator pressed Esc — do not retry; ask what they want"
    return r


def mac_host_click(x: int, y: int, count: int = 1,
                   modifiers: Optional[list] = None,
                   keep_front: bool = False) -> Dict[str, Any]:
    """Click the guest's REAL mouse at guest coordinates (local emulator only).

    Coordinates are read straight off a mac_screenshot image — that capture IS
    the guest framebuffer, so its pixels are guest coordinates 1:1.
    """
    hold = ",".join(modifiers) if modifiers else None
    try:
        with guest_input.Session(keep_front=bool(keep_front)) as s:
            pt = s.point(int(x), int(y))
            s.cliclick(guest_input.build_click(pt, count, hold))
        return {"success": True, "guest": [int(x), int(y)], "host": list(pt),
                "count": count, "modifiers": modifiers or [],
                "kept_front": bool(keep_front)}
    except guest_input.InputError as e:
        return _host_input_error(e)


def mac_host_menu(title_x: int, title_y: int,
                  item_x: int, item_y: int,
                  keep_front: bool = False,
                  via: Optional[list] = None) -> Dict[str, Any]:
    """Pull down a menu with the REAL mouse: press on the title, release on the item.

    `via` lists guest points rested on in order before the item — the path
    into a hierarchical submenu.

    Issued as ONE gesture on purpose. A menu left open blocks the guest's event
    loop, which starves the background daemon and drops the bridge for ~30 s —
    so there is deliberately no "open the menu and look" mode here.
    """
    try:
        with guest_input.Session(keep_front=bool(keep_front)) as s:
            g = s.geometry()
            guest_input.check_in_bounds(int(title_x), int(title_y), g["guest_size"])
            guest_input.check_in_bounds(int(item_x), int(item_y), g["guest_size"])
            pts = []
            for p in (via or []):
                if not isinstance(p, (list, tuple)) or len(p) != 2:
                    raise guest_input.InputError(f"via point must be [x, y], got {p!r}")
                pts.append((int(p[0]), int(p[1])))
            for vx, vy in pts:
                guest_input.check_in_bounds(vx, vy, g["guest_size"])
            title = guest_input.guest_to_host(g["origin"], g["title_h"],
                                              int(title_x), int(title_y))
            item = guest_input.guest_to_host(g["origin"], g["title_h"],
                                             int(item_x), int(item_y))
            hvia = [guest_input.guest_to_host(g["origin"], g["title_h"], vx, vy)
                    for vx, vy in pts]
            s.cliclick(guest_input.build_menu_gesture(title, item, hvia))
            released = guest_input.release_menu_if_open(s, int(title_x), int(title_y), item)
        r = {"success": True, "title": [int(title_x), int(title_y)],
             "item": [int(item_x), int(item_y)],
             "kept_front": bool(keep_front)}
        if released:
            r["released_open_menu"] = True
            r["hint"] = ("the menu was still open after the gesture (release lost); a mouse-up at the "
                         "item released it - check the result by a screenshot")
        if pts:
            r["waypoints"] = [list(p) for p in pts]
        return r
    except guest_input.InputError as e:
        return _host_input_error(e)


def mac_host_screenshot(region: Optional[list] = None) -> Dict[str, Any]:
    """Capture the guest screen HOST-side (works while the daemon is blocked).

    mac_screenshot streams from the daemon, so it returns nothing exactly while
    a modal dialog or menu owns the machine. This grabs the emulator window
    instead. `region` is in guest coordinates, like every other argument here.
    """
    import tempfile
    rect = None
    if region is not None:
        try:
            rect = tuple(int(v) for v in region)
            if len(rect) != 4:
                raise ValueError
        except (TypeError, ValueError):
            return {"success": False,
                    "error": "region must be [x, y, width, height] integers"}
    path = os.path.join(tempfile.gettempdir(), "applebridge_host_shot.png")
    try:
        guest_input.capture(path, rect)
        with open(path, "rb") as fh:
            data = fh.read()
    except guest_input.InputError as e:
        return _host_input_error(e)
    except OSError as e:
        return {"success": False, "error": f"capture failed: {e}"}
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    if not data:
        return {"success": False, "error": "capture produced no image"}
    return {"success": True, "image": base64.b64encode(data).decode("ascii"),
            "format": "png", "region": list(rect) if rect else None}


def ios_host_screenshot(row, region: Optional[list] = None) -> Dict[str, Any]:
    """mac_host_screenshot for a guest on a USB-attached iOS device (guests.conf usb=): the device's own screen."""
    import tempfile
    rect = None
    if region is not None:
        try:
            rect = tuple(int(v) for v in region)
            if len(rect) != 4:
                raise ValueError
        except (TypeError, ValueError):
            return {"success": False, "error": "region must be [x, y, width, height] integers"}
    fd, path = tempfile.mkstemp(prefix="applebridge_ios_shot_", suffix=".png")
    os.close(fd)
    try:
        report = ios_screen.capture(row.usb_device, path, row.screen_size, rect)
        with open(path, "rb") as fh:
            data = fh.read()
    except ios_screen.IOSScreenError as e:
        return {"success": False, "via": "usb", "error": f"USB screen of guest {row.name!r}: {e}"}
    except OSError as e:
        return {"success": False, "via": "usb", "error": f"capture failed: {e}"}
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    if not data:
        return {"success": False, "via": "usb", "error": "capture produced no image"}
    r = {"success": True, "image": base64.b64encode(data).decode("ascii"), "format": "png",
         "region": list(rect) if rect else None, "via": "usb", "capture": report}
    if not row.screen_size:
        r["hint"] = ("the device's own pixels, not guest coordinates: give the row screen=<W>x<H> "
                     "(the guest's size) to scale it")
    return r


def mac_host_type(text: Optional[str] = None, key: Optional[str] = None,
                  modifiers: Optional[list] = None,
                  keep_front: bool = False) -> Dict[str, Any]:
    """Type on the host's real keyboard into the guest (local emulator, or ssh).

    For dialogs synthetic keystrokes do not reach (TPM's Standard File, 2026-12-01).
    The reply says what was sent, not what arrived: check the field by a shot.
    """
    hold = ",".join(modifiers) if modifiers else None
    try:
        # both are built (and refused) before any focus change or keystroke
        text_args = guest_input.build_type(text, hold) if text else None
        key_script = guest_input.build_key_script(key, hold) if key else None
        if not text_args and not key_script:
            raise guest_input.InputError("nothing to type: give text, key, or both")
        with guest_input.Session(keep_front=bool(keep_front)) as s:
            if text_args:
                s.cliclick(text_args)               # text: cliclick, which arrives
            if key_script:
                s.keyscript(key_script)             # named keys: System Events (cliclick kp: does not)
        r = {"success": True, "typed": text or "", "key": key or None,
             "modifiers": modifiers or [], "kept_front": bool(keep_front),
             "hint": "sent as physical keys; the guest's layout decides the characters - verify by a screenshot"}
        return r
    except guest_input.InputError as e:
        return _host_input_error(e)


def mac_host_move(x: int, y: int, keep_front: bool = False) -> Dict[str, Any]:
    """Park the guest's real pointer at a guest point, without clicking."""
    try:
        with guest_input.Session(keep_front=bool(keep_front)) as s:
            pt = s.point(int(x), int(y))
            s.cliclick(guest_input.build_move(pt))
        return {"success": True, "guest": [int(x), int(y)], "host": list(pt),
                "kept_front": bool(keep_front)}
    except guest_input.InputError as e:
        return _host_input_error(e)


# Long enough for SC/Link round-trips (host gives these LONG_TIMEOUT=240s daemon-side).
_BUILD_STEP_TIMEOUT = 250.0


def mac_build(project_dir: str, app_name: Optional[str] = None,
              sources: Optional[list] = None, libraries: Optional[list] = None,
              rez_file: Optional[str] = None, file_type: str = "APPL",
              creator: str = "????", model: str = "far",
              run: bool = False) -> Dict[str, Any]:
    """One-shot verified build: SC -> Link -> (Rez) -> SetFile -> verify-by-artifact."""
    conn = get_connection()
    if not conn.is_connected():
        return {"success": False, "stage": "connect", "error": "Mac not connected"}

    if not project_dir.endswith(":"):
        project_dir += ":"
    if not app_name:
        parts = project_dir.rstrip(":").split(":")
        app_name = parts[-1] if parts and parts[-1] else "App"

    def run_cmd(c, timeout=30.0):
        try:
            _status, out, _err = conn.send_command(c, timeout=timeout)
            return out or ""
        except Exception as e:
            return f"__SENDERR__:{e}"

    def exists(path):
        # ToolServer's `Exists` echoes the path to stdout when the file is there,
        # and "NoDir:-1701" (empty stdout) when it is not.
        r = run_cmd(f"Exists {path}", timeout=30.0)
        return bool(r.strip()) and "NoDir" not in r and "__SENDERR__" not in r

    # Diagnostics go through mpw.classify_diagnostics, the same classifier
    # mac_compile uses. This function carried its own — a line splitter plus a
    # case-SENSITIVE `"Error" in l`, which is exactly the defect that classifier
    # was written for on 2026-08-02: SC writes "Fatal error: unable to open
    # file", Asm writes "# Not a text file", and only one of the two contains a
    # capital "Error". The copy also dropped every line without a marker, so the
    # offending source line and the column marker never reached the caller
    # (measured 2026-08-06 on the mac_compile path; this path had it too).
    def diagnose(text):
        return mpw.classify_diagnostics(text)

    # 1. Discover sources
    if not sources:
        listing = run_cmd(f"Files {project_dir}", timeout=30.0)
        toks = listing.replace("\r", " ").replace("\n", " ").split()
        sources = [t for t in toks if t.endswith(".c")]
    if not sources:
        return {"success": False, "stage": "discover",
                "error": f"No .c sources found in {project_dir}", "project_dir": project_dir}

    err_file = f"{project_dir}build.err"

    # 2. Compile each source (≥ redirect for stderr; verify the .o by Exists)
    compile_results = []
    obj_files = []
    for c_file in sources:
        src = c_file if ":" in c_file else f"{project_dir}{c_file}"
        obj = (src[:-2] + ".o") if src.endswith(".c") else (src + ".o")
        run_cmd(f"Delete -i {obj}", timeout=30.0)   # clean slate: stale .o must not mask a failure
        run_cmd(f"SC {src} -o {obj} ≥ {err_file}", timeout=_BUILD_STEP_TIMEOUT)
        diag = diagnose(run_cmd(f"Catenate {err_file}", timeout=30.0))
        ok = exists(obj)
        compile_results.append({
            "file": c_file,
            "ok": ok,
            "warnings": diag["warnings"],
            "errors": diag["errors"],
            "remedies": diag["remedies"],
        })
        if ok:
            obj_files.append(obj)

    if any(not r["ok"] for r in compile_results):
        return {"success": False, "stage": "compile", "app_path": None,
                "sources": sources, "compile": compile_results}

    # 3. Link (verify the artifact, not the status — long links return -1712 yet succeed)
    app_path = f"{project_dir}{app_name}"
    libs = libraries or ['"{Libraries}Interface.o"', '"{Libraries}MacRuntime.o"',
                         '"{CLibraries}StdCLib.o"']
    link_cmd = (f"Link -model {model} {' '.join(obj_files)} {' '.join(libs)} "
                f"-o {app_path} ≥ {err_file}")
    run_cmd(f"Delete -i {app_path}", timeout=30.0)   # so Exists can't see a stale artifact
    run_cmd(link_cmd, timeout=_BUILD_STEP_TIMEOUT)
    # "Error 52: File was not needed for link" is a benign over-specified-lib
    # warning; the classifier already sorts it into warnings, so what comes back
    # as an error here is fatal (undefined entry, "Errors prevented...").
    link_diag = diagnose(run_cmd(f"Catenate {err_file}", timeout=30.0))
    link_errs = link_diag["errors"]
    # Verify by artifact (a long link returns -1712 yet succeeds, leaving the file
    # and an empty err) AND by the absence of fatal linker diagnostics (a failed
    # link can leave a partial file).
    if (not exists(app_path)) or link_errs:
        return {"success": False, "stage": "link", "app_path": None,
                "sources": sources, "compile": compile_results,
                "link": {"ok": False, "errors": link_errs}}

    result = {
        "success": True, "stage": "done", "app_path": app_path,
        "sources": sources, "compile": compile_results,
        "link": {"ok": True, "errors": link_errs},
    }

    # 4. Optional Rez (e.g. a SIZE resource for an Apple-Event-aware app)
    if rez_file:
        run_cmd(f"Rez -a {rez_file} -o {app_path} ≥ {err_file}", timeout=120.0)
        rez_errs = diagnose(run_cmd(f"Catenate {err_file}", timeout=30.0))["errors"]
        result["rez"] = {"ok": not rez_errs, "errors": rez_errs}
        if rez_errs:
            result["success"] = False
            result["stage"] = "rez"
            return result

    # 5. SetFile (type/creator) so the artifact is launchable
    run_cmd(f"SetFile -t {file_type} -c '{creator}' {app_path}", timeout=30.0)

    # 6. Optional run (foreground)
    if run:
        result["run"] = launch_app(app_path)

    return result


def mac_put_file(host_path: str, mac_path: str, type: Optional[str] = None,
                 creator: Optional[str] = None,
                 resource_path: Optional[str] = None) -> Dict[str, Any]:
    """Send a binary file (both forks) to the Mac via the WRITEFILE verb."""
    try:
        with open(host_path, "rb") as f:
            blob = f.read()

        rsrc = b""
        if macbinary.looks_like_macbinary(blob):
            mb = macbinary.decode(blob)
            data = mb["data"]
            rsrc = mb["rsrc"]
            type_b = _ostype(type) if type else mb["type"]
            creator_b = _ostype(creator) if creator else mb["creator"]
            source = "macbinary"
        else:
            data = blob
            if resource_path:
                with open(resource_path, "rb") as rf:
                    rsrc = rf.read()
            type_b = _ostype(type)
            creator_b = _ostype(creator)
            source = "flat"

        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "path": mac_path, "error": "Mac not connected"}

        cmd = "WRITEFILE:" + ":".join((
            base64.b64encode(mac_path.encode("mac_roman", errors="replace")).decode("ascii"),
            type_b.hex(),
            creator_b.hex(),
            base64.b64encode(data).decode("ascii"),
            base64.b64encode(rsrc).decode("ascii"),
        ))
        status, stdout, stderr = conn.send_command(cmd, timeout=240.0)
        return {
            "success": status == 0,
            "path": mac_path,
            "source": source,
            "data_bytes": len(data),
            "resource_bytes": len(rsrc),
            "type": type_b.decode("mac_roman", errors="replace"),
            "creator": creator_b.decode("mac_roman", errors="replace"),
            "error": stderr if status != 0 else None,
        }
    except Exception as e:
        return {"success": False, "path": mac_path, "error": str(e)}


def mac_get_file(mac_path: str, host_path: str, format: str = "auto") -> Dict[str, Any]:
    """Pull a file (both forks) from the Mac via the READFILE verb."""
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "path": mac_path, "error": "Mac not connected"}

        status, stdout, stderr = conn.send_command("READFILE:" + mac_path, timeout=240.0)
        if status != 0:
            return {"success": False, "path": mac_path,
                    "error": stderr or f"READFILE failed (status {status})"}

        blob = base64.b64decode(stdout)        # host returns a MacBinary, base64-framed
        mb = macbinary.decode(blob)
        wrote_macbinary = (format == "macbinary"
                           or (format == "auto" and len(mb["rsrc"]) > 0))
        if wrote_macbinary:
            with open(host_path, "wb") as f:
                f.write(blob)
        else:
            with open(host_path, "wb") as f:
                f.write(mb["data"])
        return {
            "success": True,
            "path": mac_path,
            "host_path": host_path,
            "format": "macbinary" if wrote_macbinary else "data",
            "data_bytes": len(mb["data"]),
            "resource_bytes": len(mb["rsrc"]),
            "type": mb["type"].decode("mac_roman", errors="replace"),
            "creator": mb["creator"].decode("mac_roman", errors="replace"),
        }
    except Exception as e:
        return {"success": False, "path": mac_path, "error": str(e)}


def mac_restart_toolserver(path: str = "MeinMac:MPW:ToolServer") -> Dict[str, Any]:
    """(Re)launch ToolServer via the LAUNCH verb, then verify with an Echo."""
    import time
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "error": "Mac not connected"}
        status, stdout, stderr = conn.send_command("LAUNCH:" + path, timeout=20.0)
        launched = (status == 0 and "Launched" in (stdout or ""))
        verified = False
        if launched:
            for _ in range(8):
                time.sleep(3)
                _, out, _e = conn.send_command("Echo TSCHECK", timeout=15.0)
                if "TSCHECK" in (out or "") and "no-ToolServer" not in (out or ""):
                    verified = True
                    break
        return {
            "success": launched and verified,
            "launched": launched,
            "verified": verified,
            "path": path,
            "error": (None if launched else (stderr or "LAUNCH failed")),
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def run_applescript(script: str) -> Dict[str, Any]:
    """Run AppleScript on the host (macOS) via osascript (reads from stdin)."""
    import subprocess
    try:
        p = subprocess.run(["osascript", "-"], input=script,
                           capture_output=True, text=True, timeout=30)
        return {
            "success": p.returncode == 0,
            "stdout": p.stdout.strip(),
            "stderr": p.stderr.strip() or None,
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def mac_verbose_log(max_bytes: int = 0) -> Dict[str, Any]:
    """Read the daemon's Verbose console ring over the bridge (LOG verb).

    Returns the on-screen monitor's rolling text buffer (the last ~60 lines of
    command lines + output + AE trace) as text, so the log can be read WITHOUT
    screenshotting or scrolling the fragile monitor window. `max_bytes` (>0)
    returns only the last N bytes of the buffer."""
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "error": "Mac not connected"}
        verb = f"LOG:{int(max_bytes)}" if max_bytes else "LOG"
        status, stdout, stderr = conn.send_command(verb, timeout=15.0)
        if status != 0:
            return {"success": False, "status": status,
                    "error": stderr or stdout or "LOG failed"}
        return {"success": True, "log": stdout, "bytes": len(stdout)}
    except Exception as e:
        return {"success": False, "error": str(e)}


# A request is not a restart (ledger, 2026-11-21): on the Duo an installer still open cancelled the shutdown after the
# daemon had quit, so REBOOT answered "Reboot" and the Mac stayed up with neither watchdog nor bridge. Only the host
# can tell what happened, and only by watching the link: did it go down, and did a NEW daemon process come back?
# MACSTATUS is answered host-side, so it can be asked while the guest is away. Injectable for the tests.
_sleep = time.sleep
_clock = time.monotonic


def _link() -> Dict[str, Any]:
    st = mac_status()
    return {"up": bool(st.get("daemon_connected")), "link_id": st.get("link_id"),
            "uptime": st.get("uptime_seconds")}


def _restart_evidence(before: Dict[str, Any], now: Dict[str, Any], elapsed: float) -> bool:
    """A different daemon process: a new link whose daemon has run for less time than the old one would have by
    now (its uptime only grows). 20 s of slack for the tick clock against the host's. Without an uptime on either
    side (an old daemon), a new link is all the evidence there is."""
    if not now["up"] or now["link_id"] in (None, before["link_id"]):
        return False
    if before["uptime"] is None or now["uptime"] is None:
        return True
    return now["uptime"] + 20 < before["uptime"] + elapsed


def _await_link(before: Dict[str, Any], wait: float, want: str) -> Dict[str, Any]:
    """Poll the link until `want` ("down" or "restarted") is seen or `wait` seconds pass."""
    t0, went_down, last = _clock(), False, before
    while True:
        elapsed = _clock() - t0
        try:
            last = _link()
        except Exception:                                    # the control port itself: say nothing, keep looking
            last = {"up": False, "link_id": None, "uptime": None}
        went_down = went_down or not last["up"] or last["link_id"] != before["link_id"]
        if want == "down" and not last["up"]:
            return {"seen": True, "went_down": True, "seconds": round(elapsed, 1), "last": last}
        if want == "restarted" and _restart_evidence(before, last, elapsed):
            return {"seen": True, "went_down": True, "seconds": round(elapsed, 1), "last": last}
        if elapsed >= wait:
            return {"seen": False, "went_down": went_down, "seconds": round(elapsed, 1), "last": last}
        _sleep(3.0)


def mac_reboot(wait_seconds: float = 150.0) -> Dict[str, Any]:
    """Restart the emulated Mac via the daemon's REBOOT verb, and CONFIRM it by the reconnect.

    A dropped connection while sending IS evidence that the guest is going down. What is NOT evidence is a REPLY with
    a non-zero status: the daemon answered, and it said no. That case used to read `status` and throw it away, so a
    refused reboot reported success (found 2026-08-05 by an outside comment on the loop draft, which asked where a
    `success: true` arises from the absence of an exception rather than from the lower layer's answer).

    And an accepted request is not a restart either: `success` now means a NEW daemon process came back on a new
    link within `wait_seconds` (0 = do not wait, report the request only).
    """
    before = {"up": False, "link_id": None, "uptime": None}
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "error": "Mac not connected"}
        try:
            before = _link()
        except Exception:
            pass
        status, stdout, stderr = conn.send_command("REBOOT", timeout=15.0)
        if status != 0:
            return {"success": False, "status": status,
                    "error": stderr or f"the daemon refused REBOOT (status {status})"}
        message = stdout or "reboot requested"
    except Exception as e:
        # The connection dropping mid-restart is expected, not a failure.
        message = f"reboot requested (connection dropped: {e})"
    if not wait_seconds or wait_seconds <= 0:
        return {"success": True, "confirmed": False, "message": message,
                "note": "requested only (wait_seconds=0): mac_status shows a new link_id once it is back."}
    w = _await_link(before, float(wait_seconds), "restarted")
    if w["seen"]:
        return {"success": True, "confirmed": True, "message": message,
                "restarted_in_seconds": w["seconds"], "link_id": w["last"]["link_id"],
                "daemon_uptime_seconds": w["last"]["uptime"]}
    if not w["went_down"]:
        return {"success": False, "confirmed": False, "message": message,
                "error": f"the guest did not go down within {w['seconds']} s: the restart was cancelled "
                         "(an application refused to quit, or a dialog is waiting)",
                "next": "mac_screenshot to see what holds it"}
    return {"success": False, "confirmed": False, "message": message,
            "error": f"the guest went down but no new daemon came back within {w['seconds']} s "
                     "(a guest that boots slower: boot=<seconds> on its row in host/guests.conf)",
            "next": "mac_status / mac_screenshot: still booting, a login dialog, or a shutdown cancelled after the "
                    "daemon had quit (Duo, 2026-11: the Mac stayed up with no bridge) look the same from here"}


def mac_shutdown(wait_seconds: float = 60.0) -> Dict[str, Any]:
    """Cleanly power off the emulated Mac via the daemon's SHUTDOWN verb, and CONFIRM the link went down.

    The safe alternative to hard-killing the emulator process (which risks a corrupted guest disk image): the daemon
    calls the Shutdown Manager's ShutDwnPower, which flushes volumes and powers the machine off. `success` means the
    link went down within `wait_seconds` (0 = report the request only).
    """
    before = {"up": False, "link_id": None, "uptime": None}
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "error": "Mac not connected"}
        try:
            before = _link()
        except Exception:
            pass
        status, stdout, stderr = conn.send_command("SHUTDOWN", timeout=15.0)
        # Same rule as mac_reboot: a dead socket is evidence, a refusal is not.
        if status != 0:
            return {"success": False, "status": status,
                    "error": stderr or f"the daemon refused SHUTDOWN (status {status})"}
        message = stdout or "shutdown requested"
    except Exception as e:
        # The connection dropping mid-shutdown is expected, not a failure.
        message = f"shutdown requested (connection dropped: {e})"
    if not wait_seconds or wait_seconds <= 0:
        return {"success": True, "confirmed": False, "message": message,
                "note": "requested only (wait_seconds=0)."}
    w = _await_link(before, float(wait_seconds), "down")
    if w["seen"]:
        return {"success": True, "confirmed": True, "message": message, "down_in_seconds": w["seconds"],
                "note": "the link is down; under Basilisk II the emulator quits on its own, and the bridge stays "
                        "down until it is launched again."}
    return {"success": False, "confirmed": False, "message": message,
            "error": f"the daemon is still connected after {w['seconds']} s: the shutdown was cancelled "
                     "(an application refused to quit, or a dialog is waiting)",
            "next": "mac_screenshot to see what holds it"}


_MEMREAD_BUILD = (0, 8, 78)
_LOWMEM = {"currenta5": 0x904, "curapname": 0x910, "memtop": 0x108, "rombase": 0x2AE, "bufptr": 0x10C,
           "applzone": 0x2AA, "syszone": 0x2A6, "thezone": 0x118, "ticks": 0x16A, "curstackbase": 0x908,
           "expandmem": 0x2B6}


def _mem_address(a) -> int:
    if isinstance(a, int):
        return a
    t = str(a).strip()
    if t.lower() in _LOWMEM:
        return _LOWMEM[t.lower()]
    if t.startswith("$"):
        return int(t[1:], 16)
    return int(t, 0) if t.lower().startswith("0x") else int(t, 16)


def _memread(conn, addr: int, n: int):
    """one MEMREAD round trip -> (header dict, bytes) or raises RuntimeError with the daemon's reason"""
    status, stdout, stderr = conn.send_command("MEMREAD:%X:%X" % (addr, n), timeout=20.0)
    if status != 0:
        raise RuntimeError(stderr.strip() or f"MEMREAD answered {status}")
    lines = (stdout or "").replace("\r", "\n").split("\n")
    head = dict(kv.split("=", 1) for kv in lines[0].split(";") if "=" in kv) if lines else {}
    if "addr" not in head or len(lines) < 2:
        raise RuntimeError(f"no MEMREAD reply (a daemon without the verb hands it to ToolServer): {stdout[:80]!r}")
    data = bytes.fromhex(lines[1].strip())
    if len(data) != n:
        raise RuntimeError(f"asked {n} bytes, got {len(data)}")
    return head, data


_TRACE_BUILD = (0, 8, 80)


def _trace_number(v) -> int:
    """12345, "$7B4495C", "0x7B4495C" or "7B4495C" (hex: A5 values are always written in hex) -> int"""
    if isinstance(v, int):
        return v
    t = str(v).strip().lower()
    if t.startswith("$"):
        t = t[1:]
    elif t.startswith("0x"):
        t = t[2:]
    return int(t, 16)


def _core_cmd(conn, verb):
    status, stdout, stderr = conn.send_command(verb, timeout=20.0)
    if status != 0:
        raise RuntimeError(stderr.strip() or f"{verb} answered {status}")
    return stdout or ""


def _trace_launch_a5(conn, CR, app: str) -> int:
    """Launch `app` with only GetResource armed and no filter; its A5 = the A5 of the first CODE load that is not
    the daemon's (the daemon itself loads the launch's CODE 0, under its own A5). Raises RuntimeError."""
    import time
    own = int.from_bytes(_memread(conn, 0x904, 4)[1], "big")          # CurrentA5, read by the daemon = its own
    _core_cmd(conn, "TRACE:FILTER:0")
    seq = CR.parse_kv(_core_cmd(conn, "CORE").splitlines()[0]).get("seq", 0)
    _core_cmd(conn, "CORE:ARM:%X" % CR.mask_for(["GetResource"]))
    status, _, stderr = conn.send_command("LAUNCH:" + app, timeout=20.0)
    if status != 0:
        _core_cmd(conn, "CORE:DISARM")
        raise RuntimeError(f"launch of {app} failed: {stderr.strip() or status}")
    for _ in range(10):
        time.sleep(0.5)
        _, entries = CR.parse_trace(_core_cmd(conn, "TRACE:READ:%X:80" % seq))
        for e in entries:
            v = int(e["a5"][1:], 16)
            if e["trap"] == "GetResource" and e.get("detail", "").startswith("CODE") and v not in (own, 0):
                return v
    _core_cmd(conn, "CORE:DISARM")
    raise RuntimeError(f"{app} launched, but no CODE load under a new A5 within 5 s (is it already running?)")


def mac_trace(action: str = "status", traps=None, a5=None, from_seq: int = 0, max: int = 64,
              app: Optional[str] = None) -> Dict[str, Any]:
    """ABCore trap trace over CORE / TRACE (0.8d80)."""
    import core_records as CR
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "error": "Mac not connected"}
        build = _daemon_build()
        if _version_key(build) < _TRACE_BUILD:
            return {"success": False, "build": build,
                    "error": f"mac_trace needs daemon 0.8d80; this one is {build or 'unknown'} (mac_update_daemon)."}
        if not _host_has("trace"):
            return {"success": False, "build": build, "error": f"TRACE: {_OLD_HOST}"}
        action = (action or "status").lower()
        try:
            if app and action == "arm":
                a5 = _trace_launch_a5(conn, CR, app)
            if a5 is not None and action in ("arm", "filter"):
                _core_cmd(conn, "TRACE:FILTER:%X" % _trace_number(a5))
            if action == "arm":
                names = traps or [n for _, n in CR.TRAPS if n.lower() not in CR.NEEDS_A5]
                mask = CR.mask_for(names)
                _core_cmd(conn, "CORE:ARM:%X" % mask)
            elif action == "disarm":
                _core_cmd(conn, "CORE:DISARM")
            elif action == "read":
                n = int(max or 64)
                if not 1 <= n <= 128:
                    return {"success": False, "error": "max must be 1..128"}
                head, entries = CR.parse_trace(_core_cmd(conn, "TRACE:READ:%X:%X" % (int(from_seq or 0), n)))
                return {"success": True, "seq": head.get("seq"), "dropped": head.get("dropped"),
                        "armed": CR.names_for(head.get("armed", 0)), "a5filter": "$%X" % head.get("a5filter", 0),
                        "entries": entries, "next_from": entries[-1]["seq"] if entries else int(from_seq or 0)}
            elif action not in ("status", "filter"):
                return {"success": False, "error": "action is status, arm, disarm, filter or read"}
        except ValueError as e:
            return {"success": False, "error": str(e)}
        core = CR.parse_kv(_core_cmd(conn, "CORE").splitlines()[0])
        return {"success": True, "build": build, "version": core.get("version"), "armed": CR.names_for(core.get("armed", 0)),
                "mask": "$%X" % core.get("armed", 0), "seq": core.get("seq"), "dropped": core.get("dropped"),
                "a5filter": "$%X" % core.get("a5filter", 0), "ring": "$%X" % core.get("ring", 0),
                "entries": core.get("entries"), "vm": bool(core.get("flags", 0) & 1),
                "mode32": bool(core.get("flags", 0) & 2)}
    except RuntimeError as e:
        return {"success": False, "error": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"success": False, "error": f"{type(e).__name__}: {e}"}


_CRASH_BUILD = (0, 8, 81)


def mac_crash_report(action: str = "read", seq: Optional[int] = None, app: Optional[str] = None,
                     app_file: Optional[str] = None) -> Dict[str, Any]:
    """ABCore crash records over CRASH (0.8d81)."""
    import core_records as CR
    import crash_report as CRR
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "error": "Mac not connected"}
        build = _daemon_build()
        if _version_key(build) < _CRASH_BUILD:
            return {"success": False, "build": build,
                    "error": f"mac_crash_report needs daemon 0.8d81; this one is {build or 'unknown'} (mac_update_daemon)."}
        if not _host_has("crash"):
            return {"success": False, "build": build, "error": f"CRASH: {_OLD_HOST}"}
        action = (action or "read").lower()
        if action in ("arm", "disarm"):
            armed = CR.parse_kv(_core_cmd(conn, "CORE").splitlines()[0]).get("armed", 0)
            mask = (armed | 0x800) if action == "arm" else (armed & ~0x800)
            _core_cmd(conn, "CORE:ARM:%X" % mask)
        elif action not in ("status", "read", "clear"):
            return {"success": False, "error": "action is status, arm, disarm, read or clear"}
        if action in ("read", "clear"):
            verb = "CRASH:READ" + (":CLEAR" if action == "clear" else (":%X" % int(seq) if seq else ""))
            status, stdout, stderr = conn.send_command(verb, timeout=20.0)
            head, rec = CRR.parse_reply(stdout)
            if rec is None:
                return {"success": False, "crashes": head.get("crashseq"),
                        "error": "no crash recorded yet" if not head.get("crashseq") else
                                 (stderr.strip() or "that record is no longer in a slot (two are kept; see Preferences:AppleBridge Crashes:)")}
            cmap, note = None, None
            if app_file or app:
                import code_map
                path = app_file
                if app and not app_file:
                    import tempfile
                    path = os.path.join(tempfile.mkdtemp(prefix="abcrash"), "app.bin")
                    got = mac_get_file(app, path, "macbinary")
                    if not got.get("success"):
                        path, note = None, f"could not fetch {app}: {got.get('error')}"
                if path:
                    try:
                        cmap = code_map.CodeMap.from_file(path)
                    except (ValueError, OSError) as e:
                        note = f"no CODE map: {e}"
            out = CRR.report(rec, cmap)
            out.update({"success": True, "build": build, "crashes": head.get("crashseq"), "record": head.get("record")})
            if note:
                out["code_map"] = note
            return out
        st = CRR.parse_reply(_core_cmd(conn, "CRASH"))[0]
        return {"success": True, "build": build, "crashes": st.get("crashseq"), "read": st.get("read"),
                "saved": st.get("saved"), "armed": bool(st.get("armed")), "hooked": "$%X" % st.get("hooked", 0),
                "vectors_hooked": [CRR.VECTORS[v] for v in range(2, 8) if st.get("hooked", 0) >> v & 1],
                "vm": bool(st.get("flags", 0) & 1)}
    except (RuntimeError, ValueError) as e:
        return {"success": False, "error": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"success": False, "error": f"{type(e).__name__}: {e}"}


def mac_mem_read(address, length: int = 64, deref: bool = False, strip24: bool = False,
                 disassemble: bool = False) -> Dict[str, Any]:
    """Read guest RAM/ROM over MEMREAD (0.8d78)."""
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "error": "Mac not connected"}
        build = _daemon_build()
        if _version_key(build) < _MEMREAD_BUILD:
            return {"success": False, "build": build,
                    "error": f"MEMREAD needs daemon 0.8d78; this one is {build or 'unknown'} (mac_update_daemon)."}
        if not _host_has("memread"):
            return {"success": False, "build": build, "error": f"MEMREAD: {_OLD_HOST}"}
        try:
            addr = _mem_address(address)
        except ValueError:
            return {"success": False, "error": f"not an address or a known low-memory global: {address!r}",
                    "globals": sorted(_LOWMEM)}
        n = int(length or 64)
        if not 1 <= n <= 16384:
            return {"success": False, "error": "length must be 1..16384"}
        result: Dict[str, Any] = {"success": True, "requested": address}
        if deref:
            _, p = _memread(conn, addr, 4)
            result["pointer_at"] = "$%X" % addr
            addr = int.from_bytes(p, "big")
        if strip24:
            addr &= 0x00FFFFFF
        out, head, a = b"", {}, addr
        while len(out) < n:
            k = min(4096, n - len(out))
            head, chunk = _memread(conn, a, k)
            out += chunk
            a += k
        result.update({"address": "$%X" % addr, "length": len(out), "hex": out.hex(),
                       "mmu": head.get("mmu"), "ramtop": "$" + head.get("ramtop", "?"), "rom": head.get("rom")})
        if len(out) <= 64:
            result["ascii"] = "".join(chr(c) if 32 <= c < 127 else "." for c in out)
        if disassemble:
            import m68k_disasm
            result["disassembly"] = [repr(i) for i in m68k_disasm.disassemble(out, addr)]
        return result
    except RuntimeError as e:
        return {"success": False, "error": str(e)}
    except Exception as e:
        return {"success": False, "error": str(e)}


MAC_EPOCH_OFFSET = 2082844800          # seconds from 1904-01-01 to 1970-01-01
_CLOCK_BUILD = (0, 8, 75)


def _mac_now(t: Optional[float] = None) -> int:
    """This host's LOCAL time as Mac seconds (since 1904-01-01, no time zone), the way a Mac keeps its clock."""
    t = time.time() if t is None else t
    lt = time.localtime(t)
    return int(t) + (lt.tm_gmtoff or 0) + MAC_EPOCH_OFFSET


def _mac_time_text(secs: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(secs - MAC_EPOCH_OFFSET))


def mac_set_clock(read_only: bool = False, seconds: Optional[int] = None) -> Dict[str, Any]:
    """Set (or read) the guest clock over SETCLOCK (0.8d75)."""
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "error": "Mac not connected"}
        build = _daemon_build()
        if _version_key(build) < _CLOCK_BUILD:
            # an older daemon hands SETCLOCK to ToolServer, which answers STATUS:0 with nothing
            return {"success": False, "build": build,
                    "error": f"SETCLOCK needs daemon 0.8d75; this one is {build or 'unknown'} (mac_update_daemon)."}
        if not _host_has("setclock"):
            return {"success": False, "build": build, "error": f"SETCLOCK: {_OLD_HOST}"}
        if seconds is not None and not 0 <= int(seconds) <= 0xFFFFFFFF:
            return {"success": False, "error": "seconds must lie in 0 .. 4294967295 (1904 .. 2040-02-06)"}
        target = None if read_only else (int(seconds) if seconds is not None else _mac_now())
        host_now = _mac_now()
        status, stdout, stderr = conn.send_command("SETCLOCK:" + ("" if target is None else str(target)), timeout=15.0)
        f = dict(kv.split("=", 1) for kv in (stdout or "").strip().split(";") if "=" in kv)
        if "was" not in f:
            return {"success": False, "status": status, "error": stderr or f"no clock in the reply: {stdout!r}"}
        was, now = int(f["was"]), int(f["now"])
        result = {"success": status == 0, "guest_was": _mac_time_text(was), "guest_now": _mac_time_text(now),
                  "drift_seconds": was - host_now}
        if target is not None:
            result["set_to"] = _mac_time_text(target)
            err = f.get("err", str(status))
            result["error"] = None if status == 0 else f"SetDateTime answered {err}"
            if err == "-86":
                # clkWrErr: the chip did not read back what was written. Basilisk II's clock IS the host's clock and
                # takes no other time (measured on dev2019, 2026-12-10: 2031 refused, the host's own time accepted)
                result["error"] = ("clkWrErr (-86): the clock chip did not keep the time. Under Basilisk II the guest "
                                   "clock follows the host's and refuses any other; on real hardware it means the chip "
                                   "(or its battery) did not take it")
            if status == 0 and abs(now - target) > 5:
                result["success"] = False
                result["error"] = f"the clock reads {_mac_time_text(now)} after setting {_mac_time_text(target)}"
        return result
    except Exception as e:
        return {"success": False, "error": str(e)}


def _macbinary_size_entries(b: bytes) -> Dict[int, tuple]:
    """{id: (file offset of the SIZE data, flags, preferred, minimum)} of a MacBinary's SIZE
    resources. A plain resource-map walk, no dependency; {} for anything that is not one."""
    import struct
    out: Dict[int, tuple] = {}
    try:
        dlen, rlen = struct.unpack(">II", b[83:91])
        r0 = 128 + ((dlen + 127) // 128) * 128
        rf = b[r0:r0 + rlen]
        data_off, map_off = struct.unpack(">II", rf[0:8])
        tl = map_off + struct.unpack(">H", rf[map_off + 24:map_off + 26])[0]
        for i in range(struct.unpack(">H", rf[tl:tl + 2])[0] + 1):
            rtype, n, ref = struct.unpack(">4sHH", rf[tl + 2 + 8 * i:tl + 10 + 8 * i])
            if rtype != b"SIZE":
                continue
            for k in range(n + 1):
                e = tl + ref + 12 * k
                rid = struct.unpack(">h", rf[e:e + 2])[0]
                off = data_off + (struct.unpack(">I", rf[e + 4:e + 8])[0] & 0xFFFFFF)
                if struct.unpack(">I", rf[off:off + 4])[0] >= 10:
                    flags, pref, mn = struct.unpack(">HII", rf[off + 4:off + 14])
                    out[rid] = (r0 + off + 4, flags, pref, mn)
    except Exception:
        return {}
    return out


def _macbinary_size_request(host_path: str) -> Optional[tuple]:
    """(preferred, minimum) bytes the MacBinary's application asks for: SIZE 0 if it has
    one (what Get Info and the installer write), else SIZE -1 (the built-in one)."""
    try:
        e = _macbinary_size_entries(open(host_path, "rb").read())
    except OSError:
        return None
    hit = e.get(0) or e.get(-1)
    return (hit[2], hit[3]) if hit else None


def _carry_size0(installed: bytes, staged: bytes) -> tuple:
    """Copy the installed daemon's SIZE 0 sizes into the staged binary -> (bytes, (pref, min) | None).

    Only when the installed SIZE 0 differs from its own SIZE -1, i.e. somebody sized it on
    purpose (the installer's memory profile, or Get Info); a never-sized daemon (big guests)
    is left alone. Only the two sizes travel - the new build's flags belong to its code. The
    patch is 8 bytes in place, so lengths and the MacBinary header (and its CRC) do not change."""
    import struct
    inst, new = _macbinary_size_entries(installed), _macbinary_size_entries(staged)
    if 0 not in inst or -1 not in inst or 0 not in new:
        return staged, None
    pref, mn = inst[0][2], inst[0][3]
    if (pref, mn) == (inst[-1][2], inst[-1][3]) or (pref, mn) == (new[0][2], new[0][3]):
        return staged, None
    out = bytearray(staged)
    pos = new[0][0]
    out[pos + 2:pos + 10] = struct.pack(">II", pref, mn)
    return bytes(out), (pref, mn)


# What the installer writes into SIZE 0 (mac/installer/installer.c, physical RAM -> profile).
_SMALL_MAC_STEPS = (
    "BEFORE the restart that activates it, on the Mac: select the new 'AppleBridge' in "
    "{folder} (the running copy is now 'AppleBridge old'), File > Get Info (Cmd-I), and set "
    "Minimum size / Preferred size to what the installer chose for this Mac's RAM - "
    "600 K / 1,000 K up to 16 MB, 1,000 K / 2,000 K up to 32 MB - then close the window and "
    "restart. Without it the new daemon asks for {pref_k} K (minimum {min_k} K): it takes all "
    "the memory (ToolServer fails with -108) or does not start at all, and the watchdog's "
    "relaunch fails silently. Get Info cannot change a running application, so do it now, "
    "while the new file is not running.")


def mac_update_daemon(host_path: str, mac_dir: Optional[str] = None,
                      staged_name: str = "AppleBridge new", carry_size: bool = True) -> Dict[str, Any]:
    """Self-update the running daemon, entirely over the bridge.

    Stages `host_path` (a fork-aware MacBinary of the new daemon — e.g. one pulled
    with mac_get_file) into the daemon's install folder as `staged_name`, then
    sends the SWAPSELF verb: the daemon renames itself aside and renames the
    staged binary into its place (renaming an open file is allowed, unlike
    overwriting it). This does NOT reboot — call mac_reboot afterward so the
    watchdog launches the new binary, then verify the vers. `mac_dir` defaults to
    the daemon's reported install folder (mac_status home=)."""
    try:
        conn = get_connection()
        if not conn.is_connected():
            return {"success": False, "error": "Mac not connected"}
        st = mac_status()
        if not mac_dir:
            mac_dir = st.get("home")
            if not mac_dir:
                return {"success": False,
                        "error": "daemon reported no install folder (home=); pass mac_dir"}
        if not mac_dir.endswith(":"):
            mac_dir += ":"
        staged = mac_dir + staged_name
        # 0. keep the installed memory setting (2026-11-22): the swap replaces the whole file,
        #    and a fresh build asks for 12 MB / 8 MB where the installer had sized a small Mac.
        carried, carry_note, stage_from = None, None, host_path
        if carry_size:
            import tempfile
            installed = mac_dir + (staged_name[:-4] if staged_name.endswith(" new") else "AppleBridge")
            fd, tmp_inst = tempfile.mkstemp(suffix=".bin")
            os.close(fd)
            try:
                got = mac_get_file(installed, tmp_inst, format="macbinary")
                if got.get("success"):
                    patched, carried = _carry_size0(open(tmp_inst, "rb").read(), open(host_path, "rb").read())
                    if carried:
                        fd, stage_from = tempfile.mkstemp(suffix=".bin")
                        with os.fdopen(fd, "wb") as fh:
                            fh.write(patched)
                    else:
                        carry_note = "installed daemon was never sized (SIZE 0 = SIZE -1): built-in size kept"
                else:
                    carry_note = f"could not read the installed daemon ({got.get('error')}); size not carried"
            finally:
                os.unlink(tmp_inst)
        # 1. stage the new binary beside the running daemon (a fresh file: no lock)
        put = mac_put_file(stage_from, staged, type="APPL", creator="ABrg")
        if stage_from != host_path:
            os.unlink(stage_from)
        if not put.get("success"):
            return {"success": False, "stage": "stage", "staged": staged,
                    "error": put.get("error") or "staging failed"}
        # 2. swap it in (daemon renames itself aside, staged -> running name)
        status, stdout, stderr = conn.send_command("SWAPSELF", timeout=20.0)
        if status != 0:
            return {"success": False, "stage": "swapself", "staged": staged,
                    "status": status, "error": stderr or stdout or "swap failed",
                    "hint": "err -43 = staged binary missing; other = OS refused the rename"}
        result = {"success": True, "staged": staged, "message": stdout or "Swapped",
                  "next": "call mac_reboot to activate, then verify the daemon's vers"}
        if carried:
            result["memory_carried"] = f"{carried[0] // 1024} K preferred / {carried[1] // 1024} K minimum (the installed SIZE 0)"
        elif carry_note:
            result["memory_note"] = carry_note
        # A small Mac runs the daemon in the installer's memory profile (SIZE 0). The new file
        # replaces it, so a freshly linked binary arrives with the built-in 12 MB / 8 MB: on the
        # 12 MB Duo it took all memory and the watchdog could not relaunch it (2026-11-22).
        limit = None
        for tok in (st.get("raw") or "").split(";"):
            if tok.startswith("heaplimit=") and tok[10:].isdigit():
                limit = int(tok[10:])
        req = (carried if carried else _macbinary_size_request(host_path))
        if limit and req and req[0] > limit * 1.25:
            result["memory_warning"] = _SMALL_MAC_STEPS.format(
                folder=mac_dir, pref_k=req[0] // 1024, min_k=req[1] // 1024)
            result["memory"] = {"running_heaplimit_k": limit // 1024,
                                "new_preferred_k": req[0] // 1024, "new_minimum_k": req[1] // 1024}
            result["next"] = "memory_warning first (Get Info on the Mac), THEN mac_reboot"
        return result
    except Exception as e:
        return {"success": False, "error": str(e)}


# Tool dispatcher
def mac_generate_compilable(source_prefix: str, dialect: str, k: int = 5,
                            temp: float = 0.8, item_id: str = "") -> Dict[str, Any]:
    """pass@k: generate k candidates on the Xavier and compile each on the guest, first pass wins.
    Delegates to the proven host-side loop (xavier-eval/passk_infer.py) which owns both ends —
    Xavier generation and the dialect gate. Returns the first compilable full source."""
    import subprocess
    import tempfile
    if dialect not in ("think", "mpw"):
        return {"success": False, "error": "dialect must be 'think' or 'mpw'"}
    tool = os.environ.get("PASSK_INFER",
                          "/Users/pitforster/Documents/Dev/xavier-eval/passk_infer.py")
    if not os.path.exists(tool):
        return {"success": False, "error": f"passk_infer.py not found at {tool} "
                                           "(set PASSK_INFER to its path)"}
    f = tempfile.NamedTemporaryFile("w", suffix=".c", delete=False)
    try:
        f.write(source_prefix); f.close()
        cmd = ["/usr/bin/python3", tool, f.name, "--dialect", dialect,
               "-k", str(int(k)), "--temp", str(float(temp))]
        if item_id:
            cmd += ["--item-id", item_id]
        # the loop compiles on the guest itself: hand it this call's control port (a `guest` argument, D-028)
        env = dict(os.environ, APPLEBRIDGE_CTRL_PORT=str(current_port()))
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, env=env)
        except subprocess.TimeoutExpired:
            return {"success": False, "error": "pass@k loop timed out (>30 min)"}
    finally:
        try: os.unlink(f.name)
        except OSError: pass
    compiled = r.stdout or ""
    log = [ln for ln in (r.stderr or "").splitlines() if ln.strip()]
    ok = (r.returncode == 0) and bool(compiled.strip())
    attempt = next((ln for ln in log if ln.startswith("COMPILED on attempt")), None)
    return {"success": ok, "dialect": dialect, "k": int(k),
            "compiled_source": compiled if ok else "",
            "attempt": attempt, "attempts_log": log}


TOOL_HANDLERS = {
    "mpw_execute": mpw_execute,
    "mac_write_file": mac_write_file,
    "mac_read_file": mac_read_file,
    "mac_list_files": mac_list_files,
    "mac_find_files": mac_find_files,
    "mac_compile": mac_compile,
    "mac_screenshot": mac_screenshot,
    "mac_fb_screenshot": mac_fb_screenshot,
    "mac_debug": mac_debug,
    "launch_app": launch_app,
    "mac_https_get": mac_https_get,
    "mac_toolbox_lookup": mac_toolbox_lookup,
    "mac_toolbox_search": mac_toolbox_search,
    "mac_type": mac_type,
    "mac_key": mac_key,
    "mac_menu": mac_menu,
    "mac_menu_front": mac_menu_front,
    "mac_click": mac_click,
    "mac_pointer": mac_pointer,
    "mac_status": mac_status,
    "mac_appletalk_browse": mac_appletalk_browse,
    "mac_host_click": mac_host_click,
    "mac_host_menu": mac_host_menu,
    "mac_host_screenshot": mac_host_screenshot,
    "mac_host_type": mac_host_type,
    "mac_host_move": mac_host_move,
    "bridge_doctor": bridge_doctor_tool,
    "mac_build": mac_build,
    "mac_send_apple_event": mac_send_apple_event,
    "mac_app_terminology": mac_app_terminology,
    "mac_app_catalog": mac_app_catalog,
    "mac_aete_query": mac_aete_query,
    "mac_ae_call": mac_ae_call,
    "mac_osax_build": mac_osax_build,
    "mac_app_analyze": mac_app_analyze,
    "mac_binary_patch": mac_binary_patch,
    "mac_app_enable": mac_app_enable,
    "mac_clipboard_get": mac_clipboard_get,
    "mac_clipboard_set": mac_clipboard_set,
    "mac_put_file": mac_put_file,
    "mac_get_file": mac_get_file,
    "mac_restart_toolserver": mac_restart_toolserver,
    "run_applescript": run_applescript,
    "mac_verbose_log": mac_verbose_log,
    "mac_reboot": mac_reboot,
    "mac_set_clock": mac_set_clock,
    "mac_mem_read": mac_mem_read,
    "mac_trace": mac_trace,
    "mac_crash_report": mac_crash_report,
    "mac_shutdown": mac_shutdown,
    "mac_update_daemon": mac_update_daemon,
    "mac_generate_compilable": mac_generate_compilable,
}


# One watch for every caller, because the repetition is a property of the
# TRAFFIC, not of one driver. Measured 2026-08-05 on the first run of a local
# model through this bridge: it called mac_compile three times with identical
# arguments before answering. Idempotent there, and `Delete -i` in the command
# list means each repeat really did delete and rebuild the object — so it was
# not even a no-op. On mac_key, mac_click, launch_app, SWAPSELF or REBOOT the
# same shape is a problem, and nothing would have shown it.
_REPEATS = loop_guard.RepeatWatch()

# Says, in the result, that the last write has not been compiled. The strategy's
# rule for what deserves training is "train only what a tool can DETECT but not
# ENFORCE" — detection was proved on 2026-08-06 (sixteen of eighty runs never
# compiled), and the enforcing half had never been tried. This is that attempt.
# It reports; whether a conductor turns it into a refusal is the conductor's
# decision, and it can, because the flag is in the result.
_UNCOMPILED = loop_guard.UncompiledWrite()
# one per named guest: the watch keys on the path, and every guest has a MeinMac:… of its own (D-028)
_UNCOMPILED_BY_GUEST: Dict[str, Any] = {}


# A second MCP server serves a guest on ANOTHER machine (2026-10-01, the 2013 MacBook): its bridge verbs go to that
# guest's host-server instance (APPLEBRIDGE_CTRL_PORT), but these tools act on THIS Mac — its framebuffer export, real
# mouse, screen, AppleScript and local stack — i.e. on the LOCAL guest. Refused there, with the bridge alternative.
REMOTE_GUEST = os.environ.get("APPLEBRIDGE_REMOTE_GUEST", "") == "1"
HOST_LOCAL_TOOLS = {
    "mac_fb_screenshot": "use mac_screenshot (the daemon captures the guest itself)",
    "mac_debug": "the debug emulator runs on this Mac; there is no remote debug session",
    "mac_host_click": "use mac_click (synthetic, through the daemon)",
    "mac_host_menu": "use mac_menu / mac_key with a Command shortcut",
    "mac_host_screenshot": "use mac_screenshot",
    "mac_host_type": "use mac_type / mac_key (synthetic, through the daemon)",
    "mac_host_move": "there is no remote pointer to move; mac_click positions it for a click",
    "mac_menu_front": "the Route-B trigger clicks this Mac's emulator window",
    "run_applescript": "it would run on this Mac, not on the guest's host",
    "bridge_doctor": "it diagnoses THIS Mac's stack; mac_status reports the remote guest's link",
}


# These six have an SSH road (guest_remote.py, and host/linux_guest's shim on a Linux host): framebuffer export,
# cliclick and screencapture run on the guest's OWN machine. For a guest whose guests.conf row names an ssh target they
# go there instead of being refused (2026-11-09) - the bridge-only fallbacks are the slow path that made remote guests
# look slow: a bridge screenshot is ~140 ms a look and blind while a menu or modal dialog tracks, and a menu without a
# shortcut or a modal button cannot be reached at all. The other three stay refused: they act on this Mac only.
REMOTE_CAPABLE = {"mac_fb_screenshot", "mac_host_click", "mac_host_menu", "mac_host_screenshot",
                  "mac_host_type", "mac_host_move"}


@contextlib.contextmanager
def on_guest_machine(ssh):
    """guest_input and fb_export act on `ssh`'s machine for the duration (None: unchanged)"""
    if not ssh:
        yield
        return
    saved = guest_remote.TARGET
    guest_remote.TARGET = ssh
    try:
        yield
    finally:
        guest_remote.TARGET = saved


def resolve_guest(name: str):
    """-> (row of guests.conf, None) or (None, error message)"""
    try:
        table = guest_table.load()
    except guest_table.GuestTableError as e:
        return None, f"host/guests.conf: {e}"
    if not table:
        return None, "no host/guests.conf on this Mac - a single-guest setup; call without `guest`"
    for g in table:
        if g.name == name:
            return g, None
    return None, f"no guest named {name!r} in host/guests.conf ({', '.join(g.name for g in table)})"


def call_tool(name: str, arguments: Dict[str, Any]) -> Any:
    """Call a tool by name with arguments."""
    if name not in TOOL_HANDLERS:
        raise ValueError(f"Unknown tool: {name}")
    arguments = dict(arguments or {})
    guest = arguments.pop("guest", None) if name not in NO_GUEST_PARAM else None
    port, remote, ssh, row = None, REMOTE_GUEST, guest_remote.TARGET or None, None
    if guest:
        row, err = resolve_guest(guest)
        if err:
            return {"success": False, "error": err}
        # Per call, not per server: the guest named here decides whether this Mac's own screen and mouse are its.
        port, remote, ssh = row.ctrl_port, not row.local, row.ssh
    if name == "mac_host_screenshot" and row is not None and row.usb_device:
        return ios_host_screenshot(row, **arguments)   # the device's own screen, over USB: no daemon, no window
    if name == "mac_menu_front" and row is not None and row.hardware:
        arguments["trigger"] = "synthetic"        # no emulator window to click; the daemon's click suffices
        remote = False                            # nothing runs on a host: it is daemon verbs only
    refusal = _restart_policy_refusal(name, row, arguments)
    if refusal:
        return refusal
    result = _call_routed(name, arguments, guest, port, remote, ssh)
    return _restart_policy_next(name, row, result)


def _restart_policy_refusal(name, row, arguments):
    """mac_reboot on a guest marked restart=shutdown -> the refusal; else None. Pops `force` either way, because
    the handler does not take it (2026-12-04: a warm restart after an update hung the odroid-c2 container)."""
    if name != "mac_reboot":
        return None
    force = bool(arguments.pop("force", False))
    if row is not None and row.boot_seconds and arguments.get("wait_seconds") is None:
        arguments["wait_seconds"] = float(row.boot_seconds)   # boot= in guests.conf: a slow boot is not a failure
    if row is None or row.restart != "shutdown" or force:
        return None
    return {"success": False, "refused": True, "guest": row.name,
            "error": f"guest {row.name!r} is marked restart=shutdown in host/guests.conf: a warm restart hangs it. "
                     "Use mac_shutdown - its supervisor cold-starts it - or pass force=true if you know why.",
            "next": "mac_shutdown, then wait for the daemon to connect again (mac_status)"}


def _restart_policy_next(name, row, result):
    """mac_update_daemon on a guest marked restart=shutdown: its `next` names mac_shutdown, not mac_reboot."""
    if (name == "mac_update_daemon" and row is not None and row.restart == "shutdown"
            and isinstance(result, dict) and result.get("success") and "next" in result):
        result["next"] = result["next"].replace(
            "call mac_reboot to activate", "call mac_shutdown to activate (this guest is cold-started by its "
            "supervisor; restart=shutdown in host/guests.conf)").replace("THEN mac_reboot", "THEN mac_shutdown")
        result["restart"] = "shutdown"
    return result


def _call_routed(name, arguments, guest, port, remote, ssh):
    if remote and name in REMOTE_CAPABLE and ssh:
        with on_guest_machine(ssh):                    # its own machine does it, over SSH
            handler = TOOL_HANDLERS[name]
            repeat = _REPEATS.note(name, dict(arguments, guest=guest) if guest else arguments)
            with using_port(port):
                result = _run_handler(handler, name, arguments, repeat, guest)
        if isinstance(result, dict) and "via" not in result:
            result["via"] = f"ssh {ssh}"
        return result
    if remote and name in HOST_LOCAL_TOOLS:
        who = f"guest {guest!r} runs on another machine" if guest else \
            "this MCP server serves a guest on another machine (APPLEBRIDGE_REMOTE_GUEST=1)"
        return {"success": False, "refused": True,
                "error": f"{name} acts on this Mac's own screen/mouse/stack, but {who} — it would act on the "
                         f"wrong guest. {HOST_LOCAL_TOOLS[name]}."}

    handler = TOOL_HANDLERS[name]
    # The guest is part of the call's identity: the same mac_key on two guests is not a repeat.
    repeat = _REPEATS.note(name, dict(arguments, guest=guest) if guest else arguments)
    with using_port(port):
        result = _run_handler(handler, name, arguments, repeat, guest)
    return result


# Inputs that can open a modal dialog. After each, one screenshot is read for the dBoxProc frame
# that every alert and modal dialog has (host/dialog_frame.py); a NEW one raises a notification
# and a spoken sentence, and the reply carries `dialog`. APPLEBRIDGE_DIALOG_WATCH=0 switches it off.
DIALOG_WATCH_TOOLS = {"mac_pointer", "mac_key", "mac_type", "mac_click", "mac_menu", "mac_menu_front", "launch_app"}
_DIALOGS = dialog_frame.Watch()


def _dialog_check(name, arguments, result, guest):
    if (name not in DIALOG_WATCH_TOOLS or os.environ.get("APPLEBRIDGE_DIALOG_WATCH", "1") == "0"
            or not isinstance(result, dict) or not result.get("success") or arguments.get("wait") is False
            or arguments.get("stop")):
        return
    try:
        time.sleep(0.3)                                # an alert takes a moment to draw
        shot = mac_screenshot()
        if not shot.get("success") or not shot.get("image"):
            return
        png = base64.b64decode(shot["image"])
        seen = dialog_frame.dialogs_with_signature(png)
        rects = [r for r, _ in seen]
        new = _DIALOGS.note(guest, seen)
        if not rects:
            return
        info = {"open": True, "rects": rects, "new": new}
        if new:
            path = f"/tmp/applebridge_dialog_{guest or 'local'}.png"
            with open(path, "wb") as fh:
                fh.write(png)
            info["screenshot"] = path
            info["notified"] = dialog_frame.announce(guest, rects[0], path)
        info["note"] = ("a modal dialog is on the guest's screen: further input goes to it, not to the "
                        "app behind it - read it (mac_screenshot) and answer it first")
        result["dialog"] = info
    except Exception as e:                             # noqa: BLE001 - a watcher never breaks the tool
        result["dialog_frame_error"] = str(e)


def _run_handler(handler, name, arguments, repeat, guest):
    result = handler(**arguments)
    _dialog_check(name, arguments, result, guest)
    if guest and isinstance(result, dict) and "guest" not in result:
        result["guest"] = guest

    # Reported, never blocked. Refusing a repeated call would be a guard
    # deciding the caller did not mean what it asked for twice — which it
    # cannot know. The field is absent on an ordinary call, so nothing that
    # reads these results has to change.
    if repeat and isinstance(result, dict) and "repeated_call" not in result:
        result["repeated_call"] = repeat

    # Same route, same reason: the rule arrives at the moment its case is true,
    # in the place the caller is already reading. Fed AFTER the handler, so a
    # write that failed does not claim an uncompiled change.
    watch = _UNCOMPILED_BY_GUEST.setdefault(guest, loop_guard.UncompiledWrite()) if guest else _UNCOMPILED
    hint = watch.note(name, arguments, result if isinstance(result, dict) else None)
    if hint and isinstance(result, dict) and "uncompiled_write" not in result:
        result["uncompiled_write"] = hint

    # One place, so every tool carries it and no tool has to remember to.
    # The host server appends a NOTES field to the control-port reply when the
    # session-to-session channel has something; `mac_connection` parks it on the
    # connection rather than in the result tuple, and it surfaces here as a
    # sibling key. It rides on traffic that was happening anyway, which is the
    # whole point: the alternative is a session that only learns of a message
    # when it thinks to look.
    #
    # It never overwrites a handler's own key, and it is only ever added to a
    # dict — a tool returning something else is left exactly as it was.
    try:
        pending = getattr(get_connection(), "last_notes", None)
        if pending and isinstance(result, dict) and "session_channel" not in result:
            result["session_channel"] = pending
    except Exception:                                  # noqa: BLE001
        pass
    return result
