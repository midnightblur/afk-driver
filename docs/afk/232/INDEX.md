# 232 — start here

A repository can hold an expensive CI job that is optional, so a green pipeline can hide a full build that failed or never ran. This feature lets each repository commit a Ready rule that names the CI jobs that must succeed on the last commit before an afkv2 agent marks a change Ready, after the developer confirms the first run. An agent that changes a Ready change sets it back to Draft first. It serves developers and reviewers who use afkv2 in any repository.

## Artifacts

| Artifact | Where | State |
|---|---|---|
| PRD | PRD.md | published to GitHub 2026-12-22 |
| Requirement ADRs | adr/requirements/ | 2 records |
| Prototype | PROTOTYPE.md | — |
| SDD | SDD.md | draft |
| Design ADRs | adr/design/ | 1 records |
| Design brief | DESIGN-BRIEF.md | — |
| Verification plan | VERIFICATION.md | draft |
| Plan | feat/afkv2-required-ci-jobs-run:plan/PLAN.md | 5 subtasks; division approved 2026-12-22 |
| Smoke gate | plan/PLAN.md | — |
| Understanding | understanding/index.html | — |
| Design review plan | DESIGN-REVIEW-PLAN.md | — |
| Demo plan | DEMO-PLAN.md | — |

## Reading order

1. This file.
2. DESIGN-BRIEF.md if present, else the Problem Statement and User Stories of PRD.md.
3. SDD.md §0 and §1; the full document only to implement or review the design.
4. plan/PLAN.md: solution map and live progress.
5. plan/JOURNAL.md (tail): what happened lately.
6. plan/review/INDEX.md: what the quality checks found.
