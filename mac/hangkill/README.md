# The dead-man switch for a hung application (HANGKILL=, daemon 0.8d85)

A front application that stops yielding freezes the whole cooperative machine. Until now the only way out was
`host/hang_watch.py`, which restarts the emulator and loses all state. This switch ends just the hung
application, the way a person would: Command-Option-Escape, then a click on **Force Quit**. It does this from
interrupt level, because once the front application hangs the daemon gets no time at all.

**Off by default.** Turn it on in AppleBridgeConfig (*Hung Applications*: 30, 60 or 120 s), with `HANGKILL=<seconds>`
in *AppleBridge Prefs* (the daemon picks up a change within ~5 s), or for one session with the `HANGKILL:<seconds>`
verb. `HANGKILL` alone reports its state (`state= limit= prefs= fires= last= maxstall= click=`). The cost: an
application that legitimately computes that long without yielding is ended too.

| Part | What it is |
|---|---|
| `mac/src/hangtask.a` | a system-heap block: the jGNE filter, and a VBL task that watches, fires and clicks |
| `mac/src/hangkill.c`, `mac/include/hangkill.h` | installs it (once, found again through the VBL queue), sets the limit, computes the click point |
| `hkarm.c` | MPW test tool: `hkarm <s>` arm, `hkarm -<s>` observe only (counts, never fires), `hkarm 0` off |

## How it decides that an application hangs

A tick counts as *stalled* when all three hold:
1. no process fetched an event (jGNE filter, `$029A`, which is global; a runtime trap patch would not be);
2. `CurrentA5` did not change since the last tick, i.e. no context switch;
3. the current process is not the daemon.

After *limit* stalled ticks in a row it fires, then cools down for ten seconds.

## Measured on mbp2013 (System 7.6.1, 1024×768), 2026-12-11

| Situation | Longest stall | Result |
|---|---|---|
| idle, 45 s | 59–61 ticks | nothing |
| ToolServer busy 28 s (DeRez of System + Finder) | 59 ticks | nothing |
| a standing modal alert (MPW `Alert`, 25 s) | 62 ticks | nothing: ModalDialog fetches events |
| `KTHangOSE`, an `OSEventAvail` loop (like Visual Architect's polygon tool) | grows | ended, bridge back by itself in ~16 s (10 s limit) |
| `KTHangSpin`, a loop that calls no trap at all | grows | ended likewise; with the 60 s prefs setting in 65 s |

Each of these was also run armed at 10 s. Nothing fired falsely, and every hang was ended by exactly one fire.

## What it took (each cost a run)

- **The Force Quit dialog is not a window.** It is in no window list (the front window at interrupt time had
  `windowKind` 0), and its loop never calls jGNE: it polls the hardware. That is why Return does not confirm it
  while the `MBState` click does. So the button's position comes from the screen:
  centre + 105, menu bar + (height − menu bar − 122)/5 + 97, i.e. the system alert position for a 445×122 dialog.
  This was measured at 1024×768 only; **another resolution is unverified.**
- **The Process Manager runs the dialog inside `PPostEvent`.** The post of Command-Option-Escape does not
  return while the dialog stands; the next ticks re-enter the VBL task. With the state set *after* the post, the
  switch fired twice on consecutive ticks. It is now set before the post.
- **jGNE alone is too thin a pulse:** it counts only real events, about one per second when idle. A context switch
  is the second pulse, and the daemon's own A5 the third.
- **Never fire at a healthy machine:** the dialog then names the process that read the key (the daemon,
  ToolServer), and the guest froze every time (measured three times, `mac/killtest/README.md`). The three-way
  stall rule is what keeps it away from that.
- A limit of 600 s overflowed the word of ticks and fired at once; it is capped at 540 s.

## Ending a hung application on purpose

The switch is also the "terminate" the MCP lacked. `HANGKILL:1` arms it with a one-second limit, and the next
hang is ended within about three seconds. Set it back afterwards (`HANGKILL:0`, or the prefs value returns
once the file changes). A program that is *not* hung cannot be ended this way, by design: use `QUIT:<sig>`.
