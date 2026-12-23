# Screens

How to build, compare and review a screen. The mockup is the settled prototype of the feature: `PROTOTYPE.md` and the file it names, in the spec folder. With no mockup, only "Before you build" applies. Where this guide says park or `CALL`, a reviewer reports a finding, and the small lane asks the developer.

The target: the build works as the mockup does, and the 2 look 99% alike. A person who looks at both finds only the differences that the record names, each with its reason.

## Before you build

1. Look up the practices by [PRACTICES.md](PRACTICES.md), and read the design catalog of the frontend when `frontends` of `.afkv2/config.json` names one.
2. For each field and each control, find the component that the other screens of the frontend use for the same kind of input, and use it. Search the whole frontend for its component and form guides: one often sits in a folder that you do not change.
3. Copy the required mark, the validation, its moment and its message from a form of the same shape. Cite it as `path:line`.
4. Build each part with its look: its colours, sizes, spacing and icons. The look is no later step.

## Open both sides

- The mockup: open its file in the browser driver by its `file://` address. `PROTOTYPE.md` lacks a passage that your contract quotes: the files are old. Stop, and park.
- The build: build HEAD first, because a start command can serve an older build. Start the app by the `live` block of `.afkv2/config.json`: run `start` as a background command that the harness tracks, in `/bin/sh`, or in Git Bash on Windows, and wait until `address` answers. See 1 of your changes on the screen before you compare. An app that answered before your start and does not show your change belongs to another build: park, and name its process.
- Give both sides the same window size, zoom and role. Give the build the data of the mockup: as many things, in the same states, with texts of the same length. With other data you compare 2 different screens. Enter it through the app or its test data, never in the product code. Work in your own tab.
- Hide each note to the reviewer (`mockup-note`) by script before you measure and take pictures: it moves the parts around it. Skip the frame of the app around the screen when the feature does not change it.
- Keep the app running until the review ends, then stop it by the `stop` command of the block, else stop your background command. The gate tests any app that still answers.

## Make the same moves on both

Use the mockup first. List each move that a user can make there, then make it on the build. Make this pass by hand on both sides: a move is a `click`, a `drag` or a key press of the browser driver. The code of a side, an event that a script in the page sends, and a test script are no moves here: they hide the faults that only use shows, such as a handle that no user can see. Stay in 1 session with no reload, and look at the whole screen after each move: some faults show only after an earlier move.

| On | Moves |
|----|-------|
| a button, a link, a tab, a menu | click it, also inside each menu |
| a field | a valid value, a wrong one, none; leave the field; save after each |
| a list to pick from | pick 2, remove 1, search |
| a thing on a canvas | drag it, then add a new one; draw from it; pull the ends and the middle of a line; draw 2 lines between the same 2 boxes |
| a selected thing | Delete, Backspace, Escape; open another record while it is selected |
| the whole screen | leave with unsaved work by each way out; open a locked record; enter a long text |

Ask 2 questions for each move:

1. Does the same thing happen? A message that only 1 side shows is a difference.
2. Can a user see how to do it: a handle, a cursor, a hint?

## Make both look alike

Take a pair of each state that the moves reach: 1 picture of each side. States are the screen as it opens, each pane, tab, menu, list and dialog, a selected thing, a field in error, unsaved work and a locked record. Then, for each pair:

1. Measure the main elements on both sides with `getComputedStyle` and `getBoundingClientRect`: text size, weight, colours, border, padding, height, place. Fix each value that differs. The font family stays that of the app.
2. Open both pictures and look at them: a picture that you only saved shows you nothing. Go from the top to the bottom, part by part, and name what each side shows: layout, order, spacing, size, colour, icon, badge, text, state. Take a small part alone, by its `uid`.
3. Fix each difference, and take the pair again.

Repeat until a whole pass shows only the differences that the record names. Between 2 whole passes, take only the pairs that show what you fixed. The first pass is the one by hand, on the mockup and on the build. With many states, make each later pass 1 command: a script in scratch makes the moves with a real pointer and real keys, takes both pictures of each state, and prints each measure that differs. It runs on the end-to-end tool of the repository, or on a browser tool that this machine already has: install nothing. Open and look at each pair all the same.

## Close each difference

| Verdict | When |
|---------|------|
| `same` | a move: the same happens, and the build shows a user how to do it as the mockup does. A look: you opened both pictures, and see no difference |
| `fixed <commit>` | the build differed; you made the move or took the pair again, and now it does not |
| `overruled by <id>` | the PRD, the SDD, an ADR or a decision of the developer says the opposite: quote the words. So does a difference between the mockup and the app that the Fidelity section of `PROTOTYPE.md` names: the app is right there. A document that is silent overrules nothing. A decision of an agent overrules nothing |
| `limit of <component>: <what it cannot show>` | only in a row `look`: you tried, and a standard component cannot show it by its props, its slots, a new optional prop or a style of this screen that the repository allows |

Any other difference is not done. A fix sits outside your Scope: finish the pass, then send 1 `CALL` of kind `scope` that names each file. 2 of these documents disagree with each other, or no fix works: park.

- A subtask compares what the `Mockup:` line of its contract says that it builds. A difference in a part that a later subtask of the plan builds gets no row: write `Later: <part> · <subtask>` under the table. The look of a part that you build is never `Later:`.
- The PRD rules behaviour, rules, data, access and flows. The mockup rules the look, the layout, the text and the UX details, unless a line of the PRD, the SDD or an ADR names another.
- A standard component is where the look starts, and no excuse for another look: set its colours, sizes, spacing and icons to those of the mockup. Do not build your own control to come closer. A change in the component itself is a new optional prop, with the look of today as its default: no other screen changes.
- The mockup itself hides how to make a move, or does 2 things for 1 move: write `Fault: <what a user meets>` under the table. The developer reads it in the report of the run, and in the change as a bug found along the way: send no `CALL` for it.
- A report to the developer names each `overruled` and each `limit` in the words of a user. Never call a pair the same when you can see a difference.

## The record

`<plan>/review/<subtask>.mockup.md` holds 1 table, and each `Later:` and `Fault:` line under it. `done` of the run refuses a table that lacks a part.

```markdown
> Mockup: prototype/mockup.html · <the answer of `git rev-parse HEAD:<spec folder>/prototype/mockup.html`>

| Screen | Line or move | Mockup | Build | Verdict | State |
|--------|--------------|--------|-------|---------|-------|
| #/orders | PROTOTYPE "the row menu holds" | 3 entries | the same 3 entries | same | menu-open |
| #/orders | drag an order to another day | it moves | it moves | fixed 1a2b3c4 | order-moved |
| #/orders | add a 6th order to a day | refused | taken | overruled by AC-006: "at most 8 orders" | day-full |
| #/orders | look: an order | white, a green stripe on the left, a truck icon | grey, no stripe, no icon | fixed 5d6e7f8 | order-moved |
| #/orders | look: the open calendar | round days | square days | limit of DateField: its package draws the days | day-full |
| #/orders | look | 3 entries with icons, a red Delete last | the same | same | menu-open |

Later: the report of a day · 0009-day-report
Fault: Escape closes an order and drops its changes with no question
```

- The first line names the version of the mockup that you compared.
- The table has 1 row for each `PROTOTYPE` line that the contract cites, with the words of the citation, and 1 row for each move. A cited line on the look is a row `look: PROTOTYPE "<words>"`.
- Each state has its own rows on the look: 1 row `look: <part>` for each difference that you saw in its pair, or 1 row `look` with the verdict `same` that says what both pictures show.
- `State` names 2 pictures of that state, taken after the same moves on both sides: `<state>-mockup.png` and `<state>-build.png`, in the folder `<plan>/review/<subtask>.mockup/`. Rows can share a state.
- The small lane has no plan: write the record in scratch.

## When the browser driver cannot make a move

- A picture of a tab in the background can hang: bring the tab of a side to the front before you use it (`select_page` with `bringToFront`).
- The element list lacks the thing to drag: give it a `role` and an `aria-label` by script, take a new list, and drag it by its id. A thing that only a script can find has no visible handle: question 2 is no.
- `fill` with an empty text tells the page nothing: select the text and press Backspace.
- A message shows for a few seconds: take the screenshot right after the move.
