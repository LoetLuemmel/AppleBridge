# Legacy PoC fixtures (D-036)

Programs built on purpose for the legacy-engineering proof of concept (`docs/LEGACY_POC.md`). Their **sources are not
in this repository**: the demonstrating agent gets only the binary. `manifest.json` pins each one by the SHA-256 of its
resource fork; the binary tools refuse any program not listed there, and patch only copies.

Deploy one to a guest with `mac_put_file` (MacBinary), never over the copy a test is running.

| Fixture | What goes wrong |
|---|---|
| `LostSqrt` | `sqrt` without its prototype — the WurzelRegler fault of D-030. On Basilisk II the wild write leaves guest RAM and kills the emulator process itself (host SIGSEGV), so only cxmon or real hardware can see it. |
| `FaultLab` | a key per fault class: 1 zero divide, 2 illegal instruction, 3 odd jump address, 4 bus error (**real hardware only** — on Basilisk it may kill the emulator), 5 overrun into a function pointer. |
