# ADR-0003 — The base of a pane session is main, unless the ask names another integration branch

> Status: Accepted
> Amended: 2026-12-23 by the developer, on the small-change page of the ask "the dogfood skill suggests a retired branch"
> Date: 2026-11-26
> Layer: L6
> Context ticket: 211
> Forks: i-target

## Context

Small asks of a pane session share 1 branch and 1 Draft change into the plugin's integration branch (AC-010; requirement ADR-0003). The integration branch changes over time: a major rewrite lives on its own long branch while the default branch stays frozen. The design must name where each afkv2 branch starts and lands (SDD §4 field `base`, §7).

## Driven by

AC-010, AC-011; requirement ADR-0003; page cards i-target, i-hl1, i-hl5.

## Decision

The base of a pane session is `main`, unless the first ask names another integration branch. The afkv2 agent states the base in its pane and asks nothing. It then runs `worktree --lane small --base <base>`. dogfood.py records the base in the state. Every later worktree of that session starts from it, and each Draft change targets it.

```mermaid
sequenceDiagram
  participant A as afkv2 agent
  participant D as developer
  participant S as dogfood.py
  D->>A: the first ask, with a branch B only when it is not main
  A->>D: the base of this session is B
  A->>S: worktree --lane small --base B
  S-->>A: path, branch
```

## Alternatives Considered

| Alternative | Pros | Cons | Reason rejected |
|-------------|------|------|-----------------|
| The repository config base branch | no question | wrong while a long rewrite branch is the integration branch | the developer picked option c (round 1) |
| Ask the developer at the start of each session (the decision until 2026-12-23) | the developer sees the base before work starts | the suggested branch went stale when the rewrite merged; the work waits for 1 answer that is always `main` | the long rewrite branch is gone |

## Consequences

- **Positive** — a session starts with no question.
- **Negative** — an ask that forgets to name a side branch lands on `main`; the developer sees the stated base, closes the session and starts again.
- **Follow-ups** — none.
