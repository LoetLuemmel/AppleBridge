# Test-bed assessment, run 1 (2026-12-05)

Raw evidence behind the article *A Measured Capability Assessment of the AppleBridge Test Bed*
(pit.390er.de, `applebridge/applebridge-test-bed-capability-assessment`).

| File | Written by | Holds |
|---|---|---|
| `results.jsonl` | `host/tools/testbed/battery.py` | one line per guest: the floor checks, command tier, transfer, screenshots, 68K/PPC builds, benchmark |
| `lifecycle.jsonl` | `host/tools/testbed/lifecycle.py` | one line per restart: seconds to drop and to come back; `operator` = what a human had to do |
| `gui.jsonl` | `host/tools/testbed/gui.py` | About-by-real-pointer lines and TBGui application lines |
| figures (`*-about.png`, `g4-*.png`, `<guest>.png`) | gui.py / the bridge / ssh screencapture | written here, **not committed** (`*.png` is ignored repo-wide); the published copies are `/images/testbed-2026-12-*.jpg` on pit.390er.de |
| `article_template.md`, `inventory.md`, `mermaid.txt`, `assemble.py` | by hand / script | the article source; `assemble.py` fills in grades and tables |

Grades: `/usr/bin/python3 host/tools/testbed/grade.py --notes`. The SE/30 (run 2) and the Duo (run 3) append to the same files.
Two `lifecycle.jsonl` lines carry an `operator` annotation added after the run (claudia, odroid-c2); the reason is in the line.
