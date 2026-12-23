# afkv2

Workflow vocabulary of the afkv2 plugin (AFK 2.0): the words its skills, plans and pages use. Domain vocabulary of a consuming repository stays in that repository's own glossaries.

## Chain and lanes

**Chain**:
The fixed order of skills that takes a ticket to a merged change: grill-requirements, to-prd, propose-solution, propose-verification, to-subtasks, autopilot (with code-review), create-change-request, gc. Each skill reads what the previous one wrote and never assumes who ran before it.
`Related:` Lane, Chain smoke run

**Lane**:
The size class of a piece of work — small, medium or large — that decides which chain steps it runs. 2.0 ships the medium lane and the small lane (`/afkv2:small-change`). The developer picks the lane by the skill they start; `/afkv2:small-change` proposes the medium lane when the work grows.
`Related:` Chain

**Chain smoke run**:
One ticket taken through the whole chain to prove the chain works end to end. It passes when the ticket reaches a Draft change with green local tests, on every supported harness, with a human answering the grill and approving the plan.
`Related:` Chain, Change request

## Rules the agent carries

**Core behaviors**:
The always-loaded rule text, at most 8,000 characters, that the plugin's session-start hook adds to every session where afkv2 is enabled, on every supported harness. It never lives in the user instruction files; setup removes any v1 block from them, so a session carries one AFK rule set.
`Related:` Interim behaviors · `Avoid:` core block, behaviors block

**Interim behaviors**:
The temporary rule text in the user instruction files while v2 is being built, in place of the v1 block. It is removed when the afkv2 hook carries the core behaviors.
`Related:` Core behaviors, Friction switch · `Avoid:` interim block

**Friction switch**:
An environment variable or a file edit that turns off one v1 gate, for the v2 build only. Every switch is undone when the build ends.
`Related:` Interim behaviors

**Two-way door**:
A choice that can be undone on the branch at low cost: the agent decides it and records why. Its opposite, a one-way door, is hard to undo or reaches outside the branch, so the agent parks it for a human.
`Related:` Parked subtask · `Also:` one-way door

## Ownership

**Ownership grade**:
How freely the agent may change a piece of code: own (change freely), shared (minimal diff, tell the co-owners) or not owned (minimal diff, that code's own rules, the facts stated in the change). Code the repository config does not list counts as not owned.
`Related:` Good guest

**Good guest**:
How the agent works in code it does not own: a minimal diff, that code's own standards, the facts in the change, and no reference to our plan or ticket without a summary.
`Related:` Ownership grade

**Collaboration branch**:
An unprotected branch that several teams merge into. Its CI must stay passable, because a red CI there blocks every team on it.

## Runs and artifacts

**Run branch**:
An orphan branch per feature that holds the run files (the plan folder, journal, decision ledger, review telemetry). The spec folder (PRD, SDD, ADRs, grill log, page documents) is not a run file; it stays with the feature's change. gc removes the run branch after the change merges; no record of the run is kept.
`Related:` Chain, Run worktree

**Run worktree**:
The worktree of the run branch, in the folder of the feature worktree plus `-run`. Autopilot adds it; gc removes it, with the run branch, after the change merges.
`Related:` Run branch, gc target

**gc target**:
The record of what gc listed for one feature branch: one JSON file in git's own folder, `afkv2-gc/<encoded branch>.json`, never committed. The removal and the later command act only on it. The later command deletes it when nothing is left.
`Related:` Run worktree, Merged

**Smart zone**:
The context size in which an agent still works well, about 300k tokens. A subtask must fit inside it; an oversized one is split.

**Parked subtask**:
A subtask autopilot stops on because it needs a human decision; its dependents stop with it. It counts as a grill or plan failure and is recorded for retro.
`Related:` Two-way door

**Change request**:
The forge's review unit — a merge request on GitLab, a pull request on GitHub. The agent opens it as Draft, marks it Ready at ship, and a human merges it.
`Also:` change · `Avoid:` MR, PR (when the text is forge-neutral)

## Grill and design

**Round 0**:
An optional first grill round in which the human writes their own reading of the ticket. The agent treats it as unverified input and checks it while agents read the code.

**Worked example**:
One use case — frequent, edge or risky — walked from its starting data to its result, with sample data when the feature makes data. Its picture fits the case: a flow chart for a user flow, a table for produced data, often more than one.

**Fork card**:
A card that shows the human a design choice the agent could not settle, with the options side by side. A lasting disagreement between two providers also becomes a fork card.

**Agent pane**:
A second agent session, of another provider or a higher model tier, that the agent starts and talks to — for a second design draft or an adversarial review.
`Related:` herdr

**herdr**:
The terminal workspace manager that holds agent panes: workspaces, tabs and panes, with a command line that starts an agent in a pane, prompts it, waits for it and reads its output. An agent learns its commands from the herdr playbook skill (`afkv2/skills/herdr-playbook/SKILL.md`). Setup installs it after the developer's yes. A session outside herdr has 1 solution proposer.
`Related:` Agent pane, Solution proposer

## Pages

**Page engine**:
The plugin part that turns a page document into the page a human reads and answers. Agents never write page HTML; they write the page document.
`Related:` Page document, Freestyle component

**Page document**:
The JSON an agent writes for one grill or design session, round by round. It is kept in the feature's spec folder next to the PRD, so a past session can be opened again to read, audit or continue.
`Related:` Page engine

**Freestyle component**:
The one component that holds any HTML or SVG the agent writes, for what no other component covers. Each use is marked, so a repeated use can become a component.
`Related:` Page engine

**Map**:
A diagram that keeps the high-level view of a session's topic — a scope tree, a module structure, a simulated run — coloured by settled, open and current focus. A page has as many maps as its topic needs; there is no single big-picture map.
`Avoid:` big-picture map

**Steer**:
A human note on a map node or about the whole session, rather than on one card. The agent records it word for word and treats it as a standing rule for that node or that session until the session ends.

**Mark**:
A human's explicit answer on a card: accept, sign, an option, reopen, changes or a write-in. A clear, unambiguous note settles a point too; the agent states how it read the note, and a point with conflicting signals stays open.
`Related:` Steer

**Claim ledger**:
The list in the grill log of every load-bearing statement about how something works now, each with its status: pending, verified with a citation, refuted with a citation, or external and acknowledged by the human. Nothing settles on a pending claim.
`Related:` Exit gate

**Exit gate**:
The check that ends a grill: every claim verified or acknowledged, every term verified, the policy, staples, examples and devil's-advocate rows present, and no point left open in the current round.
`Related:` Claim ledger

**Page**:
The HTML a human reads and answers. The page engine builds it from a page document.

**Note**:
A comment a human writes on a page element, as a lavish annotation, and sends with Send to Agent.

**Reply**:
What the agent writes back to one note, shown in that note's row. Each note gets its own reply, written for that note. The page document keeps it in the round's `replies`.
`Related:` Note

**Ad-hoc page**:
A page an agent writes outside an afk step, to talk with a human about any topic.

**use-lavish**:
The afkv2 skill that tells an agent how to organize a page, write its content and reply to the human's notes. It loads visualize for the components. Any agent may load it, in an afk step or ad hoc; a human starts an ad-hoc page with /afkv2:use-lavish and a topic.

**Merged**:
The forge reports the feature's change as merged, into any target branch, and no change on the branch is still open. Only the forge decides; a git history check does not count, because a squash merge leaves the feature tip outside the target.

**Feature**:
Any piece of work on its own branch and worktree: a new feature, a bug fix, a small enhancement, or a follow-up for a gap found after delivery. Not the size of the work; that is the lane.

**Section**:
A part of a page that holds the current state of one part of the topic, kept up to date every round and open to a note at any time. Sections are not fixed: they appear, merge or go away as notes and answers change the topic, and a section that depends on another links to it.

**Question for others**:
A point of a grill that neither the human nor the code can settle, so someone outside the session must answer it: a product owner, a tester, a director or another team. It is kept with who to ask, its context, why the answer is needed, the ways we see and an example, written so that person can read it.

**Solution proposer**:
An agent session, of Claude or Codex, that drafts a whole design on its own from the design inputs. A lasting disagreement between 2 solution proposers becomes a fork card.

**Agent run time**:
The days the agents would need to build a design, from the plan to a change ready for review, with no human work counted. Shown as a low, likely and high range.

**afkv2 agent**:
The agent in a side pane that builds an afkv2 change while the developer works in another repository. It runs the afkv2 lanes in a plugin worktree and sends milestone notes to the main agent that opened it.

**Main agent (dogfood)**:
The developer's session of the real work that opened an afkv2 agent with /afkv2:dogfood. It applies each milestone ad hoc and never writes a plugin file.

**Milestone**:
A committed afkv2 change that the afkv2 agent judges usable for 1 named purpose, not released.

**Milestone note**:
The prompt that the afkv2 agent sends to the main agent: what changed, the worktree paths, how to use it, the delta to redo, and what cannot apply ad hoc.

**Apply ad hoc**:
The main agent uses the changed files from the plugin worktree in place of the installed copy, for the rest of its session, at once on receipt of the note. The latest instruction always wins: work done under the old text that the new text does differently is redone as a delta.

**Earliest convenience**:
The moment a queued milestone note reaches the main agent, after its current turn ends.

**Mockup**:
A self-contained HTML file that simulates a feature's screens and behaviour with fixture data; no backend

**Design catalog**:
Per-service record of the real app's look: tokens, component cards, shell and page shapes, each checked against the live app

**Anchor**:
The evidence a mockup copies its look from: catalog, live screenshots or frontend source

**Capability walk**:
Clicking every story and acceptance criterion through the mockup from its entry screen

**Ready rule**:
What a repository requires, beyond the checks of afkv2, before a change goes Ready. It is a committed file of that repository.

**Required job**:
A CI job that a Ready rule names. It must succeed on the head commit of the change.

**Ready process**:
All steps that take a change from Draft to Ready: the ship checks, the proof comment and the Ready rule. Each later push starts it again.
