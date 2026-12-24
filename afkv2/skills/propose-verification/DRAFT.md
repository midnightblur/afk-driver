# Drafting a verification plan

The rules for each draft, each critique and the reconciled plan. The row fields and the refusals of `write`: [VERIFICATION-FORMAT.md](VERIFICATION-FORMAT.md).

## What the change affects

A feature is more than what it adds. Before any row, list each existing aspect of the product that the change affects: a flow of work, a kind of item, a screen, a background job, a message, a report, a right. The use of what the feature sets up is an affected aspect too: a rule, a template or a setting proves nothing until somebody works under it.

1. **Find them.** Start from the seams and the integrations of SDD §14, then read the code. From each thing that the change touches, follow each caller and each reader to the place where a person or a system meets it. The specs often name only the setup, so the code decides.
2. **State what to expect.** For each aspect: who uses it, how they reach it, what they see differently after the change, and what stays the same. The specs do not say what to expect: that is a gap, never a guess.
3. **Prove each one in use.** Each aspect has at least 1 active high-level row in which its user does their work, or its job really runs. A row that only sets the feature up proves no use of it. Its `criteria` name the criterion whose change reaches the aspect, also when that criterion does not mention it. Each kind of item gets its own row: kinds that share code still break apart.
   - **From start to end.** A flow of work that the change affects gets `acceptance` rows: for each kind of item, 1 row per end that it can reach. The row makes the item itself, by the way in that people use (a screen, an API, a command or a file), and each person who acts takes their turn. Its `given` holds only what those people would find there, never an item halfway.
   - **As in real life.** In an `acceptance` row, people sign in as real users do, with the rights that a normal user gets, and the background jobs run by their own trigger. `environment` says how. It names each stand-in, and what that stand-in can hide.
   - **Each move.** An aspect with states or steps: list each move of each kind of item, also refuse, send back, recall and cancel. Each move is in the `when` of a high-level row that makes it as its user does, or has a reason why none can. 1 row can make many moves. An aspect with no states needs no list.

Leave out an aspect that the change does not reach. A small change can affect only 1.

## The draft

- Go from high to low. First the rows of each affected aspect, by "What the change affects". Then per story: each agreed acceptance criterion, then its user journeys (`ui-e2e`), its API scenarios (`api`), then its `integration` and `contract` rows.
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

- an existing aspect that the change affects and the plan misses: search the code yourself before you read the list of the other plan;
- an aspect whose rows only set the feature up, or start with an item halfway;
- a kind of item, an end or a move with no row and no reason;
- an `acceptance` row whose people do not sign in as real users do, or whose job the test starts by hand, with no stand-in named;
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
