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
                    │  jobs, one queue/guest ├─ postscript.render → macps2pdf
                    │                        └─ orders.query / .place → FoxPro 2.5b, svc.prg (Do Script)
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

## The order system of 1992 (FoxPro)

`orders.query`, `orders.place` and `orders.reset` make Microsoft's FoxPro 2.5 *Foundation* sample — an order
system with its own DBF tables (500 customers, 290 parts, 206 invoices with 1,363 lines, 32 salesmen, 6 offices) —
a service. Resources over the same jobs:

```
GET  /v1/orders/customers?name=comp&city=Bos&state=MA&limit=50
GET  /v1/orders/customers/A6294          one customer and the invoices
GET  /v1/orders/invoices/1054            one invoice and its lines
GET  /v1/orders/parts?name=classic&low_stock=5
GET  /v1/orders/sales                    per salesman (GROUP BY) and office
POST /v1/orders  {"cno": "A6294", "items": [{"pno": "C7280", "qty": 2}], "salesman": "175"?}   -> 201
POST /v1/orders/reset                    demonstration: the sample's tables as Microsoft shipped them
```

A resource waits for its job (`Prefer: wait=N`, 30 s by default) and answers with the data; still running after
that, it answers 202 and the job. svc.prg's reasons become HTTP: NOTFOUND → 404, STOCK/INVALID → 422, BUSY (FoxPro
refuses Apple Events: a program or a dialog holds it) → 503, a FoxPro error → 502. `Prefer: wait` works on
`POST /v1/jobs` for every service.

**How it runs.** `foxpro/svc.prg` is uploaded once per version as `svc<hash>.prg` into `MeinMac:Service:foxpro:`
and compiled; the tables are a copy of `Goodies:Fndation:DBFS` in `MeinMac:Service:foxpro:DBFS:` (the sample
stays untouched). A job writes `work:j<id>.req` (`key=value` lines, `item=PNO,QTY`), sends Do Script
`DO "…svc<hash>.prg" WITH "<op>", "j<id>"`, and reads `work:j<id>.out`: sections `@name`, a header of
`field:type` (C, N with decimals, D, L, M), TAB-separated rows, and as the last line `#OK` or `#ERR <kind> <text>`.
Without that line the answer is incomplete and the job fails; svc.prg writes `.tmp` and renames it at the end.
A retried job whose `.out` is already there is read, not run again (an order must not be booked twice).

**Who wrote the rules.** The sample carries screens only. The booking in `order` is ours, written for this
demonstration in the sample's schema: customer, every part and the whole order's stock are checked before
anything is written (one failure, no change); then, under `FLOCK()` on all six tables, the next invoice number,
the invoice and its lines at the part's current price, stock down, the part's, customer's, salesman's and office's
year-to-date figures up. The salesman is the one given, else that of the customer's latest invoice, else the first
of the customer's office. In a real deployment these would be the customer's own `.prg`.

**The proof.** The sample's own invoice screen (`Inv.app`, copied next to `DBFS:` because it opens
`dbfs\invoices.dbf` relative to the default folder) shows a booked order at once:
`SET DEFAULT TO "MeinMac:Service:foxpro:"`, `DO "MeinMac:Service:foxpro:Inv.app"`, *Bottom*. While the screen is
open FoxPro answers no Apple Event, and the API answers 503; *Quit* frees it.

Measured on dev2019, 2026-12-16: a query or an order takes 0.3–0.6 s in FoxPro and under 1 s end to end; three
orders posted at once were booked one after the other (1.0 / 1.8 / 2.8 s), while odroid-c2 converted a document
beside them. In the background FoxPro needs ~5.6 s for the same work, so the adapter brings it front (~3.6 s, only
when it is not already). The FoxPro traps that shaped svc.prg are in its header and in `docs/OPERATING_NOTES.md`.

Run the gateway with the order family on the guest that has FoxPro:
`--guest odroid-c2 --guest-for orders=dev2019` (or `APPLEBRIDGE_SERVICE_GUEST_FOR`), FoxPro's path in
`APPLEBRIDGE_SERVICE_FOXPRO_PATH` if not `MeinMac:Microsoft FoxPro:Microsoft FoxPro`. Its patched copy
*FoxPro Beaker* (same creator) must not be running; the adapter refuses rather than guess which one an Apple
Event reaches.

## Not (yet) in the bridge

No MCP tool: an agent uses the REST interface like any other client. A tool (one generic `mac_service`, D-033)
belongs in the bridge only once a service has proven itself beyond this demonstration; the programs' paths are
those of odroid-c2 and dev2019 (`APPLEBRIDGE_SERVICE_CLARIS_PATH`, `_GS_PATH`, `_FOXPRO_PATH` for any other guest).
