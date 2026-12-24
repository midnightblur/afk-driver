# Subtask contract (`plan/NNNN-<slug>.md`)

`/afkv2:autopilot` and `/afkv2:execute` parse these headings exactly. `check_plan.py` reads the heading list from the template below, so a heading changes here and in `plan_contract.py` of `/afkv2:autopilot` in one commit. Text in `<...>` is guidance: replace it. The subtask id is the file name without `.md`.

```markdown contract-template
## Goal
<one paragraph: what this subtask delivers>

## Complexity
<one word: mechanical (rename, config, doc; no design judgment), standard (the default) or complex (several seams, concurrency, wide effect of a fault)>

## Review
<optional: one line for the reviewer about this slice; omit the section by default>

## After merge
<optional: one line, only for a subtask whose plan rows can run only after merge: where and when they run. Its Scope and Produces read `(none)`, its rows are high-level, and no subtask waits on it>

## Design refs
- SDD: SDD.md#§<N> <heading words> — <what it binds>
- ADR: adr/design/NNNN-<name>.md — <what it binds>
- Mockup: prototype/<file>#/<screen route> — <what it builds of this screen, or `the whole screen`>; only for a subtask that builds a screen of the mockup

## Scope
- <glob>

## Seams
<each SDD §9b or §14 seam this subtask touches, or `(none)`>
- implement: <seam row> — this subtask owns the code and the seam test
- use: <seam row> — this subtask calls across it and keeps its contract

## Acceptance
<each bullet is a pass or fail statement a reader understands without the cited document, and ends with a citation>
- [ ] <criterion> (PRD §AC-NNN)
- [ ] <criterion> (SDD §<N> row "<row name>"; ADR-NNNN design)

## Produces
<one bullet for each artifact a consumer can see>
- <file>#<grep anchor> — <one-line contract>

## Consumes
<optional: one bullet for each artifact of an earlier subtask this one reads>
- <producer id> <file>#<grep anchor> — <what this subtask expects>

## Verification
<one row per test; `static` is always present>
| Tier | Plan row | Check | Proves |
|------|----------|-------|--------|
| static | — | `<compile or lint command>`; grep each `## Produces` anchor | the code builds; the declared symbols exist |
| unit | — | `<test command>` | <behavior> |
| integration | VR-NNN | `<test command>` | <behavior across a real boundary> |
| api | VR-NNN | `<test command>` | <what the user sees> |

## Context excerpts
<word-for-word quotes the executor works from, each with its citation>
> (PRD §AC-NNN) <quote>
> (SDD §<N> row "<row name>") <quote>
> (PROTOTYPE "<words of the Decisions line>") <the Decisions line of PROTOTYPE.md>

## Parent PRD
<the `parent_prd` path that `start` answered>

## Parent SDD
<the `parent_sdd` path that `start` answered>

## Blocked by
<one bullet per subtask id, or `(none)`>
- <subtask id>

## Conflict procedure
If a binding decision in the SDD or an ADR is wrong, cannot be built or contradicts the code, classify it by `DOORS.md` of `/afkv2:autopilot`. A two-way door: `decide`, then implement the recorded call. A one-way door or a tie: `park`, quoting the SDD section and the conflict; the decision goes back to `/afkv2:propose-solution` for a new ADR. Never override a binding decision off the record.
```

## Rules for the fields

| Field | Rule | Checked by |
|-------|------|------------|
| `Produces`, `Consumes` | A `Consumes` line names a `Produces` bullet of a subtask with a lower number, word for word. Two subtasks never produce one anchor. | `check_plan.py` (a) |
| grep anchor | At least 12 characters, not a bare keyword, and at most 1 match in its file. | `check_plan.py` (b) |
| `Verification` columns | Readers read the columns by header name: `Tier`, `Plan row`, `Check`, `Proves`. A plan with no `> Rules: 2` line may keep the old table without `Plan row`. | `check_plan.py`; `plan_contract.py` of `/afkv2:autopilot` |
| `Plan row` cell | The `VR-NNN` ids of VERIFICATION.md that the row tests, separated by `,`. Only a `static` or `unit` row may read `—`: the build gate runs static checks, and test-first work writes unit tests. A `unit` row names a `VR-NNN` only when VERIFICATION.md plans it for a critical algorithm. The tier is the level of the row; a lower tier needs a `lower:` row of VERIFICATION.md, which only the developer accepts. | `check_plan.py` on a `> Rules: 2` plan |
| plan row owner | Each live low-level row (`static`, `unit`, `integration`, `contract`) has 1 subtask. Each live high-level row (`api`, `ui-e2e`, `acceptance`) has 1 test-writing subtask, which names no low-level row. Each user-visible criterion of the PRD has a live high-level row. | `check_plan.py` on a `> Rules: 2` plan |
| `After merge` | Scope and Produces read `(none)`; every row is high-level or `not applicable: <reason>`; no subtask waits on it. The autopilot walk closes it with no helper, and its rows wait at the end gate with the line as their reason. | `check_plan.py` (`after-merge-shape`) |
| `Verification` check cell | A command in a code span, a method, or `not applicable: <reason>`. A command is POSIX shell syntax: it runs in `/bin/sh`, and in Git Bash on Windows. | `check_plan.py` |
| a gate the repository cannot run | Write its check cell as `not applicable: <reason>`, with these exact words and a reason. `/afkv2:execute` does not run that row. A live tier (`api`, `e2e`, `browser`, `e2e/browser`, `ui-e2e`, `acceptance`) cannot run when the `> App:` line of PLAN.md reads `none`; `none · <card id>` lets it run ([PLAN-FORMAT.md](PLAN-FORMAT.md)). On a `> Rules: 2` plan a live tier never reads `not applicable:`. A command cannot run when its program is not on the PATH. | `check_plan.py`; lockstep copy of `NOT_APPLICABLE` and `LIVE_TIERS` in `start_gate.py` of `/afkv2:autopilot` |
| a path in a check cell | The Scope of this subtask or of a subtask it waits on owns the path, or the file is already on the feature branch. | `check_plan.py` |
| `Acceptance` citation | Each bullet ends with a citation that resolves: `PRD §<id>`, `SDD §<N>` with optional `row "<text>"`, `ADR-NNNN design`, `ADR-NNNN requirements` or `PROTOTYPE "<words>"`. Parts are separated by `;`. `PLAN.md decision <id>` may stand beside one of these. | `plan_files.py citations` |
| `Context excerpts` | Quotes only, selected while the sources are open. | you |
| an excerpt cited `PROTOTYPE` | Its text is words of the Decisions section of `PROTOTYPE.md`, word for word, with nothing added. | `plan_files.py citations` (`C-UNRESOLVED`) |
| `Mockup` design ref | Each subtask that builds a screen of the settled mockup, new or existing, names the mockup file, relative to the spec folder, and the screen route, as it appears in the PROTOTYPE.md Screens table. Each screen of that table has at least 1 such subtask. After the route, the line says what this subtask builds of the screen: its builder and its reviewer compare that much with the mockup, in use and in look. The last subtask of a screen says `the whole screen`. The mockup holds the look, layout, text and UX details that the PRD leaves out; the contract quotes each Decisions line of its screens in `## Context excerpts`, cited `PROTOTYPE "<words of the line>"`. | `plan_files.py citations`: the file exists, the route is a Screens row (`C-UNRESOLVED`), each Screens row is named (`C-MOCKUP-UNCOVERED`), a `PROTOTYPE` citation is in the Decisions section, and the last commit holds the mockup and `PROTOTYPE.md` as they are on disk (`C-UNCOMMITTED`) |
