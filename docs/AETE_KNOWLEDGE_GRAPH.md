# The aete knowledge graph: one model across a guest's scriptable programs

Phase 6 of the aete plan (*Was könnten wir mit dem Auslesen von AEte Resourcen mehr erreichen?*,
section 5): the registry answers questions about one program at a time; a planner that combines
programs needs the relations *between* them. This note fixes what the graph is, what it is built
from, and what it does not claim.

## What the data supports (dev2019, 352 distinct scriptable programs, measured 2026-12-10)

- **Concepts shared by code.** 58 class codes are declared by more than one program — `capp` 67,
  `cwin` 57, `docu` 36, `file` 13, the text classes (`cha `, `cwor`, `cpar`, `ctxt`) 6–11.
- **Synonyms.** A code is the identity, a name is local: `ctbl` is "table" in two programs and
  "layout" in FileMaker 3; `crow` is "row" or "record", `ccol` "column" or "field". Matching by
  name would split one concept and join two different ones.
- **Containment.** 1,368 element edges (class *A* contains elements of class *B*, by which key
  forms). From them follows the path from the application to any class — the skeleton of an
  object reference, which is what a caller of `mac_ae_call` must otherwise assemble by reading
  the whole object model.
- **Hand-offs by type.** An event's reply type and its parameter types say what can flow from
  one program to another: 26 events return a file reference (`alis`) and 127 take one; 183
  return `TEXT` and 537 take it. Wildcards (`****`, `obj `, four spaces) say nothing and are
  left out.

## The model

Nodes: **program** (creator), **concept** (a class code), **type** (a descriptor type code).
Edges, each carrying the program it comes from:

| Edge | From → to | Source in the aete |
|---|---|---|
| `declares` | program → concept, with the program's own name | class |
| `contains` | concept → concept, with the key forms | element |
| `inherits` | concept → concept | the `c@#^` property |
| `produces` | program → type, via an event | reply type |
| `consumes` | program → type, via an event and its argument | direct or named parameter type |

Built on the host from the registry cache (`aete_tools.load`), stdlib only (D-007); no guest
traffic, no second store — the cached `aete`s stay the single source.

## Questions it answers (`mac_aete_query`)

- **`concept`** — one concept across programs: who declares it, under which names, what it
  contains, and how each program reaches it.
- **`path`** — in one program, the containment path from the application to a class, returned
  as a JSON object reference with placeholders, ready for `mac_ae_call`.
- **`handoffs`** — between two programs, the pairs *(A's event returns T, B's event takes T)*,
  specific types first (a file reference says more than a number).

## What it does not claim

- **A shared code is not shared data.** FileMaker's `crow` and a spreadsheet's `crow` are the
  same *kind* of thing, not the same records. The graph says where a planner may connect two
  programs, not that the connection carries meaning — that is the planner's job, checked live.
- **Declared is not implemented.** An `aete` describes an interface; a declared element or
  event can still answer `errAENotAnElement` or `errAEEventNotHandled`. Every path and hand-off
  is a hypothesis until a call answers.
- **Types are as declared.** Many programs declare `TEXT` where they return styled text, or
  `****` everywhere; the graph does not guess past the declaration.
- **Relations the `aete` does not carry** (which file types a program opens: `BNDL`/`FREF`;
  menu-only functions: `MENU`) are outside this model. They would come from resource maps, the
  Application Analyzer of the article's section 6.
