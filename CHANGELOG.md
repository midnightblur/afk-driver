# Changelog

All notable changes to afkv2 are recorded here, newest first, in
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) form with
[SemVer](https://semver.org/) versions.

A release is a merge to `main` that changes the version in
`.claude-plugin/marketplace.json`, `afkv2/.claude-plugin/plugin.json` and
`afkv2/.codex-plugin/plugin.json`, with a section here for that version.
`.github/workflows/release.yml` then tags `v<version>` and publishes the
release page.

The 1.x history of the retired `afk` plugin is in `CHANGELOG.md` on the branch `v1`.

## [2.4.0] - 2026-12-24

### Changed

- `/afkv2:propose-verification`: a plan starts from what the change affects in the existing
  product, such as a flow of work, a background job or a report. It states what to expect of
  each, and proves each one in use: from a new item to each end, with a real sign-in and the
  real jobs. The page shows the list before the criteria. To add it to an older plan, run the
  skill again.
- The judge of the end gate fails an acceptance test that prepares more than its row says, or
  that signs in another way than its row says.
- `/afkv2:prototype`: a mockup also covers each existing screen that the feature affects,
  also one that no story names. Each is drawn whole from its current state, with the change
  on top and marked. A bar in the mockup links each new and changed screen.
- `/afkv2:prototype` stops with `no_ui` only when it also finds no affected screen.

## [2.3.0] - 2026-12-24

### Added

- The screen guide `core/SCREENS.md`. An agent that builds a screen from a mockup uses the
  mockup and the real build side by side in a browser: the same moves on both, pictures of
  each state, then fixes until they work and look alike. Each difference that stays has a
  named reason in a record.
- `/afkv2:autopilot`: a screen subtask is done only with a complete record of the comparison
  with the mockup of the last commit. An unfinished screen subtask of a running plan needs it
  too. The report names each difference that stays.
- `/afkv2:code-review`: a reviewer repeats the comparison for each subtask with a mockup.

### Changed

- `/afkv2:propose-verification` and `/afkv2:to-subtasks` use the mockup, and give each of its
  moves to a test row and to a subtask. The subtask that builds a part gives it its look.
- Agents look up the standard components, required marks and validation of the repository
  before they build a screen.
- `/afkv2:prototype`: a mockup settles only when it is committed. A run does not start on a
  plan that quotes an outdated mockup.
- `/afkv2:create-change-request`: a screen compared with a mockup gets a proof line with
  pictures of its final build.
- `/afkv2:dogfood`: a session starts from `main` with no question, unless the ask names
  another branch.

### Fixed

- The plan check and the verification plan find a proven live build when git ignores
  `.afkv2/config.json`.

## [2.2.0] - 2026-12-23

### Added

- The Ready rule: a repository can commit `.afkv2/ready.json` on its default branch, with the
  CI jobs that must succeed on the head commit before an agent marks a change Ready. The rule
  of the repository that takes the change counts, also when `origin` is a fork. A broken or
  unreadable rule refuses. With no rule file, no job is required.
- `/afkv2:create-change-request`: the ship steps propose each required job, start it after the
  developer's yes, and stop after 3 failed runs. On GitHub the agent starts no job and gives
  its link.
- The forge port: the commands `job-view`, `job-start` and `change-draft`.

### Changed

- Core behaviors: before a push to a Ready change, the agent sets it back to Draft, then runs
  the ship steps again. About 20 other lines are shorter.

### Fixed

- The ticket reader took each GitHub issue for a Jira ticket, so the skills saw no title, text
  or comments.

## [2.1.0] - 2026-12-22

### Added

- Core behaviors: a rule for code comments. A comment says only what the code does not show,
  stays briefer than the code, and cites no ticket, requirement, design or plan. It tells no
  history and gives no instruction to an agent. The rule covers the comments an agent writes,
  in tests too; it leaves older comments as they are.
- `/afkv2:execute`: before the test report, the executor reads the comment lines that its
  diff adds and corrects each one that breaks the rule.

## [2.0.1] - 2026-12-21

### Fixed

- `/afkv2:explain`: its description now names the skill, what it does and when to use it.

## [2.0.0] - 2026-12-21

First stable release of afkv2, the rewrite of AFK. It replaces the `afk` 1.x plugin.

### Added

- The afkv2 plugin for Claude Code and Codex CLI, with the core behaviors loaded by a
  session-start hook.
- The medium lane: `grill-requirements`, `to-prd`, `prototype`, `propose-solution`,
  `propose-verification`, `to-subtasks`, `autopilot`, `execute`, `code-review`,
  `create-change-request` and `gc`.
- The small lane: `small-change`.
- Utility skills: `setup`, `design-system`, `summarize-meetings`, `review-qa-tests`, `sred`,
  `explain`, `use-lavish`, `visualize`, `dogfood` and `herdr-playbook`.
- The page engine for human rounds, and the tracker (Jira, GitHub issues) and forge (GitHub,
  GitLab) ports.

### Removed

- The `afk` 1.x plugin, its hooks, adapters, MCP server and Python runtime. They remain on the
  branch `v1` and the tag `v1.16.1`.
- The `afk` entries of both marketplaces.

### Changed

- Releases tag `v<version>` from the afkv2 manifests. Beta tags `afkv2-2.0.0-beta.N` stay as
  they are.
