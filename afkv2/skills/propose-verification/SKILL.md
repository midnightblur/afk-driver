---
name: propose-verification
description: /afkv2:propose-verification — turns a settled PRD and SDD into a verification plan from the integration level up to acceptance. Claude and Codex each draft and critique a plan, the page walks the developer through each existing aspect that the change affects, each agreed criterion, worked example and critical algorithm with its tests and levels and a coverage proof, the developer signs it section by section, the live build is proven, and the skill writes VERIFICATION.md. Use when the design is settled and the feature needs a verification plan, or to change one.
---

# /afkv2:propose-verification

Two proposers draft the plan, each critiques the other, and you reconcile one plan. The page shows it from high to low; the developer steers it with notes. Then you prove the live build, and write `VERIFICATION.md`.

## Input

| Value | Source | When it is missing |
|-------|--------|--------------------|
| ticket key | the invocation | stop and name it |
| `.afkv2/config.json` | written by `/afkv2:setup` | stop and name the file and `/afkv2:setup` |
| `GRILL-LOG.md` and the page documents | written by `/afkv2:grill-requirements` | stop and name them and the writer |
| `PRD.md` and the requirement ADRs | written by `/afkv2:to-prd` | stop and name them and the writer |
| `SDD.md` and the design ADRs | written by `/afkv2:propose-solution` | stop and name them and the writer |
| `PROTOTYPE.md`, optional | written by `/afkv2:prototype` | run as without it: no refusal and no new question |

Read only what is on disk, and the code. A later session continues from the page document and `GRILL-LOG.md` alone. A requirement or a design point that the specs leave out is a gap: name it, and send the developer to its writer.

## The commands

Run each command from the repository root. `<python>` is the Python in the setup install record (line `python`). Every answer is one JSON object: `{"ok": true, ...}` or `{"ok": false, "error": {"code", "reason"}}`; exit 0 is ok, 1 is refused, 2 is unreadable input. On a refusal, fix what `reason` names and run the command again; when no fix exists, stop and report it.

## Steps

1. **Start.** Done when the answer is ok.

   ```sh step=start
   <python> "<this skill's folder>/scripts/verification_files.py" start --ticket "<ticket key>" [--target "<target branch>"]
   ```

   Pass `--target` when the feature merges into a branch other than the default branch. `missing-input`: stop and show `missing` and `writer`. The answer holds `spec_dir`, `prd`, `sdd`, `log`, `requirement_adrs`, `design_adrs`, `verification`, `verification_exists`, `prototype`, `prototype_exists`, `doc`, `session`, `resume`, `raw_file` and `live`. `resume` true and no file at `doc`: the session stopped in step 3; go to step 3, and continue by the stage of its state file. `resume` true with a file at `doc`: take the page over by `/afkv2:use-lavish` "Take over a page" ([../use-lavish/SKILL.md](../use-lavish/SKILL.md)), read `doc`, honour every steer in it, and continue at step 4. `verification_exists` true: this session changes a plan; read `verification`, keep every row id, and retire a row in place, never drop it. List the affected aspects of the whole feature again, and add the rows that the current plan lacks. Retire each live `unit` and `static` row with `retired: <why>` by [LEVELS.md](LEVELS.md), unless a critical algorithm keeps a unit row.

2. **Read the input and the code.** Read `prd`, `sdd`, both ADR folders, `log` and the page documents in `<spec_dir>/pages/`. `prototype_exists` true: read `prototype`, and derive `ui-e2e` and `acceptance` rows from each `reachable` row of its Coverage table; each row traces its screen path by the existing `story` and `criteria` columns, with no new column. Then use the mockup in the browser driver, and list each move that a user can make on each screen, by "Make the same moves on both" of [core/SCREENS.md](../../core/SCREENS.md): each move joins the `when` and the `then` of the row that walks its screen. A move that no criterion covers goes on the card "Boundaries and the rest". Start the code reading in background subagents: the tests that exist per level, the contract tests per service boundary that the change crosses, how the app starts, where it answers and how it stops, and each existing aspect of the product that the change affects, by [DRAFT.md](DRAFT.md) "What the change affects". List the worked examples of the PRD and the critical algorithms of the SDD by [DRAFT.md](DRAFT.md) "Critical algorithms". Done when each affected aspect has its user, its way in and what to expect, and each acceptance criterion, each worked example, each critical algorithm and each boundary has the facts its rows need.

3. **Draft by 2 proposers.** Run `plan`. It starts nothing.

   ```sh step=proposers-plan
   <python> "<this skill's folder>/scripts/verification_proposers.py" plan --doc "<doc>"
   ```

   The answer is `{count, tools, reason}`. `count` 1: draft alone by [DRAFT.md](DRAFT.md), and show `reason` in the banner. `count` 2: 1 Claude and 1 Codex proposer draft, by R-1 to R-4. For a herdr command you run yourself, use the herdr playbook ([../herdr-playbook/SKILL.md](../herdr-playbook/SKILL.md)).

   | Step | Do |
   |------|----|
   | R-1 Same inputs | Write the brief, a Markdown file in a scratch folder: the paths of `prd`, `sdd`, both ADR folders, `log` and, when `prototype_exists` is true, `prototype` with the list of moves, the path of [DRAFT.md](DRAFT.md), a digest of the code reading with its citations and the affected aspects it found, which each proposer checks and completes, and each steer. A file that `HEAD` does not hold goes into the brief in full. Run `start`. |
   | R-2 Draft alone | Run `wait`. Each proposer writes a whole plan to `DRAFT.md` in its own worktree. |
   | R-3 Critique | Run `critique`, then `wait` again. Each proposer writes what it would change in the plan of the other, and why, to `CRITIQUE.md`. The second `wait` answers `files`: the 4 paths. |
   | R-4 Reconcile | Read the 4 files, never the pane output. A part that both critiques accept becomes 1 plan. Each other difference becomes 1 fork card (a `debate` item) with both sides, each side naming its tool. Write the round input of step 4 now, outside the worktrees. Then run `cleanup`: it removes the worktrees and their files. |

   ```sh step=proposers-start
   <python> "<this skill's folder>/scripts/verification_proposers.py" start --doc "<doc>" --brief "<brief>" --base HEAD
   ```

   `wait` has no time limit. On Claude, run it as a background command the harness tracks: its exit wakes you.

   ```sh step=proposers-wait
   <python> "<this skill's folder>/scripts/verification_proposers.py" wait --doc "<doc>"
   ```

   ```sh step=proposers-critique
   <python> "<this skill's folder>/scripts/verification_proposers.py" critique --doc "<doc>"
   ```

   ```sh step=proposers-cleanup
   <python> "<this skill's folder>/scripts/verification_proposers.py" cleanup --doc "<doc>"
   ```

   A refusal coded `no-herdr`, `worktree-failed`, `herdr-failed`, `not-submitted`, `pane-gone` or `no-draft` is a proposer failure: run `cleanup`, and draft alone. `cleanup-failed` lists each pane and worktree in `left`: close or delete each by the playbook, then run `cleanup` again. On a resume, read `stage` in `<doc stem>.proposers.json` beside `doc`, and run the next verb: `planned` `start`, `drafting` `wait`, `drafted` `critique`, `critiquing` `wait`, `critiqued` R-4, `failed` `cleanup`.

4. **Work one round.** Load the page rules of `/afkv2:use-lavish` ([../use-lavish/SKILL.md](../use-lavish/SKILL.md)) and the page guide `/afkv2:visualize` ([../visualize/SKILL.md](../visualize/SKILL.md)). Write the draft plan file by [VERIFICATION-FORMAT.md](VERIFICATION-FORMAT.md) "The plan file", then run `coverage`. It refuses no gap: it answers each active criterion with its text, its live rows and its state, each active worked example with its rows or its gap, and `gaps`.

   ```sh step=coverage
   <python> "<this skill's folder>/scripts/verification_files.py" coverage --spec-dir "<spec dir>" --plan "<plan file>"
   ```

   The page shows the whole plan from its answer, top down, in this order:

   | Card | Kind | Holds |
   |------|------|-------|
   | Coverage proof | `info` | the counts of criteria and worked examples with rows; each id of `gaps`, and each named gap with why and the best alternative proof |
   | What the change affects | `signoff` | per existing aspect: who uses it, what changes for them, what stays the same, and the rows that prove it in use; the moves of each kind of item with their rows or the reason for none; then what you checked and left out, 1 line each. An aspect whose expected behavior the specs do not hold is a question of the round |
   | 1 per story | `signoff` | each agreed criterion of the story with its text, then each row that tests it: level, given, when, then, data and environment; then the worked examples of the story with their rows |
   | Critical algorithms | `signoff` | per algorithm: its design section, why it is critical, its reference cases, generated inputs and invariants, and its rows |
   | Boundaries and the rest | `signoff` | each boundary with its contract row or its ticket and floor, each criterion with no user-visible outcome and why, each move of the mockup that no criterion covers with the row that tests it, and the levels out of the plan by [LEVELS.md](LEVELS.md) |

   A `debate` card holds each point still in dispute. A `signoff` card settles only by the developer's `sign` mark; a note returns it, and the next round carries it with a new card. The live build card of step 5 joins the first round that needs it. Write the round input, a JSON file in a scratch folder: `banner`, `items`, and `maps` and `replies` when they change. You never write page HTML. Done when every item carries a decision, or names why you could not take it.

5. **Prove the live build.** By `live` of step 1:

   | `live` | Do |
   |--------|----|
   | `block` true | run `live-check`. Green and `proven_here` true: done. Green and `proven_here` false: run `live-prove` with no `--live`. Red: 1 card with the refusal, and the fix you propose. |
   | `block` false | propose `start`, `address`, `ready_seconds`, `stop` and `needs` (variable names only) from the code reading, on 1 card. Write `start` and `stop` in POSIX shell syntax: they run in `/bin/sh`, and in Git Bash on Windows. After the developer settles it, run `live-prove` with that block. |
   | the build has no live app | 1 `confirm` card that says so and why. Only the developer's `accept` mark settles it; the plan then holds `app: {"none": "<card id>"}`. |

   ```sh step=live-check
   <python> "<this skill's folder>/../../scripts/live_build.py" check
   ```

   ```sh step=live-prove
   <python> "<this skill's folder>/../../scripts/live_build.py" prove --live '<block JSON>'
   ```

   A green `live-prove` writes the block into `.afkv2/config.json`: commit that file on the feature branch, unless git ignores it. A red one is 1 more round with the refusal on its card. Done when the block is proven at a commit of this feature, or the `none` card holds the mark.

6. **Build and show the round.** Done when `present` answers ok.

   ```sh step=build
   <python> "<this skill's folder>/../use-lavish/scripts/round_document.py" build --doc "<doc>" --session "<session>" --ticket "<ticket key>" --round-input "<round input>"
   ```

   ```sh step=present
   <python> "<this skill's folder>/../use-lavish/scripts/page_round.py" present --doc "<doc>" --scan "<log>"
   ```

   Read each refusal and notice by `/afkv2:use-lavish` "After each show". On `show`, the page host is not available: print the round as Markdown in chat, with every card id, and write the reply of the developer to `raw_file`.

7. **Wait for the answer.** On Claude, run `wait` as a background command the harness tracks. On Codex, end your turn after `present`: the Stop hook hands the raw response back as your next prompt; write it to `raw_file`, word for word.

   ```sh step=wait
   <python> "<this skill's folder>/../use-lavish/scripts/page_round.py" wait --doc "<doc>" --raw-file "<raw file>"
   ```

8. **Read the answer.** Read each card and each note by [../use-lavish/ROUND-PASS.md](../use-lavish/ROUND-PASS.md), answer each note by the answer rules of `/afkv2:use-lavish`, and apply the readings. A steer binds every later decision.

   The developer accepts or signs in chat, not on the page: record it on the page, with no new question. Put what they decided on a card of a round, with their words quoted; run `build`, then `present` with `--no-show`; write `<card id> accept` or `<card id> sign` under the line `[round R-<n>]` to `raw_file`; then run `ingest`. Do this only for an answer that they gave to that very point. The `status` of a row names this card, never the id of a decision in another file.

   Done when `needs_reading` is empty and every note has a reply.

   ```sh step=ingest
   <python> "<this skill's folder>/../use-lavish/scripts/page_round.py" ingest --doc "<doc>" --raw-file "<raw file>"
   ```

   ```sh step=apply-readings
   <python> "<this skill's folder>/../use-lavish/scripts/round_document.py" apply-readings --doc "<doc>" --readings "<readings>"
   ```

9. **Save the state.** Copy the notes of this round into the log. A card still open: go to step 4. Done when the log matches this round.

   ```sh step=sync
   <python> "<this skill's folder>/scripts/verification_files.py" sync --doc "<doc>" --log "<log>"
   ```

10. **Write the plan.** Write the plan file by [VERIFICATION-FORMAT.md](VERIFICATION-FORMAT.md) "The plan file", from the page document and the input of step 2 only; ask no new question. Then run `write`. Each refusal of [VERIFICATION-FORMAT.md](VERIFICATION-FORMAT.md) "Refusals of write" is 1 more round or 1 fix of the plan file; `section-unsigned` is always 1 more round. Done when the answer is ok.

    ```sh step=write
    <python> "<this skill's folder>/scripts/verification_files.py" write --spec-dir "<spec dir>" --plan "<plan file>" --doc "<doc>" [--target "<target branch>"]
    ```

    `index_missing` true: the spec folder has no `INDEX.md`, so tell the developer to run `/afkv2:to-prd`.

11. **Finish.** End the page session:

    ```sh step=end
    <python> "<this skill's folder>/../use-lavish/scripts/page_round.py" end --doc "<doc>"
    ```

    Commit the spec folder on the feature branch. Tell the developer the next skill is `/afkv2:to-subtasks`. Done when the commit exists.
