# PRD — 232: each repository defines what must pass before a change goes Ready

## Problem Statement

- A repository can hold an expensive CI job that is optional, such as a full build. The pipeline is green when that job failed or never ran.
- afkv2 reads only the pipeline status. So it marks a change Ready when the full build failed or never ran, and a reviewer can merge a change that breaks the target branch.
- A Ready change can still change. An agent that pushes a fix leaves it Ready, while the checks belong to the old commit.

## Solution

Each repository can commit a **Ready rule**: a file that names the CI jobs that must succeed before a change goes Ready. afkv2 holds the generic mechanism and no rule of any repository.

When every other ship check passed, the agent proposes to start each **required job**. The developer says yes, the agent starts the job and waits. The change goes Ready only when each required job succeeded on the head commit. When an agent changes a Ready change again, it sets the change back to Draft first, and the whole **Ready process** starts again.

Terms (`afkv2/GLOSSARY.md`): Ready rule, required job, Ready process.

```mermaid
flowchart TD
  A[Draft] --> B{Every other ship check passed?}
  B -->|no| A
  B -->|yes| C{Ready rule?}
  C -->|none| R[Ready]
  C -->|broken or unreadable| A
  C -->|names jobs| D[Agent proposes the jobs]
  D -->|developer says yes| E[Jobs run on the head commit]
  E -->|all succeeded| R
  E -->|failed| F[Agent fixes and pushes]
  F -->|fewer than 3 failed runs| E
  F -->|3 failed runs| G[Agent stops and reports]
  R -->|agent must push again| A
```

## Catalog

What the state of a required job on the head commit means for the change.

| Id | State of the required job | The change | What the agent does |
|----|---------------------------|------------|---------------------|
| JS-1 | succeeded | can go Ready | continues the Ready process |
| JS-2 | not started | stays Draft | proposes the job to the developer |
| JS-3 | running | stays Draft | waits for the result, and starts no second run |
| JS-4 | failed because of this change | stays Draft | fixes it, pushes, and starts the job again with no new yes |
| JS-5 | failed because of the target branch | stays Draft | merges the fix from the target branch; with no fix there, reports it and waits |
| JS-6 | failed or canceled with no code cause, such as a lost runner | stays Draft | reports it, and starts the job again only after a new yes |
| JS-7 | no such job, or it was renamed | stays Draft | reports the name that the rule holds |
| JS-8 | succeeded on an older commit only | stays Draft | treats it as JS-2 |

## User Stories

1. As a repository team, we want to commit a rule once, so that every afkv2 agent follows it with no setup per person.
2. As a developer, I want a change marked Ready only after the jobs my repository names succeeded on its last commit, so that a green pipeline cannot hide a failed build.
3. As a developer, I want to confirm an expensive job before its first run, so that it runs only when the change is ready.
4. As a reviewer, I want a change to be Draft while it still changes, so that Ready means that every check ran on what I read.

## Acceptance Criteria

The rule:

- [ ] AC-001 The default branch of a repository holds a Ready rule that names 1 or more CI jobs → every afkv2 agent in that repository applies it, with no step per user.
- [ ] AC-002 The branch of the change is older than the rule, or holds another version of it → the rule of the default branch applies.
- [ ] AC-003 The repository has no Ready rule → the change goes Ready on the other ship checks alone, and the agent proposes and starts no job.
- [ ] AC-004 The rule is broken or cannot be read → the change stays Draft, and the agent reports the reason. It never counts as no rule.
- [ ] AC-005 The rule applies to every change, whatever branch the change merges into.
- [ ] AC-006 The rule names something other than a CI job → it counts as a broken rule (AC-004).

The start of a required job:

- [ ] AC-007 Another ship check has not passed → the agent does not propose and does not start a required job.
- [ ] AC-008 Every other ship check passed and a required job has not run on the head commit → the agent proposes the job in the same stop as the developer's mark on the proof comment.
- [ ] AC-009 The developer has not said yes → the agent starts no required job, and the change stays Draft.
- [ ] AC-010 The developer said yes → the agent starts the job on the head commit and waits for its result with no further message from the developer.
- [ ] AC-011 A required job failed and the agent pushed a fix for it → the agent starts the job again with no new yes.
- [ ] AC-012 A required job failed 3 times on a change since the developer's yes → the agent starts no further run and reports the 3 failures. After the second failure it can still run once more.
- [ ] AC-013 A push has another reason than the failed job → the next run needs a new yes.
- [ ] AC-014 The yes is recorded for the change → a new session on the same change reads it and does not ask again for the same run.
- [ ] AC-015 The login of the agent has no right to start the job, or the forge is GitHub → the agent gives the developer the link of the job, waits for the result, and continues with no further message.

Ready:

- [ ] AC-016 Every required job is in state JS-1 → the change goes Ready when the other ship checks still pass.
- [ ] AC-017 At least 1 required job is in a state from JS-2 to JS-8 → the change stays Draft, and the agent does what the row says.
- [ ] AC-018 The pipeline is green while a required job failed or never ran → the change stays Draft.
- [ ] AC-019 A required job succeeded on the head commit and the target branch moved after that → the result stays valid.
- [ ] AC-020 No agent marks a change Ready while a required job has not succeeded, on any request. The agent tells the developer to mark it Ready in the forge by hand.

Back to Draft:

- [ ] AC-021 An agent is about to push to a Ready change, in any repository, with or without a Ready rule → the agent sets the change to Draft before the push.
- [ ] AC-022 The change could not be set to Draft → the agent does not push, and reports the reason.
- [ ] AC-023 A change went back to Draft → it goes Ready again only through the whole Ready process, a push of 1 line or of documents only included.
- [ ] AC-024 The Ready change belongs to another person and the developer gave no yes → the agent sets no Draft and does not push.
- [ ] AC-025 A person pushed to a Ready change → the agent changes nothing on it, and reports it when it next reads the change.

## Worked examples

### WE-01 — frequent: the full build passes

| Step | Data | Result |
|------|------|--------|
| Rule | job `full-build`, on the default branch | applies to the change |
| Commit a1, every other check passed | `full-build` not started | the agent proposes it; Draft |
| The developer says yes | | the agent starts `full-build` on a1; Draft |
| `full-build` succeeds after 50 minutes | the head is still a1 | Ready |

### WE-02 — edge: a review comment after Ready

| Step | Data | Result |
|------|------|--------|
| Ready on commit a1 | the reviewer asks for a fix | the agent sets Draft |
| The agent pushes a2 | the success on a1 does not count | the agent proposes `full-build` on a2 |
| The developer says yes, and the job succeeds on a2 | every other check passed | Ready |

### WE-03 — risky: the target branch is already broken

| Step | Data | Result |
|------|------|--------|
| `full-build` fails on a1 | the failed module is not in the change, and fails on the target branch too | Draft |
| The agent reads the log | no fix on the target branch yet | the agent reports the module and waits |
| The fix lands on the target branch | the agent merges the target branch in, as a2 | the agent starts `full-build` on a2 with no new yes |

### WE-04 — edge: the agent's own fix fails twice

| Run | Commit | Result |
|-----|--------|--------|
| 1, after the developer's yes | a1 | failed; the agent pushes a2 |
| 2, no new yes | a2 | failed; the agent pushes a3 |
| 3, no new yes | a3 | failed; the agent stops and reports the 3 failures |

## Access & validation policy

| Capability | Permitted | Denied | Data scope | Validation |
|------------|-----------|--------|------------|------------|
| Change the Ready rule | people who can merge to the default branch | an agent on its feature branch: its copy has no effect | the repository | a broken file keeps every change Draft |
| Start a required job | the agent after the developer's yes, and after its own fix of a failed run | the agent with no yes; a login with no right to run CI jobs | the change of the agent | every other ship check passed |
| Mark Ready without a required job | the developer, by hand in the forge | every agent | the change | none |
| Set a Ready change back to Draft | the agent, before its own push | an agent on another person's change with no yes | the change that the agent pushes to | the change is open |

## Implementation Decisions

- A Ready rule names CI jobs only: [ADR-0001](adr/requirements/0001-a-ready-rule-names-ci-jobs-only.md).
- The rule comes from the default branch, with no exception for a change that repairs it: [ADR-0002](adr/requirements/0002-the-rule-comes-from-the-default-branch.md).
- The rule is the file `.afkv2/ready.json` of the repository. It is separate from the afkv2 config of a developer or a team.
- The forge commands of afkv2 gain 3 abilities: set a change to Draft, read 1 job of the head commit, and start 1 job.
- The return to Draft holds for every skill that pushes, not only for the ship step.

## Testing Decisions

- A good test runs the real ship command against a fake forge that keeps state, and checks what the forge received.
- The main proof: the pipeline is green and the required job never ran, so the change stays Draft; the job succeeds, so the change goes Ready.
- Each state of the Catalog gets a test. Both forges get a contract test for each new ability.
- Prior art: the tests of the Ready step and the fake forge commands of the plugin.

## Out of Scope

- Start a CI job on GitHub: later work. The first version checks the result and gives the link.
- Local commands and written steps in a rule: ADR-0001.
- Stop a person who marks a change Ready, or merges it, by hand.
- A change to the CI of any repository.
- A limit on the number of builds over all changes: the CI of the repository holds it.
- A rule that depends on the target branch.

## Further Notes

- An earlier requirement, AC-064 of the first afkv2 PRD, marks a change Ready on settled reviews and green CI. This feature adds the Ready rule to it.
- A user gets the mechanism with the plugin release that holds it. An older plugin ignores the rule.
- 2 changes that each pass can still break the target branch together (AC-019).
- A change that repairs a broken rule, or renames a required job, meets the old rule. The developer marks it Ready by hand.

Risks:

- Risk: Yes. The developer still asks the CI owners before the rule file goes into the first repository; on a no, only that file stays out. (May this repository commit a file that makes agents run the full build before each change goes Ready?) — assumed, CI owners must confirm.
