# Forge port: the command contract

`<python> afkv2/ports/forge/forge_cli.py <verb> [json-payload]`, or the payload on stdin. A payload that holds a body goes on stdin, as UTF-8 JSON bytes: an argument has a size limit. `<python>` is the Python in the setup install record (line `python`).

The answer envelope and the exit codes are the same as in `afkv2/ports/tracker/CONTRACT.md`. The field lists below are the fields beside `ok`. Both forges answer the same keys.

Every payload can hold `forge` (`github` or `gitlab`) and `repo`. Without `forge`, the kind comes from `forge` in the config reader's answer, then from the host of the `origin` remote: exactly one of `github` and `gitlab` must be a part of the host, where a dot or a dash ends a part. Any other host refuses `no-forge`. A host that holds the word of the other forge must set `forge`.

## Verbs

| Verb | Payload | Answer |
|------|---------|--------|
| `auth-status` | none | `authenticated, user`, or `authenticated: false, reason` |
| `change-view` | `id` | `id, url, title, draft, state, source, target, author, head_sha, base_sha, head_ref, cross_fork, blob_base, pipeline.status` |
| `change-diff` | `id` | `diff, lines, bytes` |
| `change-create-draft` | `title, body` (never blank); optional `target, source, reviewer, assignee` (`reviewer` and `assignee`: a word or a list) | `url, id, draft` |
| `change-update-body` | `id, body` (never blank) | `id, was_draft, draft_restored`; `was_draft` is `"true"` or `"false"`. A failed read of the flag refuses, and nothing is written |
| `change-ready` | `id` | `id, draft` |
| `change-comment` | `id, text`; for an inline comment `file` or `old_path`/`new_path`, `side` (`new` by default, `old`, `context`), `line` (for `new`, `context`), `old_line` (for `old`, `context`), `require_inline` | `inline, thread, comment, url`, and `reason` when a position landed as a plain note |
| `note-list` | `id` | `notes[id, author, body, created_at, updated_at, edited], count`. GitHub: the conversation comments, and no review body. GitLab: every note that is not on a line and not from the system, replies too |
| `thread-list` | `id` | `threads[id, resolved, file, side, line, old_line, old_path, new_path, url, notes[id, author, type, body, created_at, updated_at, edited]], count`. Line comments only. A thread note `id` is a number, and `type` is the forge's own word |
| `ci-status` | `id` | `status, url` |
| `ci-wait` | `id`; optional `budget` (default 5400 s), `interval` (default 180 s) | `status, elapsed, id` |
| `change-list` | `branch` | `changes[id, url, state, head_sha, target], count`: every change whose source is that branch in this repository, newest first. A change from a fork is left out. One page of 100 is read: a full page refuses `too-many` |
| `job-view` | `id, job` (1 exact name, or a list of names); optional `budget` (default 0 s: read once), `interval` (default 180 s) | `id, head_sha, jobs[name, state, url], count`: 1 entry per name, in the order asked. With a budget also `elapsed`, and `reason` when it ended before each job was final |
| `job-start` | `id, job` (1 exact name) | `id, head_sha, job, started, state, url`. `started: false`: the job runs or succeeded, and nothing was written |
| `change-draft` | `id` | `id, draft, was_draft`. `was_draft: true`: the change was a Draft, and nothing was written |

`state` is `opened`, `merged` or `closed`; a GitLab `locked` change reads `opened`. `status` is one of these words on both forges: `success`, `failed`, `canceled`, `running`, or an empty string when the change has no checks. A status that is not final, and a pipeline or check that waits for a human (GitLab `manual`, GitHub `ACTION_REQUIRED`), reads `running`. A skipped run reads `success`. A check with an error or a stale result reads `failed`.

## `change-comment`

A position the forge rejects: with `require_inline`, the verb refuses `position-rejected` and leaves no comment. Without it, the text lands as a plain note and the answer holds `inline: false` and `reason`.

## `ci-wait`

`ci-wait` exits 0 for every status it can read, `failed` and `canceled` too. The caller routes on `status`. It reads at least once, and once more when the budget ends. After a last read that gives a status that is not final, `status` is `running` and `reason` says so: the checks keep running. 3 reads in a row with no status, or a budget that ends with no read that gave a status, refuse with `unreadable`, which is no verdict on the change.

## `job-view`

It reads all jobs of the head commit. When a name has several runs, the newest decides. `state` is 1 of 6 words:

| State | GitLab job | GitHub check run |
|-------|------------|------------------|
| success | `success` | completed with `success` |
| failed | `failed` | completed with `failure`, `timed_out`, `stale` or `startup_failure` |
| canceled | `canceled` | completed with `cancelled` |
| not-started | `manual`, `skipped` | completed with `skipped` or `neutral` |
| running | every other status; every job while the pipeline is of an older commit | every status that is not `completed`; `action_required` |
| missing | no job of that name, or no pipeline | no run of that name. A job that nobody started leaves no run |

A GitLab pipeline of a merge commit counts for the head commit only when that commit is a parent of the merge commit.

`url` is the page of the job. For a job with no run it is the page that lists the jobs.

With a budget, it waits until each named job is `success`, `failed` or `canceled`. The budget and the failed reads count as in `ci-wait`.

## `job-start`

On GitLab it plays a job that was not started, and retries one that failed or was canceled: a retry is a new job, and `state` and `url` are of that new job. A name with no job refuses `not-found`. A start that the forge refuses keeps the code of the forge, `forbidden` when the login may not start the job. On GitHub it starts nothing and refuses `not-supported`, also when the check runs cannot be read. Each of these errors holds `url`: the page of the job, or the page that lists the jobs when there is no such job.

## Error codes

The tracker table, plus `no-forge`, `bad-position`, `position-rejected`, `unreadable`, `draft-lost`, `too-many`, `not-supported`, `change-not-open` and `draft-not-set`.

A field that the verb does not name, or an argument after the payload, is `bad-payload` before any forge call.

`body-not-kept` means a write ran, and the description read back after it was not the text sent or could not be read. It carries `id`. Line ends and whitespace at the end do not count as a change.

`change-not-open` means `change-draft` found the change merged or closed, and wrote nothing. It carries `change_state`.

`draft-not-set` means `change-draft` wrote the flag, and the change still reads Ready. It carries `id`. GitHub sets a change back to Draft only when the plan of the repository has Draft changes.

`draft-lost` means `change-update-body` wrote the body on GitLab, the draft flag then read as off, and the port could not set it again. The change is open for review until a human sets it: `reason` names the command. A retry does not set it, because the flag then reads as off.

`position-rejected` means the forge did not place the comment on the line. With `require_inline`, GitLab removes the plain note it wrote: the error holds `cleaned: true`, or `note` with the id of a note the cleanup could not remove.
