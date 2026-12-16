# Operating Notes — what to verify before believing the bridge

**This file is the owner of the operating notes (D-020).** What an agent must
*check* before trusting a result, as opposed to what it must *know* to work —
that is `CLAUDE.md`. Decisions are `DECISIONS.md`; status of work is the ledger.

Read it when a command reports success and nothing happened.

It is **appended to, not rewritten**: an entry that is overtaken gets a dated
correction underneath it, never a silent edit, because the wrong belief is
usually more instructive than the right one. Add what cost you a session. Once a
correction has fully replaced an entry, the dead entry moves to
[`archive/OPERATING_NOTES_superseded.md`](archive/OPERATING_NOTES_superseded.md)
— kept readable, out of the way of a `grep` run mid-failure.

## The shape almost every entry below has

Written down 2026-08-05 by the parallel session, after the same pattern turned up
five times in one day, each time in different clothes:

| Layer | It said | It meant |
|---|---|---|
| `notes.py` | "0 notes in the channel" | the ssh key was missing |
| ToolServer AE | `STATUS:0` | `KAHL/MAKE` built nothing |
| the wire | success | a `π` had become a `?` in transit |
| `points_valid` | `true` | only an upper bound was ever checked |
| `SendGenericAE` | `STATUS:0` | the target had refused, in `keyErrorNumber` |

Five layers, five authors, one sentence structure: **"nothing happened" instead
of "I could not."** A layer that turns an error into an empty result is more
dangerous than one that passes it on, because an empty result is a legitimate
answer to a legitimate question.

**And the second half, which is the harder one.** In every one of those cases the
answer was already in hand. `menuHeight` sat at `MENU_REC` offset 6 while a grid
model was being computed from scratch. Who owns the guest's menu bar sat in the
last column of `PROCLIST`, in every single call made that day. Whether an event
had been refused sat in `keyErrorNumber`, in the reply the daemon was holding.
None of those had to be *obtained*. They had to be **read**.

So there are two rules, and only the first one is a matter of code:

1. *Build rule.* A layer that translates a failure into an empty result must be
   fixed at the layer. This is what tests and error paths are for.
2. *Search rule.* Before building a way to observe something, ask what already
   reads it. No amount of code helps here — it is a habit, and both sessions
   broke it in both directions on the same day.

What is most uncomfortable about the five: **not one was found by thinking.**
Each surfaced through a measurement that wanted something else — a probe that
returned a different signal than predicted, a new guard that refused a caller, a
question from the operator. That is an argument for measuring more than you need,
and against the hope that care alone keeps this class of defect away.

Entries up to 2026-08-03 were written on the WorkMode page at
`pit.390er.de/applebridge/workmode/agent-operating-notes-verification-and-traps/`
and moved here verbatim; that page keeps them as a dated snapshot and is no
longer appended to.

---

The other WorkMode entries describe how the collaboration is *organised* — the
artefact as evidence, the process organs kept without a tracker, the
collaborator that starts every session without memory. This one is the
operational counterpart: what an agent must actually check before believing the
bridge.

Several sessions drive this bridge, each with its own context and none able to
see what the others learned. The same traps therefore get rediscovered, and the
expensive ones are not the errors — they are the operations that **report
success and do nothing**. Each entry below states a claim, the evidence for it,
and the practice that follows. This page is meant to be appended to, not
rewritten.

## Two line endings inside a single response

The framing of a control-port reply and the payload it carries **do not use the
same line terminator**. A `LISTDIR` response, dumped byte for byte on
2026-08-02:

```
00000000: 5354 4154 5553 3a30 0d53 5444 4f55 543a  STATUS:0.STDOUT:
00000010: 3333 350d 466f 7274 4170 6f63 0941 5050  335.FortApoc.APP
00000030: 3432 3231 3732 380a 466f 7274 4170 6f63  4221728.FortApoc
```

The protocol fields (`STATUS:`, `STDOUT:`) are separated by **CR (0x0D)**. The
listing rows are separated by **LF (0x0A)**. Fields within a row are tabs.

The cause is a property of the compiler, not a defect in the daemon: **classic-
Mac C maps `'\n'` to CR (0x0D) and `'\r'` to LF (0x0A)** — the opposite of every
host-side convention. The daemon's source reads `line[p++] = '\r';` and the
comment directly above it documents the format as
`name<TAB>type<TAB>creator<TAB>dataSize<TAB>modSecs<CR>`. Source, comment and
wire therefore contradict one another, and only the wire is authoritative.

**Practice:** read the payload **by its declared length**, never up to a
terminator, and split rows on *either* CR or LF. A parser that assumes one of
the two works against half the verbs and fails against the other half — and it
fails as an *empty directory* rather than as a parse error, which is why the
same trap can be rediscovered three times within one session.

## Silent success is the default failure mode

A verb with no host-side route is not rejected. It falls through to ToolServer,
which does not recognise it either, and the caller receives `STATUS:0` with an
empty body — indistinguishable from a command that worked. Two probes,
2026-08-02:

```
printf 'HELP\n\n' | nc localhost 9001   ->  MPW Help Summaries -- Copyright Apple Computer 1986-2002
printf 'CAPS\n\n' | nc localhost 9001   ->  STATUS:0 STDOUT:0 STDERR:0
```

`HELP` returns **MPW's** help text, because MPW happens to have a command by
that name. `CAPS` returns success and nothing at all. There is no verb registry
to consult and no way for a client to ask whether a verb exists: the 36 verbs
live as an `elif` chain in the host server and as string comparisons in the
daemon.

**Practice:** never treat `STATUS:0` as evidence. Confirm by the artefact the
command was supposed to produce. When a new verb "works but does nothing",
inspect the host dispatch first and read the daemon's verbose log, where
`initAE / found=TS / send=0` identifies the fall-through.

## An empty reply from a silent tool is success, not absence

The previous entry says an empty reply is suspicious. This one is its
counterpart, and confusing the two costs a session in the opposite direction:
**most MPW tools print nothing when they succeed.** `Asm`, `SC`, `Link`, `Rez`
and `SetFile` are all silent on success, so ToolServer's reply carries no output
descriptor and the daemon logs:

```
> SC … / Link … / Rez … / SetFile …
initAE=0
found=TS psn=8195     <- ToolServer WAS found
send=0                <- the Apple Event went out cleanly
getDesc=-1701         <- reply carries no result descriptor
len=0
```

`-1701` (`errAEDescNotFound`) here means "the tool printed nothing", not "no
ToolServer". A session reading that trace concluded ToolServer had died, and
began diagnosing a process that had been running the whole time.

**The distinguishing signal is `found=`.** An absent ToolServer logs
`found=NONE`, and when neither it nor MPW Shell is up the daemon says
`initAE=0 found=NONE 0 no-ToolServer/MPW`. `found=TS` means the command was
delivered.

**The counter-proof takes one command.** Through the same process number that
produced every `-1701` above:

```
Echo TS-MARKER-9   ->  found=TS psn=8195, getDesc=0, rsize=12, "TS-MARKER-9"
```

Same ToolServer, same code path, a tool that prints. Prefer a marked `Echo` as
the liveness question over a single status field — a status probe can race with
a process that is still starting, an `Echo` cannot.

**The consequence for verification is the uncomfortable part.** "Compiled, no
diagnostics" is *not* evidence of a clean compile: silence looks identical
whether the compiler ran perfectly or never ran at all. Two things recover the
evidence, and both are needed.

First, capture the diagnostics explicitly with the `≥` operator, which survives
the bridge intact — verified 2026-08-02:

```
SC :src:nosuch.c -o :obj:nosuch.o ≥ :probe.err   ->  reply: "(no output)", as always
Catenate :probe.err                              ->  Command line error: unable to
                                                     open input file ':src:nosuch.c'
```

Never `2>&1`; it crashes the shell.

Second, check the artefact, as the next entry describes. Silence plus a correct
creator code and a plausible size is evidence. Silence alone is not.

## Verify a build by the artefact, never by the status

Three separate signals lie here, and each has cost a session:

- **A long command may time out and still complete.** `Link` can return `-1712`
  (Apple Event timeout) with the executable correctly written. The status says
  nothing; the file does.
- **A data fork of zero bytes is normal for a 68K application.** The code lives
  in `CODE` resources in the resource fork. Treating an empty data fork as a
  failed link is a misdiagnosis that survived months.
- **The creator code is the honest tell.** A link that did not complete leaves
  `????` where the project's creator should be. Checking type, creator and a
  plausible size distinguishes a real build from a truncated one in a single
  listing.

**Practice:** after any link, list the output and compare creator, type and size
against a known-good build of the same program. For a resource-level check,
`DeRez -only 'CODE'` on a working binary gives the baseline.

## A recipe you intend to mirror must first exist as a recipe

"I will stop guessing and mirror the proven recipe" is the right instinct, and
it fails when the proven thing was never a recipe. A session building a new
`'DPAT'` code resource went looking for how the working `'MSPT'` menu patch is
linked. There is no such command anywhere in the tree, because the shipping INIT
does not link it — it carries the bytes:

```
* ---- embedded 'MSPT' 128 patch, byte-exact from mspatch.a (DeRez) ----
PatchData
        DC.W    $601A,$4D53,$0000,$0001,…
```

The patch was built once, read back with `DeRez`, and pasted into the INIT's
assembly as thirty-seven `DC.W` literals. Searching the repository for
`Link -rt MSPT=` returns nothing.

**A correction, left visible because the mistake is the better lesson.** This
entry first said "and no amount of further searching will change that". That
was wrong. The recipe did exist — `Asm mspatch.a` → `Link -rt MSPT=128 -o
ABMenuPatch`, with the block layout beside it — recorded in an agent's project
memory, a channel outside the repository that a `grep` over the tree does not
reach. So the rule is not "establish that it does not exist" but the sharper
one: **before concluding something was never written down, establish which
channels your search cannot see.** Here they were the memory directory and this
article corpus; neither is in the tree.

**Practice:** when a recipe cannot be found, establish whether it exists before
concluding you are looking in the wrong place. `grep` for the *product* — the
resource type, the output name — not only for the command you expect.

The same search does, however, turn up the real analogues. Every code resource
in this tree that contains **C** is linked in one shape:

```
Link -rt INIT=0   -m ABInitMain -ra =resSysHeap,resLocked :obj:<x>.c.o "{Libraries}Interface.o" -o <out>
Link -rt cdev=-4064 -m CDEVMAIN                           :obj:<x>.c.o "{Libraries}Interface.o" -o <out> ≥ lk.err
```

Three things are load-bearing there.

**`"{Libraries}Interface.o"` is not optional** for a code resource that calls the
Toolbox — `CountDITL`, `GetDialogItem`, `GetControlTitle` and their neighbours
resolve from it. A pure-assembly patch needs no library, which is exactly why
the `'MSPT'` source is a poor template for a C-backed one: it has no `IMPORT` at
all and keeps every byte of its data inline, because it has to survive being
`BlockMove`d into the system heap as one position-independent blob.

**`-m <entry>` rather than `-sn Main=<name>`.** `-sn` appears in this tree only
for the journaling `DRVR`, where the resource *name* carries meaning because a
driver is opened by name. For a multi-function code resource the entry point
must sit at offset 0, and `-m` is what puts it there.

**The trailing `≥ lk.err` in the cdev recipe is part of the recipe.** Without it
a link that resolves nothing still answers `status 0` and prints nothing, and
"links cleanly, no undefined symbols" becomes a conclusion drawn from silence —
the failure the earlier entries describe, arrived at from the other direction.
One `≥ lk.err` plus `Catenate` names the missing symbol in a single step, in
place of several rounds of swapping linker flags in the dark.

**A closing note on that same investigation**, because a wrong explanation is
worse than none: the missing output file was blamed on a truncated directory
listing, on the theory that a lowercase name sorts past the uppercase ones and
falls off the end. Neither half holds. `ListDirVerb` enumerates until
`PBGetCatInfo` fails and applies no cap of any kind, and HFS orders entries
**case-insensitively** — a real listing interleaves `bigtest.txt`, `bin`,
`c.err`, `data` and `fort.r` among the capitalised names. When an entry is
missing from a listing, the file is missing. That was, in the end, the true
finding: the linker had produced nothing at all.

## A file without a type is not a file, and the redirect that hid it

A session spent a long sitting on a code resource that would not build. `Asm`,
`SC` and `Link` all answered `status 0` and printed nothing; no object files and
no output resource ever appeared. It concluded, in order, that the linker flags
were wrong, that the proven recipe had to be mirrored, that `Link` was broken,
and finally that its own stderr capture was destroyed in transit. All four were
wrong, and the actual causes took two commands to find.

**The first cause is one field in the catalogue.** A directory listing of the
source folder:

```
dlgpatch.a   type: \0\0\0\0   creator: \0\0\0\0    2502 B
dlgwalk.c    type: TEXT       creator: R*ch        3758 B
```

`dlgpatch.a` has **no file type at all**, and MPW's tools open only `TEXT`.
Running the same `Asm` with its diagnostics captured says so plainly:

```
### Cannot open ":src:dlgpatch.a"
# Not a text file (OS Error -31001)
Asm - Execution terminated!
```

The assembler never opened the file. With no object there was nothing to link,
which is why every step downstream also produced nothing while reporting
success. The type was lost by `Duplicate` from the shared `Unix:` volume — which
carried `dlgwalk.c` across as `TEXT` and `dlgpatch.a` as four NUL bytes, so the
transfer cannot be trusted to be uniform even within one batch.

**Practice:** `SetFile -t TEXT -c 'MPS '` after any `Duplicate` out of `Unix:`,
and when a tool "does nothing", read the *type* column of a listing before
suspecting the tool. `-31001` is the error to recognise.

**The second cause was an ordinary compile error** — also never seen:

```
File ":src:dlgwalk.c"; line 64 #Error: 'port' is not a member of struct 'GrafPort'
        gr = dlg->port.portRect;
```

A `DialogPtr` *is* a `GrafPtr` in this world; `->port.portRect` belongs to a
`DialogPeek`. Two defects, two lines, both stated by the tools on the first
attempt.

**Why neither was visible is the part worth keeping.** The session had concluded
its `≥` capture was broken in transit, and stopped using it. It is not broken.
Measured the same day, both routes:

```
mpw_execute:        SC :src:kaputt99.c … ≥ :chk99.err   -> chk99.err holds the error
raw control port:   printf '… ≥ :chk98.err\n\n' | nc localhost 9001
                    (the ≥ travelling as UTF-8 e2 89 a5) -> chk98.err holds the error
```

What actually fails is putting the redirect and the read on **one command
line**. `SC … ≥ f.err ; Catenate f.err` comes back empty; issued as two separate
commands, the content is there. That is a one-line habit producing a conclusion
about the transport layer — and from there, a plan to rewrite a working design
in hand-written assembly to avoid a linker that was never at fault.

**Practice:** redirect and read in **separate** calls, always. And before
concluding that a layer is broken, test that layer directly with a case whose
answer you already know.

## Presence is not installation, and each single check is wrong on its own

A trap patch has two facts about it, and they are not the same fact: the code
is **resident**, and the trap **points at it**. A check that establishes one and
is read as establishing the other reports success about a machine that will
never call the patch.

The `'DPAT'` head patch on `_ModalDialog` is verified by scanning the system
heap for the block's own signature:

```c
for (; p + 6 < end; p += 2)                      /* SysZone .. ApplZone  */
    if (*(unsigned short *)p == 0x6000 &&        /* BRA.W at +0          */
        *(unsigned short *)(p + 4) == 0x4450)    /* magic 'DP' at +4     */
        return (Ptr)p;
```

That finds a block whether or not anything was ever hooked. The first guess at
*which* block was too kind: not one that an install allocated and copied and
then failed to patch, but **the pristine resource itself**. `'DPAT'` is linked
`-ra =resSysHeap,resLocked`, so merely *loading* it puts an exact copy of the
signature in the system heap. Measured by the session that hit it
(2026-08-02): `DeRez` of `DPAT` 128 gives the header `6000 0496 4450 0000 0000`,
with `generation: 0` — the entry code had never run — after a reboot, so no
leftover from an earlier attempt could account for it.

That distinction decides how strong the rule has to be. A stale block from a
failed install is a case you could hope to avoid; a resource that looks like an
installed patch the moment it is loaded is one a heap scan **cannot ever**
separate, no matter how carefully written. The old code's failure follows
directly: `blk = FindDlgPatch()` came back non-null, the install branch was
skipped, `NSetTrapAddress` was never called — reported installed, hooked
nothing.

**The obvious repair is the opposite error.** Checking the trap head alone —
`NGetTrapAddress` against the expected address — is unreliable here for a
recorded reason: **ToolServer restores the Toolbox trap table around every tool
run.** A patch installed from an MPW tool reads back correctly inside that
process and is gone by the next command, so the trap head reports *absent*
about a patch that is fine. That is why the earlier `'MSPT'` spike settled on
the heap scan in the first place.

**Practice: require the conjunction, never one of them.**

1. the heap scan finds a candidate block — the code is resident;
2. the trap vector equals that block's entry — it is actually hooked;
3. the block's saved-original field is non-zero and is not the block itself —
   an "adopted" block has a zero there, which separates *installed by us* from
   *lying around*.

The general form is worth carrying past this one patch: when a thing has two
independent properties, a check that can only see one of them is not a weak
check, it is a check of a different question.

## MPW Shell's empty reply is not an absence of output

MPW Shell returns empty Apple Event replies, so any step that must run there —
a `Link`, where ToolServer's linker is not trusted for the job — appears to
produce nothing. The output is not lost. It is in the **Worksheet** window
(`MeinMac:System Folder:Preferences:MPW:Worksheet`).

Bring the process to the front and take a screenshot. A link that reported
`(no output)` over the bridge had in fact printed two
`### Link: Warning: File was not needed for link: (Error 52)` lines naming the
two libraries that were superfluous — harmless, and invisible by any other
route.

## Foregrounding, and why it matters more than it looks

- **Synthetic input reaches the front application only.** Key, type and click
  verbs post into the OS event queue; whatever is frontmost consumes them.
  Sending a keystroke to a background application silently addresses the wrong
  process.
- **Launching an application that already runs re-foregrounds it.** The daemon's
  `LAUNCH` verb calls `LaunchApplication` without `launchDontSwitch`, and the
  Process Manager will not start a second instance. This is the cheapest way to
  bring a specific process forward — and the reason a rebuild can appear not to
  take effect: relaunching a stale binary just foregrounds the old one.
- **`SetFrontProcess` is asynchronous.** The layer switch lands only once the
  caller services the event system. Pump `WaitNextEvent` until `GetFrontProcess`
  confirms, and abandon the attempt if it never does — otherwise the process
  spins at full CPU waiting for something that will not happen.
- **Tracking loops poll the hardware pointer.** Menus, Standard File dialogs and
  modal dialogs cannot be reached by synthetic clicks at all; they need the
  host's real mouse.

## Absent tiers are not broken installations

Two layers are optional by design. Without MCP the bridge is still a host server
and a guest daemon reachable by any socket client. Without ToolServer the
command tier disappears — execute, compile, link — while everything native
continues to work: screenshots read out of the guest's framebuffer, volume
information, directory listings, input injection, the clipboard, fork-aware file
transfer, launching and shutdown.

**Practice:** when a command returns `found=NONE`, establish which tier is
missing before diagnosing anything else. The status verb answers even when the
daemon is down, which is what makes it the correct first question.

## A resource in the system heap looks exactly like an installed patch

A discovery scan that keys only on a block's signature will match the pristine
code **resource** as readily as an installed patch, because a resource built
with `=resSysHeap,resLocked` is loaded into the very zone the scan walks.

Building the `'DPAT' 128` dialog patch, `DLGTREE` reported an installed patch the
instant the daemon came up — with no `DLGINSTALL` ever run, and straight after a
reboot that clears every process-local block:

```
DLGTREE      -> {"installed":true,"dialog_up":false,"generation":0,"rect":[0,0,0,0],"items":[]}
DLGUNINSTALL -> not-head          <- the _ModalDialog trap was never hooked
```

`FindDlgPatch` — a clone of `FindMSPatch`, scanning `SysZone`→`ApplZone` for
`6000` (`BRA.W`) and `4450` (`'DP'`) — had matched the resource's **own bytes**,
resident in the system heap because the resource carries the sysheap attribute.
`generation:0` is the tell: the patch's entry code bumps that counter on every
`_ModalDialog`, and it had never run. The block was the un-installed resource,
not a live patch.

**Practice:** see the conjunction in *Presence is not installation, and each
single check is wrong on its own* above — this entry first suggested matching
magic **and** `Real != 0`, or "asking the trap directly", and both are
incomplete: the trap head alone is unreliable because ToolServer restores the
trap table around every tool run. The robust test needs all three at once — a
resident block, the trap vector equal to it, **and** `Real` non-zero and not the
block itself. Verified 2026-08-02 at the live system: the adopted block's `Real`
field read `0x00000000` — the resource's own `DC.L 0`, never overwritten because
nothing was ever hooked, which is exactly what separates it from an install.

`FindMSPatch` never hit this because the menu patch's `'MSPT'` ships as inline
`DC.W` bytes inside the INIT, not as a `sysheap` resource loaded into the same
zone the scan walks — so the resource copy and an installed block never coexist
there. A C-backed patch delivered as its own resource does put both in reach of
one scan, and the signature stops being enough to tell them apart.

## Firing and reaching are two questions, and a dead mechanism answers neither

A mechanism that produces no visible effect has failed in one of two ways, and
they are not the same failure: either it **never ran** — a defect in the
mechanism itself — or it ran and **never reached its target** — correct code,
wrong scope. From outside the two are identical, both are *nothing happened*, and
they have opposite repairs. Mistaking one for the other sends you into a
mechanism's internals when the fix was its reach, or the reverse.

The `'DPAT'` head patch on `_ModalDialog` read `generation: 0` after a *foreign*
application's save-alert stood open and was dismissed: the patch's entry code,
which bumps that counter first thing, had never run for that dialog — even though
the conjunction check said the trap was genuinely hooked. Two explanations fit
the one reading. The tempting one was about the mechanism's internals:
*`CautionAlert` must call `ModalDialog` directly, bypassing the trap table* — a
claim that would have sent the next step into patching lower traps
(`_GetNewDialog`/`_NewDialog`). The cheaper one was about reach: a patch installed
at runtime from the daemon is **process-local** (a recorded Route-B finding), so
it was simply not present in the foreign process — the same `generation: 0` a
firing bug would produce.

**The discriminator holds reach constant and asks only whether the thing fires.**
A verb (`DLGSELFMODAL`) had the daemon call a real `ModalDialog` **in its own
process**, where a process-local patch is guaranteed to be in scope, with a
filter that returns on the first pass so a background modal cannot spin. Measured
2026-08-02 by the session driving the dialog-patch work: `generation` went
`0 → 2` and the dialog was walked — the code fires and walks correctly. That one
measurement decided it. The cross-app `0` was reach, not a firing bug, and the
internals theory was never worth pursuing. The repair was reach — a boot INIT
(`AppleBridgeDlgINIT`, in `System Folder:Extensions`) that installs the patch
globally before any application runs. After it, the same foreign save-alert read
`generation: 2` with its five items and exact global rects, out of the daemon, a
different process. The bypass theory was falsified by the very same run:
`Alert`/`CautionAlert` **do** go through the `_ModalDialog` trap; the earlier
silence was only scope.

**Practice:** when a mechanism has no effect, do not begin by debugging the
mechanism. First run it where reach is guaranteed — its own process, a
controlled caller you wrote — and watch for the smallest sign of life: a counter,
a log line, one side effect. If it fires there, the bug is in reach — scope,
process, install timing, wiring — and the mechanism's internals are a wrong turn.
If it does not fire even there, reach is irrelevant until the mechanism itself
works. The two failures look identical from outside and cost the most when the
wrong one is assumed; one measurement that fixes reach and varies nothing else
tells them apart. It generalises past this patch: whenever *nothing happened*,
the first question is not *why is it broken* but *did it run at all* — and those
are answered by different experiments.

## A comment is a claim about the code, not a measurement of it

A comment is prose that was true when it was written and that nothing holds to
the code beneath it. The other entries here are about a *check* reporting on the
wrong evidence; this is the cheapest wrong evidence of all — a sentence beside
the code, read *instead of* the code. Two sessions hit it the same day, in
opposite directions, from two different files.

**The comment read as the mechanism (2026-08-02).** `tests/run_all.sh` carries the
line *"every `tests/test_*.py` belongs in this list"*. A session adding a new test
read that as **auto-discovery** — "the runner globs `test_*.py`, so my file just
runs" — and shipped it. The runner does the opposite: it enumerates an explicit
`files=(...)` array, and
`test_process_mutations.py::test_every_test_file_is_registered_in_the_runner`
exists precisely to fail on an *unregistered* file. The comment was a
**prescription to the human** ("put it in the list"), read as a **description of
the machine** ("the machine finds it"). Measured: the PR's checks were red at that
commit until the filename was added to `files=(...)`, then green. The comment
never lied — it simply was not the mechanism.

**The comment read as the wire (also 2026-08-02).** In the other direction,
`fileio.c`'s `LISTDIR` builds each row and a comment documents the separator as
`<CR>`. On the wire the rows are separated by **LF (0x0A)** — classic-Mac C maps
`'\n'` to CR and `'\r'` to LF, the inverse of every host convention, so the source
writes `'\r'` and the byte that lands is LF. A parser that trusted the comment
split on CR, found nothing, and reported an **empty directory** — rediscovered
three times in one sitting, because an empty listing is a plausible answer for an
empty folder. (The byte dump is in *Two line endings inside a single response*
above; the point here is narrower — the comment was the thing trusted, and it was
wrong.)

**One shape.** A count in a doc, a separator in a code comment, a "belongs in this
list" note beside a runner — each is a statement *about* the artefact that drifted
from it, or never matched it, while still reading true. The compiler does not
check comments; nobody does.

**Practice:** when a comment makes a *mechanically checkable* claim — a count, a
file's content, a wire format, whether a file is registered, which branch is
checked out — take the measurement from the **artefact**, not the sentence: run
the thing and read what returns, dump the bytes, `grep` the list,
`git branch --show-current`. Read the comment for *intent*; read the code for
*fact*. Both errors above — a red PR and three empty directories — were one
command of checking away.

## Two things never to do

**Never `2>&1` in MPW.** It crashes the shell. Redirect diagnostics with the
`≥` operator instead.

**Never hard-kill the emulator.** It can corrupt the guest image. The clean stop
is the `SHUTDOWN` verb or Special → Shut Down inside the guest. An unclean stop
also leaves a modal "not shut down properly" dialog on the next boot — a
tracking loop that no synthetic input can dismiss, on a machine that may have no
one at the keyboard.

## The shape all of these share

The entries above were written on one day, from six separate defects in five
different layers, and they are the same defect. It is worth naming, because the
name is what lets you recognise the seventh.

**Something reports on evidence that is not the thing it claims.**

| what it claimed | what it actually saw |
|---|---|
| `mac_compile`: the compile succeeded | an Apple Event was delivered — the compiler's exit status cannot cross the bridge at all |
| `build.py`'s `file_exists`: the artefact is there | a token this protocol has never emitted, so it answered False for every successful build |
| the decider ratchet: this function is tested | the string `main.c` in five unrelated tests, which covered eleven functions through one called `main` |
| `FindDlgPatch`: the patch is installed | the patch's signature in the system heap — which the resource itself has, merely by being loaded |
| the notes channel: you have been told | a question was deposited; an answer closes the question and dropped off the only surface |
| a required setting: the session has an identity | a human remembering to set it, for an id the platform already exported into the environment |

Every one of them passes review. Read the code and it does what it says: it
runs a check and reports the result. The gap is one level down, between the
evidence and the claim, and it is invisible from inside — a wrong verdict looks
exactly like a right one.

**Two things follow, and they are the whole practice.**

*Ask what the check can see, not whether it runs.* "Does this test pass" is the
wrong question; "what would this test still pass with" is the right one. The
ratchet counted a filename. The heap scan counted a resource. Both ran
perfectly.

*Use the thing.* Not one of the six was found by review, and five had survived
weeks or months of it. Every single one surfaced the first time somebody
performed the actual operation and looked at what came back: a compile of a file
with the wrong type, a listing that lacked an entry, an answer that never
arrived, two questions landing in the same second. The pattern is strong enough
to plan around — when a mechanism is finished, the next step is not another read
of it, it is one real run with the result inspected.

The repair is always one of two moves. Either make the check see the thing it
claims — the artefact, the trap vector, the delivery, the arrival — or say
plainly that it cannot, and let the caller decide. What must not survive is the
third option: a report that sounds like the first and is the second.

## A dialog walk fires only on a trap entry that happens while armed

The `_ModalDialog` head patch that gives `DLGTREE` its cross-application dialog
perception is armed explicitly (`DLGARM`) and disarms itself after one walk.
That much is by design. What is *not* obvious, and what an agent will otherwise
infer wrongly, is **when** the walk can still be caught. Measured on
2026-08-03 against a real SimpleText "Save changes?" alert, three runs:

| Situation | Result |
|---|---|
| Armed, **then** the dialog appears | walk happens, `generation` +1, `armed` self-clears |
| Disarmed when a new dialog appears | **no walk**, `generation` unchanged — while a real second dialog stands on screen |
| `DLGARM` **while** a dialog already stands | **no walk**, `generation` unchanged, `armed` stays `true` |

The rule behind all three: the walk fires **only on a `_ModalDialog` trap entry
that occurs while the patch is armed**. Arming must strictly *precede* the
dialog it is meant to capture.

**Practice:** re-arm after handling a dialog and *before* the next one is
expected — not at an arbitrary point in the loop. An arm that arrives late is
not delayed, it is **inert**: the dialog it was meant to catch will never be
walked, and `generation` will never move for it. A driver that treats
"`generation` greater than the last handled value" as its only test for "a new
dialog is up" is therefore blind to every dialog that appeared while the patch
was disarmed, and blind to any dialog that was already on screen when the loop
started. Reading the screen is not a refinement of that test; for those two
cases it is the **only** source of truth.

### A free corollary about where the alert's loop runs

Case three carries an inference that costs nothing to obtain and needs neither a
rebuild nor ToolServer. When `DLGARM` was issued while the alert was standing,
`armed` stayed `true` — so the one-shot never fired, so the patch head never
ran, so **the `_ModalDialog` trap was not entered at any point during the
running alert**. A modal loop of the usual shape (`do ModalDialog(…) until item
is enabled`) would have entered the trap many times per second and produced a
walk immediately.

This is independent evidence for a claim otherwise inferred from a *negative*
result — that the alert's teardown bypasses `_CloseDialog`/`_DisposDialog`. The
corollary widens it: not only the teardown, **the loop itself runs off-trap**.

**Practice:** when a patch appears not to fire, check whether the *arming* state
observably changed rather than concluding anything about the trap. `armed`
staying `true` is a positive measurement that the head did not run; a flag that
merely stayed unset would have been consistent with three different causes.
Distinguishing "the trap was never entered" from "the trap ran and my handler
was wrong" is what separates a diagnosis from a guess, and it was available here
for the price of reading one field.

#### Correction, 2026-08-03 — the corollary above is wrong, the rule is not

The **observation** stands: arming while an alert is standing produces no walk,
and `armed` stays `true`. The **inference** drawn from it — "the `_ModalDialog`
trap was not entered at any point during the running alert, so the loop itself
runs off-trap" — does not follow, and it is retracted.

`ModalDialog` is entered **exactly once per dialog**. It does not return on each
event: it runs its *own* event loop inside the trap and comes back only when an
enabled item has been hit. So the single trap entry happens when the dialog goes
up, before any later arming, and there is no second entry while it stands. That
a mid-alert `DLGARM` changes nothing therefore says nothing whatever about
on-trap versus off-trap — it says the one entry was already past.

The section above this one records the same question being settled by
measurement: `Alert`/`CautionAlert` **do** go through the `_ModalDialog` trap;
the silence was scope, not bypass. This corollary contradicted a finding already
in this file, and was written anyway.

Two things made it possible, both worth naming because they are cheap to repeat.
The measurement that produced it — `generation` moving by exactly one per dialog
— fits *both* explanations, the one-shot self-disarm and the single trap entry;
one was picked without a test to separate them. And the same author had asserted
elsewhere that `ModalDialog` "is called in a loop, so one dialog produces many
entries", which is the opposite of what the same run had just shown.

**What survives, and is now better founded:** arming must strictly precede the
dialog. The reason is no longer "the loop may be off-trap" but the sharper one —
**there is exactly one trap entry, at the moment the dialog appears.** Arriving
after it is not late, it is inert. The practice above is unchanged; only its
justification was wrong, which is its own lesson: a rule can be right for a
reason that is not.

## The keyboard reaches a modal dialog; the synthetic mouse does not

A modal tracking loop **polls the hardware pointer**, which is why `mac_click`
never reaches one — the daemon sets the low-memory mouse for an instant and the
emulator immediately restores the real cursor position. That rule is old. What
was not written down, and reframes what a driver has to do, is the other half:
the same loop takes **keystrokes from the event queue**, and the event queue is
exactly where `PostEvent` writes.

Measured 2026-08-03 on Basilisk against a ROM `Alert()` — SimpleText's *"Save
changes to the document … before closing?"*:

| Key sent with `mac_key` | Result |
|---|---|
| `escape` | **Cancel** — the alert closed, the document stayed open with its unsaved text |
| `d` + `command` | **Don't Save** — the alert closed and the document was discarded |

Both confirmed by screenshot, and **no coordinates were involved in either**.
The same trick had been recorded once for a Standard File dialog on an SE/30,
i.e. a machine with no host-mouse channel at all; it is not a property of that
machine, it is a property of where the two input kinds are read from.

**Practice:** for a dialog whose item rectangles are unknown, stale, or were
never captured, do not reach for pixel coordinates first. The keyboard turns
*"where is the button"* into *"which named action"* — a question a screenshot
answers far more reliably than any coordinate estimate, and one whose failure
mode is a no-op rather than a click somewhere unintended.

**And never probe with Return.** It fires the *default* button, which on any
save-changes alert is the destructive or escalating one — here `Save`, which
opens a Standard File dialog and leaves a second tracking loop owning the
machine. `Escape` is the safe probe: its worst case is that nothing happens.
The buttons that matter live in one row, and `Save` and `Erase Disk` are drawn
by the same code — a driver that guesses in a modal is not risking a misplaced
pixel, it is risking an irreversible action. Report and stop instead of
guessing; a visible gap beats a confident wrong click.


## The trap table is per-process here, but the jGNE filter is not — measured 2026-08-03

The Route-B finding above — *a patch installed at runtime from the daemon is
process-local* — was reproduced from a second, independent angle, and then
qualified by a result that moves where cross-app work can live.

A counter probe (`CPINSTALL`/`CPARM`/`CPREAD`: a disarmed-by-default system-heap
block, armed only for a ~2 s window) head-patched `_GetNextEvent` (`$A970`) and
`_WaitNextEvent` (`$A860`) with a pure counter that also stamped `CurrentA5`
(low-mem `$0904`) — so a climbing count, meaningless on globally-hot traps that
every app pumps thousands of times a minute, became *which process went through*.
Filtered to skip the daemon's own A5, the foreground count (`OtherCount`) stayed
**zero** in every scenario: the idle Finder, a standing SimpleText modal, even
ToolServer kept busy in the window. The daemon's own calls counted; no foreign
process ever did. The tool-trap table is effectively **per-process** here — a
runtime `NSetTrapAddress` reaches only the installing process, exactly the reach
the boot INIT exists to give the `_ModalDialog` patch. Two measurements, different
trap pairs, one statement.

**But the level below the trap dispatch is a different question, and its answer is
the opposite.** The `jGNEFilter` low-memory hook (`$029A`), which the Event Manager
calls from *inside* every event fetch, was installed at runtime by the daemon with
the same counter and self-filter. Its foreground count climbed at once: the idle
Finder's A5 appeared with no activity at all, and while a SimpleText save-alert
stood open, **12 of 12 samples carried SimpleText's A5** at ~150 calls/second — the
modal dialog's own `ModalDialog` loop pumping the Event Manager, seen from the
daemon's block in a foreign process. `$029A` is **not** in the per-process-swapped
set (`CurrentA5`, `CurApName`, `WindowList`); a runtime jGNE hook is global where a
runtime trap patch is not.

**Consequence.** Cross-app perception of an *already-standing* dialog — the one
case the `_ModalDialog` entry patch cannot serve, because that trap is entered
exactly once per dialog, before anything can be armed — is reachable at **runtime**
through a jGNE walk-on-request, with no boot INIT and its boot-wedge risk: Route B,
and a reboot clears `$029A` and the system-heap block. "Everything cross-app needs a
boot INIT" was too strong; it holds for the trap table, not for jGNE.

**Retraction (2026-08-03), the same shape as the corollary correction above.** The
session driving the ApfelPilot loop had concluded that a ROM `Alert()` *tears its
dialog down off-trap*, from the observation that a daemon-installed head patch on
`_CloseDialog`/`_DisposDialog` never cleared `DialogUp` for SimpleText's alert. That
was the bypass theory again, one trap level below `_ModalDialog`, and wrong for the
same reason: the close patch is **process-local**, so it never fired in SimpleText's
process at all — `DLGSELFMODAL` cleared the flag only because it disposes the
daemon's *own* dialog in the daemon's *own* process. Scope, not off-trap. The
teardown was never measured to bypass the traps; it was never in scope to be seen.

**Method, reusable.** Two guards made the jGNE reading trustworthy and are worth
keeping. (1) A **self-filter** — stamp the caller's A5 only when it is *not* the
daemon's own — because a background daemon pumps these hot paths so fast it
otherwise owns every sample. (2) **Three distinguishable identities** — the daemon,
the background app that keeps running behind a modal (the Finder here), and the
target — because once you know a global filter catches *idle background processes
too*, a bare non-self A5 proves nothing: the Finder's A5 during a standing alert
would look like success and mean the wrong process. The question is never *did
something foreign go through* but *did the specific target go through*, and that
needs the target's identity pinned first, in a quiet reference window, before the
event you care about.

**A boot INIT that hooks a hot-patched trap will not be at the head — scan the
heap, do not trust the vector (2026-08-03).** The counter block above was also
installed the other way, to confirm from the counter side what `dlgpatch` already
shows functionally: a boot-installed trap patch is global. A boot INIT (`cpinit`,
`INIT` id 0, `resSysHeap`/`resLocked`) head-patched `_GetNextEvent` (`$A970`) and
`_WaitNextEvent` (`$A860`) at boot. The confirmation came back inconclusive for a
reason worth recording. After a clean, non-wedging boot, the daemon's
`FindCounterProbe` — which checks the trap **head** alone, `NGetTrapAddress($A970)`
less the stub offset against the block magic — reported the block **absent**
(`installed=0`), while `dlgpatch` (which hooks `_ModalDialog`, `$A991`) reported
**present** on the very same boot (`DLGTREE installed=1`), and the `cpinit`
resource was verifiably in `Extensions:` and had run.

The block was there; it was simply not at the head. `_GetNextEvent` and
`_WaitNextEvent` are the most-patched traps in the system — the Notification
Manager, desk utilities, and countless extensions all chain there, and they
install *after* a boot INIT, so they become the head and chain **downward** to the
INIT's block. A head check therefore false-negatives: the patch is alive, it is
just no longer first. This is the same signature already recorded above for
`_MenuSelect` (the Route-B block was not head after boot though the INIT had
provably run); for a trap this hot it is not a risk but the expected outcome, and
the method note *"checking the trap head alone is unreliable here"* is exactly this
case.

The trustworthy check is the **conjunction, never one half.** A **heap scan** for
the magic (as `FindDlgPatch` does) finds the block regardless of chain position —
but the heap scan *alone* deceives in the other direction: a `resSysHeap` block is
in the system heap the instant its resource is *loaded*, magic and all, with its
install code never run. Presence in the heap does not prove the install ran;
absence from the head does not prove it failed. Confirm **both** — a heap-resident
block *and* evidence its code executed (a field the install sets, or the block
reached by walking the chain down from the current head) — before concluding
anything about a boot INIT on a hot trap.

**Consequence.** The counter confirmation was retired, not repaired. It would
re-prove from a third angle a statement already carried by two — runtime trap =
process-local (measured twice, two trap pairs), runtime jGNE = global (12/12), boot
INIT = global (functional via `dlgpatch`, re-confirmed on this very boot) — and the
perception path actually chosen, a runtime jGNE walk-on-request, needs no boot INIT
at all. `cpinit` is kept only as the template for the day a boot INIT must hook a
hot-patched trap for an unrelated reason. This note is what that day will need:
scan the heap, verify the code ran, and do not read a head check as install state.

## Seeing the guest when the daemon is down

Every screen-reading tool in this project goes *through* the daemon —
`mac_screenshot` has the daemon capture the emulated framebuffer, and
`guest_input.py shot` asks `System Events` for the emulator's window geometry
first. Both fail exactly when the answer matters most: the daemon is not
dialling in and nobody can say whether the guest is wedged, sitting on a modal,
or perfectly fine.

Measured 2026-08-03, during a daemon that had not connected for over 150 s:

- `guest_input.py shot` failed with `-1719` — *"window 1 of process BasiliskII
  cannot be read, invalid index"*. `System Events` reported **0 windows** for a
  process that plainly had one. AX is an unreliable narrator for SDL2 apps.
- A plain full-screen `screencapture` showed the host desktop and **no
  emulator** — the window was on another Space, and `screencapture` only ever
  captures the current one.

**The path that works** goes around both, and touches nothing:

```python
import Quartz
wins = Quartz.CGWindowListCopyWindowInfo(
    Quartz.kCGWindowListOptionAll, Quartz.kCGNullWindowID)
# match kCGWindowOwnerName == "BasiliskII", take the one whose Width > 500
```

`CGWindowListCopyWindowInfo` sees windows **across Spaces** and independently of
Accessibility. It yields the window id, which `screencapture` will grab
directly:

```
screencapture -x -o -l <windowid> guest.png
```

That produced a full, readable 1024×768 guest screen with the emulator on
another Space, the app not frontmost, and the daemon dead.

**Practice:** when the bridge is down, reach for this **before** reaching for
the mouse. It is a pure read — no click, no key, no activation, nothing that can
change what you are trying to diagnose. On the run above it showed the guest was
healthy and the daemon's own console carried the cause, which no amount of
host-side guessing would have produced.

**And it earns its place by the counter-example.** On that same run the next
step was a real-mouse click, aimed by *computing* guest coordinates from the
window bounds instead of calibrating them. The pointer landed ~120 px off, in
the daemon's Verbose console — a window that is `getFrontClicks` and therefore
takes the foreground when clicked. The emulator hung shortly after, and whether
the click caused it could not be ruled out. Calibration costs one `cliclick m:`
and a capture; the ordering is not a detail. **Read first, calibrate second,
click last** — and if reading answers the question, do not proceed to the other
two at all.

## An error message can name the wrong machine

`OTOpenEndpoint` is a **local** call: it creates the guest's own Open Transport
endpoint, before any connection to anything is attempted. When it fails, nothing
about the host has been touched yet.

The daemon's console nevertheless prints, verbatim (observed 2026-08-03 after a
`SWAPSELF` + reboot):

```
Opening TCP endpoint...
OTOpenEndpoint failed!
*** HOST SERVER NOT REACHABLE - bridge i…
  the connection attempt failed
  check on the HOST, in this order:
   1. is host_server.py running?
   2. is 10.0.2.2 on the default-route N…
   3. emulator NIC alive? quit BasiliskI…
```

All three instructions point at the host. The host was fine throughout — `:9000`
and `:9001` listening, the log accepting control connections and rejecting them
with *"no daemon connected"*. A session that followed the message would have
searched the machine that was never at fault, and the retry loop reuses the same
broken Open Transport state, so it repeats the misdirection every 30 s.

**Practice:** read the *last successful* line, not the loudest one. Here
`Opening TCP endpoint…` with no `Connecting to host…` after it places the
failure inside the guest before the wire is ever used; the healthy sequence is
`Opening TCP endpoint… / Connecting to host… / SYNC-OK / connected to
10.0.2.2:9000`. A diagnosis banner is a claim about a cause, and a claim is not
a measurement — the same rule this file applies to code, applied to the
project's own error text. The message should say Open Transport in the guest is
not answering, and it does not.

**Re-verifying "a runtime trap patch is process-local" — supported on three legs,
but the in-window control was not obtained (2026-08-03).**

The claim above — a trap patch installed at runtime from the daemon reaches only
the daemon's own process — is well supported, and a fourth, tighter check was
attempted and honestly failed. Both halves belong on the record.

*Supported by:* (1) the Route-B counter measurement noted above (the foreground
`OtherCount` stayed zero); (2) `dlgpatch` reads a foreign app's dialog cross-app
ONLY once installed from the boot INIT — the runtime install did not reach it;
(3) an `_GetNextEvent`/`_WaitNextEvent` counter, armed with SimpleText confirmed
front, showed `OtherCount = 0` for the foreground across several runs while its own
`gne` climbed — so the patch was live, and still caught no foreign caller.

*Not obtained:* a paired, in-window proof that the foreground process ENTERED the
traps at the moment `OtherCount` read zero — i.e. that the zero means "the patch
did not see a caller that was there", not "no caller was there". This is exactly
the off-by-one-level ambiguity a naive standing-modal measurement hides: a modal's
`ModalDialog` loop fetches events below the trap layer through a ROM-internal path,
so it never exercises `$A970`/`$A860` at all — `jGNE` catches it, the trap counter
cannot. The first version of this finding rested on such a modal; that is why it
was re-checked rather than trusted.

*Five attempts to obtain the control failed on the EXPERIMENTAL SETUP, not the
finding* — and the failure modes are worth recording, because they are the shape of
this measurement:
- the counter block keeps a single `LastA5` slot, overwritten ~59×/second by a fast-polling FOREIGN process (A5 107480968, distinct from the daemon's) whose IDENTITY stayed open — first guessed as the health watchdog, but that guess confused a rate for a name: the watchdog is a confirmed `WaitNextEvent` app (`mac/watchdog/watchdog.c`) that sleeps ~60 ticks, i.e. makes ~1 call/second, not the ~59/s seen here. Whatever it is, a bridge-read almost always samples it and the foreground's ~2/s caret-blink is a needle in that haystack — 0 of ~130
  samples, not because SimpleText was absent but because it is never the *last*
  stamp before a read (the same signature as the morning's 10/10 `self`);
- driving the foreground to pump harder needs real keystrokes, and manual keyboard
  timing over the bridge lost, in turn, to: too few samples against the 59/s poller,
  an accidental Cmd-Z that erased the carrier, host keyboard focus landing on the
  terminal instead of the emulator, and an inaudible go-signal. Each round closed
  one condition and exposed the next; none was the finding.

*The clean closure, if a future question ever depends on it:* add a SECOND
self-filter to the counter block — skip that fast poller's A5 as well as the daemon's —
so `LastA5` stamps only a third party, the foreground, and the human, the focus and
the timing all fall out of the loop. That is a daemon rebuild + reboot; no current
question depends on it (the runtime-jGNE-walk that this whole reach question serves
is already proven end-to-end), so it is left undone deliberately, and this note is
the record of why. A later attempt to turn that fast poller into an in-window WITNESS — argue an application must reach the trap, so its absence from the trap count would prove the patch local — also did not hold: the counters did not reproduce run to run (jGNE-fires vs trap-calls swung from ~4.5 to ~0.03 across same-session runs, and the last-non-self A5 changed identity between them), so no aggregate could carry the argument either. **The conclusion holds, the reason given for it does not — see the 2026-08-04 entry at the end of this file: the counters reproduce to the digit when the process set is held still, and the swing was one application starting and stopping. It could not be seen at the time because nothing could enumerate processes.**

**Correction, 2026-08-04 — the closure above was taken, and NOT as written.**
The "second self-filter" cannot be built as specified, because its premise fell:
the poller was attributed to the health watchdog and that attribution was
refuted in source (`mac/watchdog/watchdog.c` sleeps ~60 ticks ⇒ ~1 call/s, not
59). It has **no name**, and its A5 is a heap address no reboot preserves — so
there is neither an identity to filter nor a constant to compile in. Asking for
"the second self-filter" therefore asks for a mechanism that cannot exist.

What was built instead needs no identity: the counter block keeps **two** slots,
`LastA5` and `PrevA5`, with a distinctness gate — an A5 equal to the one already
in `LastA5` does **not** shift. A process polling at any rate therefore occupies
exactly ONE slot, and the foreground's rare call parks in the other and stays
there until a THIRD distinct A5 appears. "Did the target enter this trap in the
window?" is answered by `last` **or** `prev`, and the noisy neighbour names
itself as a side effect — which is what the identification still owes. Block
magic went `CPRB` → `CPR2` so a new daemon cannot adopt an old, shorter block
and write past its end. Daemon 0.8d35; the geometry is held by
`tests/test_counter_probe_contract.py`, which decodes the stubs and re-derives
every displacement from the declared offsets rather than comparing against a
stored copy.

*Generalise the method, not the note:* the request named a **mechanism**
("filter that process"), and the mechanism's precondition was gone while the
**goal** ("get the foreground out from under the noise") was still reachable by
other means. When a recorded closure stops being buildable, check whether what
it was FOR is still buildable before reporting it blocked.

**The fast poller is ToolServer — measured 2026-08-04, differentially.**
Built, deployed (0.8d35) and run the same day. With the **global jGNE** hook
installed (`CPJINSTALL`; the two trap stubs are process-local and can never see
a foreign caller — measuring on them gives `other=0` by construction, which cost
two runs and a wrong conclusion here):

| | jGNE fires / 8 s | rate | `last` |
|---|---|---|---|
| ToolServer running | 328 | ~41/s | 115373528 |
| after `QUIT:MPSX`  | 8   | ~1/s  | 129785544 |

Quitting ToolServer collapses the rate by a factor of 41, and the remainder
arrives from a **different** A5 at the ~1/s that `mac/watchdog/watchdog.c`'s
~60-tick sleep produces. So the FIRST attribution (ToolServer), which was made
and then abandoned, was right; the second (the watchdog) was wrong; and the
watchdog is the ~1/s remainder. Honest residual: this is a differential — the
rate collapses when ToolServer quits — not a direct name-to-A5 binding. A
Process-Manager listing verb (`GetNextProcess`/`GetProcessInformation`) would
supply that, and does not exist yet.

`prev` stayed 0 in **both** windows, and that is itself the result the single
slot could not produce: `other=328` with only ONE distinct A5 says *one process
hammering*, which a single overwritten slot cannot tell apart from *many
processes overwriting each other*. The two-slot gate answers a question the
one-slot version could only pose.

*Method note, because it bit here too:* the acceptance run was first pointed at
the **process-local** trap path, where `other=0` is guaranteed regardless of what
is running — and that zero was briefly read as "the poller is not present on a
fresh boot". Wrong instrument, wrong conclusion, same shape as everything else
in this file. `jcnt=0` in the reply was the tell.

**An autonomous actuator's verb allowlist must exclude any verb that can cancel
its own preconditions (2026-08-03).**

The perceive→reason→act loop that drives a *foreign* application rests on one
precondition: the TARGET owns the foreground. Both halves of perception read
foreground state — the target A5 is pinned from whichever process is pumping the
Event Manager, and the DITL walk fires in the front app's context. A verb that can
move the foreground therefore does not belong in the loop's action space.

The concrete case: the conductor's allowlist carried `monitor`, which shows the
daemon's Verbose window. A faceless daemon cannot own the foreground; a daemon
WITH a window can, and can steal it. So a loop able to emit `monitor(show=true)`
can put the daemon in front and silently invalidate the ground its own next
perceive stands on — the pin then reads the wrong process, or the walk finds the
wrong front, and NO error fires. It was removed from both the conductor allowlist
and the planner's grammar (a grammar-constrained model cannot emit what the
grammar forbids). It was also the likely cause of the Verbose window reappearing
before an autonomous run — seen, but unattributable at the time.

The general rule: a verb that touches FOCUS, PROCESS MEMBERSHIP or DAEMON STATE
must be excluded from an autonomous loop's action space *by construction* — unless
the loop explicitly re-establishes the precondition afterward and verifies it. The
danger is that the failure is SILENT: the loop removes its own footing and keeps
going as if nothing changed, so it cannot be caught by an error check downstream.
Exclude such verbs at the grammar, do not hope to catch them at runtime. (First
autonomous run of the conductor against a standing dialog, 2026-08-03: qwen chose
Cancel, the leash held, and the stale-`dialog_up` re-walk correctly resolved to
"gone" with no second click — the actual danger the allowlist protects against.)

**A counter is not a health indicator: `err_count` is cumulative for the daemon
PROCESS (2026-08-04).**

The operator saw 61 errors on the bridge and reasonably suspected the other
machine. Sixty were mine, from one polling loop; one was the parallel session's
probe of a verb that did not exist yet. Later the same day the number reached
237 for the same reason. Nothing was wrong with the bridge at any point.

`err_count` counts every `STATUS != 0` reply since the daemon started, so a
single caller with a malformed verb drowns the history of everybody else, and it
keeps doing so until the next guest reboot. Read it as "how many badly formed
requests has anyone made since boot", never as "how healthy is the link". The
liveness questions are answered by `idle_seconds`, `missed_heartbeats` and
`link_id`.

**There is no liveness verb on `:9001` except `PING` (2026-08-04).**

`STATUS` and `STAT` both look like control-port verbs and neither is routed. An
unrouted verb is passed to the daemon as an MPW command line, which hands it to
ToolServer — so with ToolServer down you get `no-ToolServer/MPW`, an answer about
entirely the wrong layer, and with ToolServer UP you get `STATUS:0` and empty
output, which reads as success. `mac_status` works because the MCP tool uses a
different path, not because the verb is routed.

Two loops built on `STATUS`/`STAT` produced 237 daemon errors in one afternoon.
Use `PING` (or `mac_status`), and read the server log: a routed verb is logged as
`verb:`, an unrouted one as `cmd:`. That one word is the whole diagnosis. Since
this note was written the fall-through also says so itself.

**The launchd host server is a SEPARATE COPY; a repo edit does not reach it
(2026-08-04).**

`~/Library/Application Support/AppleBridge/host_server.py` is what actually runs.
Editing `host/host_server.py` in the repo — or in a worktree — changes nothing
until you copy it across and `launchctl kickstart -k gui/$(id -u)/de.390er.applebridge-host`.

This cost an hour twice in one day, in both directions. The parallel session
added a route for its new verb, deployed a freshly built daemon, saw the verb
fall through, and concluded the deploy had failed — the daemon was fine and the
host was not routing. Then the same trap caught the author of this note on the
next deploy, having warned about it an hour earlier.

**MPW's assembler needs CR line endings; the C compiler does not (2026-08-04).**

`SC` compiles a source file with LF endings and UTF-8 comments without
complaint — the guest's `main.c` is byte-identical to the repository copy and
builds. Generalising from that to `Asm` is wrong: an assembly file pushed raw
with LF produces a **6-byte object file** and no error anybody sees, because the
assembler reaches the end of the input without an `END` and gives up quietly.
The link then fails for a reason that has nothing to do with the real problem.

The rule is not "always convert" but "convert when a special character or a line
ending is part of the SYNTAX". A `.c` file whose only non-ASCII lives in comments
survives a raw push. A Makefile does not (`ƒ` is one MacRoman byte and two in
UTF-8, so every dependency line breaks and `Make` emits an EMPTY script that then
"runs" without complaint). An `.a` file does not either.

**Runtime safety and linkability are different questions (2026-08-04).**

`GetHandleSize` moves nothing, is safe to call from a jGNE filter, and was
recommended in review as a second bound for a walk that had only a terminator.
It broke the link: `Undefined entry (Error 28) GETHANDLESIZE`. A code resource
that must stay A5-free links with NO library, so any call that goes through
Interface.o glue is an unresolved symbol — which is exactly why `dlgwalk.c`
avoids `CountDITL` (`dlgwalk.c:77`).

Before adding a Toolbox call to an A5-free resource, ask whether it compiles to
an inline trap or to glue. The mechanical answer is `DumpObj` on the linked
object: an empty externals list is the proof, and "it does not move memory" is
not an argument about linking.

**A constraint names what you must not touch, not how little you may do
(2026-08-04).**

Told to hold off while the other session deployed, this session read the
prohibition as paralysis and watched the other one stall for two hours on a file
it could have been handed. The hold covered the guest and `main`. It did not
cover the channel, the shared folder (`~/Desktop/Share`, `Unix:` on the guest,
host-writable and guest-readable), or any host-side tool.

When told to wait, enumerate what the wait actually forbids. Everything else is
still available, and the other side usually needs something from exactly there.

**When a measurement cannot answer the question, too many hypotheses fit
(2026-08-04).**

A verb was falling through on the host, so every test of it measured the host.
Against that one observation, three different explanations of the guest fitted
equally well — the watchdog launching the wrong binary, the reboot verb not
doing a full restart, an ambiguity between two files with the same creator. All
three were wrong, and none could be eliminated by more of the same test.

The tell is not that a hypothesis fails to fit. It is that too many fit. When
that happens, stop generating explanations and go find an instrument that can
distinguish them — here, a negative control: a verb that certainly does not
exist, to see what "not implemented" actually looks like.

**"The counters do not reproduce" was an uncontrolled variable, not an
instrument limit — and the variable had a name nobody could read (2026-08-04).**

The trap-locality note above records that the jGNE-to-trap ratio "swung from
~4.5 to ~0.03 across same-session runs" and concludes that no aggregate could
carry the argument. That conclusion stands; the reason given for it was wrong.

Measured on demand, once `PROCLIST` made the running processes enumerable:

| | ToolServer absent | ToolServer running |
|---|---|---|
| `other` / `jcnt` in 8 s | 8 | **326** (×41) |
| `last` bound to a name | Finder | **ToolServer** |
| `jcnt / gne` | 0.049 | **4.18** |

Against the note's own figures — 0.03 and 4.5 — that is the same swing,
produced deliberately by starting and quitting one application. Two consecutive
runs with the process set unchanged were identical to the digit: `gne` 162,
`other` 8, the same `last`. The counters reproduce perfectly. What did not
reproduce was the machine.

The variable was invisible because nothing could enumerate processes: a
foreground application, a helper, and the daemon all showed up as bare A5
values. `processLocation` + `processSize` bound each one to a name by
containment, and the poller stopped being "an unidentified fast process".

Two consequences for how to run one of these:

  A measurement without a process list is incomplete. Take `PROCLIST` before and
  after, bind every observed A5 by containment, and record the process set as
  part of the result — not as context.

  And when a number refuses to reproduce, ask what else changed before
  concluding the instrument is noisy. Noise is a property of the instrument;
  irreproducibility usually is not. Here the instrument was exact and the
  experiment was uncontrolled, which looks the same from the inside and is the
  opposite problem.

Unchanged by this: the in-window control for trap locality is still not
obtainable this way. A trap patch installed at RUNTIME is process-local by
construction, so `other = 0` on the trap path is a property of the design and
never evidence about the foreground. Naming the callers does not change that —
only a boot INIT would.

**Two ledger items cited two different figures for the same machine, and both
were wrong (2026-08-04).**

A screenshot over the control port costs **4.7 s** on this host — ten runs,
median 4.70 s with ToolServer running and 5.02 s without, spread 4.15–5.08 s.
The two open items that rest on that cost said, of the same machine:

    Compression        "one capture takes ~15 s on the slirp tier"
    Region argument    "~1–2 s on Basilisk"

Three times too high and two and a half times too low, in items sitting a
screenful apart. Neither was measured; each was carried forward from a different
session's impression, and nobody compared them because they were never read side
by side.

Two things worth keeping from re-measuring it:

*The process set is not always the variable.* It explained the counter swing
completely (see the entry above), so the temptation is to reach for it again.
Here it changes almost nothing — 0.3 s, and in the unexpected direction. The
cost is in the transfer and the PNG encode, not in the cooperative scheduling.
A rule that just worked is not a rule that always works.

*Know which leg you are talking about.* The 768 KB of raw PixMap crosses the
GUEST→HOST link; the control-port reply is only ~30 KB of base64 PNG. The two
open items address different legs — compression relieves the bridge, a region
argument relieves both — and stating a single "screenshot cost" without saying
which leg is how they drifted apart in the first place.

The priority did not change. 4.7 s per look is what a GUI-driving loop pays on
every step, and that is reason enough to keep both items at P2. What changed is
that the next person plans against a measured number rather than against two
that disagree.

*Method note, since this measurement needed three attempts:* the first timing
harness computed shell arithmetic across two `python3` invocations and reported
`-0.00s`; the second waited for EOF on a socket the server never closes and hung
in its own 90-second timeout. Both would have been just as capable of returning
a plausible wrong number as an obvious one. Read a control-port reply by its
DECLARED LENGTH — the protocol carries it for exactly this reason — and never
time anything across two processes.

And the reason those two cost minutes rather than hours: **they failed
visibly.** `-0.00s` is nonsense on its face and a hang cannot be mistaken for a
result. Compare the expensive failures in this file — `Exists` answering true
after a link that died, the converter reporting `[BIN]` and copying raw, a
swallowed verb answering `STATUS:0` with empty output, counters that reproduced
beautifully while the machine underneath them did not. Every one of those
returned something plausible, and plausible is what gets written down and built
on.

So when choosing between two ways to measure something, prefer the one that
cannot fail quietly, even if it is clumsier. A harness that crashes costs an
afternoon at worst. A harness that returns a believable wrong number costs
whatever gets decided on it, and the bill arrives much later and somewhere
else.

## The shell eats the text before any tool can see it — measured 2026-08-04

Both sessions lost text to the shell within hours of each other on the same
day, in notes *about* the defect class this file exists for.

One wrote `$0A1C` — the `MenuList` low-memory address — inside double quotes.
The shell substituted an undefined variable and the address vanished from the
sentence explaining it. The other wrote a sentence containing a backquoted
`nc`; the shell **executed** it and deleted the subjects of two sentences, so
what arrived was `" schliesst halbseitig"`.

Neither was noticed, and neither *could* be by the channel: `notes.py list`
reported **zero unreadable lines**, correctly. The lines were syntactically
perfect — timestamp, `from=`, `to=`, `re=`, text. The damage happened in the
shell, before a single byte reached the tool, so there was nothing left to
detect. This is the file's own recurring theme arriving from a new direction:
a report on evidence that is not the thing it claims. Here the report was even
right about what it measured.

The fix is not to quote more carefully. It is to keep the text out of `argv`:

```bash
notes.py note --stdin <<'EOF'
`nc` half-closes, and $0A1C is the MenuList.
EOF
```

**The quotes around `EOF` are the mechanism, not decoration.** An unquoted
delimiter (`<<EOF`) still expands `$` and backquotes *inside* the heredoc —
the identical trap one layer down. `notes.py`'s own advice string is pinned by
a test for exactly that, because handing out `<<EOF` would have reopened the
hole while appearing to close it.

The general shape: **for any text that is content rather than a parameter,
prefer a channel the shell does not parse.** `argv` is a parameter list that
happens to accept prose. Two of its metacharacters destroy text silently and
leave no evidence, which puts this in the same class as `Exists` answering
true after a failed link — plausible output, no way to tell from the outside.

## What a gesture costs, and where the courtesy is paid — measured 2026-08-04

A `mac_host_click` was believed to have ~1.4 s unaccounted for. It did not.
Timing every subprocess a gesture actually makes:

| step | median | note |
|---|---|---|
| `osascript` frontmost check | 0.146 s | |
| `osascript` set frontmost (×2) | 0.249 s | there and back |
| `cliclick w:400` | 0.436 s | **deliberate 400 ms settle** |
| `osascript` window rect | 0.584 s | biggest single item |
| `cliclick m + w:120 + c` | 0.410 s | includes a deliberate 120 ms wait |
| **total** | **1.851 s** | sum 1.885 s, **unaccounted −0.034 s** |

The harness wrapped `guest_input._run`, so it timed the calls that *happened*
rather than the ones expected — anything it did not see would have shown up as
unaccounted. A breakdown that always sums to 100 % cannot find a missing
second, which is why it was built to be able to fail.

Two things fall out. **Four separate `osascript` invocations cost ~1.03 s**,
most of it interpreter start, so asking two questions in one script removes a
whole start. And **handing focus back costs 0.695 s on the NEXT gesture** —
37 % — because the emulator then has to be brought forward again (set
frontmost + the 400 ms settle + set back). In the documented loop *screenshot →
click → screenshot* that is paid at every step.

The restore is still the default. It exists because a stray click once landed
in the host's browser, and a driver that silently keeps the machine is worse
than a slow one. `--keep-front` / `keep_front=True` opts out for a run of
gestures; `guest_input.py front <app>` hands it back.

**Two side findings worth more than the timings.** The window origin was
`605,104` at the start of the session and `448,128` an hour later — it moved
while this very change was being measured, which is exactly why the rect is
re-read per gesture and never cached across them. And the process list taken
before and after showed the guest's Finder going `front=0` → `front=1`: proof
the click actually landed, rather than a number produced by a gesture that did
nothing. Take the process list around a measurement; a harness that measures a
no-op reports a beautiful, believable, wrong number.

## `noErr` from a no-reply Apple Event means DELIVERED, not done — 2026-08-04

`AESend(..., kAENoReply, ...)` returns as soon as the event is in the target's
queue. It says nothing whatever about the target. An application with no Apple
Event handler at all leaves the quit sitting there for ever, and the daemon's
`QUIT:` verb answered **`Quit OK`** while the app kept running — measured
against `AppleBridgeConfig`, which is exactly such an app.

The repair is the one this file keeps arriving at from new directions: **verify
by the artefact.** The process is gone, or it is not. Two things make that
verification honest rather than decorative:

- **The wait must yield.** A target starved of CPU can never process the quit,
  so a busy loop would report "still running" every time and prove only that it
  had not yielded. The daemon is cooperative; `WaitNextEvent` in the loop is not
  a nicety, it is what makes the answer mean anything.
- **The wait must be bounded.** An application that puts up *Save changes?* is
  never going away, and an unbounded loop would take the bridge with it.

Both directions verified live: `QUIT:ABwd` answered `Quit OK` in 0.15 s and the
process really was gone; `QUIT:ABcf` took 2.07 s and answered `STATUS:-1`,
*"quit event sent, but the app is STILL RUNNING 2s later"* — confirmed
independently by `PROCLIST`, not by the daemon's own account of itself.

The general form, for the next verb: **a send that cannot fail is not a
result.** `AESend` with `kAENoReply`, `PostEvent`, `PBVolumeMount` on a queue —
anything whose success means "handed over" needs a second question asked of the
world, or it will report success for a thing that never happened.

## A host-side window query can fail transiently — and I called it a loss — 2026-08-04

**Corrected the same evening; the first version of this note is kept below the
line because the mistake is the more useful half.**

What was measured, at 17:41: `BasiliskII` running, `visible` true, System Events
reporting **zero windows**, and `host/guest_input.py` refusing every gesture. All
true. What was written down was *"the emulator has lost its host window"* — a
standing condition — and two conclusions drawn from it: that the real mouse was
unavailable, and that `AppleBridgeConfig` could not be closed.

Both were wrong. At 17:46, with no intervening action, System Events reported
**one** window, `guest_input.py geometry` answered normally (origin 448,128, the
same as an hour earlier), and `PROCLIST` showed `AppleBridgeConfig` **gone** —
the Command-Q sent minutes before had worked; it was merely slower than the
single moment I looked. A host screenshot taken while the note was being written
showed the emulator window plainly on screen, which alone should have stopped
the sentence.

The failure is not the wrong reading. It is that **one sample of a changing
thing was reported as a state**, and then two further claims were built on top
of it without either being checked — the real mouse was never tried, and the
process list was never re-read. That is this file's own subject arriving from
the inside: a report on evidence that is not the thing it claims.

The practical rule: **before writing down that something is broken, sample it
twice, and check the claim you are about to derive rather than the observation
you started from.** A transient around a guest reboot looks exactly like a
failure if you only look once, and the difference costs nothing to establish.

What survives from the original note, unchanged and still worth having:

### The two capture paths are not redundant

`mac_host_screenshot` photographs a **window on this desk** and fails with
anything that happens to it — including a query that momentarily cannot see it.
`mac_screenshot` reads the guest's own framebuffer over the bridge and is
indifferent to all of that; it returned a perfect 1024×768 frame throughout,
while `PROCLIST`, `DISKINFO` and every command answered normally.

So when one of them returns nothing, **try the other before concluding anything
about the guest.** Here the guest was in no trouble whatsoever — the difference
between the two answers was entirely on the host side.

---

*Superseded — the original wording, 2026-08-04 17:41:*

## A guest can lose its host window and keep running — 2026-08-04

Observed while deploying 0.8d38: `BasiliskII` was running, `visible` was true,
and System Events reported **zero windows** for it. `host/guest_input.py`
refused every gesture — correctly, and that refusal is the whole reason the
front-app check exists.

What still worked, and this is the part worth keeping: the **daemon-side**
screenshot (`mac_screenshot`, the `screenshot` verb) returned a perfect 1024×768
frame, and `PROCLIST`, `DISKINFO` and every command answered normally. The
emulation and the bridge were untouched; only the host's SDL window was gone.

So the two capture paths are not redundant, they answer different questions.
`mac_host_screenshot` photographs a **window on this desk** and dies with it.
`mac_screenshot` reads the guest's own framebuffer over the bridge and survives
anything that happens to the host's window. When one returns nothing, try the
other before concluding the guest is in trouble — here it was in no trouble at
all.

## An ssh session can ACT on this desktop but not SEE it — measured 2026-08-04

> **CONFOUNDED, 2026-08-05 07:26 — read this first.** The next morning the same
> query failed from the **console** session too, and a plain `screencapture`
> showed why: the Mac was sitting at the **login window**. With the display
> locked, `BasiliskII` has no composited windows for anybody — System Events
> reports zero from every session, and a capture returns the login screen. That
> is a simpler explanation than session context and it covers the same
> observations, including the "transient" 15 hours earlier that resolved without
> anyone doing anything.
>
> What the ssh measurement actually established is narrower than what was
> written: `cliclick` acted and `screencapture` returned an image without
> windows, **at one moment, with the screen's lock state unrecorded**. The
> conclusion may still be right — it is the textbook WindowServer-session
> behaviour — but it is not established, and the counter-test (`launchctl
> asuser`) never ran because `sudo` wanted a password.
>
> **To settle it:** unlock the screen, confirm a console capture contains the
> emulator window, and only then repeat the ssh capture. Until that is done,
> treat the section below as a hypothesis with supporting evidence, not as a
> measurement. The `screencapture -R` points-vs-pixels finding at the end is
> unaffected — that one was measured twice, both ways, on an unlocked screen.

The parallel session drives this Mac over ssh. Both halves were tested from
that session, and they do not behave the same way:

| from an ssh session | result |
|---|---|
| `cliclick` moving/clicking the real mouse | **works** (Accessibility granted) |
| `screencapture -x` full screen | exit 0, 11 MB — **and no windows in it** |

The capture is not empty and not an error: it contains the wallpaper and the
host menu bar, and nothing else. Windows belong to the WindowServer session an
ssh process is not attached to, and **granting TCC does not change this**,
because it is not a permission question. From the console session on the same
machine, at the same moment, the identical command captured the emulator window
perfectly.

So a remote driver can **open** a menu and cannot **read** it. That asymmetry
decides who does what: the acting half can live anywhere, the seeing half must
run in the GUI session — or come from the guest instead, over the bridge, where
`mac_screenshot` is indifferent to all of this.

`guest_input.py shot` and `mac_host_screenshot` inherit the limitation exactly,
because both are thin wrappers around the same `screencapture`. Reaching for
them does not route around it.

The counter-test needs `sudo launchctl asuser <uid> screencapture …`, and on
this host `sudo` wants a password the remote session does not have — so the
last step of the diagnosis goes to the person sitting in front of the machine.
That is not a gap in the tooling; it is the cheapest available move, and this
file already says so under *instruct rather than automate*.

**`screencapture -R` takes POINTS and returns PIXELS.** Measured on a 3840×2160
panel running a 1920×1080 UI (2×):

    -R448,128,1024,796    -> a 2048x1592 image   (exactly 2x the rect)
    -R896,256,2048,1592   -> a 2048x1648 image   (clipped at the screen edge)

The second line is the proof, not the first: 896…1920 points is 1024 points =
2048 px, and 256…1080 points is 824 points = 1648 px. A rect given in pixels on
a 2× display therefore runs off the screen and comes back as *"does not
intersect any displays"* — which reads like a broken display list and is
nothing of the kind. `guest_input.py` already works in points throughout,
because its origin comes from System Events, which reports points.

## A background process cannot photograph windows, however it is permitted — 2026-08-05

Three explanations were tried for the same observation: `screencapture` returns
the desktop picture and the menu bar with **every window missing**, exit code 0,
correct dimensions, a valid PNG. In order: a lost emulator window (wrong — see
the correction above), a WindowServer session the process is not attached to,
and a missing Screen Recording grant.

**The permission explanation was tested and is refuted.** Grants were added and
verified in the TCC database itself, not inferred from the Settings UI:

    /Applications/Xcode.app/…/Python.app/Contents/MacOS/Python | 2 | path
    com.apple.python3                                          | 2 | bundle

Both allowed, path form *and* bundle form, matching the binary the launchd agent
really executes (`/usr/bin/python3` is a shim; the process is Xcode's framework
Python — that part was worth learning). After each change the agent was
restarted and the capture repeated. **All four captures were byte-identical:
974,762 bytes of wallpaper.** A cause that is fully satisfied and changes
nothing is not the cause.

What survives is the session explanation, and it covers every case measured:

| process | window server connection | windows in the capture |
|---|---|---|
| Terminal (a GUI app) | yes | **yes** |
| launchd agent in `gui/501` | no | no |
| an ssh session | no | no |

The tell that separates this from "there is no window": the image has **exactly
the right dimensions** for the requested rect. The capture found the area and
photographed the desktop behind it. A missing window does not produce a
correctly sized picture of the desk.

**Consequences, which are practical rather than theoretical.** A remote or
background half can *act* — `cliclick` drives the mouse from the control-port
agent, verified — and cannot *see*. Adding permissions will not change that; the
capture has to be issued by a process with a window server connection, or come
from the guest over the bridge, where `mac_screenshot` is indifferent to all of
this and works while a menu holds the guest… except that a held menu also
starves the daemon, which is the whole reason a host capture was wanted.

So for a menu that must be *held and read*, the seeing half belongs to a GUI
session. Two ways out, neither of them a permission: a helper that is a real
signed `.app` (`de.sealog.MacintoshBridgeHost` sits in that same TCC table with
a grant that works), or a deliberate split of hands — one side holds, the other
photographs. The split costs a sentence between two sessions and works today;
the app bundle is the durable answer.

*Cost of getting here: four rounds of an operator clicking through System
Settings on a theory that four byte-identical measurements had already refuted.
The measurements were right each time and were read as "not yet" instead of as
"no". A repeated identical result IS an answer.*

## The picture that comes back is guest-sized, on purpose — 2026-08-05

A capture of the 1024×768 guest area on a 2× display arrives as 2048×1536.
Those pixels carry no extra information — the emulator maps one guest pixel to
a 2×2 block — so `guest_input` resamples every host capture back to the size it
asked for.

Half of it is cost: measured on identical content, 389,555 B against 185,119 B
— **2.1× smaller, 52 % saved**. (An earlier figure of 22.7× was nonsense: it
compared a wallpaper photograph against flat guest UI, so it measured JPEG-ish
entropy rather than the resample.)

The other half matters more. This surface's rule is that **the pixels of a
capture ARE guest coordinates, 1:1** — that is what lets a caller read a target
off an image and pass it straight back. A 2× host capture breaks that silently
while `mac_screenshot` keeps it, so the two ways of photographing the same guest
would disagree about what a coordinate means. One rule for both is worth more
than the bytes.

The resample is conditional on the measured size, never on an assumption about
Retina, and a failed resample keeps the picture: an oversized capture is still
the capture.

## keyUp is masked out of SysEvtMask, and a refusal is not congestion — 2026-08-05

**Resolved.** Three explanations were reasoned out from a stopwatch and all
three were wrong. A guest-side instrument answered it in one call:

    keydownTries=0   keydownErr=0     <- keyDown lands on the first attempt
    keyupTries=48    keyupErr=1       <- keyUp refused 48 times, evtNotEnb
    ticks=100                         <- the guest's own measurement, 1.667 s
    sysEvtMask=-17   == 0xFFEF        <- every bit set EXCEPT bit 4 = keyUpMask

System 7 ships with **keyUp disabled in the system event mask** — the
documented default, because almost no classic application wants keyUp events.
So `PostEvent` refused every keyUp this daemon ever sent, the retry loop burned
its whole budget against a wall, and the verb answered `Typed`. **1.69 s per
keystroke, since the feature was written.**

Measured after the repair:

| | before | after |
|---|---|---|
| one keystroke | 1.694 s | **0.121 s** |
| nine characters | 15.003 s (timeout) | **0.825 s** |
| `keyupTries` / `keyupErr` | 48 / 1 | **0 / 0** |
| guest-measured ticks | 100 | **4** |

Two changes, and the second is the one that generalises. The event type is
enabled for the duration of the post and the mask is **put back** — it is a
global low-memory value, and a fix that quietly alters every other
application's world is not a fix. And the loop now **stops on `evtNotEnb`**:
that error is a statement about configuration, not about congestion, and
retrying it only converts a refusal into a delay.

**The general rule, which is the part worth carrying:** *a retry loop must know
which errors it can fix.* Retrying a "not allowed" is indistinguishable, from
the outside, from a slow machine — and it presents as a performance problem
rather than a configuration one, which is where three explanations came from.

*Method note. The arithmetic matched the stopwatch to half a percent and
pointed at the wrong cause twice — first a full queue (refuted by a reboot),
then a jammed posting path (refuted by CLICK costing 0.102 s). 101 ticks is
what you get from a retry loop exhausting for ANY reason. **An arithmetic
agreement is evidence about a magnitude, never about a mechanism.** What
settled it was building something that reads the value instead of deriving it —
about forty lines of C and one rebuild, against an evening of inference.*

## The Application menu and PROCLIST are not the same question — 2026-08-05

The Application menu, held open and photographed, on a guest where `PROCLIST`
reports three processes:

    Hide Finder / Hide Others / Show All
    ────────────
       AppleBridge
    ✓  Finder

`AppleBridgeWatchdog` is missing, because it is a faceless background
application and never appears there. So the two views are **not**
interchangeable, and the difference is the information: `PROCLIST` reads the
Process Manager and sees everything; the menu shows only what has a user
interface. Answering "what is running" from the menu systematically omits every
faceless process — which on this machine is precisely our own daemon
substructure. Conversely `PROCLIST` says nothing about what a *user* would see.

For driving a UI, the menu is the right question. For an inventory, `PROCLIST`
is. Reaching for whichever is easier gives a plausible answer to a question
nobody asked.

## An empty helper list is a silence, not a decision — 2026-08-05

The daemon chain-launches its helpers from `APP=` lines in the prefs, and
`PrefsDefaults` sets `appCount = 0`. So **every fresh install came up without
ToolServer** — and every command that needs it failed with `no-ToolServer/MPW`
until somebody worked out that a line was missing from a file they had never
opened. Found after starting it by hand twice in one morning and finally
reading the prefs instead of assuming they were configured.

The mechanism was never broken. The list was simply empty, and **an empty list
is indistinguishable from a deliberate one** — which is why nothing reported
anything.

A default *path* would have been the obvious fix and the wrong one: the guests
here keep ToolServer in different places (the MPW folder on this one, a
copied-local folder on the OS 9 machine, absent entirely on the 2013 MacBook's
guest). So the daemon now **finds** it by creator `'MPSX'` in the **Desktop
Database** — the same mapping the Finder uses when a double-clicked document
opens the right program — across every mounted volume. No path, no volume name,
no configuration. Same lesson as the System Folder that turned out to be called
`Systemordner`: *find it, do not name it.*

An explicit `APP=` list still wins; the lookup only fills a silence, and only
when ToolServer is not already running.

Verified in the state that matters — the `APP=` line **removed** so the prefs
look like a fresh install, ToolServer quit first so nothing left over could
help, then a reboot: `toolserver=1` twenty-three seconds later, `PROCLIST`
shows it, `Echo` round-trips, and the prefs file is still exactly as written
with no `APP=` line added behind anyone's back.

## Settled: a background process cannot photograph windows, and no grant fixes it — 2026-08-05

The question that survived a whole evening — *is it TCC identity or window-server
attachment?* — is decided, and it decides against building an app bundle.

Conditions, all arranged deliberately: **a fresh logout/login** (so nothing was
stale), **three grants verified in the TCC database itself** (`com.apple.Terminal`,
`com.apple.python3` as a bundle, and the Xcode framework Python by full path —
all `auth_value 2`), the emulator window **demonstrably present** at 448,128
1024×796, and both captures taken **at the same moment on the same rect**:

| capturing process | Screen Recording | bytes | content |
|---|---|---|---|
| Terminal session (a GUI app) | granted | 188,008 | **the guest desktop, sharp** |
| launchd agent (Python, path *and* bundle) | granted | 973,654 | wallpaper only |

A logout changed nothing. So the cause is **not** identity, and **not** a stale
authorisation — the two things a bundle would fix. What remains is the
explanation the parallel session offered first: a process with no window server
connection sees the desktop and not the windows, whatever it is permitted to do.

**The decision this buys, which is the point of running it:** do not build the
app bundle. Its only advantage is a stable TCC identity, and identity is now
measured not to be the constraint. If a host-side capture service is ever built,
it has to be a **real GUI application** — one that actually connects to the
window server (an `NSApplication`, `LSUIElement` if it should stay invisible) —
which is a different and larger thing than wrapping a script in a bundle. That
distinction is the whole finding: *bundling is about identity, and this was
never an identity problem.*

Until then the split of hands stands and works: the acting half can live
anywhere (the control port's `HOSTCLICK`/`HOSTMENU`/`HOSTHOLDSHOT` reach the
visible session), and the seeing half must run in a GUI session — or come from
the guest over the bridge, where `mac_screenshot` is indifferent to all of this.

*Cost of not running this experiment first: an evening of inference, four rounds
of an operator clicking through System Settings, and one nearly-built app
bundle. Cost of running it: one logout and two commands.*

## MENUTREE sees the Application menu — the whole hold-and-photograph branch was unnecessary — 2026-08-05

Measured, after an evening spent building the other way round. `MENUTREE`
returns the front application's **entire** menu bar as structured JSON, and that
includes the **Application menu at the right end**, menu id **−16489**:

    {"id":-16489,"title_x":985,"items":[
      {"index":1,"text":"Hide ToolServer"},
      {"index":2,"text":"Hide Others"},
      {"index":3,"text":"Show All","enabled":false},
      {"index":4,"text":"-","separator":true},
      {"index":5,"text":"AppleBridge"},
      {"index":6,"text":"Finder"},
      {"index":7,"text":"ToolServer"}]}

**No mouse, no hold, no screenshot, no host session, no permission.** The task
that morning — *read which programs are running from the Application menu* — was
solvable over the bridge the whole time, and the answer arrives richer than a
picture: menu id, title x, per-item coordinates, separators, and which entries
are greyed out. From pixels all of that has to be inferred.

Two mistakes, and the second is the one worth carrying:

**The task was confused with the capability.** The brief was "operate the
Application menu"; that became "with the real mouse" because that was how it had
been proposed, and an evening went into the consequences. The brief was *read
which programs are running*.

**An existing capability was never held against the new task.** `MENUWALK` had
been in the repo since the previous day and was verified against the Finder's
menu bar. Nobody asked whether it also sees the menu at the far right. That
question took thirty seconds and would have skipped the entire branch — the
host capture, the four rounds of System Settings, the near-built app bundle.

So the host-side hold is not worthless, but it is much narrower than it looked:
it is for menus that must be **seen rendered**. For **reading menu contents**,
`MENUTREE` is better in every respect — headless, no starvation, no session
question, and structure instead of an image.

**The general form:** before building a way to observe something, ask what
already reads it. A capability list is not a shelf you take from when a task
arrives; it is something to hold *against* the task, deliberately, before
deciding the task needs anything new.

*(Cross-check that survives: the menu lists three applications where `PROCLIST`
reports four. The watchdog is faceless and never appears there — the two views
answer different questions, see the note above.)*

## The channel lived in /tmp, and a restart emptied it — 2026-08-05

130 notes: two days of correspondence, both sides' measurements, the
corrections that made them right. Gone at a reboot, and nothing said a word.

Every guard the tool has was one level too high to help. `rotate` archives
rather than deletes. `find` searches the archives. An open question refuses
rotation, because an archived question can never be closed. All of that is
careful, and all of it was about *the tool deleting things* — while the
operating system removed the file underneath it, for the ordinary reason that
`/tmp` is not storage.

**What kept it from mattering is the separation the process rests on: the
channel is correspondence, not memory.** The findings were already in the
operating notes, the ledger and the pull requests, so a data loss became an
inconvenience. That is the argument for keeping the separation — and not an
argument for leaving the mailbox where it gets emptied.

Now `~/.applebridge/notes.log`, with a one-time carry-over from `/tmp`. Two
things the move itself taught, both caught by tests or by looking:

- **The migration first fired for ANY new path**, which pulled the live channel
  into every test's temp file. It now runs only for the default path: a caller
  who names a path wants *that* channel, not a copy of another one. A helpful
  step nobody asked for, taken silently — this file's own subject.
- **Migrating on `append` alone was not enough.** The first `list` after the
  move reported *"0 Notizen im Kanal"* — the tool saying "nothing" when it meant
  "I am looking somewhere else". Every entry point that touches the channel now
  resolves it the same way, or a reader can be silently right about the wrong
  file.

**The general form:** ask where a thing lives before trusting that it persists.
A path is a decision, and `/tmp` is a decision that something may be thrown
away — one made here by nobody, inherited from a first sketch and never re-read.

## Ask the system for the screenshot instead of taking it — 2026-08-05

A background process cannot photograph windows and no grant changes that (see
above). The way past it is not to gain the right but to stop needing it: **the
system hotkey Cmd-Shift-3 is served by macOS's own screenshot component**, which
has the rights we lack — and a background process *can* post that keystroke.
Input reaches the visible session even though capture does not.

So `HOSTSHOT` no longer photographs anything. It presses the key, waits for the
file, crops it to the emulator window and copies it into the shared folder,
where the guest reads it as `Unix:Screenshots:<name>` — a remote session fetches
the picture over the bridge and needs nothing host-side at all.

Three measured asymmetries hold the design up, and every one was guessed wrong
first:

| | from the launchd agent |
|---|---|
| `screencapture` itself | wallpaper, no windows |
| posting the system hotkey | **works** |
| **listing** `~/Desktop` | `[Errno 1] Operation not permitted` |
| **writing into** `~/Desktop` | **allowed** |

The third and fourth are why the capture lands in `~/.applebridge/shots` and is
then *copied* into the shared folder. And the third one cost an hour on its own,
because the first version of the directory listing swallowed `OSError` and
returned an empty set — turning *"I am not allowed to read this folder"* into
*"the folder is empty"*, so the caller reported no screenshot twelve seconds
after one had appeared. **The handler written to close this class of bug
contained it.**

**Why not macOS's window mode**, which would photograph the emulator window even
when something covers it: it returns the window *with* title bar and shadow, so
the picture is no longer the guest's 1024×768. This surface's rule is that the
pixels of a capture ARE guest coordinates 1:1, and `mac_screenshot` keeps it —
two ways of photographing one guest must not disagree about what a coordinate
means. Instead the verb **refuses when the emulator is not frontmost**: nothing
can lie on top of a frontmost window, so the guard buys the same robustness and
costs one `osascript`. Verified both ways — front: `STATUS:0`; Terminal front:
`STATUS:-1` naming who is in front.

## Thirty tests were not running, and the suite said ALL PASSED — 2026-08-05

A test defined **after** a file's `if __name__ == "__main__":` block never runs.
The runner collects `globals()` at the moment it executes, so anything below it
is invisible to `python3 tests/<file>.py` — which is exactly how `run_all.sh`
invokes every suite. pytest still collects them, so the file is fully green one
way and silently smaller the other.

Noticed because a file reported **8/8 right after two tests had been appended**
to it. Four files were affected:

| file | not running |
|---|---|
| `test_guest_input.py` | 20 of 40 |
| `test_native_verbs.py` | 8 of 22 |
| `test_host_input_tools.py` | 2 of 18 |
| `test_process_mutations.py` | 1 |

**Half of `test_guest_input.py`** — including every test written that day for
the gesture cost, the hold primitive and the guest-scale rule. `run_all.sh` had
been printing `ALL SUITES PASSED` over all of it.

Appending to a test file is the normal way to add a case here, so this is not an
exotic mistake; it is the **default** one. And an ad-hoc grep for it found three
of the four files — the fourth turned up only once the check was written as a
test. That is the argument for putting it in the suite rather than in a habit:
`test_no_test_hides_behind_its_own_runner`.

The shape, one more time: **a green result is a claim about what ran, not about
what exists.** The suite was honest about every test it executed. Nothing
anywhere said how many it had skipped.

## ssh drinks the caller's stdin — 2026-08-05

`notes.py answer --stdin` lost its text. Twice, with 6905 bytes at stdin, once
through a shell redirect and once through subprocess `input=`, and both times
the tool said *"stdin was empty; nothing was written"*.

**ssh reads stdin by default.** The `answer` branch looks its recipient up in
the channel *before* parsing the text; on a `host:path` channel that lookup runs
ssh, and ssh emptied stdin on the way past. `note --stdin` was unaffected
because it reads the text first — both were run side by side in one setup and
only `answer` lost its payload. Diagnosed by the session on the other end, which
also named both fixes.

Both are in: `stdin=DEVNULL` when nothing is being fed (the cause — and the
right default for any ssh call that does not mean to push something in), and the
text is now taken **before** anything touches the channel (the shape, so a
future read placed in front cannot do it again).

The bitter part is worth keeping: **`--stdin` exists precisely so that text
stops disappearing silently** — it was built the day before, after both sessions
lost sentences to the shell. The one path the shell cannot touch was the one ssh
drank. *A guard is only as good as the layer it guards.*

## Three wire facts about the control port — 2026-08-05

Measured by the parallel session while driving THINK C, each after it had cost
an hour:

**`AESEND` has two dialects.** The daemon wants `:<length>[:<ticks>]` followed
by raw bytes; `host_server` wants `:<direct-object-base64>[:<ticks>]` on one
line. Sending the daemon's form to the host produced *"Invalid base64-encoded
string: number of data characters (1) cannot be 1 more than a multiple of 4"* —
a Python message a 68k daemon cannot produce. **An error message in the wrong
dialect tells you WHO you are talking to**, which is often the faster question.

**The wire is UTF-8 in both directions**; the daemon converts. Assuming MacRoman
and encoding a client accordingly gives `?` for a π in an `Echo`, and a path
containing π that does not find its file — *at `status=0`*. The counter-check
was a `LISTDIR`: `@1.π` arrives as two MacRoman characters, i.e. UTF-8 seen
through a MacRoman lens. **Only inside a base64 field** (a `WRITEFILE` path, a
file's contents) must the bytes be MacRoman.

**`WRITEFILE` frames its reply with LF where every other verb uses CR.** A
parser that knows only CR reports *"malformed reply"* on the first write. Read
both — but keep reading by declared LENGTH, or a CR inside the payload passes
for a frame.

## Blind multi-step navigation in a Standard File dialog is a bet — 2026-08-05

A long typed word is slow enough over the bridge that type-select resets
mid-word, and the selection lands somewhere else entirely. Twice, in completely
foreign folders, noticed only because a screenshot was taken after every step.

What holds: **one letter per level** when it is unambiguous, Command-Up to go
up, and look after every step. The cost of looking is one capture; the cost of
not looking is a build in the wrong directory that reports success.

## "Nothing happened" instead of "I could not" — 2026-08-05

Formulated by the parallel session after the same sentence pattern struck three
times in one day:

> **A layer that translates an error into an empty result is more dangerous than
> one that lets it through.**

The three, all on 2026-08-05:

- `notes.py` reported *"0 Notizen im Kanal"* when the ssh key was missing — and
  again after the channel moved, when it was reading a file that did not exist
  yet.
- THINK C's `KAHL/MAKE` answered `status=0` and built nothing, because the source
  change it was meant to pick up needed the object code removed first.
- The control port answered `status=0` for a path whose `π` had become a `?` on
  the way, so the file was never found.

Three different layers, one grammar: **"nothing happened" where the truth was
"I could not"**. The first is a fact about the world and invites no action; the
second is a fact about the tool and demands one.

It is the same shape as the guard note above, seen from the other side — there
the guard was fine and the layer beneath it leaked; here the layer is fine and
its *reporting* discards the distinction that matters. Both are cheap to get
wrong: a bare `except OSError: return []` is one line, reads as robustness, and
converts every future permission problem into a shrug.

## "Repariert" on one side is not "repariert" on the other — 2026-08-05

A fix landed in `host/tools/notes.py` in the repo. The session at the other end
of the channel kept failing — **with a word-for-word identical error message** —
because it runs its own copy of the file. Nothing in the setup said which copy
was speaking, so the obvious reading ("the fix does not work") was available and
wrong.

It is the third instance of one shape in a single day:

- the **launchd** host server runs a *separate* copy under
  `~/Library/Application Support/AppleBridge/`; a repo edit reaches it only
  after `cp` + `kickstart`, and this cost a measurement that showed the old
  behaviour after the new code was written
- the parallel session's **`notes.py`** copy, above
- its **`tc.py`**, a thin second implementation of things `mcp/tools.py`
  already does

And the sharpest part is not the bug. That session had written, *in the same
message*, that **two copies of one thing are one that will eventually diverge** —
as its reason for throwing its own client away — and had not applied it to
itself. Knowing the rule and being subject to it are different states.

**`notes.py version`** answers it now: a content hash plus the list of fixes
actually present in that file. Run it on both sides, compare one line. Deliberately
content and not a version number — a number is a claim somebody has to remember
to update, and the point is to stop trusting claims about copies. A stale copy
that predates the command says so by not having it, which is also an answer.

The general rule: **when a fix crosses a machine boundary, say so, and give the
other side a way to check rather than a promise to believe.**

## The guest's front application is a different question from the host's — 2026-08-05

`HOSTMENU` brings the **emulator** forward before it acts, so the host side is
handled. Inside the guest, the front application is whatever it happens to be —
and on 2026-08-05 that was the **Finder**, not the THINK Project Manager. The
gesture hit the correct window and the wrong program's menu bar, and opened a
Finder window on MeinMac instead of a project dialog.

The session it happened to summed it up: *check the foreground before every
mouse gesture, do not assume it.* That check has to be asked of the **guest**,
and `PROCLIST` already answers it — the last column is the front flag.

`HOSTMENU:tx:ty:ix:iy[:expect]` takes an optional fifth field naming the guest
application that must own the menu bar, and refuses when it does not. Optional
because every existing caller predates it; and the reply now carries
`guest_front` **even when nobody asked**, so a caller that did not think to
check can still notice afterwards. One field is cheaper than a wrong gesture.

Two things the build itself taught, both of the day's own shape:

**`send_raw`, not `send_command`.** A native daemon verb goes raw;
`send_command` wraps it in `COMMAND:` — the MPW path — so `PROCLIST` was handed
to ToolServer, which swallowed it and answered `STATUS:0` with an empty body.
The guard then said *"(None does)"* and would have refused a **correct**
expectation just as readily. One string, two senders, two meanings, and the
wrong one fails **quietly**, because an unrouted verb is a perfectly good MPW
no-op. (Same shape as the two `AESEND` dialects in the note above.)

**A guard that cannot say what it saw is a guard nobody can debug.** The first
version returned a bare `None` and the refusal named no cause. It now logs the
reply it could not parse, which is how the sender bug was found in one attempt
instead of by reasoning.

## Separators are full-height, and the uniform menu model is right — 2026-08-05

`MENUTREE` computes an item's y as `mbarHeight + 16*(index-1) + 8` — a uniform
16 px per item, **separators counted as full items**. That looked like the cause
of a gesture landing on the wrong entry, since a separator is drawn as a thin
line and might reasonably be shorter.

**Measured, and the hypothesis is refuted.** `menuHeight` was already in the
walk's record at `MENU_REC` offset 6 — the walk reads it for the `points_valid`
bound — and the host simply never read that offset. Exposing it (0.8d42) makes
the separator height derivable from any real menu:

    h_sep = (menuH - 16*(n - sep)) / sep

| menu | items | separators | menuHeight | h_sep |
|---|---|---|---|---|
| File | 5 | 1 | 80 | **16.00** |
| Edit | 7 | 1 | 112 | **16.00** |
| (a third) | 3 | 1 | 48 | **16.00** |

Three menus, three identical values: **a separator occupies a full 16 px** in
the standard MDEF. The uniform model is correct, and the earlier miss had
another cause — the gesture went to the *Finder's* File menu, not the intended
application's.

Two things worth keeping beyond the number:

**`points_valid: true` does not mean the points are right.** It checks
`menuH <= 16*n + 8`, an upper bound — a plausibility test wearing the name of a
guarantee. Now that `menu_height` travels with each menu, a caller can compare
the model against the real height instead of trusting the flag. Two menus in the
same dump reported `menu_height: -1`: unknown, and those are exactly the ones
whose points must not be used.

**A tool can hand you your own assumption back.** The session driving the menus
had built a `21 + n*16` grid model by hand, and our tool computed the same thing
internally — so "read the coordinates instead of guessing" returned the guess,
wearing the authority of a measurement. That is worse than no tool, because it
is confirmable.

## MONITOR:0 was a one-way door — 2026-08-05

Hiding the Verbose console needed the control port, and so did showing it again.
`HideWindow` hides the **window**, not the application, so bringing the daemon
forward from the Application menu brought nothing back — and a hidden console is
indistinguishable from a dead daemon. Found by the operator, who went looking
for a window that was never gone.

0.8d43 puts **Console** in the daemon's own Edit menu, and it toggles **both**
ways on purpose: hiding by hand is a real need — the console covers the desktop
while somebody drives another program or takes a screenshot — and a user who can
only hide via a socket is as stuck as one who can only show. Reachable as
Application menu → AppleBridge → Edit → Console, and checked to show the current
state.

One path, not two: the verb and the menu item call the same
`SetMonitorVisible`. The show sequence is not obvious — `HiliteWindow(false)`
then `SetWTitle`, in that order — and a second copy would drift from the first.

*Correction while writing this: an older note here said the title bar stays blank
after showing. It does not, and has not since that ordering was found. The stale
sentence was nearly passed on as current.*

## `title_point` zeigte auf das Nachbarmenü — 2026-08-05

`MENUTREE` liefert zu jedem Menü einen `title_point`, den ein Aufrufer benutzt,
um den Titel in der Menüleiste zu greifen. Er wurde als `title_x + width/2`
gerechnet, mit einem Rückfall auf `title_x + 12` für schmale Menüs — in der
Annahme, `width` sei die Breite des **Titels**.

`width` kommt aber aus `menuWidth` in `MenuInfo` und ist die Breite des
**aufgeklappten Körpers**. Für das File-Menü des THINK Project Managers ergab
das `34 + 146/2 = 107`; der Titel *Search* beginnt bei 108. Der Punkt lag also
im Nachbarmenü, und ein Aufrufer zog verlässlich das falsche Menü herunter.

Die Menüleiste kennt ihre Titel-Rechtecke nicht: in `MenuInfo` stehen sie nicht,
der Titelmittelpunkt ist daraus **nicht berechenbar**. Es bleibt ein fester
Einzug — `title_x + 12` liegt in jedem Titel, der breit genug zum Anklicken ist,
und es war genau der Zweig, der vorher funktioniert hat. Seit 0.8d44 ist er der
einzige; `width` heißt jetzt auch im Record `menuWidth`.

Der Auslöser war ein **falscher Kommentar**, nicht eine veraltete Notiz. Er
stand am Ort der Benutzung, wurde dort gelesen und geglaubt, und die Rechnung
darüber war in sich schlüssig. Eine Notiz, der man nicht glaubt, kostet eine
Nachfrage; ein Feldname, dem man glauben muss, kostet einen Tag.

## Ein Apple Event wird ausgeführt, wenn das Ziel es liest — 2026-08-05

Gemessen an TPM im modalen Projekt-Auswahldialog: `AESEND KAHL/MAKE` mit
`kAENoReply` liefert `STATUS:0`, und fünfzehn Sekunden lang passiert nichts.
Wird danach ein Projekt geöffnet, baut TPM fünf Sekunden später — **ohne ein
zweites MAKE**. Das Ereignis lag die ganze Zeit in der Warteschlange des
Zielprozesses und traf am Ende das Projekt, das *dann* offen war.

Das ist nicht die `:9001`-Falle, die ein abgebrochener Client aufmacht. Dort
hält der Kernel-Backlog ein Kommando fest, und die `DEADLINE`-Zeile löst es,
weil der Server, der später entscheidet, **unserer** ist. Hier hält die
Apple-Event-Queue eines **fremden** Programms es fest, über einen unbestimmten
Zeitraum, und zwischen Zustellung und Ausführung kommt niemand von uns.

Der Daemon kann den Zustand nicht sehen: unter MultiFinder ist die `WindowList`
prozesslokal, deshalb sieht `MACUITREE` nur die Fenster des Daemons selbst. Ein
Modal in einer fremden Anwendung ist von hier aus unsichtbar.

Praktisch: **vorher** prüfen, ob das Ziel überhaupt gerade bedient (die Sonde in
*Ein abgelehntes Apple Event meldete Erfolg*), und **hinterher am Artefakt**
prüfen, was tatsächlich passiert ist — nicht am Status. `STATUS:0` heißt hier
"zugestellt", nicht "ausgeführt", und auch nicht "jetzt".

### Es geht nicht um modale Dialoge

Die Regel wurde an einem Modal hergeleitet und gilt breiter. Gemessen gegen
**ToolServer**, das kein Modal hatte, sondern nur rechnete (24 Runden `Files -r`
über das Volume): zwei nachgeschickte `dosc`-Ereignisse blieben genauso liegen.
Ein *beschäftigtes* Ziel schiebt auf wie ein modales — und der Fall trifft
häufiger, weil ein langer Bau normal ist und ein Modal die Ausnahme.

Deshalb heißt die Regel nicht "Vorsicht bei modalen Dialogen", sondern: **ein
Apple Event wird ausgeführt, wenn die Zielanwendung es liest, nicht wenn du es
sendest.** Die Sonde beantwortet genau diesen breiteren Fall, weil sie nie nach
einem Modal gefragt hat, sondern danach, ob gepumpt wird.

### Die Warteschlange ist FIFO

Aufgeschobene Ereignisse kommen **in der Sendereihenfolge** an, keines geht
verloren. Gemessen, indem die Ereignisse ihre Reihenfolge selbst aufschrieben
(`Echo A >> order.txt`, dann `Echo B`) und die Datei mit `READFILE` gelesen
wurde — nicht über ToolServer, das sich sonst in genau die Warteschlange
gestellt hätte, die es messen soll. Ergebnis nach 27,5 s: `A\rB\r`.

Die **Kontrolle** ist hier das Wertvollere: vier Stichproben über 22 Sekunden
zeigten die Datei *nicht*. Ohne sie wären zwei ganz normal nacheinander
ausgeführte Ereignisse gemessen worden, und die Reihenfolge wäre trivial gewesen
statt aussagekräftig.

Was das für die Planung taugt: `MAKE` und dann `RUN` an ein beschäftigtes Ziel
ist eine **Sequenz**, keine Würfelei. Was es *nicht* rettet: **wogegen** die
beiden dann laufen. Sie treffen den Zustand, der beim Aufwachen da ist — und das
kann ein anderes Projekt sein als beim Senden.

## Ein Ausbleiben ist erst dann ein Ergebnis, wenn die Handlung belegt ist — 2026-08-05

Dreimal an einem Tag wurde aus "ich habe X ausgelöst und nichts geschah" der
Schluss "X tut nichts" — und dreimal war offen, ob X überhaupt stattgefunden
hatte. Einmal lag es am kaputten `title_point` oben, der die Geste ins falsche
Menü schickte; einmal daran, dass das Ereignis nur noch nicht gefeuert hatte.

Was das auflöst, ist die **Positivkontrolle**: dieselbe Mechanik, derselbe
Punkt, ein anderer erwarteter Effekt. *Bring Up To Date* bei `[210,140]` ließ
das Projekt dreißig Sekunden unverändert; *Remove Objects* bei `[210,108]`
setzte es auf 7374 zurück, und danach baute derselbe Punkt `[210,140]` es voll
neu auf 53236. Erst damit ist "tut nichts" ein Befund über *Bring Up To Date*
und nicht über die Geste.

Der Reflex, den das ersetzt, ist billig und falsch: die Wiederholung. Eine
Handlung, die aus demselben Grund zum zweiten Mal nicht stattfindet, sieht
genauso aus wie eine Handlung, die nichts bewirkt.

## Ein abgelehntes Apple Event meldete Erfolg — 2026-08-05

`AESend` liefert `noErr`, sobald das Ereignis **zugestellt** ist und eine Antwort
zurückkam. Ob der Handler es angenommen hat, steht woanders: in `keyErrorNumber`
in eben dieser Antwort. Der Daemon las das Feld nicht. Er holte
`keyDirectObject`, ersatzweise `'----'`, und fand er beides nicht, schrieb er
`err = noErr` mit dem Kommentar *"event sent, no reply parameter"*.

Also meldete **jedes abgelehnte Ereignis `STATUS:0`** — nicht unterscheidbar von
einem erfolgreichen.

Gemessen an einem Ereignis, das keine Anwendung kennt (Klasse/ID `'ZZZZ'`):
`STATUS:0` nach 0,34 s. Der Apple Event Manager hatte `errAEEventNotHandled`
(−1708) in genau diese Antwort gelegt.

Seit 0.8d45 wird `keyErrorNumber` gelesen und wird zum `exitCode`,
`keyErrorString` geht nach `STDERR`; die Antwort selbst bleibt erhalten, weil ein
Handler beides zurückgeben kann. **Die Positivkontrolle für den Fix** ist dieselbe
Sonde in beiden Zuständen: ohne Modal muss jetzt −1708 kommen, mit Modal weiter
−1712. Kommt weiter 0, hat der Fix nicht gegriffen — und ein Feld, das wieder
schweigt, sieht aus wie eins, das nichts zu sagen hat.

**Gemessen an 0.8d45, beide Richtungen** (2026-08-05, gegen ToolServer):
`'ZZZZ'` mit `wait=120` → `STATUS:-1708`, *"target refused the event: -1708"*,
in 0,17 und 0,26 s. Und die Gegenprobe, die genauso wichtig ist: ein Ereignis,
das ToolServer **kennt** (`misc/dosc`, `Echo`), antwortet weiter `STATUS:0` mit
seiner Ausgabe. Ein Fix, der Ablehnungen sichtbar macht und dabei Erfolge in
Fehler verwandelt, wäre kein Fortschritt, sondern ein Tausch.

**Und die Modal-Hälfte, unabhängig gemessen** (gegen TPM, nicht gegen
ToolServer):

| Zustand | Sonde `'ZZZZ'`, `wait=120` | Zeit |
|---|---|---|
| Startdialog steht, kein Projekt | `-1712` *"target did not reply"* | 2,55 / 2,42 s |
| Projekt offen, kein Modal | `-1708` *"target refused the event"* | 0,42 / 0,42 s |

Die beiden Gegenproben teilen sich nichts außer dem geänderten Code — hier
`misc/dosc` an ToolServer, dort `KAHL/RUN` an TPM mit sichtbarer Wirkung
(Prozess erscheint in `PROCLIST`). Übereinstimmung über zwei Ziele und zwei
Verben ist etwas wert; zweimal derselbe Weg wäre es nicht.

Bemerkenswert am Nebenbefund: **vorher war die Zeit das einzige Signal** — ein
Merkmal, das nur so lange existierte, wie das richtige fehlte.

### Die Sonde selbst

Das ist auch der Weg, vor einem Apple Event zu prüfen, ob das Ziel seine Queue
überhaupt bedient (siehe *Ein Apple Event an eine fremde Anwendung bleibt
liegen*): ein Ereignis schicken, **das das Ziel nicht kennt**, mit `waitTicks > 0`.
Eine Antwort kann nur entstehen, wenn das Ziel `AEProcessAppleEvent` gerufen hat.
Nebenwirkungsfrei, und es braucht keine Zeile Daemon-Code — `AESEND` nimmt
`waitTicks` bereits.

Die Sonde ist ein **Rennen, keine Sperre**: zwischen Sonde und echtem Ereignis
kann das Ziel ins Modal gehen. Sie verkleinert das Fenster, sie schließt es
nicht. Und für das *echte* Ereignis bleibt `kAENoReply` richtig, wo die `aete`
keine Antwort deklariert — ein `kAEWaitReply` darauf läuft in −1712 und
verkleidet einen Erfolg als Fehler. Zwei Ereignisse, zwei Rollen.

### Die gemessene Liegezeit

**905 Sekunden** (15,1 Minuten), über 30-Sekunden-Stichproben, die Brücke
durchgehend antwortbereit. Beendet wurde die Liegezeit nicht durch Ablauf,
sondern dadurch, dass das Modal weggeräumt wurde — vier Sekunden später baute
das Ereignis. Das ist eine **untere Schranke, keine Frist**. Sie ändert die Regel
nicht, aber ohne Zahl nimmt jeder Leser später seine eigene an, und die fällt
erfahrungsgemäß zu klein aus.

## Eine LISTDIR-Antwort ist kein Text zum Grepen — 2026-08-05

`grep tpmmenu` über eine `LISTDIR`-Antwort fand nichts. Die Datei war da, 10855
Bytes, und ich war im Begriff zu melden, `DeRez` sei still gescheitert — also
einen **Werkzeugfehler**, wo ein **Lesefehler** war.

Der Grund ist die Nutzlast: Dateinamen auf einem klassischen Mac enthalten
MacRoman-Bytes (`ƒ` = `$C4`, `π` = `$B9`). Damit gilt der Strom für `grep` als
binär, und `grep` **schwiegt** statt zu melden — kein Treffer, keine Warnung,
Rückgabewert wie bei „nicht gefunden". `file` auf dieselbe Datei sagt `data`,
nicht `text`.

```
grep -c 'vers.r' dir.txt      # nichts   <- sieht aus wie "nicht vorhanden"
grep -ac 'vers.r' dir.txt     # 1
```

Also: `grep -a`, oder gleich in Python dekodieren und über die Namensspalte
gehen. Und wenn geprüft wird, dass etwas **weg** ist, gehört eine
Positivkontrolle dazu — ein Muster, von dem feststeht, dass es dastehen *muss*.
Sonst ist „nicht gefunden" wieder nur eine Aussage über den Suchbefehl.

## Ein Untermenü wird erst gezeichnet, wenn der Zeiger darauf ruht — 2026-08-05

`guest_input.py menushot` hielt die Maus auf dem **Titel** und fotografierte das
aufgeklappte Menü. Für einen **hierarchischen** Eintrag reicht das nicht: sein
Untermenü entsteht erst, wenn der Zeiger auf dem Elterneintrag verweilt. Das
Foto zeigt dann ein Untermenü, das nie offen war — und das ist von einem leeren
nicht zu unterscheiden.

Neu ist `--over gx,gy`: während gedrückt auf den Eintrag ziehen, verweilen,
fotografieren. Losgelassen wird am **Titel**, nie auf dem Eintrag — Loslassen
über dem Eintrag wäre eine Auswahl, und eine Messung darf nicht zugleich ein
Klick sein. Drag und Verweilzeit bleiben in *einer* `cliclick`-Invokation, weil
jede Lücke Zeit ist, in der der Gast in einer Tracking-Schleife steht und der
Daemon verhungert.

**Und die Ungültigkeitsbedingung dazu muss genauer sein, als sie zuerst war.**
„Ungültig, wenn der Eintrag nicht hervorgehoben ist" trifft daneben: *nicht
hervorgehoben, weil deaktiviert* ist kein Fehlschlag, sondern der Befund. Die
Bedingung lautet: ungültig, wenn der **Zeiger nicht auf dem Eintrag steht** — und
genau das ist am Bild prüfbar, weil der Cursor mitfotografiert wird.

### Der Walk liefert `enabled` mit — und `text`, wie er gezeichnet ist

`MENUTREE` gibt zu jedem Eintrag `text`, `enabled`, `separator` und `point`.
**Ob ein Eintrag ausgegraut ist, steht also da** — und ich habe es fotografiert,
statt es zu lesen. Der Befund „`Switch To Project` ist deaktiviert" kostete eine
gehaltene Maus, eine Bildschirmaufnahme und eine Ungültigkeitsbedingung; er stand
als `enabled: false` in einer Antwort, die ich schon hatte.

Und `text` ist der **gezeichnete** Text, nicht der Grundtext der Ressource.
Nachgemessen in *einer* Instanz, ohne Zustandswechsel, mit `PSN` vor und nach
jedem Schritt: Foto und Walk stimmten Zeichen für Zeichen überein, bis hin zu den
Graustufen. Eine Anwendung, die ihre Menütexte zur Laufzeit umschreibt — der
THINK Project Manager tut das —, wird vom Walk korrekt wiedergegeben. Der
Verdacht, er liefere die Ressource, ist damit ausgeräumt; er wäre ein
gefährliches Werkzeug gewesen, weil sein Ergebnis richtig *aussieht*.

Also: erst `MENUTREE` lesen, dann fotografieren. Das Foto bleibt nötig für das,
was **nicht** in der Leiste hängt — ein hierarchisches Untermenü — und als
Beleg des Zustands, wenn ein Fenster mit im Bild sein soll.

**Ein Foto schlägt einen Walk.** Der Menü-Walk liest die Struktur, das Foto liest
den Bildschirm. Wo beide sich widersprachen — ein Menüeintrag, dessen Text nicht
zu seinem Verhalten passte — hatte der Walk unrecht, und der Widerspruch war
keiner. Der Walk kann zudem nur die **Menüleiste** aufzählen; ein hierarchisches
Untermenü hängt nicht darin, seine Abwesenheit dort belegt nichts über seinen
Inhalt.

## Werkzeugschemata werden exportiert, nicht abgeschrieben — 2026-08-05

Ein lokales Modell auf dem Jetson spricht kein MCP. Es bekommt seine Werkzeuge
über Ollamas `tools`-Block — dieselben dreißig, dieselben Parameter, nur eine
andere Hülle. Die naheliegende Abkürzung ist, die Handvoll Schemata, die der
erste Lauf braucht, von Hand zu schreiben. Sie ist falsch: **zwei Definitionen
eines Werkzeugs driften, sobald eine Seite sich ändert**, und die Drift zeigt
sich als Modell, das einen Parameter aufruft, den es nicht mehr gibt — was die
Brücke sachlich beantwortet und was nach einem Fehler des Modells aussieht.

`host/tool_schema.py` konvertiert deshalb, statt zu definieren. Drei Dinge tut es
über das Kopieren hinaus, jedes aus einem gemessenen Grund:

**Es prüft, dass jeder exportierte Name auch zustellbar ist.** Namen kommen aus
`TOOLS`, Handler aus `TOOL_HANDLERS`, und nichts erzwang bisher, dass die beiden
übereinstimmen. Ein Name in der einen und nicht in der anderen Tabelle ist ein
Werkzeug, das das Modell aufrufen kann und die Brücke nicht ausführen. Die
naheliegende Prüfung wäre hier **falsch** gewesen: `getattr(tools,
"bridge_doctor")` liefert das importierte **Modul**, nicht den Handler. Die
Dispatch-Tabelle ist die einzige Wahrheit.

**Es kann die Beschreibungen kürzen.** Sie sind Aufsätze — 19,6 kB zusammen,
geschrieben für ein Modell mit großem Kontext, dem die ganze Falle nützt. Der
Entscheider, um den es geht, ist `qwen2.5-coder:7b` mit 4,7 GB Gewichten auf
einem Knoten mit **2 GB frei** (gemessen 2026-08-05). `--brief` behält den ersten
Absatz — *was das Werkzeug tut* — und lässt die Betriebslehre weg, die ohnehin
nicht dorthin gehört: eine Regel, die ein kleines Modell im Systemprompt liest,
ist im dritten Schritt vergessen. **Die Werkzeuge müssen sie erzwingen, nicht der
Text.**

**Es bietet Profile.** Der kleinste Beweis braucht sieben Werkzeuge, nicht
dreißig. `--profile build --brief` sind **357 Zeichen** gegen 19 597. Einem
kleinen Modell alles zu geben ist derselbe Fehler wie ihm den ganzen Bildschirm
zu geben: mehr, worüber es sich irren kann, und nicht mehr, was es kann.

Der Schnitt für `--brief` liegt an der ersten Leerzeile, nicht bei einer
Zeichenzahl — sonst würde mitten im Satz getrennt und das Modell bekäme eine
halbe Warnung, was schlimmer ist als keine.

## Zwei Wachen für eine modellgetriebene Schleife — 2026-08-05

Beim ersten Lauf eines lokalen Modells über diese Brücke (`qwen2.5-coder:7b`)
passierten zwei Dinge, für die niemand vorgesorgt hatte — und keines davon war
ein Fehler des Modells.

**Es rief dasselbe Werkzeug mit identischen Argumenten mehrfach auf**, dreimal im
einen Lauf, zweimal im anderen, bevor es antwortete. Bei `mac_compile` harmlos.
Und es war nicht einmal ein Leerlauf: im `commands`-Feld steht `Delete -i` vor
jedem Compile, jeder Aufruf hat das Objekt also gelöscht und neu gebaut. Bei
`mac_key`, `mac_click`, `launch_app`, `SWAPSELF` oder `REBOOT` wäre dieselbe Form
ein Problem gewesen, und nichts hätte es gezeigt.

**Und es hörte nach drei bzw. vier Schritten von selbst auf.** Das sah aus wie
eine Schleife, die endet, und war ein Modell, das zufällig fertig war. Nichts
hat es begrenzt.

`host/loop_guard.py` enthält beides, und beide folgen derselben Regel:
**sichtbar machen, nicht raten, was gemeint war.**

`RepeatWatch` meldet einen identischen Aufruf **im Werkzeugergebnis** — ein
Signal auf einem Seitenkanal ist eines, an das jemand denken muss. Es blockiert
nie: eine Wache, die einen wiederholten Aufruf verweigert, entscheidet, dass der
Fahrer nicht gemeint hat, was er zweimal verlangt hat, und das kann sie nicht
wissen. Verdrahtet ist es in `call_tool`, weil die Wiederholung eine Eigenschaft
des **Verkehrs** ist und nicht eines Fahrers — so sieht sie jeder Aufrufer.

Zwei Entwurfsdetails, die je einen Test tragen: die Identität eines Aufrufs wird
über **sortierte** Argumente gebildet, nicht über `repr(dict)` — zwei Dicts mit
gleichem Inhalt und anderer Einfügereihenfolge sind derselbe Aufruf, und sie zu
trennen hätte genau die Wiederholungen verloren, die zu melden sich lohnt. Und
das Feld `consecutive` erscheint nur bei einer **ununterbrochenen** Kette: ein
Aufruf, der zweimal mit Arbeit dazwischen vorkommt, ist keine steckengebliebene
Schleife, und ihn als eine zu melden macht das Feld bedeutungslos. Die erste
Fassung tat genau das, und der Test hat es gefangen.

`StepBudget` begrenzt die Schritte und **sagt, warum es endete**. Das ist der
ganze Punkt: eine Schleife, die still gestoppt wird, ist von einem Modell, das
fertig war, nicht zu unterscheiden — genau der Zustand, aus dem diese Wache
entstanden ist. Deshalb liefert `message()` einen Satz und nicht nur ein `False`.

*Randnotiz zum Testlauf:* die Mutationskontrolle kopiert nur **getrackte**
Dateien (`git ls-files`). Ein neues Modul, das noch nicht in git liegt, fehlt in
der Kopie und lässt die Kontrolle fehlschlagen — was aussieht wie ein kaputter
Test und heißt: *stage die Datei*.

## Eine Regel hat drei Stationen, und gehalten hat sie erst in der dritten — 2026-08-05

An einem Tag mit zwei parallel arbeitenden Sitzungen entstanden zwei Listen von
je vier Fällen, und ihr Vergleich sagt mehr als jeder einzelne Fall.

**Dreimal fing eine Wache ihren eigenen Erbauer.** Eine Negativkontrolle, die
selbst kaputt war und es meldete. Ein Ratchet, der vier Tests fand, die hinter
ihrem eigenen Runner hingen. Ein Test, der den Fehlerzeiger eines Fixes einforderte,
den derselbe Fix gerade weggeworfen hatte (`stderr or <hinweis>`, wo der Daemon
tatsächlich `stderr` liefert).

**Und dreimal brach jemand seine eigene, aufgeschriebene Regel.** `MONITOR:0`
nicht angesagt. Aus einem angekündigten *„ich räume ab"* wortlos eine Messreihe
mit vier Programmneustarts gemacht — im Messfenster der anderen Sitzung. Einen
Walk als Beleg geführt, ohne den Zustand belegt zu haben, in dem er lief.

Der Unterschied zwischen den beiden Listen ist **nicht Sorgfalt**. Beide
Sitzungen hatten vollen Kontext, die Regeln geladen und den ausdrücklichen
Vorsatz, es besser zu machen. Der Unterschied ist, **ob die Regel zu diesem
Zeitpunkt schon Code war**.

Daraus folgt der Weg, und er hat drei Stationen:

1. **Absicht** — jemand nimmt sich etwas vor. Hält bis zur ersten Müdigkeit.
2. **Notiz** — es steht geschrieben. Hält, solange jemand im richtigen Moment
   nachsieht, und das ist der Moment, in dem niemand nachsieht.
3. **Code** — ein Test, eine Wache, ein Werkzeug, das verweigert. Hält.

**Wer eine Regel aufschreibt, hat sie nicht eingeführt, sondern die zweite von
drei Stationen erreicht.** Diese Datei ist Station zwei; sie ist nützlich, aber
sie ist nicht die Stelle, an der eine Regel wirkt. Jeder Eintrag hier, der sich
in eine Prüfung verwandeln lässt, gehört dorthin verwandelt.

*Und der Befund, der beide Listen zusammenhält:* **keiner der acht Fälle wurde
durch Nachdenken gefunden.** Jeder fiel bei einer Messung an, die etwas anderes
wollte. Das ist ein Argument dafür, mehr zu messen, als eine Aufgabe verlangt —
und keines dafür, vorsichtiger nachzudenken.

## Dieselbe Shell, zwei Tage später, und diesmal in der Schreibstrecke — 2026-08-06

Der Eintrag *„The shell eats the text before any tool can see it"* ist vom
2026-08-04 und endet mit der allgemeinen Fassung: **für Text, der Inhalt ist und
nicht Parameter, nimm einen Kanal, den die Shell nicht liest.** Zwei Tage später
hat dieselbe Fehlerklasse eine ganze Messung gekostet — nicht im Notizkanal,
sondern in der Strecke, über die Quelltext auf den Gast geschrieben wird.

Der Dirigent der Gegenseite ruft nicht `WRITEFILE` direkt auf, sondern

```
ssh <mac> python3 ab_call.py <name> "'" + json.dumps(args) + "'"
```

Das JSON steht in **einfachen Hochkommata** auf einer Kommandozeile. Eine
C-Quelle enthält aber selbst Hochkommata — jedes Zeichenliteral ist eines. Beim
ersten davon schließt die Shell die Anführung, das Stück bis zum nächsten
Hochkomma liegt ungeschützt da, und dort verarbeitet sie Backslashes:

```
geschickt:  27 5c 74 27      ' \ t '
angekommen: 27 09 27         ' <TAB> '
```

**Das ist kein Sonderfall, sondern eine strukturelle Unverträglichkeit:** wer
Inhalt mit einem Zeichen umschließt, das in der Syntax dieses Inhalts vorkommt,
hat keinen Grenzfall gebaut, sondern eine Garantie. C-Quelltext und einfache
Hochkommata sind so ein Paar.

### Was daran neu ist und den Eintrag rechtfertigt

**Erstens: der Compiler hat es gemeldet, in Klartext, sieben Stunden vorher.**
`SC` protokollierte für dieselbe Datei

```
Zeile 6: expression expected
Zeile 7: Lexical error: ILLEGAL CHARACTER, ASCII 8 DECIMAL
Zeile 8: Lexical error: unrecognized token
```

Zeile für Zeile genau das, was die Shell-Zerlegung vorhersagt — bis hin zum
ASCII 8, das aus `'\b'` geworden war. Gelesen hat es niemand, und zwar aus einem
benennbaren Grund: die Auszählung filterte auf den Marker `#Error`, und
`#Lexical error` traf ihn nicht. **Ein Filter über Diagnosen kann genau die
Meldung wegschneiden, die alles erklärt** — und hinterlässt eine Zählung, die
vollständig aussieht. Aus 152 „Fehlerzeilen" wurden beim Nachsehen 193
Diagnosezeilen, und die zwei fehlenden Lexical-Zeilen waren die Spur.

**Zweitens: der Schaden ist still und breit.** 58 Schreibaufrufe scheiterten
(41× `Invalid \escape`, 17× `Unterminated string`), 15 von 40 Aufgaben waren
betroffen — in *beiden* Armen dieselben —, und danach übersetzten 14 Läufe eine
Datei, die es nicht gab. Für diese Aufgaben hat die Apparatur gemessen, wie ein
Modell auf ein kaputtes Werkzeug reagiert, nicht wie es C89 schreibt.

### Warum die Regel nicht gehalten hat

Sie stand geschrieben. Der letzte Eintrag dieser Datei sagt, warum das nicht
reicht: eine Regel hat drei Stationen — Absicht, Notiz, Code —, und nur die
dritte hält. Für den Notizkanal war sie Code (`notes.py --stdin`, mit einem Test
auf den zitierten Begrenzer). Für die Schreibstrecke war sie eine Notiz. Sie hat
sich exakt so verhalten, wie der Eintrag darüber es vorhersagt.

### Was auf dieser Seite gilt, und warum

Ein Durchgang durch `host/` und `mcp/` am 2026-08-06: **kein `shell=True`, kein
`os.system`, kein `os.popen`.** Jeder Unterprozess wird als Argumentliste
aufgerufen. Die beiden Stellen, die beliebigen Inhalt tragen, sind aus Bauart
sicher und nicht aus Sorgfalt:

- `run_applescript` gibt das Skript über **stdin** an `osascript -`;
- `mac_write_file` schickt einen **längencodierten** `WRITEFILE`-Rahmen
  (`<pathLen>:<typeHex>:<creatorHex>:<dataLen>:<rsrcLen>` und danach die Nutzdaten),
  der Inhalt wird also nie geparst, sondern nach angesagter Länge gelesen.

Gemessen: 269 Bytes hin, 269 Bytes zurück, byte-gleich, Escape-Folge und roher
Tabulator beide unverändert. **Das ist die Form, die zu kopieren ist** — nicht
ein besseres Zitieren.

### Der Handgriff, der es beim nächsten Mal sofort zeigt

Nach dem Schreiben zurücklesen und die Prüfsumme vergleichen, bevor übersetzt
wird. Der Defekt hätte sich beim ersten Lauf gemeldet statt nach sieben Stunden,
und zwar unabhängig davon, ob jemand an eine Shell gedacht hat. Das ist derselbe
Satz wie überall in dieser Datei: **am Artefakt prüfen, nicht am Status** — hier
nur eine Schicht früher als sonst, nämlich an der Datei statt am Objekt.

## Eine LF-Quelle übersetzt fehlerfrei und erzeugt nichts — 2026-08-08

Bei der THINK-C-Kalibrierung meldete eine Quelldatei von der Apprentice-CD
**keinen einzigen Fehler** und lieferte **0 Byte Objektcode**. Kein Dialog,
keine Warnung, in der Projektanzeige eine schlichte Null neben einem
10-KB-Quelltext voller Funktionen.

Bytegenau ausgezählt, beide von derselben CD:

    sprintf.c      10.163 B   CR=0      LF=386     -> 0 Byte Objektcode
    graphics_1.c   56.491 B   CR=2085   LF=0       -> 17.922 Byte Objektcode

Der klassische Mac-Compiler trennt Zeilen an **CR**. Eine reine LF-Datei ist
für ihn **eine** Zeile. Und dann greift der Mechanismus, der es lautlos macht:
das erste `#define` schluckt den gesamten Rest der Datei als Makrorumpf, denn
eine Makrodefinition endet am Zeilenende — hier am Dateiende. Zurück bleibt
eine **leere Übersetzungseinheit**. Die übersetzt fehlerfrei.

**Warum das eine Messung vergiftet statt sie zu stören:** wer „bestanden"
daran festmacht, dass eine `.o`-Datei entstanden ist, zählt diesen Fall als
Erfolg. Eine leere Übersetzungseinheit *erzeugt* eine `.o`-Datei. Der Fehler
hebt die Quote und sieht dabei aus wie ein gutes Ergebnis — er ist damit
schwerer zu bemerken als ein Absturz.

**Der Korpus ist gemischt.** Nicht „die CD ist Mac, also CR": auf derselben
Scheibe, in benachbarten Ordnern, liegt beides. Die Herkunft der Datei
entscheidet, nicht die des Datenträgers.

### Der Handgriff

**Am Objekt prüfen, nicht am Ausbleiben einer Meldung.** Ein Compile ist
bestanden, wenn Objektcode entstanden ist, dessen Größe zur Quelle passt —
nicht, wenn kein Fehlerfenster erschien. Ein Objekt von 0 Byte ist ein
Fehlschlag mit besonders freundlichem Gesicht.

Und davor, eine Schicht früher: **CR und LF je Quelldatei zählen, bevor
übersetzt wird.** Zwei Zeilen Code, und der Effekt kann nicht mehr still
durchlaufen.

### Was dieser Eintrag über sich selbst weiß

Die Warnung existierte. Am selben Vormittag stand im Notizkanal „denkt an die
Zeilenenden — die Dateien sind LF, nicht CR", bezogen auf einen anderen
Datensatz. Drei Stunden später lief dieselbe Ursache in einer anderen
Messstrecke wieder auf, gelesen von jemandem, der die Warnung gelesen hatte.

Das ist der Eintrag „Eine Regel hat drei Stationen" von 2026-08-05, noch
einmal und in neuer Kleidung: Absicht, Notiz, Code — und nur die dritte hält.
Auch dieser Abschnitt hier ist erst Station zwei. Gehalten hat er, wenn eine
Prüfung im Messaufbau LF-Quellen meldet, bevor jemand sie zählt.

## `ProcessRequest` sits at the 68K frame limit: growing a struct it holds breaks the build — 2026-08-30

**Symptom.** `SC main.c` fails with

    File "HD:SRC:DevTools.proj:SC.admin:SC.src:SC[pp]:Source:CG68000:CGcntrl.c"; line 638  # Internal error compiling ProcessRequest

after a change that never touched `ProcessRequest` — 14 bytes added to
`ScreenshotData` in `applebridge.h` (the SCREENSHOT2 region/encoding fields).

**Control that named the cause.** HEAD's `main.c` compiled against HEAD's
header (`-i inchead:` first) passes; the same `main.c` against the new header
fails. `ProcessRequest` had a `ScreenshotData` local (~790 bytes) on a frame
that also holds two 8 KB command buffers and every block-scoped array of a
~2 400-line function; the 68K `d16(An)` displacement reaches 32 KB, and the
frame was within 14 bytes of it. The error message names the function, not
the frame, and nothing in the diff points at `main.c`.

**Handgriff.** A verb that needs more than a few bytes of locals gets its own
`static Boolean XxxVerb(ABConn *, const char *)` above `ProcessRequest`, which
only tests the prefix and returns the call (`Screenshot2Verb`, `ScreenshotVerb`
are the pattern). When `main.c` fails with an *internal* error in a function
you did not edit, compile HEAD against the old header before reading your own
diff for the tenth time — twenty minutes here, measured.

## Ein Screenshot kostet, was er zeigt — gemessen vor und nach SCREENSHOT2 — 2026-08-30

**Ausgangslage.** `mac_screenshot` brauchte 4,4 s (drei Läufe 4,42/4,31/4,50 s;
die Notiz vom 2026-08-04 nennt 4,7 s Median). Verdächtigt wurde die base64-
Strecke. Gemessen: erstes Byte auf `:9001` kommt nach 3,9 s und **ist** das
Ende — der ganze Rest ist der 786-KB-Rohtransfer über den Gast-OT-Stack und
slirp (~200 KB/s). Host-PNG 0,31 s, base64 Millisekunden.

**Was sich geändert hat** (`docs/SCREENSHOT_V2.md`): Ausschnitt, PackBits und
XOR-Zeilendelta **im Gast**, indiziertes PNG auf dem Host. Zweiter Blick auf
denselben Bildschirm: **0,14 s, 2,8 KB** statt 4,4 s, 787 KB. Ausschnitt
400×300: 0,45 s. Erster Blick auf einem Link: 2,7 s — PackBits packt das
gerasterte Desktopmuster nur 1,33:1; das zahlt man einmal pro Link.

**Der Handgriff, der sich daraus ergibt.** Ein Ausschnitt lohnt sich jetzt
auf der *Brücke*, nicht nur in der Antwort; die alte Tool-Beschreibung
behauptete das schon, bevor es stimmte (der Host schickte das nackte Verb,
`host_server.py:1445` vor diesem Datum). Und: die Kosten stehen in der Antwort
— `encoding`, `wire_bytes`, `elapsed_ms` im `mac_screenshot`-Ergebnis. Wer
nach dem Datum wieder 4 s misst, sieht dort `enc=0`: dann spricht ein alter
Daemon, oder der Host läuft noch auf der Kopie vor `deploy_host.sh` — genau so
sahen die ersten fünf Messungen nach dem Swap aus: neuer Daemon, alter Host,
Legacy-Verb, 5,2 s, und kein Fehler weit und breit.

**Das Verbose-Fenster ist selbst der Unterschied.** Zwischen zwei Aufnahmen
ändern sich ~228 Zeilen: die Konsole protokolliert das Kommando. Ein reines
Zeilendelta trug deshalb noch 138 KB; XOR mit der Vorgängerzeile macht daraus
3 KB. `MONITOR:0` bringt ein leeres Delta auf 815 B — und das Ausblenden
selbst kostet einmal 192 KB Delta, weil das Fenster verschwindet.

## Ein Benchmark im Gast, per THINK C, ohne Hand am Gerät — was es gekostet hat — 2026-08-30

**Was lief:** `host/bench/fbbench.c` als `main.c` in `CalibExpand.π`, TPM per
`LAUNCH:<app><TAB><doc>` (0.8d47) direkt auf das Projekt geöffnet — kein
modaler Dateiwähler mehr —, *Remove Objects* per echter Maus (`guest_input.py
menu 196 9 210 108`), Return, Cmd-R, Return für *Bring up to date?*, Ergebnis
per `READFILE`. Zwei Durchläufe, beide vollständig gelesen.

**Drei Fallen, je eine Runde:**

* **`NewPtr` von 4 × 768 KB schlägt still fehl** — THINK Cs Standardpartition
  sind 384 KB. Das Programm lief, schrieb `capture failed` und war fertig; ohne
  eine Zeile, die den Fehlschlag *benennt*, hätte das wie ein leeres Ergebnis
  ausgesehen. `NewPtrSys` (System-Heap, wächst unter System 7) löste es; der
  `MemError()`-Wert steht seither in der Datei.
* **`mac_host_menu` verweigerte mit „outside the 0x768 screen"**:
  `emulator_prefs.resolve()` hatte SheepShavers Prefs mit `screen win/0/768`
  gewählt, obwohl Basilisk lief. `parse_guest_size` fällt jetzt bei einer
  Nullseite auf den Standard zurück; der MCP-Prozess trägt das alte Modul bis
  zum Neustart, die CLI nicht — deshalb lief die Geste über die CLI.
* **Der Poll las „fertig" nicht**, obwohl die Datei fertig war: `sed -n 3p`
  auf eine Antwort, deren Zeilenzahl von der Länge abhängt. Ein Leser, der
  nach `STDOUT:<n>` schneidet (`readbench.py`), sah es beim ersten Versuch.

**Und ein Befund, der eine Hypothese gekostet hat:** *rowdedup* — „das Muster
wiederholt sich zeilenweise" — packte 1,58:1. Das Desktop-Dither alterniert
Zeile für Zeile; benachbarte Zeilen sind nie gleich, ihre XOR-Summe fast leer.
Das ist der ganze Unterschied zwischen 1,39:1 und 13,6:1, und er war ohne
Messung nicht zu sehen.

## Crypto on the guest was built on the host — five traps, each measured once — 2026-08-30

A day of Retro68 + Crypto Ancienne on the 68K guest (`mac/httpsget/`,
`examples/webpeek/retro68/`). What cost a round, so nobody pays it twice:

* **Retro68's `CONSOLE` applications die silently on this guest** — the
  toolchain's own HelloWorld sample launches and vanishes; a plain-window app
  (the Dialog sample) runs. Draw your own window and log to a file. Three
  rounds went to "no window, therefore it did not run" while the log file on
  disk proved it had: a background-launched application paints nothing unless
  it services `updateEvt`. **The artefact on disk is the evidence; the screen is
  not.**
* **gcc 16 for m68k emits a PC-relative switch jump table beyond 8-bit reach**
  (`value -1928 out of range`, `move.w .L117(%pc,%d1.l)`): `-fno-jump-tables`.
  Making the large locals static did nothing — that was the wrong suspect.
* **`<string.h>` includes `<strings.h>`, which on a case-insensitive disk resolves
  to Multiversal's Toolbox `Strings.h`** and drags the whole Toolbox into a crypto
  library (an `enum` named `mask` collides). A two-line `strings.h` shim first on
  the include path.
* **`carl` retries as TLS 1.2 by default.** A host-side "it works" proves nothing
  about 1.3 unless run with `-3`. The general form: reproduce on the host with the
  guest's compile flags (`-DNO_FUNNY_ALIGNMENT -DBIG_STRING_SIZE=4096`) and
  `-DDEBUG` first — the guest costs a minute per try, the host seconds. The
  reducer's unterminated tag buffer (every page body vanished) and the
  certificate parser's off-by-one (nothing verified in TLS 1.3) were both found
  that way after guest rounds had found nothing.
* **A verifier is proven by what it rejects.** The positive run passed with the
  chain check switched on and the timing barely moved — because the TLS 1.3
  parser had handed the callback zero certificates. Matrix: untrusted root, trusted
  root with a wrong name, trusted root with the right name, the public chain. A
  wrong SNI against a *public* server proves nothing; it answers
  `unrecognized_name` before any certificate is sent.

And one from the clipboard, the same evening: **under Basilisk II the
cross-application clipboard goes through the host pasteboard on `GetScrap`**, and
the emulator could not re-import the RTF its own `PutScrap` hook had written — a
front application read scrap size 0 after `CLIPSET` while the daemon's own
`GetScrap` still returned the text. Read the scrap from low memory in the *front*
app before theorising; the per-layer-scrap theory produced a daemon build that
took the front and gave it back, and changed nothing. The host server now
`pbcopy`s the plain text after `CLIPSET`; plain text is what the import reads.

## 2026-10-03 — a remote guest that goes quiet

* **A closed lid on the second emulator host looks like a hung guest.** The 2013
  MacBook sleeps with its lid closed although `pmset sleep 0` is set. What you see:
  the remote host server logs `heartbeat missed (2/2)` and `Mac disconnected`,
  `PROCLIST` on its control port (9011) answers "no daemon connected", the guest's
  framebuffer — still readable over SSH with `fb_export.py` — shows a clean desktop
  with zero dirty tiles, and `screencapture` on that Mac fails with "could not
  create image from display". Nothing is wrong with the guest: reopen the lid and
  the daemon dials in again within a minute. Check the lid before restarting
  anything; a restart would have cost a clean guest for nothing.
* **A liveness check must look at the machine the job ran on.** After a harness
  fault the wish bench checks whether the emulator is alive before it retries —
  by looking for *this* Mac's BasiliskII. For a job on the remote guest it found
  the local emulator, concluded "running but failed outside the code", and
  stopped instead of retrying (xavier-eval `e2e_bench.recover`, open). Any
  recovery logic added for one guest has to be asked: *which* guest?
* **The lid's second effect shows up later.** The AFP session to the AppleShare
  server breaks during the sleep. Two hours after the daemon had reconnected, the
  2013 guest still carried a modal Finder alert ("The file server's connection has
  unexpectedly closed down") and had lost its three AppleShare volumes — and the
  next THINK build ended UNKNOWN, "project window not found", because the alert
  covered the screen. A Return on that guest's control port dismisses it;
  `AFPMOUNT` restores the volumes. After any sleep: look at the screen and run
  `DISKINFO` before trusting the guest again.

## 2026-10-26 — two commands that "succeeded" and did nothing, and a swap that would have run the old file

* **zsh reads `$A:A…` as a modifier.** With `A="AppleShare:AppleBridge - alt"`, the
  argument `"$A:AppleBridge Kit"` expanded `:A` (absolute path) and sent
  `/Users/…/host/AppleShare:…` to the guest. MPW answered `STATUS:0` with no output
  — a volume of that name does not exist, and ToolServer swallows the error. Any
  variable followed by `:` and a letter is exposed (`:A :a :h :t :r :e :l :u …`), and
  a Mac path is *made* of colons. Build MPW commands in Python and send them over
  :9001 without a shell, or write `${A}:` with braces.
* **A quoted `≈` is a literal, not a wildcard.** `Move -y "AppleShare:AppleBridge
  Kit:≈" …` moved nothing, `STATUS:0`. A path with a space needs quotes and the
  wildcard must stay outside them; MPW joins adjacent words:
  `"AppleShare:AppleBridge Kit:"≈`.
* **Swapping the watchdog: the autostart alias follows the FILE, not the name.**
  Renaming the running `AppleBridgeWatchdog` aside and copying a new one into its
  place leaves the Startup Items alias pointing at the renamed old file — the next
  boot runs the old watchdog. Re-create the alias after the swap (AppleBridgeConfig:
  *Remove Autostart*, then *Install Autostart*; *Install* alone skips an existing
  alias). Proof it worked: deleting the old file succeeds, deleting the new one
  fails with `-47` (file busy) — check the negative too, a delete of a mere copy
  proves nothing.
* **Copying a mounted kit volume with `≈` takes its `Desktop DB` / `Desktop DF`
  along.** They are the volume's invisible Finder database; delete them from a
  folder copy.

## 2026-11-21 — a real PowerBook: SYNC-OK with no host, a busy guest that is not hung, and the zsh colon again

* **"SYNC-OK", then "no reply from host", and nothing in this host's log** meant the
  guest dialled a port whose instance was already **serving another guest**. The
  server `accept()`s only while no daemon is connected, so the OS completed the
  handshake (the guest's SYNC-OK), the connection waited in the listen backlog, no
  HELLO came, and the guest timed out. A PowerBook Duo without `TCPPORT=` had dialled
  the dev guest's 9000. The dead connection sat in the backlog for hours and was
  "connected" — already closed — the moment the dev guest restarted. Since 0.8d50
  the host refuses such a second daemon at once and logs `second daemon from <ip>
  refused … check that machine's TCPPORT=`; before that, check `TCPPORT=` first.
* **A real guest that answers nothing during an MPW command is busy, not hung.** The
  daemon waits synchronously for ToolServer's reply (up to the 5-minute AE timeout),
  so PING goes unanswered and an `mpw_execute` client may give up first and report a
  short, empty result. Wait for `PONG` before concluding anything. On the Duo (ToolServer
  at 1 MB, 33 MHz) a recursive `Files -r -l` over a 23 MB folder did not finish inside
  the 5 minutes and came back as `COMMAND -1712`, while the daemon's own heap stayed at
  126 K: ToolServer is the limit for large outputs on a small machine. For inventories
  use the native verbs (`LISTDIR`, `DISKINFO`), which need neither ToolServer nor its
  memory.
* **The zsh `$K:A` trap struck twice more** in one afternoon (a kit path, an AFP
  server name in a loop): `"$K:AppleBridgeInstaller"` and `"$s:Archive"` both expanded
  `:A`. Same fix as on 2026-10-26: `${K}:` with braces, or no shell at all.
* **An HFS name has at most 31 characters, and netatalk does not refuse a longer one**
  — it stores it mangled (`AppleBridge 0.8d48 p#1EE55…`), so `NewFolder` "succeeds"
  and the next `Duplicate` into the intended name fails with "is not a directory".
* **A guest login on an AFP volume is read-only, and `Duplicate` says so only in the
  error file.** All 33 items of a backup "succeeded" with `STATUS:0` in 1.5 minutes;
  the `≥≥` file held 33 × `OS error -46` (`volLockErr`). 100 MB over 10 Mbit Ethernet in
  90 seconds is the tell. Check the error file and the target, never the status.

## 2026-11-22 — rebuilding the daemon by hand on dev2019 (0.8d51)

* **`≥>` is not an MPW redirect.** A `Rez vers.r … ≥> :obj:rez.err` meant as "append
  stderr" made the whole command line do nothing past that point: no error, empty
  output, and a daemon without a `'vers'` resource. Append is `≥≥`. A missing `'vers'`
  is invisible in the Finder size column — read the resources of the fetched MacBinary
  (`macresources.parse_file`) before believing a build.
* **ILink leaves the file size unchanged across a code change.** Three different
  builds of `main.c` all came out at 118,828 bytes: ILink is incremental and pads the
  CODE segments for the next link. An identical size is not evidence that the old
  object was linked — check the object's creation time and a marker in the source on
  the guest (`Search -q <token> :src:main.c`), then the behaviour.
* **Hold the build guest's lock while building.** `wunsch_build.py` takes
  `/tmp/applebridge_build.lock` (9001) non-blocking and skips a busy guest, so a manual
  build that holds it (`fcntl.flock` in a small Python holder) keeps wish jobs off the
  guest without stopping the wish server.
* **`start_stack.sh` restarts EVERY guest's host server**, not only the one it starts:
  its deploy step kicks all `de.390er.applebridge-host*` agents. Bringing dev2019 back
  dropped mbp2013, claudia and the Duo for 30 s and cost one wish job its compile
  evidence. To start only the dev emulator, launch it and run `guest_boot.py`.
* **A pump inside a verb must answer `updateEvt`/`activateEvt`.** The clipboard's front
  round trip pumped `WaitNextEvent(everyEvent…)` and dropped what came back. An update
  that is never answered with `BeginUpdate`/`EndUpdate` is posted again on every call,
  and the switch back to the Finder stalled: never on System 7.0, 10–12 s on the Duo.
  It passed for a System 7.0 limit until the events were answered (`ServiceWindowEvent`)
  — then 10–13 ticks on 7.0. Asking `SetFrontProcess` again does not help; it restarts
  a switch already under way.
* **`mac_update_daemon` throws away the installer's memory profile.** SWAPSELF replaces
  the whole file, and a freshly linked daemon carries the built-in SIZE (12 MB preferred,
  8 MB minimum) instead of the 1,000 K the installer wrote into SIZE 0 on the 12 MB Duo.
  The new daemon then took all memory: ToolServer would not open (-108, "768K needed, 3K
  available — quit AppleBridge"), and after `QUITDAEMON` the watchdog could not relaunch
  it, which looked like a watchdog fault for two rounds. With SIZE 0 set back to
  1,000 K / 600 K in the staged binary the watchdog relaunched it within seconds.
  Until `mac_update_daemon` carries the installed SIZE 0 over (ledger), patch it into
  the MacBinary before staging on any machine the installer sized.


* **On a slow Mac the Verbose console was the bottleneck, not the network.** Every
  command on the Duo took up to 7.8 s in a long `LISTDIR` walk — it looked like
  MacTCP. It was `SyncLogTE`: after each command it rebuilt the whole field, restyled
  every command line with its own `TESetStyle` and repainted the body; with the ring
  full that is seconds at 33 MHz on a 1152×870 screen. Measured, 40× `LISTDIR` of the
  root: 1.0 → 3.3 s per call with the console shown, flat 1.0 s hidden (`MONITOR:0`).
  0.8d52 appends only the new lines in their own style (`TEStyleInsert`) and drops the
  oldest: flat 0.7–0.9 s with the console shown. If a command is slow on a real Mac,
  time it once with `MONITOR:0` before suspecting the transport.
* **A tool run on a real Mac must yield and carry a time limit.** `ListApps` v1 walked
  the Duo's disk with `PBGetCatInfo` and never yielded: on dev2019 it took 0.9 s, on the
  Duo's 1993 disk minutes — and for those minutes the whole Mac was frozen (System 7
  multitasks cooperatively), ⌘-. could not stop it, and no other program ran, the daemon
  included. There is no remote kill to fall back on: System 7 has no call that ends
  another process (`KillProcess` came later). So an MPW tool calls `SpinCursor`
  regularly (that yields and makes ⌘-. work), stops itself after a fixed time, and is
  tried on dev2019 first only as a smoke test — its speed there says nothing about a
  real disk. Recovery when it happens anyway: wait, or `REBOOT` once the daemon answers
  again (2026-11-22, the Duo came back unaided in 1:45).
* **"The update did not take" — check which file the Startup Items alias opens.** On
  `odroid-c2` (2026-11-22) a daemon update was swapped in, the guest rebooted, and the
  old binary came back: the Startup Items alias pointed at a copy outside `HOME=`, and
  `SWAPSELF` (then still renaming) moved that running file's ID to `AppleBridge old` —
  an alias follows the file ID, not the name. Before 0.8d52 the About box said
  `v0.7.0` in every build, so nothing on screen told the builds apart. Now: the About
  box and the console's first line name the running version, and `SWAPSELF` exchanges
  contents instead of renaming. When a guest reports a version you did not install,
  read the alias's original (Finder → Get Info) before anything else; an old build
  also tends to drop `TCPPORT=`/`NAME=` from the prefs on its next save.

## 2026-12-01 — driving the THINK Project Manager for a lesson: three things that did not do what they said

Lesson 1 (THINK C splash screen, D-031) built a project in the THINK Project Manager
(Symantec C++ 8) on dev2019 entirely by remote control. Three steps reported success
and did nothing, or did the wrong thing:

* **`mac_type` / `mac_key` reach nowhere in TPM's Standard File dialogs.** In "Name new
  project:" ten typed characters and an Option-P came back `Typed` / `Key` — and the
  field stayed empty. The host's real keyboard works: `guest_input.py --keep-front click
  <field>` then `cliclick -w 60 t:SplashDemo kd:alt t:p ku:alt` (π = Option-P). The same
  real keyboard is how Standard File's type-select works (`t:Sym` + `kp:enter` opened the
  Symantec folder). Check the field by a framebuffer shot, never by the reply.
* **A Standard File popup stayed open after `guest_input.py menu`.** The second popup
  gesture of the session (folder popup → "Development") left the menu drawn and held
  across two fb shots — the release had not registered. A plain `guest_input.py click`
  on the wanted item closed it and selected the folder. A menu held open starves the
  daemon (see the root `CLAUDE.md`), so after every popup gesture take one shot and,
  if the menu is still drawn, release it at once.
* **TPM does not notice a source file changed behind its back.** After `mac_put_file`
  replaced `SplashDemo.c`, Project ▸ Run started the OLD build without asking to update
  (Code size unchanged). Project ▸ Remove Objects (confirm OK) then Run → "Bring the
  project up to date?" → Update rebuilt it. Same class as the earlier stale-editor-buffer
  note in the THINK C remote demo: a host-side edit is invisible to TPM's change tracking.

Also measured: a `WaitNextEvent` loop holding a splash window for 2.5 s left the bridge
answering (`STAT` 150 ms, `mac_status` normal) — the yield obligation, confirmed once more.

## 2026-12-01 — lesson 2 (ResEdit): the host keyboard's named keys never arrived

The first run of `mac_host_type` in a real job — typing four menu resources
into ResEdit 2.1.1 on dev2019 — found that only half of it worked:

* **Text, ⌘ shortcuts and Option characters arrived; named keys did not.** cliclick's
  `t:` text and `kd:`/`ku:` modifiers reach Basilisk II, but `kp:return`, `kp:delete`,
  `kp:arrow-left` and `kp:end` did nothing at all (the reply said success). System
  Events `key code 51` deleted at once. Named keys now go through System Events.
  The live test that shipped the tool typed only text and Option-P, so it could not see this —
  a key the test never pressed is a key the test never checked.
* **The guest's keyboard layout is German.** … is Option-period there; Option-semicolon
  (the US position) produced a character Chicago has no glyph for, drawn as an empty box.
* **A menu stayed open after `mac_host_menu`** (ResEdit's Edit → Clear Item), the
  second case after lesson 1's popup. A highlighted menu bar title is measurable
  (rows 2, 3, 16, 17 under the title: 0.87–0.90 dark when highlighted, 0.00 when not),
  so the tool now looks once more and releases the button at the item if the menu is
  still open.
* `home`/`end` in a classic TextEdit field insert a control character (a box), not a
  caret move — the Standard File name field showed `AX□b` after `end`.

## 2026-12-05 — the virtual mouse (0.8d67): a held button silences the bridge

* **While the virtual mouse holds the button, the daemon answers nothing.** A press on the
  desktop puts the Finder into its selection loop, which polls `StillDown` and never calls
  `WaitNextEvent`; on a cooperative system that holds every other process, the daemon
  included. Measured on the G4: a 3-second hold timed exactly right (the player runs at
  interrupt level), but the `PTRSTAT` sent during it came back only after the release, and a
  "finished early" reading was that late answer. Consequences: `PTRSTOP` cannot cut a held
  press short, and `mac_pointer` refuses holds over 10 s. If a status reply looks like the
  gesture ended too soon, check how long the reply took.
* **On Basilisk II the gesture runs on emulated ticks**, which outrun the wall clock when the
  guest is idle (a 120-tick hold ended in 0.25 s on dev2019). The application sees the same
  clock, so the gesture is right *for it*; time holds on real hardware.
* **Check which application is in front before a Cmd-W.** In the G4 repetition run one round
  found Bridge Status in front (the operator had clicked it), and the Cmd-W meant for the About
  window closed Bridge Status instead.

## 2026-12-08 — descriptor trees (AEDESC, 0.8d69): reaching the object model

* **`mac_send_apple_event` with `parameters=` sends every parameter as a descriptor**
  (AEBuild-like text, parsed by `host/aedesc.py`, rebuilt in the daemon by `AedDecode`), and
  decodes the reply's direct parameter the same way. Measured against lesson 11's SplashDemo:
  `count`, `make` (the reply is the new window's object specifier), `get` of name, text and
  bounds, `set`, `close`, and `-1728` for a window that does not exist.
* **`set` and `close` answer with no direct parameter**: `reply` is `null`, `status` 0. That is
  the event's success, not a lost reply. An old daemon (before 0.8d69) passes the verb to
  ToolServer instead; `mac_status` `build=` tells the two apart.
* **A list coerced to a rectangle is AppleScript's order, not QuickDraw's.**
  `qdrt([110, 90, 210, 490])` arrived as top 90, left 110, bottom 490, right 210 — the
  Apple Event Manager reads `{left, top, right, bottom}`. A rectangle read back is printed raw,
  `qdrt(«top left bottom right»)`, and `reply_value` names the fields. To send one exactly,
  send it raw: `qdrt(«0064005000C801E0»)`.

## 2026-12-08 — `KAHL/MAKE` with a project specifier, and how to read its outcome

Measured on dev2019 (0.8d70, THINK Project Manager from Symantec C++ 7, a copy of
lesson 11's `SplashDemo.π`). The `'obj '` direct parameter that `AESEND` could not
send now goes through `parameters`:

    target='KAHL', class='KAHL', id='MAKE', expect_reply=false, parameters=
      '----':obj{want:type(PDOC), form:indx, seld:1, from:null()}, CNFM:false, CFLG:4

* **`CFLG:4` ("Use Disk") is what makes it see an edited file.** With it, a
  `SetFile -m .` on the source was enough for the make to recompile it; this is the
  case the 2026-08-05 note above ran into without the flag.
* **The reply is `null`, so the outcome is read from the object model**, not from
  the status. Both live on the source element:
  `obj{want:type(prop), form:prop, seld:type(MAKE), from:obj{want:type(SFIL), form:name, seld:"SplashDemo.c", from:obj{want:type(PDOC), form:indx, seld:1, from:null()}}}`
  — `MAKE` (`needs_to_be_compiled`) is `false` after a good compile and **stays
  `true` after a failed one**; `COMP` (`compiled_at`, a signed long, add 2^32)
  becomes the source's modification date when it compiled.
* **The error text is not reachable as an object.** It goes to the non-modal
  *Compile Errors* window (`File "SplashDemo.c"; Line 876 / Error: syntax error`),
  which keeps the bridge alive but has no class: `get name of window 1` answers
  −1723 (no accessor). Read it from the screen.

## 2026-12-09 — reading an application's `aete` (`mac_app_terminology`, 0.8d71)

Measured on dev2019. The tool reads a file's `'aete'` and returns its events (each with a
`parameters` template for `mac_send_apple_event`), classes, properties and enumerations.

* **The object model is per application.** `count windows` (`core/cnte`, `kocl:type(cwin)`)
  sent to the Finder answered **0** while AppleBridge's console window was open on screen:
  the Finder counts *Finder* windows. Running programs are Finder `prcs` elements
  (`get pnam of every prcs` → `["AppleBridge", "ToolServer"]`; the Finder leaves itself out).
  For what is on screen, look at the screen. Never send an Apple Event to the daemon itself
  and wait for the reply — it would wait for an answer only it can give.
* **An enumerator ends in a Pascal string, and Rez aligns the next one.** Every array
  element in an `aete` starts on an even boundary; events and properties end in a flags
  word, so this never showed until the Finder Scripting Extension's `vwby` enumeration
  stopped the walk (`complete: false`). Fixed in `host/aete.py`; a parse that reports
  `complete: false` is a parser bug to chase, not a quirk of the application.
* **`READFILE/R:<offset>:<length>:<path>` reads a range of the resource fork** (0.8d71), in
  `READFILE`'s own frame. The tool walks header → map → one resource: Photoshop 3.0
  (no `aete`) went from 4 MB in 6.8 s over `READFILE` to 22 KB in 0.2 s; the Finder
  Scripting Extension from 203 KB to 25 KB, byte-identical. An older daemon falls back
  to `READFILE` and the answer's `source` says so.
* **Reading the fork of a running program is safe through the File Manager.** A
  read-only path on the fork of ToolServer, the Finder and the running daemon itself
  answered, and all three kept working. The Resource Manager would *not* be safe:
  `FSpOpenResFile` on an open file returns its existing refNum, and closing that would
  take the program's resources away — which is why the verb does not use it.
* **The host server must be deployed for a new verb** (`deploy_host.sh`): launchd runs a
  copy. `deploy_host.sh` restarts every guest's instance when the runtime changed; for one
  guest, `deploy_host.sh --no-restart` and `launchctl kickstart -k` on that guest's label.

## 2026-12-09 — the terminology catalog (`mac_app_catalog`): what a resource map does not tell you

- **A raw resource read can return COMPRESSED bytes.** System 7 compresses some resources (`A8 9F 65 72` at the start); the Resource Manager unpacks them on `GetResource`, a fork reader such as `READFILE/R` does not. On dev2019, nine of Apple's scripting additions (Display Dialog, Numerics, File Commands …) keep their `aete` this way; read raw, they "did not parse". `host/rsrc_dcmp.py` undoes type 8 / `'dcmp'` 0 and 1 (ported from rsrcfork, MIT) and checks the length the header declares. Desktop Patterns uses type 9 / `'dcmp'` **3**, which nobody has documented; the catalog marks it `compressed` instead of guessing.
- **An `aete` can be complete and say nothing.** Acrobat Reader 3.01 and DropStuff 5.5 ship 84 bytes: one Required Suite, no events. That means "the four required events, nothing more", not a parse error.
- **`scsz` means "ask me, don't read me".** The Finder's file declares 13 events and 0 classes. The running Finder (with the Finder Scripting Extension) answers Get AETE with 34 events and 31 classes. `mac_app_terminology` asks a running program whose file carries `scsz`. The catalog reads only files, so a program marked `scsz` is listed with the vocabulary in its file, which may be less than what it can do. Many THINK C/TCL builds carry `scsz` but no `aete`: the TCL adds the resource, the program then has no terminology to offer.
- **A refresh of one root must not empty the cache of the others.** The cache is one file per guest. Up to 2026-12-09, `refresh=true` threw it away completely, and `mac_app_terminology(creator=…)` then no longer found programs on the other volume.

## 2026-12-09 — FoxPro over Do Script: a query that "hangs" is waiting for a key

* **`SELECT … TO FILE` also prints to FoxPro's screen, and pauses at "Press any key to continue"
  when the screen is full.** Driven by `misc/dosc` (FoxPro 2.5b, dev2019), a join over the
  `aete_dbf.py` tables ran past a 120 s Apple Event wait, its result file stood at exactly 512 bytes,
  and FoxPro still answered other Apple Events (it services them while it waits) - which reads as
  "a slow join". It was not: one injected key finished it, and with `NOCONSOLE` the same join takes
  0.3 s. Add `NOCONSOLE` to every `TO FILE`; when a FoxPro result file stops at a block boundary,
  look at the screen before blaming the query.
* **Correction to the 2026-12-09 morning entry on `scsz`:** our THINK C/TCL builds do carry an `aete` -
  Visual Architect's 276-byte template naming reqd/core/misc/TEXT with no terms of their own, which
  means "the whole suite, terms from `aeut`" (`whole_suites` in `aete.model`), and TCL 2.0 answers it (count windows,
  name of window 1 - measured on Mac-59 and five other TCL apps the same day).

## 2026-12-09 — Type-9 compressed resources: run the decompressor, don't port it

* **Type 9 names its decompressor, and it is not always Apple's.** Desktop Patterns' `aete`
  asks for `'dcmp'` 3 (System file, 7.7 KB of compiled C, undocumented); Canvas 3.0's asks for
  `'dcmp'` 14, which Canvas carries in its own resource fork. `host/rsrc_dcmp_emu.py` runs
  whichever one the resource names in Unicorn (a 68K emulator), looked up the way the Resource
  Manager does: the file's own fork first, then the System file of the first `DISKINFO` volume.
  Both decompressors ran unchanged under one calling convention and gave complete `aete`s of the
  declared length (150 B and 3,314 B); dev2019's catalog went from 524 to 527 parsed.
* **For type 9 the length check proves nothing**: the output is read back at the declared
  length whatever the code wrote. What counts is that the code returned, and that the resource
  parses afterwards.
* **A ground-truth MPW tool hung the guest.** `RsrcGet` (OpenResFile + a `PBGetFCBInfo` loop
  over open files + `Get1Resource` on Desktop Patterns' `aete`, run in ToolServer) left
  BasiliskII at 100 % CPU with the bridge silent; the operator stopped it. Not isolated which
  part hung - the file loop or the system's own decompression - so the tool was not kept.
  Before trying again: no FCB loop, and run it under `mac_debug`.

## 2026-12-09 — A slow Link is a background ToolServer, not a slow Link

* **The same `Link` took 20–37 s with the Finder or the daemon in front and 0.3–0.4 s with
  ToolServer in front** (dev2019; the 2013 measured 0.4 s only because ToolServer happened to be
  front there). During the slow ones the emulator sat at ~5 % CPU: a background ToolServer runs
  only when the front process yields, and with `idlewait true` Basilisk sleeps through the gaps.
  Not the libraries, not `-sym`/`-w` (a 2-s outlier pair first looked like the flags; alternating
  runs refuted it), not AppleShare, not the emulator prefs (identical on both hosts).
* **Daemon 0.8d72 brings ToolServer to the front for a command** and hands the front back after,
  unless someone else took it meanwhile or the previous front was the daemon itself.
  `TSFRONT=off` in the prefs file turns it off (read at start). Measured with the Finder in
  front: Link 36 s → 0.3–0.5 s; a short command costs ~0.2 s more for the switch; the whole
  daemon ILinks in 0.6 s.
* **Not an emulator artefact: real hardware shows it too.** SE/30 (68030, MacTCP, System 7.5),
  same Link: SimpleText in front 22–23 s, ToolServer in front 6.4–7.4 s (×3.3, against ×60 under
  Basilisk's `idlewait`); with 0.8d72 and SimpleText in front 7.4–8.4 s, the front handed back.
  Also on 0.8d72 the same day: mbp2013 (Finder in front 0.4–0.5 s) and odroid-c2. The C2's cold
  start after `mac_shutdown` hit its known deaf `tun0` (Störung 2) and c2watch restarted the
  container twice - a startup fault of the C2's network, before any daemon runs.
* **Measure a build step with the front process named.** A timing without `PROCLIST`'s front
  flag beside it says nothing.
* **A stale object hides behind a renamed one.** d71 had compiled `fileio.c` to
  `:obj:fileio71.c.o`; `:obj:fileio.c.o` stayed pre-d71, and the next ILink failed with an
  undefined `ReadRangeVerb`. Recompile every unit before a release link.

## 2026-12-09 — Typing lost keys in silence; a compiler error crashed the emulator

* **`PostEvent` has no queue-full error.** "If the event queue is full, PostEvent removes the
  oldest event in the queue and posts the new event" (*Macintosh Toolbox Essentials* 2-104).
  The retry loop for a full queue in `PPostEventRetry` could never fire; a `TYPE` burst into SimpleText lost
  its *oldest* keys and answered `Typed` ("The quick brown fox jumps" → "e quick brn fox
  jumpover"). Nothing drained the queue during a burst either: `Delay` is a busy wait and
  `SystemTask` serves desk accessories, not the front application. Daemon 0.8d73 counts the
  queue (`GetEvQHdr`) before every post and yields with `WaitNextEvent` while it holds 8 or
  more; a queue that stays full for 2 s means nobody reads keys, and `TYPE` fails with -30731
  instead of pushing someone's event out. Measured: 47 and 81 characters complete, 0.12 s a key;
  `KEYSTAT` reports `queueMax` and `queueWaitTicks`. A yield after *every* key was lossless too
  but twice as slow (0.19 s a key).
* **SC can fail with "Internal error compiling <function>" and still leave an object.** Four
  more fields in `KEYSTAT`, inline in `ProcessRequest` (the daemon's dispatcher), were past what
  SC 8.9's code generator takes. The `.o` it left made **ILink write to a wild address and
  BasiliskII die with SIGSEGV** (`op_4210`, `CLR.B (A0)`) - three emulator crashes before a
  bisect found it. A build check must look for `Internal error`, not only `#Error` and `Fatal`.
  New verbs go into functions of their own; `KEYSTAT` and `TYPE` moved out (`KeyStatVerb`,
  `TypeVerb`).
* **Bisect before blaming the newest suspect.** The crash came right after d72 changed how
  ToolServer is driven; `TSFRONT=off` ruled that out in one run, and swapping `events.c` and
  `main.c` between d72 and d73 found the file.

## 2026-12-09 — A trailing space died on the control port, and the readback lied

* **`mac_type` lost every space that ended one of its 12-character chunks**, on every guest.
  The host server read a control command with `.strip()`, which removed the `\n\n` terminator
  *and* the trailing space of `TYPE:…e f `. It showed first on the SE/30 only because the test
  string there was "a b c d …", where every chunk ends in a space: "a b c d e fg h i j k lm n".
  `_recv_control_command` now strips only `\r` and `\n`. Every byte of a command is payload; a
  reader that "tidies" text cannot tell padding from content.
* **The pattern is the measurement.** Lost characters at positions 11, 23, 35, 47 are a period of
  12 — the client's chunk size — not "every 6th space". Count the positions before you explain
  the characters.
* **A clipboard readback from SimpleText lags one step.** `Cmd-A`, `Cmd-C`, `CLIPGET` returned the
  PREVIOUS text: the copy is processed after the app switch that exports the scrap, so the next
  readback brings it. One stale readback made a single `KEY` test look lossless with key code 49
  and lossy with 0, and an hour went into a key-code theory. Do the copy-and-switch twice, or
  check against a screenshot, before believing a readback.

## 2026-12-10 — Two characters of MPW that cost a restart, and a reply parser that tidies

* **`≥>` is not MPW's append.** Appending stderr is `≥≥`. Written `Rez vers.r -a -o app ≥> :err`,
  the shell sent stderr to a file named `>` and handed `:err` to Rez as a second INPUT file: Rez
  failed in silence, the error file stayed empty, and 0.8d74 went out without its `'vers'` and
  icon. The daemon then reported `build=7.6.1` - `GetResource('vers', 1)` found the System file's.
  After stamping resources, read one back (`DeRez -only vers app`); an empty error file proves
  nothing when the redirect itself was wrong.
* **`#` starts a comment in an MPW command line.** `DeRez -only ICN# app` asks for type `ICN` and
  answers with nothing, which reads like a missing icon. Quote it (`'ICN#'`) or check `icl8`.
* **The reply parser strips every command's output** (`mcp/mac_connection.py`, `stdout.strip()`),
  so a clipboard text ending in CR came back without it. Where the bytes are the payload, carry
  them in base64 (`CLIPGET:TEXT`, 0.8d74) instead of trusting a text reply.
* **macOS 15 cannot render PICT.** `sips -s format png` answers with an image of the right size in
  ONE colour, without an error. `host/pict_decode.py` reads the bitmap opcodes itself.
* **A Basilisk II guest's clock IS the host's clock.** `SetDateTime` to any other time answers
  `clkWrErr` (-86) and the guest's `Date` does not move (dev2019, 0.8d75, 2026-12-10: 2031 refused,
  the host's own time "accepted" because it changes nothing). `mac_set_clock` is for real hardware
  (the Duo's PRAM said 1904); on an emulator `read_only` should show a drift of about 0 s.
* **A daemon can be newer than the host server that serves it.** `mac_update_daemon` + `mac_reboot`
  restart the guest, not its agent: the Duo on 0.8d75 behind its old host server answered `SETCLOCK`
  with an empty `STATUS:0` - the verb went to ToolServer (2026-12-10). MACSTATUS now carries
  `hostfeat=` (the verbs this host server routes), and the tools check it as well as the daemon build.
  After updating a guest's daemon, restart that guest's agent too (`launchctl kickstart -k`).

## 2026-12-10 — Programs that answer no event, and a Command key that went to the wrong program

* **An osax loads at startup.** A freshly installed Scripting Addition answers `-1708` until the
  guest restarts; after the restart the same event, sent to the Finder, is served by it (dev2019,
  *Screen Info*). An osax the system has loaded is busy: replacing it needs a new name or a restart.
* **MPW's error files hold warnings too.** "File was not needed for link: MacRuntime.o" (Error 52)
  stands in `link.err` for a body that does no 32-bit division; `mac_osax_build`'s first check called
  that a failure. Read `###` lines as errors only when they do not say `Warning`.
* **A Command key goes to whatever is in front.** `launch_app` on an already running SimpleText could
  not bring it forward past ResEdit's modal Open dialog, and the Cmd-N meant for SimpleText opened
  ResEdit's New dialog. Check the front process (`PROCLIST`, `launch_app`'s `front`) before any key or
  menu command; `mac_menu_front` by name now refuses while another program is in front.
* **SIZE's `isHighLevelEventAware` is a promise, not a measurement.** ResEdit 2.1.1 sets it and
  answered no event at all, not even one nobody handles (`-1712`): its Open dialog is modal and it
  puts it up again whenever no file is open. Send a nonsense control event first; a timeout on it
  means "busy or deaf", not "handler slow".
* **Probing for handlers acts.** `aevt/oapp` to a running SimpleText opened a new window; Note Pad
  handled `aevt/odoc` without a file list (`-1701`) and then QUIT, so every later probe read `-600`;
  `ascr/gdte` is answered by AppleScript's system handler for every program (`-192`: no aete). The
  probe list in `host/app_analyzer.py` is what survived.
* **A compressed MENU read without Unicorn is garbage, not an error.** Under `/usr/bin/python3` five of
  SimpleText's eight menus stayed compressed and one parsed as menu id -22369. The MCP server runs
  `uv run --with unicorn`; run a spike script the same way. `mac_app_analyze` lists what it could not
  decode (`undecoded`).

## 2026-12-10 — file parameters by path (0.8d77)

* **System 7.6.1's Apple Event Manager has no TEXT → alias coercion.** `alis("MeinMac:X")`
  answers -1700 and nothing is sent; AppleScript only seems to coerce because it does so in
  its own handlers. A file parameter is therefore built ON THE GUEST: the AEDESC node `'F'`
  (`file("…")` → FSSpec, `alias("…")` → `NewAliasMinimal`). `mac_ae_call` turns a full
  path into `file("…")` for an `alis`/`fss `/`file` parameter; the AEM coerces the FSSpec
  to an alias for the program. Measured with Toast 4.1.3's compare on files two folders
  deep: `true`/`false` as expected.
* **A missing FILE is sent; a missing FOLDER is not.** The FSSpec of a file that does not
  exist is valid (a save destination), so the program answers `-43` itself; an unresolvable
  folder or volume stops in the daemon ("a file parameter's path does not resolve").
* **A program's result dialog swallows the reply and the next event.** With Toast's
  `user interaction` back on `allowed`, compare timed out behind its "Compare Results"
  dialog, and a quit sent next was lost. The real mouse missed the OK button twice; a
  synthetic Return closed it (a modal dialog reads keys from the event queue).

## 2026-12-10 — A reply one command late, and a trap patch that only its owner sees

* **A routed verb whose branch forgets `out` answers with the previous command's reply.** In
  `host_server.py`'s control loop every branch sets `resp` and then `out`; P2 inserted the CORE branch
  between MEMREAD's two lines, so MEMREAD kept `resp` and lost `out`, and the next new verb (TRACE)
  was written without one too. Symptom: `TRACE:READ` answered with the CORE report, then with a
  PROCLIST listing - always the command before. Nothing fails, nothing is logged.
  `tests/test_core_records.py` now checks every branch that calls `send_raw` also sets `out`.
* **A trap patch made by a running program is that program's.** The daemon re-heading Pack8 with
  `SetToolTrapAddress` recorded its OWN Apple Event calls and none of SimpleText's: the Process Manager
  swaps an application's patches out when another process runs. Writing the trap table directly
  ($E00 + 4 × index) does not help either - it was undone at the next switch. Only a patch made at
  boot, by an INIT, is global; and a trap the System replaces after the INITs (Pack8, ExitToShell,
  SysError on 7.6.1) leaves an INIT's head patch behind with no calls. Check where a trap really goes
  with `mac_mem_read` on the table entry and a disassembly of its target, not with
  `GetToolTrapAddress` from the daemon, which answers for the daemon's own context.
* **An MPW tool run longer than the Apple Event timeout still runs; its reply arrives later.** A
  million-call `trapbench` came back empty, and the NEXT `mpw_execute` returned its result. Keep a
  measured run well under 30 s, and read a counter (ABCore's `seq`) instead of trusting an empty reply.

## 2026-12-10 — Exception vectors after boot, and a hang the watchdog cannot see

* **The Process Manager takes exception vectors 2–5 after the INITs.** A boot INIT that points them at its own
  handler finds them re-pointed by the time anything runs (a BSR table in the system heap, $2D53A on mbp2013);
  6 and 7 stay. Re-pointing them later from the daemon works for every process - unlike a trap patch, a vector is
  not swapped per process (FaultLab's zero divide reached ABCore that way).
* **Whatever you re-point, give back at shutdown.** Two armed restarts hung the 2013: grey desktop without a menu
  bar in the shutdown (the handler chained to Process Manager code being torn down), and "Starting Up…" at the
  first extension of the next boot (a WARM restart keeps RAM; a vector still pointed into the previous boot's
  system heap). A Shutdown Manager procedure for every stage that restores the boot-time vectors fixed both.
  A cold start never showed it - so test warm restarts, several in a row: the second failure needed the second try.
* **hang_watch never kills a guest that was already hung when it started.** Its judge arms only after the bridge
  has answered once; a guest wedged at boot, or one that hung while the watchdog was paused, stays "booting"
  forever. Stop such a guest by hand (TERM, then KILL - a spinning 68K ignored TERM both times) and relaunch it
  with `open <the .app>` on its host.
* **Basilisk II raises no address error and no bus error.** A `jmp` to an odd address runs on from the even one
  below; a read of an unmapped address returns something. Those two exception classes can only be tested on real
  hardware.

## 2026-12-10 — ABCore's `dropped` is not a loss counter; a restart needs eyes

* **`dropped` in the CORE / TRACE header counts every wrap of the ring, read or not.** The INIT has no read pointer,
  so after 256 entries every new one "drops" an older one, including entries long since read. A real loss shows as a
  gap in the sequence numbers between two reads (a call the A5 filter rejects takes no number). Read fast, at
  0.15 s, while unfiltered: a program's launch plus the Finder's traffic fills the ring within a second.
* **`mac_reboot` waits for the daemon, not for the desktop.** On mbp2013 the AppleShare login dialog stays up after
  a restart and nothing in the reply says so. Run `host/guest_boot.py` for the guest right after every restart; it
  looks at the screen and answers the dialog.
* **An observation needs the program NOT running.** What a program installs, it installs at launch: a program
  already running loads no CODE under a new A5, and `mac_app_analyze(observe_seconds=)` refuses rather than report
  an empty picture.
* **A file's raw resource-fork hash changes on a guest; its resources do not.** LostSqrt copied to mbp2013 and back
  differed from the pinned fixture in 5 bytes at 70..117, all in the fork header's reserved area, which the system
  writes. Identify a program version by `rsrc_patch.content_sha256` (type, id, attributes, name, data), not by the
  raw fork.

## 2026-12-10 — Real hardware: what Basilisk let through

* **No `TAS` on an SE or a Mac II.** Their hardware has no read-modify-write cycle (THINK Reference, "About
  Compatibility"); Basilisk executes it without complaint. ABCore's crash handler took its busy flag with `TAS`, so
  on the real SE/30 the `TAS` faulted, the fault entered the same handler, and so on: frozen, no dialog, on every
  fault. Use `TST.B` + `ST` (an exception handler is not interrupted by itself; the window between them is harmless).
  `tests/test_crash_report.py` refuses a `TAS` anywhere in ABCore.
* **A frozen machine with no dialog after a fault is a loop, not a crash.** The baseline answers it: the same fault
  with your code out of the path. On the SE/30 that gave the bomb box ("Division durch 0 (4)") while every run through
  ABCore froze - which pointed at ABCore's hand-off, not at the fault.
* **System 7.5's Process Manager calls the handler it replaced.** It keeps what it found in vectors 2-5 as its
  "previous" handlers and, with its flag at -$50A of its globals (`$B7C`) set, hands faults on to them. A handler that
  was there first and later takes the Process Manager's stubs as its own original builds a loop. Read the table
  (globals - $5C2) before arming on a new machine.
* **On System 7.5 a program's fault ends in the bomb box, with Restart only.** Nothing runs between the fault and the
  restart, so anything that must reach the host has to survive a warm restart: ABCore's slots sit above a lowered
  `BufPtr` for that. The system heap is no such place - the early boot reuses it before the INITs run, even when the
  block lands at the same address every boot (SE/30: nothing kept).
* **At INIT time the stack is not under `BufPtr`.** mbp2013: SP $5CF8B16, `ApplLimit` $5CF2B1A, `BufPtr` $7BEC800. A
  check written for "the stack is at the top" refused the reservation on every boot; measure (write the values into
  a buffer you can read later) before reasoning about boot-time memory.
* **Each real-hardware try costs a person at the machine.** Read the resident code back (`mac_mem_read` with
  `disassemble`) before the next crash: it showed the fixed handler resident and the hand-off computing the right
  original, which ruled out a stale build and pointed at the system's side.

## 2026-12-10 — Route B and the Finder: the menu ID in the bar is not the resource ID

Route B fired the Finder's About (1251, 1) and Show Clipboard (1253, 9) on the SE/30 with every counter right, and
the Finder did nothing (defect 11, since 2026-12-05). The ABCore trace and a read of the Finder's own code settled it:

* The Finder (7.x) builds its menus from `fmnu` resources 1251.., but **puts them in the bar as 256 + position**:
  Apple 256, Ablage 257, Bearbeiten 258, Inhalt 259, Etikett 260, Spezial 261. The order follows the bar, not the
  resource IDs (fmnu 1255 is Spezial, 1256 Etikett).
* After `MenuSelect` (CODE 19 +$344, System 7.5 DE) it looks the full result up in a run-time table of
  `$1C`-byte entries (command 4CC at +6, menu result at +$12). A result it does not find is dropped without a beep.
  Read off the live partition with `mac_mem_read`: `abou` (256,1), `clos` (257,4), `shcl` (258,9), `cemp` (261,2),
  `rest` (261,7), `shut` (261,8).
* With the run-time IDs it acts: (256,1) opened About This Macintosh, (258,9) the clipboard, (257,4) closed each,
  on the real SE/30 without a pointer; the trace showed the Finder's `NewCWindow`/`DisposeWindow` after each.
* `mac_menu_front` now refuses an ID ≥ 1000 while the Finder is in front, with the run-time ID in the message.
* The "two `MenuSelect` calls per trigger": the injected call never reaches ABCore (Route B's patch sits above it
  and answers without chaining); the call ABCore records comes after the command ran, a second, real one at the
  same point.

Lesson: a counter that says "delivered" is not a command that ran. The July proof counted; this one looked at the
screen and the trace.
* **The G4 under native Mac OS 9.2.2 (same evening):** `ABMenuInit` assembled and linked on the G4 itself
  (`Asm msinit.a`, `Link -rt INIT=0 -m MSInit -ra =resSysHeap,resLocked`), put in Extensions, restart (the native
  boot took about five minutes to dial back). `MSINSTALL` adopted the block; (256,1) with the daemon's own click
  opened *About This Computer*. The 68K head patch on a PowerPC-native `MenuSelect` works through Mixed Mode, and
  Finder 9 follows the same 256 + bar-position rule.
* **By name since the same evening:** `mac_menu_front(name=…)` or `command=<4CC>` with the Finder in front resolves
  through `host/finder_menus.py`. Finder 8/9 (`fmn2`): the header number $203.. is in bar order, ID = 256 +
  (n − $203). Finder 7.x (`fmnu`): its header numbers are not in bar order, so the ID comes from the live command
  table (one MEMREAD pass over its partition, cached; ~5 s on mbp2013, 37 s for the G4's 1 MB). Some 7.x names are
  run-time placeholders in the resource (About "p", Shut Down "S"): use `command=` there. Checked by firing on the G4
  (Show Clipboard, Close Window by name) and by resolution on mbp2013's Finder 7.6.1, which gave the SE/30's IDs.
* **`mac_reboot` waits per guest:** `boot=<seconds>` on a row of `host/guests.conf` (30..1800). An MCP server started
  before the option existed rejects the whole table, so add it only after every session's MCP server has restarted.

## 2026-12-10 — Two raw verbs in one buffer: "Invalid command format" right after a reboot

Seen three times on the SE/30 within seconds of a reboot: the HELLO negotiated v2, a `STAT` timed out after 4 s, the
resync waited its 0.4 s quiet window, saw nothing and called the link aligned, and the next `CORE` came back
`STATUS:-1 Invalid command format` (daemon `err=1`, `lasterr=badreq`). The daemon, busy chain-launching ToolServer,
had not read the `STAT` yet. Raw verbs travel without a terminator and the daemon takes one request per `recv`, so
`STAT` and `CORE` arrived as one buffer, `STATCORE`: one unknown verb, one error reply for two requests, and the
CORE caller got it.

* **"Nothing arrived" was read as "nothing is coming".** The drain now waits up to `RESYNC_FIRST_BYTE` (8 s) for
  the first byte of a late reply before anything new is sent; the quiet window and the 3 s budget start with that
  byte. If none comes, the link is dropped and the daemon redials with a clean stream: a new request would merge
  with the unread one.
* **A silent HELLO is no longer resent;** the host keeps reading with the longer bound. A stale reply (somebody
  else's frame) is still drained and the HELLO resent, as before.
* Symptom to recognise: an "Invalid command format" for a verb the daemon knows, right after a command that timed
  out with "nothing arrived after … link looks aligned" in the host log.

## 2026-12-10 — `MacConnection.connect()` cost 6 s per command and stalled the port for everyone

Every `connect()` + `send_command()` from a script took 6.1 s, on any guest and any verb, while the server itself
answered a raw PING in 0.06 s. `connect()` kept a socket open that nothing ever wrote to (`send_command` opens a
fresh one per command); the control port serves one client at a time, accepted the idle socket first and waited
out its 6 s read timeout before it read the real command. Other sessions on the same port waited too. Since
2026-12-10 `connect()` only checks that the port accepts and closes at once. Symptom to recognise: a whole-second
constant on top of every scripted command, independent of the guest.

## 2026-12-10 — FileMaker 3 observed: "required handler missing" was a lost trace entry

`mac_app_analyze(observe_seconds=)` on dev2019 reported FileMaker 3 as missing the required `aevt/oapp` handler
while it received `oapp`. A second run with only GetResource and Pack8 armed showed the install (same handler as
quit/odoc/pdoc). With the full trap set the program's first ~37 calls fall into the ring's overflow every time: the
daemon's LAUNCH blocks the bridge, the launch writes more than 256 entries before the first read, and the lost
stretch sits directly before the program's first entry that was read. Since this date the report says
`not_seen_entries_lost` instead of `required_missing` / `declared_never_installed` whenever a lost stretch reaches the
program (`behaviour_diff.may_hold_own`), and says that absence is not evidence. Observing again does not help with the
same trap set: the loss is deterministic.

## 2026-12-10, later — correction: FileMaker's oapp handler was removed, not lost

The entry above blamed a lost trace entry. With ABCore's ring raised to 1024 entries (`kRingN`) nothing was lost and
the report still said `aevt/oapp` missing. The raw entries: `AEInstallEventHandler aevt/oapp` (4776), the launch's
`oapp` received (4963), `AERemoveEventHandler aevt/oapp` (4967). FileMaker 3 installs its oapp handler, uses it once
and removes it; the diff subtracted removals from installs. Since then a handler counts as installed when it was
installed at all, and `removed_after_install` names the ones taken out again. The ring overflow at launch was real
too (and is gone at 1024), it just was not what produced this finding. Lesson: read the raw entries before naming
a cause; "entries were lost" was plausible and was not checked against them.

## 2026-12-10 — PowerBook Duo: every full screenshot after the first failed

`FAIL: NewPtr shot buffer` in the Verbose log, every second full capture or every one after the first, while region
captures kept working. The daemon retains the last full frame as the delta base (~1 MB at 1152x870); beside it the
Duo had room for the new copy but not for the output buffer. Freeing the retained frame alone did not help: the
output buffer is sized for PackBits' worst case and is a little LARGER than a screen, so it did not fit into the
block just freed (measured: captures then succeeded only every other time). Since 0.8d83 a capture that runs short
gives back the retained frame AND its own copy, takes the output buffer first, copies the screen again and sends
the frame whole; the next capture re-bases. Tell-tale on any small-memory guest: full fails, region works, and the
reply is immediate (no transfer), not a timeout.

## 2026-12-11 — an Apple Event reply has more than '----': THINK's compile errors were there all along

`KAHL/MAKE` answered `reply: null` for months, so the THINK gates read the verdict off the screen (fb diff, Vision on
the Compile Errors window). The ABCore AE hook (`mac_trace` Pack8, A5 filter) showed why: THINK Project Manager puts
its answer under its OWN keywords — `AEPutParamDesc(reply, 'CMPD')` (bool: compiled) and `'CERR'` (a list of
330-byte records: kind, line, vRefNum, dirID, Str63 file, Str255 message) — declared nowhere in its aete, and the
daemon harvested only the direct parameter. Since 0.8d84 the daemon returns the reply's other parameters too, and
`mac_send_apple_event` shows them as `reply_params` (for `KAHL`, `CERR` decoded and `compiled` on top).
Second trap, same session: `MAKE` without flags kept the object of a file that had been REWRITTEN since its last
compile and answered `CMPD true` for a broken source. `CFLG:long(4)` ("Use Disk", from the aete) makes it read the
disk: measured broken → false + line, fixed → true, ~0.3 s round trip. Lesson: when a scriptable program "returns
nothing", trace its AEPutParam* calls before concluding it — the absence may be in our harvest, not in the program.

## 2026-12-16 — a search that held the bridge for four minutes, and a link that killed the emulator

* **Never search a network volume with `Files -r`.** `Files -r -f "AppleShare:" | Search /fox/` reads every folder
  over AFP; it held the guest for the whole 240 s budget and the host dropped the link. Since 0.8d86 `FIND`
  (`mac_find_files`) runs `PBCatSearch`: on AppleShare the SERVER searches (FPCatSearch, netatalk 2.2 too) —
  the whole volume in 12–27 s. Under a folder it is no faster: the search is volume-wide and the daemon filters,
  so a common name ("help") under a small folder still pays for the whole volume (31 s, with a per-folder cache).
  `Unix:` (the shared folder) offers no catalog search: `FIND` says so and names `TREE/F`.
* **`Duplicate -y Unix:x:src: MeinMac:…:src:` copies the FOLDER INTO the folder** (`src:src:`), it does not
  merge. The old sources stayed, the build would have used them. Copy files, or `src:≈` into the target, and
  check a file's date afterwards (`LISTDIR`), not the status.
* **MPW `Search` has no alternation.** `/Error|Internal|Fatal/` matches none of them and says nothing; and inside a
  `For` loop a non-matching `Search` returns status 1, which ENDS the loop unless `Set Exit 0` precedes it.
  One pattern per `Search`.
* **ILink crashed BasiliskII (SIGSEGV, `op_4210`, `CLR.B (A0)`) with clean objects.** Every `SC` log was clean; two
  things were wrong around them: `:obj:hangtask.a.o` (0.8d85's HANGKILL module) had never been assembled on
  dev2019, and `:bin:AppleBridge.new.NJ` — ILink's incremental state — was left from the d85 link while the
  `.new` it belonged to had just been deleted. With the object assembled and the `.NJ` renamed aside, the link
  took 1 s. Which of the two it was is not isolated. Before a release link: every `.o` the link line names
  exists (`Exists`), and the output's `.NJ` goes with the output (delete both or neither).
* **`ProcessRequest` took no new branch again** ("Internal error compiling ProcessRequest"): `FIND` shares the
  `LISTDIR` branch through `IsListOrFindVerb`/`ListOrFindVerb` in `fileio.c`. The next native verb should join
  that dispatcher too, not add a block.
* **A crashed guest stays "connected" until the command in flight times out.** The host held the dead link for
  the rest of `ILink`'s 240 s budget; the rebooted daemon's connection waited in the backlog meanwhile (Pit saw
  "no HELLO"). Measured: crash 10:29:28, new link 10:33:35.

## 2026-12-16 — FoxPro as a service: Do Script is synchronous, and what freezes it

Measured on dev2019 (FoxPro 2.5b) while building the order service (`mac/legacy_poc/service_gateway/`):

* **Do Script answers when the program has finished** — a `DO svc.prg` that queries, writes a result file and
  returns took 0.27 s, and the file was complete when the reply came. No polling needed.
* **In the background FoxPro is ~20× slower**: 5.6 s instead of 0.3 s for the same program; `launch_app` on the
  running FoxPro brings it front in ~3.6 s. Check PROCLIST's front flag first.
* **`ON ERROR … RETURN TO MASTER` inside a program started by Do Script froze the guest** (bridge silent,
  BasiliskII 100 % CPU, the operator restarted it). The handler that works records `ERROR()`/`MESSAGE()` and
  `RETURN`s; the program checks the flag. `LINENO()` and `MESSAGE(1)` in the message find the line.
* **An error with no handler is a modal "Program Error" dialog**, and FoxPro then refuses every Apple Event
  (-1712 on the first, -1708 after). It came from a `RENAME` onto an existing file *after* `ON ERROR` had been
  switched off: keep the handler on to the last line. Return pressed Cancel; FoxPro also opened the source in an
  editor window, which then locks the file (Cmd-W).
* **A user function's first four letters must not be a built-in's**: `getp(` is read as `GETPAD()`/`GETPRINTER()`
  ("Syntax error", "Too few arguments"). The FoxPro README's `aT[]` trap is the same rule.
* **`FPUTS` ends lines with CR LF**; use `FWRITE(h, line + CHR(13))` for Mac lines.
* **A FoxPro screen with a READ holds FoxPro**: while the Foundation sample's `Inv.app` is open, Do Script gets
  -1708. Synthetic `mac_click` reaches its push buttons (Bottom, Quit).


## 2026-12-16 — Visual FoxPro 3.0 (G4, Classic): same dictionary, silent Do Script, late wake-ups

- VFP 3.0's `aete` equals FoxPro 2.5b's: `aevt/pdoc`, `aevt/quit`, `misc/dosc` (text in, nothing out). `svc.prg` ran unchanged (only volume paths); 10 of 11 results identical to 2.5b, the free tables stay in 2.x format (header byte `03`/`F5`).
- **`Do Script` reports nothing**: a `DO` of a missing file answered status 0, no dialog, no effect. Only the result file's end marker proves a run.
- **Late execution under Classic**: 3 of 11 calls returned after 32 s, 50 s and the full 170 s timeout; the result file carried the timeout's timestamp, so VFP *started* late, not answered late. Isolated reruns: 0.2–4.6 s. Cause open (idle event loop not woken by the high-level event?). A G4 adapter needs a retry/wake-up before it can serve.
- Address VFP by creator `FOXX`, not by path: a Tiger path is not in the guest's registry.
