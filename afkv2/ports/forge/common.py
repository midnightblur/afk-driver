"""What the GitHub and GitLab forms share: the payload readers and the CI wait."""

from __future__ import annotations

import time
from typing import NamedTuple

from tracker.envelope import Refusal, fail, need, ok

DEFAULT_BUDGET, DEFAULT_INTERVAL = 5400, 180
MAX_READ_ERRORS = 3
SIDES = ("new", "old", "context")
TERMINAL = ("success", "failed", "canceled")
PLAIN_NOTE_REASON = "the position was rejected; this landed as a plain note"


class Target(NamedTuple):
    side: str
    old_path: str
    new_path: str
    line: int | None
    old_line: int | None


def ref(payload):
    """The change reference. A leading dash would reach the command line as a flag."""
    value = str(need(payload, "id"))
    if value.startswith("-"):
        raise Refusal("bad-payload", f"`id` {value} is no change reference")
    return value


PAGE = 100


def branch(payload):
    """The source branch. A leading dash would reach the command line as a flag."""
    value = payload.get("branch")
    if not isinstance(value, str) or not value.strip() or value.startswith("-"):
        raise Refusal("bad-payload", "the payload needs `branch`: the name of a source branch")
    return value


def change_list(items, own, entry):
    """One page of the forge, newest first. A full page can hide an open change: it refuses."""
    if len(items) >= PAGE:
        raise Refusal("too-many", f"the forge answered {PAGE} changes for this branch: only one page is read")
    if not all(isinstance(item, dict) for item in items):
        raise Refusal("bad-answer", "the change list holds an item that is not a JSON object")
    changes = [entry(item) for item in items if own(item)]
    if not all(change["id"].isdigit() for change in changes):
        raise Refusal("bad-answer", "the change list holds a change with no number")
    changes.sort(key=lambda change: int(change["id"]), reverse=True)
    return ok(changes=changes, count=len(changes))


def body_text(payload):
    """A blank body is refused: it would wipe the description of the change."""
    body = payload.get("body")
    if not isinstance(body, str) or not body.strip():
        raise Refusal("bad-payload", "the payload needs a `body` that is not blank")
    return body


def _comparable(text):
    """A forge may change line ends or trim the end of a description: neither is a lost write."""
    return str(text or "").replace("\r\n", "\n").rstrip()


def check_body_kept(sent, read, change):
    """A write is finished when the forge shows the text. The text stays out of the error."""
    try:
        seen = read()
    except Refusal as refusal:
        raise Refusal("body-not-kept", f"the write to {change} ran, but its description could not be read back: "
                                       f"{refusal.reason}", id=change) from None
    if _comparable(seen) != _comparable(sent):
        raise Refusal("body-not-kept", f"the write to {change} ran, but its description is not the text sent", id=change)


def joined(value):
    return ",".join(str(item) for item in value) if isinstance(value, (list, tuple)) else str(value or "")


def _line(payload, key):
    value = payload.get(key)
    if value is None or value == "":
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise Refusal("bad-position", f"`{key}` must be a line number, not {value!r}") from None
    if number < 1:
        raise Refusal("bad-position", f"`{key}` must be a line number, not {value!r}")
    return number


def inline_target(payload):
    """Where an inline comment goes; None for a plain comment."""
    file = payload.get("file") or ""
    old_path = payload.get("old_path") or payload.get("new_path") or file
    new_path = payload.get("new_path") or payload.get("old_path") or file
    if not old_path:
        return None
    side = payload.get("side") or "new"
    if side not in SIDES:
        raise Refusal("bad-position", f"`side` must be one of {', '.join(SIDES)}, not {side!r}")
    target = Target(side, old_path, new_path, _line(payload, "line"), _line(payload, "old_line"))
    if side in ("new", "context") and target.line is None:
        raise Refusal("bad-position", f"a comment on the {side} side needs `line`")
    if side in ("old", "context") and target.old_line is None:
        raise Refusal("bad-position", f"a comment on the {side} side needs `old_line`")
    return target


def comment_id(answer):
    ident = str(answer.get("id") or "") if isinstance(answer, dict) else ""
    if not ident:
        raise Refusal("bad-answer", "the forge answer names no comment id")
    return ident


def diff_answer(diff):
    return ok(diff=diff, lines=diff.count("\n"), bytes=len(diff))


def _whole_number(payload, key, default):
    value = payload.get(key)
    if value is None or value == "":
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        raise Refusal("bad-payload", f"`{key}` must be a whole number of seconds") from None


def _unreadable(what, elapsed):
    return fail("unreadable", f"{what} gave no status: auth, network, or no checks on the change; not a verdict", elapsed=elapsed)


class Wait(NamedTuple):
    """How a wait ended: `last` is the last readable answer or None, `failed` the reads in a row that gave none."""
    last: object
    final: bool
    failed: int
    cause: str
    elapsed: int


def _poll(read, is_final, budget, interval):
    """Read until a final answer, the end of the budget, or MAX_READ_ERRORS reads in a row that fail or answer nothing."""
    failed, elapsed, last, cause = 0, 0, None, ""
    while True:
        try:
            answer = read()
        except Refusal as refusal:
            if refusal.code == "unavailable":
                raise
            answer, cause = None, refusal.reason
        if answer:
            failed, last = 0, answer
            if is_final(answer):
                return Wait(last, True, 0, "", elapsed)
        else:
            failed += 1
        if failed >= MAX_READ_ERRORS or elapsed >= budget:
            return Wait(last, False, failed, cause, elapsed)
        wait = min(interval, budget - elapsed)
        time.sleep(wait)
        elapsed += wait


def ci_wait(payload, read_status):
    """Poll until a final status or the budget ends. Every readable status exits 0: the caller routes on `status`."""
    change = ref(payload)
    budget = _whole_number(payload, "budget", DEFAULT_BUDGET)
    interval = max(1, _whole_number(payload, "interval", DEFAULT_INTERVAL))
    done = _poll(lambda: read_status(change), lambda status: status in TERMINAL, budget, interval)
    if done.failed >= MAX_READ_ERRORS:
        return _unreadable(f"{MAX_READ_ERRORS} reads in a row of {change}", done.elapsed)
    if done.last is None:
        return _unreadable(f"every read of {change}", done.elapsed)
    if done.final:
        return ok(status=done.last, elapsed=done.elapsed, id=change)
    return ok(status="running", elapsed=done.elapsed, id=change, reason="budget exhausted; the checks keep running")


class JobRun(NamedTuple):
    id: int
    name: str
    state: str
    url: str


class JobList(NamedTuple):
    """The job runs of the head commit. A name with no run reads the state `absent` and the link `url`."""
    head_sha: str
    runs: list
    url: str
    absent: str = "missing"

    def newest(self, name):
        return max((run for run in self.runs if run.name == name), key=lambda run: run.id, default=None)

    def entry(self, name):
        run = self.newest(name)
        return {"name": name, "state": run.state if run else self.absent, "url": run.url if run else self.url}


def job_runs(items, state, url_key):
    """The runs of a forge's job list, whose items name `id` and `name`."""
    runs = []
    for item in items:
        if not (isinstance(item, dict) and isinstance(item.get("id"), int) and isinstance(item.get("name"), str)):
            raise Refusal("bad-answer", "the job list holds an item with no number or no name")
        runs.append(JobRun(item["id"], item["name"], state(item), item.get(url_key) or ""))
    return runs


def _seconds(payload, key, default, least):
    value = payload.get(key)
    if value is None or value == "":
        return default
    if isinstance(value, (bool, float)) or _whole_number(payload, key, default) < least:
        raise Refusal("bad-payload", f"`{key}` must be a whole number of seconds, {least} or more")
    return int(value)


def job_name(value):
    if not isinstance(value, str) or not value.strip():
        raise Refusal("bad-payload", "the payload needs `job`: the exact name of a CI job")
    return value


def _job_names(payload):
    value = payload.get("job")
    names = value if isinstance(value, list) and value else [value]
    return list(dict.fromkeys(job_name(name) for name in names))


def job_view(payload, read_jobs):
    """`read_jobs(change)` answers the JobList. With a budget, wait until each named job is final."""
    change, names = ref(payload), _job_names(payload)
    budget, interval = _seconds(payload, "budget", 0, 0), _seconds(payload, "interval", DEFAULT_INTERVAL, 1)

    def read():
        found = read_jobs(change)
        return {"id": change, "head_sha": found.head_sha, "jobs": [found.entry(name) for name in names], "count": len(names)}

    if not budget:
        return ok(**read())
    done = _poll(read, lambda answer: all(job["state"] in TERMINAL for job in answer["jobs"]), budget, interval)
    if done.failed >= MAX_READ_ERRORS or done.last is None:
        return fail("unreadable", f"the last {done.failed} reads of the jobs of {change} failed: {done.cause}", elapsed=done.elapsed)
    if done.final:
        return ok(**done.last, elapsed=done.elapsed)
    return ok(**done.last, elapsed=done.elapsed, reason="budget exhausted before each named job was final")


def change_draft(payload, read, write):
    """`read(change)` answers (draft, state) and `write(change)` sets the flag. A forge can accept the write and
    leave the change Ready, so only the flag read after it counts."""
    change = ref(payload)
    draft, state = read(change)
    if state != "opened":
        raise Refusal("change-not-open", f"{change} is not open", change_state=state)
    if not draft:
        write(change)
        if not read(change)[0]:
            raise Refusal("draft-not-set", f"the write to {change} ran, but the change still reads Ready", id=change)
    return ok(id=change, draft=True, was_draft=draft)
