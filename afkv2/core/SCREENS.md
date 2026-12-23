# Screens

How to build, compare and review a screen. The mockup is the settled prototype of the feature: `PROTOTYPE.md` and the file it names, in the spec folder. With no mockup, only "Before you build" applies. Where this guide says park or `CALL`, a reviewer reports a finding, and the small lane asks the developer.

## Before you build

1. Look up the practices by [PRACTICES.md](PRACTICES.md), and read the design catalog of the frontend when `frontends` of `.afkv2/config.json` names one.
2. For each field and each control, find the component that the other screens of the frontend use for the same kind of input, and use it. Search the whole frontend for its component and form guides: one often sits in a folder that you do not change.
3. Copy the required mark, the validation, its moment and its message from a form of the same shape. Cite it as `path:line`.

## Open both sides

- The mockup: open its file in the browser driver by its `file://` address. `PROTOTYPE.md` lacks a passage that your contract quotes: the files are old. Stop, and park.
- The build: build HEAD first, because a start command can serve an older build. Start the app by the `live` block of `.afkv2/config.json`: run `start` as a background command that the harness tracks, in `/bin/sh`, or in Git Bash on Windows, and wait until `address` answers. See 1 of your changes on the screen before you compare. An app that answered before your start and does not show your change belongs to another build: park, and name its process.
- Give both sides the same window size, role and kind of record. Work in your own tab.
- Keep the app running until the review ends, then stop it by the `stop` command of the block, else stop your background command. The gate tests any app that still answers.

## Make the same moves on both

Use the mockup first. List each move that a user can make there, then make it on the build. A move is a `click`, a `drag` or a key press of the browser driver. The code of a side, or an event that a script sends, is not a move: it hides the faults that only use shows. Stay in 1 session with no reload, and look at the whole screen after each move: some faults show only after an earlier move.

| On | Moves |
|----|-------|
| a button, a link, a tab, a menu | click it, also inside each menu |
| a field | a valid value, a wrong one, none; leave the field; save after each |
| a list to pick from | pick 2, remove 1, search |
| a thing on a canvas | drag it, then add a new one; draw from it; pull the ends and the middle of a line; draw 2 lines between the same 2 boxes |
| a selected thing | Delete, Backspace, Escape; open another record while it is selected |
| the whole screen | leave with unsaved work by each way out; open a locked record; enter a long text |

Ask 3 questions for each move:

1. Does the same thing happen?
2. Does it look the same: the parts, their place, their text, their state?
3. Can a user see how to do it: a handle, a cursor, a hint?

## Close each difference

| Verdict | When |
|---------|------|
| `same` | 3 times yes |
| `fixed <commit>` | the build differed, and now it does not |
| `overruled by <id>` | the PRD, the SDD, an ADR or a decision of the developer says the opposite: quote the words. A document that is silent overrules nothing. A decision of an agent overrules nothing |

Any other difference is not done. The fix sits outside your Scope: `CALL` of kind `scope`. 2 documents disagree, or no fix works: park.

- A subtask compares what the `Mockup:` line of its contract says that it builds. A difference in a part that a later subtask of the plan builds gets no row: write `Later: <part> · <subtask>` under the table.
- The PRD rules behaviour, rules, data, access and flows. The mockup rules the look, the layout, the text and the UX details.
- A standard component keeps its own look, such as its padding and its border. The mockup rules which parts exist, their place, their text and their states.
- The mockup itself hides how to make a move, or does 2 things for 1 move: write `Fault: <what a user meets>` under the table. The developer reads it in the report of the run, and in the change as a bug found along the way.

## The record

`<plan>/review/<subtask>.mockup.md` holds 1 table, and each `Later:` and `Fault:` line under it. `done` of the run refuses a table that lacks a part.

```markdown
> Mockup: prototype/mockup.html · <the answer of `git rev-parse HEAD:<spec folder>/prototype/mockup.html`>

| Screen | Line or move | Mockup | Build | Verdict | State |
|--------|--------------|--------|-------|---------|-------|
| #/orders | PROTOTYPE "the row menu holds" | 3 entries | the same 3 entries | same | menu-open |
| #/orders | drag an order to another day | it moves | it moves | fixed 1a2b3c4 | order-moved |
| #/orders | add a 6th order to a day | refused | taken | overruled by AC-006: "at most 8 orders" | day-full |

Later: the report of a day · 0009-day-report
Fault: Escape closes an order and drops its changes with no question
```

- The first line names the version of the mockup that you compared.
- The table has 1 row for each `PROTOTYPE` line that the contract cites, with the words of the citation, and 1 row for each move.
- `State` names 2 pictures of that state, taken after the same moves on both sides: `<state>-mockup.png` and `<state>-build.png`, in the folder `<plan>/review/<subtask>.mockup/`. Rows can share a state.
- The small lane has no plan: write the record in scratch.

## When the browser driver cannot make a move

- A picture of a tab in the background can hang: bring the tab of a side to the front before you use it (`select_page` with `bringToFront`).
- The element list lacks the thing to drag: give it a `role` and an `aria-label` by script, take a new list, and drag it by its id. A thing that only a script can find has no visible handle: question 3 is no.
- `fill` with an empty text tells the page nothing: select the text and press Backspace.
- A message shows for a few seconds: take the screenshot right after the move.
