# Bridge-Drivable Daemon Self-Update (SWAPSELF)

Status: **implemented; verified on System 7 (Basilisk II, 2026-07-02). OS 9
validation pending** — see *Bootstrap* below.

## The problem

Updating a *running* AppleBridge daemon used to need hands on the guest:

- **Basilisk (68K):** swap via ToolServer `Rename` on the open file — needs ToolServer.
- **SheepShaver (OS 9):** no ToolServer, and the OS **locks a running application's
  file**, so the 0.8d3 rollout required a manual **Shift-boot (Startup Items off)
  + Finder rename**. The installer can't help: it *copies*, and opening the running
  daemon's file for write fails with `fBsyErr`.

## The insight

A **rename** is not a copy. The File Manager renames a file by editing its catalog
entry, not by touching the open forks — so a running application can rename **its
own** file. That is exactly what ToolServer's `Rename` did on Basilisk; the daemon
can do the same with `FSpRename`, with no ToolServer and no manual step.

## Mechanism

New wire verb **`SWAPSELF`** (daemon, `SwapSelf()` in `mac/src/fileio.c`):

1. Resolve the daemon's own file spec (`GetCurrentProcess` → `processAppSpec`).
2. Require a sibling **`<name> new`** in the same folder (the host stages it there
   first via `mac_put_file` — a fresh file, so no lock).
3. Delete any stale `<name> old` backup.
4. **`FSpExchangeFiles`** `<name> new` ⇄ `<name>` — swaps the two files' forks in the
   catalog; each name keeps its file ID. Then `FSpRename` `<name> new` (now holding the
   old binary) → `<name> old`. Reply: `Swapped`.
5. Only if the exchange is refused: the 0.8d50 way — `FSpRename` self → `<name> old`,
   `<name> new` → `<name>`, rolled back on failure. Reply:
   `Swapped by rename - an alias to the daemon now points at 'old'`.

**Why the exchange (0.8d52, 2026-11-22).** A Finder alias — the Startup Items entry —
follows the **file ID**, not the name. Renaming moved the running file's ID to
`<name> old`, so on a guest started by an alias straight to the daemon the next boot
launched the **old** binary and every update looked as if it had not taken; on
`odroid-c2` a forgotten August `AppleBridge new` came back that way and dialled the
wrong port. `FSpExchangeFiles` works on open files (it updates their FCBs, so the
running process keeps reading its own code) and leaves `<name>` with the file ID the
alias resolves. Measured on the Duo (real 68030, System 7.1): `Swapped`, dates swapped,
the new binary up after the reboot. A guest started through the watchdog (which
launches by path) was never affected.

**The bundle bit (0.8d58, 2026-11-30).** `FSpExchangeFiles` swaps the forks and the
modification dates, **not the Finder info** — that stays with the name. `WRITEFILE`
sets no Finder flags on the staged file either. So a daemon updated over an icon-less
one kept the old file's flags: no bundle bit, and the Finder showed the generic icon
although the new binary carries a `BNDL` (dev2019, 0.8d57). Since 0.8d58, `SwapSelf`
checks the staged binary for a `'BNDL'` before the swap and afterwards sets (or clears)
`hasBundle` on the file under the daemon's name, clearing `hasBeenInited` so the
Finder reads the bundle again. Both paths (exchange and rename) do it. Measured on
dev2019: bundle bit cleared by hand on the installed 0.8d58, `mac_update_daemon` →
`avBstclinmwod` (bundle set, inited cleared). The fix runs in the daemon doing the
swap, so the update *to* 0.8d58 still needs a `SetFile -a B` once.

**Stage next to the RUNNING file.** `SWAPSELF` looks for `<name> new` beside the file
the process was launched from, which need not be `HOME=` (on `odroid-c2` an alias ran a
copy in another folder). A `-43` means it found nothing there — the binary was staged
somewhere else; delete that stray `<name> new` before it is swapped in by accident later.

The running process keeps executing its own code. The caller then
**reboots**; the watchdog launches the current `<name>` — the new binary. The
rollback copy (`<name> old`) is left behind until that start, when the new daemon
removes it together with an `AppleBridgeWatchdog old` / `AppleBridgeConfig old` an
installer left (`RemoveOldBinaries`, daemon 0.8d50). A copy still open refuses the
delete and stays.

`STAT` now also reports `home=<install folder>` so the host can locate where to stage.

## Usage — `mac_update_daemon`

```
mac_update_daemon(host_path="…/AppleBridge.bin")     # host_path: fork-aware MacBinary
# then:
mac_reboot()                                         # watchdog launches the new binary
# then verify the daemon's vers (DeRez 'vers', or grep the pulled binary)
```

`mac_update_daemon` stages `host_path` as `<home>/AppleBridge new` (auto-locating
`home` from `mac_status`, or pass `mac_dir`), then sends `SWAPSELF`. It does **not**
reboot — that stays an explicit step (Basilisk needs the AppleShare boot login fed
host-side). Failure reports the File Manager code: **`-43`** = the staged binary was
missing; any other code = the OS refused the rename.

## Small Macs: the update replaces the memory setting

SWAPSELF swaps the **whole file**, and with it the memory setting the installer
wrote into the running daemon (SIZE 0 — 600 K / 1,000 K up to 16 MB of RAM,
1,000 K / 2,000 K up to 32 MB). A freshly linked daemon asks for 8 MB / 12 MB.
On a Mac with 32 MB or less that means the new daemon takes all the memory, or
does not start and the watchdog's relaunch fails silently (PowerBook Duo 230,
2026-11-22).

`mac_update_daemon` therefore reads the installed daemon first (one `READFILE`,
1.7 s on the Duo over MacTCP) and, when its SIZE 0 differs from its own SIZE -1 —
someone sized it on purpose, the installer or Get Info — copies those two sizes
into the new binary before staging it. Only the sizes travel; the new build's
flags belong to its code. It is an 8-byte patch in place, so the MacBinary keeps
its length and header. The result says `memory_carried`; a never-sized daemon (a
big guest) keeps the built-in size and the result says so in `memory_note`.
Measured 2026-11-22 with a raw 12 MB build: the Duo kept 1,000 K / 600 K and its
watchdog relaunched the daemon after `QUITDAEMON` without help; a System 7.0
guest installed by the installer kept 2,000 K / 1,000 K.

If the installed daemon cannot be read, the tool falls back to comparing what
the daemon runs in now (`STAT heaplimit=`) with what the staged binary asks for,
and returns `memory_warning` with the manual step — set Minimum / Preferred size
on the new `AppleBridge` in the Finder's Get Info **before** `mac_reboot`.
`SWAPSELF` sent directly, and a daemon copied over by hand, get none of this:
for those the manual step stands. Recovery when the restart has already
happened: `TROUBLESHOOTING.md` → *After a daemon update a small Mac has no memory left*.

## Verification (System 7)

Built the daemon at 0.8d4 (with `SWAPSELF`), ran it, staged a 0.8d5-stamped copy as
`AppleBridge new`, sent `SWAPSELF` → the daemon renamed its own running file to
`AppleBridge old` and the staged copy to `AppleBridge` (confirmed by directory
listing + `DeRez 'vers'`), then rebooted → the watchdog launched the swapped-in
**0.8d5** binary, which reconnected with ToolServer up. Host-edge tests in
`tests/test_self_update.py`.

## Bootstrap (the one manual step that remains)

Self-update only works once a `SWAPSELF`-capable daemon (0.8d4+) is **already
running** on the target. Getting that *first* 0.8d4 onto a machine still uses the
old method (ToolServer swap on Basilisk; Shift-boot + Finder rename on OS 9). From
then on, every further update is bridge-drivable. Validating this on OS 9 therefore
needs a one-time manual bootstrap of 0.8d4 on SheepShaver, then a `SWAPSELF` test —
the remaining open step. `FSpRename` of a running app is expected to behave the
same on OS 9 as System 7 (same File Manager call), but is not yet proven on-device.
