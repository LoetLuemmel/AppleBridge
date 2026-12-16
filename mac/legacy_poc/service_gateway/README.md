# Service Gateway PoC: historic Mac programs as services

A proof of concept for section 2.B of the planning page *Was wäre das Mehr, der Vorteil?*: programs running on a
classic Mac guest become services that a modern application or an AI agent calls over REST/OpenAPI. It is an
application ON the bridge, not part of it — it reaches the guest through the bridge's own tool layer
(`mcp/tools.py`), and it adds nothing to the bridge's MCP tools. The decision and its evidence: D-040 in
`DECISIONS.md`.

```
Application ──REST──┐                        ┌─ document.convert  → ClarisWorks 4.0 + MacLinkPlus (Apple Events)
                    │  service_gateway       │
Agent ─────REST─────┤  (REST, OpenAPI)       ├─ vector.render     → macps2pdf / Ghostscript 8.12 (Apple Event)
                    │  service_bus           │
                    │  jobs, one queue/guest └─ postscript.render → macps2pdf
                    └──── call_tool (mcp/tools.py) ──▶ host_server ──▶ daemon ──▶ the program
```

## Contract, not program

A service names what it does: `document.convert` takes a word-processing file from 1984–1997 (MacWrite, Word 3–6,
WordPerfect, WriteNow, AppleWorks, ClarisWorks …) and gives back RTF, Word 6/7, Word Mac 5 or WordPerfect 5.1.
Which program does it, and with which Apple Events, is the adapter's business (`ClarisAdapter`,
`GhostscriptAdapter` in `service_bus.py`). The catalog (`GET /v1/services`) says which program carries each
contract today, but the contract does not depend on it; swapping the program swaps the adapter.

The OpenAPI document (`GET /openapi.json`) is generated from the same `SERVICES` table the gateway validates
against.

## Running it

```bash
/usr/bin/python3 mac/legacy_poc/service_gateway/service_gateway.py --guest odroid-c2   # :8095
curl -s localhost:8095/v1/services
curl -s -X POST localhost:8095/v1/jobs -H 'Content-Type: application/json' \
     -d '{"service":"vector.render","input":{"scene":{"size":[200,100],"objects":[
          {"type":"oval","x":20,"y":20,"w":60,"h":60,"fill":"#e8a33d"}]}},"output":{"format":"png"}}'
curl -s localhost:8095/v1/jobs/<id>                                 # queued → running → done | failed
curl -s -o out.png localhost:8095/v1/jobs/<id>/result
```

A `document.convert` input is `{"file": <base64>}` — a plain file from any system. A word-processing document
keeps its text in the data fork (the resource fork of a MacWrite II or Word 5 file holds 350 bytes of window and
print settings), but the Mac **file type** is what tells ClarisWorks which import translator to use. So the gateway
recovers it, in this order: `"mac_type"` if the caller gives one; MacBinary, which carries type and creator; the
file's first bytes (`SIGNATURES` in `service_bus.py`: Word Mac 3–5 `FE 37 …`, MacWrite II `00 2E 00 2E`,
ClarisWorks `BOBO` at offset 4); its name extension (`.mcw`, `.mwii`, `.cwk` …); otherwise `TEXT`, which suits the
PC formats (WordPerfect, Word for DOS/Windows, RTF) because MacLinkPlus reads those by content. The job records how
the type was found (`input_summary.type_from`).

The gateway also serves a demo page at `/` (`service_demo.html`): upload or pick a sample
(`APPLEBRIDGE_SERVICE_SAMPLES`, a folder of files), follow the job, download the result. The page carries no data
and loads without the token; everything it fetches needs it.

Settings (environment or flags): `APPLEBRIDGE_SERVICE_PORT` (8095), `_BIND` (127.0.0.1), `_TOKEN` (required for
any non-loopback bind; sent as `Authorization: Bearer`), `_GUEST`, `_HOME` (job store, default
`~/.applebridge/service/`), `_CLARIS_PATH`, `_GS_PATH` (the programs' paths on the guest).

## Jobs

- **Asynchronous.** `POST /v1/jobs` answers `202` with the job at once; the guest is an emulated 68030 that runs
  one job at a time. An optional `callback` URL is POSTed the finished job.
- **One queue per guest.** One worker thread per guest; jobs never overlap on one Mac.
- **Restart-safe.** Each job is a JSON file under `jobs/`, its input under `inputs/` until it finishes. At start a
  job left `running` is run again once (its guest files carry the job id), a second interruption fails it.
- **Checked by the artefact.** A result is accepted only if its first bytes are the format asked for (`{\rtf`,
  `%PDF`, the PNG signature …), because both programs can report success and deliver something else.

## What the adapters absorb

| Program | Behaviour | What the adapter does |
|---|---|---|
| ClarisWorks 4.0 | cold start opens the modal "New Document" dialog, which no Apple Event gets past | sends Escape after launching |
| ClarisWorks 4.0 | `save … using <name>`: an unknown translator name is ignored and the document saved as ClarisWorks; with `as "TEXT"` the translator used last is taken | names the translator exactly (as in the guest's `XTND Translator List`), never sends `as`, checks the result's bytes |
| MacLinkPlus | its HTML and text translators are listed but not offered for export | the contract offers only the four measured export formats |
| MacLinkPlus | a one-time registration notice and a format chooser appear on first use | the adapter cancels a dialog that blocks a job; first use on a new guest is done once by hand |
| macps2pdf | writes the file, then waits at `GS>` without answering the event, and answers every later event "busy" (-1708) | ends each command line with `-c quit`; on busy, quits and relaunches; on a timeout, the file decides |

## Adding a service

1. Find a program whose Apple Events can do the work: `mac_app_terminology`, then try it with `mac_ae_call`.
2. Add the contract to `SERVICES` (input and output schema, summary, `implementation`) and its validation to
   `prepare`.
3. Write the adapter's `run(job_id, payload, output, host_dir) -> (path, timings)`, raising `JobFailed`.
4. Test it against the fake guest in `tests/test_service_gateway.py`, then live.

## Not (yet) in the bridge

No MCP tool: an agent uses the REST interface like any other client. A tool (one generic `mac_service`, D-033)
belongs in the bridge only once a service has proven itself beyond this demonstration; the programs' paths are
those of odroid-c2 (`APPLEBRIDGE_SERVICE_CLARIS_PATH`, `_GS_PATH` for any other guest).
