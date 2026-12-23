# 0001-planner-screen

## Goal
A planner sees and changes the stops of a route on 1 screen.

## Complexity
standard

## Design refs
- SDD: SDD.md#§8 — the screens
- Mockup: prototype/mockup.html#/planner/1 — the whole screen

## Scope
- app/**
- tests/**

## Seams
(none)

## Acceptance
- [ ] The planner shows the stops of the route and the lines between them (PRD §AC-001)
- [ ] A line drawn from 1 stop to another is on the route (PRD §AC-002)
- [ ] Save keeps the name, the carriers, the stops and the lines (PRD §AC-003)
- [ ] + Stop adds a stop, up to 8 stops (PRD §AC-006)

## Produces
- app/screens/planner.js#export function planner( — the screen of the route `#/planner/<route id>`

## Consumes
(none)

## Verification
| Tier | Check (command or method) | Proves |
|------|---------------------------|--------|
| static | `node --check app/screens/planner.js` | the screen parses |
| unit | `node --test tests/data.test.mjs` | the data of a route holds together |

## Context excerpts
> (PRD §AC-001) The planner of a route -> shows its stops and the lines between them.
> (PRD §AC-002) A planner draws a line from 1 stop to another -> the route holds the line.
> (PRD §AC-003) Save -> keeps the name, the carriers, the stops and the lines of the route.
> (PRD §AC-004) A route -> has a name, and is driven by 1 or more carriers.
> (PRD §AC-006) A planner adds a stop -> the route holds it. A route holds at most 8 stops.
> (SDD §8) `app/screens/planner.js`
> (PROTOTYPE "The canvas sits left of the form") The canvas sits left of the form. The bar above them holds the link Routes, the title, + Stop and Save.
> (PROTOTYPE "a change that is not saved") While the route has a change that is not saved, the bar shows "Unsaved changes" left of Save.
> (PROTOTYPE "A line under the bar") A line under the bar tells what the last click did, such as Saved.

## Parent PRD
specs/DEMO-1/PRD.md

## Parent SDD
specs/DEMO-1/SDD.md

## Blocked by
(none)

## Conflict procedure
Record it or stop.
