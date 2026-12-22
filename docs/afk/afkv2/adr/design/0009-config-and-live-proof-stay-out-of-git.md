# ADR-0009 — The repository config and the live proof stay out of git

> Status: Accepted
> Date: 2026-12-22
> Layer: L3
> Context ticket: none (the developer's request)

## Context

`.afkv2/config.json` holds the settings of 1 developer's tool. propose-verification also wrote the proven live block into it and told the agent to commit it (#185 design ADR-0007). So feature branches carried the file towards the protected branch, and developers took it out again by hand. The commit had a second use: it brought the settings and the proof into a new worktree, and the start gate, the end gate and the plan check read them there. An ignored file does not travel with a branch.

## Decision

1. **Ignore rule.** Setup adds the line `/.afkv2/config.json` to `.git/info/exclude` when no rule covers the file. The git manual gives this file for "auxiliary files that live inside the repository but are specific to one user's workflow" (gitignore, "Description"). The line names the file and not the folder, because a repository may commit another file of `.afkv2/`.
2. **Settings.** 1 file, in the main checkout. A linked worktree with no file of its own reads and writes that one. A worktree that has the file keeps it.
3. **Live proof.** 1 file per branch, `<common git folder>/afkv2/live/<branch>.json`. `live_build.py prove` writes it, and the config reader answers it as `live`. A branch with no proof reads the `live` block of an older config, else none.
4. **New branch.** The newest proof of another branch is a draft for propose-verification, with no proof fields. No gate starts it.
5. **Plan check.** `> App: config` needs the line `config · proven at <commit>` of VERIFICATION.md, which is committed anyway.
6. **A tracked file.** Setup reports it with the commands that untrack it, and runs none of them.

```mermaid
flowchart LR
  subgraph G["git folder, shared by all worktrees"]
    X["info/exclude"]
    PA["proof of branch a"]
    PB["proof of branch b"]
  end
  S[setup] -->|1 line| X
  S -->|writes once| C["main checkout: .afkv2/config.json"]
  WA[worktree a] -->|settings| C
  WB[worktree b] -->|settings| C
  WA <-->|live proof| PA
  WB <-->|live proof| PB
```

The reader takes the branch from the `HEAD` file and starts no process. In a repository with the `reftable` format that file names `refs/heads/.invalid` (git manual, "reftable"), so there it asks `git symbolic-ref`.

## Alternatives Considered

| Alternative | Pros | Cons | Reason rejected |
|-------------|------|------|-----------------|
| a line in `.gitignore` | reaches each clone by a pull | setup changes a file of the team for 1 developer's tool, and needs a commit | the same problem in another file |
| ignore the folder `.afkv2/` | 1 shorter rule | `git add` refuses a file of that folder that a team wants to commit | blocks a shared file |
| copy the config into each new worktree | no fallback in the reader | each tool that makes a worktree must copy it; the copies differ after an edit | several copies of 1 setting |
| the proof in the main checkout's config | 1 file | 2 features at the same time overwrite each other's proof, and a gate then starts the build of the other feature | wrong build under test |
| a new branch uses the newest proof of any branch | no question on a new branch | a start line can name a path or a port of the other worktree | a gate must start only what was proven on its branch |

## Consequences

- **Positive** — nothing to commit or to take out of a change; parallel features keep separate proofs; a worktree that is removed and made again keeps its proof.
- **Negative** — a second clone runs `/afkv2:setup` and proves the live build once itself. A pull of the untrack commit deletes the file in the other checkouts; the report gives the command that brings it back. A switch of the main checkout to a branch that still tracks the file overwrites it with no question, and the switch back deletes it (git's default for an ignored file; tried on git 2.53): setup then writes it again.
- **Follow-ups** — none.
