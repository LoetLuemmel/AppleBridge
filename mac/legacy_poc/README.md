# Legacy PoC fixtures and patch record (D-036)

**Fixtures:** programs built on purpose for the legacy-engineering proof of concept (`docs/LEGACY_POC.md`). Their
**sources are not in this repository**: the demonstrating agent gets only the binary. `manifest.json` pins each one by
the SHA-256 of its resource fork.

**Patch record:** any program may be patched — only ever a copy, the original never touched, emulator first. Every
patch is recorded under `patches` in `manifest.json`: the original's SHA-256, the patch, the result's SHA-256, guest
and date. The record says what was done; it does not limit what may be done.

Deploy a fixture to a guest with `mac_put_file` (MacBinary), never over the copy a test is running.

| Fixture | What goes wrong |
|---|---|
| `LostSqrt` | `sqrt` without its prototype — the WurzelRegler fault of D-030. On Basilisk II the wild write leaves guest RAM and kills the emulator process itself (host SIGSEGV), so only cxmon or real hardware can see it. |
| `FaultLab` | a key per fault class: 1 zero divide, 2 illegal instruction, 3 odd jump address, 4 bus error (**real hardware only** — on Basilisk it may kill the emulator), 5 overrun into a function pointer. |
