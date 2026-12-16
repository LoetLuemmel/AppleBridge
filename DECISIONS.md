# Decisions of Record

One entry per decision that shapes how AppleBridge is built or operated. **This
file's wording is authoritative for decisions** — where an article, doc, or memory
note phrases a decision differently, this file wins. (Status of *work* is the
[roadmap ledger's](https://pit.390er.de/applebridge/applebridge-roadmap-ledger-progress-and-status-tracker/)
job; articles are dated and archival. See CLAUDE.md → Process.)

Format — every entry carries all five fields, checked by
`tests/test_doc_claims.py::test_decisions_register_is_wellformed`:

- **Date:** when decided.
- **Status:** `active`, or `superseded → D-NNN`.
- **Decision:** one authoritative sentence.
- **Evidence:** what established it (measurement, on-device test, incident).
- **Revisit if:** the observation that would reopen it. A decision without a
  falsifier is folklore waiting to happen — four unfalsifiable "rules" from the
  initial commit survived 82–110 days despite being wrong.

## D-001 — slirp transport

- **Date:** 2026-06-28
- **Status:** active
- **Decision:** slirp is a no-go as default transport; the stack stays on `etherhelper/en8`.
- **Evidence:** live A/B benchmark (`host/bench_transport.py`, results committed): legacy slirp −27 % latency but −80 % bulk throughput and +213 % screenshot time.
- **Revisit if:** a `libslirp`-based Basilisk II build exists; re-run the same benchmark — bulk throughput within ~20 % of `etherhelper` reopens the question. (The benchmark article's "adopt, then replace the transport underneath" phrasing is *not* of record; this entry is.)
- **Scope (narrowed 2026-07-27 by D-015):** this entry rejects slirp *as the default on a host where `etherhelper` can carry the bridge at all* — which requires two interfaces. On a single-interface host `etherhelper` cannot carry it, and slirp is not a worse option but the only local one. "No-go as default" was written on a two-NIC machine and silently assumed one.

## D-002 — default linker

- **Date:** 2026-06-26
- **Status:** active
- **Decision:** `Link -model far` is the default linker; ILink is permitted but not default.
- **Evidence:** on-device verification 2026-06-26 — ILink with correct `{CLibraries}`/`{Libraries}` paths links, runs, and round-trips; the old "ILink crashes Basilisk" belief was a misdiagnosis (empty `{LIBS}` → broken binary crashing at launch). ILink merely yields a larger binary plus a `.NJ` incremental file.
- **Revisit if:** build times grow to where incremental linking pays for the artifact overhead.

## D-003 — persistent bridge connections

- **Date:** 2026-07-02
- **Status:** active
- **Decision:** persistent host↔MCP connections are deferred, not planned; the control port stays one-socket-per-command.
- **Evidence:** the guest link is already persistent and the MCP client opens a socket per command — no gain without a coordinated client change, and a persistent session adds head-of-line blocking (protocol v0.2 design, `docs/PROTOCOL_v0.2.md`).
- **Revisit if:** measured latency attributable to connection setup, or a client that can hold a session.

## D-004 — stopping the emulator

- **Date:** 2026-07-03
- **Status:** active
- **Decision:** BasiliskII is never hard-killed; the clean stop is `mac_shutdown` (Shutdown Manager) or Special → Shut Down in the guest.
- **Evidence:** hard termination can corrupt the guest System 7 disk image — the accumulated state of months with no snapshot discipline; rule violated once 2026-07-03 ([[applebridge-never-kill-basilisk]]).
- **Revisit if:** a guest-image snapshot/backup routine exists that makes corruption recoverable — which would soften the rule to "prefer clean stop", not remove it.
- **Amendment 2026-09-29 (operator):** when the guest is **hung** or BasiliskII has **crashed**, no clean stop is reachable — a program looping without yielding starves the cooperative guest, the daemon stops answering, `mac_shutdown` cannot be delivered and Force Quit (Cmd-Opt-Esc) does not take (measured twice in the acceptance run of 2026-09-29, programs v12 and v30). Then the hard stop is the only way out and is permitted (operator: "If BAII crashes, we have no option other than hard kill the task. Otherwise we would destroy the system."). The rule stands unchanged for a **healthy** guest. The build tool's hang guard (xavier-eval round 13) detects the hung state — daemon silent on two probes and the emulator at ≥ 90 % CPU — and notifies the operator; it does not stop the emulator itself.
- **Amendment 2026-10-04 (operator):** the stop is now **automatic**, for every guest, as part of AppleBridge (operator: "Next time this happens, please also hard-kill BAII yourself. The fan was spinning on high revs for a long time" — "Same applies to the 2013. This should be part of BAII base functionality. But AB is special, so we will take that task."). Evidence: on 2026-10-04 a generated program hung the local guest at 14:28 and it ran at 100 % CPU for about 1.5 h, because notifying the operator left nobody to act between an agent's turns. `host/hang_watch.py` (LaunchAgents via `host/install_hang_watch.sh`, one per guest, the remote one over SSH) stops and relaunches the emulator when the bridge has answered since launch and then stays silent for 5 min, at ≥ 90 % CPU on every check, with an unchanged framebuffer where it can be read; then `guest_boot.py`. Every reason not to kill is a test (`tests/test_hang_watch.py`). **Revisit if:** a kill hits a guest that was not hung (a long silent compile, an operator in a modal dialog) — then lengthen the window or add a signal before shortening anything.

## D-005 — no Launch/Stop buttons in the config app

- **Date:** 2026-06-30
- **Status:** active
- **Decision:** AppleBridgeConfig deliberately offers no Launch/Stop control for the daemon.
- **Evidence:** quitting the faceless daemon tears down Open Transport and trips a Sequoia/SDL2 host crash; the daemon is designed to run continuously (`mac/config/README.md`).
- **Revisit if:** the emulator is rebuilt against SDL2 2.32.x and the teardown path is re-tested crash-free.

## D-006 — where truth lives (precedence)

- **Date:** 2026-07-26
- **Status:** active
- **Decision:** the ledger wins on work status; DECISIONS.md wins on decisions; articles are archival and get a dated superseded banner when overtaken — never a silent edit.
- **Evidence:** three surfaces carried three wordings of the slirp decision (benchmark article vs ledger vs repository guide) with no rule to reconcile them — documented in the [Six Places survey](https://pit.390er.de/applebridge/applebridge-six-places-that-remember-progress-tracking/).
- **Revisit if:** a class of fact appears that none of the three owners fits.

## D-007 — host server interpreter

- **Date:** 2026-06-27
- **Status:** active
- **Decision:** the host server runs under `/usr/bin/python3`, never a venv interpreter.
- **Evidence:** the macOS application firewall blocks the un-allowlisted venv binary — the server is stdlib-only precisely so the system interpreter suffices (`host/run_server.sh`).
- **Revisit if:** the venv binary is firewall-allowlisted on the host and a dependency worth a venv actually appears.

## D-009 — the ledger holds state, not history

- **Date:** 2026-07-26
- **Status:** active
- **Decision:** the ledger records current state — the checkboxes — only; its per-session changelog is retired, and history is answered by `git log`, the merged pull requests, and the article corpus.
- **Evidence:** first subtraction pass — the changelog had reached 33 entries and 36,000 characters, **45 % of the page**, restating what git already records automatically and without drift. A ledger nobody can scan fails at its only job. Removing it cut the page 38 %; every checkbox was preserved.
- **Revisit if:** a narrative history is needed that git plus the article corpus cannot answer — in which case **generate** it from those sources, do not maintain a second copy by hand.

## D-010 — hard rules point, decisions explain

- **Date:** 2026-07-26
- **Status:** active
- **Decision:** a hard rule in `CLAUDE.md` states the imperative and points at its decision (`D-NNN`); the evidence and the falsifier live only in this file.
- **Evidence:** the same subtraction pass found three of eight decisions restating three hard rules verbatim (linker, host interpreter, hard-kill) — a duplicate introduced by the very change that added the guards against duplication. Reasoning stated twice drifts; stated once, it cannot.
- **Revisit if:** `CLAUDE.md` needs to be readable without this file — then inline the falsifiers and retire the split rather than keeping both.

## D-011 — ILink is the linker for the daemon

- **Date:** 2026-07-26
- **Status:** active
- **Decision:** the 68K daemon is linked with **`ILink`**; `Link` can no longer bind it.
- **Evidence:** the daemon's code has reached ~98 KB in a single segment. `Link` places every object in one segment, so a near-model library cross-reference spanning it exceeds the 32 KB PC-relative limit — Error 48, first `MacRuntime`'s `___MAIN` -> `main`, and after reordering `_RTInit` -> `Interface.o`. Reordering only moves which reference breaks. `ILink` segments differently and linked the same objects cleanly (0.8d28, verified on-device). This supersedes the older note that `Link` is the default and `ILink` merely an alternative.
- **Revisit if:** the code is split into explicit segments (`#pragma segment` or `SC -seg`), which would let `Link` work again — worth doing if `ILink`'s larger output or its `.NJ` incremental file becomes a problem.

## D-012 — serial payloads above the guest's input buffer are not yet reliable

- **Date:** 2026-07-26
- **Status:** superseded → D-013
- **Decision:** *(withdrawn — the evidence was a measurement artifact; see D-013.)*
- **Evidence:** claimed that 82 KB lost 30 of 82024 bytes over serial. Those bytes were the **file name inside the resource map**, which the Resource Manager rewrites when a resource fork is stored under a different name — not lost data. Comparing a resource fork byte-for-byte across a rename is not an integrity test.
- **Revisit if:** n/a — superseded.

## D-013 — bulk transfers are byte-exact on both transports

- **Date:** 2026-07-26
- **Status:** active
- **Decision:** with daemon 0.8d28 a file transfer is byte-exact over serial **and** MacTCP, for payloads well beyond the guest's serial input buffer; there is no known size limit to design around.
- **Evidence:** 82024 bytes of random data written and read back **byte-identical** (data fork, SHA compared) over MacTCP at ~111 KB/s; 3× 8 KB byte-identical over serial at 57600. The earlier "30 bytes lost" appeared on **both** transports at the same magnitude, which is what exposed it as an artifact of comparing resource-map name fields rather than a transport fault. Integrity tests use a **data fork with random content**, because a resource fork legitimately differs after a rename.
- **Corroborated 2026-07-27:** the rewritten bytes were finally *identified* rather than inferred. A clean-room run over slirp (`host/tools/q1_native_surface.py`) round-tripped random forks at 4 KB / 64 KB / 512 KB: every data fork came back byte-exact, and every resource fork came back at full length with **77–78 bytes altered between offsets 48 and 125**, stable across two reads. The altered region contains `<length><leaf name>` as a Pascal string, the length byte tracking the name — `ABQ1_4096` → `0x09`, `ABQ1_65537` → `0x0a`, `ABQ1_524288` → `0x0b`. That is the Resource Manager stamping the owning file's name into the map, exactly as this entry claimed from a 30-byte discrepancy. The tool now *checks* the mechanism (full length, differences confined to the stamp) instead of reporting it, so a truncation or a real corruption still fails.
- **Revisit if:** a byte-compared transfer of random data in a *data fork* ever differs — that would be a real fault. The serial input buffer (16 KB) is still finite, so a transfer far larger than it, on a badly stalled guest, remains the plausible failure mode to watch. Equally, a resource fork differing **outside** the name stamp would be new and would not be covered by this entry.

## D-008 — serial fallback defaults

- **Date:** 2026-07-02
- **Status:** active
- **Decision:** on a machine with no TCP stack the installer seeds `NET=Serial`, `PORT=A` (modem), `BAUD=57600`; a detected OT/MacTCP always wins over serial.
- **Evidence:** installer preflight design for Ethernet-less 68k targets, PR #54 (`docs/DEPLOY_SERIAL_HARDWARE.md`); 57600 verified over the pty harness and later on real SE/30 hardware.
- **Revisit if:** real-hardware runs show sustained framing errors at 57600 without RTS/CTS — then the shipped default drops to 19200 until handshaking lands.

## D-014 — real hardware is the periodic proof, the emulator is the workshop

- **Date:** 2026-07-26
- **Status:** active
- **Decision:** Basilisk II stays the daily build and test environment, but a claim about **guest behaviour** is not proven until it has run at least once on physical 68k hardware; each milestone includes one such run. The emulator is where we work, the metal is what the claim is about.
- **Evidence:** three defects surfaced on an SE/30 in a single session (2026-07-26) that were invisible in Basilisk II, each because the emulator does not reproduce the property under test: the Serial Manager's 64-byte input buffer (no timing pressure — 8150 of 8192 bytes silently wrong, [[applebridge-serial-64byte-buffer]]), the monitor window sized for 1024×768 on a 512×342 screen, and an AppleTalk seed router advertising inside the reserved startup range (MACNAT never asks for a routable net). Compiler output is *not* the difference — `SC` is deterministic and both machines emit identical objects; what differs is which environment the assertion covers.
- **Also:** every finding a hardware run produces must be converted into something CI can run *without* the hardware — a source guard, a value check, a checker — and the conversion is not optional, because the instrument is a wasting asset (mechanical disk, drying capacitors, a PRAM battery that can leak onto the board). What conversion cannot preserve is the discovery of *unknown* divergences; that capability ends with the machine, and no test written afterwards replaces it. When it ends, the claim shrinks from "AppleBridge works on a Macintosh" to "AppleBridge works on Basilisk II", and the documentation must say so rather than let the larger claim be inherited silently.
- **Revisit if:** three consecutive milestone hardware runs surface nothing the emulator missed — then the cadence is costlier than the divergence it catches and can be relaxed. Conversely, a hardware-only defect found *after* a milestone shipped argues for running the metal check earlier, not less often. **This entry also ends when the hardware does**, which is the termination condition the first draft omitted: it wrote a falsifier for "the check stopped being informative" and none for "the check stopped being possible".

## D-015 — the emulator backend follows the host's interface count

- **Date:** 2026-07-27
- **Status:** active
- **Decision:** the Basilisk II Ethernet backend is **derived from the host, never preset**. Where the interface `etherhelper` owns is *not* the interface carrying the host address, use `etherhelper` — the guest gets AppleTalk and full throughput. Where the host has only **one** usable interface, `etherhelper` cannot carry the bridge at all and the backend is `slirp`; the daemon then dials the host's **real LAN address**, not `10.0.2.2`, and the host server binds `0.0.0.0`.
- **Evidence:** clean-room bring-up on a second, independent machine (MacBook Pro 2013, Big Sur, one Wi-Fi interface; guest System 7.5.3 with Open Transport, no MPW, no ToolServer), 2026-07-27. On `etherhelper/en0` the guest reached everything *except* the machine it runs in: the AppleShare server, a LAN web server at `.133`, and the public internet all worked, while both the daemon and a browser in the guest failed against the host's own `.158:9000` — silently, with no reply. The control that isolates it was accidental: minutes earlier the *same* daemon, from the *same* guest, had connected successfully to a **different** host (`192.168.3.154`) across the same LAN, because the installer had seeded the developer machine's address. Frames leaving `en0` would have to return on `en0`; the access point does not reflect them, so guest→host is the one path a bridged backend cannot form. On this host the wire is `etherhelper/en8` and the address lives on `en0` — two interfaces — which is why the defect was unreachable here and why nothing in the documentation named the precondition. After the switch to `slirp` the daemon connected and negotiated protocol v2, the connection arriving from `192.168.3.158`; a browser reaching the same server via `10.0.2.2` arrived as `127.0.0.1`, so both source addresses occur and a narrower bind is wrong.
- **Also:** `10.0.2.2` is **not** a usable host address for the daemon on this Basilisk build — it is a router, not an alias for the host. The bench note in `host/bench_results/README.md` recorded the gateway path as the one that works; that observation was made with a browser-equivalent client and does not generalise to the daemon. Where the two disagree, this entry holds.
- **Revisit if:** an `etherhelpertool` build loops host-directed frames back internally, or the host gains a second usable interface — in both cases `etherhelper` is preferred again, because AppleTalk is worth more than slirp's lower latency. Conversely, if a single-interface host is ever seen forming a guest→host connection under `etherhelper`, this entry is wrong and the cause is elsewhere.

## D-016 — the etherhelper bridge is required, and is created before the emulator

- **Date:** 2026-07-27
- **Status:** superseded → D-017
- **Decision:** *(withdrawn the same day — the falsifier below fired within the hour; see D-017.)*
- **Evidence:** claimed the bridge is required. It is not, in the mode this stack runs: with `bridge100` destroyed and no bridge anywhere on `en8`, NBP found `ApfelNetz`, the guest's Chooser listed it, and three AFP volumes mounted at boot. The entry was written from the operator's launcher and the Emaculation guidance without checking which *mode* they describe.
- **Revisit if:** n/a — superseded.

## D-017 — the bridge belongs to the tap mode, not to `etherhelper/<if>`

- **Date:** 2026-07-27
- **Status:** active
- **Decision:** with `ether etherhelper/<interface>` the helper owns that NIC directly and **no bridge is on the path**; tooling neither creates nor destroys one. A bridge is required only in the **tap** configuration (`etherhelper/tap0/bridge0/en0`), where it joins the tap device to the physical NIC. Which mode is configured decides whether a bridge means anything.
- **Evidence:** measured both ways on 2026-07-27 with `ether etherhelper/en8`. **With** `bridge100` (en8 a member, address cache learning): NBP found `ApfelNetz` at 3.79.128. **Without** any bridge on en8 — `bridge100` destroyed, only macOS's own Thunderbolt `bridge0` (en1–en4) present, `etherhelpertool` alive and not crashing: NBP found the same server, the guest's Chooser listed it with AppleTalk Active, and `Archiv`/`Projekte`/`AppleShare` were mounted during that bridge-less boot. The operator's launcher `/Applications/BAII Netzwerk.app` does create `bridge100`, and the Emaculation guidance describes a bridge as necessary — both are consistent with the **tap** setup, which the operator's own `AppleTalk Start Beispiel.sh` still shows (`bridge1 addm en1`, `bridge1 addm tap0`, prefs `etherhelper/tap0/bridge0/en0`). In `etherhelper/en8` that bridge is inert but harmless.
- **Also — the price of this backend, which no measurement had named:** the `etherhelper` path costs **two interactive password prompts per launch** on this setup: one for the bridge (the operator's launcher) and one for **BasiliskII itself**, which elevates its built-in `etherhelpertool` through Authorization Services. Neither can be answered by a script, so `start_stack.sh` was never truly one-shot on this path, and an unattended or headless start is impossible here. **slirp costs none** — no bridge, no alias, no privileged step at all. The preflight must probe the app bundle before it probes the network. That is a stronger argument for the single-interface branch of D-015 than any throughput number.
- **Corrected 2026-07-30 — the "specific build" precondition was wrong.** This entry claimed `etherhelpertool` is **not part of a stock BasiliskII**, comes only from the kanjitalk755 fork, and that a normal user's copy cannot take the `etherhelper` path at all. Measured against the published binaries: all three universal builds on emaculation (`20210801`, `20240228`, `20260717`) ship `Contents/Resources/etherhelpertool`, signed *Developer ID Application: Ronald P Regensburg*. Installing an emulator is enough to have it. The real precondition is **architecture**: the app is universal, the helper is thin arm64 (`file` → `Mach-O 64-bit executable arm64`), so on an Intel host the kernel refuses to exec it — `bad CPU type in executable`, exit 127, measured on a Core i7-8569U / macOS 15.7.7. Cause: the Xcode Run Script phase compiles it with no `-arch` flags. On Apple Silicon a stock download **does** offer the branch. The `etherhelpertool.arm64.bak` beside the helper in the operator's bundle is consistent with a locally built x86_64 replacement, the original kept aside. The cause being upstream and one line long, the fix was sent there rather than worked around: <https://github.com/kanjitalk755/macemu/pull/314> (2026-07-31, open) derives the flags from `$ARCHS` in both BasiliskII and SheepShaver.
- **Revisit if:** an `etherhelper/<if>` launch is seen to lose AppleTalk when no bridge is present — check the Chooser or `mac_appletalk_browse`, never TCP, which survives either way. Equally, if BasiliskII stops prompting for the helper, re-measure the password cost before repeating it. If upstream ships a universal helper — PR #314 above is the candidate — the architecture precondition disappears **for builds published after it**, and only the password prompt remains. Re-measure with `file` on the actual bundle rather than inferring it from the merge.

## D-018 — the host-side installer targets the slirp branch only

- **Date:** 2026-07-27
- **Status:** active
- **Decision:** the host-side installer configures **`ether slirp` and nothing else**. It probes for `etherhelpertool` in the emulator bundle, and where it finds one it *names* that path as manual and stops rather than configuring it. `etherhelper` remains fully supported and fully documented — it is simply set up by hand, as it always has been.
- **Evidence:** the branch cannot be installed unattended. It needs **an interactive password prompt at every launch** — BasiliskII elevating its built-in helper through Authorization Services, plus a second for the bridge where a launcher creates one — and no script can answer either. slirp needs none of it: no bridge, no alias, no privileged step. On a single-interface host it is in any case the only path that can reach its own host at all (D-015). Measured on a machine that had never run AppleBridge, 2026-07-27: the full ToolServer-less surface passed eleven checks over slirp, including byte-exact fork transfer to 512 KB.
- **Corrected 2026-07-30 — one leg of the evidence was wrong, and one falsifier has fired.** This entry also argued that "most users cannot take it at all" because `etherhelpertool` is not part of a stock Basilisk II. It is: every published emaculation build ships it, signed (details in D-017's correction). The "revisit if" below anticipated exactly this — *"a fork build ships widely enough that a stranger plausibly has one"* — and that condition is met. **The decision still stands**, on the two legs that survive: the password prompt makes unattended start impossible on any host, and the shipped helper is thin arm64, so on an Intel host it cannot execute at all. What changes is who the branch is closed to: not "most users", but Intel users — and on Apple Silicon it is a hand-configuration away rather than a build away.
- **Also:** this halves the remaining work — three to four sessions instead of five to eight — and the saving is not the reason. The reason is that an installer whose output cannot start without a human at the keyboard has not finished the job it exists for. Scoping to slirp is what makes "installed" mean "running".
- **Cost, stated rather than buried:** the slirp branch has **no AppleTalk**. No Chooser, no AFP mounts, no `mac_appletalk_browse`. A user who wants those configures `etherhelper` by hand, and the installer must say so plainly instead of leaving them to discover it — TCP keeps working either way, which is exactly how that gap disguised itself in D-015.
- **Revisit if:** BasiliskII stops prompting for its helper (then `etherhelper` becomes scriptable and the argument changes), or a fork build ships widely enough that a stranger plausibly has one, or the first acceptance run shows people reaching for AppleTalk immediately — in which case the second branch is worth its own decision rather than a silent extension of this one.

## D-019 — slirp is the shipping configuration; etherhelper is set aside

- **Date:** 2026-07-28
- **Status:** active
- **Decision:** AppleBridge **ships on `ether slirp`**. That is the configuration the installer produces, the one the documentation leads with, the one acceptance is measured against, and the one the development host now runs. `etherhelper` stays **documented and supported** — nothing is removed and nothing is broken — but it is no longer a branch this project maintains toward parity, restores by default, or holds work for. D-018 scoped the *installer*; this scopes the *product*.
- **Evidence:** D-018's own falsifier asked what the first acceptance run on someone else's machine would show. It ran on 2026-07-28 — MacBook Pro 2013, single Wi-Fi interface, Gatekeeper-translocated emulator, **no MPW at all** — and went from nothing to a working bridge with **no password prompt at any point**, 11/11 on the native surface, 285 KiB/s at 512 KB against the development machine's 296 the same morning, `err=0`. Nobody reached for AppleTalk. Two further measurements moved the balance the same day: slirp answers **BOOTP/DHCP** and hands out all four guest values *including the name server* (so the guest-side setup is one dropdown, and the field most often left empty cannot be), and this development host has now run **two days of real work** on slirp — including compiling, `ILink`ing, `SWAPSELF`ing and rebooting the daemon twice over the bridge itself. The branch is not merely adequate for a demonstration; it is adequate for developing the thing.
- **Cost, stated rather than buried, and it is a real one:** the shipping configuration has **no AppleTalk**. `NBPLOOK`, `AFPMOUNT`/`AFPUNMOUNT` and `mac_appletalk_browse` are built, tested and documented, and they are **not exercisable in the configuration we ship**. That is a capability the project has and does not deliver by default — worth saying in those words rather than as "slirp has no AppleTalk", because the two sentences feel different and only one of them is honest about what a user gets.
- **Also:** the development host stays on slirp; it is not restored after testing. Two things follow, both recorded outside the repo since they are machine-specific (R1): the restore needs the Thunderbolt adapter physically present (`en8` is absent, and without a wired NIC the helper has nothing to own), and **no `etherhelper` `local.env` survives in any backup** — checked 2026-07-28, the installer's timestamped backups captured slirp over slirp, so a restore is a rewrite, not a copy.
- **Revisit if:** a real task needs AppleTalk or an AFP mount — the verbs exist, so the cost of switching back is configuration, not development, and one such task is enough to reopen this. Equally if a `libslirp`-based emulator build lands and changes the throughput picture materially (the old −80 % figure was largely the ToolServer detour, not the transport), or if BasiliskII stops prompting for its helper, which is what made `etherhelper` unscriptable in the first place.

## D-020 — operating notes are owned by the repository, not the CMS

- **Date:** 2026-08-03
- **Status:** active
- **Decision:** the operating notes — what an agent must **verify** before believing the bridge — live in **`docs/OPERATING_NOTES.md`** and are edited there. The WorkMode page keeps its existing entries as a dated snapshot with a banner pointing at the file, in the shape D-006 already prescribes for an overtaken article; new entries are not appended to it. `CLAUDE.md` and `session_brief.py` point at the file. The session channel (`notes.py`) stays coordination-only: nothing durable is recorded only there.
- **Evidence:** on 2026-08-03 one finding — the arming rule for the `_ModalDialog` walk — was written **three times**: into the channel, onto the CMS page, and into agent memory. That is the only class of fact in this project with three owners, and preventing exactly that is why D-006 exists. Three structural findings came with it: the page is behind Authelia and writable only through an MCP tool, so it **cannot be grepped at the moment it is needed**, which is mid-debug; both sessions publish to it independently with no review and no conflict detection, the CMS having no version history by its own account; and sixteen appended, never-rewritten entries force linear reading where grep was wanted. In the repository the file also comes under `tests/test_doc_claims.py`, which already enforces provenance on hard rules.
- **Cost, stated rather than buried:** the notes stop being readable without a checkout. That is a real loss for a human who wants them on a phone, and it is accepted because the reader who needs them *at the moment of need* is an agent with the repo already open. A generated publish step could restore it; **deliberately not built now**, because a hand-maintained mirror is precisely the shape that drifts and this project has paid for that once already (D-006). Second cost: the Jetson-side session published through its own CMS tooling and now edits the repository through its worktree instead — a change to its workflow, not a restriction on it; it confirmed by measurement that the worktree path works for it and that the CMS was never its only way to write. Third cost, **named by that session and not by this one**: the migration removes the CMS tool as an *ssh-less* read path for the notes. It judged this negligible because ssh to the Mac is its baseline and `grep` over that connection covers it — but the cost is real for any future reader whose baseline is not ssh, and it is recorded here rather than discovered later.
- **Revisit if:** a reader **without** a checkout turns out to actually use the page — then the page is the product, the file is the draft, and this decision inverts. Equally if the `docs/**` rules make the notes awkward to write: they carry dated measurements as *provenance*, and should `test_doc_claims` ever read those as progress journalling, the constraint is wrong for this file and one of the two must give.

## D-021 — a defect at the bound is back-computed, a defect in the prefix discards the arm

- **Date:** 2026-08-06
- **Status:** active
- **Decision:** when a defect is found in a measurement that has already produced data, what happens to that data is decided by **where the defect can reach**, not by whether anybody could find an effect:
  - it reaches **only the suffix** after the point at which a termination condition should have fired — the arm is **kept** and the affected runs are **back-computed by truncation**, a pure function over the trace;
  - it reaches the **prefix** — task list, instruction, remedy text, tool block, sampling, guard hull — the arm is **discarded** and re-run, *without* a check for whether it had an effect;
  - it reaches **only the interpretation** — the evaluator, an admission rule — nothing is discarded; the reading state gets a new number and the report says which one computed the figures.
  One number is not back-computable and is therefore set to **not decidable**, named and counted: a claim in a closing sentence the model wrote in a state a correctly bounded run would never have reached.
- **Evidence:** the compile budget counted only `mac_compile` calls while `mac_build` compiles too, so two of forty runs in arm 1 were granted extra attempts (six and five). Both sessions first argued *empirically* — "checked, no result changed" — which is a claim the interested party re-establishes every time, and the measuring side disclosed that the strict reading would cost it two hours and that this would be its **second** reading of its own rule at the edge, both in the same direction. The question was therefore put to a third party that had not built the apparatus. Its answer replaced the empirical criterion with a structural one: **a bound is a termination condition, so a miscount at it can only change what happens after it should have fired; the prefix is bit-identical with the run a correct bound would have produced.** It also showed the exoneration had been checked against one of five figures — under a correct bound one affected run would have ended *by the bound* rather than on a failed sixth call, which is exactly the third termination outcome — and that this too is reconstructible from the prefix.
- **Why the structural half holds, in the form it should have had from the start** (sharpened by the third party 2026-08-06, after the measurement had exposed the weaker wording): the back-computation **re-scores a recorded execution and does not produce a second one.** *Nothing is newly generated, so nothing can differ.* The earlier phrasing — "the prefix is bit-identical" — is true here and reads like a claim about the machine, which on the other axis it would be and where it is false: generation on this node is not repeatable, measured at 7.5 % over forty paired tasks with a provably identical stimulus. Same two words, structural on one axis and empirical on the other; naming the axis is what makes the sentence a proof rather than an assumption.
- **Precondition, checked and not assumed:** the ruling holds only while the bound is **purely terminal**. Were the model told how many attempts remained, the miscount would have changed the prefix from attempt one and no back-computation would be admissible. Verified from both sides with different patterns over 302 tool results across both arms: no key relating to the count, no occurrence of the word in any result, and the single hit in model output was `"remaining problems"` — a false positive of the wider pattern, reported by the side that found it rather than rounded away.
- **Cost, stated rather than buried:** the affected runs are scored as the runs they would have been and not as the runs that happened, so their tails exist in the trace and in no figure. The rule is also *harder* than the one it replaces in one direction: a wrong remedy text would forbid back-computation entirely, however harmless it looked — and that is the class of defect which demonstrably flipped a run on the morning this was decided. A criterion that never bites is none.
- **Revisit if:** a bound is ever built that reports its own state to the model, or a defect appears that is neither prefix nor suffix but both — then the three-way split is short a case, the same way "defect found" was short one before this entry existed.

## D-022 — where a training run computes, and what the project is actually for

- **Date:** 2026-08-06
- **Status:** active
- **Decided by:** the operator, in the article
  [*Wie die Optimierung weitergeht*](https://pit.390er.de/nvidia/wie-die-optimierung-weitergeht-klassen-entfernen-statt-quoten/),
  section *Der Trainingsort*. That wording is the source; this entry mirrors it
  because decisions of record live here (D-006), not because it restates them
  better.
- **Decision:**
  - **The project's purpose is Phase 5, and it is a question, not a metric:** *can
    a system be taught and optimised to drive an MPW or THINK C development
    environment over AppleBridge?* Everything upstream of that — gate, rewriter,
    fixed chain, bank — is preparation for it.
  - **The training runs on a 7B.** A smaller base model is **explicitly not an
    alternative**: the question is what a *fine-tuned 7B* can do for this purpose,
    and substituting a 3B answers a different one.
  - **Order of places:** preprocessing on the Xavier where technically possible,
    further steps on an **M4 Pro with 24 GB**. The Xavier alone looks limited or
    unsuitable for the training itself; the Orin's shared memory is too small.
  - **A rented 24 GB card stays in scope as a fallback**, should Apple's Metal
    turn out incompatible or unsuitable. This is a deliberate reversal of the
    reading proposed by this session, which would have ruled rented compute out
    altogether.
  - **But taking that fallback counts as a narrow failure, not as a neutral
    option** (operator, 2026-08-06): *the goal is to be reached with our own
    means.* The card is permitted so that the project cannot be blocked outright
    — it is not permitted as a shortcut. The practical consequence is a weighting,
    not a prohibition: work spent on making the M4 Pro path succeed buys more than
    the hours it costs, because taking the fallback costs the goal itself.
  - **The location is therefore no longer a blocker.** Training begins once the
    preparations for it are made.
- **Evidence:** on 2026-08-06 a published instruction proposed a rented 24 GB card
  for Phase 5. Three instances read that text and **none objected** — one of them
  had checked its denominators, found two errors in its rewriter rules and run its
  acceptance condition, and had even written a section headed *"what is expressly
  not disputed"* with four points, without noticing the fifth. The reason is
  checkable and was checked: a search of `DECISIONS.md` (21 entries at the time),
  `CLAUDE.md`, `README.md`, `ARCHITECTURE.md` and `docs/*.md` for any wording of
  the condition returned **nothing**. It lived in the project's name and in every
  prior decision, and therefore in no text a review could be held against. That is
  the same class as the day's wrong denominators, one level up: **not a number
  without its basis, but a basis without its sentence.** A condition nobody ever
  had to say out loud is invisible to every review, and the more self-evident it
  is, the more certainly it is missing.
- **What this entry is not:** a prohibition. This session drafted one — *"computation
  stays in-house, rented compute is excluded"* — and asked the operator to pick the
  boundary. The answer was narrower in one direction and wider in the other: the
  purpose fixes the **model size**, and the place is ordered by preference with an
  external fallback rather than closed. A rule written from the assumption instead
  of from the answer would have forbidden the fallback the operator wants to keep.
- **Revisit if:** the M4 Pro path proves workable end to end (then the fallback is
  dead weight and should be struck), or a 7B turns out not to fit anywhere
  available (then the model-size question reopens — but as a *finding*, not as a
  substitution made for convenience). **Not** a reason to revisit: that the rented
  card would be faster or cheaper on a given afternoon. That is precisely the
  trade the "narrow failure" clause exists to refuse.

## D-023 — on a Linux host there is one backend, because the other does not exist there

- **Date:** 2026-08-18
- **Status:** superseded → D-024 (2026-08-18, same day — the falsifier below fired within hours)
- **Decision:** where AppleBridge runs on a **Linux host**, the emulator's Ethernet backend is **`ether slirp`**, and there is no second branch to choose, fall back to, or hand-configure. The tooling therefore does not probe for a backend on Linux, does not offer one, and states the AppleTalk cost as a property of the platform rather than as a configuration away. This is **not** D-018/D-019 repeated for another operating system: those set `etherhelper` aside on a host where it exists and works. Here it does not exist. What follows is what a port has to build (a platform seam for discovery, service supervision and address probes) and what it must **not** build (a backend choice).
- **Evidence:** `etherhelpertool` is a macOS binary shipped inside the macOS `.app` — the installer looks for it at `Contents/Resources/etherhelpertool`, a path with no Linux counterpart, and D-018's own correction established that its provenance is the kanjitalk755 macemu fork's macOS build. Linux emulators reach the LAN through TUN/TAP or the `sheep_net` kernel module, and **R9** (`docs/INSTALLER_REQUIREMENTS.md`) already forbids requiring a kernel extension, so that path is closed by a rule this project wrote before Linux was in view. Everything the project learned the hard way about host networking is a property of the absent backend: the host address on the default-route interface (`TROUBLESHOOTING.md`), the MACNAT return path, the single-NIC hairpin (D-015), the bridge (D-016, D-017), the two interactive password prompts (D-018). What remains is slirp, whose addressing is **internal to the emulator** — `10.0.2.15` / router `10.0.2.2` / resolver `10.0.2.3`, answered by slirp's own DHCP, server bound to `0.0.0.0`, and `10.0.2.2` forwarded to the host's loopback (measured on two hosts and two guests, 2026-07-28 and 2026-07-31). Occasion: a reader running SheepShaver on Linux patched `install_bridge.py`'s macOS paths himself and reported it, 2026-08-17 ([emaculation t=12754](https://www.emaculation.com/forum/viewtopic.php?t=12754)); assessment in [*AppleBridge on a Linux Host*](https://td5.390er.de/applebridge/applebridge-on-a-linux-host-slirp-only-assessment/).
- **What this entry does not claim:** that Linux works. **Nothing has been executed on a Linux host, and this project has none.** It decides the *shape* of Linux support so the work is not spent on a backend choice that has no second option — the open item is the ledger's, and the machine that will decide whether the seam is right belongs to the reporter.
- **Cost, stated rather than buried:** on Linux there is **no AppleTalk at all**, and the wording matters. On macOS (D-019) the cost is a capability we have and do not *deliver by default* — a user who wants the Chooser and AFP mounts configures `etherhelper` by hand. On Linux that sentence has no second half: `NBPLOOK`, `AFPMOUNT`/`AFPUNMOUNT` and `mac_appletalk_browse` are **not reachable on that platform**, by anyone, in any configuration this project supports. A second limit will be met at the same time and is *not* implied by this entry: the host-side real-mouse layer is `cliclick`/`osascript`/`screencapture`, so until an X11 equivalent exists a Linux host cannot drive menus, Standard File lists or modal dialogs — that is a separate piece of work, and conflating the two would let a missing input layer be excused as a network decision.
- **Revisit if:** an emulator build on Linux offers a bridged backend that needs **neither a kernel module nor a privilege prompt** — then Linux has a second branch and this entry is short a case, exactly as D-001 was when it silently assumed two interfaces. Equally if the slirp guest values above turn out **not** to hold on a Linux host: they are measured on macOS, and the load-bearing leg is that the addressing is emulator-internal. If that leg fails, this decision must be re-derived rather than re-stated.

## D-024 — on Linux the installer ships slirp, and the other backends are hand-configured

- **Date:** 2026-08-18
- **Status:** active
- **Supersedes:** D-023, on the same day. That entry said *"on a Linux host there is one backend, because the other does not exist there"* and one of its two legs was false. It is kept rather than edited, because a decision that was wrong for six hours is evidence about how this project reasons, and because its wording had already been published.
- **Decision:** on a **Linux host** the installer configures **`ether slirp` and nothing else** — the same scoping D-018 applies on macOS, and for the same reason: it is the only backend that installs, starts and reconnects with no privileged step and nobody at the keyboard. Linux is **not** a one-backend platform. `sheep_net`, `tap`/`tun` and `vde` all exist in the Unix build, **AppleTalk is reachable on Linux**, and those paths are supported the way `etherhelper` is supported on macOS: documented, hand-configured, not installed for you. A Linux port must therefore keep the backend a *value it reads and can write*, not a constant it assumes.
- **Evidence:** source, not inference (`kanjitalk755/macemu` at `f06fa0e`, `BasiliskII/src/Unix/ether_unix.cpp`, read 2026-08-18): the Unix build selects `tap*` → ethertap, `tun` → tuntap, `slirp`, `vde` / `vde:<sock>`, and **anything else → sheep_net**; `etherhelper` is compiled in only under `#ifdef ENABLE_MACOSX_ETHERHELPER`. So D-023's first leg holds and is now checked in source rather than assumed: **the macOS helper genuinely does not exist on Linux.** Its second leg does not hold. Only **sheep_net** needs a kernel module — out-of-tree, and rebuilt after every kernel upgrade. **`tun` needs no module**: it runs the `tunconfig` script, which requires `sudo` **NOPASSWD** entries for `ifconfig` and `iptables` and refuses to run without them — a one-time sudoers change, not a per-launch password prompt — and it sets up **IP masquerading**, i.e. a routed path that carries only what Linux itself routes. **`vde` needs neither module nor root** on the guest side. AppleTalk therefore reaches a Linux guest two ways: directly over `sheep_net`, or **routed** through netatalk over ethertap — and this project's LAN already runs netatalk 2.2.2. Survey: [*Does the Linux Build of Basilisk II Support AppleTalk?*](https://td5.390er.de/applebridge/does-the-linux-build-of-basilisk-ii-support-appletalk/).
- **What this corrects, and where it was published:** D-023 read "the Linux bridged path needs a kernel module, which R9 forbids requiring" — true of `sheep_net`, false of `tap`/`tun`/`vde`, and stated as though it covered all of them. R9 still stands and still rules out **requiring** sheep_net; it never ruled out a path that needs no module. The same wrong sentence went into the public assessment [*AppleBridge on a Linux Host*](https://td5.390er.de/applebridge/applebridge-on-a-linux-host-slirp-only-assessment/) and into a drafted forum reply; the article carries a dated correction and the reply was fixed before posting. **The cost sentence was the damaging part**, because it was the quotable one: "on Linux AppleTalk is not reachable by anyone in any supported configuration" is simply untrue. The truthful version is the boring one — *not installed by default, available by hand* — which is what macOS has said all along.
- **Why the decision survives its own evidence:** nothing above makes another backend *installable unattended*. sheep_net wants a module built against the running kernel; tun wants sudoers edited first and gives a routed IP path rather than a bridge; vde wants a switch process and, to reach the physical LAN, a privileged plug. D-018's criterion — an installer whose output cannot start without a human at the keyboard has not finished its job — selects slirp on Linux exactly as it does on macOS. What changes is the *reason*, and reasons are what this file is for.
- **Cost, stated rather than buried:** the default Linux path has no AppleTalk, the same cost D-019 states for macOS and no worse. The new cost is documentary: three hand-configured branches to describe instead of one, on a platform this project cannot test.
- **Revisit if:** `vde` is measured to carry AppleTalk between a guest and a netatalk host **without root** — that would make an unattended AppleTalk install possible on Linux and on no other platform, which is an installer branch rather than a footnote. Equally if `sheep_net` stops building against current kernels (then that branch documents a dead path and should say so), or if a Linux user turns out to want AppleTalk immediately, which is the same falsifier D-018 carried and the one that has now fired twice on the neighbouring question.

## D-025 — screenshot compression lives in the guest, not in the emulator or the host

- **Date:** 2026-08-30
- **Status:** active
- **Decision:** the cost of *seeing* the guest is reduced where the pixels are: the daemon crops to the requested rectangle, packs rows with the Toolbox `PackBits`, and sends an XOR row delta against the frame it retains (`SCREENSHOT2`, daemon 0.8d46, `docs/SCREENSHOT_V2.md`). Neither a VNC/RFB server nor an emulator patch exporting the framebuffer is pursued. A full RFB server in the daemon was assessed and declined; its two useful ideas — an incremental update of a requested rectangle, and a native 8-bit colour-map pixel format — are adopted into the existing verb.
- **Evidence:** measured 2026-08-30 on Basilisk II / System 7.6.1 / `ether slirp`. Before: 4.4 s and 787 KB per look, of which the base64 leg everyone suspected was milliseconds and the host PNG encode 0.31 s; time-to-first-byte on `:9001` equalled the total, i.e. the raw 768 KB pixmap crossing a 68K OT stack at ~200 KB/s was the whole cost. After: 2.7 s / 578 KB for the first full frame on a link (PackBits packs a dithered desktop only 1.33:1), **0.14 s / 2.8 KB** for every following look, 0.45 s / 85 KB for a 400×300 region; the host encode fell to 4 ms with an indexed PNG. A delta-composited frame matched an independent guest crop in 120 000 of 120 000 pixels.
- **Why not the alternatives:** a guest-side RFB server would be a second protocol state machine in cooperative 68K code serving a consumer — an LLM — that wants one picture per step, not a stream, and its input path adds nothing over `KEY`/`CLICK`; reachability would be solved (reverse RFB to a listening viewer, or slirp's `redir tcp:5900::5900`, which the installed BasiliskII binary carries and nobody has used), but nothing else would. A host-side capture of the emulator window (`screencapture -l`, 0.18 s measured) or a Basilisk patch exporting `the_buffer` would be faster still and help exactly one of the three targets: not SheepShaver as shipped, not the SE/30 over RS-422, whose 57 600 baud is where 768 KB hurts most. macOS Screen Sharing already gives a *human* a live view with the real mouse at zero code; that is the VNC this project needs, and it is not the agent's.
- **Cost:** one retained screen in the daemon's partition (768 KB at 1024×768×8), a second wire format to keep in step on both sides (the legacy verb stays for old hosts), and the first look on each link still pays a 2.7 s full frame.
- **Measured after the decision (2026-08-30, same day):** the encoder question was put to the framebuffer itself in THINK C (`docs/SCREENSHOT_V2.md`, *Measured encoders*). PackBits packs the desktop 1.39:1, an Up predictor in front of it 13.6:1 at +21 ms of 68K time; LZSS 8:1 at 1.2 s. enc 3 shipped in 0.8d47 and the first look fell from 2.7 s to 0.45 s. The row scan costs 7.5 ms, so a dirty-rect hook is a no-go. The host-side export was built as a spike and measured at 12–31 ms per frame — the decision stands because that number helps one target of three, not because it is small.
- **Revisit if:** a target appears where guest CPU rather than the link dominates (PackBits + XOR on a real 68030 at 512×342×1 is a few KB and was not the bottleneck; a 32-bit 1024×768 screen on a slow CPU might invert that), or if a consumer wants a *stream* — a human watching the agent work — in which case RFB's framing is the right one and the delta machinery here is its update encoder.

## D-026 — the guest speaks TLS itself: Retro68 + Crypto Ancienne, not a host gateway

- **Date:** 2026-08-30
- **Status:** active
- **Decision:** software that needs modern cryptography on the 68K guest is built on the host with Retro68 (m68k gcc, Multiversal interfaces) against Crypto Ancienne, and deployed over the bridge; the socket layer is the MacTCP driver API, which Open Transport serves through its compatibility layer. The host-side TLS gateway (`examples/webpeek/webpeek_gateway.py`) stays as the route for period browsers such as Navigator 3, which cannot be relinked; it is no longer the route for software this project writes. Delivered on that basis: `httpsget` behind `mac_https_get`, and WebPeek 2 — a reader that resolves names, negotiates TLS 1.3 and verifies the chain on the Macintosh with nothing running on the host.
- **Evidence:** MPW `SC` has no 64-bit integer (`MeinMac:MPW:WebPeek:lltest.c`, 2026-08-28: `ULL` is a lexical error), and the library needs one in 108 places outside its bignum core; rewriting that is not a spike. Retro68 built natively in ~50 min; cryanc compiled for 68K at the first attempt behind two include shims. Measured on Basilisk II / 68030 model / System 7.6.1: TLS 1.3 handshake 0.28 s (X25519, local server), 1.6 s (P-384, public server), 3.2 s through a HelloRetryRequest to P-521, 5.5 s with the certificate chain verified; a 27 KB page fetched and verified in 6.3 s wall clock; a plain-http page in 1.5 s. Two library defects found and submitted upstream on the way: no client-side HelloRetryRequest, and a TLS 1.3 certificate parser that verified nothing (off-by-one on the context byte) — the second found only by a negative test, which is now the standard for any verifier here.
- **Why not the alternatives:** keeping TLS on the host makes the guest a thin client of a Python process that must be running — it fetches nothing on its own, and the SE/30 over RS-422 would be as dependent as the emulator. Porting a smaller library (a minimal TLS 1.3 in C89) is a project in itself and would still need a 64-bit integer that `SC` lacks. Patching Netscape's socket layer is not on any table.
- **Cost:** a second toolchain on the host (2 GB of source, a 50-minute build, its own trap list: no `CONSOLE` library on this guest, `-fno-jump-tables` with gcc 16, `<strings.h>` colliding with the Toolbox header on a case-insensitive disk); code built this way cannot be linked with `SC` objects, so a program is either MPW or Retro68, never both; a 4–6 s handshake on the emulator and an unmeasured multiple of that on real hardware; a 13-root bundle that will age.
- **Revisit if:** real hardware measures handshakes that a person will not wait for (cryanc's own figure is 22 s for TLS 1.2 on a IIci; the SE/30 has not been measured), or if the two upstream patches are declined and a private fork has to be carried, or if a target appears where MacTCP's API is absent and only Open Transport exists — then the socket layer, not the decision, is what moves.

## D-027 — the host address is a real, router-reserved address of the default-route interface, never an alias

- **Date:** 2026-10-26
- **Status:** active
- **Decision:** the address the guest's daemon dials (`APPLEBRIDGE_HOST_IP`, `IP=` in the guest's prefs) is the default-route interface's **own** address, held by a DHCP reservation in the router — on the dev Mac Wi-Fi `en0`, `192.168.3.232`. No script places an alias: `ensure_host_alias.sh` and its root LaunchDaemon (`install_alias_daemon.sh`) are removed, `start_stack.sh` only checks and stops with the addresses it found, and every `bridge_doctor` fix names configuration instead of `ifconfig … alias`. The interface rule itself (the address on the default route, never on the NIC `etherhelper` takes over) is unchanged. The wired NIC keeps its own Manual address (the dock's `en8`, `.154`, also reserved) for the helper; that address is not AppleBridge's.
- **Evidence:** a macOS-forced reboot of the dev Mac on 2026-10-26 (03:41–03:51) took both bridges down in different ways: the 2013 guest's host server crash-looped on `Errno 49` because its alias `.155` was gone (re-added by hand with sudo at 04:16), `.154` came back only because a June alias LaunchDaemon nobody had accounted for re-placed it every 60 s, and the upgrade reset `en8`'s service from Manual to DHCP (`preferences-pre-upgrade-source.plist` vs `preferences.plist`). The same confusion had recurred after earlier reboots (operator). An alias lives in memory; a reserved address survives a reboot by construction.
- **Why not the alternatives:** a LaunchDaemon that re-places aliases at boot automates the fragility instead of removing it (operator: "a workaround") and was in fact already installed. Reserving the listener address for the WIRED NIC instead fails when the helper owns it (2026-09-27: DHCP re-added `.154` after `start_stack.sh` stripped it → duplicate-address error). One address for several guests needs the daemon's port to be configurable (`BRIDGE_PORT` 9000 is compiled in) — deferred, see below.
- **Cost:** one listener address per guest while the port is fixed, so a second simultaneous guest needs a second REAL address of this Mac (the `.155` alias setup for the 2013 guest is retired with this decision); changing the host address means editing the guest's prefs too; the router becomes part of the configuration.
- **Revisit if:** a second guest is to run alongside the first again — then make the daemon's port configurable (one address, a port per guest) rather than adding an address. Measured on the first boot under this decision (2026-10-26 09:18): with `en8` keeping its live Manual `.154` and Wi-Fi carrying only `.232`, the daemon connected from `.244` 19 s after launch, `Echo`, `DISKINFO` (AFP volumes over AppleTalk) and a screenshot worked, and `bridge_doctor` said ok — so the old step that stripped the wired NIC's address is not needed; revisit only if a freeze on CONNECTING returns with that address live.

## D-028 — n guests: one hub, one address, a daemon/control port pair per guest, one emulator per machine

- **Date:** 2026-10-26
- **Status:** active
- **Decision:** AppleBridge serves n guests (target 10 and more) from one hub — the dev Mac — at its one router-reserved address (D-027). Each guest runs on its own machine (**one emulator per machine**, operator rule 2026-10-26) and dials its own daemon port; the hub runs one `host_server.py` process per guest with its own control port, generated from one guest table (`host/guests.conf`; convention `9000+10k` / `9001+10k`). The daemon reads `TCPPORT=` (default 9000) and `NAME=` from its prefs and reports the name in the HELLO reply; an instance refuses a daemon whose name differs from its row's, and accepts a nameless (older) daemon with a warning. `SavePrefs` carries lines it does not understand, so a key survives programs built before it. Design: `docs/MULTI_GUEST.md`.
- **Evidence:** the daemon's port is compiled in (`BRIDGE_PORT 9000`, `mac/include/applebridge.h`), so two guests needed two addresses of the hub — the `.155` alias D-027 retired after a reboot lost it (2026-10-26). One `host_server.py` serves exactly one daemon (about 70 single-link sites in 2 736 lines), and a second instance already worked for the 2013 guest from 2026-10-01 (`APPLEBRIDGE_CTRL_PORT`, `APPLEBRIDGE_REMOTE_GUEST`). `SavePrefs` rebuilds the file from its struct (`mac/src/prefs.c`) and is compiled into four programs (daemon, AppleBridgeConfig, watchdog, installer): a new key would be dropped silently by any older one. A guest at the wrong address or port is served as another guest and reports full health (2026-07-29, the 2013/dev pair).
- **Why not the alternatives:** an address per guest needs aliases (D-027) or a real address per guest; one multiplexing server rebuilds the hardened single-link code and shares one fate across all guests; a host server on each guest machine is impossible over `etherhelper` on a single-NIC machine (D-015), and slirp would cost those guests AppleTalk; identifying guests by source address fails for guests behind NAT on one machine.
- **Cost:** n processes and 3n launchd agents on the hub; a port per guest to keep in the table and in that guest's prefs; the four guest programs must be rebuilt together once; a guest's identity lives in two places (table row and `NAME=`), which is what the refusal checks.
- **Revisit if:** per-process cost becomes visible at the guest count reached, two emulators on one machine become a requirement, or a guest machine with two NICs makes a host server on that machine worth having.

## D-029 — the guest floor is System 7.0 on a 68020 or later; 68000 Macs are out of scope

- **Date:** 2026-11-22
- **Status:** active
- **Decision:** AppleBridge supports Macs with a 68020 or later CPU — and with it Color QuickDraw in ROM — running System 7.0 or later. 68000 Macs (Plus, SE, Classic, PowerBook 100) are not supported: no Color-QuickDraw fallback in the daemon, installer or config app, and no separate 68000 build. Operator decision 2026-11-22, after weighing one runtime-checked binary against separate 68000/68020 kits.
- **Evidence:** System 7.0 and 7.0.1 with MacTCP 2.0.6 pass the ten-check battery and the installer's preflight on a 68030 (Basilisk, `host/tools/s7floor/`, 2026-11-22); the PowerBook Duo 230 and the SE/30 are 68030s. On a 68000 the suite would stop at its first window: the daemon's console and welcome windows (`NewCWindow`, `RGBForeColor`), both screenshot paths (`GetMainDevice`, unguarded in `mac/src/screenshot.c`), the installer's window and the config app call Color QuickDraw, which a 68000 ROM does not have — about two dozen call sites; only the About box checks (`ScreenIsMono`). Nothing here can test a 68000 path: Basilisk II needs a 68020 and a 32-bit-clean ROM, Mini vMac is not installed, and no Plus/SE/Classic ROM is on the hub.
- **Why not the alternatives:** a runtime Color-QuickDraw check in all three programs is cheap to write but would ship a black-and-white path that never ran once; separate 68000/68020 kits also double every build and release and let `mac_update_daemon` put a 68020 daemon on a 68000 Mac — the same kind of silent trap as the memory profile the update used to throw away (2026-11-22).
- **Cost:** the installer crashes on a 68000 Mac instead of refusing it — its own window is Color QuickDraw, so its preflight never appears. The README states the CPU requirement instead.
- **Revisit if:** a real 68000 Mac (or Mini vMac with a ROM from one) becomes available for testing, or someone needs a Plus/SE/Classic on the bridge; the call-site list above is the work.

## D-030 — machine-level debugging lives in the emulator, not in the guest

- **Date:** 2026-11-28
- **Status:** active
- **Decision:** Breaking into, inspecting and backtracing a guest program is done by cxmon compiled into a debug build of Basilisk II (macemu fork, branch `cxmon`, x86_64), driven from the host through `host/mon_session.py` and the MCP tool `mac_debug` — on an APFS clone of the guest disk, never on the image itself. In-guest debuggers (MacsBug, SADE, the THINK C debugger) are not part of the agent's toolchain. Setup and limits: `docs/MAC_DEBUG.md`.
- **Evidence:** System 7 schedules cooperatively, and MacsBug stops the whole machine — the AppleBridge daemon is a background application, so the agent's only channel goes silent at the moment it is needed; SADE and the THINK C debugger are window-driven. Measured 2026-11-28 on System 7.6.1: a SIGINT stops the emulated CPU (Ticks frozen over 3 s), `x` resumes it; a break point on `_WaitNextEvent`'s dispatch-table entry stops with the caller's registers; a wild write is caught in the monitor (with `ignoresegv false`) instead of killing the process. On a real case — WurzelRegler, which crashed the emulator twice on 2026-10-04 with its cause unknown — a fresh agent with the source and the frozen machine found the faulting line (`sqrt` without `<math.h>`: the library stores its result through a hidden pointer the call never pushed) in about 90 s of tool time; `where` later gave the same routine and jump-table slot (`$0C3A(A5)`, +$46) in one call. Measurements: <https://td5.390er.de/applebridge/debugging-classic-mac-software-from-outside-the-guest-cxmon/>.
- **Why not the alternatives:** QEMU's `q800` machine has a real gdb stub and source-level debugging with Retro68's ELF symbols, but it is a different emulator — the bridge's networking, guest table and boot handling would all have to be re-established for it, and code-resource load addresses still have to be resolved at run time; cxmon is in the emulator AppleBridge already runs. Debugging the live guest image instead of a clone was rejected because ending a session means killing the emulator (it ignores SIGTERM).
- **Cost:** x86_64 hosts only (the arm64 CPU core has no break-point hooks); a separately built emulator with a fork branch to keep current; no names without MacsBug symbols (the pipeline's THINK C builds have none — `where` falls back to routine start, offset and jump-table slot); bridge mode on an `etherhelper` guest needs a setuid helper link that every Xcode build removes, and a few seconds of host keystrokes for the AppleShare login.
- **Revisit if:** the arm64 core gains break-point hooks or the hosts move to Apple Silicon (then port the hooks, or reconsider QEMU); a real case needs source-level stepping that addresses and backtraces cannot give; or the cxmon branch drifts too far from upstream to rebuild.

## D-031 — lessons ("show me how …") are an extension on top of the bridge, not part of it

- **Date:** 2026-12-01
- **Status:** active
- **Decision:** A lesson mode — step scripts, a lesson runner, screenshot annotation, narration audio, live on-screen arrows — lives in its own project (`~/Documents/Dev/Mac68k_Lessons`, private GitHub repo `LoetLuemmel/Mac68k_Lessons`; named `AppleBridge-Lessons` until 2026-12-03) that drives the guest only through AppleBridge's MCP tools, like any other client. Lesson content (text, images, audio, clips) is published on the CMS, not kept in this repo. What goes back into AppleBridge: guest-side tooling any guest app can use (`host/tools/pict_encode.py`, next to `gif_to_rez.py`) and every defect a lesson exposes in driving the guest, recorded in `docs/OPERATING_NOTES.md` or fixed here.
- **Evidence:** Lesson 1 (2026-12-01, THINK C splash screen, <https://pit.390er.de/macintosh-c-programming-best-practise/think-c-start-logo-splash-screen/>) needed nothing from the daemon or the host server — only existing tools (`guest_input.py`, `fb_export.py`, `mac_put_file`, `launch_app`) plus two new host scripts. Of the two, the PICT encoder is generic guest artwork tooling; the annotator is presentation. The lesson did surface three driving defects (below in the operating notes), which belong to the bridge.
- **Why not the alternatives:** inside this repo the lesson layer would grow (script format, runner, audio, an overlay app) without making the bridge any more dependable — the north star in `CLAUDE.md` — and the repo's own subtraction pass exists because addition is cheap here. Keeping lessons in the repo would also put CC BY-SA artwork beside the code. Running lessons from outside through the MCP tools doubles as an acceptance test: what a lesson cannot drive is a bridge defect.
- **Cost:** two repos to keep in step; a lesson that needs a new guest capability waits for an AppleBridge change and release.
- **Revisit if:** the lesson project needs a daemon verb or host hook that would exist only for it (then decide whether that capability is a bridge feature after all), or lessons become the main way the bridge is used and tested.

## D-032 — a program without a dictionary is reached through what it already has; its binary is not patched

- **Date:** 2026-12-10
- **Status:** active
- **Decision:** Phase 8 of the aete plan ("legacy application retrofitting") is built as far as it needs no change to a foreign program: `mac_app_analyze` reads SIZE (does it receive Apple Events at all), MacApp's `aedt` (events handled without a dictionary) and MENU/MBAR (every command a user can choose), and with `probe=true` asks the running program which events it handles though it declares none; `mac_menu_front` chooses a menu command **by name** — by its Command key when it has one, by Route B otherwise. A new command for every program is a generated Scripting Addition (`mac_osax_build`, phase 7); a program whose source we have is retrofitted at the source (Mac68k_Lessons lesson 9). **Not built: binary patches** — `CODE` patched, or a handler injected into another program's dispatch table — the article's third stage for programs without source. **Amended 2026-12-10 by D-036:** binary patches are allowed for any program, only ever on a copy (the menu and Scripting Addition routes above stay the first choice for driving a program; a patch is for changing what it does).
- **Evidence:** dev2019, 2026-12-10: 2,159 of 2,514 applications carry no `aete`. SimpleText: SIZE high-level-event aware, a control event −1708, all seven probe events −1708 — the four required events and nothing more; its 42 menu commands resolved from compressed MENUs (Unicorn), and File → New, Style → Bold and File → Close chosen by name changed the window list as expected. ResEdit 2.1.1: SIZE says aware, yet no event answered, not even the control (−1712) — its Open dialog is modal; 289 menu commands, three menus named 'Color'/'Size'. Note Pad handled `odoc` (−1701) and then quit. So what a closed program does is reachable through its menus in every case measured; nothing measured needed a patch.
- **Why not the alternatives:** a binary patch is per version of per program, needs the program disassembled first (`mac_debug`), changes a copyrighted binary, and a wrong patch crashes the guest (a generated program's wild write has, [[basilisk-crash-by-generated-program]]). It would buy events where the menus already reach the same command. A probe of unsafe events (open, quit, save, print, create, delete) would find more handlers at the price of acting on the user's documents: Note Pad's quit after one `odoc` is the measurement.
- **Cost:** a menu command is not an Apple Event: it returns no result, goes to whatever is in front (the tool refuses another front program), may open a dialog that only the real mouse dismisses, and without a Command key needs Route B (the `ABMenuInit` boot extension; not installed on dev2019). Menus filled at run time (Font, Window) are not in the file.
- **Revisit if:** a program is needed whose function is reachable neither by an event nor through a menu or dialog the tools can drive; or a menu path proves unreliable where a result value is essential. Try first a Scripting Addition that drives that program's menus (an event → menu bridge, D-032 extended), then a patch. Since D-036 a patch needs no further decision, only the rules there.

## D-033 — one generic dispatcher; a tool per program only when asked for

- **Date:** 2026-12-10
- **Status:** active
- **Decision:** An application's Apple Events are reached through **one** generic tool, `mac_ae_call(program, event, args)`, which resolves names against the program's dictionary (cached `aete`, or a live Get AETE). Tools per program — the article's "dynamic MCP generator", `filemaker_find_records()` — exist only when someone asks for them with `mac_app_enable`, and are generated from the same specification `mac_ae_call` uses. Discovery stays generic too: `mac_app_catalog`, `mac_aete_query` (including the cross-program concept/path/handoffs graph) and `mac_app_analyze` for programs without a dictionary.
- **Evidence:** dev2019, 2026-12-10: 530 files carry an `aete` (352 of them applications), with 5,870 events between them; one generated tool per event would put thousands of entries into every session's tool list, which the MCP client caches until a restart. The phase 5–6 live checks (FileMaker count → 4, `whose` → 2 titles, the object path to "Spaghetti Bolognese", the FileMaker → Finder comment hand-off) ran entirely through `mac_ae_call` with no program enabled. The Finder's own events came from a live Get AETE, which a static generator would not have seen.
- **Why not the alternatives:** generating everything makes the tool list the bottleneck (and every newly installed program a server restart); generating nothing would lose the one thing a per-program tool gives — a typed schema the client shows — for the program someone works with every day. Opt-in keeps both.
- **Cost:** with the generic tool the agent spells event and argument names itself; an ambiguous or unknown name is refused with candidates instead of being guessed (an exact tool name is the only third match: "script" had silently resolved to "do script").
- **Revisit if:** sessions keep enabling the same few programs (then enable them by default per guest), or the client gains lazy tool lists that make thousands of entries free.

## D-034 — the aete parser stays Python on the host; no Rust

- **Date:** 2026-12-10
- **Status:** active
- **Decision:** The article's phase 2 ("Rust AETE parser") is not built. `host/aete.py` parses `aete`/`aeut`, the registry, graph, OSAX generator and analyzer are Python, stdlib only (D-007), with the one optional dependency the decompressor already needs (Unicorn, for type-9 compressed resources).
- **Evidence:** parsing is not where the time goes: the catalog of dev2019 (3,176 files, 352 dictionaries) is bounded by reading resource forks over the bridge in ranges, not by the parser; a dictionary parses in milliseconds. The parser has run since the first aete reader (PR #107, 2026-07-27) and through phases 1–8 of the aete plan (the last merged 2026-12-10) with no measured parser cost worth a second language.
- **Why not the alternatives:** Rust would add a toolchain to every host install (D-018's installer is stdlib Python), a build step to CI, and a second language for one module whose bugs so far were format questions (flag counts, compressed aetes, inherited elements), not speed or memory.
- **Cost:** none measured. A parser crash is a Python exception, caught and reported per file (`parsed: false`).
- **Revisit if:** parsing shows up in a profile of a catalog or query (more than a tenth of the time), or a consumer outside this repo needs the parser as a library in a language other than Python.

## D-035 — the 68k layer records; it never stops the machine

- **Date:** 2026-12-10
- **Status:** active
- **Decision:** The assembler layer of the legacy-engineering proof of concept (`docs/LEGACY_POC.md`) is a **passive recorder** inside the guest: a boot extension (ABCore) that keeps a bounded ring of chosen trap calls and, on a CPU exception, saves registers, the exception frame and the code around the PC before passing the exception on to the system's own handler. It never halts the CPU, never waits for a host, and ships disarmed. Halting debugging stays where D-030 put it: cxmon in a debug emulator, which is also the reference the recorder is checked against.
- **Evidence:** D-030 (MacsBug, SADE and THINK C's debugger stop the daemon with the machine); the daemon rule "nothing may hold the daemon deaf"; real hardware (the SE/30) has no cxmon and no clone to fall back to (D-014). The WurzelRegler fault (D-030) was found by a halting debugger only because it ran in an emulator.
- **Why not the alternatives:** a breakpoint engine in the guest stops the daemon that would report the stop; a MacsBug dcmd needs a human at the keyboard; QEMU's gdb stub (D-030) does not run on the real machines the demonstrator is about.
- **Cost:** the recorder sees what it was armed for and what the fault left behind, not a live session: no stepping, no inspecting a variable at a chosen moment. A fault that takes the whole system down before the daemon reads the record loses it (D-035's falsifier below).
- **Revisit if:** a fault cannot be located from trace plus crash record alone (then log-only tracepoints: a trap word swapped for a recording TRAP that resumes); or a crash takes the daemon with it in more than one of five runs (then a record area that survives a warm restart).

## D-036 — any program's binary may be patched, only ever on a copy (amends D-032)

- **Date:** 2026-12-10
- **Status:** active
- **Decision:** The assembler layer of the legacy proof of concept (`docs/LEGACY_POC.md`) may patch the bytes of **any** program — ours or not — under three rules: the patch is applied to a **copy**, the original file is never written; every patch is **recorded** in `mac/legacy_poc/manifest.json` (the original's SHA-256, the patch itself, the result's SHA-256, guest and date); and a patch runs on an **emulator** guest first, on real hardware only after it has worked there. The manifest records what was done; it does not decide what may be done. LostSqrt and FaultLab, built here with their sources kept outside the repository, stay the demonstration fixtures.
- **Evidence:** the point of the assembler layer is to work on a program's bytes (planning article "Was wäre das Mehr", applebridge/product-planning, 2026-12-08: a fault located and fixed in a program without source); Pit, 2026-12-10, correcting the earlier answer: "all programs, not only our own builds". D-032's risks are bounded by the rules above: a copy leaves the installed program intact, the manifest makes every change traceable and reversible, and the emulator absorbs a wrong patch — LostSqrt's wild write killed only the emulator process on mbp2013 (2026-12-10), and hang_watch had the guest back 40 s after its relaunch began.
- **Why not the alternatives:** patching only our own builds (the first wording of this decision) proves the method on faults we chose and stops where legacy engineering starts; patching in place would make a wrong patch destroy the only copy of a program that may not be obtainable again.
- **Cost:** a patch is per version of a program and is void for any other version (the manifest's original hash says which); a wrong patch can crash the guest; patched third-party programs are changed copyrighted binaries — they stay on the guests and in the manifest as records, and are not redistributed.
- **Revisit if:** a patched copy damages anything beyond its own run (another file, a volume, a guest that hang_watch cannot recover); or the manifest stops being kept for a patch that was made — then the tool must refuse to write without a manifest entry.

## D-037 — the host disassembles 68k code itself, in Python

- **Date:** 2026-12-10
- **Status:** active
- **Decision:** The host gets a table-driven 68000/68020/68030 disassembler (`host/m68k_disasm.py`), stdlib only, naming A-line traps from `host/mon_traps.json`. capstone is used only as an optional oracle in tests, skipped when absent; cxmon's `d68` output on the fixtures is the golden reference.
- **Evidence:** the crash report and the binary demonstrator need disassembly of code read from a guest that has no cxmon (the SE/30); host tools are stdlib Python (D-007, D-034). An earlier spike crashed the guest on hand-computed PC-relative displacements that an independent disassembler (capstone) then caught (`kCPTemplate` in `mac/src/main.c`).
- **Why not the alternatives:** capstone as a hard dependency adds a compiled package to every host install (D-018); cxmon's disassembler exists only inside the debug emulator.
- **Cost:** a disassembler of our own can be wrong where nobody looks; the golden tests cover what the fixtures and the daemon contain, not every instruction.
- **Revisit if:** golden mismatches exceed one in 200 instructions, or the 020/030 coverage costs more to maintain than an optional capstone dependency.

## D-038 — other programs' Apple Events are observed by patching the AE Manager's shared dispatcher in place

- **Date:** 2026-12-10
- **Status:** active
- **Decision:** To record the Apple Event calls of every program (installed handlers, events received, events created and sent), the daemon writes `JMP <ABCore's Pack8 stub>; NOP` over the first 8 bytes of the Apple Event Manager's dispatcher in the system heap while ABCore's bit 5 is armed. It does so only when those bytes are exactly `cmpi.b #lim,d0; bcc.w out`; a trampoline in ABCore executes the two displaced instructions and continues. Clearing the bit, `CORE:DISARM` and ABCore's shutdown procedure restore the 8 bytes. Chosen by Pit on 2026-12-10 over reading the AE Manager's handler tables (passive, but needs its internals reverse-engineered and shows no received or sent events) and over leaving Apple Events out of P5.
- **Evidence:** P3 (2026-12-10, mbp2013): the AE Manager replaces Pack8 after the INITs and never chains back, and a trap patch made by a running program is private to that program, so neither a boot-time nor a later trap-table patch sees another program's calls. The dispatcher's code is one copy for all processes and sits at an absolute address in the trap table, so it cannot move. Measured on mbp2013 with daemon 0.8d82: ToolServer receiving the daemon's `misc/dosc`; SimpleText's four required handlers and nothing more (D-032's probe result, without a probe event); Note Pad's 13 undeclared Core Suite handlers, which D-032's safe probe could not find; Script Editor's `****/****` wildcard. Three warm restarts with the hook armed were clean.
- **Why not the alternatives:** see the decision. A head patch in the trap table (P3's mechanism) does not reach another process; the handler tables show no traffic.
- **Cost:** the patch is specific to an AE Manager whose dispatcher begins with that prologue (System 7.6.1 here; other versions are refused, not guessed at). The system's own code is modified while armed, and a fault in the stub would take every program's Apple Events down with it. Observing finds handlers installed while it watches: a program that installs a handler late, on first use, shows it only if that use happens during the observation.
- **Revisit if:** the prologue check refuses on a System version the demonstrators need (the SE/30's 7.5, Mac OS 8/9). Then read the prologue per version, or fall back to the handler tables. Also revisit if an armed hook is implicated in a guest failure that disarming would have avoided.

## D-039 — a wish reaches Visual Architect as a layout spec, and handler code lives only in the user class

- **Date:** 2026-12-12
- **Status:** active
- **Decision:** In the VA route of the wish pipeline (`docs/VA_WISH.md`) the author writes a JSON layout spec (one window, panes of five kinds, alignments, member declarations, handler bodies, a behavioural test), validated by `mac/legacy_poc/va_abrg/va_spec.py` before anything reaches the guest. VA builds the layout from it by Apple Events and generates the TCL code. The pipeline writes only the user files (`CMain.cp`, `CMain.h`): each control with a handler gets a command number from 2001 that the user class sets as its click command and dispatches in its own `DoCommand`, and handler code names panes by spec id through one `#define` per pane. VA's Commands dialog and its Identifier dialog are not used.
- **Evidence:** VA rewrites the `x_` files on every Generate All and leaves the user files alone (SayHello's `CMain.cp` kept its hand-written `DoCmdSayHello` and animation code through every regeneration on mbp2013, 2026-12-11); VA's commands start at 512 (`x_CMain.cp`: `#define cmdSayHello 512`); the Commands dialog (350) has no Apple Event path, and renaming a pane (331) needs the Identifier dialog typed one character at a time and an OK click (`mac/legacy_poc/va_abrg/README.md`). Mission 2's slot route fails mostly in the window paradigm (memory qd-paradigm-capacity-hypothesis; Mission 2 ledger), which is the part VA generates.
- **Why not the alternatives:** writing the commands into VA's table would need a modal editor driven by mouse and keyboard on every run; renaming panes in VA costs a dialog per pane; letting the author write whole TCL files gives back exactly the part the route exists to take away.
- **Cost:** the route covers one window and five pane kinds; menus, popups, pictures and lists need resources the spec cannot describe yet. Handler code must use TCL calls (`SetTextString`, `IsChecked`), a dialect the slot route's models were never shown.
- **Revisit if:** V4's measurement shows no gain over the slot route on the same wishes, or the handler dialect (TCL calls) turns out to be where authors fail most; then the spec, not the generator, is the thing to change.

## D-040 — historic programs become services as contracts behind adapters, run asynchronously, one queue per guest

- **Date:** 2026-12-16
- **Status:** active
- **Decision:** A service of the AppleBridge Service Gateway (a proof of concept in `mac/legacy_poc/service_gateway/`, README there) is a functional contract — `document.convert` (legacy document → RTF/Word), `vector.render`, `postscript.render` (scene or EPS → PNG/PDF/JPEG/TIFF) — and an adapter is the only code that knows which program carries it and by which Apple Events. Jobs are asynchronous (`202` + job id, then status and result by GET, an optional callback), stored as files so a restart resumes them, and run by one worker per guest. The gateway listens on localhost unless a token is set. It is an application on the bridge, not part of it: it adds no MCP tool, and agents reach it over the same REST interface as any client.
- **Evidence:** on odroid-c2 (68030, no FPU, 2026-12-16) a MacWrite II and a Word document of 1993 became RTF in 27–31 s (open 11–15 s, convert 10–11 s), a scene became a 800×480 PNG in 31 s, and three jobs submitted at once ran one after the other without touching each other. The adapters had to absorb what the contract must not show: ClarisWorks ignores an unknown translator name and silently saves with the last one used (RTF asked, FrameMaker MIF delivered), and `as` "TEXT" lets it choose; macps2pdf writes its file and then waits at `GS>` without answering unless the command line ends with `-c quit`, and refuses every further event as "busy" until it is quit. A second family on a second guest followed the same day: Microsoft's FoxPro 2.5 order sample of 1992 as `orders.query`/`orders.place` on dev2019 (Do Script plus an answer file, FoxPro being an application with no other vocabulary) — queries and bookings in 0.3–0.6 s, three concurrent orders serialised by the guest's queue while odroid-c2 converted beside them, and an order posted over REST visible at once in the sample's own invoice screen on the same DBF files. That the contracts carry a business application with writes, not only converters, is the point of the design; resources such as `/v1/orders/invoices/{ino}` are jobs the gateway waits for (`Prefer: wait`), not a second, synchronous path.
- **Why not the alternatives:** a synchronous REST call would hold an HTTP request for half a minute per job and give no answer at all when the guest is busy with another; a tool per service (or per program) is what D-033 rejected; letting the MCP server run jobs itself would put two executors and two job stores on one guest, which serialises one command per daemon anyway; and a `mac_service` MCP tool in the bridge (built, then left out, 2026-12-16, Pit) would grow the bridge's core surface for a demonstrator whose programs sit at one guest's paths.
- **Cost:** a job's result is checked by its first bytes, not by its content — a translator that writes the right format badly is not noticed. One guest is one lane: throughput is one job at a time, at 68030 speed. A program that opens a dialog blocks its adapter until the dialog is cancelled (the adapter sends Escape; a dialog that needs more than Cancel fails the job).
- **Revisit if:** a service proves itself beyond the demonstration (then one generic `mac_service` tool, a client of this REST interface, D-033); a service needs a program that answers no Apple Events (then the adapter has to drive the GUI, and the contract's timing promises change), or jobs are submitted faster than one guest can work them off (then a second guest per service, which the guest field per job already allows).
