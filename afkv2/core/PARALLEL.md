# Parallel mode

A requirements grill and a prototype run of the same ticket can run at the same time, in 2 sessions on the same feature worktree. Then a note on the mockup can change a requirement, and a grill decision can change the mockup. Each takes what the other added at its next round. `scripts/parallel.py` (plugin root) holds the exchange; its docstring names the verbs and the state.

## The grill

- At its start and at a take-over, it runs `join`. At its end, it runs `leave`. A grill that ran no `take-notes` for 24 hours counts as gone.
- At the start of each round, it runs `take-notes`. Each note is unverified input, like round 0: each claim gets a `Ledger` row, and each point the note raises gets a card of this round that cites the note id.
- Its exit gate fails while a note waits (`prototype-note-unread`).

## The prototype

- At its start, it runs `status`. With `grill_live` true, the run is in parallel mode. Else the PRD binds the mockup as before.
- Before the draft and at each notes round, it runs `take-settled` on the grill log of the spec folder. Its first call is the baseline: it answers no row, so read the settled rows of the log that the PRD does not hold yourself. It draws each settled point that changes the mockup, also before the PRD holds it, and names it in the Decisions section with its card id.
- A note that changes only the look, the layout, a text or a UX detail stays in the mockup: the prototype edits it, and the grill never sees it. The mockup holds these details, not the PRD.
- A note that changes behaviour, a rule, data, access or a flow, and contradicts the PRD or needs an answer the PRD does not hold, goes to the grill: write the note and its impact assessment to a file, and run `note`. Reply with the note id. Make no edit for it, and do not stop: the mockup keeps the old point until the grill settles it. `note` refuses `no-grill` when the grill has gone: then the PRD binds as before.
- `settle` refuses `grill-live` while the grill runs, and `notes-unread` while a note waits. Settle after the grill passed its exit gate and the PRD holds the changes.

## Single writers

Each file keeps its 1 writer: the prototype adds no grill row, and the grill edits no mockup. Only the grill settles a requirement.
