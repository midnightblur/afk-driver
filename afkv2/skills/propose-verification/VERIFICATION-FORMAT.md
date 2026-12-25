# VERIFICATION.md format

`scripts/verification_files.py write` writes `VERIFICATION.md` from a plan file (JSON). Never edit the file by hand: its readers parse it. This page gives the plan file, the written file, and each refusal.

## The plan file

```json
{
  "ticket": "<ticket key>",
  "app": "config",
  "rows": [{"id": "VR-001", "criteria": ["AC-001"], "story": "1", "given": "...", "when": "...", "then": "...",
            "level": "ui-e2e", "data": "...", "environment": "...", "status": "active"}],
  "internal": [{"criterion": "AC-004", "why": "..."}],
  "boundaries": [{"boundary": "...", "contract": false, "rows": ["VR-002"], "ticket": "..."}],
  "examples": [{"example": "WE-01", "rows": ["VR-001"]},
               {"example": "WE-02", "gap": "...", "alternative": "..."}],
  "algorithms": [{"name": "...", "design": "<SDD section>", "why": "...", "reference": "...", "generated": "...",
                  "invariants": "...", "rows": ["VR-003"]}]
}
```

- `app`: `"config"`, the proven live block of the repository config, or `{"none": "<card id>"}`, a card that the developer settled with an `accept` mark. The same card in the current file needs no new mark.
- `internal`: each acceptance criterion with no user-visible outcome, with why. Every other active criterion of the PRD is user-visible.
- `boundaries`: each service boundary that the change crosses. `contract` true: the repository has contract tests there.
- `examples`: each active worked example `WE-NN` of the PRD, once: the rows that run its data, at least 1 live; or the gap, why no row can run it, and the best alternative proof. A PRD with no worked example needs none.
- `algorithms`: each critical algorithm of the SDD ([DRAFT.md](DRAFT.md) "Critical algorithms"): every field is text, `generated` may be null, and `rows` names at least 1 live row.

### The plan row (VR-NNN)

| Field | Value |
|-------|-------|
| `id` | `VR-NNN`, 3 digits. Never change or reuse an id. Retire a row in place. |
| `criteria` | a list of PRD ids `AC-NNN`. Empty only on a low-level row with no user-visible outcome. |
| `story` | the story number or the journey name, or null; a number is written as text |
| `given`, `when`, `then` | 1 sentence each. `then` is what you should see; the judge compares to it. |
| `level` | `integration`, `contract` (tier low); `api`, `ui-e2e`, `acceptance` (tier high). `unit` (tier low) only on a row that a critical algorithm names. A retired row keeps an older level, `static` or `unit` ([LEVELS.md](LEVELS.md)). |
| `tier` | optional; derived from `level`. A mismatch refuses. |
| `data`, `environment` | the test data and the environment, or null |
| `status` | `active`, `retired: <why>`, or `lower: <from> to <to> · <card id>` |

A row has no owner: the plan cut gives each row its subtask.

The level of a row is its highest-value level ([LEVELS.md](LEVELS.md)). A row that repeats a cheaper row just as faithfully is a critique point.

`lower: <from> to <to> · <card id>`: the developer accepted the lower level `<to>` in place of `<from>`, by an `accept` mark on that card; an option letter accepts nothing. The accept stays for later sessions: a row that the current file holds with the same criteria, given, when, then, level and status needs no new mark. A change of one of them does. `level` is `<to>`. A `lower:` row counts as live, as an `active` row does.

## The written file

```markdown
# Verification plan — <ticket key>

> Parent PRD: PRD.md
> Parent SDD: SDD.md
> App: config · proven at <proven_head> on <proven_at>
> Proofs: 1
> Last updated: <date>

## Coverage

> Coverage: <n> of <m> user-visible criteria have a live high-level row; <k> have no user-visible outcome; <e> of <w> worked examples have rows, <g> are a named gap

| Criterion | Rows | Levels | Proof |
|-----------|------|--------|-------|

## Worked examples

| Example | Rows | Gap | Alternative |
|---------|------|-----|-------------|

## Critical algorithms

| Algorithm | Design | Why | Reference cases | Generated inputs | Invariants | Rows |
|-----------|--------|-----|-----------------|------------------|------------|------|

## Plan rows

| Id | Criteria | Story | Given | When | Then | Level | Tier | Data | Environment | Status |
|----|----------|-------|-------|------|------|-------|------|------|-------------|--------|

## Criteria with no user-visible outcome

| Criterion | Why |
|-----------|-----|

## Boundaries

| Boundary | Contract test | Rows | Ticket |
|----------|---------------|------|--------|
```

`> Proofs: 1`: each test of a plan row writes 1 to 3 proof files by [../execute/PROOFS.md](../execute/PROOFS.md); a file with no such line keeps the log as its only proof. `write` derives the Coverage section: 1 row per active criterion, with its live rows and their levels; `Proof` is `covered`, `accepted lower level: <the lower: status>` or `no user-visible outcome: <why>`. A file written before a section existed reads that section as empty. `> App: none · <card id>` replaces the config line when the build has no live app. An empty cell holds `—`. A `|` inside a cell is `\|`. Readers read the columns by header name, so a new column goes at the right end.

## Refusals of write

| Code | Cause |
|------|-------|
| `bad-payload` | the plan file is not the shape above |
| `bad-row` | a row field breaks the plan row table, or an id repeats |
| `tier-mismatch` | `tier` does not match `level` |
| `row-dropped` | a row id of the current file is missing; retire it instead |
| `criterion-unknown` | a criterion is not in the PRD |
| `criterion-retired` | an active row names a retired criterion |
| `ac-no-high-row` | a user-visible criterion has no active high-level row; a `lower:` row from a high level counts |
| `level-not-planned` | a live `static` row, or a live `unit` row that no critical algorithm names: retire it in place |
| `example-unknown` | an example entry names an id that is not a worked example of the PRD |
| `example-uncovered` | an active worked example has no entry, or its rows hold no live row |
| `algorithm-uncovered` | a critical algorithm names no live row |
| `section-unsigned` | a `signoff` card of the page that no later card carries holds no `sign` mark of the developer |
| `lower-level-unmarked` | a `lower:` card has no `accept` mark of the developer on this page, and the row is new or changed against the current file |
| `boundary-uncovered` | a boundary with a contract test has no live contract row; one with none has no ticket or no live high-level row (the API level is the floor) |
| `integration-uncovered` | an integration of SDD §14 that sees a change has no boundary that names its consumer, or that boundary has no active row at the API level or higher whose `given` or `when` names the consumer; the name is the `Consumer` text before the first `:` |
| `live-unproven` | `app` is `config` and the live block was not proven at a commit of this feature, or `app` is `none` and its card has no `accept` mark of the developer on this page and is not the card of the current file |
| `bad-index` | `INDEX.md` exists and has no artifact table: `/afkv2:to-prd` writes it |
| `no-target` | no default target branch exists: pass `--target` with the branch the feature merges into |
| `git-failed`, `unreadable`, `bad-verification` | git failed, or the current VERIFICATION.md cannot be read or has no plan rows table: report the reason |
