# Grill log — 232

## Requirements grill

- Ledger: mark-ready checks the pipeline status and reads no single job → verified (afkv2/skills/create-change-request/scripts/ci_watch.py:414)
- Ledger: a GitLab pipeline reads success while an allow_failure job failed or never ran → verified (GitLab jobs API of the first repository, read 2026-12-21)
- Ledger: commits after the gate head outside the spec folder already refuse Ready → verified (afkv2/scripts/gate_record.py:274)
- Ledger: no forge verb sets a change back to Draft, reads 1 job or starts 1 job → verified (afkv2/ports/forge/forge_cli.py:18)
- Spinoff: read_ticket.py reads every GitHub issue as empty → a grill on a GitHub issue starts with no title and no description; _is_jira matches description_hash, which the GitHub port also answers; a bug of another part
- Policy: change the Ready rule → permitted people who can merge to the default branch; denied an agent on its feature branch; scope unscoped; validation a broken or unreadable file keeps the change Draft
- Policy: start a required job → permitted the agent after the developer's yes, and with no new yes after the job failed and the agent pushed a fix; denied the agent with no yes, and a login with no right to run CI jobs; scope the change of the agent; validation every other ship check passed
- Policy: mark Ready without the required job → permitted the developer by hand in the forge; denied every agent; scope unscoped; validation none
- Policy: set a Ready change back to Draft → permitted the agent before its own push; denied an agent on another person's change with no yes; scope the change the agent pushes to; validation the change is open
- Staples: none
- Integrations: CI of a repository with a rule → its job name stays as the rule names it; more runs of an optional job, no change to its CI files; a renamed job keeps the change Draft with the name in the report
- Examples: ex-1 frequent: full-build succeeds on commit a1, then Ready; ex-2 edge: a fix after Ready sets Draft, and full-build runs again on a2; ex-3 risky: the target branch is broken, the change stays Draft until the fix is merged in
- Term: Ready rule → verified (afkv2/GLOSSARY.md)
- Term: Required job → verified (afkv2/GLOSSARY.md)
- Term: Ready process → verified (afkv2/GLOSSARY.md)
- Devil: pass ran by claude/claude-fable-5-2; codex/gpt-5.6-terra gave no answer (usage limit); 20 findings: the start rule on card q-start2, the handover on q-hand, the rule repair on q-broken, the moved target on q-moved, the others answered or accepted on q-devil; all accepted R2
- Session: s-20261222-154547 · page document pages/grill-s-20261222-154547.json
- Settled: This is the point we left open. My recommendation is a judgment. · settled by mark a R1 · card q-what
- Settled: You said that the full build protects the main and release branches. A change can also merge into a shared feature branch, where a 60 minute build protects neither. · settled by mark b R1 · card q-target
- Carried: The agent asks you nothing before it starts the job: the rule is the permission. It starts it last, so a red check never costs a build. It joins a job that already runs. After a runner failure it starts the job 1 more time; after a second one it reports to you. Is that right? · card q-start
  owner note on q-start (N-1-q-start-1): "no. this process is expensive and should only be executed when the change is ready. agent can propose to human when it thinks so. human confirms\n\nexception is when the full build failed, agents made fixes to it, then agents can auto run the step again"
- Settled: It holds in every repository and for every push, a 1-line fix too. The cost: such a fix repeats the ship checks, your mark on the proof comment, and the named job. · settled by mark accept R1 · card q-back
- Settled: q-fail · settled by mark accept R1 · card q-fail
- Settled: GitHub has no manual job inside a pipeline, as GitLab has. So on GitHub the first version checks that the named check succeeded, and reports when it did not run. Starting it is separate later work. · settled by mark accept R1 · card q-github
- Settled: q-terms · settled by mark accept R1 · card q-terms
- Settled: q-policy · settled by mark accept R1 · card q-policy
- Settled: Accept puts the question on the list for you to ask. I send nothing. The afkv2 work does not wait for the answer. · settled by mark accept R1 · card q-others
- Settled: I ask for the yes on the same page as your mark on the proof comment, so it is 1 stop for you. A fix can change that comment; then you mark it again before Ready, while the job already runs. The limit of 3 is my judgment, the same limit as the end gate has today. · settled by mark accept R2 · card q-start2
- Settled: This holds for a login with no right to run CI jobs, and for GitHub. The agent gives you the link of the job, waits for its result, and goes on by itself. Without this, such a change could never go Ready. · settled by mark accept R2 · card q-hand
- Settled: afkv2 reads the rule from the default branch. So a change that repairs a broken rule file, or renames the job in CI, still meets the old rule and stays Draft. The agent says so, and you mark that 1 change Ready by hand. I propose no automatic exception, because an agent could use it to get around the rule. · settled by mark accept R2 · card q-broken
- Settled: A build that succeeded on the head commit stays valid when the target branch moves on. 2 changes that each pass can still break the target together. I propose to accept this: to run the build again on each move of a busy branch would never end. · settled by mark accept R2 · card q-moved
- Settled: The work in afkv2 helps any repository, so it does not depend on their answer. Accept closes the question here with an assumed yes. You still ask them before the rule file goes into the first repository; if they say no, only that file stays out. · settled by mark accept R2 · card q-assume
- Settled: q-devil · settled by mark accept R2 · card q-devil
- Settled: exit gate passed 2026-12-22 · session s-20261222-154547
- Last pass: R2 · session s-20261222-154547

## Solution design

- Premise: 4 skill texts tell an agent to push and none reads the Draft flag → verified (afkv2/skills/execute/SKILL.md:24, code-review/SKILL.md:30, autopilot/SKILL.md:42, create-change-request/SKILL.md step 1)
- Premise: mark-ready is the only caller of the forge verb change-ready → verified (afkv2/skills/create-change-request/scripts/ci_watch.py:636)
- Premise: a manual GitLab pipeline reads running, so a required job that blocks its pipeline never lets CI go green → verified (afkv2/ports/forge/CONTRACT.md, status words; gitlab.py _CI_WORDS)
- Premise: a green GitLab pipeline can hold optional jobs in state manual → verified (8 successful pipelines of the first repository, read 2026-12-22)
- Premise: GitLab repeats a job by jobs/:id/retry when it succeeded, failed or was canceled → verified (GitLab source app/models/ci/processable.rb, retryable?, read 2026-12-22)
- Premise: both forge tools set a change to Draft: glab mr update --draft, gh pr ready --undo, the second only when the GitHub plan supports it → verified (help text of glab 1.89.0 and gh 2.103.3)
- Premise: a job of a workflow started by hand on GitHub is in the check runs of its head commit → verified (cli/cli run 51133913365, job 157915161153, by commits/:sha/check-runs, read 2026-12-22)
- Premise: GitLab starts a job in state manual by POST projects/:id/jobs/:job_id/play → verified (GitLab doc/api/jobs.md, section Run a job, read 2026-12-22)
- Note: N-1-m-aspects-1 · R1 · on m-aspects: "this is getting way more complex than I anticipated. I imagined it is a few instructions for agents to follow\n\nare we over engineering? or I am missing something"
- Settled: design gate passed 2026-12-22 · session s-20261222-162533
- Last pass: R3 · session s-20261222-162533

## Verification plan

- Settled: verification written 2026-12-22 · session s-20261222-200954
