---
name: prototype
description: /afkv2:prototype — turns a settled PRD into 1 clickable HTML mockup that holds each new screen and each existing screen that the feature affects, drawn from its current state, looks like the app and has made-up data. Anchors on the design catalog, the live app or the frontend source, shows the mockup file in lavish or by its file:// path, edits it for each note, and settles PROTOTYPE.md and the INDEX row. Stops with no_ui when the feature affects no screen. Use after the PRD is settled, before the design.
---

# /afkv2:prototype

1 run turns a settled PRD into 1 clickable mockup that holds every screen that the feature adds or affects, takes the developer's notes on it, and settles `PROTOTYPE.md`. Write each mockup by [MOCKUP.md](MOCKUP.md), and `PROTOTYPE.md` by [PROTOTYPE-FORMAT.md](PROTOTYPE-FORMAT.md). Only this skill writes `PROTOTYPE.md` and the `INDEX.md` Prototype row.

## Hands-off

A hands-off subagent, such as an autopilot executor, has no developer at the keyboard. It opens no page, writes no file, and parks with the reason that a developer must run the prototype.

## The commands

Run each command from the repository root, in the worktree of the branch. `<python>` is the Python in the setup install record (line `python`). Every answer is 1 JSON object: `{"ok": true, ...}` or `{"ok": false, "error": {"code", "reason"}}`; exit 0 is ok, 1 is refused, 2 is unreadable input.

```sh step=start
<python> "<this skill's folder>/scripts/prototype_files.py" start --ticket "<ticket key>"
```

```sh step=check
<python> "<this skill's folder>/scripts/prototype_files.py" check --mockup "<mockup>"
```

```sh step=settle
<python> "<this skill's folder>/scripts/prototype_files.py" settle --ticket "<ticket key>"
```

```sh step=show
<python> "<this skill's folder>/scripts/mockup_show.py" show --mockup "<mockup>"
```

```sh step=wait
<python> "<this skill's folder>/scripts/mockup_show.py" wait --mockup "<mockup>" --notes-file "<notes file>"
```

```sh step=reply
<python> "<this skill's folder>/scripts/mockup_show.py" reply --mockup "<mockup>" --reply-file "<reply file>"
```

```sh step=end
<python> "<this skill's folder>/scripts/mockup_show.py" end --mockup "<mockup>"
```

The parallel-mode verbs of [core/PARALLEL.md](../../core/PARALLEL.md):

```sh step=parallel-status
<python> "<this skill's folder>/../../scripts/parallel.py" status --ticket "<ticket key>"
```

```sh step=take-settled
<python> "<this skill's folder>/../../scripts/parallel.py" take-settled --ticket "<ticket key>" --log "<spec dir>/GRILL-LOG.md"
```

```sh step=parallel-note
<python> "<this skill's folder>/../../scripts/parallel.py" note --ticket "<ticket key>" --text-file "<note file>"
```

## No screen, no mockup

Read the `## User Stories` and `## Acceptance Criteria` of the PRD. When no story adds or changes a screen, find the affected screens by "The affected screens", 1 and 2, first: the feature can change a screen that no story names. When that search finds none either, stop with `no_ui`: the run writes no file, shows no mockup, starts no app and leaves the `INDEX.md` Prototype row as it is. Tell the developer that the feature has no screen to draw, and what you searched.

## The affected screens

A feature changes more screens than its stories name. Find them all before you draw.

1. **Find.** List each thing that the feature changes: data, a state, a rule, a right, an action, a message. For each, follow the code to every place where a user meets it, in every frontend: a page, a list with its columns, filters and sorts, a form, a dialog, a menu, a count, a report, an export, a notification. Search also for the screens that read the thing indirectly, such as a count of the rows in 1 state. Delegate the search to a subagent, and take back 1 line per screen with a file citation.
2. **Sort.** Each screen is `new`, `changed` or `not changed`, with why. `changed` holds each screen where the user sees or does something different after the feature. The PRD does not say how a changed screen looks: draw what follows from the PRD, and name it in the Decisions section. It does not say how the screen must behave: that is a PRD gap (step 5).
3. **Capture.** Open each changed screen in the running app, and take a screenshot of each state that the feature touches, by step 2 of "Steps". With no running app, read its source, and list every part of it with a file citation.
4. **Show the list.** Tell the developer the new and the changed screens, and each screen that you checked and that does not change, 1 line each. Do not wait for an answer.

## Steps

`<afkv2 data folder>` is `%LOCALAPPDATA%\afkv2`. `<run>` is the ticket key and the start time of the run, such as `ABC-12-20260101T0930`.

1. **Start.** Run `start`. Add `--frontend "<name>"` when the developer names the frontend. Keep `spec_dir`, `prd`, `requirement_adrs`, `prototype_md`, `mockup_dir`, `frontend`, `anchor`, `catalog_unchecked`, `live` and `resume` of the answer. Then check for a screen by "No screen, no mockup". Then run `parallel-status`: `grill_live` true puts the run in parallel mode, by [core/PARALLEL.md](../../core/PARALLEL.md) "The prototype". On a refusal:

   | Code | Next action |
   |------|-------------|
   | `missing-input` | the ticket has no PRD: stop, and name `/afkv2:to-prd` |
   | `no-frontend` | the PRD exists: first check for a screen by "No screen, no mockup", in the `PRD.md` of the ticket folder under the `spec_folder` of `.afkv2/config.json`. Then stop, and give the developer the command of the reason |
   | `pick-frontend` | first check for a screen in the same way. Then ask the developer which of the listed names, and run `start` again with `--frontend` |
   | any other code | the repository config is missing or broken: stop, and give the developer the reason |

   `resume` true: read `PROTOTYPE.md` and the mockup it names, and run `check` on it; fix each line it names, as in step 3. Run step 2. The mockup lacks an affected screen, or holds it only as a stub: draw it by step 3, and add its rows to `PROTOTYPE.md`. Then go to step 4.

2. **Anchor.** Copy the look of the app from the source that `anchor` names:

   | `anchor` | Read |
   |----------|------|
   | `catalog` | the catalog README and its cards in `frontend.catalog`: copy each checked card as it is. A card of `catalog_unchecked` is a lead, not the look: compare it with the live app first, and fix the mockup to the live app |
   | `live` | screenshots of the live app: its shell, the screen type nearest each new screen, and each changed screen |
   | `source` | the tokens, the components and the shell in `frontend.source`; delegate the read to a subagent, and take back a digest with a file citation for each item and the parts of each component |

   With a `live` block in the answer, also on the `catalog` anchor, start the app:
   1. Probe the `address` of the block. It already answers before the start: start no app, because another server holds the address. Use the next anchor, and record the cause for the Fidelity section.
   2. Check that each variable that `needs` names is set. A variable is missing: start no app, use the next anchor, and name the missing variables for the Fidelity section.
   3. Run the `start` command of the block as a background command the harness tracks, in `/bin/sh`, or in Git Bash on Windows: the block holds POSIX shell syntax.
   4. Wait until the `address` answers, at most `ready_seconds`.
   5. Take the screenshots with the browser driver into `<afkv2 data folder>/shots/<run>/`.
   6. The app does not answer, or the browser driver fails: use the next anchor (`catalog`, else `source`), and record the cause for the Fidelity section.

   With no `live` block, or when the steps above start no app: ask the developer once for the address of a running app that the run may screenshot, such as a dev server they run or a shared test environment, and whether they sign in to it in the browser of the driver. An address the developer gives is their app: start no app and stop none there, and take the screenshots by step 5. With no address, keep the anchor, and record the cause for the Fidelity section.

   List the parts of each component that the mockup uses, by "Components of the anchor" in [MOCKUP.md](MOCKUP.md), such as the filter row, the header and the footer of a table.

   Look up the practice of each new screen by "Practices" in the core behaviors: a screen of the app with the same shape, such as a config dialog for the same kind of scope. Copy its fields, its picker filters and its validations; a difference is a Decisions line with why.

   Find, sort and capture the affected screens by "The affected screens". This is also done on the `catalog` anchor: a catalog holds shapes, not the current screens.

   Also map the neighbours of each screen: the screens a story enters from, and the screens the new screen links to.

3. **Draft.** Write 1 mockup file with every new and changed screen into `mockup_dir`, by [MOCKUP.md](MOCKUP.md) and by "Bound to the PRD", with made-up data only. Draw each changed screen by "Changed screens" in [MOCKUP.md](MOCKUP.md): first as it is today, then the change on top. Copy the look of the app, and never copy a record from a screenshot, the live screen or its database. Only this file is the mockup: a version that you build from parts elsewhere goes into it before you show it. A mockup of an earlier run is already in `mockup_dir`: keep it and its edits, and change it instead of a new draft. It has 1 file per screen: merge the screens and their edits into 1 file, and delete the other files. The direction is unclear: give 2 to 3 variants in the file. Run `check` on the mockup, and fix each line it names. Done when `check` answers ok.

4. **Take the notes.** By "Notes loop".

5. **Stop on a PRD gap.** A note or a story needs an answer that the PRD does not hold: stop with `prd_gap`, name the gap, and name `/afkv2:grill-requirements`. In parallel mode, send the note to the grill by "Bound to the PRD" instead, and go on.

6. **Settle.** Only the developer settles a direction. Then:
   1. Delete the losing variants and the switcher bar from the mockup. Run `check` again.
   2. **Capability walk.** Click every story and acceptance criterion of the PRD through the mockup, from its entry screen. Then open each new and each changed screen of the list, and see its change. The Coverage table holds 1 row per story: `reachable`, or `gap` when the story or one of its criteria cannot be reached. Name each criterion that is a gap in the Decisions section.
   3. **Component walk.** Compare each region of the mockup with its anchor component. A region that drops a part of its anchor component, or changes its sizes, type or colours, is a difference: fix it, unless a line of the Decisions section names it with why.
   4. **Data-shape walk.** For each element that shows data, find the record of each shape by MOCKUP.md "Data shapes" and look at it on its screen. Add a missing record to the made-up data, and fix each cut value, overflow or broken layout.
   5. **Fidelity pass.** With the app running, put each mockup side by side with the live screenshots, and fix each difference in the shell, the spacing, the type and the components. A changed screen differs from its screenshot only by the change: a part of today that is missing or simpler is a difference to fix. Record what you compared and each difference left. With no app running, mark the fidelity by the anchor: `catalog` when `catalog_unchecked` is empty, else `source-only`.
   6. Write `PROTOTYPE.md` by [PROTOTYPE-FORMAT.md](PROTOTYPE-FORMAT.md). The fidelity mark comes from the anchor and the fidelity pass.
   7. Run `settle`. Its secret scan comes first; then it refuses `not-committed`: commit the files that it names, run `settle` again, and commit `INDEX.md`. `missing-input`: the spec folder has no `INDEX.md`; stop, and name `/afkv2:to-prd`. On any other refusal, fix each named file or problem, and run `settle` again. Never report done before `settle` answers ok: its secret scan covers every file the run wrote.

7. **Close the run.** At the end of each run, also after a stop or a refusal:
   1. Run `end` when lavish shows a mockup.
   2. Stop only an app that step 2 of this run started. Run the `stop` command of the `live` block in the same shell, else stop the background command of step 2. Then probe the `address`. While it still answers and its host is `localhost`, `127.0.0.1`, `::1` or `0.0.0.0`, stop the process that listens on its port. Report an address that still answers.
   3. Delete the screenshots and the notes file.

8. **Report.** End with 1 line: `prototype: <state> — <1-line summary>`.

   | State | When |
   |-------|------|
   | `settled` | `settle` answered ok |
   | `no_ui` | no story adds or changes a screen, and the search finds no affected screen |
   | `prd_gap` | step 5 stopped the run |
   | `prd_change` | the developer changes a settled requirement, by "Bound to the PRD" |
   | `stopped` | the developer stopped the run before a settle |
   | `refused` | a refusal stopped the run; the line names its code |
   | `parked` | a hands-off subagent parked by "Hands-off" |

## Bound to the PRD

The PRD and the requirement ADRs in `requirement_adrs` bind the mockup. Read both before the draft, and draw each settled point as they state it: every choice they allow, such as a single or a multiple pick, and no choice they rule out. Check each note against both before you act on it:

The mockup owns the look, the layout, the text and the UX details of each screen; the PRD owns behaviour, rules, data, access and flows. Later skills read the mockup as a PRD input.

| The note | Action |
|----------|--------|
| changes only the look, the layout, a text or a UX detail | edit the mockup, also where the PRD words it otherwise; name that difference in the Decisions section. It needs no grill |
| fits the settled points | edit the mockup |
| contradicts a settled point | make no edit for it. Reply with the point, quote it and cite its id: the acceptance criterion or the ADR number. Add an impact assessment of the change, by the list below. The developer withdraws the note, or changes the requirement |
| asks what the requirements say | reply with the point and cite its id; draw it when the mockup does not show it |
| needs an answer that the PRD and the ADRs do not hold | a PRD gap: step 5 |

The impact assessment reads the PRD, the requirement ADRs and `log`, and the code where a point names it. It holds:

1. Whether the change makes sense, against the problem and the goal of the PRD.
2. Every acceptance criterion, ADR, worked example, validation and use case it touches or breaks, each by its id.
3. What else must change with it: other points, data, screens, and later documents that exist.
4. a recommendation: change, change with the other changes named, or keep the point. Mark each claim you did not verify as an inference.

The developer changes the requirement: write the note and the assessment to `<afkv2 data folder>/prototype/<ticket key>-requirement-change.md`, stop with `prd_change`, and name the file as the round 0 input of `/afkv2:grill-requirements`. The grill takes it as unverified input. The mockup keeps the settled point until the PRD changes.

In parallel mode, a grill of the same ticket is live: a note that contradicts a settled point, or needs an answer the PRD does not hold, goes to that grill by [core/PARALLEL.md](../../core/PARALLEL.md) "The prototype", with the impact assessment. The run does not stop. A point the grill settled binds the mockup like the PRD.

## Notes loop

Show the mockup in lavish only when the developer did not ask for chat only. Else, or when `show` refuses, take the notes in chat. lavish shows the entry screen; the developer clicks through to the others, all in the 1 file.

Each note names its element by the `selector`, the `tag` and the `text` that lavish pins on it; a note in chat names it in words. Give each note an edit of the mockup or a reply, never neither. Run `check` after each edit, and commit the mockup after each round of notes: the later steps read the commit. Repeat the loop until the developer settles a direction or stops.

### In lavish

1. Run `show`. `no-host`: lavish is missing, at another version or on an unsafe host. Its reason holds the `file://` path: go on by "In chat". `status` `user-ended`: the developer ended this session in the browser, and lavish does not open it again: run `end`, and go on by "In chat". `tab` `reused`: lavish opened no new tab, because a tab showed the mockup before. When the developer does not see the mockup, run `end`, then `show`.
2. Wait for the notes. On Claude, run `wait` with `--notes-file "<afkv2 data folder>/notes/<run>.json"` as a background command the harness tracks; its exit tells you the notes are in the notes file. On Codex, run `show` before you end each turn: the Stop hook waits only on the waiting record that `show` writes, and it clears the record after each wait. A later `show` reuses the open tab. Then end your turn, and the Stop hook hands back 1 line per note with its tag, selector and text.
3. In parallel mode, run `take-settled` first, and draw each settled point by [core/PARALLEL.md](../../core/PARALLEL.md). Read each note, check it by "Bound to the PRD", and give it an edit of the mockup or a reply.
4. Show the edited mockup: lavish reloads the saved file in the open session, so run no `show` for it. Write 1 Markdown line per note to a reply file, the edit made or the answer, and run `reply`.
5. Go to step 2.

| Answer of `wait` | Next action |
|------------------|-------------|
| `count` 0 and `ended` false | run `wait` again |
| `ended` true | first give each note of the notes file an edit of the mockup or a reply. `status` `browser_disconnected`: the developer closed the browser; ask in chat whether to run `show` again or to go on by "In chat". Any other `status`: the developer ended the session, and lavish does not open it again; go on by "In chat" |
| `no-session` | run `show`, then `wait` |
| `notes-unwritten` | the notes are in the `notes` field of the refusal: give each an edit of the mockup or a reply, and fix the notes file path that the reason names |
| `no-host` or `host-error` | go on by "In chat", with the `file://` path of the mockup |

On Codex, the Stop hook can end the wait with no note: the wait timed out, the developer closed the mockup, no session shows it, or lavish fell back. Its message goes to the developer, and your turn ends. At the next chat message of the developer, ask whether to show the mockup again or to go on by "In chat". To show it again, run `end`, then `show`: lavish then opens a new tab.

### In chat

Give the developer the `file://` path of the mockup: they open it in a browser and give their notes in chat. For each note, check it by "Bound to the PRD", then give it an edit of the mockup or a reply, and tell the developer to reload the mockup after each edit.

### Chat only

The developer says "chat only", at any time: run `end` when lavish shows a mockup, and take every later note of this run in chat, by "In chat". The run never shows the mockup in lavish again.
