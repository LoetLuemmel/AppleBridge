# Ending a hung guest process — spike (2026-12-11)

System 7.6.1 has no public call that ends another process: `KillProcess` is in none of the THINK C 7 headers,
THINK Reference 2.0, *Inside Macintosh: Processes* (1994, which documents only `ExitToShell`, "terminate your
application") or Universal Interfaces 3.0.1 (Dev.CD Jan 98). The Process Manager's `_OSDispatch` ($A88F) table on
mbp2013 holds selectors $00–$6A with no bounds check. Unused entries, $50 among them, point at a stub that calls
`SysError 12`, so probing an unknown selector crashes the guest. What 7.6.1 does have is Force Quit
(Command-Option-Escape), and that is what this spike drives.

| File | What it is |
|---|---|
| `hang.h` + `normal.c`, `hangose.c`, `hangspin.c` | test apps: three seconds of normal `WaitNextEvent`, then nothing (control), an `OSEventAvail` loop without a yield (like Visual Architect's polygon tool), or a bare loop that calls no trap at all |
| `keytask.a` | a VBL task that plays key steps (`PPostEvent` with stamped modifiers + the KeyMap bits at $0174), the keyboard sibling of `mac/src/ptrtask.a` |
| `fqarm.c` | MPW tool: `fqarm <delay ticks> [confirm ticks]` installs keytask in the system heap and holds Command-Option-Escape after the delay |

Build on the guest (MPW tool; this MPW has no `Runtime.o`, the tool environment is `IntEnv.o`):

```
Asm keytask.a -o keytask.a.o
SC fqarm.c -o fqarm.c.o
Link -t MPST -c "MPS " -o fqarm fqarm.c.o keytask.a.o "{LIBS}CLibraries:StdCLib.o" ∂
     "{LIBS}Libraries:Interface.o" "{LIBS}Libraries:IntEnv.o" "{LIBS}Libraries:MacRuntime.o"
```

The apps build with `mac_build` (names without spaces: `KTNormal`, `KTHangOSE`, `KTHangSpin`).

## Measured on mbp2013

1. **Command-Option-Escape from the daemon's own `KEY` verb freezes the guest.** The Force Quit alert opens in
   the daemon's context, in the middle of its network handling. It never finishes drawing (no text, no buttons
   labelled) and the guest stays at 101 % CPU. Only an emulator restart helped.
2. **Force Quit always targets the process that reads the key first.** With a healthy front app the daemon's
   event loop reads it first, and the alert asks "Force “AppleBridge” to quit?". That alert froze the guest as well.
3. **With the front app hung the daemon gets no time, so the hung app is the target.** `fqarm 600` (10 s) before
   launching the hang app put up "Force “KTHangOSE” to quit?" or "Force “KTHangSpin” to quit?". The alert came
   even for the bare loop that calls no trap.
4. **Return does not confirm the alert** (neither button carries the default frame). A click on "Force Quit",
   pre-armed with `mac_pointer` as a VBL gesture (one 720–900-tick wait step, then press/release at (617,242) on
   1024×768), ended both apps. The bridge answered again (KTHangSpin: silent at 7.5 s and 12.9 s, back with the
   app gone at 22 s), and the Finder came to the front at 5 % CPU.

So a hung application can be ended without restarting the emulator, provided the key and the click are armed
*before* the hang: once the front app hangs, the daemon can no longer receive a command. Never fire Force Quit
while the daemon is healthy, because the alert then targets the daemon (finding 2).
