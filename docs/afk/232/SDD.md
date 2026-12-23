# SDD — Ready rule per repository

> Parent PRD: `PRD.md`
> Status: Draft
> Last updated: 2026-12-22

## §0 Binding Contract

This SDD and its accepted ADRs are binding on implementing agents and reviewers.

| Aspect | Locked by SDD/ADR | Executor latitude |
|--------|-------------------|-------------------|
| Pattern choice | yes | no |
| Module public interface | yes | no |
| API contract and schema | yes | no |
| Persisted schema (§4) | yes | no |
| Life cycle states and legal moves (§6) | yes | no |
| Roles per surface (§5) | yes | no |
| Transaction and idempotency strategy | yes | no |
| External read scope (§5) | yes | no |
| Integration behavior (§14) | yes | no |
| External-seam contract (§9b) | yes | no |
| File layout inside a named module | no | yes |
| Private helpers, internal names, control flow | no | yes |
| Test fixture structure | no | yes |

**Conflict procedure.** An executor finds a binding decision wrong, infeasible or against reality. A two-way-door correction is recorded in `plan/DECISIONS.md` and built. A one-way door or a tie parks the subtask and returns to `/afkv2:propose-solution` for a new ADR that supersedes the old one. Never override off the record.

**Human sign-off register.** One row per human-locked aspect.

| Aspect | Section | Status | Signed by / date | Approved wording |
|---|---|---|---|---|
| HL-1 Persistence and entity design | §4 | signed | the developer / 2026-12-22 | Sign mark in round 3, card i-hl-1: "Sign the data: .afkv2/ready.json" |
| HL-2 API surface | §3 | signed | the developer / 2026-12-22 | Sign mark in round 3, card i-hl-2: "Sign the commands: 3 new, 2 extended" |
| HL-3 Authorization and data scoping | §5 | signed | the developer / 2026-12-22 | Sign mark in round 3, card i-hl-3: "Sign the access: 1 guard in code, 3 by instruction" |
| HL-4 Life cycle and invariants | §6 | signed | the developer / 2026-12-22 | Sign mark in round 3, card i-hl-4: "Sign the life cycle: Draft, Ready, and back" |
| HL-5 Irreversible and outward side effects | §7 | signed | the developer / 2026-12-22 | Sign mark in round 3, card i-hl-5: "Sign the outward effects: a CI run, a comment, the Draft flag" |
| HL-6 Change to existing behaviour | §14 | signed | the developer / 2026-12-22 | Sign mark in round 3, card i-hl-6: "Sign the changes to existing behavior" |

## §1 Context Summary

afkv2 marks a change Ready on the pipeline status, and a pipeline can be green while an optional job failed or never ran. This design adds 1 committed rule file, 1 check in code at the only place that marks a change Ready, and 3 thin forge commands. Everything else is an instruction that agents follow. The developer set that size in rounds 1 and 2: a script behind each criterion was over-engineered ([ADR-0001](adr/design/0001-only-ready-is-guarded-by-code.md)).

## §2 L1 — System Topology

Inherited. The plugin runs on the developer's machine through git, gh and glab. No service, bot or account is added.

## §3 L2 — Service Boundaries & Integration

```mermaid
flowchart LR
  A[Agent, by the ship steps] -->|command| S[proof-preview and mark-ready]
  A -->|command| P[Forge port]
  S -->|command| P
  S -->|git fetch and read| O[Default branch of the change's repository]
  P -->|gh or glab| F[GitLab or GitHub]
```

The ship script reads the rule itself, and trusts no claim of the agent.

```mermaid
sequenceDiagram
  participant D as Developer
  participant A as Agent
  participant S as Ship script
  participant P as Forge port
  A->>S: proof-preview
  S-->>A: proof comment, jobs with state and link
  A->>D: ship page: proof comment and job proposal
  D->>A: ship mark and yes
  A->>S: mark-ready
  S-->>A: job-not-green, every other check passed
  A->>P: change-comment, the run comment
  A->>P: job-start
  A->>P: job-view with budget
  A->>S: mark-ready
  S->>P: job-view, then change-ready
```

1 ship with a rule: the first `mark-ready` proves every other check, the second marks Ready.

**Forge commands, all new.** Each uses the answer envelope, the exit codes, and the optional `forge` and `repo` fields of the port contract. A field the command does not name is `bad-payload`. Roles: any agent with the developer's forge login.

| Command | Request | Success answer | Refusals | Repeat |
|---|---|---|---|---|
| `job-view` | `id`; `job`: 1 exact name or a list of names; optional `budget` in s, default 0 (read once); optional `interval` in s, default 180 | `id, head_sha, jobs[name, state, url], count`, 1 entry per name asked, in that order. With a budget also `elapsed`, and `reason` when it ended before each job was final | `bad-payload` for no name, a blank name or a bad number; the port's code for a failed read; `unreadable` after 3 failed reads in a row of a wait | a read |
| `job-start` | `id`; `job`: 1 exact name | `id, head_sha, job, started, state, url`. `started: false`: the job runs or succeeded, and nothing was written | `not-found` for no such job; `forbidden` with `url`; `not-supported` with `url` on GitHub; `bad-payload` | starts nothing while the job runs or after it succeeded |
| `change-draft` | `id` | `id, draft, was_draft`. `was_draft: true`: nothing was written | `change-not-open` with `change_state`; `draft-not-set` when the change still reads Ready after the write; the port's code for a failed write | a Draft change gets no write |

- `job-view` reads the job list of the head commit in 1 pass over all its pages, for all names. When 1 name has several runs, the newest decides.
- `job-view` with a budget waits until each named job is `success`, `failed` or `canceled`.
- `job-start` on GitLab plays a job that was not started, and retries one that failed or was canceled. On GitHub it starts nothing.

**Ship commands, extended.** The request stays as it is.

| Command | Added to the answer | Added refusals |
|---|---|---|
| `proof-preview` | `jobs[name, state, url]`; empty with no rule | `rule-unreadable`, `rule-broken` |
| `mark-ready` | `jobs[name, state, url]`; empty with no rule | `rule-unreadable`, `rule-broken`, `job-not-green` with `jobs` |

The order in `mark-ready`: gate record, reviews, CI, required jobs, proof comment, Ready. The check of the jobs:

| Step | Stops when | Refusal |
|---|---|---|
| 1 | the change comes from a fork | `rule-unreadable` |
| 2 | the rule of the default branch cannot be read, or the address of the change names no repository. No such file goes on as today | `rule-unreadable` |
| 3 | the file is not exactly the shape of §4 | `rule-broken` |
| 4 | the job read fails | the port's code |
| 5 | the jobs are of another commit than the head that `mark-ready` checked | `head-differs` |
| 6 | a named job is absent from the answer, or its state is not `success` | `job-not-green` |

Step 2 reads the repository that the address of the change names, never `origin` by its name: `origin` can be a fork with no rule. Git fetches through the remote with that host and path, else through a remote whose host the SSH configuration resolves to it (`ssh -G`), else from the web address of the repository. Decided by the developer on 2026-12-22, after the review of subtask 0002.

`proof-preview` runs steps 1 to 4. A refusal posts nothing and leaves the change Draft. Existing callers: no field and no answer goes away.

## §4 L3 — Data Architecture

| State | Datastore | Partitioning | Replication | Retention | Schema-evolution policy | PII? | Audited? |
|---|---|---|---|---|---|---|---|
| Ready rule | the file `.afkv2/ready.json` on the default branch | 1 per repository | git | git history | no version field; an unknown field makes the rule broken, so an older plugin never ignores a newer field | no | git history |
| Run comment | a comment on the change, on the forge | per change | the forge | life of the change | free text after a fixed first line (§7) | forge login | the forge |

Now: no rule exists. Proposed:

```mermaid
classDiagram
  class ReadyRule {
    +string[] jobs
  }
```

The change on the forge keeps its fields; only the value of `draft` changes.

```mermaid
classDiagram
  class Change {
    +string id PK
    +bool draft
    +string state
    +string author
    +string head_sha
    +string target
  }
```

| Field | Type | Null? | Default | Unit / precision | Constraint | Indexed / unique | Note |
|---|---|---|---|---|---|---|---|
| `jobs` | list of strings | no | none | none | 1 or more entries, each not blank | none | the exact CI job name, case included |

A rule is broken when it is not JSON, is not an object, holds any other field, has `jobs` missing, empty or not a list, or has an entry that is blank or is not a string.

| Relation | Target | Cardinality | Owning side | On delete / orphan | Fetch posture |
|---|---|---|---|---|---|
| names | CI job, by name | 1 rule to 1 or more jobs | the rule | a name with no job reads `missing`, and the change stays Draft | live at each check |

**Surface reachability.** No existing entity gains a field.

**Migration and backfill.** None. To turn the rule off, delete the file.

## §5 L4 — Cross-Cutting & Quality Attributes

**Authorization.** The feature has no screen, so each guard is in a command or in an instruction.

| Action | Permitted | Denied | Guard |
|---|---|---|---|
| Change the rule | who can merge to the default branch | an agent on its branch: its copy is never read | the forge's rights; the ship script reads the default branch only |
| Mark Ready | an agent, when each required job succeeded on the head commit | every agent otherwise | code: `mark-ready` |
| Start a required job | an agent with the developer's yes, or after its own fix of a failed run | an agent with neither; a login with no right to run CI jobs | instruction; the forge's rights |
| Set Draft, then push | an agent on the developer's change | an agent on another author's change with no yes | instruction: `author` of the change against `user` of the login |

Accepted risk: an agent that ignores an instruction is not stopped, and a direct call of a forge tool can still mark a change Ready.

**Data scoping.** The change that the agent works on. No other data.

**Idempotency, retry and timeout.**

| Call | Attempts | Timeout (s) | Repeat is safe because |
|---|---|---|---|
| rule read | 1 | 60 | it is a read |
| job read in `mark-ready` and `proof-preview` | 1 | 300 | it is a read |
| job wait | 1 read per 180 s; 3 failed reads in a row end it | 5400 in total | it is a read |
| `job-start` | 1 | 60 per forge call | key: job name and head commit; it reads the state first |
| `change-draft` | 1 write, 1 read back | 60 per forge call | a Draft change gets no write |

Secrets: none new. Rate limit, feature flags: none. Observability: each refusal names its reason.

**External reads.**

| Read | Changes | Batched | Scope | Why |
|---|---|---|---|---|
| The Ready rule of the default branch of the change's repository, through git | rarely | single (1 file) | live each call | a stale rule could let a change go Ready |
| The jobs of the head commit, from the forge | while CI runs | 1 call, all | live each call | an old success could let a change go Ready |

## §6 L5 — Domain Model

```mermaid
stateDiagram-v2
  [*] --> Draft
  Draft --> Ready: agent by mark-ready
  Ready --> Draft: agent, before its push
  Ready --> [*]: a person merges
```

The forge knows only Draft and Ready. A person can mark Ready or merge by hand at any time.

| Invariant | Owner | Guardian | Answer to a violation |
|---|---|---|---|
| An agent marks Ready only when each required job succeeded on the head commit | change | code: `mark-ready` | `job-not-green` |
| The rule comes from the default branch, and a failed read is never no rule | Ready rule | code: the rule reader | `rule-unreadable` |
| A rule holds 1 or more job names and nothing else | Ready rule | code: the rule reader | `rule-broken` |
| No second run of a job while one runs | required job | code: `job-start` | `started: false` |
| No first start without a yes; at most 3 failed runs per yes | required job | instruction: ship steps | none in code |
| A Ready change goes to Draft before an agent's push; no Draft, no push | change | instruction: core behaviors; `change-draft` proves its write | none in code |

**States of a required job.** `job-view` answers 1 of 6 words.

| State | GitLab job | GitHub check run |
|---|---|---|
| `success` | success | completed with success |
| `failed` | failed | completed with failure, timed out or stale |
| `canceled` | canceled | completed with cancelled |
| `not-started` | manual, skipped | completed with skipped or neutral |
| `running` | every other status; every job while the pipeline is of an older commit | every status that is not completed; action required |
| `missing` | no job of that name, or no pipeline | no run of that name |

| Catalog row | State | Who tells it | The agent |
|---|---|---|---|
| JS-1 | `success` | code | goes on |
| JS-2 | `not-started` | code | proposes the job on the ship page |
| JS-3 | `running` | code | waits; starts no second run |
| JS-4 | `failed` | the agent, from the job log | fixes, pushes, starts again with no new yes |
| JS-5 | `failed` | the agent: the failed part is not in the change, and fails on the target branch too | merges the fix from the target branch and starts again; with no fix there, reports and waits |
| JS-6 | `failed` or `canceled` | the agent: no code cause | reports; starts again only after a new yes |
| JS-7 | `missing` | code on GitLab | reports the name that the rule holds |
| JS-8 | `not-started` or `missing`; `running` while the pipeline is still of the older commit | code: only jobs of the head commit are read | as JS-2; with `running` it waits first |

On GitHub, a job that nobody started leaves no run, so `missing` means JS-2 or JS-7. The agent gives the developer the link of the checks page and the name.

Domain events: None.

## §7 L6 — Process & Coordination

```mermaid
flowchart TD
  A[Update the change] --> B[proof-preview]
  B -->|rule broken or unreadable| X[Report, stay Draft]
  B -->|jobs empty| P[Ship page: your mark]
  B -->|jobs named| C[Wait for green CI]
  C --> Q[Ship page: your mark and yes]
  Q --> M[mark-ready]
  P --> W[Wait for CI] --> M
  M -->|job-not-green| S[Run comment, job-start]
  M -->|ok| R[Ready]
  S --> V[job-view with budget]
  V -->|succeeded| M
  V -->|failed, under 3 runs| F[Agent fixes, pushes, gate runs again, CI green]
  F --> S
  V -->|3 failed runs| X
```

With no rule, the order of the ship steps stays as today.

**When a run needs a yes.**

| Start | Condition before it | The developer's part |
|---|---|---|
| First run | `mark-ready` refused with `job-not-green`, so every other check passed | 1 stop: ship mark and yes |
| Run after the agent's own fix of the failed job, or after a merge of the target branch's fix | the gate ran again, the reviews are settled and CI is green | none before the start; the new proof comment is marked while the job runs |
| Run after any other push, after a failure with no code cause, or after 3 failed runs | as the first run | a new yes |

Before the agent proposes a job or starts one again, it confirms that the gate record is current and the reviews are settled. `proof-preview` checks neither.

A plan of the old rules ships with no gate record and no preview: there the refusal `job-not-green` is the moment to propose the job.

**The run comment**, 1 per start, before the start. First line: `afkv2 required job: <name> on <commit> — run <n> of 3`. Then the yes in the developer's words, or the fix commit with the link of the failed run. Then the receipt of the proof comment that the developer marked, when there is one. A new session passes that receipt to `mark-ready` and asks for no mark again. A mark given after the start is not in the comment, so a new session asks for that one again. A new yes starts at run 1. A new session reads these comments, counts them, and asks nothing again for the same run.

**The hand-over.** Any refused start, on GitHub always: the agent gives the developer the job link, waits with `job-view` and a budget, and goes on with no further message.

**The push rule**, in the core behaviors, for every agent and every repository: before a push to a Ready change, set it to Draft with `change-draft`, and push only when that succeeded. On another author's change, ask first. When a person pushed to it, change nothing and report it. After the push, the ship steps start again.

**Write flows.** No local store takes part: each box is an order of forge writes.

```mermaid
sequenceDiagram
  participant A as Agent
  participant P as Forge port
  participant F as Forge
  rect rgb(235, 243, 250)
  Note over A,F: TX-1 begins
  A->>P: change-comment, the run comment
  P->>F: write the comment
  break the comment fails
    P-->>A: refused, nothing started
  end
  A->>P: job-start
  P->>F: play or retry
  break the start fails
    P-->>A: refused with the link
  end
  Note over A,F: TX-1 commits
  end
```

```mermaid
sequenceDiagram
  participant A as Agent
  participant P as Forge port
  participant G as git
  rect rgb(235, 243, 250)
  Note over A,G: TX-2 begins
  A->>P: change-draft
  break the flag still reads Ready
    P-->>A: draft-not-set, no push
  end
  A->>G: git push
  break the push fails
    G-->>A: refused, the change is Draft
  end
  Note over A,G: TX-2 commits
  end
```

```mermaid
sequenceDiagram
  participant M as mark-ready
  participant P as Forge port
  participant K as Ticket
  rect rgb(235, 243, 250)
  Note over M,K: TX-3 begins
  M->>P: job-view
  break a job did not succeed
    P-->>M: job-not-green, nothing posted
  end
  M->>K: proof comment
  break the comment fails
    K-->>M: refused, the change is Draft
  end
  M->>P: change-ready
  break change-ready fails
    P-->>M: refused, the comment is there
  end
  Note over M,K: TX-3 commits
  end
```

| Flow | Transaction | Failure | Rollback or mitigation | What the user sees |
|---|---|---|---|---|
| Start a required job | TX-1: from the run comment to the start on the forge | the comment fails | nothing started; the agent reports | the reason; the change is Draft |
| Start a required job | TX-1 | the start fails or is not allowed | the comment stays and counts as a run | the job link, to start it by hand |
| Push to a Ready change | TX-2: from the Draft write to the push | Draft cannot be set | no push | the reason; the change is still Ready and unchanged |
| Push to a Ready change | TX-2 | the push fails | the change stays Draft; the agent pushes again | a Draft change with the old commit |
| Mark Ready | TX-3: from the job check to Ready | a job did not succeed | nothing is posted | each job with its state and link |
| Mark Ready | TX-3 | the proof comment fails | the change stays Draft; mark again | the reason |
| Mark Ready | TX-3 | the Ready write fails | the comment stays; the next mark posts nothing twice | a Draft change with the proof comment |

| Failure point | Detection signal | Automatic recovery | Manual recovery | Owner |
|---|---|---|---|---|
| The rule cannot be read | `rule-unreadable` | the agent runs the command once more | correct the network or the remote; a fork change: the developer marks Ready by hand | developer |
| The rule is broken | `rule-broken` | none | repair the file on the default branch; the developer marks the repairing change by hand | repository team |
| No job has the name | `missing` | none | correct the rule or the CI | repository team |
| The agent may not start the job | `forbidden`, `not-supported` | the agent waits for the result | the developer starts the job at the link | developer |
| The wait ends before the job | `reason` in the answer | the agent waits once more | the agent reports a job that still runs | agent |
| Draft cannot be set | a refusal of `change-draft` | none: no push | the developer sets Draft | developer |
| A person pushed during the wait | `head-differs` | none | the agent reports it and changes nothing | developer |
| The session ends during the wait | none | a new session reads the run comments and the job | none | agent |

**Outward effects.**

| Effect | Trigger | Order | Idempotency key | Partial failure and recovery |
|---|---|---|---|---|
| CI run | your yes, or the agent's own fix | after the run comment | the job and the commit: no second run while one runs | comment there, no run: it counts as 1 run, so the count errs to fewer builds |
| Run comment, 1 per start | each start | before the start | 1 per run number | no comment: no start |
| Draft flag | an agent push to a Ready change | before the push | a Draft change gets no write | Draft there, push failed: the change ships again |

## §8 L7 — Module Decomposition

```mermaid
flowchart TB
  C[core behaviors] -->|change-draft| P[forge port]
  S[create-change-request] -->|job-view, job-start| P
```

No new module and no cycle. The port knows no rule.

| Module | Purpose here | Public interface | Depends on |
|---|---|---|---|
| forge port | reads and starts 1 job, sets Draft | + `job-view`, `job-start`, `change-draft` | gh, glab |
| create-change-request | reads the rule, checks the jobs, leads the ship | `proof-preview` and `mark-ready` extended; new ship steps | forge port, git |
| core behaviors | holds the push rule | 1 more line | forge port |

## §9 L8 — Tactical Patterns

| Concern | Pattern | ADR |
|---|---|---|
| Ready guard | 1 direct check that fails closed; no design pattern | ADR-0001 |
| Job wait | the poll loop of `ci-wait`, shared | none |
| The yes | a comment on the change | ADR-0001 |

## §9b External Seams & Failure Affordance

| Boundary | Framework at its pin | What it does to our value | Failure surface | Seam test |
|---|---|---|---|---|
| Rule read | git 2.53.0 | lists a missing file as empty output with exit 0, and ends a failed fetch with exit 128 | `rule-unreadable` for each exit that is not 0 | a real repository with the file, without it, and with a dead remote |
| GitLab jobs | glab 1.89.0 and the jobs API | leaves retried jobs out of the pipeline's list; play starts a manual job; retry repeats a job that succeeded, failed or was canceled | the port's code, `forbidden` | the contract tests with saved and hand-made answers; no live test, by the developer's choice |
| GitHub checks | gh 2.103.3 and the check runs API | lists the jobs of a workflow started by hand under their commit; lists nothing for a job that never ran | `missing` | the live round trip on a real change |
| Draft flag | glab `mr update --draft`, gh `pr ready --undo` | GitHub sets it only when the plan supports it | `draft-not-set` by the read back | a contract test per forge, and the live round trip on GitHub |

The rule is read by a name that only this read writes, never through the shared last-fetch pointer, which a parallel fetch can move.

## §10 NFRs

| Concern | Target | Measurement | Owner |
|---|---|---|---|
| Extra stops for the developer | 0 on a ship whose job passes | the ship steps | create-change-request |
| Added cost per ship command | 1 git fetch and at most 1 job read | calls that the fake forge received | create-change-request |
| Failed runs per yes | at most 3 | the run comments | ship steps |

## §11 Out of Scope

- Start a CI job on GitHub.
- Local commands and written steps in a rule.
- Stop a person who marks a change Ready, or merges it, by hand.
- A change to the CI of any repository, and the first rule file of a repository.
- A limit on the number of builds over all changes.
- A rule that depends on the target branch.
- A command that wraps the push, a harness hook, and a local record of the yes.
- A job that blocks its pipeline: it needs no rule, because the pipeline is not green before it succeeded.

## §12 Reversed Decisions

None.

## §13 Open Questions

| Question | Layer (L1-L9) | Blocks executor? | Owner | Target resolve date |
|---|---|---|---|---|
| What does GitLab answer to a login with no right to start a job? Any refused start leads to the hand-over. | L2 | no | the first ship on GitLab: no live test runs before it | at that ship |
| Does the job list of a GitLab pipeline hold the jobs of its child pipelines? Assumed no: a rule names a job of the main pipeline. | L2 | no | the first ship on GitLab: no live test runs before it | at that ship |
| May the first repository commit a rule? Assumed yes in the grill. | L9 | no | developer, with the CI owners | before the first rule file |

## §14 L9 — Implementation Seams & Change Impact

Paths are under `afkv2/`, read at commit 1d82ae9c.

| Seam | Existing contract | Planned change | Impacted flows | Conventions and landmines | Verdict |
|---|---|---|---|---|---|
| Forge port: `ports/forge/{forge_cli,gitlab,github,common}.py`, `CONTRACT.md` | 12 commands, the same keys on both forges | 3 more; the wait loop is shared | none of today | a command stands in the field table and in both forge maps, and has a row in the contract; the wait loop counts an empty word as a failed read | fits |
| `skills/create-change-request/scripts/ci_watch.py:604` `mark_ready_if_green` | gate, reviews, CI (`:628`), comment (`:631`), Ready (`:636`) | the job check between CI and the comment | each ship | the only caller of `change-ready` | extends (ADR-0001) |
| `skills/create-change-request/scripts/ci_watch.py:500` `proof_preview` | the proof comment and its receipt | `jobs`, and 2 refusals | the ship page | the receipt does not cover the jobs | extends (ADR-0001) |
| `skills/create-change-request/SKILL.md`, Ship | 5 steps and a refusal table | the order of §7, and a row per new refusal | each ship | with no rule the text leads the old way | extends (ADR-0001) |
| `core/CORE-BEHAVIORS.md:9` | "Push to a Draft change" | the push rule of §7 | each agent push | the plugin build copies this text | extends (ADR-0001) |
| `skills/execute/SKILL.md:24`, `skills/code-review/SKILL.md:30`, `skills/autopilot/SKILL.md:42` | each tells the agent to push | none | none | the core behaviors reach each agent | fits |
| `tests/skills/test_change_request.py` | a bare origin, and a fake forge | a default branch that exists; answers for the new commands | the ship tests | the bare origin names a default branch that does not exist, so the rule read fails there; the fake answers ok to a command it does not know; `:1530` lists the forge commands that the ship scripts may call, so it needs `job-view` | fits |

Compatibility findings that the developer accepted (card i-hl-6):

| Who | Sees today | Will see | Way back |
|---|---|---|---|
| A repository with a rule | Ready on a green pipeline | Ready only when the named jobs succeeded too | delete the rule file |
| A repository with no rule | Ready on a green pipeline | the same, with 1 git fetch more | older plugin |
| A change from a fork | an agent can mark it Ready | the agent refuses, in any repository; you mark it by hand | older plugin |
| Any agent that pushes to a Ready change | the change stays Ready | it goes to Draft first, and the ship steps run again | older plugin |
| CI of a repository with a rule | a person starts the optional job | more runs, after your yes | delete the rule file |

The fork row also holds in a repository with no rule, because a fork does not show whether a rule exists.

**Integrations.**

| Consumer | Uses | Found by | Assumes | Change it sees | Keep smooth |
|---|---|---|---|---|---|
| CI of a repository with a rule | its own optional job | job lists of 9 pipelines of core-services; a search of core-services for afkv2, mark-ready and ready.json outside its spec folder: 0 hits | a person starts the job now and then | more runs of that job | a build starts last, after the developer's yes, with at most 3 failed runs per yes; the CI owners agree before the first rule file |

## §15 Requirements Trace

| Requirement | Solution | Where | Fit |
|---|---|---|---|
| AC-001, AC-002, AC-005 | `mark-ready` and `proof-preview` read the committed file of the default branch of the change's repository at each call, and look at no target branch. | §3 | 1 function reads the rule for both commands, so a change to it stays in 1 place. Beat the file interface of each forge, which needs 2 versions; git also serves a third forge. |
| AC-003, AC-004, AC-006 | No file means no job. A failed read or a file that is not exactly a list of names refuses. | §4 | 1 field keeps the check short to read and test. Beat a version field: an unknown field already refuses, so a later format is safe to add. |
| AC-016, AC-018, AC-019, AC-020 | `mark-ready` asks for each named job on the head commit, and only success passes. | §7 | The guard stands in the only caller of `change-ready`, so no second place can drift. Beat a guard in the port, which would tie generic code to 1 policy; more checks can join the same list. |
| AC-007, AC-008, AC-009 | `proof-preview` gives the jobs for the ship page. The first start waits for your yes and for `job-not-green`. | §7 | It reuses the refusal order of `mark-ready` as proof, so the checks exist once. Beat a dry-run option, which would be a second path to keep equal. |
| AC-010, AC-015 | `job-start` starts the job or refuses with its link; `job-view` waits. | §3 | The wait reuses the loop of `ci-wait`, so its limits stay equal. Beat a new wait command; GitHub starts can join later behind the same command. |
| AC-011, AC-012, AC-013, AC-014 | The ship steps say when a yes is needed. 1 comment per start holds the yes, the commit and the number. | §7 | A comment is visible to reviewers and to a new session on any machine. Beat a local record, which needs a format, a reader and a cleanup; a text rule is cheap to change. |
| AC-017 | `job-view` gives 1 of 6 states, and the ship steps give the action for each. | §6 | 1 word list for both forges keeps the ship steps free of forge words. Beat raw forge states, which would put 2 lists into each reader; a new forge maps to the same words. |
| AC-021, AC-022, AC-023 | 1 line in the core behaviors: set Draft, and push only when `change-draft` answers ok. Then the ship steps run again. | §7 | Every agent loads that text, so 4 skills need no copy. Beat a push command, which each skill would have to adopt; a hook can still be added later. |
| AC-024, AC-025 | The same line: compare the author with your login, and report a head that is not yours. | §5 | Both values are in answers that exist today, so no code is added. Beat a check in code, which would need to know whose yes it holds. |
