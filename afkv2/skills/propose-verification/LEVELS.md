# Test levels

The `level` of a plan row. The plan holds the levels from `integration` up. Tier low runs per subtask; tier high runs once for the whole chain, at the end gate.

Out of the plan:

- `unit`: test-first work in each subtask writes the unit tests. Plan a `unit` row only for a critical algorithm ([VERIFICATION-FORMAT.md](VERIFICATION-FORMAT.md) "Critical algorithms"), for its reference cases and its generated inputs.
- `static`: the build gate of each subtask runs the compile and lint checks. Never plan a `static` row.

A plan written before this rule retires each live `unit` and `static` row in place with `retired: <why>`; a unit row that a critical algorithm names stays live.

| Level | Tier | Proves | Good when | A smell |
|-------|------|--------|-----------|---------|
| `unit` | low | only for a critical algorithm: its reference cases and its invariants on generated inputs | public interface only; asserts an invariant or a known answer | an expected value copied from the code |
| `integration` | low | the code and a real boundary agree: database, file, queue | the engine of the production type; reads the effect back; owns its data | the database is a double; fails when run alone |
| `contract` | low | 2 services agree on their messages, with no shared environment | the real client makes the call; only the fields the consumer reads | raw HTTP in place of the client; never verified by the provider |
| `api` | high | the wired app, with real configuration, routing and authentication, answers as specified | status, body and effect; error and permission paths; polls, never sleeps | a status-only assert; fixed sleeps |
| `ui-e2e` | high | a user journey through the real screen and backend | asserts what the user sees; role or label locators; waiting assertions | sleeps; structural selectors; a screenshot nobody asserts |
| `acceptance` | high | the feature does what was meant, in business words (UAT) | follows people from their first step to 1 end; real sign-in, normal rights, real jobs; each outcome bound to its own evidence | an item halfway in `given`; a sign-in token that the test makes; a click script as the spec; a vague outcome |

**Highest-value level**: the lowest plan level where the outcome of a behavior exists with fidelity. Each behavior has 1 authoritative row there. A few rows above cover wiring, configuration, the browser or a journey. An `acceptance` row that takes an affected aspect from start to end ([DRAFT.md](DRAFT.md) "What the change affects") repeats no cheaper row: only it shows that the parts work together for their user.
