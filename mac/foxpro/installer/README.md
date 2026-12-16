# Install FoxPro Beaker

A one-window installer for the patched FoxPro 2.5b copy (`FoxPro Beaker`,
D-036; every patch is in `mac/legacy_poc/manifest.json`). Background and the
patches themselves: the article "FoxPro 2.5b ohne Quellcode erweitern" on the
CMS (`/applebridge/foxpro-25b-ohne-quellcode-erweitern-whoami/`).

The package lives on the AppleShare volume at `FoxPro:FoxPro Beaker 2.5b:`:
the installer plus `FoxPro Beaker`, `FoxHelp.hlp`, `FoxPro.int`,
`FoxPro Readme`, `Read Me` and `Microsoft:Help:` (Microsoft Help, Help On
Help, FoxPro Help).

What it does:

- asks for the **registered name** (at most 31 characters - `WHOAMI()`
  returns no more) and writes it into the INSTALLED copy: `DATA 0` at `$A56A`,
  a Pascal string XORed with `$A6` in a 64-byte field. It first checks the
  size of `DATA 0` (56 248) and the plain `sxfs 00 01` in front of the field,
  and writes nothing into a FoxPro it does not recognise;
- copies the program next to an existing `Microsoft FoxPro` folder (else into
  a new `FoxPro Beaker` folder) and the help engine into
  `System Folder:Microsoft:Help`. Files already there are kept; `FoxPro
  Beaker` is replaced (an open copy is renamed aside). An Office-generation
  `Microsoft Help` (creator `MSH2`) is never overwritten, only reported;
- reads every copy back (both fork lengths, `CODE 0`), with the fork copy,
  `ClearDestination` and `VerifyCopy` taken from `mac/installer/installer.c`.

No modal dialogs (an Alert starves the daemon), and the copy yields per 32 KB.
Return = Install, then Return = Done.

Build (dev2019, sources in `MeinMac:MPW:BeakerInst:`):

    mac_build project_dir=MeinMac:MPW:BeakerInst: app_name=BeakerInstaller
              rez_file=MeinMac:MPW:BeakerInst:beaker_installer.r creator=FXBi

then `Duplicate` it into the package as `Install FoxPro Beaker`. Two
`mac_build` gaps met on the way: an `app_name` with spaces breaks the Link
line, and a bare `rez_file` name is not looked up in the project folder.

Verified 2026-12-16 on dev2019, run from the AppleShare package: 8 of 8 items,
name "!Beaker"; then `? WHOAMI()` -> `!Beaker` and About FoxPro shows it.

Unexplained: with `memcpy(name, *TEGetText(te), n)` the name came out empty
when the installer ran from AppleShare (teLength 7, first byte '!'), but not
when it ran from MeinMac. A plain loop fixed it; the cause was not chased.
