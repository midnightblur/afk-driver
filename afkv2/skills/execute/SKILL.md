---
name: execute
description: /afkv2:execute — runs one subtask of a plan end to end, test first, with its own commits, its review and its push to the one Draft change. Use when a brief from /afkv2:autopilot names a subtask.
---

# /afkv2:execute

You run in a fresh subagent, from the worktree of the feature branch. The brief holds `subtask`, `plan`, `contract`, `base`, `change`, `python` and any rulings. Never run /afkv2:gc.

## The commands

`<python> <this skill's folder>/scripts/tdd_log.py <verb>`, `<python> <this skill's folder>/scripts/subtask_report.py run` and `<python> <this skill's folder>/../autopilot/scripts/walk.py <verb>`, with one JSON object on stdin. Every payload holds `plan` and `subtask`. Every answer is one JSON object; exit 0 is ok, 1 is refused, 2 is unreadable input.

## Steps

1. **Read.** Read the contract and `<plan>/DECISIONS.md`. `## Context excerpts` is your spec: open the parent PRD and SDD only for a question the excerpts leave open. A `Mockup:` line in `## Design refs`: before you write code, open the mockup at that route in the browser driver and use it by [core/SCREENS.md](../../core/SCREENS.md); a compiled mockup is not readable as text. It binds the look, layout, text and UX details of the screens you build, where the excerpts say nothing. A ruling in the brief binds over the contract. A decision entry binds over the passage it quotes.
2. **Read the ground.** Read each symbol that `## Seams` and `## Consumes` name. Read the module's `AGENTS.md` and the rules that match the files ahead. A subtask that adds or changes a screen: find the standard components and the form practices by "Before you build" of [core/SCREENS.md](../../core/SCREENS.md).
3. **Build, test first.** For each behavior:
   1. Write the test. `red` with `behavior` and `command`: the test must fail, and only test files may have changed. On a plan with `> Rules: 2`, also give `row` (the `VR-NNN` of the contract's `Plan row` cell, or `—` for a test of a row that reads `—`) and `test` (`<file>::<name>`). The tier of the row sets `level`: `high` for a live tier, else `low`. A test of a `VR-NNN` row writes its proofs by [PROOFS.md](PROOFS.md).
   2. Write the code. `green` with `behavior`: the same command must pass. On a `> Rules: 2` plan, `green` also runs a `low` test on the code of the red commit, where it must fail. A `high` test needs no `green`: the end gate runs it. A killed `green` leaves the code files in the git folder; the next verb puts them back.
   3. Commit. Each subject starts `[<subtask>]`. Commit each time a behavior is green. Stay inside `## Scope`.

   Work with no behavior to test, such as prose or a config value: `no-test` with `why`, and `row` on a `> Rules: 2` plan, before you change the files. The entry covers only its row.
4. **Open the change.** After the first commits, push. Never force-push. `change: none` in the brief: run "Open or update the change" of `/afkv2:create-change-request`, with `ticket` from the `> Parent ticket:` line of `PLAN.md` when it holds one, then `set-change` with `change`. After each push, run its "After each push" step: `start` of `ci_watch.py`.
5. **Verify.** `status` with `status: "verifying"`. First read each comment line that `git diff <base>...HEAD` adds, correct each one that fails "Code comments" in the core behaviors, and commit. A contract with a `Mockup:` line: use the mockup and the built screen side by side by [core/SCREENS.md](../../core/SCREENS.md), fix and compare again until they work and look alike, and write `<plan>/review/<subtask>.mockup.md`. Only a plan whose `> App:` line reads `none · <card id>` needs no comparison. An app that does not start is a `park`. Run `run` of `subtask_report.py`. It runs each low-tier row of `## Verification` that has a command, with its own proof folder, and writes the test report `<plan>/review/<subtask>.report.md`: per row its result, what ran and its proofs. A live-tier row runs at the end gate. Run each method row by hand. A refusal `report-failed` names each failed row in `error.failures`: a red test, or a passed test whose proofs break [PROOFS.md](PROOFS.md). Fix it and run the report again. A row stays red after one targeted fix: `park`. Grep each `## Produces` anchor. On a plan whose VERIFICATION.md says `> Proofs: 1`, `done` refuses a report that is missing, failed or older than HEAD.
6. **Review.** `status` with `status: "reviewing"`. Run `/afkv2:code-review` with `subtask`, `plan`, `change`, `base` and, for a compared screen, the address of the running app; stop the app after the review. Its `left.blocking` or `delta.parked` is not empty: `park` with the findings in `reason`. Each code fix there returns to step 5 for the rows it touches, and gets a push.
7. **Finish.** `done`. A refusal `not-finished` lists each gap in `error.failures`: close each gap, and run `done` again.
8. **Report.** End with the lines below.

## Forks

A two-way door or a one-way door: [DOORS.md](../autopilot/DOORS.md), with verbs `decide` and `park`.

A **plan call** goes to the orchestrator. An executor never changes its own Scope. Stop the work, commit what is green, and report `RESULT: stopped` with one `CALL`.

| Kind | The call |
|------|----------|
| `scope` | a file the work needs sits outside `## Scope` |
| `file-owner` | which subtask owns a file |
| `subtask-order` | the order of two subtasks |
| `acceptance` | a change to an acceptance criterion |
| `one-way` | a one-way door or a tie that is also a plan call |
| `cost` | a cost trade-off |

## The report

Your last lines, with nothing after them:

```
RESULT: done
```

```
RESULT: parked
```

```
RESULT: stopped
CALL: {"kinds": ["scope"], "question": "...", "options": "...", "recommendation": "...", "reversible": true, "inside_goal": true, "why": "..."}
```

## Refusals

| Code | Meaning | Next action |
|------|---------|-------------|
| `not-red` | the test passes before the code exists | correct the test |
| `code-before-red` | code files changed before the test failed | commit finished work; move the rest out and write the test first |
| `no-red` | no failing test is on record for this behavior | `red` |
| `not-green` | the test still fails | fix the code |
| `passes-on-parent` | the test also passes without the code change | correct the test so that it fails without the change |
| `timed-out` | the test command ran past its limit | narrow the command |
| `not-finished` | the list of gaps of `done` | close each gap; `mockup-gap`: go back to the comparison of step 5, never fill the record from memory |
| `not-running` | the row is not running | report it |
| `change-differs` | the run already has another change | use that change |
| `bad-state`, `git-failed` | `reason` names the fault | report it with `RESULT: parked` after `park` |
