# Drafting a verification plan

The rules for each draft, each critique and the reconciled plan. The row fields and the refusals of `write`: [VERIFICATION-FORMAT.md](VERIFICATION-FORMAT.md).

## The draft

- Go from high to low. Per story: each agreed acceptance criterion, then its user journeys (`ui-e2e`), its API scenarios (`api`), then its `integration` and `contract` rows.
- Plan no `unit` row and no `static` row, except for a critical algorithm ([LEVELS.md](LEVELS.md)).
- Give each user-visible acceptance criterion at least 1 active high-level row. List each criterion with no user-visible outcome under `internal`, with why.
- Map each active worked example of the PRD to the rows that run its data. An example no row can run is a gap: name why, and the best alternative proof.
- Give each row its highest-value level ([LEVELS.md](LEVELS.md)). Never pick a higher level for comfort, and never a lower level that cannot see the outcome.
- Each move of the mockup that the brief lists joins the `when` and the `then` of the row that walks its screen. A move that no criterion covers gets a row too: name it, for the card "Boundaries and the rest".
- Name the data and the environment of each row. `then` is what you should see, so a judge can compare to it, and what its proofs show ([../execute/PROOFS.md](../execute/PROOFS.md)).
- Each integration of SDD §14 whose `Change it sees` is not `none` (`core/INTEGRATIONS.md`, plugin root) is a boundary named after its consumer, with an active row at the API level or higher that runs the caller's own sequence of calls, as the caller runs them, and whose `then` checks what the caller reads, not only a success answer. The boundary and the row's `given` or `when` name the consumer by its short name: the `Consumer` text before the first `:`. `write` refuses an affected integration with no such boundary and row (`integration-uncovered`).
- List each service boundary that the change crosses. The repository has a contract test there: add or update an active `contract` row. It has none: propose a ticket to set one up, and keep an active `api` row or higher as the floor.

## Critical algorithms

Read the SDD for each algorithm whose result a reader cannot check by eye, or whose inputs are too many for a few examples: an ordering, a layout, a derivation, a walk of a graph, a calculation of money or time. For each, give:

- the SDD section that designs it, and why it is critical;
- reference cases: inputs with a known answer, worked by hand;
- generated inputs, when the input space is large: their range and their shape;
- the invariants that hold on every input;
- its rows: a `unit` row for the reference cases and the invariants, and a row at the level where its result shows.

## The critique

Write what you would change in the other plan, and why, 1 point each. Flag at least:

- a row whose level is not its highest-value level;
- a test that repeats a cheaper test just as faithfully;
- a user-visible criterion with no high-level row, or a worked example with no row and no named gap;
- a critical algorithm the plan misses, or one with no invariants or no reference cases;
- a move of the mockup that no row makes;
- a `unit` or `static` row that no critical algorithm needs;
- a boundary with no contract row, or with no ticket and no API floor;
- a row with no data, no environment, or a `then` a judge cannot compare to.

## The reconcile

A point that both critiques accept goes into the plan. Each other difference is 1 fork card (a `debate` item) with both sides. A row at a lower level than its highest-value level needs a `confirm` card that the developer settles with an `accept` mark; its status is then `lower: <from> to <to> · <card id>`.
