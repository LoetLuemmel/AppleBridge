# AppleBridge — Project Guide for Claude

## What this is
**AppleBridge connects Claude Code to a real Mac System 7.6.1 running in Basilisk II**, so an AI can build, compile, link, and run authentic 68k Macintosh software via natural language. The bridge carries MPW/ToolServer commands to the emulated Mac and returns their output.

## What we want to achieve
A **reliable, self-healing development bridge** that lets Claude drive the classic Mac like a normal toolchain:
- Write C / 68k assembly on the host → compile (SC/Asm) → link → run on System 7.6.1.
- Get **real command output back** (errors, listings, file dumps) for closed-loop debugging.
- Expose it all as **MCP tools** so any Claude session can use it without glue code.
- Survive the rough edges of a 1990s emulator (dropped connections, flow control, AE quirks) **without manual restarts**.

The north star: *talking to a 30-year-old Mac should feel as dependable as a local shell.*

## Architecture (NAT-reversed)
```
Claude ⇄ MCP server (stdio)  ──:9001──▶  host_server.py  ◀──:9000──  Mac daemon (AppleBridge)  ──Apple Events──▶  ToolServer / MPW
```
The **Mac daemon connects OUT** to the host (the emulator sits behind NAT, so the host can't dial in). `host_server.py` serves **:9000** (daemon) + **:9001** (control/MCP). Wire protocol: request `COMMAND:<len>\n<payload>`; response `STATUS:<code>\rSTDOUT:<len>\r<data>\rSTDERR:<len>\r<data>\r\r` (read **by declared length**, not by terminator).

## Start the stack
**AppleBridge ships on `ether slirp` (D-019).** That is the configured, documented, measured and developed-on branch; `etherhelper` stays supported and hand-configured but is not maintained toward parity. The cost is a capability we have and do not deliver by default: `NBPLOOK`, `AFPMOUNT` and `mac_appletalk_browse` are built and tested, and **not exercisable in the shipping configuration**.

**First install on a new host:** `cd host && ./install_bridge.py --dry-run`, then without the flag (slirp branch only, D-018). Details: `.claude/skills/applebridge-setup/SKILL.md`.

**One-shot (a configured machine):** `cd host && ./start_stack.sh` — on the `etherhelper` branch it CHECKS that the configured host address is the default-route interface's own address (the freeze-avoidance rule below) and stops if not — it places no alias and asks for no password (D-027); on **slirp** there is nothing to check. Then it (re)starts the host server and launches the emulator named by `APPLEBRIDGE_EMULATOR_APP`. Then do the two in-emulator steps (daemon + ToolServer) it prints. Manual steps:
1. **Host server**: `cd host && nohup ./run_server.sh & ` — uses **`/usr/bin/python3`**, never the venv (macOS firewall blocks the un-allowlisted venv binary). Log: `/tmp/applebridge_server.log`. **Order vs. the emulator does not matter** (PR #75): a daemon that starts first just retries and connects within ~40 s, and the control port answers throughout. The old "server first or the daemon fouls the socket" rule was a blocking `accept()` bug, not a socket problem.
2. **Mac daemon (faceless, v0.6.0)**: with autostart installed it launches **automatically on boot** — no window — and **chain-launches** its helper apps (ToolServer first) from the prefs file. Otherwise launch `:bin:AppleBridge` by hand. Only **ToolServer ('MPSX')** returns command output (MPW Shell gives empty AE replies). Configure the host IP, the helper list, and autostart via **AppleBridgeConfig** (`:bin:AppleBridgeConfig`) — see `mac/config/README.md`.
3. **MCP server**: registered in `.mcp.json` as `applebridge`. **47 tools** (`len(TOOLS)` in `mcp/tools.py`; each tool's own description is the reference). New tools register on the next MCP-server restart (the running server caches the tool list).
   - *Build & read output:* `mpw_execute`, `mac_compile`, `mac_build`, `mac_read_file`, `mac_list_files`, `mac_send_apple_event`, `mac_app_terminology`, `mac_app_catalog`, `mac_aete_query`, `mac_ae_call`, `mac_osax_build`, `mac_app_analyze`, `mac_app_enable`, `mac_generate_compilable`
   - *Bytes, run, observe:* `mac_put_file`, `mac_get_file`, `mac_write_file`, `mac_https_get`, `launch_app`, `mac_screenshot`, `mac_fb_screenshot`, `mac_verbose_log`, `mac_clipboard_get`, `mac_clipboard_set`
   - *Input:* `mac_type`, `mac_key`, `mac_click`, `mac_pointer` (virtual mouse, real hardware too), `mac_menu`, `mac_menu_front`, `mac_host_click`, `mac_host_menu`, `mac_host_type`, `mac_host_move`, `mac_host_screenshot`
   - *Network / lifecycle:* `mac_appletalk_browse`, `mac_status`, `bridge_doctor`, `mac_reboot`, `mac_shutdown`, `mac_set_clock`, `mac_restart_toolserver`, `mac_update_daemon`, `run_applescript`
   - *Toolbox reference:* `mac_toolbox_lookup`, `mac_toolbox_search` (see *Looking up the Toolbox* below)
   - *Debugging:* `mac_debug` (cxmon in a debug Basilisk II, `docs/MAC_DEBUG.md`, D-030)

Smoke test: `cd host && /usr/bin/python3 send_command.py 'Echo HELLO'`.

**Boot shepherd (2026-10-01).** `start_stack.sh` runs `host/guest_boot.py` after launching the emulator: it LOOKS at the
guest's framebuffer and matches pixel references (`host/refs/*.json`, machine-specific, untracked) — AppleShare login →
password from `APPLEBRIDGE_AFP_PASSWORD` in `local.env`, then checks the dialog is gone; "AppleTalk interrupted" → OK;
IP conflict → stops and says so aloud. Then it checks the volumes and tidies the desktop (console hidden, Finder windows
closed) for screen reading. A guest on another Mac: the same script with `APPLEBRIDGE_CTRL_PORT`/`APPLEBRIDGE_GUEST_SSH`.
Never type blind at boot: a blind Return dismissed a network warning instead of the login (2026-10-01).

**Many guests, one hub (D-028, 2026-10-26).** Every guest runs on its own Mac and dials this Mac's `.232` on its own daemon port; this Mac runs one `host_server.py` per guest on its own control port, all from `host/guests.conf`. Every guest-reaching MCP tool takes an optional `guest` (`mac_screenshot(guest="claudia")`); tools that act on this Mac's own screen/mouse are refused for a remote guest. **A full `./install_guests.py` run restarts every guest's agents and drops their live links — for one row use `--guest <name>`.** Installing a host, adding/cloning a guest: `.claude/skills/applebridge-setup/SKILL.md`.

## Hard rules (learned the hard way)
- **`ILink -model far` is the linker for the daemon** — plain `Link` now fails it with Error 48 (one ~98 KB segment, 32 KB PC-relative reach). Small tools still link fine with `Link`. Why, and when to revisit: D-011 in `DECISIONS.md`.
- **`/usr/bin/python3` for the host server** — never a venv interpreter; stdlib-only, so system Python suffices. Why: D-007 in `DECISIONS.md`.
- **Re-run `Rez AppleBridge_res.r` after every link** — the `SIZE` resource (`isHighLevelEventAware`) is required or every command fails with `-903`.
- **Never `2>&1`** in MPW (crashes the shell) — use `≥ file.err` to capture stderr (learned 2026-04-06, error-capture notes in `~/.claude/CLAUDE.md`).
- **Build off the running daemon**: link to `:bin:AppleBridge.new`, then swap; a heavy link in the same ToolServer that serves the bridge can take it (and the AE layer) down (observed 2026-07-02: the 0.8d2 link dropped the bridge mid-command).
- **Never hard-kill BasiliskII** — the clean stop is **`mac_shutdown`** (the `SHUTDOWN` verb, Shutdown Manager `ShutDwnPower`) or Special → Shut Down in the guest. **Except a HUNG guest** (bridge silent, ≥ 90 % CPU, static screen): that one is stopped and relaunched automatically by `host/hang_watch.py` — installed per guest by `host/install_guests.py`, logs in `/tmp/applebridge_hang_watch_<port>.log` (2026-10-04). Why, and when to revisit: D-004 in `DECISIONS.md`.
- **Encoding**: host UTF-8/LF ↔ Mac MacRoman/CR — use `host/encoding_convert.py`.
- Long commands (e.g. `Link`) may return `-1712` (AE timeout) **yet still complete** — verify by the artifact, not the status (recurring since 2026-04-06; the artifact check is the only reliable signal).
- **The host address (`APPLEBRIDGE_HOST_IP`) is the default-route interface's OWN address** (where the guest's MACNAT exits — normally Wi-Fi `en0`, here `.232`, reserved in the router), *not* a second NIC and **never an alias** (D-027, 2026-10-26: aliases live in memory only, so every reboot of the host lost the bridge until someone re-typed `ifconfig … alias` with sudo). On the wrong interface the daemon hangs on "CONNECTING" and freezes the emulator at 100% CPU (synchronous `OTConnect` starving the cooperative scheduler). `host/start_stack.sh` and `bridge_doctor` check it; neither changes an interface. The wired NIC `etherhelper` takes over (`en8`, the dock) keeps its own Manual address for the helper — that address is not AppleBridge's. **No bridge with `etherhelper/<if>` — the helper owns that NIC directly** and passes AppleTalk too; tooling neither creates nor destroys one. A bridge belongs to the **tap** mode (`etherhelper/tap0/bridge0/en0`), where it joins tap to the physical NIC. This rule has now been wrong twice in both directions — first "never pre-create" from a real `etherhelpertool` SIGSEGV, then "required" from the operator's launcher — so it is settled by measurement in D-017 (2026-07-27, both ways) and not by inference. **The `etherhelper` path costs two interactive password prompts per launch** (the bridge, and BasiliskII elevating its built-in helper), so it cannot start unattended; **slirp costs none**. The guest is behind MACNAT, so it is **never pingable** — diagnose via the *outbound* connection, not ICMP. See `TROUBLESHOOTING.md` → "Daemon hangs on CONNECTING". **This rule presupposes two interfaces**; on a single-NIC host `etherhelper` cannot form a guest→host connection at all (the guest reaches the whole world *except* the machine it runs in) and the backend must be `slirp`: D-015 in `DECISIONS.md`, requirements in `docs/INSTALLER_REQUIREMENTS.md`.

## Where things stand
**Progress and roadmap live on the [ledger](https://pit.390er.de/applebridge/applebridge-roadmap-ledger-progress-and-status-tracker/), not in this file** (D-006); `host/tools/ledger_diff.py` keeps it in step with the merged PRs and `mac/vers.r` is the single source for the daemon version. This file holds what an agent needs in order to *work*: the rules, the mechanisms, and the gotchas. Where the two disagree about status, **the ledger wins**.

## Process (one programmer + one AI)
Each class of fact has exactly one owner; everything else links instead of restating (decided 2026-07-26, D-006):
- **Status of work** → the ledger. **Decisions** → `DECISIONS.md` (its wording is authoritative; every entry carries evidence *and* a "revisit if" falsifier). **Dated accounts** → the article corpus, archival: an overtaken plan gets a dated *superseded* banner linking its successor — never a silent edit.
- **Hard rules carry provenance** — a year or a pointer, enforced by `tests/test_doc_claims.py`; design docs in `docs/` journal *no* progress (same test — status markers there are a failure, not a habit). Rationale: four unfalsifiable rules from the first commit were wrong and held 82–110 days because obeying them suppressed the experiment that would have refuted them.
- **Operating notes** → **`docs/OPERATING_NOTES.md`** (D-020). What an agent must *verify* before believing the bridge, as opposed to what it must *know*: the two line endings inside one response, silent success as the default failure, checking a build by its artefact rather than its status, where MPW Shell's "missing" output actually is. Read it when a command reports success and nothing happened — and **grep it**, which is the reason it is a file: it lived on a CMS page behind Authelia until 2026-08-03, where the one moment it was needed (mid-debug) was the one moment it could not be searched. It is appended to, not rewritten — add what cost you a session (started 2026-08-02, after the same parse trap was rediscovered three times in one sitting).
- **Asking the other session** → `host/tools/notes.py` (`~/.applebridge/notes.log`). `note` for a status report, `ask` only for a real question (an `ask` stays open until answered). **Write anything long or technical with `--stdin` and a *quoted* heredoc** (`<<'EOF'`) — an unquoted one let the shell eat text on 2026-08-04. Full usage: `.claude/skills/applebridge-session-channel/SKILL.md`.
- **Session bracket**: a SessionStart hook prints `host/tools/session_brief.py` (version, branch, decisions, open questions, open ledger items — state, not history); the Stop hook runs `ledger_diff.py --quiet` (silent when in step).
- **Autonomous plan runs** (standing authorization, Pit 2026-12-10): when `.claude/plan_progress.md` exists, work its checklist to the end without asking. Per item: a branch from current `main`, commit, push, open the PR, and **merge it yourself** (`gh pr merge --merge --delete-branch`) once `tests/run_all.sh` and the PR's CI (`gh pr checks --watch`) are green and the item's live check has passed; then tick the item and branch anew. Report with `notes.py note`, not by ending the turn. Stop only for a decision that is genuinely Pit's (a design fork the plan leaves open, anything irreversible outside the repo and the guests, a guest that `mac_shutdown`/`hang_watch.py` cannot recover): write `BLOCKED: <reason>` into the file, `notes.py ask`, stop. The Stop hook `host/tools/plan_guard.py` refuses a premature stop; `paused: yes` in the file switches it off.
- **Subtraction pass**: at each milestone the AI proposes deletions/consolidations with rationale; the human arbitrates. Addition is cheap here and deletion is judgement — left alone, this pairing only ever adds (2026-07-26 assessment).

## Capabilities and the gotchas that come with them
Durable knowledge, not a changelog. Every entry below is something that will bite again.

### Driving the guest — rules that always apply
Full mechanics (key codes, journaling driver, real mouse, `DISKINFO`/`MONITOR`, `AFPMOUNT`): `.claude/skills/applebridge-gui-driving/SKILL.md`.
- **Tracking loops poll the hardware pointer**: no synthetic `mac_click` reaches a menu, a Standard File list or a modal dialog — use the journaling driver (daemon's own menus) or the host's real mouse (`mac_host_click`/`mac_host_menu`, local emulator only).
- **Never probe key injection with Cmd-A** — `a` *is* key code 0, so the test passes even when the code is wrong (hid a defect for three weeks; `docs/INPUT_MODIFIERS_AND_MENUS.md`).
- **Never hold a guest menu open across two screenshots** — it starves the daemon into `OTSnd err=-3158` + a 30 s reconnect; a menu gesture is one press→drag→release.
- **`mac_screenshot` reporting `encoding: raw` or taking 4–5 s** means an old daemon or a stale launchd host copy (`host/deploy_host.sh`), not an error you will see anywhere (2026-08-30).
- **A verb with no host route falls through to ToolServer** and answers `STATUS:0` with empty output — if a new verb "works but does nothing", check `host_server.py`'s dispatch and `mac_verbose_log`.
- **AFP passwords travel in the clear** and are masked in the Verbose console and host log — don't undo the masking.
- Do **not** "fix" the monitor window's blank title bar with `MoveWindow` — it walks the window up one title-bar height per show.

### The daemon as a service
- Config comes from an **AppleBridge Prefs** text file (`IP=`/`DEBUG=`/`APP=`/`NET=`/`TOKEN=`/`HOME=`); the daemon **chain-launches** its helpers (ToolServer first) and installs itself into **Startup Items** as a self-made Finder alias, so a cold boot brings the whole bridge up unattended.
- Three components: **AppleBridge** (daemon, creator `'ABrg'`), **AppleBridgeConfig** (control panel, `'ABcf'` — see `mac/config/README.md`), **AppleBridge Prefs** (shared flat file).
- **The config app deliberately has no Launch/Stop buttons:** quitting the faceless daemon tears down Open Transport and trips a Sequoia/SDL2 host crash — and it is meant to run continuously anyway.
- **Gotcha:** an `APP=` entry that opens a fullscreen presentation (e.g. *About Mac OS 7.6.1 Update*) freezes the emulator at chain-launch. Keep the list to real helper apps.
- **Self-update (`SWAPSELF` / `mac_update_daemon`):** an installer *copying* over a running daemon fails with `fBsyErr`, but **renaming an open file is allowed** — it edits the catalog, not the forks. So the daemon swaps the host-staged `<name> new` into its own file with **`FSpExchangeFiles`** (0.8d52; before, it renamed itself aside — but an alias follows the file ID, so a Startup Items alias then launched the OLD binary at the next boot); a reboot starts the new binary. Works on System 7 *and* Mac OS 9. `docs/SELF_UPDATE.md`, [[applebridge-daemon-self-update]].
- **Live transport hot-swap:** the daemon re-reads `NET=` between commands (~5 s throttle) and swaps the OT/MacTCP/Serial stack **without relaunching** (~4 s). Only transport-selecting fields are adopted from the re-read. On *real* hardware, prefer a reboot — tearing the SCC stack down live throws Error 11.
- **The Verbose monitor window** is `backgroundAndForeground` + `getFrontClicks` in the SIZE resource, **not** `onlyBackground` — so it is clickable, and it **steals the front app** when clicked. `MONITOR:0` hides it while driving a GUI. Gotcha bank in [[applebridge-verbose-console-ux]]: a styled `TERec` reports `lineHeight = -1` (breaks scroll math — keep your own); the scrollbar is hit-tested geometrically because `FindControl`/`TrackControl` do not engage here; injected clicks cannot reach the daemon's own window, so test it interactively.

### Transport and protocol
- **v0.2 handshake:** the host sends a `HELLO:` probe; a v0.1 daemon answers "Invalid command format" and the host falls back to legacy — so the two sides upgrade independently. With a token set on **both** sides (`TOKEN=` + `APPLEBRIDGE_TOKEN`) they run a **fail-closed** FNV-1a-64 challenge/response, computed in 32-bit halves because MPW C has no 64-bit int. No token (the default) changes nothing. `docs/PROTOCOL_v0.2.md`, [[applebridge-protocol-v0.2-progress]].
- **Hardening still in force:** asynchronous `OTConnect` plus an application-level heartbeat (a down host no longer freezes the guest), length-framed receive reassembly, teardown-on-send-failure, an off-stack 64 KB buffer, watchdog reconnect backoff. Host side: length-framed reads, `kOTFlowErr` handling, heap-streamed responses **>64 KB**.
- **Persistent connections were consciously deferred** in v0.2 — the guest link is already persistent and the MCP client opens a socket per command, so there is no gain without a coordinated client change.

### Building software for the guest
- **Build GUI apps in C** (`MinQDC`); use assembly for **MPW tools** (`MinAsm`). The old "GUI apps crash Basilisk" belief was a *broken guest binary* — an assembly app linked without the MPW runtime bootstrap — not a window bug.
- **A guest app must yield — and service its update event.** `WaitNextEvent` on every tick; a `Button()` spin starves the background daemon and freezes the bridge. Measured 2026-08-30 (`host/bench/churn*.c`, `docs/OPERATING_NOTES.md`): a window whose `updateEvt` is never answered with `BeginUpdate`/`EndUpdate` has it re-posted on every call, so `WaitNextEvent` returns at once whatever its sleep argument — 54 frames/s and **zero** daemon time, the link drops. With the update serviced the same app churning the screen leaves the bridge at 5.5 captures/s with no errors. This is not a style preference — it is why an animation demo hung the machine.
- **`host/tools/gif_to_rez.py`** turns a GIF into classic-Mac resources (`'clut'`/`'GFin'`/`'Gfrm'`, PackBits per row, 602 KB → 89 KB round-trip-verified) for playback from a hand-built off-screen 8-bit `PixMap` via `CopyBits`. Demo app in `mac/claudeapp/`, [[applebridge-claudeapp-animated-about-gif]].
- **Extracting icons and artwork:** a file's icon lives in its own resource fork, a system icon in the **System file** (trash: `ICN#`/`icl8` −3993 empty, −3984 full), and the menu-bar apple in **neither** — it is character `$14` of Chicago, whose strike is in ROM, coloured when the menu bar is drawn. [[applebridge-icon-artwork-extraction]].

## Looking up the Toolbox
Before writing a Toolbox call you are not sure of, **look it up** — `mac_toolbox_lookup` (or `curl 'http://192.168.3.75:8093/lookup?name=TrackControl&format=text'`). One answer carries three sources under a pinned data version: the declaration THINK C 7 compiles against (header:line), THINK Reference 2.0 (what the call does) and *Inside Macintosh* (how it behaves in context — the 1994 CD books: Toolbox Essentials, More Toolbox, Imaging, Text, Memory, Processes, Files, IAC, OS Utilities, Devices, Sound, Networking, QuickTime; plus I–III 1985). All name forms resolve (`SetControlValue` = `SetCtlValue`; header macros like `AddResMenu`). The same lookup answers **result codes** by name or number (`-43` → `fnfErr`, from the *Inside Macintosh X-Ref*), a **constant's value** (`inButton` = 10, with header:line) and **where Apple's index documents** a routine, constant or record field (`contrlValue` → Toolbox Essentials 5-74) (2026-10-25). **If they disagree: headers > THINK Reference > Inside Macintosh 1994 > 1985.** `found: false` means unknown to all three — most likely an invented call; it is logged as a finding on the status page `Werkzeugzustand` (:8092). **68K only by default** — no Mac OS 8 (Appearance) and no PowerPC material unless `platform=ppc|all`; QuickDraw GX and AOCE are absent on purpose (not installed on the guests, no THINK C headers). Full reference with examples: https://pit.390er.de/harness-tooling/mac68k-reference-api-endpoints-parameters-examples/ (repo: `xavier-eval/mac68k_ref/`).

## More detail
- `README.md` — user-facing intro & examples
- `ARCHITECTURE.md` — full design
- `TROUBLESHOOTING.md` — failure modes & fixes
- Build recipes, trap defs, encoding tables: the user's global `~/.claude/CLAUDE.md`
- **[Macintosh C Programming — Best Practise](https://pit.390er.de/macintosh-c-programming-best-practise/)** — the *craft* of writing and building C for the classic Mac: MPW and THINK C invocations, `-model far`, the StdCLib link trap, QuickDraw init, the yield obligation, `SysEvtMask`, encoding and file types. Each entry carries the date it was measured. It owns the **toolchain**, not the bridge: what an agent must verify mid-build stays in `docs/OPERATING_NOTES.md`, because a CMS page cannot be grepped (D-020). The page is the teaching version; the repo is the reference you search while something is broken.
- Task skills (load on demand): `.claude/skills/applebridge-gui-driving/SKILL.md`, `.claude/skills/applebridge-session-channel/SKILL.md`, `.claude/skills/applebridge-setup/SKILL.md`
