# afkv2: the away-from-keyboard workflow

A plugin for Claude Code and Codex CLI that takes a ticket to a merged change. Humans settle
the edges: the requirements, the design, the verification plan and the final review. Agents
build the middle hands-off, one subtask at a time, into one Draft change.

**Credit.** Built on the ideas of [Matt Pocock's skills](https://github.com/mattpocock/skills).

> **v1 is retired.** AFK 1.x (the `afk` plugin, last release 1.16.1) lives on the branch
> [`v1`](https://github.com/midnightblur/afk-driver/tree/v1) and the tag `v1.16.1`. It gets no
> more changes.

## Install

Windows only. Install the plugin, then run `/afkv2:setup` once in each harness and restart it.

Claude Code:

```text
/plugin marketplace add midnightblur/afk-driver
/plugin install afkv2@afk-toolkit
```

Codex CLI:

```sh
codex plugin marketplace add midnightblur/afk-driver
codex plugin add afkv2@afk-toolkit
```

To pin a release, give the marketplace the tag as its ref, for example `v2.0.0`.

## The chain

```mermaid
flowchart LR
  T[Ticket] --> G[grill-requirements]
  G --> P[to-prd]
  P --> UI{adds a screen?}
  UI -- yes --> PR[prototype] --> S
  UI -- no --> S[propose-solution]
  S --> V[propose-verification]
  V --> ST[to-subtasks]
  ST --> A[autopilot]
  A --> C[Draft change]
  C --> H[human review and merge]
  H --> GC[gc]
```

A bug fix or a small enhancement takes the small lane instead: `/afkv2:small-change`.

## Skills

| Skill | Use |
|---|---|
| `/afkv2:setup` | Install for Claude and Codex, prove the session-start hook, take over from v1 |
| `/afkv2:grill-requirements` | Grill a ticket into settled requirements |
| `/afkv2:to-prd` | Write `PRD.md` and requirement ADRs, publish the ticket description |
| `/afkv2:prototype` | One clickable HTML mockup when the PRD adds or changes a screen |
| `/afkv2:propose-solution` | Design: `SDD.md` and design ADRs |
| `/afkv2:propose-verification` | Verification plan: `VERIFICATION.md` |
| `/afkv2:to-subtasks` | Cut the PRD and SDD into a plan of cited subtask contracts |
| `/afkv2:autopilot` | Build an approved plan hands-off into one Draft change |
| `/afkv2:execute` | Run one subtask end to end (started by autopilot) |
| `/afkv2:code-review` | Review one subtask in at most 3 rounds |
| `/afkv2:create-change-request` | Open and update the Draft change, watch CI, mark it Ready |
| `/afkv2:small-change` | The small lane: a bug fix or a small enhancement |
| `/afkv2:gc` | Clean up worktrees and branches after the change merged |
| `/afkv2:design-system` | Build the design catalog of a frontend |
| `/afkv2:summarize-meetings` | Turn a meeting into ticket comments and description edits |
| `/afkv2:review-qa-tests` | Review a QA test-case sheet against the requirements |
| `/afkv2:sred` | SR&ED technical investigation documents |
| `/afkv2:explain` | A plain-terms explanation by a subagent |
| `/afkv2:use-lavish`, `/afkv2:visualize` | Write a page for the human and answer their notes |
| `/afkv2:dogfood`, `/afkv2:herdr-playbook` | Run a second agent in a herdr pane |

Each skill's own `SKILL.md` under `afkv2/skills/` is the reference.

## Repository layout

- `afkv2/`: the plugin. Developer guide: [`afkv2/AGENTS.md`](afkv2/AGENTS.md). Vocabulary:
  [`afkv2/GLOSSARY.md`](afkv2/GLOSSARY.md).
- `docs/afk/`: the spec folders of afkv2 features. The afkv2 spec itself is `docs/afk/afkv2/`.
- `.claude-plugin/marketplace.json`, `.agents/plugins/marketplace.json`: the marketplaces of
  the two harnesses.

## Release

A merge to `main` that changes the version in the 3 manifests and adds its
[`CHANGELOG.md`](CHANGELOG.md) section is a release. CI tags `v<version>` and publishes the
release page.

## License

[MIT](LICENSE)

Throwaway line for a live check of the forge port.
