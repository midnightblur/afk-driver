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
