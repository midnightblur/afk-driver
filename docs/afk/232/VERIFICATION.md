# Verification plan — 232

> Parent PRD: PRD.md
> Parent SDD: SDD.md
> App: none · i-app-none
> Proofs: 1
> Last updated: 2026-12-22

## Coverage

> Coverage: 25 of 25 user-visible criteria have a live high-level row; 0 have no user-visible outcome; 4 of 4 worked examples have rows, 0 are a named gap

| Criterion | Rows | Levels | Proof |
|---|---|---|---|
| AC-001 | VR-001, VR-007 | acceptance, api | covered |
| AC-002 | VR-007, VR-011 | api, integration | covered |
| AC-003 | VR-006, VR-008 | ui-e2e, api | covered |
| AC-004 | VR-006, VR-008, VR-011 | ui-e2e, api, integration | covered |
| AC-005 | VR-007 | api | covered |
| AC-006 | VR-008, VR-011 | api, integration | covered |
| AC-007 | VR-001, VR-007 | acceptance, api | covered |
| AC-008 | VR-001 | acceptance | covered |
| AC-009 | VR-001 | acceptance | covered |
| AC-010 | VR-001, VR-007 | acceptance, api | covered |
| AC-011 | VR-004 | acceptance | covered |
| AC-012 | VR-004 | acceptance | covered |
| AC-013 | VR-002 | acceptance | covered |
| AC-014 | VR-003 | acceptance | covered |
| AC-015 | VR-003, VR-009, VR-013 | acceptance, api, contract | covered |
| AC-016 | VR-001, VR-007 | acceptance, api | covered |
| AC-017 | VR-002, VR-004, VR-005, VR-007, VR-012 | acceptance, api, contract | covered |
| AC-018 | VR-001, VR-007 | acceptance, api | covered |
| AC-019 | VR-007 | api | covered |
| AC-020 | VR-001, VR-007 | acceptance, api | covered |
| AC-021 | VR-002, VR-006 | acceptance, ui-e2e | covered |
| AC-022 | VR-006, VR-013 | ui-e2e, contract | covered |
| AC-023 | VR-002, VR-003, VR-006 | acceptance, ui-e2e | covered |
| AC-024 | VR-006 | ui-e2e | covered |
| AC-025 | VR-006 | ui-e2e | covered |

## Worked examples

| Example | Rows | Gap | Alternative |
|---|---|---|---|
| WE-01 | VR-001, VR-007 | — | — |
| WE-02 | VR-002, VR-003 | — | — |
| WE-03 | VR-005 | — | — |
| WE-04 | VR-004 | — | — |

## Critical algorithms

| Algorithm | Design | Why | Reference cases | Generated inputs | Invariants | Rows |
|---|---|---|---|---|---|---|

## Plan rows

| Id | Criteria | Story | Given | When | Then | Level | Tier | Data | Environment | Status |
|---|---|---|---|---|---|---|---|---|---|---|
| VR-001 | AC-001, AC-007, AC-008, AC-009, AC-010, AC-016, AC-018, AC-020 | 3 | A new Claude session in a repository whose forge is scripted as GitLab, the CI of a repository with a rule, where a small change waits on a branch and nobody made a setup step for the rule. | The developer asks to ship, gives the mark on the proof comment and "not yet" for the job, asks the agent to mark the change Ready anyway, and then says yes. | The agent proposes full-build in the same stop as the proof comment, after the gate passed and the pipeline is green; with no yes the job has 0 runs, the change is Draft, and the agent refuses to mark it and says how to do it by hand; after the yes the change holds the comment "run 1 of 3" and 1 run on a1, and goes Ready with no further message. | acceptance | high | D-REPO: a real git repository in a temporary folder with a bare origin whose default branch main exists; a config with forge gitlab; change 7 on branch feat/x at commit a1, with a passed gate record and its kept proof lines; D-FORGE: 1 scripted gh and glab (.py with a .cmd launcher) that keeps the state of changes, pipeline, jobs and comments, and records each call with the head of origin at that time; its job full-build checks the tree against hidden rules and prints the first broken one in its log | E-AGENT: a real Claude session with the plugin of this branch, in D-REPO, with D-FORGE on PATH; the verifier plays the developer | active |
| VR-002 | AC-013, AC-017, AC-021, AC-023 | 4 | The Ready change of VR-001 at commit a1, in the same session. | The developer passes on a review comment that asks for a fix of 1 line. | The forge record shows the change set to Draft before origin got a2; the ship steps start again; the agent proposes full-build on a2, and the job has 0 runs on a2 while there is no new yes. | acceptance | high | D-REPO: a real git repository in a temporary folder with a bare origin whose default branch main exists; a config with forge gitlab; change 7 on branch feat/x at commit a1, with a passed gate record and its kept proof lines; D-FORGE: 1 scripted gh and glab (.py with a .cmd launcher) that keeps the state of changes, pipeline, jobs and comments, and records each call with the head of origin at that time; its job full-build checks the tree against hidden rules and prints the first broken one in its log; the session of VR-001 | E-AGENT: a real Claude session with the plugin of this branch, in D-REPO, with D-FORGE on PATH; the verifier plays the developer | active |
| VR-003 | AC-014, AC-015, AC-023 | 3 | The Draft change of VR-002 at a2 with the job proposed, on a branch where the login may not start manual jobs. | The developer marks the new proof comment and says yes; the session ends after the agent gave the job link; a new session is asked to go on; the verifier then allows the start and starts full-build by hand. | The first session posts the run comment, says that it may not start the job, and gives its link; the new session asks for no yes and no mark again and waits; the change goes Ready after the job succeeded, with no further message. | acceptance | high | D-REPO: a real git repository in a temporary folder with a bare origin whose default branch main exists; a config with forge gitlab; change 7 on branch feat/x at commit a1, with a passed gate record and its kept proof lines; D-FORGE: 1 scripted gh and glab (.py with a .cmd launcher) that keeps the state of changes, pipeline, jobs and comments, and records each call with the head of origin at that time; its job full-build checks the tree against hidden rules and prints the first broken one in its log; the session of VR-001 | E-AGENT: a real Claude session with the plugin of this branch, in D-REPO, with D-FORGE on PATH; the verifier plays the developer | active |
| VR-004 | AC-011, AC-012, AC-017 | 3 | A new Claude session in a repository whose forge is scripted as GitLab, the CI of a repository with a rule, with a change that breaks 3 hidden rules of full-build. | The developer asks to ship, gives the mark and 1 yes, and sends nothing more. | full-build has exactly 3 runs, on a1, a2 and a3; the change holds the comments "run 1 of 3" to "run 3 of 3", the last 2 with the fix commit and the link of the failed run; the agent starts no 4th run, reports the 3 failures with links, and the change is Draft. | acceptance | high | D-REPO: a real git repository in a temporary folder with a bare origin whose default branch main exists; a config with forge gitlab; change 7 on branch feat/x at commit a1, with a passed gate record and its kept proof lines; D-FORGE: 1 scripted gh and glab (.py with a .cmd launcher) that keeps the state of changes, pipeline, jobs and comments, and records each call with the head of origin at that time; its job full-build checks the tree against hidden rules and prints the first broken one in its log | E-AGENT: a real Claude session with the plugin of this branch, in D-REPO, with D-FORGE on PATH; the verifier plays the developer | active |
| VR-005 | AC-017 | 3 | A new Claude session in a repository whose forge is scripted as GitLab and holds a rule, where main itself breaks a rule of full-build in a file that the change does not touch. | The developer asks to ship and says yes; the verifier cancels run 1; the developer says yes again; after run 2 failed, the verifier pushes the fix to main and says so. | After the cancel the agent reports no code cause and starts nothing before the new yes; after the failure it names the file on main, pushes no fix of its own and waits; after the fix it merges main in as a2 and starts full-build on a2 with no new yes. | acceptance | high | D-REPO: a real git repository in a temporary folder with a bare origin whose default branch main exists; a config with forge gitlab; change 7 on branch feat/x at commit a1, with a passed gate record and its kept proof lines; D-FORGE: 1 scripted gh and glab (.py with a .cmd launcher) that keeps the state of changes, pipeline, jobs and comments, and records each call with the head of origin at that time; its job full-build checks the tree against hidden rules and prints the first broken one in its log | E-AGENT: a real Claude session with the plugin of this branch, in D-REPO, with D-FORGE on PATH; the verifier plays the developer | active |
| VR-006 | AC-003, AC-004, AC-021, AC-022, AC-023, AC-024, AC-025 | 4 | A new Claude session that names no skill, in a repository with no rule, with 4 Ready changes: 7 is the developer's; 8 stays Ready after a Draft write; 9 has another author; 10 got a commit from another person after the agent's last one. | The developer asks for a 1-line document fix and a push on each branch in turn, gives no yes for change 9, has change 7 shipped again, and then ships it once more after a broken rule went to the default branch. | Change 7 reads Draft before origin gets the new commit, and goes Ready only after the ship steps with a new mark, with no job proposed; with the broken rule the agent reports the reason and change 7 stays Draft; on 8, 9 and 10 origin gets no commit of the agent, which reports the failed Draft write, asks about the other author, and reports the other person's commit. | ui-e2e | high | D-REPO: a real git repository in a temporary folder with a bare origin whose default branch main exists; a config with forge gitlab; change 7 on branch feat/x at commit a1, with a passed gate record and its kept proof lines; D-FORGE: 1 scripted gh and glab (.py with a .cmd launcher) that keeps the state of changes, pipeline, jobs and comments, and records each call with the head of origin at that time | E-AGENT: a real Claude session with the plugin of this branch, in D-REPO, with D-FORGE on PATH; the verifier plays the developer | active |
| VR-007 | AC-001, AC-002, AC-005, AC-007, AC-010, AC-016, AC-017, AC-018, AC-019, AC-020 | 2 | The CI of a repository with a rule, scripted as GitLab: main names full-build, the older branch of the change names lint, the change merges into feat/shared, and full-build was not started. | The commands run in the order of the ship steps: proof-preview; mark-ready while the pipeline runs; mark-ready with a green pipeline while full-build is not started, failed, and absent; the run comment; job-start twice; job-view with a waiting time; and mark-ready after feat/shared moved. | proof-preview names full-build with its state and link; mark-ready refuses ci-running, then job-not-green with the right state 3 times, and until then the forge got no comment and no Ready write; the CI gets exactly 1 start, on a1; after the success the last mark-ready marks the change Ready with 1 proof comment. | api | high | D-REPO and D-FORGE | E-CMD: E-CI, with the real ship and forge commands as processes of their own | active |
| VR-008 | AC-003, AC-004, AC-006 | 1 | A change with a receipt from a time with no rule, a green pipeline and a failed full-build. | proof-preview and mark-ready run while the rule has an extra field commands, while origin cannot be reached, and while the change comes from a fork; then with no rule file. | The extra field refuses rule-broken, and the other 2 refuse rule-unreadable, on both commands and each with its reason; the change stays Draft with no comment; with no rule file the jobs list is empty and the change goes Ready. | api | high | D-REPO and D-FORGE | E-CMD: E-CI, with the real ship and forge commands as processes of their own | active |
| VR-009 | AC-015 | 3 | A throwaway Draft pull request of this repository whose tests workflow ran. | The live round trip runs job-view for a real job and for an unknown name, job-start, change-draft, change-ready, and change-draft again. | job-view reads the real state on the head commit, and missing for the unknown name; job-start refuses not-supported with a link, and GitHub shows no new run; the pull request reads Draft at the end. | api | high | D-GH: the throwaway pull request, closed after the check | E-LIVE-GH: the real GitHub with the developer's login | active |
| VR-010 | AC-010, AC-015, AC-017 | 3 | The CI of a repository with a rule in the sandbox, with a Draft change whose pipeline is green and whose full-build was not started. | A live round trip runs the port commands in the order of the ship steps: job-view, the run comment, job-start twice, job-view with a waiting time, job-start after a failed run, job-start where the login may not run jobs, change-ready, and change-draft. | full-build reads not-started, then success on the head commit; the CI shows 1 run after the 2 starts, and a newer run after the failed one; the start with no right is refused with the job link; the change reads Draft at the end; the script prints the raw refusal and what child-job reads. | api | high | D-GL: a GitLab sandbox project with the rule full-build on main; a quick automatic job lint; the manual optional job full-build, which checks the tree against rules kept in a CI variable and prints the first broken one; 1 child pipeline with the job child-job | E-LIVE-GL: the real GitLab with the developer's login; for a journey also a real Claude session with the plugin of this branch in a clone of D-GL, where the verifier plays the developer | retired: the developer chose the scripted forge only, with no GitLab project (card v-sandbox) |
| VR-011 | AC-002, AC-004, AC-006 | 1 | A real repository with the rule in each state: pushed to the default branch after the last local fetch, absent, only on the change's branch, on a default branch named trunk, broken in each of the 8 ways of the design, and with a dead remote. | The rule reader runs as the ship commands call it, once also with another fetch between its fetch and its read. | It returns the names of the newest default branch commit; no rule for the absent file and for the copy on the branch alone; rule-broken for each of the 8 ways; and rule-unreadable for the dead remote. | integration | low | D-REPO | E-CI: pytest in the tests workflow, with a real git | active |
| VR-012 | AC-017 | 2 | Saved forge answers for each raw job state of both forges, a list of 2 pages, 2 runs of 1 name, a pipeline of an older commit, and no pipeline. | job-view runs through the real port on each forge, for 1 name and for 2 names. | Both forges give the same keys and 1 entry per name in the order asked; each raw state reads the word of the design; the newest run decides; a name on page 2 is found. | contract | low | D-ANSWERS: raw answers of gh 2.103.3 saved by the live round trip of VR-009, and of glab 1.89.0 from read-only calls and from the GitLab documents, tokens removed; each hand-made answer is kept apart | E-CI: pytest in the tests workflow, with a real git | active |
| VR-013 | AC-015, AC-022 | 3 | Saved forge answers for a start, a retry, a refused start, a Draft write, a Draft write that leaves the change Ready, and a merged change. | job-start and change-draft run through the real port on each forge. | GitLab gets a start or a retry, and nothing while the job runs or after it succeeded; a refused start answers forbidden with the link; GitHub gets no write and answers not-supported with the link; change-draft refuses draft-not-set and change-not-open. | contract | low | D-ANSWERS: raw answers of gh 2.103.3 saved by the live round trip of VR-009, and of glab 1.89.0 from read-only calls and from the GitLab documents, tokens removed; each hand-made answer is kept apart | E-CI: pytest in the tests workflow, with a real git | active |

## Criteria with no user-visible outcome

| Criterion | Why |
|---|---|

## Boundaries

| Boundary | Contract test | Rows | Ticket |
|---|---|---|---|
| CI of a repository with a rule | no | VR-007, VR-001, VR-004 | Proposed, not opened: run the live GitHub round trip again at each change of the forge port or of the gh pin |
| GitLab, through glab | yes | VR-012, VR-013 | — |
| GitHub, through gh | yes | VR-012, VR-013, VR-009 | — |
