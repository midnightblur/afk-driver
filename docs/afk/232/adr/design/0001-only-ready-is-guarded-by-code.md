# ADR-0001 — Only Ready is guarded by code; the rest is instruction

> Status: Accepted
> Date: 2026-12-22
> Layer: L2
> Context ticket: 232
> Forks: none

## Context

The PRD holds 25 acceptance criteria on the start of a job, the count of failed runs, the mark and the push. A first design put a script behind nearly each of them. The developer asked in round 1 whether that was over-engineered, and accepted the smaller design in chat and in round 2. SDD §3, §5 and §7 hold the result.

## Driven by

AC-018, AC-020, AC-021, card i-a-constraints-2, steer N-1-m-aspects-1.

## Decision

`mark-ready` is the only command that takes a change out of Draft, so it checks the required jobs in code. The yes, the count of runs and the return to Draft are instructions, with a comment on the change as their record.

```mermaid
flowchart LR
  I[Instructions: propose, yes, start, count, Draft before a push] --> M{mark-ready, in code}
  M -->|each required job succeeded| R[Ready]
  M -->|else| D[stays Draft]
```

## Alternatives Considered

| Alternative | Pros | Cons | Reason rejected |
|-------------|------|------|-----------------|
| Instructions only | no code | `mark-ready` still marks a green pipeline Ready while the job failed | the bug of the ticket stays |
| A script behind each rule: a local record, a start command and a push command | an agent cannot skip a rule by mistake | 3 more commands, 1 stored format, each skill changes | over-engineered for its gain |
| A harness hook on each push | holds outside the skills too | 1 hook per harness, a forge call per push, a wrong guess blocks a push | the cost falls on every session |

## Consequences

- **Positive** — no agent gets a change Ready through `mark-ready` while a required job has not succeeded, and the change to afkv2 stays small.
- **Negative** — an agent that ignores an instruction can waste a build, or leave a change Ready while it still changes. A direct call of a forge tool goes around the check.
- **Follow-ups** — none.
