---
name: create-change-request
description: /afkv2:create-change-request — opens the one Draft change of a branch with its description, one request per person, proofs, mergeability case and one self-critique; watches CI in the background after each push; marks the change Ready at ship. Use to open or update a change, after a push, or at ship.
---

# /afkv2:create-change-request

The skill ends at Ready and the offer of gc. A human merges the change.

## Input

| Value | Source |
|-------|--------|
| target branch | the invocation; else the base branch in the repository config |
| change id | the invocation; else the `id` in the answer of `open`. Give the same form in each command: a url and a number read as 2 watches |
| plan folder, which holds the subtask contracts | the invocation, with the full path in the worktree of the run branch. A change with no plan has none |
| gate record | the invocation: the `path` that the end gate or the small lane answered. Ship needs it, except for a plan with no `> Rules: 2` line |
| ticket key | the invocation; else the parent ticket of the plan. None: the change gets no ticket link, and the proof comment goes on the change |

## The commands

`<python> <this skill's folder>/scripts/change_request.py <verb>` and `<python> <this skill's folder>/scripts/ci_watch.py <verb>`, with one JSON object on stdin, from the worktree of the change's branch. `<python>` is the Python in the setup install record (line `python`). Every answer is one JSON object; exit 0 is ok, 1 is refused, 2 is unreadable input. Every payload can hold `forge` and `repo`, and these 2 scripts pass them to their forge calls. The posts that `mark-ready` causes through the review find the forge from the repository.

## Open or update the change

Run this when the branch has its first commits, and again at ship.

1. **Push** the branch. Never force-push. Never push to a protected branch.
2. **Read the merge facts.** `merge-facts` with `target` answers `target`, `clean`, `conflicts`, `ahead`, `behind` and `fetched`. `conflicts` holds a file: merge the target in, resolve, push, and read again. Never rebase a pushed branch. `fetched: false` means the facts rest on the last fetch, or on a local branch when `target` has no `origin/`: say so in the case. `ahead` and `behind` are null when git gives no count.
3. **Write the parts.** Write for a reader who has not seen the plan: state the facts, name no plan file, and link no ticket without its summary.

   | Field | Holds |
   |-------|-------|
   | `description` | what changes and why, for this reader |
   | `requests` | a list of `{person, role, request}`: one entry per person, `person` a forge login with no @, `role` `assignee` or `reviewer`. `request` names the one thing this person must do or read |
   | `proofs` | a list of `{row, behavior, level, ran, evidence}`: 1 proof line per changed user-visible behavior. `row` is the plan row id, or a short name when the behavior has no plan row. `level` is `static`, `unit`, `integration`, `contract`, `api`, `ui-e2e` or `acceptance`. `ran` is the command or method. `evidence` is the result, link or file. With a gate record, take `proof_lines` of `proof-preview`: 1 per row. A change with no user-visible behavior gives an empty list. A subtask with a `Mockup:` design ref adds 1 line per mockup route: `level` `ui-e2e`, `ran` `side by side with the mockup`, `evidence` the version of the mockup, the count of each verdict and each `overruled` row, from its record `<plan>/review/<subtask>.mockup.md`. A small change that compared a screen adds the same line, from its record in scratch |
   | `found` | optional: a list of `{what, where, how}`, each bug seen along the way (below), with `pick`, `by` and `reason` once picked |
   | `mergeability` | the case that this change can merge now: the merge facts, what it can break, and how to undo it |
   | `self_critique` | one pass, one text: read `git diff <target>...HEAD` and the parts as the reviewer. Name the weakest point. Fix what costs little, and write what stays |

4. **Open.** `open` with the parts, and `ticket` when the ticket key is known; for a new change also `title` and `target`. Done when the answer holds `id`. `created: true` is a new Draft change. `created: false` wrote the description of the branch's open change; `draft: false` before ship means a change is open for review too early: report it to the developer.

`ticket_link` of the answer: after each open with `ticket`, the tracker's `link-put` adds the change url to the ticket, with no ship mark. It is null with no `ticket`. `linked: true` is done; `posted: false` means the ticket held the link already. `linked: false` names `code` and `reason`, and the change is still open: report the reason to the developer in 1 line; the next `open` tries again.

`open` replaces the whole description. A person's note goes in a comment. The title, the target, the assignee and the reviewers are set only when the change is created. `open` keeps the proof lines and found bugs it wrote in the git folder: `mark-ready` checks those.

### Found along the way

A bug you see outside your task: change no code for it. Add it to `found` at the next `open`: `what`, `where` (the file or the page) and `how` you saw it. A hands-off run adds to the same list. Add each fault of the mockup that a `.mockup.md` record names under its table.

A found bug that blocks a planned proof, or corrupts data or the running app: fix it in place, as its own task with its own test first and its own proof line. Give it `pick: fix-in-place`, `by` your name and the `reason`.

Every other pick is the developer's: `fix-now`, `ticket`, or `dropped` with a `reason`, and `by: developer`. Write a pick only from the developer's mark on the ship page, or from the developer's own message in chat; quote that message in `reason`.

## After each push

`start` with `id`. The answer comes at once, and `previous` holds what the last watch found; `previous.state: bad-record` means the old record was unreadable and the new watch has started. Keep working. `budget` is the seconds the watch waits, 5400 by default. `interval` is the seconds between its reads, 180 by default: under 30, one long wait can pass the command's time limit.

Read `status` with `id` before each push and each new subtask. The watch writes its result to a record; `status` makes no forge call.

| `state` | Meaning | Next action |
|---------|---------|-------------|
| `watching` | CI still runs | keep working |
| `finished` | `status` is `success`, `failed` or `canceled`; `current_head: false` means an older commit: the forge did not show the pushed commit within 5 minutes, or a newer commit exists here | see below |
| `no-verdict` | the watch ended with no final status; `reason` says why | `start` after the next push, or read CI at ship |
| `lost` | the watch process stopped with no result | `start` |
| `change-not-open` | the change merged or closed during the watch; `change_state` says which | `merged`: offer gc ("After the merge"). `closed`: report it |
| `none` | no watch has run | `start` |

`watch` run by hand ends with `superseded` when a newer `start` took over: read `status`.

A red CI does not stop work on the branch. Report it to the developer in one line. Fix a failure in code you own. For a failure in code you do not own, check whether the target branch has the fix, and merge it in when it does.

## Ship

Ship needs a gate record that passed and was judged, a proof line per row, a pick for each found bug, and the developer's ship mark on the exact proof comment. A plan folder also needs each subtask's review finished, with no delta check owed or parked: `mark-ready` runs the review's `finish` for each subtask contract once the gate record passes, so a review that owes no more work stops here. A commit pushed after a review stopped gets no review round: name each such commit in `description`, so that the developer sees it. A plan with no `> Rules: 2` line ships with no gate record, on the review check alone.

Each push during ship goes back to step 1.

1. **Update.** Run "Open or update the change" with the final proofs and found bugs.
2. **Show the ship page.** `proof-preview` with `id`, `gate` and `ticket` answers `body`, `pictures`, `where`, `receipt`, `notice`, `secrets` and `proof_lines`. Show the developer, on one page card (`/afkv2:visualize`): the exact `body`, each picture, `where` it goes, `notice` when it is not empty, each `secrets` hit, and each found bug with the picks fix now, ticket and drop with a reason. The developer's ship mark on that card is the yes to post. End the turn. When the developer answers, write the picks into `found` and run step 1 again. In chat with no page, the developer's own message after the preview is the mark.
3. **Wait.** Run `watch` with `id` as a background shell of the harness: its exit wakes you. A harness with no background shell: end the turn and say that CI runs.
4. **Mark.** `mark-ready` with `id`, `gate`, `ticket`, the `receipt` the developer marked, and `plan` when there is one. It verifies the gate record, then the reviews, then CI. Then it posts the proof comment with the tracker's `comment-put` (with no ticket: on the change), and marks the change Ready. A failed post leaves the change Draft. Done when the answer holds `draft: false`; `comment` names the posted comment, and `comment.posted: false` means it was on the ticket already. `marked: false` means the change was already Ready.
5. **Check the merge.** Run "End of ship" in "After the merge".

| Refusal | Meaning | Next action |
|---------|---------|-------------|
| `no-gate`, `gate-unreadable`, `gate-version-unknown` | no gate record at `gate`, none given, or it cannot be read | pass the `path` that the end gate or the small lane answered; with none, the gate must run first |
| `gate-not-passed`, `verdict-no-description`, `evidence-changed`, `gate-head-stale` | `failures` names each row: not passed, waiting, not judged, a verdict that does not describe what it saw, changed evidence, or commits after the gate head outside the spec folder | the gate runs again (`/afkv2:autopilot`); a waiting row needs the developer. Report each failure. The change stays Draft |
| `code-before-go`, `no-lane` | a small-lane gate record: a commit before the developer's go changed code, or this worktree holds no small lane | the change cannot ship on this go: report it; the developer decides. Run `mark-ready` from the worktree of the lane |
| `proof-missing`, `proof-field-missing` | a gate row has no proof line, or its line lacks a field; `failures` names the behavior or the field | add the line, run step 1, then mark again |
| `found-open` | a found bug has no pick | show it on the ship page; write the developer's pick, run step 1, then mark again |
| `proof-not-posted` | no receipt, or the comment changed after the developer's ship mark | go back to step 2 |
| any error of the tracker's `comment-put` (`bad-receipt`, `too-large`, `gh-too-old`, `no-push-access`, `not-supported`, a setup or transport code) | the tracker refused the comment; nothing is Ready | its Comment, Setup and Transport codes in `afkv2/ports/tracker/CONTRACT.md`; report `reason` |
| `mark-not-written` | the comment is posted, but the local mark that gc reads is not written | mark again: the post finds the comment and posts nothing |
| `review-open` | `reviews` names each subtask, why, and `next` | `next: run-review`: run that subtask's review to its stop, then mark again. `next: mark-again`: a post failed, or the review command crashed, and the next mark tries it again: mark once more, and report it when it stays. `next: developer`: this review cannot clear by a run: it has stopped, or it gave no report. Report `why`. The change stays Draft |
| `head-differs` | the local head is not the head of the change | push and go back to step 1, or run from the branch of the change |
| `ci-running` | checks still run, or wait for a human | run `watch` as in step 2, then mark again. When `watch` ends `no-verdict` with `status: running`, report that a check may wait for a human, and stop. The change stays Draft |
| `ci-red` | a check failed or was canceled | fix, push and go back to step 1, or report the failure to the developer. The change stays Draft |
| `ci-none` | the forge shows no checks on the change | run `watch` as in step 2, then mark again: checks can appear late after a push. When it stays, report it; the developer marks the change Ready |
| `change-not-open` | the change is merged or closed; `change_state` says which | `merged`: offer gc ("After the merge"). `closed`: report it |
| `not-draft` | `open` created a change that is not Draft | report the url; a human sets the flag |
| `target-differs` | `open` got another target than the `target` of the open change | read the merge facts for that `target`, or report it |
| `no-branch` | `open` found no branch checked out | pass `id` or `source` |
| `no-target`, `no-merge-answer` | git has no such target, or gave no merge answer | correct `target`, or report the reason |
| `watch-not-started`, `no-repository`, `bad-record` | the watch has no process or no record | `reason` names the fix |
| `command-failed` | the forge command crashed or ran past its limit | run the command once more, and report `reason` when it stays |
| other codes | the forge port's error codes, with its `reason` | `afkv2/ports/forge/CONTRACT.md` |

### After the merge

`/afkv2:gc` removes what a merged change leaves behind. Offer it once per change. 3 places can show the merge: a watch state, the mark-ready refusal and the end of ship. The first one offers gc; the others skip the offer.

- **Offer gc.** In this worktree, run steps 1 and 2 of `/afkv2:gc`: it lists what goes and asks the developer for a yes. Then end the turn. Its step 3 runs only after the developer's yes.
- **End of ship.** Run step 1 of `/afkv2:gc` once: its list asks the forge. `change` holds a merged change: run its step 2. Otherwise tell the developer to run `/afkv2:gc` after the merge.
