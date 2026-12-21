# GRILL-LOG.md format

The checkpoint of a grill, in the spec folder. A row is overwritten as its state changes. Later skills read it. Each grill writes only its own `##` section; this one writes `## Requirements grill`.

## Rows

`grill_log.py` writes every row. A verbatim text is a JSON string, so its line breaks and quotes survive.

| Row | Written by | Grammar |
|-----|-----------|---------|
| Round 0 | `row` | `- Round 0: "<the human's words>"` |
| Ledger | `row` | `- Ledger: <claim> → pending [(<citation>)] \| verified (<citation>) \| refuted (<citation>) \| unverified-external (human acknowledged)` |
| Term | `term` | `- Term: <term> → pending \| verified (<glossary path>)` |
| Policy | `row` | `- Policy: <actor or story> → permitted <roles>; denied <roles>; scope <slice or unscoped>; validation <rules>` |
| Staples | `row` | `- Staples: none`, `- Staples: <staple> → in \| out, <reason>` (1 row per staple, `<staple>` its exact `###` heading), or `- Staples: candidate <name> → <why>` |
| Integrations | `row` | `- Integrations: none (searched: <what you searched>)`, or `- Integrations: <consumer> → <what it assumes>; <the change it sees>; <how it keeps working>`, 1 row per consumer (`core/INTEGRATIONS.md`, plugin root) |
| Examples | `row` | `- Examples: <id, case and data of each worked example>` |
| Spinoff | `row` | `- Spinoff: <summary> → <pain>; <why it is out>` |
| Devil | `row` | `- Devil: pass ran by <provider>/<model> of each pass; <each finding and how it resolved>` |
| Escape | `row` | `- Escape: taken R<n>` |
| Takeover | `row` | `- Takeover: R<n> · <at>`: a new session took the page over in round `<n>`; `<n>` and `<at>` are the entry that `take-over` added |
| Session | `sync` | `- Session: <id> · page document pages/grill-<id>.json` |
| Settled, by mark | `sync` | `- Settled: <card text> · settled by mark <signal> R<n> · card <id>` |
| Settled, by note | `sync` | `- Settled: <card text> · settled by note R<n> · reading: <reading> · card <id>` |
| Settled, decided card | `sync` | `- Settled: <decision> · decided-by agent R<n> · accepted <date> · <grade>: <evidence> · reverse: <clause> · card <id>` |
| Open | `sync` | `- Open: <card text> · card <id>` |
| Carried | `sync` | `- Carried: <card text> · card <id>`: an older card with a note, returned as a new card with `carries` |
| Info | `sync` | `- Info: <card text> · card <id>`: an `info` card with a note |
| Owner note | `sync` | `  owner note on <id> (<note id>): "<the human's words>"`, under the row of its card |
| Steer | `sync` | `- Steer: <map or map node id> (<note id>): "<the human's words>"` |
| Exit gate | `gate` | `- Settled: exit gate passed <date> · session <id>` |
| Last pass | `gate`, `grill_start` | `- Last pass: R<n> · session <id>`: the current round of the session's last passed end check; `changed` of the next pass lists the points changed after round `<n>`. `grill_start` writes it at a take-over when the log has none |

A `sync` overwrites the rows it writes, and removes an exit gate row, because the document moved. It keeps the `Last pass` row.

## Exit gate

`gate` checks the mechanical part and lists every failure:

- every `Ledger` row is `verified` or `unverified-external`; no `Term` row is `pending`;
- `Policy`, `Staples`, `Integrations`, `Examples` and `Devil` rows exist;
- each active staple of each `--staples` file has a `Staples` row (`staple-unresolved`);
- the current round has an answer; no asking card of it is `open`, `blocked` or `needs_reading`; no returned card waits for a new card.
- on a version 2 page: no question for others is open (`question-open`), and each dropped question has a reason (`drop-no-reason`); with a story or a worked example on the page, every story has a worked example (`story-without-example`), and frequent, edge and risky each have one (`kind-missing`).

Before you run it, confirm each judgment check. A miss is one more round.

- Every actor, story, out-of-scope item and non-functional concern is settled.
- Every candidate term surfaced in the session has a human-verified glossary entry.
- Every actor and story has a role policy with a denied role, a data scope and a validation policy.
- Every requirement carries its pain, and every restriction survived its counter-question.
- Every validity change was walked over older records, and each record it can reject has a repair path.
- Every `Devil` finding is resolved or accepted by the human.
- Every question for others is answered, dropped with a reason or assumed.
